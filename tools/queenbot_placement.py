"""Replay-guided tech and gas sites in the private Ares / QueenBot pilot.

The caller supplies replay hints for a verified map and spawn. Ares still owns the
worker job, construction callback, step advancement and every other opening order.
This tool is independent of the desktop launcher.
"""

from collections import Counter
from dataclasses import dataclass
from itertools import batched
from math import dist, floor

Point = tuple[float, float]
TECH = {"SPAWNINGPOOL", "EVOLUTIONCHAMBER", "BANELINGNEST"}
RETRY_LOOPS = 22
BATCH = 32


@dataclass(frozen=True)
class SiteHint:
    kind: str
    base: Point
    site: Point


def _lane_distance(point, base, resource):
    dx, dy = resource[0] - base[0], resource[1] - base[1]
    length_sq = dx * dx + dy * dy
    if not length_sq:
        return dist(point, base)
    t = ((point[0] - base[0]) * dx + (point[1] - base[1]) * dy) / length_sq
    t = min(1.0, max(0.0, t))
    return dist(point, (base[0] + t * dx, base[1] + t * dy))


def tower_sites(site, bases, minerals, geysers):
    """Local 2x2 alternatives for a replay defense deliberately inside a mineral line."""
    # A tech building normally avoids the entire mineral line. For a tower, keep
    # every previously clear mining lane clear, including those of adjacent bases.
    lanes = [
        (base, resource)
        for base in bases
        for resource in (*minerals, *geysers)
        if dist(base, resource) < 12 and _lane_distance(site, base, resource) >= 2.5
    ]

    def clear(x, y):
        # Half the tower footprint plus half the occupied footprint on each axis.
        if any(abs(x - bx) < 3.5 and abs(y - by) < 3.5 for bx, by in bases):
            return False
        if any(abs(x - mx) < 2 and abs(y - my) < 1.5 for mx, my in minerals):
            return False
        if any(abs(x - gx) < 2.5 and abs(y - gy) < 2.5 for gx, gy in geysers):
            return False
        return all(_lane_distance((x, y), b, r) >= 2.5 for b, r in lanes)

    points = [
        (site[0] + dx, site[1] + dy)
        for dx in range(-3, 4)
        for dy in range(-3, 4)
        if 0 < dx * dx + dy * dy <= 9 and clear(site[0] + dx, site[1] + dy)
    ]
    return sorted(points, key=lambda p: dist(site, p))


def candidate_sites(base, center, preferred, resources, reserved):
    """Prefer the replay site, then the open side of this base. Keep mining lanes free."""
    near = [p for p in resources if dist(base, p) < 12]
    scale = 6 / max(1.0, dist(base, center))
    forward = tuple(a + (b - a) * scale for a, b in zip(base, center, strict=True))
    seen = set()
    for anchor, radius in ((preferred, 5), (forward, 6), (base, 11)):
        if anchor is None:
            continue
        x, y = floor(anchor[0]) + 0.5, floor(anchor[1]) + 0.5
        points = [
            (x + dx, y + dy)
            for dx in range(-radius, radius + 1)
            for dy in range(-radius, radius + 1)
        ]
        for p in sorted(points, key=lambda p: (dist(p, anchor), dist(p, forward), p)):
            if p in seen:
                continue
            seen.add(p)
            if not 5 <= dist(p, base) <= 15:
                continue
            if any(abs(p[0] - q[0]) < 3 and abs(p[1] - q[1]) < 3 for q in reserved):
                continue
            if any(_lane_distance(p, base, r) < 2.5 for r in near):
                continue
            yield p


class OpeningPlacement:
    """Attach to one fresh runner. Hints use one-based opening step numbers."""

    def __init__(self, ai, hints, emit):
        self.ai = ai
        self.runner = ai.build_order_runner
        self.opening = self.runner.chosen_opening
        self.hints = dict(hints)
        for n, hint in self.hints.items():
            if (
                hint.kind not in TECH | {"EXTRACTOR"}
                or not 1 <= n <= len(self.runner.build_order)
                or self.runner.build_order[n - 1].command.name != hint.kind
            ):
                raise ValueError(f"Unexpected QueenBot placement step {n}")
        self.emit = emit
        self.original = self.runner.do_step
        self.original_position = self.runner.get_position
        self.next_try = {}
        self.assigned = None
        self.missing_since = None
        self.avoid = {}

    def install(self):
        self.runner.do_step = self.do_step
        if any(hint.kind == "EXTRACTOR" for hint in self.hints.values()):
            self.runner.get_position = self.get_position

    def _reserved(self):
        return [
            job["target"].position
            for job in self.ai.mediator.get_building_tracker_dict.values()
            if job.get("target") is not None
        ]

    async def get_position(self, structure_type, target=None):
        """Ares handles gas jobs and retries. Return the actual geyser unit it needs."""
        r, ai = self.runner, self.ai
        n = r.build_step + 1
        hint = self.hints.get(n)
        if (
            hint is None
            or hint.kind != "EXTRACTOR"
            or structure_type.name != hint.kind
            or r.build_completed
            or r.chosen_opening != self.opening
            or target
        ):
            return await self.original_position(structure_type, target)

        reserved = self._reserved()
        if (
            any(
                h.is_ready and dist(h.position, hint.base) < 4 and dist(h.position, hint.site) < 12
                for h in ai.townhalls
            )
            and all(dist(g.position, hint.site) >= 5 for g in ai.all_gas_buildings)
            and all(dist(p, hint.site) >= 3 for p in reserved)
        ):
            for geyser in ai.vespene_geyser:
                if geyser.is_visible and dist(geyser.position, hint.site) < 0.5:
                    # The stock runner selects a worker before updating the position.
                    r.current_build_position = geyser.position
                    self.emit(ai.state.game_loop, "gas_site", step=n, site=tuple(geyser.position))
                    return geyser
        fallback = await self.original_position(structure_type, target)
        if fallback is not None and any(dist(p, fallback.position) < 3 for p in reserved):
            return None
        return fallback

    async def do_step(self, step):
        r, ai = self.runner, self.ai
        n = r.build_step + 1
        hint = self.hints.get(n)
        if (
            hint is None
            or hint.kind == "EXTRACTOR"
            or r.build_completed
            or r.chosen_opening != self.opening
            or r.build_order[n - 1] is not step
            or step.command.name != hint.kind
            or step.target
        ):
            return await self.original(step)

        loop = ai.state.game_loop
        if r.current_step_started:
            if not r.current_step_complete:
                self._check_assignment(n, step.command, loop)
            if r.current_step_started:
                return await self.original(step)
        if (
            loop < self.next_try.get(n, 0)
            or ai.supply_used < step.start_at_supply
            or not step.start_condition()
        ):
            return
        self.next_try[n] = loop + RETRY_LOOPS
        choice = await self._find(step.command, hint, n, loop)
        if not choice:
            self.emit(loop, "no_site", step=n, kind=hint.kind)
            return
        worker, site = choice
        accepted = ai.mediator.build_with_specific_worker(
            worker=worker, structure_type=step.command, pos=site
        )
        self.emit(
            loop,
            "tech_job",
            step=n,
            kind=hint.kind,
            worker=worker.tag,
            site=tuple(site),
            preferred=tuple(hint.site),
            accepted=bool(accepted),
        )
        if accepted:
            r.current_build_position = site
            r.set_step_started(True, step.command)
            self.assigned = (n, site)
            self.missing_since = None

    def _check_assignment(self, n, kind, loop):
        """Ares may drop a Zerg job if a valid site becomes obstructed en route."""
        ai = self.ai
        if not self.assigned or self.assigned[0] != n:
            return
        site = self.assigned[1]
        jobs = ai.mediator.get_building_tracker_dict
        if (
            any(
                j["id"] == kind
                and j.get("target") is not None
                and dist(j["target"].position, site) < 1
                for j in jobs.values()
            )
            or any(s.type_id == kind and dist(s.position, site) < 1 for s in ai.structures)
            or any(
                isinstance(w.order_target, tuple) and dist(w.order_target, site) < 1
                for w in ai.workers
            )
        ):
            self.missing_since = None
        elif self.missing_since is None:
            self.missing_since = loop
        elif loop - self.missing_since >= RETRY_LOOPS:
            self.emit(loop, "lost_job", step=n, kind=kind.name, site=tuple(site))
            self.avoid[tuple(site)] = loop + 5 * RETRY_LOOPS
            self.runner.set_step_started(False, kind)
            self.assigned = None

    def _eligible(self, candidates, base, kind, loop):
        ai = self.ai
        height = ai.get_terrain_height(base)
        for point in candidates:
            if loop < self.avoid.get(point, 0):
                continue
            pos = type(base)(point)
            if (
                ai.in_map_bounds(pos)
                and ai.get_terrain_height(pos) == height
                and ai.mediator.can_place_structure(position=pos, structure_type=kind)
            ):
                yield pos

    async def _find(self, kind, hint, n, loop):
        ai = self.ai
        reserved = self._reserved()
        resources = [u.position for u in (*ai.mineral_field, *ai.vespene_geyser)]
        bases = sorted(
            (th for th in ai.townhalls if th.is_ready),
            key=lambda th: (dist(th.position, hint.base), th.tag),
        )
        ability = ai.game_data.units[kind.value].creation_ability
        worker = None
        for hall in bases:
            base = hall.position
            preferred = hint.site if dist(base, hint.base) < 4 else None
            candidates = candidate_sites(
                base, ai.game_info.map_center, preferred, resources, reserved
            )
            for batch in batched(self._eligible(candidates, base, kind, loop), BATCH):
                positions = list(batch)
                replies = await ai.client.query_building_placement(ability, positions)
                legal = [
                    p
                    for p, result in zip(positions, replies, strict=True)
                    if result.name == "Success"
                ]
                self.emit(
                    loop,
                    "tech_query",
                    step=n,
                    base=tuple(base),
                    results=dict(Counter(result.name for result in replies)),
                )
                if not legal:
                    continue
                # Ares removes the chosen worker from the mining ledger. Pick only
                # after a successful placement query and reuse that exact Drone.
                if worker is None:
                    worker = ai.mediator.select_worker(target_position=legal[0], force_close=True)
                    if worker is None:
                        self.emit(loop, "no_worker", step=n)
                        return None
                lengths = await ai.client.query_pathings([[worker, p] for p in legal])
                for p, length in zip(legal, lengths, strict=True):
                    if length > 0 or dist(worker.position, p) < 1:
                        return worker, p
                self.emit(loop, "no_path", step=n, worker=worker.tag, sites=len(legal))
        return None
