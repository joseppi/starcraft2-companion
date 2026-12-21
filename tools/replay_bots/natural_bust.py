"""Private experiment for a forward Ling–Bane attack on the enemy natural."""

from dataclasses import dataclass
from math import atan2, cos, dist, pi, sin

from companion.opponents.tracker import FPS
from tools.replay_bots.ling_bane import LingBaneAllIn, Wall, committed_build, threatens
from tools.replay_bots.pressure import incapacitated, targetable
from tools.replay_bots.zerg_squads import RADIUS, minimum


@dataclass(frozen=True, slots=True)
class NaturalWave:
    start: int
    ready: int
    size: int
    escort: int


class MorphDonors:
    """Rotate unavailable Lings without exhausting the army in one update."""

    def __init__(self):
        self.denied = set()
        self.failures = 0
        self.reset_at = 0

    def reject(self, tag, now):
        self.denied.add(tag)
        self.failures += 1
        self.reset_at = now + round(4 * FPS)
        return now + 22 if self.failures < 4 else self.reset_at

    def candidates(self, units, jobs, now):
        claimed = {j.actor for j in jobs if j.kind == "BANELING" and j.done is None}
        free = [u for u in units if u.tag not in claimed]
        fresh = [u for u in free if u.tag not in self.denied]
        if fresh or now < self.reset_at:
            return fresh
        self.denied.clear()
        return free


def natural_wave(plan):
    """Validate a requested drill from our own Opening, never infer an enemy wall."""
    move = plan.get("move") or {}
    if (
        plan["race"] != "Zerg"
        or plan.get("against") != "Terran"
        or plan["style"] != "Timing"
        or plan["cutoff"] < round(270 * FPS)
        or move.get("intent") != "speed"
        or move.get("group", 0) < 16
        or "loop" not in move
        or committed_build(plan)
    ):
        return None
    goals = plan["goals"]
    kinds = {g["kind"] for g in goals}
    if not {"ZERGLINGMOVEMENTSPEED", "BANELINGNEST", "DRONE", "ZERGLING", "BANELING"} <= kinds:
        return None
    if kinds & {"LAIR", "ROACHWARREN", "ROACH", "HYDRALISKDEN", "SPIRE", "NYDUSNETWORK"}:
        return None
    if not 1 <= sum(g["count"] for g in goals if g["kind"] == "HATCHERY") <= 2:
        return None

    lings = [g for g in goals if g["kind"] == "ZERGLING"]
    banes = [g for g in goals if g["kind"] == "BANELING"]
    start = min(g["start"] for g in banes)
    first = [g for g in banes if g["start"] <= start + FPS]
    ready = max(g["end"] for g in first)
    size = sum(g["count"] for g in first)
    last_drone = max(g["end"] for g in goals if g["kind"] == "DRONE")
    # A recorded selection may include moving donors and unfinished morphs.
    # Count distinct available fighters by subtracting every morph already paid for.
    escort = sum(g["count"] for g in lings if g["end"] <= ready) - sum(
        g["count"] for g in banes if g["start"] <= ready
    )
    if (
        size < 6
        or len(first) == len(banes)
        or min(g["end"] for g in goals if g["kind"] == "BANELINGNEST") > start
        or min(g["end"] for g in goals if g["kind"] == "ZERGLINGMOVEMENTSPEED") > ready
        or sum(g["count"] for g in lings if g["end"] <= start) < size
        or abs(move["loop"] - start) > 6 * FPS
        or not min(g["end"] for g in lings) < last_drone <= start - 12 * FPS
        or escort < 16
        or sum(g["count"] for g in lings if g["end"] > ready) < 8
    ):
        return None
    return NaturalWave(start, ready, size, min(24, escort))


class BlockedReinforcements:
    """Keep local orders separate from the fight beyond the natural."""

    def __init__(self, depot):
        self.wall = Wall(depot.tag, depot.position)
        self.hold = None
        self.can_breach = False
        self.covered_by = {}
        self.check_at = 0
        self.attacking = set()
        self.attempted = set()
        self.until = 0
        self.open_since = None
        self.retry_at = {}

    def send(self, motion, now, unit, action, target):
        key = action, getattr(target, "tag", target)
        same = motion.last.get(unit.tag) == key
        if same and not unit.is_idle:
            return
        # A move out of fog must not reset the attack cooldown.
        if (same or action == "attack") and now < self.retry_at.get((unit.tag, action), 0):
            return
        if motion.send(unit, action, target):
            self.retry_at[unit.tag, action] = now + round(2 * FPS)

    def retreats(self, natural, front):
        # Sample the exterior arc inside the ten-tile tracking radius.
        site = self.wall.position
        outward = atan2(site[1] - natural[1], site[0] - natural[0])
        points = []
        for step in range(-5, 6):
            angle = outward + step * pi / 12
            points.append(type(site)((site[0] + 9.5 * cos(angle), site[1] + 9.5 * sin(angle))))
        return sorted(points, key=lambda p: dist(front, p))

    def regroup(self, squad, now, group, depot):
        def safe(point):
            return squad.safe(point) and not any(threatens(e, point) for e in squad.observed)

        site = self.wall.position
        origin = squad.ai.mediator.get_own_nat
        close = site.towards(origin, RADIUS)
        # Remember only the last positions we need to see again. A defender
        # leaving sight during the retreat is not evidence the route is safe.
        can_recheck = depot is not None and squad.ai.is_visible(close)
        if self.covered_by and can_recheck:
            self.covered_by = {
                tag: p for tag, p in self.covered_by.items() if not squad.ai.is_visible(p)
            }
        for enemy in squad.observed:
            if threatens(enemy, close):
                self.covered_by[enemy.tag] = enemy.position
            else:
                self.covered_by.pop(enemy.tag, None)

        holding = self.hold is not None and safe(self.hold)
        if now < self.check_at and (self.hold is None or holding):
            return
        self.check_at = now + round(2 * FPS)
        if holding and self.hold != close and (self.covered_by or not can_recheck):
            return
        front = min(group, key=lambda u: dist(u.position, site)).position

        def reachable(point):
            return safe(point) and (dist(front, point) <= 1 or squad.path(front, point))

        if not self.covered_by and reachable(close):
            self.hold = close
            self.can_breach = bool(squad.path(close, site.towards(origin, 2)))
        elif not holding or self.hold == close:
            self.can_breach = False
            self.hold = next((p for p in self.retreats(squad.natural, front) if reachable(p)), None)

    def direct(self, squad, now, group, depot):
        self.regroup(squad, now, group, depot)
        # A fresh morph can try again. Never feed an unescorted Bane into the
        # same obstruction, or send Lings to attack the raised Depot.
        ready = [
            u
            for u in group
            if self.can_breach
            and dist(u.position, self.hold) <= RADIUS
            and u.health_percentage >= 0.45
            and not incapacitated(u)
        ]
        banes = {u.tag for u in ready if u.type_id.name == "BANELING"}
        escorted = len(ready) - len(banes) >= 3
        self.attacking &= banes
        if not escorted or now >= self.until:
            self.attacking.clear()
        if depot and escorted and not self.attacking and banes - self.attempted:
            self.attacking = banes - self.attempted
            self.attempted.update(self.attacking)
            self.until = now + round(4 * FPS)
            squad.motion.emit(
                "squad", phase="breach", target=depot.tag, tags=sorted(self.attacking)
            )

        for u in group:
            # Losing sight interrupts the order, never extends its deadline.
            if depot and u.tag in self.attacking:
                self.send(squad.motion, now, u, "attack", depot)
                continue
            point = self.hold if self.hold is not None else u.position
            if u.is_idle and dist(u.position, point) <= 1:
                continue
            self.send(squad.motion, now, u, "move", point)


class NaturalBust(LingBaneAllIn):
    """Stage an escort and its morph cohort together before committing at the natural."""

    def __init__(self, motion, wave):
        super().__init__(motion)
        self.wave = wave
        self.escort_at = wave.start - round(32 * FPS)
        self.deadline = wave.ready + round(12 * FPS)
        self.natural = self.ai.mediator.get_enemy_nat
        self.entered = False
        self.past_depot = False
        self.observed = []
        self.approaching = {}
        self.exterior = {}
        self.blocked = None
        self.released = set()

    def approach(self):
        if self.entered:
            return super().approach()
        return self.entrance()

    def entrance(self):
        return self.natural.towards(self.ai.mediator.get_own_nat, 12)

    def observe_deaths(self, dead):
        super().observe_deaths(dead)
        if self.blocked and self.blocked.wall.tag in dead:
            self.blocked = None
            self.exterior.clear()
        self.released.difference_update(dead)

    def objective(self, visible):
        return super().objective(visible) if self.entered else self.natural

    def advance(self, now, troops, visible, target):
        if self.leading_since is not None or self.breaching_since is not None:
            # A stationary escort is intentional. A detour calculated from its
            # position would pull the leading Banes back from the wall.
            self.ground.since = now
        # A leading Baneling can see the wall while the escort is still outside
        # GroundSquad's local combat radius. Never treat that gap as a breach.
        self.observed = visible
        super().advance(now, troops, visible, target)
        if not self.tags:
            self.past_depot = False
            self.approaching.clear()
            self.blocked = None
            self.exterior.clear()
            self.released.clear()

    def forward_rally(self, now, start, visible):
        if self.entered:
            return super().forward_rally(now, start, visible)
        if now < self.check_at and (
            self.forward is None
            or self.safe(self.forward)
            and not any(threatens(e, self.forward) for e in visible)
        ):
            return self.forward
        self.check_at = now + round(3 * FPS)
        self.forward = None
        origin = self.ai.mediator.get_own_nat
        for gap in (34, 30, 38, 26, 32, 36, 28):
            point = self.natural.towards(origin, gap)
            if not self.safe(point) or any(threatens(e, point) for e in visible):
                continue
            if self.path(origin, point) and (
                dist(start, point) <= RADIUS or self.path(start, point)
            ):
                self.forward = point
                break
        return self.forward

    def stage(self, now, reserves, visible):
        if self.motion.started is not None or self.motion.intent != "speed":
            return super().stage(now, reserves, visible)
        if now < self.escort_at or not reserves:
            self.formed_since = None
            return []
        reserves = self.handle_interception(reserves, visible)
        if not reserves:
            self.formed_since = None
            return []
        self.rally = self.forward_rally(now, reserves[0].position, visible)
        if self.rally is None:
            self.formed_since = None
            return []
        # ReplayOpening gives these tags first claim on the planned morphs.
        # Keep the forward group together instead of reserving donors at home.
        lings = [u for u in reserves if u.type_id.name == "ZERGLING"]
        if now < self.wave.start:
            nearest = sorted(lings, key=lambda u: (dist(u.position, self.rally), u.tag))
            self.parents = {u.tag for u in nearest[: self.wave.size]}
        gathered = []
        for u in reserves:
            if dist(u.position, self.rally) <= RADIUS:
                gathered.append(u)
            else:
                self.motion.send(u, "move", self.rally)
        banes = sum(u.type_id.name == "BANELING" for u in gathered)
        if now >= self.deadline:
            # A late route can strand the slower morphs behind an intact
            # escort. Give them a bounded catch-up window before a last try.
            travelling = sum(u.type_id.name == "BANELING" for u in reserves) - banes
            if now < self.deadline + 20 * FPS and (
                not banes or banes < self.wave.size and travelling
            ):
                return []
            return gathered
        if banes < self.wave.size or len(gathered) - banes < max(16, minimum(self.wave.escort)):
            self.formed_since = None
            return []
        if self.formed_since is None:
            self.formed_since = now
        return gathered if now - self.formed_since >= 0.5 * FPS else []

    def enter(self, now, group, visible):
        self.entered = True
        self.past_depot = False
        self.approaching.clear()
        self.check_at = self.progress = now
        self.leading_since = None
        self.motion.emit(
            "squad", phase="advance", target=tuple(self.motion.target), remaining=len(group)
        )
        super().order_attack(now, group, self.motion.target, visible)

    def crossed_entrance(self, now, group, depot):
        """A reclosure behind the attack can precede arrival at the natural."""
        previous, self.approaching = self.approaching, {}
        if depot is None:
            return False
        site = depot.position
        length = dist(site, self.natural)
        dx, dy = (self.natural[0] - site[0]) / length, (self.natural[1] - site[1]) / length
        # Project the two-tile square onto the direction toward the natural.
        edge = abs(dx) + abs(dy)
        lowered = depot.type_id.name == "SUPPLYDEPOTLOWERED"
        passed = set()
        for u in group:
            x, y = u.position[0] - site[0], u.position[1] - site[1]
            if abs(x * dy - y * dx) > 2:
                continue
            depth = x * dx + y * dy
            key = depot.tag, site, u.tag
            seen = previous.get(key)
            if lowered and depth < -edge and dist(u.position, site) <= 3:
                self.approaching[key] = now
            elif seen is not None and now - seen <= 2 * FPS:
                # The slow front can clear the lip a decision before it
                # recloses. Overlap alone cannot renew an approach.
                clear = depth > edge + getattr(u, "radius", 0.375)
                if lowered:
                    self.approaching[key] = now if clear else seen
                elif clear:
                    passed.add(u.tag)
        # A few fast Lings may skip the narrow approach between decisions.
        return len(passed) >= 8 and 4 * len(passed) >= 3 * len(group)

    def outside(self, unit, site, defenders):
        p = unit.position
        if dist(p, self.motion.target) <= 16:
            return False
        # A fighter at the outside edge of its assigned rally can finish
        # slightly beyond the acquisition radius. Keep only that assignment.
        hold = self.blocked.hold if self.blocked else None
        order = self.motion.last.get(unit.tag)
        if dist(p, site) > 10 and not (
            hold is not None and order == ("move", hold) and dist(p, hold) <= 1
        ):
            return False
        defender = defenders.get(order)
        if defender is not None and dist(p, defender) <= 8:
            return False
        # Project onto the outward normal. A fighter just inside can also see
        # a raised Depot and be closer to it than a blocked reinforcement.
        outward = sum((x - s) * (s - n) for x, s, n in zip(p, site, self.natural, strict=True))
        return outward > 0.5 * dist(site, self.natural)

    def entrance_depot(self):
        entrance = self.entrance()
        depots = [
            e
            for e in self.observed
            if e.type_id.name in {"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED"}
            and dist(e.position, entrance) <= RADIUS
        ]
        if self.blocked:
            wall = self.blocked.wall
            depots = [e for e in depots if dist(e.position, wall.position) < 1]
            if not depots and self.ai.is_visible(wall.position):
                self.blocked = None
        if len(depots) != 1:
            return None
        depot = depots[0]
        if (
            targetable(depot)
            and not depot.is_hallucination
            and not getattr(depot, "is_snapshot", False)
            and not getattr(depot, "is_blip", False)
        ):
            return depot
        return None

    def separate_reinforcements(self, now, group):
        depot = self.entrance_depot()
        lowered = depot and depot.type_id.name == "SUPPLYDEPOTLOWERED"
        previous, self.exterior = self.exterior, {}
        if not self.blocked and (not depot or lowered):
            return group
        site = depot.position if depot else self.blocked.wall.position
        defenders = {
            ("attack", e.tag): e.position
            for e in self.observed
            if (e.can_attack_ground or e.type_id.name == "BUNKER")
            and dist(e.position, self.motion.target) <= 16
        }
        outside = [u for u in group if self.outside(u, site, defenders)]
        if not outside:
            self.blocked = None
            return group
        held = {u.tag for u in outside}
        if not self.blocked:
            # At step 2 a moving Bane can travel less than half a tile per
            # observation. Measure displacement over half a game second.
            for u in outside:
                if dist(u.position, site) > 3:
                    continue
                key = depot.tag, u.tag
                since, start = previous.get(key, (now, u.position))
                if dist(start, u.position) >= 0.5:
                    since, start = now, u.position
                self.exterior[key] = since, start
            if not any(now - since >= 0.5 * FPS for since, _ in self.exterior.values()):
                # Do not retry an idle unit's distant target while confirming
                # the stall. A previous order alone is no proof of contact.
                return [
                    u
                    for u in group
                    if not (
                        u.is_idle
                        and (depot.tag, u.tag) in self.exterior
                        and self.motion.last.get(u.tag) in defenders
                    )
                ]
            self.blocked = BlockedReinforcements(depot)
        elif lowered:
            if self.blocked.open_since is None:
                self.blocked.open_since = now
                # When the slower Banes are still back at the rally, give
                # them one movement update to lead the pack into the gap.
                leaders = {
                    u.tag
                    for u in outside
                    if u.type_id.name == "BANELING" and dist(u.position, site) > 4
                }
                if leaders and leaders != held:
                    return [u for u in group if u.tag not in held or u.tag in leaders]
            # A brief gap may already have stranded this lone survivor.
            # Wait for a sustained opening or company before another attempt.
            if (
                len(held) > 1
                or not held & self.released
                or now - self.blocked.open_since >= 2 * FPS
            ):
                self.released = held
                self.blocked = None
                return group
            depot = None
        elif depot and self.blocked.wall.tag != depot.tag:
            self.blocked = BlockedReinforcements(depot)
        else:
            self.blocked.open_since = None
        self.blocked.direct(self, now, outside, depot)
        return [u for u in group if u.tag not in held]

    def order_attack(self, now, group, destination, nearby):
        if not self.entered and not self.past_depot:
            # Record the first lower even while the previous breach still
            # remembers a raised Depot. The parent clears it later this tick.
            depot = self.entrance_depot()
            if self.crossed_entrance(now, group, depot):
                self.past_depot = True
                self.blocked = BlockedReinforcements(depot)
        if self.entered or self.past_depot:
            group = self.separate_reinforcements(now, group)
            if not group:
                return
        if not self.entered:
            if not self.wall and dist(self.anchor, self.natural) <= RADIUS:
                self.enter(now, group, nearby)
                return
            if self.past_depot:
                # The gate is behind this group. Finish the natural approach
                # before changing its objective to the main.
                for unit in group:
                    self.motion.send(unit, "attack", self.natural)
                return
            depots = (
                e for e in self.observed if e.type_id.name in {"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED"}
            )
            nearby = [*nearby, *(e for e in depots if e not in nearby)]
        super().order_attack(now, group, destination, nearby)

    def finish_depot(self, now, group, depot):
        """Spend a few seconds on the same badly damaged gate after the Banes burst."""
        if (
            self.entered
            or not self.wall
            or self.wall.tag != depot.tag
            or self.breaching_since is None
            or now - self.breaching_since >= 9 * FPS
            or self.weak_since is not None
            or not targetable(depot)
            or depot.health_percentage > 0.3
        ):
            return False
        if len(group) < 8 or sum(u.health_percentage for u in group) < 0.6 * len(group):
            return False
        site = depot.position
        rear = max(group, key=lambda u: dist(u.position, site)).position
        if dist(rear, site) > 16 or any(dist(u.position, rear) > 8 for u in group):
            return False
        if any(
            threatens(e, site) or any(threatens(e, u.position) for u in group)
            for e in self.observed
        ):
            return False
        # The Depot footprint itself is unpathable. Test the near edge once
        # for the whole escort, including any defenders along the approach.
        return dist(rear, site) <= 2.5 or self.screened_path(
            rear, site.towards(rear, 2), self.observed
        )

    def breach(self, now, group, destination, nearby, depot):
        if not any(u.type_id.name == "BANELING" for u in group) and self.finish_depot(
            now, group, depot
        ):
            for u in group:
                self.motion.send(u, "attack", depot)
            return
        # A late reinforcement can be back at the morph site. Close up behind
        # the Banes instead of recalling the whole escort to that straggler.
        if (
            not self.entered
            and self.breaching_since is None
            and any(
                u.type_id.name == "BANELING" and dist(u.position, depot.position) <= 12
                for u in group
            )
        ):
            rear = max(group, key=lambda u: dist(u.position, depot.position)).position
            for gap in (10, 13, 16):
                if dist(rear, depot.position) <= gap + 4:
                    break
                point = depot.position.towards(rear, gap)
                if not self.screened_path(rear, point, self.observed):
                    continue
                self.hold = point
                self.leading_since = None
                self.breaching_since = now
                self.motion.emit("squad", phase="breach", target=depot.tag, gap=gap)
                break
        super().breach(now, group, destination, nearby, depot)

    def withdraw(self, now, group, point, visible, weak, reason):
        if not self.entered and reason == "cleared" and not self.wall:
            self.anchor = point
            self.enter(now, group, visible)
            return
        super().withdraw(now, group, point, visible, weak, reason)
