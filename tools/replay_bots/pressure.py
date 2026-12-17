"""Lightweight squad control with a single focus and delayed reactions.

Targets for a replay attack are local decisions. This code has no access to the
other worker, observer, hidden army, map vision or a supply comparison.
"""

from collections import Counter
from math import dist

from companion.opponents.continuation import FORCES, SUPPORT
from companion.opponents.tracker import FPS
from tools.replay_bots.airlift import Drops
from tools.replay_bots.battle_support import Scanner, cast, channeling, consume
from tools.replay_bots.continuity import reserved_tags
from tools.replay_bots.director import strength
from tools.replay_bots.schedule import only_construction_left
from tools.replay_bots.tunnels import Tunnels
from tools.replay_bots.zerg_squads import MELEE, GroundSquad, minimum

MODES = {
    "SIEGETANKSIEGED": "SIEGETANK",
    "WIDOWMINEBURROWED": "WIDOWMINE",
    "THORAP": "THOR",
    "LIBERATORAG": "LIBERATOR",
    "VIKINGASSAULT": "VIKINGFIGHTER",
    "LURKERMPBURROWED": "LURKERMP",
    "OBSERVERSIEGEMODE": "OBSERVER",
    "WARPPRISMPHASING": "WARPPRISM",
    "GHOSTALTERNATE": "GHOST",
}
UNPACK = {
    "SIEGETANKSIEGED": ("UNSIEGE_UNSIEGE", 14),
    "WIDOWMINEBURROWED": ("BURROWUP_WIDOWMINE", 7),
    "LURKERMPBURROWED": ("BURROWUP_LURKER", 11),
    "LIBERATORAG": ("MORPH_LIBERATORAAMODE", 11),
}
CASTERS = {"INFESTOR", "VIPER", "SWARMHOSTMP", "DISRUPTOR"}
SKIRMISHERS = {"MARINE", "MARAUDER", "STALKER", "ROACH", "HYDRALISK"}


def incapacitated(unit):
    """Keep disabled units in their squad but wait for SC2 to release them."""
    return any(b.name in {"GRAVITONBEAM", "ORACLESTASISTRAPTARGET", "STASIS"} for b in unit.buffs)


def targetable(unit):
    """Ares may remember the unit after it burrows or leaves vision."""
    return unit.is_visible and not unit.is_memory and unit.can_be_attacked


def escort_anchor(fighters, fallback):
    """Stay with real troops even when two fronts surround empty ground."""
    if not fighters:
        return fallback
    points = [u.position for u in fighters]
    middle = tuple(sum(axis) / len(points) for axis in zip(*points, strict=True))
    return min(points, key=lambda p: dist(p, middle))


def needs_escort_move(unit, center, radius):
    """Keep following an existing order while the group's center drifts a little."""
    if dist(unit.position, center) <= radius:
        return False
    order = unit.order_target
    return not isinstance(order, tuple) or dist(order, center) > 2.5


def kind(unit):
    name = unit.type_id.name
    return MODES.get(name, name)


def counts(group):
    return Counter(kind(u) for u in group)


def choose(group, wanted, wait):
    """Match the recorded squad. Wait briefly for missing members after damage."""
    remaining = Counter(wanted)
    picked = []
    for u in group:
        name = kind(u)
        if remaining[name] > 0:
            remaining[name] -= 1
            picked.append(u)
    complete = counts(picked)
    melee = sum(wanted.get(name, 0) for name in MELEE)
    if melee and picked:
        # A late replay wave can adapt to losses without sending a token
        # replacement pair. Keep the requested size of deliberate small raids.
        required = minimum(min(24, melee))
        if wait >= 24 * FPS and melee > 12:
            required = min(required, max(12, round(melee * 0.62)))
        present = sum(complete[name] for name in MELEE)
        if present < required:
            # A single Roach must not let a pair bypass the rally. A strong
            # mixed army can go without a handful of late reinforcements.
            if present < min(8, melee):
                picked = [u for u in picked if kind(u) not in MELEE]
                complete = counts(picked)
            if complete.keys() - SUPPORT <= MELEE or strength(complete) < 0.62 * strength(wanted):
                return []
    missing_core = any(
        not complete[name] and strength({name: n}) >= strength(wanted) * 0.2
        for name, n in wanted.items()
    )
    if not missing_core and strength(complete) >= 0.62 * strength(wanted):
        return picked
    if wait < 24 * FPS:
        return []
    # The source player may have had a larger economy. Commit with available
    # troops from that army even when an enemy is holding the approach.
    if strength(counts(picked)):
        return picked
    if wait < 40 * FPS or not strength(counts(group)):
        return []
    if 0 < sum(kind(u) in MELEE for u in group) < 8:
        group = [u for u in group if kind(u) not in MELEE]
        if not strength(counts(group)):
            return []
    return group


class Pressure:
    def __init__(self, movement, director, race):
        self.motion = movement
        self.ai = movement.ai
        self.director = director
        self.allowed = FORCES[race]
        self.zerg = race == "Zerg"
        self.melee = GroundSquad(movement) if self.zerg else None
        self.committed = set()
        self.drops = Drops(race, getattr(director, "drops", ()))
        self.tunnels = Tunnels(getattr(director, "tunnels", ()))
        self.since = None
        self.last_push = None
        self.next_order = 0
        self.special = {}
        self.quiet_since = {}
        self.matrix_until = {}
        self.snipe_until = {}
        self.next_consume = 0
        self.scanner = Scanner() if race == "Terran" else None
        self.contact = {}
        self.defending = False
        self.scouted = set()
        self.known_buildings = {}
        self.destination = movement.target

    @property
    def held(self):
        return self.drops.held | self.tunnels.held

    def army(self):
        ai = self.ai
        busy = self.motion.picked | ai.replay_production.reserved_tags | self.held
        if self.zerg:
            busy |= reserved_tags(ai.combat)
            busy |= getattr(self.motion, "gathering", set()) - self.committed
        return [
            u
            for u in ai.units.ready
            if u.tag not in busy and kind(u) in self.allowed and not u.is_hallucination
        ]

    def launch(self, now, group, goal, veterans=()):
        director = self.director
        wave = director.waiting_wave()
        if wave:
            at, wanted = wave
            # A second move-out may reuse surviving troops. Prefer fresh units
            # without demanding a second copy of an army already in the field.
            chosen = choose([*group, *veterans], wanted, director.clock - at)
            if not chosen:
                if self.zerg and director.clock - at >= 40 * FPS:
                    # Do not let an unavailable old composition permanently
                    # block the next recorded wave or the final army.
                    director.dispatched()
                    self.ai.event("squad", phase="missed", at=at, reason="insufficient_force")
                return
            director.dispatched()
            reason = "recorded"
        else:
            if goal.recovering or director.cursor < len(director.waves):
                return
            # A reliable quiet interval stays quiet. When tracking ends or
            # no outgoing order exists, take initiative with rebuilt forces.
            if (
                not goal.expired
                and director.waves
                and (director.lost is None or director.clock < director.lost)
            ):
                return
            if now - (self.last_push if self.last_push is not None else self.since) < 32 * FPS:
                return
            force = strength(goal.army)
            if not force:
                return
            # A very short recorded game can end with only a Marine or a
            # handful of Lings. The launch threshold must still be attainable.
            threshold = min(30, force, max(3, force * 0.66))
            # Reinforce a standing army, but one surviving Marine should not
            # keep sending tiny replacement squads into a lost fight.
            if veterans:
                threshold = min(threshold, max(6, threshold - strength(counts(veterans))))
            if strength(counts(group)) < threshold:
                return
            chosen = group
            reason = "end" if goal.expired else "initiative"
            at = None
        self.committed.update(u.tag for u in chosen)
        self.last_push = now
        self.ai.event(
            "push",
            source=reason,
            at=at,
            source_loop=director.clock,
            group=dict(counts(chosen)),
            size=len(self.committed),
        )

    def destination_for(self, group, visible):
        """Clear the known start, then scout expansion sites under normal vision."""
        ai = self.ai
        if not group:
            return self.destination
        front = min(group, key=lambda u: dist(self.destination, u.position))
        seen = {e.tag: e.position for e in visible if e.is_structure}
        self.known_buildings = {
            tag: point
            for tag, point in self.known_buildings.items()
            if tag not in ai.state.dead_units and not ai.is_visible(point)
        }
        self.known_buildings.update(seen)
        # Don't turn a whole recorded attack back to a proxy in our own base.
        close = [
            p
            for p in self.known_buildings.values()
            if dist(p, self.destination) < 20
            or (dist(p, front.position) < 14 and dist(p, ai.start_location) > 24)
        ]
        if close:
            return min(close, key=lambda p: dist(p, front.position))
        if dist(front.position, self.destination) < 8 and ai.is_visible(self.destination):
            self.scouted.add(self.destination)
            sites = list(self.known_buildings.values()) or [
                p
                for p in ai.expansion_locations_list
                if p not in self.scouted and not ai.is_visible(p)
            ]
            if not sites:
                self.scouted.clear()
                self.destination = self.motion.target
            else:
                self.destination = min(sites, key=lambda p: dist(front.position, p))
        return self.destination

    def react(self, now, visible):
        """Give a newly seen target a short reaction delay, including after fog."""
        visible_tags = {e.tag for e in visible}
        self.contact = {tag: t for tag, t in self.contact.items() if tag in visible_tags}
        return [
            e for e in visible if now - self.contact.setdefault(e.tag, now) >= round(0.42 * FPS)
        ]

    async def follow(self, loop):
        """A last foundation can take a full minute. Honor intervening move-outs."""
        opening = self.ai.opening
        if not opening.end_reason:
            ready = (
                only_construction_left(loop, self.director.cutoff, opening.book.jobs, zerg=True)
                if self.zerg
                else opening.training
            )
            if not ready:
                # A cross-cutoff raid may start loading while the last
                # production goals are still in flight. Keep the opening
                # squad intact and leave the economy clock untouched.
                if (self.drops.active or self.drops.orders) and self.motion.started is not None:
                    await self.drops.update(self, loop, preparing=True)
                return False
            if self.zerg:
                await self.ai.replay_production.update(self.director.update(self.ai))
        if loop >= self.next_order and (self.drops.active or self.drops.orders):
            self.director.update(self.ai)
            await self.drops.update(self, loop)
        if (
            self.zerg
            and opening.end_reason
            and loop >= self.next_order
            and (self.tunnels.orders or self.tunnels.evacuating)
        ):
            self.director.update(self.ai)
            await self.tunnels.update(self, loop)
        self.update()
        return True

    def update(self):
        ai = self.ai
        now = ai.state.game_loop
        goal = self.director.update(ai)
        if self.since is None:
            self.since = now
        if now < self.next_order:
            return
        self.next_order = now + round(0.48 * FPS)
        self.special = {tag: at for tag, at in self.special.items() if at > now}
        self.matrix_until = {tag: at for tag, at in self.matrix_until.items() if at > now}
        self.snipe_until = {tag: at for tag, at in self.snipe_until.items() if at > now}
        army = self.army()
        if self.quiet_since:
            deployed = {u.tag for u in army if u.type_id.name in UNPACK}
            self.quiet_since = {tag: t for tag, t in self.quiet_since.items() if tag in deployed}
        self.committed.intersection_update(u.tag for u in army)
        if self.committed and not any(
            u.tag in self.committed and kind(u) not in SUPPORT for u in army
        ):
            # No fighters left to escort. Drop and tunnel crews have their
            # own controller and are already excluded from this army.
            self.committed.clear()
        visible = self.react(
            now,
            [
                e
                for pool in (ai.enemy_units, ai.enemy_structures)
                for e in pool
                if targetable(e) and not e.is_hallucination
            ],
        )
        fresh = [u for u in army if u.tag not in self.committed]
        veterans = [u for u in army if u.tag in self.committed]
        if self.melee:
            candidates = [
                u
                for u in fresh
                if kind(u) in MELEE
                and u.tag not in ai.unit_tags_received_action
                and not u.is_transforming
                and not incapacitated(u)
            ]
            ready = self.melee.stage(now, candidates, visible)
            fresh = [u for u in fresh if kind(u) not in MELEE]
            if ready and (
                self.director.waiting_wave()
                or len(ready) >= minimum(min(24, max(8, sum(goal.army.get(k, 0) for k in MELEE))))
            ):
                fresh.extend(ready)
        self.launch(now, fresh, goal, veterans)
        attackers = [u for u in army if u.tag in self.committed]
        destination = None
        if self.melee:
            leaving = [u for u in ready if u.tag in self.committed]
            if leaving:
                self.melee.launch(now, leaving, "continuation")
            if self.melee.tags:
                held = self.melee.tags
                destination = self.destination_for(attackers, visible)
                self.melee.advance(now, attackers, visible, destination)
                self.committed -= held - self.melee.tags
                attackers = [u for u in attackers if u.tag in self.committed]
        reserve = [
            u for u in army if u.tag not in self.committed and not (self.zerg and kind(u) in MELEE)
        ]
        threats = [
            e for e in visible if any(dist(e.position, h.position) < 18 for h in ai.townhalls)
        ]
        spent = self.scanner is not None and self.scanner.reveal(ai, now, visible)
        if self.zerg and not threats and now >= self.next_consume:
            tag = consume(ai, reserve, self.special, visible)
            if tag is not None:
                self.special[tag] = now + round(1.1 * FPS)
                self.next_consume = now + round(14 * FPS)
                spent = True
        # Alternate attention between fronts. Ling–Bane squads have already
        # checked their own losses and handled local defense.
        if threats and reserve and (not attackers or not self.defending):
            self.defending = True
            target = min(threats, key=lambda e: dist(e.position, ai.start_location))
            self.orders(now, reserve, target.position, visible, spent)
        elif attackers:
            self.defending = False
            self.orders(
                now,
                attackers,
                destination or self.destination_for(attackers, visible),
                visible,
                spent,
            )
        else:
            self.defending = False
            rally = self.motion.home.towards(self.motion.target, 9)
            regroup = [
                u
                for u in reserve
                if (u.is_idle or kind(u) in SUPPORT) and dist(u.position, rally) > 5
            ]
            if regroup:
                self.orders(now, regroup, rally, visible, spent)

    def ready_to_pack(self, now, unit, target, visible):
        """Allow the squad to regain vision before changing modes to travel."""
        name = unit.type_id.name
        _, radius = UNPACK[name]
        if dist(unit.position, target) <= 5 or any(
            dist(unit.position, e.position) < radius
            and (not e.is_flying or name == "WIDOWMINEBURROWED")
            and (not e.is_structure or name not in {"WIDOWMINEBURROWED", "LIBERATORAG"})
            for e in visible
        ):
            self.quiet_since.pop(unit.tag, None)
            return False
        return now - self.quiet_since.setdefault(unit.tag, now) >= round(2.5 * FPS)

    def orders(self, now, group, target, visible, spent=False):
        fighters = [u for u in group if kind(u) not in SUPPORT | CASTERS]
        center = escort_anchor(fighters, self.motion.home.towards(self.motion.target, 9))
        # Ordinary group orders are coalesced by BurnySC2. One spellcaster
        # may get a separate order in a decision window.
        # Burny groups only consecutive orders. Keep the escorts alongside
        # each other instead of moving each Medivac separately.
        for u in sorted(group, key=lambda unit: kind(unit) in SUPPORT | CASTERS):
            if (
                u.tag in self.ai.unit_tags_received_action
                or (self.melee and u.tag in self.melee.tags)
                or u.tag in self.special
                or u.is_transforming
                or incapacitated(u)
            ):
                continue
            name = u.type_id.name
            if name in {"VIPER", "GHOST", "INFESTOR"} and channeling(u):
                continue
            if name in UNPACK:
                if self.ready_to_pack(now, u, target, visible) and cast(u, {UNPACK[name][0]}):
                    self.quiet_since.pop(u.tag, None)
                    self.special[u.tag] = now + round(2 * FPS)
                continue
            nearby = [e for e in visible if dist(u.position, e.position) < 12]
            ground = [e for e in nearby if not e.is_flying]
            if self.deploy(u, ground, nearby):
                self.special[u.tag] = now + round(1.6 * FPS)
                continue
            if not spent and nearby and self.ability(u, nearby, ground, group):
                pause = {"CORRUPTOR": 6, "PHOENIX": 4, "BATTLECRUISER": 2.7, "DISRUPTOR": 2.5}.get(
                    name, 1.1
                )
                self.special[u.tag] = now + round(pause * FPS)
                spent = True
                continue
            if not spent and name in SKIRMISHERS and self.kite(u, ground):
                spent = True
                continue
            if kind(u) in SUPPORT:
                if (
                    not spent
                    and name == "MEDIVAC"
                    and fighters
                    and u.is_moving
                    and dist(u.position, center) > 14
                    and not needs_escort_move(u, center, 5)
                    and cast(u, {"EFFECT_MEDIVACIGNITEAFTERBURNERS"})
                ):
                    spent = True
                    continue
                if needs_escort_move(u, center, 5):
                    self.motion.send(u, "move", center)
            elif name in CASTERS:
                destination = center if fighters else target
                if needs_escort_move(u, destination, 4):
                    self.motion.send(u, "move", destination)
            elif name == "WIDOWMINE":
                self.motion.send(u, "move", target)
            else:
                self.motion.send(u, "attack", target)

    def kite(self, u, ground):
        """One short step during weapon cooldown, then resume the same attack."""
        if u.weapon_cooldown < 5:
            return False
        closest = min(
            (
                e
                for e in ground
                if not e.is_structure and e.can_attack_ground and e.ground_range <= 2
            ),
            key=lambda e: dist(u.position, e.position),
            default=None,
        )
        if not closest or not 0 < dist(u.position, closest.position) < 3.5:
            return False
        step = u.position.towards(closest.position, -1.5)
        return (
            self.ai.in_map_bounds(step)
            and self.ai.is_visible(step)
            and self.ai.in_pathing_grid(step)
            and self.motion.send(u, "move", step)
        )

    def deploy(self, u, ground, nearby):
        name = u.type_id.name
        if name == "SIEGETANK" and ground:
            return cast(u, {"SIEGEMODE_SIEGEMODE"})
        if name == "LURKERMP" and any(dist(u.position, e.position) < 8 for e in ground):
            return cast(u, {"BURROWDOWN_LURKER"})
        if name == "WIDOWMINE" and any(
            not e.is_structure and dist(u.position, e.position) < 6 for e in nearby
        ):
            return cast(u, {"BURROWDOWN_WIDOWMINE"})
        if name == "LIBERATOR":
            targets = [e for e in ground if not e.is_structure and dist(u.position, e.position) < 7]
            if targets:
                target = min(targets, key=lambda e: dist(u.position, e.position)).position
                return cast(
                    u, {"MORPH_LIBERATORAGMODE", "LIBERATORMORPHTOAG_LIBERATORAGMODE"}, target
                )
        if name == "VIKINGFIGHTER" and ground and len(ground) == len(nearby):
            return cast(u, {"MORPH_VIKINGASSAULTMODE"})
        if name == "VIKINGASSAULT" and len(ground) < len(nearby):
            return cast(u, {"MORPH_VIKINGFIGHTERMODE"})
        if (
            name in {"MARINE", "MARAUDER"}
            and u.health_percentage > 0.75
            and any(not e.is_structure and dist(u.position, e.position) < 7 for e in nearby)
            and not any(b.name.startswith("STIMPACK") for b in u.buffs)
        ):
            return cast(u, {"EFFECT_STIM", "EFFECT_STIM_" + name})
        if name == "ORACLE":
            if ground and not any(b.name == "ORACLEWEAPON" for b in u.buffs):
                return cast(u, {"BEHAVIOR_PULSARBEAMON"})
            if not ground and any(b.name == "ORACLEWEAPON" for b in u.buffs):
                return cast(u, {"BEHAVIOR_PULSARBEAMOFF"})
        return False

    def ghost(self, u, nearby):
        targets = [e for e in nearby if not e.is_structure and dist(e.position, u.position) < 9]
        # A dense group of Zerglings has no shields or energy to drain.
        charged = [e for e in targets if e.shield or e.energy]
        for e in charged:
            if sum(dist(e.position, v.position) < 1.5 for v in charged) >= 3 and cast(
                u, {"EMP_EMP"}, e.position
            ):
                return True
        now = self.ai.state.game_loop
        for e in sorted(targets, key=lambda unit: -unit.health):
            if (
                e.is_biological
                and e.health_max >= 100
                and now >= self.snipe_until.get(e.tag, 0)
                and cast(u, {"EFFECT_GHOSTSNIPE"}, e)
            ):
                self.snipe_until[e.tag] = now + round(1.7 * FPS)
                return True
        return False

    def ability(self, u, nearby, ground, group):
        """Use visible targets and available abilities, with no enemy build inference."""
        name = u.type_id.name
        if name == "RAVAGER":
            targets = [e for e in ground if dist(u.position, e.position) < 9]
            if targets:
                target = max(targets, key=lambda e: (e.is_structure, e.health))
                if all(dist(v.position, target.position) > 1 for v in group):
                    return cast(u, {"EFFECT_CORROSIVEBILE"}, target.position)
        if name == "GHOST":
            return self.ghost(u, nearby)
        if name == "VOIDRAY" and any(
            e.is_armored and dist(e.position, u.position) < 6 for e in nearby
        ):
            return cast(u, {"EFFECT_VOIDRAYPRISMATICALIGNMENT"})
        if name in {"HIGHTEMPLAR", "INFESTOR", "MOTHERSHIP", "DISRUPTOR"}:
            targets = [
                e
                for e in nearby
                if not e.is_structure
                and dist(u.position, e.position) < 8
                and (name != "DISRUPTOR" or not e.is_flying)
            ]
            if name == "HIGHTEMPLAR":
                victim = max(targets, key=lambda e: e.energy, default=None)
                if victim and victim.energy >= 75 and cast(u, {"FEEDBACK_FEEDBACK"}, victim):
                    return True
            for e in targets:
                if sum(dist(v.position, e.position) < 2 for v in targets) >= 3:
                    ability = {
                        "HIGHTEMPLAR": "PSISTORM_PSISTORM",
                        "INFESTOR": "FUNGALGROWTH_FUNGALGROWTH",
                        "MOTHERSHIP": "EFFECT_TIMEWARP",
                        "DISRUPTOR": "EFFECT_PURIFICATIONNOVA",
                    }[name]
                    if name in {"INFESTOR", "MOTHERSHIP"} or all(
                        dist(v.position, e.position) > 2.5 for v in group
                    ):
                        return cast(u, {ability}, e.position)
        if name == "VIPER":
            flying = [e for e in nearby if e.is_flying and not e.is_structure]
            for e in flying:
                if (
                    dist(e.position, u.position) < 8
                    and sum(dist(e.position, v.position) < 3 for v in flying) >= 3
                    and cast(u, {"PARASITICBOMB_PARASITICBOMB"}, e)
                ):
                    return True
            ranged = [e for e in ground if not e.is_structure and e.ground_range >= 4]
            for e in ranged:
                if (
                    dist(e.position, u.position) < 10
                    and sum(dist(e.position, v.position) < 2 for v in ranged) >= 3
                    and not any(dist(v.position, e.position) < 2 for v in group if not v.is_flying)
                    and cast(u, {"BLINDINGCLOUD_BLINDINGCLOUD"}, e.position)
                ):
                    return True
            for e in nearby:
                if not e.is_structure and e.health_max >= 125 and dist(u.position, e.position) < 8:
                    return cast(u, {"EFFECT_ABDUCT"}, e)
        if name == "CORRUPTOR" and len(ground) == len(nearby):
            for e in ground:
                if e.is_structure and dist(u.position, e.position) < 6:
                    return cast(u, {"CAUSTICSPRAY_CAUSTICSPRAY"}, e)
        if name == "PHOENIX" and len(ground) == len(nearby):
            for e in ground:
                if not e.is_structure and not e.is_massive and dist(u.position, e.position) < 5:
                    return cast(u, {"GRAVITONBEAM_GRAVITONBEAM"}, e)
        if name == "RAVEN":
            # A second Raven can act before the first missile reaches
            # its target. Don't spend their turns disabling the same unit.
            now = self.ai.state.game_loop
            for e in nearby:
                if (
                    not e.is_structure
                    and (e.is_mechanical or e.is_psionic)
                    and dist(u.position, e.position) < 9
                    and now >= self.matrix_until.get(e.tag, 0)
                    and not any(b.name.startswith("RAVENSCRAMBLERMISSILE") for b in e.buffs)
                    and cast(u, {"EFFECT_INTERFERENCEMATRIX"}, e)
                ):
                    self.matrix_until[e.tag] = now + round(4 * FPS)
                    return True
        if name == "SWARMHOSTMP" and ground:
            return cast(u, {"EFFECT_SPAWNLOCUSTS"}, ground[0].position)
        if name == "SENTRY" and len(nearby) > 3:
            return cast(u, {"GUARDIANSHIELD_GUARDIANSHIELD"})
        if name == "BANSHEE":
            return cast(u, {"BEHAVIOR_CLOAKON_BANSHEE"})
        if name == "BATTLECRUISER":
            for e in nearby:
                if e.health >= 180 and dist(u.position, e.position) < 9:
                    return cast(u, {"YAMATO_YAMATOGUN"}, e)
        if name == "STALKER" and u.shield_percentage < 0.22:
            destination = u.position.towards(self.motion.home, 5)
            if (
                self.ai.in_map_bounds(destination)
                and self.ai.in_pathing_grid(destination)
                and self.ai.is_visible(destination)
            ):
                return cast(u, {"EFFECT_BLINK_STALKER"}, destination)
        return False
