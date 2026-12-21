"""Ground attacks for the replay worker. Count troops at the rally, not on the map."""

from math import ceil, dist, sqrt

from companion.opponents.tracker import FPS
from tools.queenbot_combat import GroundApproach, center
from tools.replay_bots.macro_front import MacroFront

MELEE = {"ZERGLING", "BANELING"}
GROUND = MELEE | {"ROACH", "HYDRALISK", "RAVAGER"}
RADIUS = 6
RESCUE_RANGE = 30


def weight(unit):
    return 1 if unit.type_id.name in MELEE else 4


def size(group):
    return sum(map(weight, group))


def badly_wounded(group):
    return sum(u.health_percentage for u in group) < len(group) * 0.45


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
    """Track one attack and stage reserves separately until a committed batch joins."""

    regroup_en_route = True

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
        self.meeting = None
        self.pending_return = set()
        self.hold_reinforcements = False
        self.last_checked = {}
        self.maxed = False
        self.front = None
        self.rebuilding = None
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

    def stage(self, now, reserves, visible, *, support=None):
        """Return just launch candidates. Defense can interrupt gathering, never a morph."""
        if support and getattr(getattr(self.motion, "groups", None), "strategy", None) == "Macro":
            self.maxed |= self.ai.supply_cap - self.ai.supply_left >= 200
        outbound = support.batch.copy() if support else set()
        if self.front and not outbound:
            self.front.batches.clear()
        if support and not self.tags:
            support.batch.clear()
        elif support and not reserves:
            support.batch.intersection_update(self.ai.unit_tags_received_action)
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
        if self.meeting:
            if not danger and rally is not None:
                ready = self.meeting.assemble(self, now, reserves, visible)
                if ready is not None:
                    return ready
            self.motion.emit("squad", phase="regroup_cancel", reason=self.meeting.cancel_reason)
            self.pending_return.update(self.meeting.tags)
            self.meeting = None
        tags = {u.tag for u in reserves}
        # A survivor may have received its withdrawal order in this same
        # observation. Cancel it on the next turn the unit can take orders.
        outbound.update(self.pending_return)
        self.pending_return -= tags
        if self.pending_return:
            self.pending_return.difference_update(self.ai.state.dead_units)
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
        if support and self.tags:
            if danger or rally is None:
                support.batch.clear()
            else:
                if self.front:
                    self.front.reinforce(self, now, reserves, support)
                else:
                    support.reinforce(self, now, reserves)
                committed = support.batch | self.tags
                reserves = [u for u in reserves if u.tag not in committed]
        for u in reserves:
            if u.tag in self.defending:
                enemy = min((e for _, e in threats), key=lambda e: dist(u.position, e.position))
                self.motion.send(u, "attack", enemy.position)
            elif u.tag in outbound and rally is None:
                # The last Move remains queued even after releasing a batch.
                self.motion.send(u, "stop", None)
            elif rally is not None:
                if dist(u.position, rally) <= RADIUS:
                    # Cancel a stale outbound order even before the batch leaves home.
                    if u.tag in outbound:
                        self.motion.send(u, "move", rally)
                    elif not danger:
                        gathered.append(u)
                else:
                    self.motion.send(u, "move", rally)
        if not gathered or danger or self.tags or now < self.next_attack:
            return []
        if self.rebuilding is not None:
            fresh = [u for u in gathered if u.tag not in self.rebuilding]
            # A capped army can be unable to hatch replacements. Give returning
            # survivors an extra cycle instead of immediately repeating the loss.
            capped = self.ai.supply_cap - self.ai.supply_left >= 200
            if size(fresh) < 24 and not (
                capped and size(gathered) >= 48 and now >= self.next_attack + 12 * FPS
            ):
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

    def launch(self, now, group, reason, *, via=None):
        self.tags = {u.tag for u in group}
        self.vanguard = set()
        self.via = via
        self.search = []
        self.initial = size(group)
        self.follow_up = reason == "follow_up"
        self.hold_reinforcements = False
        self.rebuilding = None
        self.front = None
        self.started = self.progress = now
        self.next_stall_check = now
        self.pending_return.clear()
        self.anchor = self.meeting.point if self.meeting else self.rally
        self.meeting = None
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
        self.press_until = None
        self.motion.emit(
            "squad",
            phase="launch",
            reason=reason,
            tags=sorted(self.tags),
            # A pathfinder tile can contain NumPy grid coordinates.
            rally=tuple(map(float, self.anchor)),
            spread=round(max(dist(u.position, self.anchor) for u in group), 2),
        )

    def join(self, now, reinforcements):
        """Keep the original front in charge until both groups converge."""
        self.vanguard = self.tags.copy()
        joined = {u.tag for u in reinforcements}
        self.tags.update(joined)
        self.initial += size(reinforcements)
        self.motion.wave.launch(now, reinforcements)
        self.motion.emit("squad", phase="join", tags=sorted(joined))

    def active_attackers(self, group, point):
        """Count a healthy all-in fighting on the enemy side."""
        if not getattr(self.motion, "committed_swarm", None):
            return 0
        if dist(point, self.motion.target) >= dist(point, self.motion.home):
            return 0
        # A cooldown means recent activity, not a confirmed kill. Require
        # a whole batch of living fighters near this front, not the reserves.
        local = [u for u in group if dist(u.position, point) < 17]
        active = sum(u.weapon_cooldown > 0 for u in local)
        return active if active >= 8 and not badly_wounded(local) else 0

    def still_fighting(self, now, group, point):
        """A depleted attack gets a single short window to finish a local fight."""
        active = self.active_attackers(group, point)
        if not active:
            return False
        if self.press_until is None:
            self.press_until = now + round(4 * FPS)
            self.motion.emit("squad", phase="press", remaining=len(group), active=active)
        return now < self.press_until

    def battle(self, now, point, group, troops, visible):
        """Share the moving fight estimate with reviewed Macro and all-in attacks."""
        support = getattr(self.motion, "reserve_group", None)
        if not support or not (self.follow_up or self.motion.committed_swarm):
            return None
        fight = getattr(getattr(self.motion, "wave", None), "engagement", None)
        if not fight:
            return None
        army = [u for u in troops if u.type_id.name in GROUND]
        return fight.assess(now, point, group, army, visible, self.tags | support.batch)

    def next_search(self, point, visible):
        """After clearing the main, check reachable objectives once per wave."""
        if len(self.search) >= 4:
            return None
        home, main = self.motion.home, self.motion.target
        checked = [main, *self.search]
        sites = [
            site
            for site in self.ai.expansion_locations_list
            if not self.ai.is_visible(site)
            and all(dist(site, h.position) > 10 for h in self.ai.townhalls)
        ]
        sites.sort(
            key=lambda p: (
                self.last_checked.get(p, -1),
                dist(p, home) < dist(p, main),
                dist(point, p),
            )
        )
        # A visible structure occupies its footprint. Route to the near edge.
        buildings = [
            e.position
            for e in visible
            if e.is_structure
            and not e.is_flying
            and e.is_visible
            and not e.is_memory
            and not e.is_hallucination
            and e.can_be_attacked
        ]
        buildings.sort(key=lambda p: dist(point, p))
        for goal in buildings + sites:
            if any(dist(goal, previous) < 10 for previous in checked):
                continue
            approach = goal.towards(point, 4) if goal in buildings else goal
            if self.ai.in_pathing_grid(approach) and self.path(point, approach):
                return goal
        return None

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
        self.vanguard.intersection_update(alive)
        leaders = [u for u in group if u.tag in self.vanguard] if self.vanguard else group
        middle = center(leaders) if leaders else self.anchor
        point = min(leaders, key=lambda u: dist(middle, u.position)).position if leaders else middle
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
        groups = getattr(self.motion, "groups", None)
        if (
            self.follow_up
            and getattr(groups, "strategy", None) == "Macro"
            and getattr(self.motion, "reserve_group", None)
        ):
            self.maxed |= self.ai.supply_cap - self.ai.supply_left >= 200
            if self.maxed and not self.front:
                self.front = MacroFront(len(group), now, self.motion.reserve_group)
        local = [u for u in group if dist(u.position, point) <= 14] if self.front else group
        report = self.battle(now, point, group, troops, visible)
        pressing = report is not None and report.pressing
        weak = (
            report.danger
            if report
            else local and nearby and self.ai.combat.outmatched(local, nearby)
        )
        self.hold_reinforcements = bool(weak)
        if not weak:
            self.weak_since = None
        elif self.weak_since is None:
            self.weak_since = now
        if self.search:
            target = self.search[-1]
        cleared = not contact and not pressing and dist(point, self.via or target) < RADIUS
        reason = None
        depleted = not group or size(group) * 2 <= self.initial - self.spent
        wounded = badly_wounded(group)
        if self.front:
            if self.front.assess(now, len(group), local, contact or pressing, weak, wounded):
                depleted = False
        elif pressing and len(group) >= 8:
            depleted = False
        if report and report.action in {"regroup", "stalled", "withdraw"}:
            reason = "outmatched" if report.action == "withdraw" else report.action
        elif depleted and (
            not contact or weak or wounded or not self.still_fighting(now, group, point)
        ):
            reason = "losses"
        elif wounded:
            reason = "wounded"
        elif self.weak_since is not None and now - self.weak_since >= 1.5 * FPS:
            reason = "outmatched"
        elif cleared and (self.via is None or dist(point, target) < RADIUS):
            goal = None
            if (
                self.front
                and self.follow_up
                and not weak
                and len(local) >= 16
                and getattr(groups, "strategy", None) == "Macro"
                and not self.motion.committed_swarm
                and not getattr(self.motion, "all_in", False)
                and self.ai.is_visible(target)
            ):
                if self.search and target in self.ai.expansion_locations_list:
                    self.last_checked[target] = now
                goal = self.next_search(point, visible)
            if goal is None:
                reason = "cleared"
            else:
                self.search.append(goal)
                target = goal
                self.via = self.flank = None
                cleared = False
                if report:
                    self.motion.wave.engagement.redirect(now, point, goal)
                self.motion.emit(
                    "squad", phase="search", target=tuple(map(float, goal)), remaining=len(alive)
                )
        elif not report and now - self.progress > 10 * FPS:
            reason = "stalled"
        elif not report and now - self.started >= 100 * FPS and now >= self.next_stall_check:
            # Crossing the timer while demolishing the base is not a stall.
            # Recheck frequently. Losses and danger always take precedence.
            if (
                contact
                and not weak
                and (
                    self.active_attackers(group, point)
                    or (
                        self.front
                        and self.front.viable
                        and any(u.weapon_cooldown > 0 for u in local)
                    )
                )
            ):
                self.next_stall_check = now + round(4 * FPS)
            else:
                reason = "stalled"
        if reason:
            self.withdraw(now, group, point, visible, weak, reason)
            return
        if cleared:
            # Only the intermediate objective is clear. Keep the survivors together.
            self.via = self.flank = None
            self.motion.emit("squad", phase="advance", target=tuple(target), remaining=len(alive))
        if self.flank is not None and dist(point, self.flank) < 5:
            self.flank = None
        destination = self.flank or self.via or target
        if not contact and not pressing:
            # Use a real troop's tile. A mathematical midpoint can be a cliff.
            # A maxed Ling army cannot travel in the same footprint as a
            # small raid. Keep its edges moving while the main body is intact.
            reviewed = getattr(self.motion, "groups", None)
            swarm = getattr(self.motion, "committed_swarm", None)
            mixed = swarm and swarm.mixed
            large = (reviewed and len(group) >= 64) or (mixed and size(group) >= 64)
            radius = max(RADIUS, 0.75 * sqrt(len(group))) if large else RADIUS
            core = [u for u in group if dist(point, u.position) <= radius]
            # A Ling majority must not strand the slower Roaches at a bend.
            packed = len(core) >= 0.8 * len(group)
            if mixed:
                packed = packed and size(core) >= 0.8 * size(group)
            together = packed if large else len(core) == len(group)
            if self.vanguard and not together:
                # The leading group is already attacking. Close the gap from
                # behind instead of ordering it back to a new midpoint.
                for u in group:
                    behind = u.tag not in self.vanguard and dist(u.position, point) > radius
                    self.motion.send(u, "attack", point if behind else destination)
                return
            self.vanguard.clear()
            if self.regroup_en_route and not together:
                if self.split is None:
                    self.split = now
                if now - self.split < 4 * FPS or not packed:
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
        self.order_attack(now, group, destination, nearby)

    def order_attack(self, now, group, destination, nearby):
        for u in group:
            self.motion.send(u, "attack", destination)

    def withdraw(self, now, group, point, visible, weak, reason):
        if reason != "cleared":
            self.failed = (now, point, self.initial, self.last_threats)
        self.next_attack = now + round(12 * FPS)
        rally = self.rally if self.rally and self.safe(self.rally) else self.motion.home
        support = getattr(self.motion, "reserve_group", None)
        setback = reason in {"losses", "outmatched", "regroup"}
        if support and setback and (self.front or self.motion.committed_swarm):
            self.meeting = support.regroup(self, now, group, point, visible)
            if self.meeting:
                self.failed = None
                rally = self.meeting.point
                if reason == "regroup":
                    self.next_attack = now + round(6 * FPS)
        if self.front and (setback or reason == "wounded") and not self.meeting:
            # Cumulative launches can exceed the supply cap. Require replacements
            # instead of asking the survivors to assemble 125% of every wave.
            self.failed = None
            self.rebuilding = {u.tag for u in self.ai.units if u.type_id.name in GROUND}
            self.next_attack = now + round(20 * FPS)
        self.front = None
        self.return_to_rally(group, reason, rally)

    def return_to_rally(self, group, reason, rally):
        self.motion.emit(
            "squad",
            phase="withdraw",
            reason=reason,
            tags=sorted(self.tags),
            arrived_in_four_seconds=len(self.arrived),
        )
        self.flank = None
        self.tags.clear()
        for u in group:
            self.motion.send(u, "move", rally)
