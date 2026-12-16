"""Decisions for a single replay wave and temporary home air defense.

The unit arguments use the observation fields shared by the worker and test
fixtures. Nothing here issues commands, starts a game or imports the SC2 runtime.
"""

from math import cos, dist, sin, tau

from tools.queenbot_opening import SUPPLY
from tools.queenbot_replay import EGGS, FPS

WINDOW = round(100 * FPS)
WORKERS = {"SCV", "MULE", "DRONE", "PROBE"}
GROUND = {"ROACH", "RAVAGER"}
AIR_SUPPORT = {"MEDIVAC", "WARPPRISM", "OVERLORDTRANSPORT", "RAVEN", "VIPER"}


def reinforcements(*, workers, minerals, gas, supply, larvae, lings, banes, nest):
    """Spend only surplus after QueenBot and air defense. Never request new tech."""
    if workers < 30:
        return None
    # A morph only needs one existing Ling and 25/25. Keep a separate
    # reserve for Queens, expansion or supply without waiting for 600.
    if nest and minerals >= 175 and gas >= 75 and lings >= 6 and banes < min(6, lings // 4):
        return "BANELING"
    if (
        minerals >= (600 if workers < 50 else 350)
        and supply >= 5
        and larvae >= 3
        and lings + banes < 40
    ):
        return "ZERGLING"
    return None


def visible(unit):
    return (
        unit.is_visible
        and not unit.is_memory
        and not unit.is_snapshot
        and not unit.is_hallucination
        and unit.is_ready
        and (not unit.is_cloaked or unit.is_revealed)
    )


def aircraft(unit):
    return (
        unit.is_flying
        and not unit.is_structure
        and (unit.can_attack_air or unit.can_attack_ground or unit.type_id.name in AIR_SUPPORT)
    )


def center(units):
    return tuple(sum(u.position[i] for u in units) / len(units) for i in (0, 1))


def flight_clearance(start, end, point):
    """Distance from a possible defender position to this part of the flight."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    if not (dx or dy):
        return dist(point, start)
    dot = (point[0] - start[0]) * dx + (point[1] - start[1]) * dy
    along = max(0, min(1, dot / (dx * dx + dy * dy)))
    return dist(point, (start[0] + dx * along, start[1] + dy * along))


def raid_approach(start, main, natural, minerals, allowed, avoid=()):
    """Route around neutral base geometry and any defenders visible to the flyer."""
    options = []
    for i in range(24):
        angle = tau * i / 24
        point = minerals[0] + 24 * cos(angle), minerals[1] + 24 * sin(angle)
        if not allowed(point):
            continue
        # Favor a side that clears both bases, then the shorter flight.
        score = (
            min(16, flight_clearance(start, point, main))
            + min(18, flight_clearance(start, point, natural))
            + min(16, flight_clearance(point, minerals, natural))
            + 2 * flight_clearance(point, minerals, main)
            - 0.15 * dist(point, start)
        )
        for threat in avoid:
            score -= max(0, 14 - flight_clearance(start, point, threat))
            score -= max(0, 14 - flight_clearance(point, minerals, threat))
        options.append((score, point))
    return max(options)[1] if options else None


def world_xy(point):
    """Ares pathfinding can return NumPy grid indices. Emit ordinary numbers for SC2 and JSON."""
    x, y = point
    return float(x), float(y)


def ground_target(origin, enemies, focus=None):
    """Prioritize nearby defenders, then workers, then buildings."""
    return min(
        (e for e in enemies if not e.is_flying and dist(origin, e.position) <= 11),
        key=lambda e: (
            1 if e.type_id.name in WORKERS else 0 if e.can_attack_ground else 2,
            e.tag != focus,
            dist(origin, e.position) - e.radius,
            e.health,
            e.tag,
        ),
        default=None,
    )


def bile_aim(caster, target):
    """A Ravager can stop in attack range just outside Bile range of a large building's center."""
    distance = dist(caster.position, target.position)
    if distance <= 8.75:
        return target.position
    if target.is_structure and distance - 8.75 < target.radius - 0.5:
        return tuple(
            a + (b - a) * 8.75 / distance
            for a, b in zip(caster.position, target.position, strict=True)
        )
    return None


def bile_target(caster, enemies, friends, pending):
    """Favor stationary targets. Leave room for allied units and other casts."""
    return min(
        (
            e
            for e in enemies
            if (point := bile_aim(caster, e)) is not None
            and all(dist(point, u.position) > u.radius + 1.5 for u in friends)
            and all(dist(point, p) > 1.5 for p in pending)
        ),
        key=lambda e: (
            not e.is_structure,
            not e.can_attack_ground,
            -e.radius,
            dist(caster.position, e.position),
            e.tag,
        ),
        default=None,
    )


def ground_wave(jobs, through):
    """Keep earlier Roaches at home only when later morphs need them.

    A long import can contain several more rounds of Roaches. Include the
    morph cycle already underway when the group moved out, then count the
    largest shortfall of morph parents before reinforcements can hatch.
    """
    if through is None:
        return jobs, 0
    boundary = max(
        [through] + [j.goal.end for j in jobs if j.kind == "RAVAGER" and j.goal.start <= through]
    )
    wave = [j for j in jobs if j.goal.end <= boundary]
    later = sorted(
        (j.goal.start, 1) if j.kind == "RAVAGER" else (j.goal.end, -1)
        for j in jobs
        if j.goal.end > boundary
    )
    reserve = needed = 0
    for _, change in later:
        needed += change
        reserve = max(reserve, needed)
    return wave, reserve


class GroundApproach:
    """Keep attack-move until the group stops making progress out on the map."""

    def __init__(self):
        self.anchor = None
        self.waypoint = None
        self.since = 0
        self.goal = None

    def advance(self, loop, position, goal, path):
        # A squad can reach the natural by a different path. Do not send it
        # back to an old detour after the objective advances to the main.
        if goal != self.goal:
            self.goal = goal
            self.waypoint = None
            self.anchor = None
        if dist(position, goal) < 18:
            self.waypoint = None
            self.anchor = None
            return goal
        if self.waypoint is not None and dist(position, self.waypoint) < 3:
            self.waypoint = None
            self.anchor = None
        if self.anchor is None or dist(position, self.anchor) >= 3:
            self.since = loop
            self.anchor = position
        elif loop - self.since >= 2.5 * FPS:
            # A long attack-move can repeatedly end on the same side of a
            # mineral wall. Ask for a reachable intermediate tile only then.
            self.since = loop
            self.waypoint = next((point for point in path() if dist(position, point) >= 14), None)
        return self.waypoint or goal


class FirstWave:
    """Bind the attack to confirmed products once. Never recruit replacements."""

    def __init__(self, jobs, *, dispatch=0, prefer_air=False, through=None):
        self.dispatch = dispatch
        self.reserve = 0
        air = [j for j in jobs if j.kind == "MUTALISK"]
        ground = [j for j in jobs if j.kind in GROUND]
        # A pair of early defensive Roaches should not consume a Muta opening.
        self.raid = bool(air) and (prefer_air or sum(j.kind == "ROACH" for j in ground) < 3)
        if self.raid:
            first = min(j.goal.end for j in air)
            self.jobs = [j for j in air if j.goal.end <= first + round(8 * FPS)]
        else:
            self.jobs, self.reserve = ground_wave(ground, through)
        self.tags = frozenset()
        self.phase = "waiting" if self.jobs else "off"
        self.base = 0
        self.empty_since = None
        self.started = None

    def expired(self, loop, handoff):
        # A recorded departure can be later than the production cutoff.
        # Bound travel from launch as the other race controllers do.
        return loop >= max(handoff, self.started or 0) + WINDOW

    def rally_tags(self, loop):
        """Gather confirmed ground units as later batches and morphs finish."""
        if (
            self.phase != "waiting"
            or self.raid
            or not self.dispatch
            or loop < self.dispatch - 22 * FPS
        ):
            return set()
        return {j.tag for j in self.jobs if j.done is not None}

    def launch(self, loop, units, *, home=None):
        if (
            self.phase != "waiting"
            or loop < self.dispatch
            or any(j.done is None for j in self.jobs)
        ):
            return False
        products = {j.tag for j in self.jobs}
        kinds = {"MUTALISK"} if self.raid else GROUND
        if self.reserve:
            at_home = sorted(
                (u for u in units if u.tag in products and u.type_id.name == "ROACH"),
                key=lambda u: (dist(home, u.position) if home is not None else 0, u.tag),
            )
            products.difference_update(u.tag for u in at_home[: self.reserve])
        self.tags = frozenset(
            u.tag for u in units if u.tag in products and u.type_id.name in kinds and u.is_ready
        )
        self.started = loop
        self.phase = "rally" if self.tags else "off"
        return bool(self.tags)

    def advance(self, loop, group, outmatched):
        if not group:
            self.phase = "off"
        elif (
            outmatched
            or len(group) * 2 <= len(self.tags)
            or sum(u.health_percentage for u in group) < len(group) * 0.55
        ):
            self.phase = "return"
        elif self.phase == "rally":
            midpoint = center(group)
            # Ground units may converge on opposite edges of the natural
            # Hatchery. Give them time to group, then allow its footprint.
            radius = 6.5 if not self.raid and loop - self.started >= 12 * FPS else 4
            if all(dist(midpoint, u.position) <= radius for u in group):
                self.phase = "raid" if self.raid else "push"
            elif loop - self.started >= 25 * FPS:
                self.phase = "return"

    def redirect(self):
        self.empty_since = None
        if self.base:
            self.phase = "return"
        else:
            self.base = 1

    def raid_target(self, loop, group, enemies, destination):
        """Switch mineral lines on contact with anti-air or after clearing one."""
        danger = [e for e in enemies if e.can_attack_air or e.type_id.name == "BUNKER"]
        for e in danger:
            radius = (7 if e.type_id.name == "BUNKER" else e.air_range) + e.radius + 4
            if any(dist(e.position, u.position) <= radius for u in group):
                self.redirect()
                return None, e
            if dist(e.position, destination) <= radius:
                self.redirect()
                return None, None
        origin = center(group)
        worker = min(
            (
                e
                for e in enemies
                if e.type_id.name in WORKERS
                and dist(e.position, destination) <= 10
                and dist(e.position, origin) <= 11
            ),
            key=lambda e: (e.health, dist(e.position, origin), e.tag),
            default=None,
        )
        if worker or dist(origin, destination) > 5:
            self.empty_since = None
        elif self.empty_since is None:
            self.empty_since = loop
        elif loop - self.empty_since >= 2 * FPS:
            self.redirect()
        return worker, None


class AirDefense:
    """Remember recent sightings for production. Only intercept visible threats at home."""

    def __init__(self):
        self.seen = {}
        self.sent = 0
        self.target = None
        self.anchor = None
        self.post = None
        self.previous = {}

    def forget(self, dead):
        # A death notification can last for just one SC2 observation.
        for tag in dead:
            self.seen.pop(tag, None)
            self.previous.pop(tag, None)

    def observe(self, loop, enemies, dead, homes):
        self.forget(dead)
        threats = [e for e in enemies if e.tag not in dead and aircraft(e)]
        self.seen.update((e.tag, loop) for e in threats)
        self.seen = {tag: last for tag, last in self.seen.items() if loop - last <= round(35 * FPS)}
        previous = self.previous
        self.previous = {e.tag: e.position for e in threats}
        self.post = self.target = None
        closest = min(
            (
                (dist(h, e.position), e.tag, h, e)
                for e in threats
                for h in homes
                if dist(h, e.position) <= 24
                or (
                    e.tag in previous
                    and dist(h, e.position) <= 48
                    and dist(h, previous[e.tag]) > dist(h, e.position) + 0.1
                )
            ),
            key=lambda x: (x[0], x[1]),
            default=None,
        )
        if not closest:
            return None
        distance, tag, self.anchor, unit = closest
        if distance <= 24:
            self.target = tag
            return unit
        # Get in front of an approach without chasing distant aircraft.
        self.post = tuple(
            a + (b - a) * 16 / distance for a, b in zip(self.anchor, unit.position, strict=True)
        )
        return None

    def can_train(self, opening, *, spire, minerals, gas, supply, larvae, price):
        if not spire or not self.seen or self.sent >= 2:
            return False
        # A spare Egg must never take credit for an outstanding replay goal.
        if any(j.kind == "CORRUPTOR" and j.done is None for j in opening.book.jobs):
            return False
        # Reserve even unstarted worker jobs, same-frame purchases, and a
        # QueenBot supply/worker buffer. Be conservative about future income.
        for j in opening.book.jobs:
            if j.done is None and j.started is None:
                cost = opening.costs[j.kind]
                minerals -= cost.minerals
                gas -= cost.vespene
                supply -= SUPPLY.get(j.kind, 0)
                larvae -= int(j.kind in EGGS)
        return (
            minerals >= price.minerals + 100
            and gas >= price.vespene
            and supply >= SUPPLY["CORRUPTOR"] + 2
            and larvae >= 2
        )
