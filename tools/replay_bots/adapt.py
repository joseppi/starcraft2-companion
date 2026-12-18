"""Bind a preflight layout to the bot's own SC2 grid, neutral resources and spawn."""

from dataclasses import replace
from math import dist

from companion.opponents.adaptive import Adaptation
from companion.opponents.production_lanes import ProductionLanes
from companion.opponents.rules import PRODUCTION, footprint_radius
from companion.opponents.sites import Allocator, destinations, estimated_power, lanes, shape
from companion.opponents.terrain import Base, Terrain
from companion.opponents.tracker import FPS
from tools.replay_bots.dependencies import replacements


def observed_terrain(ai):
    """Use only the public map geometry and starting observations available under fog."""
    info = ai.game_info
    width, height = info.pathing_grid.width, info.pathing_grid.height
    starts = (tuple(ai.start_location), tuple(ai.enemy_start_locations[0]))
    minerals = tuple(tuple(m.position) for m in ai.mineral_field if m.name != "MineralField450")
    geysers = tuple(tuple(g.position) for g in ai.vespene_geyser)
    points = [*starts]
    for base in ai.expansion_locations_list:
        if all(dist(base, pos) > 3.5 for pos in points):
            points.append(tuple(base))
    bases = []
    for pos in points:
        line = tuple(m for m in minerals if 5.5 <= dist(pos, m) < 10.5)
        gas = tuple(g for g in geysers if 6.5 <= dist(pos, g) < 11.5)
        if len(line) >= 5:
            bases.append(Base(pos, line, gas))
    ramps = tuple(tuple(r.top_center) for r in info.map_ramps if r.upper)
    area = getattr(info, "playable_area", None)
    return Terrain(
        width,
        height,
        info.pathing_grid.data_numpy.tobytes(),
        info.placement_grid.data_numpy.tobytes(),
        tuple(info.terrain_height.data_numpy.tobytes()),
        starts,
        tuple(bases),
        ramps,
        minerals,
        geysers,
        (area.x, area.y, area.x + area.width, area.y + area.height) if area else None,
    )


class Assignment:
    """Keep opening reservations local to this player and this one game."""

    def __init__(self, source, spec, start, enemy, board, emit):
        key, cached = spec.for_spawn(start, enemy)
        self.pattern = spec.pattern
        self.sites = cached
        self.failures = {}
        self.skipped = set()
        self.recovered = set()
        self.pylon_replanned = False
        self.emit = emit
        self.protected = set()
        self.board = board
        try:
            allocator = Allocator(source, spec.pattern, board, tuple(start))
            self.sites = allocator.allocate()
            self.protected = allocator.protected
        except ValueError as exc:
            # Fog or a blocked approach can remove an expansion from the worker's
            # opening list. Keep the actual archive sites as search origins only.
            # Ares and the client's placement and path queries still have to agree.
            emit("adaptive_fallback", reason=str(exc))
            try:
                self.protected = lanes(board, board.sector(start))
            except ValueError:
                pass
        self.plan = self.sites.apply(source, spec.pattern, spec.arena, spec.target, key)
        self.destinations = destinations(board, self.sites)
        self.past_natural = False
        self.reserve_opening()
        emit(
            "adaptive",
            controller=spec.controller,
            source=spec.source,
            key=key,
            spawn=tuple(start),
            target=spec.target,
            bases=self.sites.bases,
            rally=self.destinations.rally,
            approach=self.destinations.approach,
            drop=self.destinations.drop,
        )

    def reserve_opening(self):
        self.claims = {}
        self.structures = {}
        for i, a in self.pattern.anchors.items():
            if a.shared is None and a.role not in {"warp", "queen"}:
                self.reserve(i, self.plan["goals"][i]["kind"], self.sites.tiles[i])

    def replan_pylon(self, i, jobs):
        """One denied first Pylon can invalidate its whole cluster. Move it as a unit."""
        if (
            self.pylon_replanned
            or i not in self.sites.powered_by.values()
            or i != min(self.pattern.anchors)
            or jobs[i].kind != "PYLON"
            or any(
                jobs[n].issued is not None or jobs[n].started is not None
                for n in self.pattern.anchors
            )
        ):
            return False
        self.pylon_replanned = True
        previous = self.sites.tiles[i]
        try:
            layout = Allocator(
                self.plan,
                self.pattern,
                self.board,
                self.sites.home,
                blocked=[tuple(map(int, previous))],
            ).allocate()
        except ValueError:
            return False
        if layout.bases != self.sites.bases or layout.tiles[i] == previous:
            return False
        self.sites = layout
        for n, point in layout.tiles.items():
            self.plan["goals"][n]["site"] = jobs[n].site = point
        self.reserve_opening()
        self.emit("alternate_pylon", step=i + 1, previous=previous, site=layout.tiles[i])
        return True

    def ground_target(self, position):
        """Approach the natural once, then continue into the main without backtracking."""
        entry = self.destinations.approach
        if dist(position, entry) <= 9 or dist(position, self.sites.enemy) < 16:
            self.past_natural = True
        return self.sites.enemy if self.past_natural else entry

    def owner(self, i):
        a = self.pattern.anchors.get(i)
        return a.shared if a is not None and a.shared is not None else i

    def losses(self, ai, jobs, costs):
        for job, actual in replacements(ai, jobs, costs, self.recovered, self.sites.powered_by):
            self.emit("lost_dependency", step=job.index, kind=job.kind, tag=actual)
            yield job

    def detour(self, point):
        """A conservative travel lead for a ramp or a detour around a cliff."""
        point = (
            self.board.gas_access(self.sites.home, point)
            if point in self.board.geysers
            else self.board.approach(point)
        )
        if not point:
            return 0
        tiles = self.board.routes[self.sites.home][0][self.board.index(point)]
        return min(22, max(0, 0.85 * tiles - dist(point, self.sites.home)))

    def blocked_base(self, i, jobs, loop):
        """After repeated denials, try a reachable, unclaimed expansion.

        Change the current worker's future orders only. An earlier foundation,
        an already claimed geyser or a macro town hall must never be relocated.
        """
        a = self.pattern.anchors.get(i)
        if not a or a.role != "town" or not a.base or len(self.skipped) >= 2:
            return False
        first = self.failures.setdefault(i, loop)
        if loop - max(first, self.plan["goals"][i]["start"]) < 5 * FPS:
            return False
        self.failures[i] = loop
        try:
            options = self.board.sides[self.sites.home].expansions
        except ValueError:
            return False
        steps = {
            n: other.role
            for n, other in self.pattern.anchors.items()
            if other.base == a.base
            and other.role in {"town", "gas", "queen"}
            and (other.shared is None or other.role == "town")
        }
        gas = [n for n, role in steps.items() if role == "gas"]
        if any(jobs[n].issued is not None for n in gas) or any(
            n < i and role == "town" and jobs[n].issued is not None for n, role in steps.items()
        ):
            return False
        current = self.sites.bases[a.base]
        candidate = next(
            (
                b
                for b in options
                if b.center not in self.skipped
                and all(dist(b.center, p) > 5 for p in self.sites.bases)
                and len(b.gas) >= len(gas)
            ),
            None,
        )
        if not candidate:
            return False
        self.skipped.add(current)
        bases = list(self.sites.bases)
        bases[a.base] = candidate.center
        tiles = dict(self.sites.tiles)
        wells = iter(sorted(candidate.gas, key=lambda p: (dist(candidate.center, p), p)))
        for n, role in sorted(steps.items()):
            job = jobs[n]
            if n != i and job.issued is not None:
                continue
            point = next(wells) if role == "gas" else candidate.center
            tiles[n] = point
            self.plan["goals"][n]["site"] = point
            if hasattr(job, "goal"):
                job.goal = replace(job.goal, site=point)
            else:
                job.site = point
            if role != "queen":
                self.reserve(n, job.kind, point)
        self.sites = replace(self.sites, bases=tuple(bases), tiles=tiles)
        self.emit("alternate_base", step=i + 1, previous=current, site=candidate.center)
        return True

    def can_warp(self, point):
        tile = int(point[0]), int(point[1])
        return self.board.walkable(point) and not any(tile in area for area in self.claims.values())

    def pylon_backups(self, i, sites):
        """A fallback Pylon still needs to power the upcoming production area."""
        consumers = [
            self.sites.tiles[j]
            for j, pylon in self.sites.powered_by.items()
            if pylon == i and self.pattern.anchors[j].role != "warp"
        ]
        if not consumers:
            yield from sites
            return
        viable = (p for p in sites if p and self.board.flat(p, 2))
        # Preserve early requirements first. A later Pylon can cover others.
        yield from sorted(
            viable,
            key=lambda p: (
                tuple(not estimated_power(self.board, q, p) for q in consumers),
                dist(p, self.sites.tiles[i]),
            ),
        )

    def reserve(self, i, kind, p):
        size = int(footprint_radius(kind) * 2)
        owner = self.owner(i)
        self.claims[owner] = set(shape(p, size, kind in PRODUCTION))
        self.structures[owner] = kind, p
        self.lane_owner = None

    def production_lanes(self, owner):
        if self.lane_owner != owner:
            others = [("COMMANDCENTER", self.sites.home)]
            others.extend(entry for step, entry in self.structures.items() if step != owner)
            self.lanes = ProductionLanes(others, self.board.walkable, self.sites.rally)
            self.lane_owner = owner
        return self.lanes

    def allows(self, i, kind, p, *, addon=None):
        """For both normal orders and replacements. Never claim a different pad."""
        if addon is None:
            addon = kind in PRODUCTION
        owner = self.owner(i)
        size = int(footprint_radius(kind) * 2)
        footprint = set(shape(p, size, addon))
        if not all(self.board.contains(q) for q in footprint):
            return False
        anchor = self.pattern.anchors.get(i)
        if anchor and anchor.role in {"town", "gas"}:
            return tuple(p) == self.sites.tiles[i]
        if not self.protected.isdisjoint(footprint) or any(
            j != owner and not occupied.isdisjoint(footprint) for j, occupied in self.claims.items()
        ):
            return False
        # Allow a planned swap to reuse its reserved pad. Check alternate sites
        # against all other planned or already assigned buildings.
        return (
            self.plan["race"] != "Terran"
            or self.structures.get(owner, (None, None))[1] == tuple(p)
            or self.production_lanes(owner).allows(kind, p)
        )


def activate(ai, source, data):
    if len(ai.enemy_start_locations) != 1:
        raise ValueError("Adaptive needs one known opposing start.")
    spec = Adaptation.load(data, source)
    return Assignment(
        source, spec, ai.start_location, ai.enemy_start_locations[0], observed_terrain(ai), ai.event
    )
