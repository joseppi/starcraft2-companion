"""Keep building reservations clear of routes to two fixed field landmarks.

A two-tile passage covers a moving disk of radius one, allowing tangency.
Terrain-only diagonal links are conditional. Never create one at a new wall.
"""

from math import dist

from companion.opponents.production_lanes import apron, footprint, passage
from companion.opponents.rules import PRODUCTION
from companion.opponents.terrain import around, cells
from tools.replay_bots.ground_exits import PRODUCERS, edge, path, ramp_links, routes


def resources(minerals, geysers):
    tiles = {p for m in minerals for p in cells(m, 2, 1)}
    tiles.update(p for g in geysers for p in cells(g, 3))
    return tiles


def swept(trail):
    """Include both off-axis corners as well as endpoints of diagonal steps."""
    previous = None
    for point in trail:
        yield from passage(*point)
        if previous is not None and point[0] != previous[0] and point[1] != previous[1]:
            yield from passage(point[0], previous[1])
            yield from passage(previous[0], point[1])
        previous = point


def rim(positions, center, radius=5):
    return next(
        (p for p in around(center, 2, radius) if p in positions and dist(p, center) <= radius),
        None,
    )


class FieldGrid:
    """Choose stationary reference points before considering construction."""

    def __init__(self, walk, width, height, obstacles, home, other, natural, bases):
        self.walk = walk
        self.width = width
        self.height = height
        self.obstacles = obstacles
        self.links = ramp_links(walk, width, height)
        self.field = self.rally = None
        if other is None:
            return

        parent = self.flood(home, (), radius=5)
        route = list(path(parent, [rim(parent, other)]))
        if not route:
            return
        route.reverse()

        def choose(fraction, low, high):
            for i in sorted(
                range(int(len(route) * low), int(len(route) * high)),
                key=lambda i: abs(i - fraction * len(route)),
            ):
                for point in around(route[i], 2, 5):
                    if (
                        dist(point, home) >= 30
                        and dist(point, natural) >= 19
                        and all(dist(point, b) >= 11 for b in bases)
                        and all(p in parent for p in around(point, 2, 3))
                    ):
                        return point
            return None

        self.field = choose(0.5, 0.4, 0.61)
        self.rally = choose(0.29, 0.17, 0.41)

    def flood(self, origin, occupied, *, radius=0, strict=False, current=None):
        """One reverse search for a complete placement pass, including pending jobs."""
        walk = bytearray(self.walk if current is None else current)
        blocked = self.obstacles.union(occupied)
        for x, y in blocked:
            if 0 <= x < self.width and 0 <= y < self.height:
                walk[y * self.width + x] = 0
        links = {}
        if not strict:
            for a, ends in self.links.items():
                links[a] = tuple(b for b in ends if blocked.isdisjoint(swept((a, b))))
        return routes(walk, self.width, self.height, origin, links, radius=radius)


class ProductionLayout:
    """Reserve witnesses for every surviving access route, not every open tile."""

    def __init__(self, grid, halls, buildings, *, protected=(), current=None, strict=False):
        self.occupied = set(grid.obstacles)
        self.clearance = set()
        self.protected = set(protected)
        self.doors = {}
        self.approaches = {}
        self.missing = set()
        producers = []
        for kind, site in buildings:
            self.occupied.update(footprint(kind, site))
            if kind in PRODUCTION:
                self.clearance.update(apron(site))
            if kind in PRODUCTION or kind in PRODUCERS:
                producers.append(site)
        self.parent = grid.flood(grid.field, self.occupied, current=current, strict=strict)
        self.rally = tuple(path(self.parent, [grid.rally]))
        self.protected.update(swept(self.rally))
        for hall in halls:
            trail = tuple(path(self.parent, [rim(self.parent, hall)]))
            if trail:
                self.approaches[hall] = trail
                self.protected.update(swept(trail))
            else:
                self.missing.add(hall)
        for site in producers:
            trail = self.door(site, set())
            if trail:
                self.doors[site] = trail
                self.protected.update(swept(trail))
            else:
                self.missing.add(site)

    def door(self, site, proposed):
        """The first disk must touch the body. The pad is never an exit."""
        for start in edge(site):
            if start not in self.parent:
                continue
            trail = tuple(path(self.parent, [start]))
            if proposed.isdisjoint(swept(trail)) and self.occupied.isdisjoint(swept(trail)):
                return trail
        return ()

    def allows(self, kind, site, *, compact=False, reserve=False):
        if not self.rally or not self.approaches:
            return False
        proposed = set(footprint(kind, site))
        if not self.occupied.isdisjoint(proposed) or not self.protected.isdisjoint(proposed):
            return False
        if not compact:
            if not self.clearance.isdisjoint(proposed):
                return False
            if kind in PRODUCTION and not self.occupied.isdisjoint(apron(site)):
                return False
        if kind in PRODUCTION or kind in PRODUCERS:
            trail = self.door(site, proposed)
            if not trail:
                return False
            if reserve:
                self.doors[site] = trail
                self.protected.update(swept(trail))
        if reserve:
            self.occupied.update(proposed)
            if kind in PRODUCTION:
                self.clearance.update(apron(site))
        return True
