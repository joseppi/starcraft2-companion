"""Base locations and ground routes shared by offline preparation and the Ares worker.

Coordinates are world (x, y). Grids use lower-left origin, row-major tiles.
An archive supplies estimates. In a game the worker uses its own observed grids.
"""

from collections import deque
from dataclasses import dataclass, replace
from functools import cached_property, lru_cache
from math import dist, floor

Point = tuple[float, float]


@dataclass(frozen=True)
class Base:
    center: Point
    minerals: tuple[Point, ...]
    gas: tuple[Point, ...]

    @property
    def line(self):
        return tuple(sum(axis) / len(axis) for axis in zip(*self.minerals, strict=True))


@dataclass(frozen=True)
class Side:
    home: Base
    enemy: Base
    expansions: tuple[Base, ...]
    ramp: Point | None
    rally: Point
    exit: tuple[Point, ...]
    route: tuple[Point, ...]

    @property
    def natural(self):
        return self.expansions[0]

    @property
    def third(self):
        return self.expansions[1]


def cells(point, width, height=None):
    """Integer tile indexes for a grid-aligned footprint."""
    height = height or width
    x, y = floor(point[0] - width / 2), floor(point[1] - height / 2)
    for row in range(y, y + height):
        for col in range(x, x + width):
            yield col, row


def grid_point(xy, size):
    offset = 0.5 if size % 2 else 0
    return tuple(round(n - offset) + offset for n in xy)


def around(xy, size, limit):
    """Visit each site once, outward in order of distance on the correct building grid."""
    x, y = grid_point(xy, size)
    for dx, dy in offsets(limit):
        yield (x + dx, y + dy)


def towards(start, target, distance):
    length = dist(start, target)
    if not length:
        return start
    return tuple(a + (b - a) * distance / length for a, b in zip(start, target, strict=True))


@lru_cache(maxsize=32)
def offsets(limit):
    r = range(-limit, limit + 1)
    return sorted(
        ((x, y) for x in r for y in r if x * x + y * y <= limit * limit),
        key=lambda p: p[0] * p[0] + p[1] * p[1],
    )


@dataclass(eq=False)
class Terrain:
    width: int
    height: int
    walk: bytes
    build: bytes
    level: tuple[int, ...]
    starts: tuple[Point, Point]
    bases: tuple[Base, ...]
    ramps: tuple[Point, ...]
    minerals: tuple[Point, ...] = ()
    geysers: tuple[Point, ...] = ()
    bounds: tuple[int, int, int, int] | None = None
    rich_geysers: frozenset[Point] = frozenset()

    def __post_init__(self):
        if (
            not 16 <= self.width <= 256
            or not 16 <= self.height <= 256
            or {len(self.walk), len(self.build), len(self.level)} != {self.width * self.height}
            or len(self.starts) != 2
            or len(set(self.starts)) != 2
            or not set(self.starts) <= {b.center for b in self.bases}
            or not all(self.contains(b.center) and b.minerals for b in self.bases)
        ):
            raise ValueError("This map needs two known resource starts and complete terrain data.")

    def contains(self, point):
        return 0 <= point[0] < self.width and 0 <= point[1] < self.height

    def playable(self, point):
        """Air routes may cross cliffs, but must remain inside the playable rectangle."""
        if not self.bounds:
            return self.walkable(point)
        left, bottom, right, top = self.bounds
        return left <= point[0] < right and bottom <= point[1] < top

    def index(self, point):
        return int(point[1]) * self.width + int(point[0])

    def center(self, index):
        y, x = divmod(index, self.width)
        return x + 0.5, y + 0.5

    def flat(self, point, size):
        if grid_point(point, size) != tuple(point) or not self.contains(point):
            return False
        height = self.level[self.index(point)]
        for xy in cells(point, size):
            if not self.contains(xy):
                return False
            i = self.index(xy)
            if not self.build[i] or abs(self.level[i] - height) > 5:
                return False
        return True

    def walkable(self, point):
        return self.contains(point) and bool(self.walk[self.index(point)])

    def approach(self, point, radius=5):
        """The observed grid may already contain the starting town hall."""
        return next((p for p in around(point, 1, radius) if self.walkable(p)), None)

    def distances(self, point):
        """Cardinal flood to rank expansion access and keep continuous exit lanes."""
        start = self.approach(point)
        if not start:
            raise ValueError("No accessible ground at the starting base.")
        first = self.index(start)
        costs = [-1] * len(self.walk)
        costs[first] = 0
        paths = [-1] * len(costs)
        todo = deque([first])
        width = self.width
        while todo:
            i = todo.popleft()
            for step in (1, -1, width, -width):
                j = i + step
                if (
                    0 <= j < len(costs)
                    and costs[j] == -1
                    and self.walk[j]
                    and (abs(step) != 1 or i // width == j // width)
                    and abs(self.level[i] - self.level[j]) < 32
                ):
                    costs[j] = costs[i] + 1
                    paths[j] = i
                    todo.append(j)
        return costs, paths

    @cached_property
    def routes(self):
        return {p: self.distances(p) for p in self.starts}

    def trail(self, start, end):
        costs, parent = self.routes[start]
        landing = self.gas_access(start, end) if end in self.geysers else self.approach(end)
        if not landing or costs[self.index(landing)] < 0:
            return ()
        path = []
        i = self.index(landing)
        while i >= 0:
            path.append(self.center(i))
            i = parent[i]
        return tuple(reversed(path))

    def gas_access(self, start, point):
        """A worker can build from any connected edge of the 3x3 geyser."""
        costs = self.routes[start][0]
        # The nearest empty cell can be an isolated pocket behind a cliff.
        around_well = (
            self.center(self.index(cell))
            for cell in cells(point, 5)
            if self.walkable(cell)
            and max(abs(cell[i] + 0.5 - point[i]) for i in (0, 1)) == 2
            and abs(self.level[self.index(cell)] - self.level[self.index(point)]) <= 5
            and costs[self.index(cell)] >= 0
        )
        return min(around_well, key=lambda p: costs[self.index(p)], default=None)

    def sector(self, start):
        start = tuple(start)
        home = next((b for b in self.bases if b.center == start), None)
        if not home or start not in self.starts:
            raise ValueError("Adaptive needs a known spawn on the selected map.")
        enemy = next(b for b in self.bases if b.center in self.starts and b is not home)
        route = self.trail(start, enemy.center)
        if not route:
            raise ValueError("No clear ground route between the starts on this map.")

        def reachable(base):
            return replace(base, gas=tuple(p for p in base.gas if self.gas_access(start, p)))

        home = reachable(home)
        choices = []
        for b in self.bases:
            if b.center in self.starts or not self.flat(b.center, 5):
                continue
            path = self.trail(start, b.center)
            if not path or dist(b.center, start) > dist(b.center, enemy.center):
                continue
            choices.append((len(path) + dist(start, b.center), reachable(b)))
        if len(choices) < 2:
            raise ValueError("No reachable natural and third with room for a town hall.")
        choices.sort(key=lambda t: (t[0], t[1].center))
        natural = choices[0][1]
        rest = sorted(
            choices[1:],
            key=lambda t: (t[0] + 0.5 * dist(natural.center, t[1].center), t[1].center),
        )
        exit_path = self.trail(start, natural.center)
        ramp = min(
            (
                p
                for p in self.ramps
                if dist(p, start) <= 28 and min(dist(p, q) for q in exit_path) <= 6
            ),
            key=lambda p: dist(p, start),
            default=None,
        )
        rally = next((p for p in exit_path if dist(p, start) >= 7), exit_path[-1])
        return Side(home, enemy, (natural, *(b for _, b in rest)), ramp, rally, exit_path, route)

    @cached_property
    def sides(self):
        return {p: self.sector(p) for p in self.starts}
