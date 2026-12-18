"""Legal continuation sites without touching the opening's indexed reservations."""

from itertools import islice
from math import dist

from companion.opponents.production_lanes import ProductionLanes, footprint
from companion.opponents.rules import GAS, PRODUCTION, footprint_radius
from companion.opponents.terrain import around, grid_point, towards
from companion.opponents.tracker import BASES
from tools.replay_bots.schedule import warp_tiles


def terran_lanes(ai):
    """Include assigned workers, unfinished foundations and pads still awaiting a lab."""
    buildings = [
        (s.type_id.name, s.position)
        for s in ai.structures
        if not s.is_flying and s.type_id.name != "SUPPLYDEPOTLOWERED"
    ]
    for order in ai.mediator.get_building_tracker_dict.values():
        if target := order["target"]:
            buildings.append((order["id"].name, target.position))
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
