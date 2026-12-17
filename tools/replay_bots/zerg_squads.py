"""Ground attacks for the replay worker. Count troops at the rally, not on the map."""

from math import ceil, dist

from companion.opponents.tracker import FPS
from tools.queenbot_combat import GroundApproach, center

MELEE = {"ZERGLING", "BANELING"}
GROUND = MELEE | {"ROACH", "HYDRALISK", "RAVAGER"}
RADIUS = 6
RESCUE_RANGE = 30


def weight(unit):
    return 1 if unit.type_id.name in MELEE else 4


def size(group):
    return sum(map(weight, group))


def minimum(target):
    """Keep small planned raids intact. A full 24-unit squad can leave with 20."""
    return target if target <= 12 else ceil(target * 5 / 6)


def follow_up(workers, bases):
    if workers < 24 or bases < 2:
        return 8
    return 16 if workers < 38 else 24


def assemble(gathered, target, *, opening=False, needs_banes=False):
    """Keep Banes in a timing. A large bank can fund a bigger second attack."""
    if not gathered or size(gathered) < minimum(target):
        return []
    ordered = sorted(gathered, key=lambda u: u.type_id.name != "BANELING")
    if needs_banes and ordered[0].type_id.name != "BANELING":
        return []
    if opening:
        return ordered[:target]
    return ordered


def morph_parents(jobs, units, home):
    """Keep issued morphs and enough spare Lings until the next Eggs hatch."""
    busy = set()
    changes = []
    for j in jobs:
        if j.done is not None:
            continue
        if j.kind == "BANELING":
            if j.actor is not None:
                busy.add(j.actor)
            else:
                changes.append((j.goal.start, 1))
        elif j.kind == "ZERGLING":
            changes.append((j.goal.end, -j.goal.count))
    reserve = needed = 0
    for _, change in sorted(changes):
        needed += change
        reserve = max(reserve, needed)
    if reserve:
        donors = sorted(
            (u for u in units if u.type_id.name == "ZERGLING" and u.tag not in busy),
            key=lambda u: (dist(home, u.position), u.tag),
        )
        busy.update(u.tag for u in donors[:reserve])
    return busy


class GroundSquad:
    """One attack retains its tags. New hatches gather independently until it returns."""

    def __init__(self, motion):
        self.motion = motion
        self.ai = motion.ai
        self.tags = set()
        self.rally = None
        self.check_at = 0
        self.danger = None
        self.reinforcing = set()
        self.defending = set()
        self.rescued = set()
        self.failed = None
        self.next_attack = 0
        self.flank = None

    def safe(self, point):
        ai = self.ai
        return (
            ai.in_map_bounds(point)
            and ai.in_pathing_grid(point)
            and ai.mediator.is_position_safe(grid=ai.mediator.get_ground_grid, position=point)
        )

    def path(self, start, end):
        mediator = self.ai.mediator
        return (
            mediator.find_raw_path(
                start=start, target=end, grid=mediator.get_ground_grid, sensitivity=2
            )
            or []
        )

    def regroup(self, now, troops, danger):
        """Check reachability on a bounded cadence. A held expansion has a rear rally."""
        ai = self.ai
        base = danger[0] if danger else None
        if (
            now < self.check_at
            and self.danger == base
            and (self.rally is None or self.safe(self.rally))
        ):
            return self.rally
        self.check_at = now + round(3 * FPS)
        self.danger = base
        home = self.motion.home
        natural = ai.mediator.get_own_nat
        points = []
        if danger:
            hall, enemy = danger
            points.extend(hall.towards(enemy, -gap) for gap in (9, 13))
        if self.motion.adaptive:
            points.append(type(home)(self.motion.adaptive.destinations.regroup))
        points.extend((natural.towards(self.motion.target, 6), natural.towards(home, 6)))
        points.extend(h.position.towards(self.motion.target, 6) for h in ai.townhalls)
        start = min(troops, key=lambda u: dist(home, u.position)).position
        self.rally = next(
            (p for p in points if self.safe(p) and (dist(p, start) < 2 or self.path(start, p))),
            None,
        )
        return self.rally

    def stage(self, now, reserves, visible):
        """Return just launch candidates. Defense can interrupt gathering, never a morph."""
        if not reserves and not self.rescued:
            return []
        threats = [
            (h, e)
            for h in self.ai.townhalls
            for e in visible
            if not e.is_flying
            and (not e.is_structure or e.can_attack_ground or e.type_id.name == "BUNKER")
            and dist(h.position, e.position) < 17
        ]
        self.rescued.intersection_update(h.tag for h, _ in threats)
        if not reserves:
            return []
        danger = None
        if threats:
            hall, target = min(threats, key=lambda pair: pair[0].health_percentage)
            danger = hall.position, target.position
            if self.danger != hall.position:
                self.defending.clear()
                self.reinforcing.clear()
        rally = self.regroup(now, reserves, danger)
        tags = {u.tag for u in reserves}
        self.reinforcing &= tags
        self.defending &= tags
        gathered = []
        if danger:
            previous = self.defending.copy()
            # Troops already in the fight intercept immediately. A pair coming
            # from a distant hatch must not trickle out of the rear rally.
            for u in reserves:
                if any(
                    dist(u.position, e.position) <= (5 if u.tag in self.reinforcing else 17)
                    for _, e in threats
                ):
                    self.defending.add(u.tag)
            self.reinforcing.update(tags - self.defending)
            together = [
                u
                for u in reserves
                if u.tag in self.reinforcing and rally and dist(u.position, rally) <= RADIUS
            ]
            if size(together) >= 6:
                self.defending.update(u.tag for u in together)
            if hall.health_percentage < 0.35 and hall.tag not in self.rescued:
                # One call for nearby help. Replacing losses every tick sends
                # each new pair across the map while the Hatchery is dying.
                self.rescued.add(hall.tag)
                needed = max(0, 6 - len(self.defending))
                nearest = sorted(
                    (u for u in reserves if u.tag not in self.defending),
                    key=lambda u: dist(u.position, target.position),
                )
                self.defending.update(
                    u.tag
                    for u in nearest[:needed]
                    if dist(u.position, target.position) <= RESCUE_RANGE
                )
            self.reinforcing -= self.defending
            if self.defending - previous:
                self.motion.emit(
                    "squad",
                    phase="defend",
                    tags=sorted(self.defending - previous),
                    emergency=hall.health_percentage < 0.35,
                )
        else:
            self.reinforcing.clear()
            self.defending.clear()
        for u in reserves:
            if u.tag in self.defending:
                enemy = min((e for _, e in threats), key=lambda e: dist(u.position, e.position))
                self.motion.send(u, "attack", enemy.position)
            elif rally is not None:
                if dist(u.position, rally) <= RADIUS:
                    if not danger:
                        gathered.append(u)
                else:
                    self.motion.send(u, "move", rally)
        if not gathered or danger or self.tags or now < self.next_attack:
            return []
        if self.failed:
            lost, point, force, threats_seen = self.failed
            changed = (
                threats_seen
                and self.ai.is_visible(point)
                and not any(e.tag in threats_seen for e in visible)
            )
            if not changed and size(gathered) < ceil(1.25 * force):
                if now - lost < 30 * FPS:
                    return []
                # Try a different lane after a loss. Never retry a blocked path
                # simply because a timer ran out.
                self.flank = self.flank or self.alternate(rally, point)
                if self.flank is None:
                    self.next_attack = now + round(4 * FPS)
                    return []
        return gathered

    def alternate(self, start, point):
        if start is None:
            return None
        end = self.motion.target
        delta = max(1, dist(start, end))
        x, y = (end[1] - start[1]) / delta, (start[0] - end[0]) / delta
        middle = start.towards(end, min(delta * 0.75, max(12, dist(start, point))))
        for gap in (18, -18, 30, -30):
            via = type(start)((middle[0] + x * gap, middle[1] + y * gap))
            if self.safe(via) and self.path(start, via) and self.path(via, end):
                return via
        return None

    def launch(self, now, group, reason):
        self.tags = {u.tag for u in group}
        self.initial = size(group)
        self.started = self.progress = now
        self.anchor = self.rally
        self.ground = GroundApproach()
        self.failed = None
        self.contact = None
        self.split = None
        self.reported = False
        self.last_threats = set()
        self.arrived = set()
        self.close_banes = set()
        self.spent = 0
        self.weak_since = None
        self.motion.emit(
            "squad",
            phase="launch",
            reason=reason,
            tags=sorted(self.tags),
            rally=tuple(self.rally),
            spread=round(max(dist(u.position, self.rally) for u in group), 2),
        )

    def advance(self, now, troops, visible, target):
        """Follow one cohort. Stop regrouping once a fight is actually under way."""
        if not self.tags:
            return
        group = [u for u in troops if u.tag in self.tags]
        alive = {u.tag for u in group}
        losses = self.tags - alive
        # A Baneling disappearing beside a ground target may have detonated.
        # Do not count it against the rest of the squad's retreat threshold.
        self.spent += len(losses & self.close_banes)
        if losses:
            self.motion.emit("squad", phase="loss", tags=sorted(losses), near_target=self.spent)
        self.tags = alive
        middle = center(group) if group else self.anchor
        point = min(group, key=lambda u: dist(middle, u.position)).position if group else middle
        nearby = [e for e in visible if dist(e.position, point) < 17]
        if nearby:
            self.last_threats = {e.tag for e in nearby}
        self.close_banes = {
            u.tag
            for u in group
            if u.type_id.name == "BANELING"
            and any(not e.is_flying and dist(e.position, u.position) < 4 for e in nearby)
        }
        contact = {
            u.tag
            for u in group
            if any(not e.is_flying and dist(u.position, e.position) <= 8 for e in nearby)
        }
        if contact and self.contact is None:
            self.contact = now
            self.motion.emit("squad", phase="contact", tags=sorted(contact), remaining=len(alive))
        if self.contact is not None and now - self.contact <= 4 * FPS:
            self.arrived.update(contact)
        elif self.contact is not None and not self.reported:
            self.motion.emit("squad", phase="arrival", tags=sorted(self.arrived))
            self.reported = True
        if dist(point, self.anchor) >= 3 or contact:
            self.progress, self.anchor = now, point
        weak = group and nearby and self.ai.combat.outmatched(group, nearby)
        if not weak:
            self.weak_since = None
        elif self.weak_since is None:
            self.weak_since = now
        reason = None
        if not group or size(group) * 2 <= self.initial - self.spent:
            reason = "losses"
        elif sum(u.health_percentage for u in group) < len(group) * 0.45:
            reason = "wounded"
        elif self.weak_since is not None and now - self.weak_since >= 1.5 * FPS:
            reason = "outmatched"
        elif not contact and dist(point, target) < 6:
            reason = "cleared"
        elif now - self.progress > 10 * FPS or now - self.started >= 100 * FPS:
            reason = "stalled"
        if reason:
            self.motion.emit(
                "squad",
                phase="withdraw",
                reason=reason,
                tags=sorted(alive),
                arrived_in_four_seconds=len(self.arrived),
            )
            if reason != "cleared":
                self.failed = (now, point, self.initial, self.last_threats)
            self.next_attack = now + round(12 * FPS)
            self.flank = None
            self.tags.clear()
            rally = self.rally if self.rally and self.safe(self.rally) else self.motion.home
            for u in group:
                self.motion.send(u, "move", rally)
            return
        if self.flank is not None and dist(point, self.flank) < 5:
            self.flank = None
        destination = self.flank or target
        if not contact:
            # Use a real troop's tile. A mathematical midpoint can be a cliff.
            core = [u for u in group if dist(point, u.position) <= RADIUS]
            if len(core) != len(group):
                if self.split is None:
                    self.split = now
                if now - self.split < 4 * FPS or len(core) < 0.8 * len(group):
                    for u in group:
                        if not u.is_idle or dist(u.position, point) > 1:
                            self.motion.send(u, "move", point)
                    return
                # Let the main body go after a short wait. One stranded Ling
                # must not immobilize a whole army at a ramp.
                self.tags = {u.tag for u in core}
                self.motion.emit("squad", phase="stragglers", tags=sorted(alive - self.tags))
                for u in group:
                    if u.tag not in self.tags:
                        self.motion.send(u, "move", self.rally or self.motion.home)
                group = core
            destination = self.ground.advance(
                now, point, destination, lambda: self.path(point, destination)
            )
        self.split = None
        for u in group:
            self.motion.send(u, "attack", destination)
