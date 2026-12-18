"""Allocate the same anchored opening on an archive grid or on the client's start grid."""

from collections import Counter
from dataclasses import dataclass
from math import dist

from .production_lanes import ProductionLanes
from .rules import PRODUCTION, footprint_radius
from .terrain import Point, around, cells, towards
from .tracker import FPS


def pad(point):
    return point[0] + 2.5, point[1] - 0.5


def shape(point, size, addon=False):
    yield from cells(point, size)
    if addon:
        yield from cells(pad(point), 2)


def lanes(terrain, side):
    """Keep routes out, gathering lines and room for every future base."""
    protected = set()
    for b in terrain.bases:
        # A route that starts inside an unbuilt town hall is cut in two once
        # its 5x5 footprint is occupied. Leave a walkable rim for the miners.
        protected.update(cells(b.center, 7))
        for resource in b.minerals + b.gas:
            for n in range(3, round(dist(b.center, resource)) + 1):
                protected.update(cells(towards(b.center, resource, n), 2))
    for path in (side.exit, side.route):
        for point in path:
            if min(dist(point, b.center) for b in (side.home, side.natural)) <= 22:
                protected.update(cells(point, 3))
    return protected


def select_bases(side, pattern):
    """Reserve enough distinct wells for each expansion before placing anything else."""
    needed = Counter(a.base for a in pattern.anchors.values() if a.role == "gas")
    count = max((a.base for a in pattern.anchors.values()), default=0)
    if len(side.home.gas) < needed[0]:
        raise ValueError("This opening needs more gas at the main.")
    chosen = [side.home]
    for slot in range(1, count + 1):
        site = next(
            (b for b in side.expansions if b not in chosen and len(b.gas) >= needed[slot]),
            None,
        )
        if site is None:
            raise ValueError("Not enough accessible expansions with matching gas.")
        chosen.append(site)
    return tuple(chosen)


def production_area(base, side):
    """Use the open side of the mineral arc to leave a route to the workers."""
    if base == side.home and side.ramp:
        return towards(base.center, side.ramp, min(9, dist(base.center, side.ramp) * 0.62))
    return towards(base.center, base.line, -7)


def estimated_power(terrain, point, pylon, *, warp=False):
    """Conservative starting estimate. Actual power and warp-ins need client queries."""
    return dist(pylon, point) <= (6 if warp else 5.75) and (
        terrain.level[terrain.index(point)] <= terrain.level[terrain.index(pylon)] + 5
    )


def estimated_creep(terrain, point, base, size):
    """Favor the interior of a ready Hatchery's creep, away from the growing edge."""
    return (
        dist(point, base.center) <= 9 - size / 2
        and abs(terrain.level[terrain.index(point)] - terrain.level[terrain.index(base.center)])
        <= 5
    )


@dataclass(frozen=True)
class Destinations:
    """Public terrain objectives. No enemy units or structures are assumed."""

    rally: Point
    regroup: Point
    approach: Point
    drop: Point


def destinations(terrain, sites):
    """Stay on connected ground, clear of the actual town hall footprints."""
    home = sites.home
    route = terrain.trail(home, sites.natural)
    attack = terrain.trail(home, sites.enemy_natural)

    def outside(path, base, default):
        return next((p for p in reversed(path) if dist(p, base) >= 6), default)

    regroup = outside(route, sites.natural, sites.rally)
    entry = outside(attack, sites.enemy_natural, sites.enemy)
    aim = towards(sites.enemy, sites.worker_line, 5)
    costs = terrain.routes[home][0]
    landing = next(
        (
            q
            for q in around(aim, 1, 7)
            if terrain.walkable(q) and costs[terrain.index(q)] >= 0 and dist(q, sites.enemy) >= 4
        ),
        entry,
    )
    return Destinations(sites.rally, regroup, entry, landing)


@dataclass(frozen=True)
class Sites:
    home: Point
    enemy: Point
    bases: tuple[Point, ...]
    natural: Point
    enemy_natural: Point
    ramp: Point | None
    rally: Point
    worker_line: Point
    tiles: dict[int, Point]
    powered_by: dict[int, int]

    def apply(self, source, pattern, arena, key, revision):
        """Pass existing production and movement code an opening at this exact spawn."""
        goals = [{**g, "site": self.tiles.get(i)} for i, g in enumerate(source["goals"])]
        if any(
            (g["site"] is None) != (j["site"] is None)
            for g, j in zip(goals, source["goals"], strict=True)
        ):
            raise ValueError("Incomplete adaptive placements.")
        result = {
            **source,
            "adaptive": revision,
            "source_map": source["map_sha256"],
            "map_name": arena,
            "map_sha256": key,
            "origin": self.home,
            "other": self.enemy,
            "goals": goals,
            "opposite_gas": [],
            "signs": (-1, -1),
            "swap": False,
        }
        if "injects" in source:
            result["injects"] = [
                (original[0], self.bases[index])
                for original, index in zip(source["injects"], pattern.injects, strict=True)
            ]
        return result


class Allocator:
    """Assign grid-aligned sites together, so later add-ons and expansions still fit."""

    def __init__(self, plan, pattern, terrain, start, *, blocked=()):
        self.plan = plan
        self.goals = plan["goals"]
        self.pattern = pattern
        self.terrain = terrain
        self.side = terrain.sides[tuple(start)]
        self.enemy = terrain.sides[self.side.enemy.center]
        self.bases = select_bases(self.side, pattern)
        self.blocked = set(blocked)
        self.protected = lanes(terrain, self.side)
        self.used = {}
        self.tiles = {}
        self.power = {}
        self.warped = {}
        self.ready = {0: 0}
        self.pylons = []
        self.wells = set()
        self.routes = terrain.routes[self.side.home.center][0]
        self.loads = {}
        for i, anchor in pattern.anchors.items():
            if anchor.power is not None and anchor.role != "warp":
                size = int(2 * footprint_radius(self.goals[i]["kind"]))
                self.loads.setdefault(anchor.power, []).append((i, size))

    def available(self, p, size, addon=False, *, owner=None):
        """Check static exclusions and all earlier, separately owned reservations."""
        t = self.terrain
        if not t.flat(p, size) or self.routes[t.index(p)] < 0:
            return False
        if addon and not t.flat(pad(p), 2):
            return False
        return all(
            xy not in self.protected
            and xy not in self.blocked
            and (xy not in self.used or self.used[xy] == owner)
            for xy in shape(p, size, addon)
        )

    def targets(self, i, a):
        goal = self.goals[i]
        base = self.bases[a.base]
        aim = production_area(base, self.side)
        if a.role == "ramp" and self.side.ramp:
            distance = min(12, dist(self.side.ramp, base.center) - 3.5)
            aim = towards(base.center, self.side.ramp, max(5, distance))
        elif a.role == "defense":
            if goal["kind"] in {"SPORECRAWLER", "MISSILETURRET"}:
                aim = towards(base.center, base.line, 5)
            else:
                aim = towards(base.center, self.side.enemy.center, 6)
        if a.power is not None:
            ready = [n for n in self.pylons if self.goals[n]["end"] <= goal["start"] + 2 * FPS]
            for n in sorted(ready, key=lambda n: (n != a.power, dist(self.tiles[n], aim))):
                yield self.tiles[n], 7, n
            return
        # A late in-base Command Center needs a clear 5x5 beyond the pads.
        yield aim, 19 if a.role == "macro" and self.plan["race"] == "Terran" else 16, None
        zerg = self.plan["race"] == "Zerg" and a.role != "macro"
        terran = self.plan["race"] == "Terran" and (
            a.role in {"production", "macro"} or goal["kind"] in PRODUCTION
        )
        if zerg or terran:
            # A narrow main can run out of creep, add-on pads or room for a
            # floating CC. Prefer another finished base to blocking the exit.
            for slot, end in self.ready.items():
                if slot != a.base and end <= goal["start"] + (FPS if zerg else 0):
                    yield production_area(self.bases[slot], self.side), 13, None

    def room(self, p, loads):
        """A legal Pylon is little help if the next Gateway and Core cannot fit."""
        taken = set(cells(p, 2))
        layout = []
        for i, size in loads:
            for site in around(p, size, 6):
                if (
                    not taken.isdisjoint(cells(site, size))
                    or not self.available(site, size)
                    or not estimated_power(self.terrain, site, p)
                ):
                    continue
                taken.update(cells(site, size))
                layout.append((i, size, site))
                break
            else:
                break
        return layout

    def candidates(self, i, a, aim, size, search):
        loads = self.loads.get(i)
        if not loads:
            yield from around(aim, size, search)
            return
        # Prefer two spare powered 3x3 sites. Later supply can take one and
        # the worker still has a fallback if SC2 rejects a Gateway or Core.
        # Never reserve the spares or require them for compatibility.
        preferred = (*loads, (None, 3), (None, 3))
        options = []
        for site in around(aim, size, search):
            if not self.available(site, size):
                continue
            layout = self.room(site, preferred)
            options.append((layout, site))
            if len(layout) == len(preferred) or len(options) == 64:
                break
        if options:
            layout, site = max(options, key=lambda x: len(x[0]))
            # Keep those cells for the assigned production. A later Pylon can
            # otherwise take the only available slot before providing power.
            for step, width, pos in layout[: len(loads)]:
                self.used.update(dict.fromkeys(cells(pos, width), step))
                self.tiles[step] = pos
                self.power[step] = i
            yield site

    def choose(self, i, a):
        goal = self.goals[i]
        kind = goal["kind"]
        base = self.bases[a.base]
        if a.shared is not None:
            return self.tiles[a.shared]
        if a.role == "queen":
            return base.center
        if a.role == "town":
            if self.blocked.intersection(cells(base.center, 5)):
                raise ValueError("The expansion is blocked.")
            self.ready.setdefault(a.base, goal["end"])
            return base.center
        if a.role == "gas":
            for p in sorted(base.gas, key=lambda p: (dist(base.center, p), p)):
                if p not in self.wells and not self.blocked.intersection(cells(p, 3)):
                    self.wells.add(p)
                    return p
            raise ValueError("A required geyser is blocked.")
        zerg = self.plan["race"] == "Zerg"
        warp = a.role == "warp"
        size = 1 if warp else int(2 * footprint_radius(kind))
        addon = kind in PRODUCTION
        layout = None
        if self.plan["race"] == "Terran":
            buildings = [("COMMANDCENTER", self.side.home.center)]
            buildings.extend(
                (self.goals[n]["kind"], q)
                for n, q in self.tiles.items()
                if self.pattern.anchors[n].shared is None
            )
            layout = ProductionLanes(buildings, self.terrain.walkable, self.side.rally)
        for aim, search, power in self.targets(i, a):
            for p in self.candidates(i, a, aim, size, search):
                if not self.available(p, size, addon):
                    continue
                if layout and not layout.allows(kind, p):
                    continue
                if a.role == "macro" and (
                    any(dist(p, m) < 6 for m in self.terrain.minerals)
                    or any(dist(p, q) < 7 for q in self.terrain.geysers)
                ):
                    continue
                if (
                    zerg
                    and a.role != "macro"
                    and not any(
                        end <= goal["start"] + FPS
                        and estimated_creep(self.terrain, p, self.bases[j], size)
                        for j, end in self.ready.items()
                    )
                ):
                    continue
                if power is not None and not estimated_power(
                    self.terrain, p, self.tiles[power], warp=warp
                ):
                    continue
                if warp:
                    if self.warped.get(p, -1) > goal["start"]:
                        continue
                    self.warped[p] = goal["end"] + round(2 * FPS)
                else:
                    self.used.update(dict.fromkeys(shape(p, size, addon), i))
                if power is not None:
                    self.power[i] = power
                if kind == "PYLON":
                    self.pylons.append(i)
                return p
        raise ValueError(f"No safe site for {kind.title()} at step {i + 1}.")

    def allocate(self):
        for i, a in sorted(self.pattern.anchors.items()):
            if i not in self.tiles:
                self.tiles[i] = self.choose(i, a)
        return Sites(
            self.side.home.center,
            self.side.enemy.center,
            tuple(b.center for b in self.bases),
            self.side.natural.center,
            self.enemy.natural.center,
            self.side.ramp,
            self.side.rally,
            self.side.enemy.line,
            self.tiles,
            self.power,
        )
