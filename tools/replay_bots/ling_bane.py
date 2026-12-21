"""Committed Ling–Bane attacks against Terran, using only the Zerg worker's observations."""

from collections import Counter
from dataclasses import dataclass
from math import cos, dist, pi, sin

from companion.opponents.tracker import FPS
from tools.replay_bots.pressure import targetable
from tools.replay_bots.zerg_squads import RADIUS, GroundSquad


def committed_build(plan):
    """Infer a Drone cut and sustained early Ling production, not just a Nest."""
    if plan["race"] != "Zerg" or plan.get("against") != "Terran" or plan["style"] != "Timing":
        return False
    counts = Counter()
    first_ling = float("inf")
    last_drone = 0
    for goal in plan["goals"]:
        kind = goal["kind"]
        if kind == "DRONE":
            last_drone = max(last_drone, goal["start"])
        elif kind == "ZERGLING":
            first_ling = min(first_ling, goal["start"])
        if kind in {"LAIR", "ROACHWARREN", "ROACH", "HYDRALISKDEN", "SPIRE"}:
            return False
        if goal["start"] <= 210 * FPS:
            counts[kind] += goal["count"]
    return (
        0 < counts["DRONE"] <= 10
        and last_drone < first_ling
        and counts["HATCHERY"] <= 1
        and counts["ZERGLING"] >= 20
        and counts["BANELING"] >= 6
    )


def threatens(enemy, point):
    return (enemy.can_attack_ground or enemy.type_id.name == "BUNKER") and dist(
        enemy.position, point
    ) <= max(9, enemy.ground_range + 4)


@dataclass(frozen=True, slots=True)
class Wall:
    tag: int
    position: tuple


class LingBaneAllIn(GroundSquad):
    """New hatches stage below the enemy ramp. A setback only ends one wave."""

    # These groups form at the enemy ramp. Re-centering them during the
    # charge would recall the Banelings when the faster escort hangs back.
    regroup_en_route = False

    def __init__(self, motion):
        super().__init__(motion)
        banes = sorted(
            (j["start"], j["end"])
            for j in motion.goals
            if j["kind"] == "BANELING"
            for _ in range(j["count"])
        )
        self.escort_at = banes[0][0] - round(8 * FPS)
        self.deadline = banes[5][1] + round(12 * FPS)
        self.formed_since = None
        self.parents = set()
        self.hide = None
        self.next_hide_check = 0
        self.forward = None
        self.waiting_since = None
        self.survivors = set()
        self.finishing = None
        self.killed = False
        self.breaching_since = None
        self.leading_since = None
        self.join_since = None
        self.wall = None
        self.main_cleared = False
        self.checked_sites = set()
        self.cleanup_tag = None
        self.search_site = None

    def main_targets(self, visible):
        return [
            e
            for e in visible
            if not e.is_flying
            and e.type_id.name != "SUPPLYDEPOTLOWERED"
            and (e.is_structure or e.can_attack_ground or e.type_id.name == "SCV")
            and dist(e.position, self.motion.target) <= 16
        ]

    def objective(self, visible):
        """After clearing the main, check known ground targets and the natural."""
        self.cleanup_tag = None
        if not self.main_cleared or self.main_targets(visible):
            self.main_cleared = False
            self.search_site = None
            return self.motion.target
        structures = [
            e
            for e in visible
            if e.is_structure and not e.is_flying and e.type_id.name != "SUPPLYDEPOTLOWERED"
        ]
        if structures:
            return min(structures, key=lambda e: dist(e.position, self.anchor)).position
        natural = self.ai.mediator.get_enemy_nat
        if self.search_site is None and dist(self.anchor, natural) <= RADIUS:
            # Contact with a lowered Depot can suppress the "cleared" event.
            self.search_site = natural
        if self.search_site is not None:
            for enemy in visible:
                if (
                    not enemy.is_flying
                    and not enemy.is_structure
                    and targetable(enemy)
                    and (enemy.can_attack_ground or enemy.type_id.name == "SCV")
                    and dist(enemy.position, self.anchor) <= 16
                ):
                    return enemy.position
            # Leave lowered gates alone during the breach and main attack.
            # Only finish one once the two bases have both been swept.
            depots = [
                e
                for e in visible
                if e.type_id.name == "SUPPLYDEPOTLOWERED"
                and targetable(e)
                and not e.is_hallucination
            ]
            if depots:
                depot = min(depots, key=lambda e: dist(e.position, self.anchor))
                self.cleanup_tag = depot.tag
                return depot.position
            if self.safe(self.search_site):
                return self.search_site
            self.search_site = None
        return natural

    def screened_path(self, start, end, visible):
        def safe(point):
            return self.safe(point) and not any(threatens(e, point) for e in visible)

        if not safe(end):
            return False
        path = self.path(start, end)
        return bool(path) and dist(path[-1], end) <= 2 and all(safe(p) for p in path)

    def outskirts(self):
        """Check the mineral lines first, then scout expansion sites on the enemy half."""
        natural = self.ai.mediator.get_enemy_nat
        main = self.motion.target
        for site in (natural, main):
            for direction in range(8):
                angle = direction * pi / 4
                yield type(site)((site[0] + 12 * cos(angle), site[1] + 12 * sin(angle)))

        for site in sorted(self.ai.expansion_locations_list, key=lambda p: dist(p, natural)):
            if (
                dist(site, main) < dist(site, self.motion.home)
                and min(dist(site, natural), dist(site, main)) > RADIUS
            ):
                yield site

    def sweep(self, now, group, point, visible):
        for tile in self.outskirts():
            if tile in self.checked_sites or not self.ai.in_map_bounds(tile):
                continue
            if self.ai.is_visible(tile) or dist(point, tile) <= RADIUS:
                self.checked_sites.add(tile)
                continue
            if not self.screened_path(point, tile, visible):
                continue
            self.search_site = tile
            self.progress = now
            self.next_stall_check = now + round(10 * FPS)
            self.motion.emit("squad", phase="search", target=tuple(map(float, tile)))
            self.order_attack(now, group, tile, visible)
            return True
        return False

    def approach(self):
        mediator = self.ai.mediator
        try:
            ramp = mediator.get_enemy_ramp
            return ramp.bottom_center if ramp else mediator.get_enemy_nat
        except (ValueError, ZeroDivisionError):
            # Maps without a standard ramp can still have a reachable natural.
            return mediator.get_enemy_nat

    def prepare_parents(self, now, troops, visible):
        """Send the first four, then the remaining pair, to a flank for their morphs."""
        if now >= self.deadline:
            return troops
        lings = [u for u in troops if u.type_id.name == "ZERGLING"]
        if not self.parents and len(lings) < 4 and now < self.escort_at:
            return []
        if len(self.parents) < 6 and now < self.escort_at:
            for u in lings:
                self.parents.add(u.tag)
                if len(self.parents) == 6:
                    break
        parents = [u for u in lings if u.tag in self.parents]
        if not parents:
            return troops
        if self.hide and (
            not self.safe(self.hide) or any(threatens(e, self.hide) for e in visible)
        ):
            self.hide = None
        if self.hide is None and now >= self.next_hide_check:
            self.next_hide_check = now + round(2 * FPS)
            low = self.approach()
            near = low.towards(self.motion.home, 10)
            dx, dy = near[0] - low[0], near[1] - low[1]
            for side in (2.6, -2.6, 1.8, -1.8):
                tile = type(low)((near[0] + side * dy, near[1] - side * dx))
                if (
                    self.safe(tile)
                    and not any(threatens(e, tile) for e in visible)
                    and self.path(parents[0].position, tile)
                    and self.path(tile, low)
                ):
                    self.hide = tile
                    self.motion.emit("squad", phase="flank", target=tuple(tile))
                    break
        if self.hide:
            for u in parents:
                if dist(u.position, self.hide) > 2:
                    self.motion.send(u, "move", self.hide)
        if not self.hide and now >= self.escort_at:
            return troops
        return [u for u in troops if u.type_id.name != "ZERGLING" or u.tag not in self.parents]

    def forward_rally(self, now, start, visible):
        home = self.motion.home
        origin = self.ai.mediator.get_own_nat
        approach = self.approach()
        # A retreat after an interception must not route the survivors or
        # their replacements through the very defenders they just fled.
        screens = [
            e.position
            for e in visible
            if dist(home, approach) / 2 < dist(home, e.position) < dist(home, approach)
            and threatens(e, home.towards(approach, dist(home, e.position)))
        ]
        if screens:
            approach = min(screens, key=lambda p: dist(home, p))

        def clear(tile):
            return (
                dist(home, tile) < dist(home, approach)
                and self.safe(tile)
                and not any(threatens(e, tile) for e in visible)
            )

        if now < self.check_at and (self.forward is None or clear(self.forward)):
            return self.forward
        self.forward = None
        self.check_at = now + round(3 * FPS)
        for gap in (8, 14, 22, 32):
            tile = approach.towards(home, gap)
            if not clear(tile) or not self.path(origin, tile):
                continue
            if dist(start, tile) > RADIUS and not self.path(start, tile):
                continue
            self.forward = tile
            break
        if self.forward is None:
            for tile in reversed(self.path(origin, approach)):
                if (
                    dist(approach, tile) >= 8
                    and clear(tile)
                    and (dist(start, tile) <= RADIUS or self.path(start, tile))
                ):
                    self.forward = tile
                    break
        return self.forward

    def handle_interception(self, reserves, visible):
        """Only divert troops in immediate danger. Keep remote pairs on their route."""
        for enemy in visible:
            if enemy.is_structure or not enemy.can_attack_ground or enemy.type_id.name == "SCV":
                continue
            local = [
                u
                for u in reserves
                if u.tag not in self.survivors
                and dist(u.position, enemy.position) <= max(6, enemy.ground_range + 1)
            ]
            if not local:
                continue
            lings = [u for u in local if u.type_id.name == "ZERGLING"]
            fight = (
                len(lings) >= 6
                and not enemy.is_flying
                and not self.ai.combat.outmatched(local, visible)
            )
            home = self.motion.home
            cover = enemy.position.towards(home, 13) if dist(home, enemy.position) > 13 else home
            diverted = set()
            for u in local:
                if fight and u.type_id.name == "ZERGLING":
                    self.motion.send(u, "attack", enemy)
                elif self.safe(cover):
                    self.motion.send(u, "move", cover)
                else:
                    continue
                diverted.add(u.tag)
            reserves = [u for u in reserves if u.tag not in diverted]
        return reserves

    def stage(self, now, reserves, visible):
        if reserves and visible:
            reserves = self.handle_interception(reserves, visible)
        if not reserves:
            self.formed_since = self.waiting_since = self.join_since = None
            return []
        opening = self.motion.started is None and self.motion.intent == "speed"
        if opening:
            reserves = self.prepare_parents(now, reserves, visible)
            if not reserves or now < self.escort_at:
                return []
        rally = self.forward_rally(now, reserves[0].position, visible)
        if rally is None:
            self.formed_since = self.waiting_since = None
            return []
        self.rally = rally
        gathered = []
        for u in reserves:
            if dist(u.position, self.rally) <= RADIUS:
                gathered.append(u)
            else:
                self.motion.send(u, "move", self.rally)
        # A continuous stream of new Eggs shouldn't keep everyone waiting.
        # A second sizeable group still travelling to the rally should.
        split = len(gathered) * 5 < len(reserves) * 4
        if opening and split and now < self.deadline + 20 * FPS:
            self.formed_since = None
            return []
        if opening and now < self.deadline:
            banes = sum(u.type_id.name == "BANELING" for u in gathered)
            if banes < 6 or len(gathered) - banes < 10:
                self.formed_since = None
                return []
            if self.formed_since is None:
                self.formed_since = now
            # Confirm formation on the next observation. The slower Banes
            # get a head start on the ramp instead of waiting here.
            if now - self.formed_since < 0.5 * FPS:
                return []
        if not gathered:
            self.waiting_since = self.join_since = None
            return []
        if opening:
            return gathered
        if self.tags:
            self.reinforce(now, gathered, visible)
            return []
        if self.waiting_since is None:
            self.waiting_since = now
        waited = now - self.waiting_since
        # Let the incoming pairs catch up. Even the last remnant gets a
        # final attempt when production stops or the Hatchery is destroyed.
        if waited < 2 * FPS:
            return []
        returning = any(
            u.tag in self.survivors and dist(u.position, self.rally) > RADIUS for u in reserves
        )
        if waited < 10 * FPS and all(u.tag in self.survivors for u in gathered):
            return []
        if waited < 25 * FPS and (split or returning or len(gathered) < 8):
            return []
        if self.wall and waited < 25 * FPS:
            self.depot(visible)
            if self.wall and sum(u.type_id.name == "BANELING" for u in gathered) < 2:
                return []
        self.survivors.clear()
        self.waiting_since = None
        return gathered

    def launch(self, now, group, reason, *, via=None):
        super().launch(now, group, reason, via=via)
        self.join_since = None
        self.leading_since = None
        if (
            not self.main_cleared
            and dist(self.rally, self.approach()) <= 32
            and any(u.type_id.name == "BANELING" for u in group)
        ):
            self.leading_since = now
            self.hold = self.rally

    def reinforce(self, now, gathered, visible):
        """Join a nearby attack or an ongoing fight beyond the rally in packs."""
        if self.join_since is None:
            self.join_since = now
        if self.weak_since is not None or self.leading_since is not None:
            return
        if self.finishing is not None or self.breaching_since is not None:
            return
        target = self.objective(visible)
        ahead = dist(self.anchor, target) < dist(self.rally, target)
        if len(gathered) < 6 and now - self.join_since < 4 * FPS:
            return
        if not ahead and dist(self.anchor, self.rally) > RADIUS:
            return
        self.join_since = None
        self.tags.update(u.tag for u in gathered)
        self.initial += len(gathered)
        self.motion.emit("squad", phase="reinforce", tags=sorted(u.tag for u in gathered))
        for u in gathered:
            self.motion.send(u, "attack", target)

    def observe_deaths(self, dead):
        if self.finishing in dead:
            self.killed = True
        if self.wall and self.wall.tag in dead:
            self.wall = None

    def depot(self, visible):
        """Only a witnessed gap or a death report can clear a remembered wall."""
        low = self.approach()
        wall = [e for e in visible if dist(e.position, low) <= RADIUS]
        if any(e.type_id.name == "SUPPLYDEPOTLOWERED" for e in wall):
            self.wall = None
            return None
        raised = [e for e in wall if e.type_id.name == "SUPPLYDEPOT"]
        if raised:
            return min(raised, key=lambda e: (dist(e.position, low), e.tag))
        if self.wall and self.ai.is_visible(self.wall.position):
            self.wall = None
        return None

    def order_attack(self, now, group, destination, nearby):
        """Lead up the ramp, break a visible wall, then focus on the main."""
        in_main = dist(self.anchor, self.motion.target) <= 13
        depot = None if self.main_cleared or (in_main and not self.wall) else self.depot(nearby)
        if depot is not None:
            self.breach(now, group, destination, nearby, depot)
            return
        if self.wall and self.breaching_since is not None:
            self.withdraw(now, group, self.anchor, nearby, False, "wall_held")
            return
        self.breaching_since = None
        if self.leading_since is not None:
            if self.lead(now, group, destination, nearby):
                return
            self.leading_since = None
            self.motion.emit("squad", phase="escort", tags=sorted(self.tags))
        if not self.main_cleared and in_main:
            self.inside(group, nearby)
            return
        if self.cleanup_tag is not None:
            for e in nearby:
                if e.tag == self.cleanup_tag and e.position == destination and targetable(e):
                    destination = e
                    break
        super().order_attack(now, group, destination, nearby)

    def lead(self, now, group, destination, nearby):
        """A lowered or unseen Depot still leaves a narrow approach."""
        banes = [u for u in group if u.type_id.name == "BANELING"]
        main = self.motion.target
        lip = dist(self.approach(), main)
        if not banes or now - self.leading_since >= 4 * FPS:
            return False
        if sum(dist(u.position, main) <= lip for u in banes) * 2 >= len(banes):
            return False
        if any(not e.is_flying and not e.is_structure and threatens(e, self.hold) for e in nearby):
            return False
        if now == self.leading_since:
            self.motion.emit("squad", phase="lead", tags=sorted(u.tag for u in banes))
        for u in group:
            if u.type_id.name == "BANELING":
                self.motion.send(u, "attack", destination)
            elif not u.is_idle or dist(u.position, self.hold) > 1:
                self.motion.send(u, "move", self.hold)
        return True

    def inside(self, group, nearby):
        """Fight through defenders to the mineral line, then disable production."""
        targets = self.main_targets(nearby)
        if not targets and dist(self.anchor, self.motion.target) <= RADIUS:
            # A lowered Depot can count as contact long after the base fell.
            self.main_cleared = True
            target = self.objective(nearby)
            self.motion.emit("squad", phase="sweep", target=tuple(target))
            for u in group:
                self.motion.send(u, "attack", target)
            return
        defenders = [
            e
            for e in targets
            if not e.is_structure and e.type_id.name != "SCV" and e.can_attack_ground
        ]
        workers = [e for e in targets if e.type_id.name == "SCV"]
        production = [e for e in targets if e.type_id.name in {"BARRACKS", "FACTORY", "STARPORT"}]
        buildings = [e for e in targets if e.is_structure]
        for u in group:
            threats = [e for e in defenders if dist(u.position, e.position) <= 8]
            close = [e for e in workers if dist(u.position, e.position) <= 10]
            choices = threats or close or production or buildings or targets
            target = min(
                choices,
                key=lambda e: (dist(u.position, e.position), e.tag),
                default=self.motion.target,
            )
            self.motion.send(u, "attack", target)

    def breach(self, now, group, destination, nearby, depot):
        banes = [u for u in group if u.type_id.name == "BANELING"]
        if self.breaching_since is None:
            if not any(dist(u.position, depot.position) <= 12 for u in banes or group):
                if self.leading_since is not None and self.lead(now, group, destination, nearby):
                    return
                super().order_attack(now, group, destination, nearby)
                return
            self.leading_since = None
            self.breaching_since = now
            self.hold = (
                max(group, key=lambda u: dist(u.position, depot.position)).position
                if banes
                else None
            )
            self.motion.emit("squad", phase="breach", target=depot.tag)
        self.wall = Wall(depot.tag, depot.position)
        if (self.hold and not banes) or now - self.breaching_since >= 6 * FPS:
            self.withdraw(now, group, self.anchor, nearby, False, "wall_held")
            return
        low = self.approach()
        exposed = [
            e
            for e in nearby
            if not e.is_structure
            and not e.is_flying
            and e.can_attack_ground
            and dist(e.position, self.motion.home) < dist(low, self.motion.home)
        ]
        for u in group:
            if u.type_id.name == "BANELING" or self.hold is None:
                self.motion.send(u, "attack", depot)
                continue
            defender = min(exposed, key=lambda e: dist(u.position, e.position), default=None)
            if defender and dist(u.position, defender.position) <= 5:
                self.motion.send(u, "attack", defender)
            elif not u.is_idle or dist(u.position, self.hold) > 1:
                self.motion.send(u, "move", self.hold)

    def finish_hellion(self, now, group, point, visible):
        if self.finishing is not None and now >= self.finish_until:
            return False
        if len(group) < 8 or any(dist(u.position, point) > RADIUS for u in group):
            return False
        if sum(u.health_percentage for u in group) < len(group) * 0.45:
            return False
        threats = [e for e in visible if any(threatens(e, u.position) for u in group)]
        if len(threats) != 1 or threats[0].type_id.name != "HELLION":
            return False
        enemy = threats[0]
        if self.finishing is not None and enemy.tag != self.finishing:
            return False
        ready = [
            u
            for u in group
            if u.type_id.name == "ZERGLING"
            and u.weapon_cooldown <= 12
            and dist(u.position, enemy.position) <= 3
        ]
        if (
            len(ready) < 2
            or sum(u.calculate_damage_vs_target(enemy)[0] for u in ready) < enemy.health
        ):
            return False
        if self.finishing is None:
            self.finishing = enemy.tag
            self.finish_until = now + round(2 * FPS)
            self.motion.emit("squad", phase="finish", target=enemy.tag)
        rear = min(group, key=lambda u: dist(self.motion.home, u.position)).position
        for u in group:
            if u.type_id.name == "ZERGLING":
                self.motion.send(u, "attack", enemy)
            else:
                self.motion.send(u, "move", rear)
        return True

    def withdraw(self, now, group, point, visible, weak, reason):
        if (
            reason == "cleared"
            and not self.main_cleared
            and dist(point, self.motion.target) <= RADIUS
        ):
            self.anchor = point
            self.inside(group, visible)
            return
        if (
            reason == "losses"
            and not self.killed
            and not weak
            and now - self.started < 100 * FPS
            and self.finish_hellion(now, group, point, visible)
        ):
            return
        if (
            reason in {"losses", "stalled"}
            and not weak
            and len(group) >= 4
            and dist(point, self.motion.target) <= 13
            and sum(u.health_percentage for u in group) >= len(group) * 0.45
            and self.main_targets(visible)
        ):
            # Previous losses are a bad signal when the surviving army has
            # broken in and the remaining defenders can no longer hold it.
            self.finishing = None
            self.killed = False
            self.initial, self.spent = len(group), 0
            self.started = self.progress = now
            self.motion.emit("squad", phase="press", tags=sorted(self.tags))
            self.order_attack(now, group, self.motion.target, visible)
            return
        if (
            reason == "cleared"
            and self.main_cleared
            and not weak
            and self.sweep(now, group, point, visible)
        ):
            return
        self.search_site = None
        if self.killed:
            reason = "finished"
        self.finishing = None
        self.killed = False
        self.breaching_since = None
        self.leading_since = None
        self.survivors = self.tags.copy()
        self.waiting_since = None
        self.check_at = now
        self.rally = self.forward_rally(now, point, visible)
        self.return_to_rally(group, reason, self.rally or point)
