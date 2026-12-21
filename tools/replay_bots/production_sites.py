"""Legal continuation sites without touching the opening's indexed reservations."""

from itertools import islice
from math import dist

from companion.opponents.production_lanes import ProductionLanes, footprint
from companion.opponents.rules import GAS, PRODUCTION, footprint_radius
from companion.opponents.terrain import around, grid_point, towards
from companion.opponents.tracker import BASES
from tools.replay_bots.schedule import blocks_landing, landing_target, warp_tiles


def reactor_partner(job, orders, live):
    """Only divert a Factory whose new Reactor conflicts with its own Tech Lab swap."""
    if job.kind != "FACTORY" or job.op != "land" or not job.site:
        return None
    if not any(
        o.kind == "FACTORYREACTOR"
        and o.producer == job.producer
        and o.site == job.site
        and o.waiting
        and o.start > job.start
        for o in orders
    ):
        return None
    # Keep an inherited pad and any subsequent handoff at the original location.
    if any(
        (o.op == "addon" and o.site == job.site and o.start < job.start)
        or (o.op == "land" and o is not job and (o.site == job.site or o.producer == job.producer))
        for o in orders
    ):
        return None
    partners = []
    for order in orders:
        if order.op != "land" or order.kind != "BARRACKS" or not order.target:
            continue
        if order.issued is None or order.actor not in live:
            continue
        body = [(order.target, 1.5)]
        if blocks_landing(job.site, True, body) and not blocks_landing(job.site, False, body):
            partners.append(order)
    if len(partners) != 1:
        return None
    partner = partners[0]
    if any(
        o.kind == "FACTORYTECHLAB"
        and o.producer == job.producer
        and o.target == partner.target
        and o.done is not None
        and o.actual in live
        for o in orders
    ):
        return partner
    return None


def swap_reservations(job, partner, orders, needs_pad):
    """Protect the receiving Barracks and later buildings while both producers fly."""
    planned = [(partner.kind, partner.target)]
    reserved = [(partner.target, 1.5)]
    for order in orders:
        if order is job or order is partner or order.done is not None:
            continue
        if order.op not in {"build", "land"}:
            continue
        pos = order.target or order.site
        if not pos:
            return None
        if order.op == "land" and not order.target:
            # The lab may already have moved before this landing is issued.
            pos = landing_target(order, orders)
        reserved.append((pos, footprint_radius(order.kind)))
        if order.kind in PRODUCTION:
            planned.append((order.kind, pos))
        if needs_pad(order):
            reserved.append(((pos[0] + 2.5, pos[1] - 0.5), 1))
    return planned, reserved


def arriving_builder(ai, kind, position):
    """Only the exact order being rechecked by a nearby builder may be omitted."""
    for tag, order in ai.mediator.get_building_tracker_dict.items():
        # Ares forwards the assigned Point2 itself. An equal fallback site
        # still has to respect the reservation.
        if order["id"] == kind and order["target"] is position:
            worker = ai.unit_tag_dict.get(tag)
            if worker and dist(worker.position, position) <= 1:
                return tag
    return None


def terran_lanes(ai, *, arriving=None, planned=()):
    """Include assigned workers, unfinished foundations and pads still awaiting a lab."""
    buildings = [
        (s.type_id.name, s.position)
        for s in ai.structures
        if not s.is_flying and s.type_id.name != "SUPPLYDEPOTLOWERED"
    ]
    for tag, order in ai.mediator.get_building_tracker_dict.items():
        target = order["target"]
        if not target or tag == arriving:
            continue
        buildings.append((order["id"].name, target.position))
    buildings.extend(planned)
    info = getattr(ai, "game_info", None)
    if info is None:
        return ProductionLanes(buildings)
    grid = info.pathing_grid

    def walkable(p):
        x, y = p
        return 0 <= x < grid.width and 0 <= y < grid.height and grid[p]

    adaptive = getattr(ai, "adaptive", None)
    # A diagonal ramp's midpoint can be an isolated 2x2 square. Start on
    # the main's side of the ramp, on the same route used to rally the army.
    if adaptive:
        rally = adaptive.sites.rally
    else:
        ramp = min(
            (r.top_center for r in info.map_ramps if r.upper),
            key=lambda p: dist(p, ai.start_location),
            default=info.map_center,
        )
        rally = towards(ai.start_location, ramp, min(7, dist(ai.start_location, ramp) * 0.7))
    return ProductionLanes(buildings, walkable, rally)


class ProductionSites:
    def __init__(self, ai, units):
        self.ai = ai
        self.units = units
        self.point = type(ai.start_location)
        self.reserved = []
        self.power_target = None
        self.lane_loop = None

    def free(self, point, radius):
        return all(
            max(abs(p[0] - point[0]), abs(p[1] - point[1])) >= radius + r for p, r in self.reserved
        )

    def has_minerals(self, site):
        return any(
            dist(p.position, site) < 12 and (not p.is_visible or p.mineral_contents)
            for p in self.ai.mineral_field
        )

    def bases(self):
        ai = self.ai
        mediator = ai.mediator
        for site, _ in mediator.get_own_expansions:
            if (
                all(dist(th.position, site) > 6 for th in ai.townhalls if not th.is_flying)
                and self.has_minerals(site)
                and self.free(site, 2.5)
                and not ai.location_is_blocked(mediator, site)
                and mediator.is_position_safe(grid=mediator.get_ground_grid, position=site)
            ):
                yield site

    def gas(self, kind):
        ai = self.ai
        for geyser in ai.vespene_geyser:
            p = geyser.position
            if (
                geyser.is_visible
                and geyser.vespene_contents
                and self.free(p, 1.5)
                and not ai.rejected.blocked(ai.state.game_loop, self.units[kind], p)
                and any(
                    not b.is_flying and b.is_ready and dist(p, b.position) < 12
                    for b in ai.townhalls
                )
                and all(dist(g.position, p) > 3 for g in ai.all_gas_buildings)
            ):
                yield geyser

    def local(self, kind, anchor, powered):
        ai = self.ai
        center = anchor if anchor is not None else ai.start_location
        bases = sorted(
            (u.position for u in ai.townhalls if not u.is_flying),
            key=lambda p: dist(center, p),
        )
        for base in (bases or [ai.start_location])[:3]:
            try:
                first = ai.mediator.request_building_placement(
                    base_location=base,
                    structure_type=self.units[kind],
                    closest_to=center,
                    within_psionic_matrix=powered,
                    production=kind in PRODUCTION,
                    supply_depot=kind == "SUPPLYDEPOT",
                    reserve_placement=False,
                    find_alternative=False,
                    wall=False,
                )
            except (ValueError, KeyError, IndexError, AssertionError, StopIteration):
                # Small or disconnected bases can have no Ares formation.
                first = None
            if first is not None:
                yield first

        # A previous loss can leave a functioning cluster outside the formation.
        origins = [center] if anchor is not None else (bases or [center])[:2]
        for origin in origins:
            # Space for add-ons and exits can push a later Factory beyond the first row.
            for xy in around(
                origin, int(footprint_radius(kind) * 2), 16 if kind in PRODUCTION else 11
            ):
                if anchor is None and dist(origin, xy) < 6:
                    continue
                yield self.point(xy)

    def candidates(self, kind, anchor, restore):
        ai = self.ai
        terran = ai.race.name == "Terran"
        adaptive = getattr(ai, "adaptive", None)
        if terran and self.lane_loop != ai.state.game_loop:
            self.lanes = terran_lanes(ai)
            self.lane_loop = ai.state.game_loop
        powered = kind not in {"PYLON", "NEXUS", "ASSIMILATOR"} and ai.race.name == "Protoss"
        sites = self.bases() if kind in BASES else self.local(kind, anchor, powered)
        seen = set()
        for p in sites:
            if p in seen or not ai.in_map_bounds(p) or not self.free(p, footprint_radius(kind)):
                continue
            seen.add(p)
            if ai.rejected.blocked(ai.state.game_loop, self.units[kind], p):
                continue
            if restore and dist(p, anchor) > 6:
                continue
            if powered and not ai.state.psionic_matrix.covers(p):
                if self.power_target is None and ai.mediator.can_place_structure(
                    position=p, structure_type=self.units[kind]
                ):
                    self.power_target = p
                continue
            if kind in PRODUCTION:
                pad = p.offset((2.5, -0.5))
                if not ai.in_map_bounds(pad) or not self.free(pad, 1):
                    continue
            if (
                terran
                and adaptive
                and kind not in BASES
                and not adaptive.protected.isdisjoint(footprint(kind, p))
            ):
                continue
            if ai.mediator.can_place_structure(
                position=p, structure_type=self.units[kind], include_addon=kind in PRODUCTION
            ) and (not terran or self.lanes.allows(kind, p)):
                yield p

    async def choices(self, kind, anchor=None, *, restore=False):
        if kind in GAS:
            return list(self.gas(kind))
        points = list(islice(self.candidates(kind, anchor, restore), 24))
        if not points:
            return []
        legal = await self.ai.can_place(self.units[kind], points)
        if kind in PRODUCTION:
            pads = [p.offset((2.5, -0.5)) for p in points]
            clear = await self.ai.can_place(self.units["SUPPLYDEPOT"], pads)
            legal = [a and b for a, b in zip(legal, clear, strict=True)]
        return [p for p, ok in zip(points, legal, strict=True) if ok]

    async def build(self, kind, anchor=None):
        """Return the assigned builder, only after Ares takes the assignment."""
        ai = self.ai
        self.power_target = None
        choices = await self.choices(kind, anchor, restore=anchor is not None)
        if not choices:
            return None
        self.power_target = None
        worker = ai.mediator.select_worker(target_position=choices[0].position, force_close=True)
        if not worker or worker.tag in ai.unit_tags_received_action:
            return None
        if kind not in GAS:
            paths = await ai.client.query_pathings([[worker, p] for p in choices])
            choices = [
                p
                for p, length in zip(choices, paths, strict=True)
                if length > 0 or dist(p, worker.position) < 1.5
            ]
        if choices and ai.mediator.build_with_specific_worker(
            worker=worker, structure_type=self.units[kind], pos=choices[0]
        ):
            return worker
        return None

    async def warp(self, ability):
        ai = self.ai
        matrix = ai.state.psionic_matrix
        sources = sorted(matrix.sources, key=lambda s: dist(s.position, ai.start_location))
        for source in sources[:4]:
            center = self.point(grid_point(source.position, 1))
            candidates = (self.point(p) for p in around(center, 1, 3))
            tiles = [
                p
                for p in warp_tiles(center, candidates, ai.units)
                if ai.in_map_bounds(p) and matrix.covers(p) and self.free(p, 0.75)
            ]
            if tiles:
                legal = await ai.can_place(ability, tiles)
                for p, ok in zip(tiles, legal, strict=True):
                    if ok:
                        return p
        return None
