"""Static travel estimates for the map selected in Custom Match."""

from dataclasses import dataclass
from hashlib import sha256
from heapq import heappop, heappush
from math import dist, inf, sqrt
from xml.etree import ElementTree

from companion.map_preview import load
from companion.opponents.atlas import approximate
from companion.opponents.terrain import Point


@dataclass(frozen=True)
class Leg:
    tiles: float
    path: tuple[Point, ...]


def paths(board, start, targets):
    """Eight-way paths along the starting terrain, with no diagonal cliff shortcuts."""
    w, walk, heights = board.width, board.walk, board.level
    if not board.walkable(start):
        return {}
    first = board.index(start)
    costs = {first: 0.0}
    parents = {first: None}
    todo = [(0.0, first)]
    pending = {board.index(p): p for p in targets if board.walkable(p)}
    result = {}
    while todo and pending:
        cost, i = heappop(todo)
        if costs[i] != cost:
            continue
        if i in pending:
            path = []
            j = i
            while j is not None:
                path.append(board.center(j))
                j = parents[j]
            result[pending.pop(i)] = Leg(cost, tuple(reversed(path)))
        x = i % w
        z = heights[i]
        for dx, dy, length in STEPS:
            j = i + dx + dy * w
            alt = cost + length
            if (
                not 0 <= x + dx < w
                or not 0 <= j < len(walk)
                or not walk[j]
                or alt >= costs.get(j, inf)
                or abs(heights[j] - z) >= 32
            ):
                continue
            if (
                dx
                and dy
                and any(
                    not walk[k] or abs(heights[k] - z) >= 32 or abs(heights[k] - heights[j]) >= 32
                    for k in (i + dx, i + dy * w)
                )
            ):
                continue
            costs[j] = alt
            parents[j] = i
            heappush(todo, (alt, j))
    return result


STEPS = tuple((x, y, sqrt(2) if x and y else 1) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y)


@dataclass(frozen=True)
class Routes:
    bounds: tuple[int, int, int, int]
    ground: tuple[Leg, ...]
    air: tuple[Leg, ...]
    natural: tuple[Leg, ...]
    third: tuple[Leg, ...]


class SpawnPair:
    """Read the same neutral grid from the perspective of two starts.

    The placement atlas is strictly 1v1. Limit *only* its start markers in memory.
    Resources, blockers, the original preview and actual game setup stay untouched.
    """

    def __init__(self, archive, pair):
        self.archive = archive
        objects = ElementTree.fromstring(archive.read_file("Objects"))
        for marker in list(objects):
            if marker.get("Type") == "StartLoc" and position(marker) not in pair:
                objects.remove(marker)
        self.objects = ElementTree.tostring(objects)

    def read_file(self, key):
        return self.objects if key == "Objects" else self.archive.read_file(key)


def position(marker):
    x, y = map(float, marker.get("Position", "").split(",")[:2])
    return x, y


def boards(archive, count):
    if count == 2:
        return (approximate(archive),)
    if count != 4:
        raise ValueError("No map guide for this start layout.")
    points = [
        position(m)
        for m in ElementTree.fromstring(archive.read_file("Objects"))
        if m.tag == "ObjectPoint" and m.get("Type") == "StartLoc"
    ]
    if len(set(points)) != 4 or len(points) != 4:
        raise ValueError("Ambiguous start markers.")
    # Rank candidate expansions relative to a distant opponent on each side.
    a = points.pop(0)
    b = max(points, key=lambda p: dist(a, p))
    points.remove(b)
    return tuple(approximate(SpawnPair(archive, pair)) for pair in ((a, b), points))


def expansions(boards, starts):
    """Show one plausible natural and third, only when available at every start."""
    natural, third = [], []
    for board in boards:
        for start, side in board.sides.items():
            n, t = side.natural.center, side.third.center
            if any(dist(p, s) < 6 for p in (n, t) for s in starts):
                return (), ()
            natural.append(paths(board, start, (n,))[n])
            third.append(paths(board, n, (t,))[t])
    return tuple(natural), tuple(third)


def routes(boards):
    """Measure each possible pair once. Never show a partial range as the full one."""
    board = boards[0]
    starts = [p for grid in boards for p in grid.starts]
    pairs = []
    for i, start in enumerate(starts[:-1]):
        others = starts[i + 1 :]
        legs = paths(board, start, others)
        if len(legs) != len(others) or any(leg.tiles == 0 for leg in legs.values()):
            raise ValueError("No complete set of starting routes.")
        for end in others:
            pairs.append((legs[end], Leg(dist(start, end), (start, end))))
    pairs.sort(key=lambda pair: pair[0].tiles)
    ground, air = zip(*pairs, strict=True)
    try:
        natural, third = expansions(boards, starts)
    except (ValueError, KeyError):
        natural, third = (), ()
    return Routes(board.bounds, ground, air, natural, third)


class MapReader:
    """Run on the serialized preview job. Keep only the most recent map, without its archive."""

    def __init__(self):
        self.last = None
        self.result = None

    def read(self, data):
        key = sha256(data).digest()
        if self.last != key:
            info, archive = load(data)
            try:
                lines = routes(boards(archive, info.spawns))
            except (ValueError, KeyError, TypeError, IndexError, OSError, ElementTree.ParseError):
                # The image and direct distance are still useful without a ground grid.
                lines = None
            self.last, self.result = key, (info, lines)
        return self.result


# Base movement speeds from SC2 build 98745, converted to Faster seconds.
# Compare ordinary movement. Cliff jumpers, teleports, boosts and upgrades
# would all need a different route or a specific player's orders.
GROUND = {
    "Marine": 3.15,
    "Marauder": 3.15,
    "Hellion": 5.95,
    "Hellbat": 3.15,
    "Siege Tank": 3.15,
    "Widow Mine": 3.94,
    "Ghost": 3.94,
    "Thor": 2.63,
    "Cyclone": 4.73,
    "Zealot": 3.15,
    "Stalker": 4.13,
    "Adept": 3.5,
    "Sentry": 3.5,
    "High Templar": 2.82,
    "Immortal": 3.15,
    "Dark Templar": 3.94,
    "Archon": 3.94,
    "Disruptor": 3.15,
    "Zergling": 4.13,
    "Baneling": 3.5,
    "Roach": 3.15,
    "Ravager": 3.85,
    "Hydralisk": 3.15,
    "Ultralisk": 4.13,
    "Lurker": 4.13,
    "Infestor": 3.15,
    "Swarm Host": 3.15,
}
AIR = {
    "Medivac": 3.5,
    "Viking": 3.85,
    "Banshee": 3.85,
    "Liberator": 4.73,
    "Battlecruiser": 2.63,
    "Raven": 4.13,
    "Warp Prism": 4.13,
    "Oracle": 5.6,
    "Phoenix": 5.95,
    "Void Ray": 3.85,
    "Carrier": 2.63,
    "Tempest": 3.15,
    "Mothership": 2.25,
    "Observer": 2.82,
    "Mutalisk": 5.6,
    "Corruptor": 4.73,
    "Overseer": 2.63,
    "Viper": 4.13,
    "Brood Lord": 2.24,
}
EXAMPLES = {
    "Terran": ("Marine", "Medivac", "SCV"),
    "Protoss": ("Zealot", "Oracle", "Probe"),
    "Zerg": ("Zergling", "Mutalisk", "Drone"),
}


def examples(opening):
    """Prefer units in the chosen benchmark, with explicit race examples for missing roles."""
    walk, fly, worker = EXAMPLES[opening.race if opening else "Terran"]
    army = sorted(opening.army, key=lambda a: -a[1]) if opening else ()
    walk = next((name for name, count in army if name in GROUND and count), walk)
    fly = next((name for name, count in army if name in AIR and count), fly)
    return walk, fly, worker


def span(values):
    rounded = [round(x) for x in values]
    low, high = min(rounded), max(rounded)
    return str(low) if low == high else f"{low}–{high}"


# Outer thirds of the nine 5.0.17 ladder maps. One median per map, rounded
# to tiles. Leave ties that straddle a boundary (30 to the natural) unmarked.
def route_length(legs, short, long):
    distances = [round(leg.tiles) for leg in legs]
    if max(distances) <= short:
        return "Short"
    if min(distances) >= long:
        return "Long"
    return ""


def expansion_note(routes, worker):
    for legs, low, high, site in (
        (routes.natural, 29, 35, "natural"),
        (routes.third, 32, 37, "third"),
    ):
        length = route_length(legs, low, high)
        if length:
            return f"{worker}  ·  {length} walk to {site}"
    return f"{worker} travel  ·  Possible bases"
