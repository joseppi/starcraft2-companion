"""Keep a two-tile exit from a reviewed Protoss base to open ground."""

from collections import deque
from math import dist

from companion.opponents.production_lanes import neighbors, passage
from companion.opponents.rules import footprint_radius
from companion.opponents.terrain import around, cells

PRODUCERS = {"GATEWAY", "ROBOTICSFACILITY"}


def footprint(kind, point):
    return cells(point, int(2 * footprint_radius(kind)))


def edge(site):
    """Centers of a 2x2 mover immediately outside a 3x3 producer."""
    x, y = map(int, site)
    for delta in range(-1, 3):
        yield x + delta, y - 2
        yield x + delta, y + 3
        yield x - 2, y + delta
        yield x + 3, y + delta


def fits(walk, width, x, y):
    """All four tiles around this interior intersection must be open."""
    i = y * width + x
    return walk[i] and walk[i - 1] and walk[i - width] and walk[i - width - 1]


def ramp_links(terrain, width, height):
    """Keep diagonal steps already required by the map, never by a new wall."""
    clear = {
        (x, y) for y in range(1, height) for x in range(1, width) if fits(terrain, width, x, y)
    }
    links = {}
    for x, y in clear:
        if (x + 1, y) in clear:
            continue
        for other_y in (y - 1, y + 1):
            start, end = (x, y), (x + 1, other_y)
            if end in clear and (x, other_y) not in clear:
                links[start] = (*links.get(start, ()), end)
                links[end] = (*links.get(end, ()), start)
    return links


def routes(walk, width, height, center, ramps, *, radius=12):
    """Check both endpoint footprints even on the map's original ramps."""

    def clear(point):
        x, y = point
        return 0 < x < width and 0 < y < height and fits(walk, width, x, y)

    if center is None:
        return {}
    start = next((p for p in around(center, 2, radius) if clear(p)), None)
    if start is None:
        return {}
    parent = {start: None}
    todo = deque([start])
    while todo:
        point = todo.popleft()
        for other in neighbors(point) + ramps.get(point, ()):
            if other not in parent and clear(other):
                parent[other] = point
                todo.append(other)
    return parent


def path(parent, starts):
    point = next((p for p in starts if p in parent), None)
    while point is not None:
        yield point
        point = parent[point]


class GroundExits:
    def __init__(self, ai):
        self.ai = ai
        self.signature = None
        self.ramps = None
        self.field = None
        self.warp_loop = None
        self.warp_sites = []

    def field_target(self):
        # The public second start is a terrain landmark, not an observed unit.
        starts = self.ai.game_info.start_locations
        if len(starts) != 1:
            return None
        parent = routes(self.walk, self.width, self.height, starts[0], self.ramps, radius=5)
        for base in (self.natural, self.ai.start_location):
            trail = list(path(parent, around(base, 2, 5)))
            if not trail:
                continue
            for node in trail[len(trail) // 2 :]:
                for point in around(node, 2, 4):
                    if (
                        dist(point, self.natural) >= 19
                        and dist(point, self.ai.start_location) >= 19
                        and all(p in parent for p in around(point, 2, 3))
                    ):
                        return point
            # A narrow approach can still prove connectivity without room to rally.
            return next((p for p in reversed(trail) if dist(p, self.ai.start_location) >= 19), None)
        return None

    def refresh(self):
        ai = self.ai
        grid = ai.game_info.pathing_grid
        # Once the automatic transition is researched, a Warp Gate's exit
        # is at the powered target. Its own footprint still blocks passage.
        self.warp = any(up.name == "WARPGATERESEARCH" for up in ai.state.upgrades)
        sites = {(u.type_id.name, tuple(u.position)) for u in ai.structures}
        for job in ai.mediator.get_building_tracker_dict.values():
            if job["target"]:
                sites.add((job["id"].name, tuple(job["target"].position)))
        # A builder can reserve a new site in the same frame. Terrain can
        # change between frames when rocks or minerals disappear.
        signature = sites, grid.data_numpy.tobytes(), self.warp
        if self.signature == signature:
            return
        self.signature = signature
        self.width = grid.width
        self.height = grid.height
        if self.ramps is None:
            self.ramps = ramp_links(signature[1], self.width, self.height)
        self.walk = bytearray(signature[1])
        for kind, point in sites:
            for x, y in footprint(kind, point):
                if 0 <= x < self.width and 0 <= y < self.height:
                    self.walk[y * self.width + x] = 0
        self.natural = ai.mediator.get_own_nat
        # Keep the selected endpoint fixed when testing new walls. Never snap
        # a blocked field target onto an unrelated nearby island.
        if self.field is None:
            self.field = self.field_target()
        self.parent = routes(self.walk, self.width, self.height, self.field, self.ramps, radius=0)
        self.approach = list(path(self.parent, around(self.natural, 2, 5)))
        # A Gateway at the ramp may spawn on the far side of the wall while
        # trapping every other producer in the main.
        self.main = list(path(self.parent, around(ai.start_location, 2, 5)))
        if not self.main and not self.approach:
            self.parent = {}
        self.protected = {p for node in self.approach + self.main for p in passage(*node)}
        self.producers = set()
        for kind, site in sites:
            if self.producer(kind):
                exit_path = list(path(self.parent, edge(site)))
                if exit_path:
                    self.producers.add(site)
                    for node in exit_path:
                        self.protected.update(passage(*node))
        self.checked = {}

    def rally(self):
        self.refresh()
        # Leave space for the group to assemble past the ramp, off the choke.
        for point in self.approach:
            if dist(point, self.natural) >= 19 and all(
                p in self.parent for p in around(point, 2, 3)
            ):
                return type(self.natural)(point)
        return None

    def producer(self, kind):
        return kind in PRODUCERS and not (self.warp and kind == "GATEWAY")

    def reachable(self, point):
        self.refresh()
        return any(p in self.parent and dist(point, p) <= 1 for p in around(point, 2, 1))

    def prepare_warps(self):
        # Ares replaces its influence grids with clean copies just before do_warp_ins.
        self.warp_grid = self.ai.mediator.get_ground_grid
        self.warp_loop = self.ai.state.game_loop
        self.warp_sites.clear()

    def reserve_warp(self, point):
        """Check the final client placement before a reviewed Macro warp-in."""
        from tools.replay_bots.schedule import warp_tiles

        ai = self.ai
        if (
            self.warp_loop != ai.state.game_loop
            or not ai.in_map_bounds(point)
            or not ai.is_visible(point)
            or not ai.state.psionic_matrix.covers(point)
            or not self.reachable(point)
            or not ai.mediator.is_position_safe(grid=self.warp_grid, position=point)
            or any(dist(point, other) <= 1.5 for other in self.warp_sites)
            or not warp_tiles(point, [point], ai.units)
        ):
            return False
        # Keep the same clearance as warp_tiles around protected routes and pending sites.
        x, y = point
        for col in range(int(x) - 1, int(x) + 2):
            for row in range(int(y) - 1, int(y) + 2):
                nearest = (min(max(x, col), col + 1), min(max(y, row), row + 1))
                if dist(point, nearest) >= 0.75:
                    continue
                if (
                    not (0 <= col < self.width and 0 <= row < self.height)
                    or not self.walk[row * self.width + col]
                    or (col, row) in self.protected
                ):
                    return False
        self.warp_sites.append(point)
        return True

    def allows(self, kind, site):
        self.refresh()
        key = kind, tuple(site)
        if key not in self.checked:
            self.checked[key] = self._allows(kind, site)
        return self.checked[key]

    def _allows(self, kind, site):
        if not self.parent and self.producer(kind):
            return False
        proposed = set(footprint(kind, site))
        if self.protected.isdisjoint(proposed):
            if not self.producer(kind):
                return True
            # A new producer also needs its own exit. Its present shortest
            # route may run straight through the unbuilt footprint.
            for start in edge(site):
                if start in self.parent and all(
                    proposed.isdisjoint(passage(*p)) for p in path(self.parent, [start])
                ):
                    return True
        walk = self.walk.copy()
        for x, y in proposed:
            if not (0 <= x < self.width and 0 <= y < self.height):
                return False
            walk[y * self.width + x] = 0
        after = routes(walk, self.width, self.height, self.field, self.ramps, radius=0)
        if self.approach and not any(p in after for p in around(self.natural, 2, 5)):
            return False
        if self.main and not any(p in after for p in around(self.ai.start_location, 2, 5)):
            return False
        producers = self.producers | {tuple(site)} if self.producer(kind) else self.producers
        return all(any(p in after for p in edge(origin)) for origin in producers)
