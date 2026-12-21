"""Assemble a field army after a reviewed opening or a defensive start."""

from collections import Counter
from math import dist, floor

from companion.opponents.terrain import around
from companion.opponents.tracker import FPS
from tools.queenbot_combat import GroundApproach
from tools.replay_bots.director import strength
from tools.replay_bots.pressure import escort_anchor, incapacitated, targetable
from tools.replay_bots.reviewed_army import research
from tools.replay_bots.zerg_squads import GroundSquad


def home_threats(ai, groups):
    """Select defenders and their target from the same visible attackers."""
    return [
        e
        for e in ai.enemy_units
        if e.is_visible
        and any(dist(e.position, b.position) < 18 for b in ai.townhalls)
        and not (groups and groups.passive_scout(e))
    ]


def power_of(units):
    return strength(Counter(u.type_id.name for u in units if u.can_attack_ground))


class GroupDispatch:
    def __init__(self, motion, strategy):
        self.motion = motion
        self.strategy = strategy
        self.stage = GroundSquad(motion)
        self.launched = False
        self.active = set()
        self.route = GroundApproach()
        self.retry_at = 0
        self.last_attack = {}
        self.last_move = {}
        self.next_batch = 0
        self.next_rally = 0
        self.assembling = None
        self.recalling = set()
        self.pressing = self.hold_reserves = False
        self.meeting = None
        self.covered = None
        self.defended = None
        self.next_wait = 0

    def terran(self):
        return getattr(getattr(self.motion.ai, "race", None), "name", None) == "Terran"

    def waiting(self, now, reason, field, **details):
        ai = self.motion.ai
        if (
            now < self.next_wait
            or self.active
            or self.strategy not in {"Standard", "Macro"}
            or not self.terran()
            or not ai.opening.end_reason
            or now < max(self.motion.cutoff, (self.motion.move or {}).get("loop", 0))
        ):
            return
        power = power_of(field)
        used = ai.supply_cap - ai.supply_left
        if power < 12 or (
            self.strategy == "Macro" and not self.launched and (used < 190 or power < 60)
        ):
            return
        self.next_wait = now + round(5 * FPS)
        self.motion.emit(
            "group_wait",
            strategy=self.strategy,
            reason=reason,
            used=used,
            field_power=power,
            **details,
        )

    def recall(self, now, reason):
        wave = getattr(self.motion, "wave", None)
        if wave and wave.active:
            wave.finish(now, reason)
        self.pressing = self.hold_reserves = False
        self.meeting = None
        self.recalling.update(self.active)
        self.active.clear()
        self.next_batch = now + round(12 * FPS)
        self.assembling = None

    def local_defenders(self, free, threats):
        """A small, visible ground raid need not stop an army already on the move."""
        if self.strategy == "Pressure" or not 1 <= len(threats) <= 8 or power_of(threats) > 4:
            return []
        target = threats[0].position
        light = {"REAPER", "MARINE", "HELLION", "ZEALOT", "ADEPT", "STALKER", "ZERGLING"}
        if any(
            e.type_id.name not in light or e.is_flying or dist(e.position, target) > 8
            for e in threats
        ):
            return []
        ai = self.motion.ai
        if any(
            h.health_percentage < 0.5 and any(dist(h.position, e.position) < 18 for e in threats)
            for h in ai.townhalls
        ):
            return []
        guards = [
            u
            for u in free
            if u.tag not in self.active
            and u.tag not in ai.unit_tags_received_action
            and u.can_attack_ground
            and not u.is_transforming
            and not incapacitated(u)
            and u.health_percentage >= 0.5
            and all(dist(u.position, e.position) <= 18 for e in threats)
        ]
        return guards if power_of(guards) >= max(4, 2 * power_of(threats)) else []

    def passive_scout(self, enemy):
        """Do not abandon a dispatched army to chase a harmless sighting."""
        if enemy.is_hallucination:
            return True
        if (
            self.active
            and enemy.is_flying
            and not enemy.can_attack_ground
            and enemy.type_id.name
            in {"OBSERVER", "OBSERVERSIEGEMODE", "OVERLORD", "OVERSEER", "OVERSEERSIEGEMODE"}
        ):
            return True
        ai = self.motion.ai
        return (
            enemy.type_id.name in {"OVERSEER", "OVERSEERSIEGEMODE"}
            and self.strategy == "Macro"
            and self.terran()
            and ai.opening.end_reason
            and (self.launched or ai.supply_cap - ai.supply_left >= 190)
            and enemy.is_flying
            and not enemy.can_attack_ground
            and targetable(enemy)
        )

    def defend(self, now, free, threats):
        """Return defenders, keeping an existing front only when reserves suffice."""
        ai = self.motion.ai
        guards = self.local_defenders(free, threats) if self.active else []
        if not guards:
            if self.active:
                self.recall(now, "defense")
            if self.strategy == "Standard" and self.terran():
                self.defended = None
                target = min(threats, key=lambda e: dist(e.position, self.motion.home))
                base = min(ai.townhalls, key=lambda b: dist(b.position, target.position))
                if (
                    dist(base.position, self.motion.home) > 8
                    and base.is_ready
                    and not base.is_flying
                    and base.health_percentage >= 0.5
                ):
                    self.defended = (base.tag, base.position, now + round(6 * FPS))
            self.waiting(now, "defense", free, threats=sorted(e.type_id.name for e in threats))
            return free
        if self.covered != self.motion.wave.started:
            self.covered = self.motion.wave.started
            self.motion.emit(
                "field_defense",
                started=self.covered,
                guards=sorted(u.tag for u in guards),
                threats=sorted(e.type_id.name for e in threats),
            )
        self.direct([u for u in free if u.tag in self.active])
        return guards

    def missing_research(self):
        if self.strategy != "Timing":
            return []
        ai = self.motion.ai
        goals = research(ai.race.name == "Terran", self.strategy)
        done = {upgrade.name for upgrade in ai.state.upgrades}
        return [name for name in goals if name not in done]

    def ready(self, now, group, power):
        """Bound the first research wait, never waive the physical assembly check."""
        ai = self.motion.ai
        if now < self.next_batch:
            return False
        if self.active and self.hold_reserves:
            return False
        if self.active and self.pressing and self.strategy == "Macro":
            return power >= 6
        if self.launched or self.strategy != "Timing":
            return power >= 12
        elapsed = (now - ai.opening.end_loop) / FPS
        missing = self.missing_research()
        structures = Counter(s.type_id.name for s in ai.structures if s.is_ready)
        producers = sum(
            structures[k]
            for k in ("BARRACKS", "FACTORY", "GATEWAY", "WARPGATE", "ROBOTICSFACILITY")
        )
        # A two-Gateway opening should not wait for a three-base army.
        size = min(24, max(12, ai.supply_workers // 3 + 2 * producers)) + 4
        if ai.race.name == "Terran":
            wait = 150 if structures["BARRACKSTECHLAB"] else 50
            if elapsed < wait and missing:
                return False
            if (
                elapsed < 90
                and structures["STARPORT"]
                and not any(u.type_id.name == "MEDIVAC" for u in group)
            ):
                return False
        elif missing and elapsed < (110 if structures["CYBERNETICSCORE"] else 45):
            return False
        return power >= (size if elapsed < 90 else 12)

    def release(self, now, group, field=None):
        motion = self.motion
        ai = motion.ai
        if not ai.opening.end_reason or now < max(
            motion.cutoff, (motion.move or {}).get("loop", 0)
        ):
            return False
        power = power_of(group)
        used = ai.supply_cap - ai.supply_left
        # A Pressure label describes the source opening. Keep the army home
        # until a normal massed attack, including after a defensive recall.
        if (self.strategy == "Macro" and not self.launched) or (
            self.strategy == "Pressure" and not self.active
        ):
            if used < 190 or power < 60 or now < self.next_batch:
                return False
        elif not self.ready(now, group, power):
            return False
        field_power = power if field is None else power_of(field)
        if field is not None:
            if self.assembling is None:
                self.assembling = now
            if now - self.assembling < 30 * FPS:
                assembled = 5 * power >= 4 * field_power
            else:
                assembled = 3 * power >= 2 * field_power
            if not assembled or now < self.retry_at:
                return False
            anchor = escort_anchor([u for u in group if not u.is_flying], motion.home)
            if not self.path_to_front(anchor):
                self.retry_at = now + round(3 * FPS)
                motion.emit("group_blocked", origin=tuple(anchor))
                return False
            wave = getattr(motion, "wave", None)
            if wave and not getattr(motion, "zerg", False):
                wave.launch(now, group)
            self.next_batch = now + round(12 * FPS)
            self.assembling = None
        tags = sorted(u.tag for u in group)
        if (
            self.strategy == "Timing"
            and not self.launched
            and (motion.move or {}).get("intent") == "gateway"
        ):
            # The grouped army replaces the original Gateway departure. Keep
            # the recorded order as the benchmark even when research is late.
            motion.emit("wave", intent="gateway", tags=tags)
        self.launched = True
        motion.emit(
            "group_dispatch",
            strategy=self.strategy,
            used=used,
            power=power,
            available_power=field_power,
            missing_research=self.missing_research(),
            composition=dict(Counter(u.type_id.name for u in group)),
            tags=tags,
        )
        return True

    def path_to_front(self, origin):
        # A town hall occupies the center of the starting location.
        front = self.motion.target.towards(origin, 6)
        return self.stage.path(origin, front)

    def rally_sites(self, home, natural, length):
        # Try the last usable pocket, then the shoulders of the direct route.
        # Ramps can run at an angle, so also check nearby ground tile by tile.
        if self.stage.rally:
            yield self.stage.rally
        dx, dy = (natural[1] - home[1]) / length, (home[0] - natural[0]) / length
        middle = home.towards(natural, length * 0.65)
        for offset in (0, 5, -5, 9, -9):
            yield type(home)((middle[0] + dx * offset, middle[1] + dy * offset))
        for point in around(middle, 2, 14):
            if length / 3 <= dist(point, home) <= length:
                yield type(home)(point)

        # A late Depot can close the final outer pocket on a tight ramp.
        # Try closer ground only after the usual sites have all failed.
        if self.strategy == "Standard":
            for point in around(middle, 2, 14):
                if length / 4 <= dist(point, home) < length / 3:
                    yield type(home)(point)

    def terran_rally(self, now, reserves):
        """Use a clear pocket along the home-to-natural route, off the mineral line."""
        if now < self.next_rally:
            return (
                self.stage.rally if self.stage.rally and self.stage.safe(self.stage.rally) else None
            )
        self.next_rally = now + round(3 * FPS)
        motion = self.motion
        ai = motion.ai
        natural = ai.mediator.get_own_nat
        home = motion.home
        length = dist(home, natural)
        if not length:
            return None
        ground = [u for u in reserves if not u.is_flying]
        start = escort_anchor(ground, home)
        minerals = [m.position for m in ai.mineral_field if dist(home, m.position) <= length + 18]
        structures = [(s.position, s.radius + 3) for s in ai.structures if not s.is_flying]
        point = self.clear_pocket(
            start, self.rally_sites(home, natural, length), minerals, structures
        )
        if point and self.stage.rally != point:
            motion.emit("field_rally", point=tuple(point))
        return point

    def clear_pocket(self, start, sites, minerals, structures, attempts=None):
        for p in sites:
            if any(dist(p, m) < 9 for m in minerals):
                continue
            if any(dist(p, site) < clearance for site, clearance in structures):
                continue
            if not all(
                self.stage.safe(type(p)((p[0] + x, p[1] + y)))
                for x in (0, -3, 3)
                for y in (0, -3, 3)
            ):
                continue
            if attempts is not None:
                if not attempts:
                    break
                attempts -= 1
            if (dist(start, p) < 2 or self.stage.path(start, p)) and self.path_to_front(p):
                return p
        return None

    def connected_pickup(self, point, idle):
        """Share one four-way flood across the 17 by 17 pickup box."""
        nearby = [u for u in idle if dist(u.position, point) <= 8]
        # Match the worker's floor-based pathing grid. Never cut diagonal corners.
        cells = {u.tag: tuple(map(floor, u.position)) for u in nearby if not u.is_flying}
        remaining = set(cells.values())
        reached = {point}
        pending = [point]
        checked = {point}
        while pending and remaining:
            x, y = pending.pop()
            remaining.discard((x, y))
            for cell in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if cell in checked or max(abs(cell[0] - point[0]), abs(cell[1] - point[1])) > 8:
                    continue
                checked.add(cell)
                if self.stage.safe(type(point)(cell)):
                    reached.add(cell)
                    pending.append(cell)
        return [u for u in nearby if u.is_flying or cells[u.tag] in reached]

    def depart_after_defense(self, now, reserves):
        """Try once where defenders already stand. Never redirect reserves to this site."""
        if not self.defended or self.active or now < max(self.next_batch, self.retry_at):
            return False
        tag, site, expires = self.defended
        motion = self.motion
        ai = motion.ai
        if now > expires or not any(
            b.tag == tag
            and b.position == site
            and b.is_ready
            and not b.is_flying
            and b.health_percentage >= 0.5
            for b in ai.townhalls
        ):
            self.defended = None
            return False
        idle = [u for u in reserves if u.is_idle and u.health_percentage >= 0.5]
        ground = [u for u in idle if not u.is_flying and u.can_attack_ground]
        if power_of(ground) < 12:
            return False
        self.defended = None
        start = escort_anchor(ground, motion.home)
        sites = (
            type(start)(p)
            for p in around(start, 2, 8)
            if dist(p, site) <= 18 and dist(p, motion.home) < dist(p, motion.target)
        )
        minerals = [m.position for m in ai.mineral_field]
        structures = [(s.position, s.radius + 3) for s in ai.structures if not s.is_flying]
        point = self.clear_pocket(start, sites, minerals, structures, attempts=3)
        if point is None:
            return False
        group = self.connected_pickup(point, idle)
        if power_of(u for u in group if not u.is_flying) < 12:
            return False
        previous = self.assembling
        if not self.release(now, group, reserves):
            self.assembling = previous
            return False
        self.active.update(u.tag for u in group)
        self.recalling.difference_update(self.active)
        motion.emit("field_departure", point=tuple(point), base=tag)
        return True

    def assemble(self, now, reserves):
        motion = self.motion
        exits = getattr(motion, "exits", None)
        if self.terran():
            if self.depart_after_defense(now, reserves):
                return
            rally = self.stage.rally = self.terran_rally(now, reserves)
            if rally is None:
                self.waiting(now, "no_safe_rally_or_route", reserves)
                return
        elif exits:
            rally = self.stage.rally = exits.rally()
            if rally is None or not self.stage.safe(rally):
                return
        else:
            rally = self.stage.regroup(now, reserves, None)
            if rally is None:
                return
        gathered = []
        busy = []
        for u in reserves:
            returning = u.tag in self.recalling
            if not returning and not u.is_idle and motion.last.get(u.tag) != ("move", rally):
                busy.append(u)
                continue
            if dist(u.position, rally) <= 8:
                self.recalling.discard(u.tag)
                gathered.append(u)
            elif (returning or u.is_idle) and now >= self.last_move.get(u.tag, 0):
                self.last_move[u.tag] = now + round(2 * FPS)
                if (u.is_flying or self.stage.path(u.position, rally)) and motion.send(
                    u, "move", rally
                ):
                    self.recalling.discard(u.tag)
        if self.release(now, gathered, reserves):
            self.active.update(u.tag for u in gathered)
            self.defended = None
        elif not self.active and now >= self.next_wait:
            reason = "assembly"
            if now < self.retry_at:
                reason = "path"
            elif now < self.next_batch:
                reason = "cooldown"
            elif power_of(busy):
                reason = "busy"
            self.waiting(
                now, reason, reserves, gathered_power=power_of(gathered), busy_power=power_of(busy)
            )

    def front(self, active):
        """Keep marching reserves from shifting the army's center back past the fight."""
        ground = [u for u in active if not u.is_flying and u.can_attack_ground]
        motion = self.motion
        forward = [
            u for u in ground if dist(u.position, motion.target) < dist(u.position, motion.home)
        ]
        if forward and power_of(forward) * 2 >= power_of(ground):
            ground = forward
        return escort_anchor(ground, motion.home)

    def meet_reinforcements(self, point, troops, visible):
        """A narrow loss with real help approaching merits a short local regroup."""
        rally = self.stage.rally or self.motion.home
        previous = self.meeting
        candidates = [previous] if previous is not None else []
        for gap in (10, 14, 18):
            if dist(point, rally) < gap + 5:
                break
            site = point.towards(rally, gap)
            if site != previous:
                candidates.append(site)
        self.meeting = None
        for site in candidates:
            if not self.stage.safe(site) or any(
                (e.can_attack_ground or e.type_id.name == "BUNKER")
                and dist(e.position, site) <= max(9, e.ground_range + 3)
                for e in visible
            ):
                continue
            if dist(point, site) > 2:
                route = self.stage.path(point, site)
                if not route or dist(route[-1], site) > 2:
                    continue
            self.meeting = site
            if site != previous:
                self.motion.emit("field_meeting", point=tuple(map(float, site)))
            break
        if self.meeting is None:
            # Release the old Move even if there is no route back home this turn.
            if previous is not None:
                for u in troops:
                    if u.tag in self.active and self.motion.last.get(u.tag) == ("move", previous):
                        self.motion.send(u, "stop", None)
            return False
        for u in troops:
            if u.tag in self.active and dist(u.position, self.meeting) > 3:
                self.motion.send(u, "move", self.meeting)
        return True

    def assess_front(self, now, free):
        wave = getattr(self.motion, "wave", None)
        fight = getattr(wave, "engagement", None)
        if not fight or not self.active:
            return False
        ai = self.motion.ai
        active = [u for u in free if u.tag in self.active]
        point = self.front(active)
        visible = [
            e
            for pool in (ai.enemy_units, ai.enemy_structures)
            for e in pool
            if targetable(e) and not e.is_hallucination and not self.passive_scout(e)
        ]
        report = fight.assess(now, point, active, free, visible, self.active)
        self.pressing = report.pressing
        self.hold_reserves = report.danger or report.action == "regroup"
        if report.action == "regroup" and self.meet_reinforcements(point, free, visible):
            return True
        self.meeting = None
        if report.action in {"withdraw", "stalled", "regroup"}:
            self.recall(now, "timeout" if report.action == "stalled" else "withdraw")
        return False

    def advance(self, now, attackers):
        motion = self.motion
        ground = [u for u in attackers if not u.is_flying]
        point = self.front(attackers)
        engaged = any(
            targetable(enemy) and dist(enemy.position, point) < 14 and not self.passive_scout(enemy)
            for pool in (motion.ai.enemy_units, motion.ai.enemy_structures)
            for enemy in pool
        )
        if engaged or not ground:
            self.route = GroundApproach()
            target = motion.target
        else:
            goal = self.route.advance(now, point, motion.target, lambda: self.path_to_front(point))
            target = type(point)(goal)
        ready = []
        for u in attackers:
            if (
                not engaged
                and u.is_idle
                and motion.last.get(u.tag) == ("attack", target)
                and now - self.last_attack.get(u.tag, -1000) < 2 * FPS
            ):
                continue
            ready.append(u)
            self.last_attack[u.tag] = now
        if ready:
            motion.fight(ready, target)

    def direct(self, free):
        """Count moving reserves too, without stealing their existing commands."""
        motion = self.motion
        ai = motion.ai
        now = ai.state.game_loop
        # Siege removes a Tank from Movement.troops until it can move again.
        # Keep its membership only. The mobile force still owns all orders.
        present = {u.tag for u in free}
        wave = getattr(motion, "wave", None)
        if self.terran() and wave and wave.active:
            for tag in self.active - present:
                unit = ai.unit_tag_dict.get(tag)
                if unit is not None and unit.type_id.name == "SIEGETANKSIEGED":
                    present.add(tag)
        self.active.intersection_update(present)
        if self.assess_front(now, free):
            return
        if not self.active:
            self.route = GroundApproach()
            self.last_attack.clear()
        available = [
            u
            for u in free
            if u.tag not in ai.unit_tags_received_action
            and not u.is_transforming
            and not incapacitated(u)
        ]
        if self.active and not any(u.can_attack_ground and u.tag in self.active for u in free):
            self.recalling.update(self.active)
            self.active.clear()
        if self.active:
            self.active.update(
                u.tag
                for u in available
                if u.is_idle and u.type_id.name in {"MEDIVAC", "OBSERVER", "RAVEN"}
            )
        reserves = [u for u in available if u.tag not in self.active]
        if reserves:
            self.assemble(now, reserves)
        if not self.active and len(available) < len(free):
            self.waiting(now, "unavailable", free, available_power=power_of(available))
        attackers = [
            u
            for u in available
            if u.tag in self.active
            and not (
                u.is_idle
                and dist(u.position, motion.target) <= 1
                and motion.last.get(u.tag) == ("attack", motion.target)
            )
        ]
        if attackers:
            self.advance(now, attackers)
