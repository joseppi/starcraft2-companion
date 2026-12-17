"""One opt-in combat controller per private ReplayOpening, in the Ares worker only."""

from itertools import chain
from math import dist

from ares.consts import LOSS_DECISIVE_OR_WORSE
from sc2.ids.ability_id import AbilityId as A
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.position import Point2
from sc2.units import Units

from tools.queenbot_combat import (
    WINDOW,
    WORKERS,
    AirDefense,
    FirstWave,
    GroundApproach,
    bile_aim,
    bile_target,
    center,
    ground_target,
    raid_approach,
    visible,
    world_xy,
)
from tools.queenbot_replay import FPS


class ReplayCombat:
    """Call update after QueenBot's own on_step. Register extra production last."""

    def __init__(self, opening, *, dispatch=0, prefer_air=False, through=None, attack=True):
        self.opening = opening
        self.ai = opening.ai
        self.emit = opening.emit
        self.wave = FirstWave(
            opening.book.jobs if attack else (),
            dispatch=dispatch,
            prefer_air=prefer_air,
            through=through,
        )
        self.defense = AirDefense()
        self.stopped = False
        self.next_update = 0
        self.next_purchase = 0
        self.orders = {}
        self.focus = None
        self.casting = {}
        self.pending = {}
        self.escape = None
        self.lines = None
        self.flank = None
        self.prefer_air = prefer_air
        self.ground = GroundApproach()
        self.adaptive = getattr(self.ai, "adaptive", None)

    def rally(self):
        if self.adaptive:
            return Point2(self.adaptive.destinations.regroup)
        return self.ai.mediator.get_own_nat

    def enemy_natural(self):
        if self.adaptive:
            return Point2(self.adaptive.sites.enemy_natural)
        return self.ai.mediator.get_enemy_nat

    def order(self, unit, action, target):
        loop = self.ai.state.game_loop
        if unit.tag in self.ai.unit_tags_received_action or loop < self.casting.get(unit.tag, 0):
            return
        if hasattr(target, "tag"):
            reference = target.tag
        else:
            reference = world_xy(target)
            target = Point2(reference)
        command = (action, reference)
        # Repeated attack orders interrupt volleys. Reissue an idle order only.
        if self.orders.get(unit.tag) == command and not unit.is_idle:
            return
        if action == "move" and unit.is_idle and dist(unit.position, target) < 1:
            return
        accepted = unit.move(target) if action == "move" else unit.attack(target)
        if accepted:
            self.orders[unit.tag] = command
            self.emit("combat_order", actor=unit.tag, action=action, target=reference)

    def air_path(self, group, destination):
        route = self.ai.mediator.find_path_next_point(
            start=Point2(center(group)),
            target=destination,
            grid=self.ai.mediator.get_air_grid,
            sensitivity=6,
        )
        for unit in group:
            self.order(unit, "move", route)

    def outmatched(self, group, enemies):
        threats = [
            e
            for e in enemies
            if (e.can_attack_ground or e.type_id == U.BUNKER)
            and e.type_id.name not in WORKERS
            and any(dist(u.position, e.position) <= max(11, e.ground_range + 3) for u in group)
        ]
        if not threats:
            return False
        if any(e.is_flying for e in threats):
            return True
        result = self.ai.mediator.can_win_fight(
            own_units=Units(group, self.ai), enemy_units=Units(threats, self.ai)
        )
        return result in LOSS_DECISIVE_OR_WORSE

    async def cast_bile(self, group, enemies):
        loop = self.ai.state.game_loop
        self.pending = {p: end for p, end in self.pending.items() if end > loop}
        casters = [
            u
            for u in group
            if u.type_id == U.RAVAGER
            and u.tag not in self.ai.unit_tags_received_action
            and loop >= self.casting.get(u.tag, 0)
            and any(bile_aim(u, e) is not None for e in enemies)
        ]
        if not casters:
            return
        available = await self.ai.client.query_available_abilities(casters)
        for unit, abilities in zip(casters, available, strict=True):
            if A.EFFECT_CORROSIVEBILE not in abilities:
                continue
            target = bile_target(unit, enemies, self.ai.all_own_units, self.pending)
            if target is None:
                continue
            point = Point2(bile_aim(unit, target))
            if unit(A.EFFECT_CORROSIVEBILE, point):
                self.casting[unit.tag] = loop + round(0.7 * FPS)
                self.pending[point] = loop + round(2.5 * FPS)
                self.orders.pop(unit.tag, None)
                self.emit("bile", actor=unit.tag, target=target.tag, at=world_xy(point))

    async def push(self, group, enemies):
        midpoint = Point2(center(group))
        await self.cast_bile(group, enemies)
        target = ground_target(midpoint, enemies, self.focus)
        self.focus = target.tag if target else None
        # SC2 handles ramps and obstacles on the long attack-move. Pull back
        # stragglers and leaders alike if a faster Ravager splits the group.
        spread = max(dist(u.position, midpoint) for u in group)
        if spread > 5 and not target:
            for unit in group:
                self.order(unit, "move", midpoint)
            return

        def detour():
            path = self.ai.mediator.find_raw_path(
                start=midpoint,
                target=destination if self.adaptive else self.enemy_natural(),
                grid=self.ai.mediator.get_ground_grid,
                sensitivity=2,
            )
            self.emit("detour", start=world_xy(midpoint), points=len(path or []))
            return path or []

        if target:
            self.ground = GroundApproach()
        else:
            destination = (
                Point2(self.adaptive.ground_target(midpoint))
                if self.adaptive
                else self.ai.enemy_start_locations[0]
            )
            target = self.ground.advance(self.ai.state.game_loop, midpoint, destination, detour)
        for unit in group:
            self.order(unit, "attack", target)

    def mineral_line(self, base):
        patches = [u for u in self.ai.mineral_field if dist(u.position, base) < 10]
        return Point2(center(patches)) if patches else base

    def raid(self, group, enemies):
        loop = self.ai.state.game_loop
        if self.lines is None:
            self.lines = (
                self.mineral_line(self.ai.enemy_start_locations[0]),
                self.mineral_line(self.enemy_natural()),
            )
            if self.prefer_air:
                waypoint = raid_approach(
                    center(group),
                    self.ai.enemy_start_locations[0],
                    self.enemy_natural(),
                    self.lines[0],
                    lambda p: self.ai.in_map_bounds(Point2(p)),
                )
                if waypoint:
                    self.flank = Point2(waypoint)
                    self.emit("approach", destination=world_xy(waypoint))
        if self.escape and loop < self.escape[0]:
            self.air_path(group, self.escape[1])
            return
        base = self.wave.base
        target, danger = self.wave.raid_target(loop, group, enemies, self.lines[base])
        if base != self.wave.base:
            self.flank = None
            self.emit("change_base", destination=world_xy(self.lines[self.wave.base]))
        if danger:
            point = Point2(center(group)).towards(danger.position, -10)
            if not self.ai.in_map_bounds(point):
                point = self.ai.start_location
            self.escape = (loop + round(1.5 * FPS), point)
            self.emit("evade", threat=danger.tag, destination=world_xy(point))
            self.air_path(group, point)
        elif self.wave.phase == "raid":
            if target:
                self.flank = None
                for unit in group:
                    self.order(unit, "attack", target)
            else:
                if self.flank and dist(center(group), self.flank) < 5:
                    self.flank = None
                self.air_path(group, self.flank or self.lines[self.wave.base])

    async def attack(self, loop, enemies):
        wave = self.wave
        if wave.phase == "off":
            return
        if wave.launch(loop, self.ai.units, home=self.ai.start_location):
            self.emit("wave", raid=wave.raid, tags=sorted(wave.tags))
        if gathering := wave.rally_tags(loop):
            # On maps with distant gold bases, the two Hatcheries can
            # produce groups a full map crossing apart by ground.
            rally = self.rally()
            for u in self.ai.units:
                if (
                    u.tag in gathering
                    and u.type_id in {U.ROACH, U.RAVAGER}
                    and u.is_ready
                    and u.is_idle
                    and dist(u.position, rally) > 5
                    and not any(
                        e.can_attack_ground and dist(e.position, u.position) < 10 for e in enemies
                    )
                ):
                    self.order(u, "move", rally)
        if wave.phase in {"waiting", "off"}:
            return
        group = [u for u in self.ai.units if u.tag in wave.tags]
        before = wave.phase
        if wave.phase != "return":
            recorded = getattr(self.ai, "director", None) and wave.dispatch
            wave.advance(
                loop, group, not recorded and not wave.raid and self.outmatched(group, enemies)
            )
        if wave.phase == "rally":
            for unit in group:
                self.order(unit, "move", self.rally())
        elif wave.phase == "push":
            await self.push(group, enemies)
        elif wave.phase == "raid":
            self.raid(group, enemies)
        if wave.phase == "return":
            for unit in group:
                self.order(unit, "move", self.ai.start_location)
            if all(dist(u.position, self.ai.start_location) < 6 for u in group):
                wave.phase = "off"
        if wave.phase != before:
            self.emit("wave_phase", phase=wave.phase, remaining=len(group))

    def guard(self, loop, enemies):
        ai = self.ai
        defense = self.defense
        homes = [h.position for h in ai.townhalls.ready] or [ai.start_location]
        previous = defense.target
        target = defense.observe(loop, enemies, ai.state.dead_units, homes)
        defenders = ai.units(U.CORRUPTOR).ready
        if previous != defense.target:
            self.emit("air_contact", enemy=defense.target, defenders=len(defenders))
        if defense.anchor not in homes:
            defense.anchor = ai.start_location
        for unit in defenders:
            if target and min(dist(unit.position, h) for h in homes) < 24:
                self.order(unit, "attack", target)
            elif defense.post is not None:
                self.order(unit, "move", Point2(defense.post))
            elif previous or dist(unit.position, defense.anchor) > 5:
                self.order(unit, "move", defense.anchor)
        if defense.seen and defense.sent < 2 and loop >= self.next_purchase:
            ai.register_behavior(self)

    def execute(self, ai, config, mediator):
        """Ares runs this after QueenBot's own purchases and role assignments."""
        if self.stopped or not ai.structures(U.SPIRE).ready:
            return False
        available = [u for u in ai.larva if u.tag not in ai.unit_tags_received_action]
        if not self.defense.can_train(
            self.opening,
            spire=True,
            minerals=ai.minerals,
            gas=ai.vespene,
            supply=ai.supply_left,
            larvae=len(available),
            price=ai.calculate_cost(U.CORRUPTOR),
        ):
            return False
        larva = available[0]
        if not larva(A.LARVATRAIN_CORRUPTOR, subtract_cost=True, subtract_supply=True):
            return False
        self.defense.sent += 1
        self.next_purchase = ai.state.game_loop + round(FPS)
        self.emit(
            "extra_corruptor",
            actor=larva.tag,
            number=self.defense.sent,
            seen=sorted(self.defense.seen),
        )
        return True

    async def update(self):
        if self.stopped:
            return
        self.defense.forget(self.ai.state.dead_units)
        loop = self.ai.state.game_loop
        end = self.opening.end_loop
        if end is not None and (
            self.opening.end_reason != "complete" or self.wave.expired(loop, end)
        ):
            self.stopped = True
            for unit in self.ai.units:
                if unit.tag in self.wave.tags or unit.type_id == U.CORRUPTOR:
                    self.order(unit, "move", self.ai.start_location)
            self.emit("combat_end", reason=self.opening.end_reason)
            return
        if loop < self.next_update:
            return
        self.next_update = loop + 6
        enemies = [e for e in chain(self.ai.enemy_units, self.ai.enemy_structures) if visible(e)]
        if not getattr(self.ai, "director", None) and (end is None or loop - end < WINDOW):
            self.guard(loop, enemies)
        await self.attack(loop, enemies)
