"""Two-tile access for Terran ground production, including future add-ons."""

from collections import deque

from .rules import PRODUCTION, footprint_radius
from .terrain import around, cells


def apron(site):
    """The full 5x3 producer and add-on envelope plus two tiles of clearance."""
    return cells((site[0] + 1, site[1]), 9, 7)


def footprint(kind, site):
    if kind in PRODUCTION:
        return cells((site[0] + 1, site[1]), 5, 3)
    return cells(site, int(footprint_radius(kind) * 2))


def passage(x, y):
    """Ground occupied by a 2x2 mover centered at a grid intersection."""
    return ((x - 1, y - 1), (x - 1, y), (x, y - 1), (x, y))


def neighbors(point):
    x, y = point
    return ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))


def exits(site):
    # A two-cell front beside the producer, including the edge of its add-on.
    x, y = int(site[0]), int(site[1])
    for i in range(x, x + 4):
        yield i, y - 2
        yield i, y + 3
    for j in (y, y + 1):
        yield x - 2, j
        yield x + 5, j


class ProductionLanes:
    """Reserve one connected path for each producer before placing another building."""

    def __init__(self, buildings, walkable=None, rally=None):
        self.occupied = set()
        self.protected = set()
        self.routes = set()
        producers = []
        for kind, site in buildings:
            self.occupied.update(footprint(kind, site))
            if kind in PRODUCTION:
                producers.append(site)
                self.protected.update(apron(site))
        self.walkable = walkable
        self.frontier = deque()
        self.reached = {}
        if walkable and rally is not None:
            start = next(
                (
                    p
                    for p in around(rally, 2, 5)
                    if self.open(p) and any(self.open(q) for q in neighbors(p))
                ),
                None,
            )
            if start is not None:
                self.routes.update(passage(*start))
                self.frontier.append((start, None))
                self.visited = {start}
                for site in producers:
                    self.routes.update(self.route(site))
                self.protected.update(self.routes)

    def open(self, point):
        tiles = passage(*point)
        return self.occupied.isdisjoint(tiles) and all(map(self.walkable, tiles))

    def route(self, site):
        """Share a lazy flood from the exit across every candidate in one placement pass."""
        ends = set(exits(site))
        goal = min(
            (point for point in ends if point in self.reached),
            key=lambda p: self.reached[p][0],
            default=None,
        )
        while self.frontier and goal is None:
            point, previous = self.frontier.popleft()
            self.reached[point] = len(self.reached), previous
            for other in neighbors(point):
                if other not in self.visited:
                    self.visited.add(other)
                    if self.open(other):
                        self.frontier.append((other, point))
            if point in ends:
                goal = point
        while goal is not None:
            yield from passage(*goal)
            goal = self.reached[goal][1]

    def allows(self, kind, site, *, compact=False):
        """Compact replay repairs may share clearance, never a footprint or exit."""
        if compact and (kind not in PRODUCTION or not self.routes):
            return False
        protected = self.routes if compact else self.protected
        proposed = set(footprint(kind, site))
        if not protected.isdisjoint(proposed) or not self.occupied.isdisjoint(proposed):
            return False
        if kind not in PRODUCTION:
            return True
        if not compact and not self.occupied.isdisjoint(apron(site)):
            return False
        if not self.walkable:
            return True
        # The path is computed on the pre-construction grid. Reject a route
        # that would pass through the new building or its future add-on.
        path = set(self.route(site))
        return bool(path) and proposed.isdisjoint(path)
