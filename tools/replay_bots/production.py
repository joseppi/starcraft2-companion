"""Observed-completion scheduling for the private Terran and Protoss participants."""

from collections import Counter
from math import dist

from ares.behaviors.macro import (
    AutoSupply,
    BuildStructure,
    BuildWorkers,
    ExpansionController,
    GasBuildingController,
    MacroPlan,
    ProductionController,
    RestorePower,
    SpawnController,
    TechUp,
    UpgradeCCs,
    UpgradeController,
)
from ares.consts import TARGET, UnitRole
from sc2.constants import abilityid_to_unittypeid
from sc2.data import warpgate_abilities
from sc2.game_data import Cost
from sc2.ids.ability_id import AbilityId as A
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from companion.opponents.rules import (
    ADVANCED_TRAIN,
    LAB,
    PRODUCER,
    RESEARCH,
    RESEARCH_TECH,
    SUPPLIERS,
    facing,
    legacy_cyclones,
)
from companion.opponents.tracker import BASES, FPS, structure_kind
from tools.replay_bots.battle_support import scan_reserve
from tools.replay_bots.field_economy import expansion_site, growth, mineral_bases, next_facility
from tools.replay_bots.placement import Placement, nearby
from tools.replay_bots.reviewed_army import (
    Saving,
    addon_goal,
    allow_expansion,
    bio_research,
    hall_orders,
    investment,
    research,
    terran_choices,
)
from tools.replay_bots.schedule import (
    Order,
    archon_donors,
    awaiting_construction,
    chrono_target,
    cyclone_labs,
    cyclone_overflow,
    final_supply_gap,
    handoff_reason,
    keep_cyclone_lab,
    landing_target,
    needs_extra_supply,
    only_construction_left,
    preserve_build_order,
    product_priority,
    purchase_blocker,
    redirected,
    requires_pad,
    reserved_producer,
    supply_priority,
    swap_pending,
    waiting_for_lab,
    waiting_for_power,
    warp_tiles,
)
from tools.replay_bots.terran_wall import NaturalWall, RampWall


def canonical(kind):
    if kind == "SUPPLYDEPOTLOWERED":
        return "SUPPLYDEPOT"
    return structure_kind(kind)


class FieldExpansion(ExpansionController):
    """Keep Ares worker selection, payment and pending checks."""

    def _get_next_expansion_location(self, ai, mediator):
        return expansion_site(ai, mediator)


class TerranHalls:
    """Share one charged order per available hall with army production."""

    def __init__(self, workers):
        self.workers = workers

    def execute(self, ai, config, mediator):
        missing = self.workers - ai.supply_workers - int(ai.already_pending(U.SCV))
        orders = hall_orders(
            ai.townhalls.ready.idle,
            ai.unit_tags_received_action,
            missing,
            ai.supply_left,
            ai.tech_requirement_progress(U.ORBITALCOMMAND) == 1,
        )
        ordered = False
        for hall, kind in orders:
            if not ai.can_afford(U[kind]):
                break
            train = kind == "SCV"
            ability = A.COMMANDCENTERTRAIN_SCV if train else A.UPGRADETOORBITAL_ORBITALCOMMAND
            if hall(ability, subtract_cost=True, subtract_supply=train, can_afford_check=True):
                ordered = True
        return ordered


class TerranBatch:
    """One order per free producer per macro tick, with a shared Burny ledger."""

    def __init__(self, relocations):
        self.relocations = relocations

    def execute(self, ai, config, mediator):
        counts = Counter(unit.type_id.name for unit in ai.units)
        for kind in ("MARINE", "MARAUDER", "MEDIVAC", "HELLION", "VIKINGFIGHTER"):
            counts[kind] += int(ai.already_pending(U[kind]))
        air = sum(
            u.is_visible
            and not u.is_memory
            and not u.is_snapshot
            and not u.is_hallucination
            and u.is_flying
            and (u.can_attack or u.type_id == U.MEDIVAC)
            for u in ai.enemy_units
        )
        ordered = False
        # Leave the last few supply points to the bio line before support.
        order = (U.FACTORY, U.STARPORT, U.BARRACKS)
        if ai.supply_left < 6 or ai.minerals < 250:
            order = (U.BARRACKS, U.FACTORY, U.STARPORT)
        for kind in order:
            producers = ai.structures(kind).ready
            for actor in sorted(
                producers,
                key=lambda u: (not u.has_techlab if kind == U.FACTORY else u.has_techlab, u.tag),
            ):
                if (
                    actor.tag in ai.unit_tags_received_action
                    or actor.tag in self.relocations
                    or actor.is_flying
                    or len(actor.orders) >= 1 + int(actor.has_reactor)
                    or (actor.orders and actor.orders[0].ability.id not in abilityid_to_unittypeid)
                ):
                    continue
                if actor.add_on_tag:
                    addon = ai.unit_tag_dict.get(actor.add_on_tag)
                    if not addon or not addon.is_ready:
                        continue
                for name in terran_choices(kind.name, actor.has_techlab, counts, air):
                    unit = U[name]
                    supply = ai.calculate_supply_cost(unit)
                    if supply > ai.supply_left or not ai.can_afford(unit):
                        continue
                    ability = ai.game_data.units[unit.value].creation_ability.id
                    if actor(
                        ability,
                        queue=bool(actor.orders),
                        subtract_cost=True,
                        subtract_supply=True,
                        can_afford_check=True,
                    ):
                        counts[name] += 1
                        ordered = True
                    break
        return ordered


class Production:
    def __init__(self, ai, plan, emit, *, raised_wall=False, natural_wall=False):
        if raised_wall and natural_wall:
            raise ValueError("Choose only one wall experiment.")
        self.ai = ai
        self.emit = emit
        self.jobs = [
            Order(n, **goal)
            for n, goal in enumerate(
                facing(plan, ai.start_location, ai.expansion_locations_list), 1
            )
        ]
        self.legacy = legacy_cyclones(plan)
        self.labs, self.extra_labs = cyclone_labs(self.jobs) if self.legacy else ({}, {})
        self.placement = Placement(ai, self.jobs, emit, self.extra_labs)
        # A paid support building is outside the replay queue. It must not
        # stand in for any expected foundation, pad, lift or product.
        self.support = None
        overflow = cyclone_overflow(self.jobs) if self.legacy else None
        if overflow is not None:
            self.support = Order(
                -1, "build", "FACTORY", overflow, 0, -1, 0, tuple(ai.start_location)
            )
            self.placement.extra_labs.add(self.support.tag)
        self.supply = SUPPLIERS[plan["race"]]
        self.extra_supply = None
        self.terran = plan["race"] == "Terran"
        self.bio_upgrades = bio_research(plan)
        self.wall = None
        if self.terran and raised_wall:
            try:
                self.wall = RampWall(ai.main_base_ramp)
            except (ValueError, ZeroDivisionError, AssertionError):
                # Burny cannot derive two corner positions on every map.
                self.wall = RampWall(None)
            self.emit("ramp_wall", sites=sorted(map(tuple, self.wall.sites)))
        elif self.terran and natural_wall:
            try:
                own, enemy = ai.mediator.get_own_nat, ai.mediator.get_enemy_nat
            except (AttributeError, IndexError, ValueError):
                # The terrain manager can have an empty expansion list.
                own = enemy = None
            self.wall = NaturalWall(own, enemy, emit=self.emit)
        self.ready_at = 0
        self.end_reason = None
        self.end_loop = None
        self.last_change = ai.state.game_loop
        self.deadline = max(g.end for g in self.jobs) + round(90 * FPS)
        self.link = {plan["main"]: ai.townhalls.first.tag}
        self.boosts = list(plan["boosts"])
        self.seen = {(u.tag, canonical(u.type_id.name)) for u in ai.all_own_units}
        self.workers_per_gas = 3
        self.next_macro = 0
        self.saving = Saving()
        self.cutoff = plan["cutoff"]
        self.training = False
        self.next_lab = 0
        self.pad_retry = {}
        self.facility_retry = {}
        self.next_supply = 0
        self.next_boost = 0
        self.relocations = {}
        self.moved = set()
        self.costs = {}
        for j in self.jobs:
            if j.op == "land" or j.kind in self.costs:
                continue
            if j.kind == "WARPGATE" or j.op == "merge":
                # The Gateway and both Templars are already paid for.
                self.costs[j.kind] = Cost(0, 0)
            elif j.op in {"train", "warp"}:
                # Ares' static price list predates the current Cyclone.
                # Use this match's catalogue for units without a morph cost.
                self.costs[j.kind] = ai.game_data.units[U[j.kind].value].cost
            else:
                self.costs[j.kind] = ai.calculate_cost(
                    UpgradeId[j.kind] if j.op == "research" else U[j.kind]
                )
        self.emit(
            "opening",
            origin=tuple(ai.start_location),
            steps=len(self.jobs),
            costs={k: (v.minerals, v.vespene) for k, v in self.costs.items()},
        )

    def finish(self, reason):
        self.end_reason = reason
        self.end_loop = self.ai.state.game_loop
        self.placement.release()
        self.workers_per_gas = 3
        unfinished = [j.index for j in self.jobs if j.done is None]
        self.emit(
            "handoff",
            reason=reason,
            completed=len(self.jobs) - len(unfinished),
            unfinished=unfinished,
        )

    def complete(self, j, tag):
        self.last_change = j.done = self.ai.state.game_loop
        self.emit("product", step=j.index, kind=j.kind, tag=tag, expected=j.end)

    def observe(self, loop):
        ai = self.ai
        # A Gateway finished after research can transition automatically. Bind it
        # by the original production building's tag, even without our own order.
        for j in self.jobs:
            if j.op != "morph" or not j.waiting:
                continue
            actor = self.link.get(j.producer)
            unit = ai.unit_tag_dict.get(actor)
            if unit and unit.type_id == U[j.kind]:
                j.actor = j.actual = actor
                j.issued = j.started = loop
                self.emit("automatic", kind=j.kind, step=j.index, tag=actor)
        pending = [j for j in self.jobs if j.issued is not None and j.done is None]
        for j in pending:
            if j.op == "research":
                if UpgradeId[j.kind] in ai.state.upgrades:
                    self.complete(j, j.actor)
                continue
            if j.op == "land":
                continue
            if j.actual is not None:
                obj = ai.unit_tag_dict.get(j.actual)
                if obj and obj.is_ready and canonical(obj.type_id.name) == j.kind:
                    self.complete(j, j.actual)
                elif obj and j.op == "build" and obj.build_progress > j.progress + 0.01:
                    # Ares can dispatch a replacement SCV across the map. A
                    # resumed foundation is progress even before UnitDone.
                    j.progress = obj.build_progress
                    self.last_change = loop
        for obj in ai.all_own_units:
            if obj.is_hallucination:
                continue
            kind = canonical(obj.type_id.name)
            key = (obj.tag, kind)
            if key in self.seen:
                continue
            self.seen.add(key)
            if (
                kind == self.supply
                and self.extra_supply
                and dist(self.extra_supply.target, obj.position) < 0.1
            ):
                self.emit("extra_supply", tag=obj.tag, kind=kind, site=tuple(obj.position))
                continue
            if self.support and self.support.issued is not None:
                if kind == "FACTORY" and self.support.actual is None:
                    self.support.actual = obj.tag
                    self.support.target = tuple(obj.position)
                    self.emit("support_factory", tag=obj.tag, site=self.support.target)
                    continue
                if kind == "FACTORYTECHLAB" and dist(obj.position, self.support.target) < 3:
                    self.emit("support_lab", tag=obj.tag, site=tuple(obj.position))
                    continue
            candidates = [
                j
                for j in pending
                if j.kind == kind
                and j.done is None
                and j.actual is None
                and j.op not in ("land", "research")
                and (j.op != "morph" or obj.tag == j.actor)
            ]
            if not candidates:
                continue

            # A reactor can complete a pair at once. Consume each tag only once.
            def priority(j, position=obj.position, choices=candidates):
                actor = ai.unit_tag_dict.get(j.actor)
                queued = len(actor._proto.orders) if actor else 0
                site = j.target if j.op in {"build", "warp"} else None
                if site is None and actor:
                    site = actor.position
                distance = dist(site, position) if site else 1000
                return product_priority(j, choices, loop, queued, distance)

            j = min(candidates, key=priority)
            j.actual = obj.tag
            self.last_change = j.started = loop
            if j.tag:
                self.link[j.tag] = obj.tag
            if j.op == "build" and self.placement.adaptive:
                # Record the observed foundation. Ares can move a builder
                # after the assignment and before the next observation.
                j.target = tuple(obj.position)
                self.placement.adaptive.reserve(j.index - 1, j.kind, obj.position)
            if j.op == "addon":
                # This pad may have moved during a previous landing or recovery.
                # Its producer always attaches at this offset, even when flipped.
                j.target = tuple(obj.position.offset((-2.5, 0.5)))
            if j.op in ("build", "addon", "warp"):
                self.emit(
                    "foundation",
                    kind=kind,
                    tag=obj.tag,
                    site=tuple(obj.position),
                    step=j.index,
                    expected=j.start,
                )
            if obj.is_ready:
                self.complete(j, obj.tag)

    def retry(self, j, loop):
        self.emit("retry", kind=j.kind, step=j.index, actor=j.actor, attempt=j.attempts)
        j.retry = loop + 12
        j.progress = 0
        j.issued = j.started = j.actual = j.actor = j.target = None

    async def reconcile(self, loop):
        ai = self.ai
        if self.placement.adaptive:
            for job in self.placement.adaptive.losses(ai, self.jobs, self.costs):
                if self.link.get(job.tag) == job.actual:
                    self.link.pop(job.tag, None)
                job.done = None
                self.retry(job, loop)
        for j in self.jobs:
            if j.issued is None or j.done is not None:
                continue
            u = ai.unit_tag_dict.get(j.actor)
            age = loop - j.issued
            if (
                j.kind == "ASSIMILATOR"
                and j.actor is not None
                and self.placement.forward.get(j.index) == j.actor
            ):
                # Direct gas orders have no Ares building-tracker entry.
                # A target is not evidence that construction ever started.
                if j.actual is None and u and age < 8 * FPS:
                    continue
                self.placement.release_builder(j.index)
                if j.actual is None:
                    self.retry(j, loop)
                    continue
            if j.op == "land":
                if not u:
                    continue
                if u.is_flying:
                    if j.started is None:
                        j.started = loop
                    if loop >= j.retry and u.is_idle:
                        j.target = landing_target(j, self.jobs)
                        pos = Point2(j.target)
                        if ai.clearance.clearing(tuple(pos)):
                            j.retry = loop + 12
                            continue
                        recorded = ai.director is not None
                        if swap_pending(
                            j, pos, self.jobs, ai.structures, self.link, loop, recorded=recorded
                        ):
                            if recorded:
                                j.pad_wait = loop
                            j.retry = loop + 12
                            continue
                        # Waiting for the other building to lift is not a
                        # placement failure. Try the newly available tile.
                        free_for = loop - max(j.started, j.pad_wait)
                        adaptive = self.placement.adaptive
                        if adaptive and free_for > 7 * FPS:
                            if j.kind in BASES | {"ORBITALCOMMAND"}:
                                if adaptive.blocked_base(j.index - 1, self.jobs, loop):
                                    pos = Point2(j.site)
                            else:
                                # Keep an add-on slot free even on a fallback
                                # landing. Never steal the other half of a swap.
                                pos = await self.placement.open_pad(j, pos, True) or pos
                        elif not adaptive and free_for > 18 * FPS:
                            # Ares can report a lowered Depot as clear. Ask SC2
                            # before selecting a nearby recovery tile.
                            kind = U.COMMANDCENTER if j.kind == "ORBITALCOMMAND" else U[j.kind]
                            padded = None
                            if requires_pad(j, self.jobs):
                                padded = await self.placement.open_pad(j, None, False)
                            pos = padded or (
                                await ai.find_placement(
                                    kind,
                                    pos,
                                    max_distance=8,
                                    placement_step=1,
                                    random_alternative=False,
                                )
                                or pos
                            )
                        elif not adaptive and j.kind == "FACTORY":
                            pos = await self.placement.swap_site(j, pos) or pos
                        j.target = tuple(pos)
                        u(A["LAND_" + j.kind], pos)
                        j.retry = loop + 24
                # SC2 clears is_flying while the landing animation is still active.
                # Wait until the unit actually changes back to its grounded type.
                elif j.started is not None and u.is_ready and u.type_id == U[j.kind]:
                    j.target = tuple(u.position)
                    if self.placement.adaptive:
                        self.placement.adaptive.reserve(j.index - 1, j.kind, j.target)
                    self.emit(
                        "landing", step=j.index, kind=j.kind, tag=u.tag, site=tuple(u.position)
                    )
                    self.complete(j, u.tag)
                elif j.started is None and age > 64 and u.is_idle:
                    self.retry(j, loop)
                continue
            if age < 24:
                continue
            if j.actual is not None:
                if j.actual not in ai.unit_tag_dict and j.op == "build" and age > 64:
                    self.retry(j, loop)
                continue
            if j.op == "build":
                builder = ai.mediator.get_building_tracker_dict.get(j.actor)
                if builder:
                    replacement = builder.get(TARGET)
                    changed = redirected(j, replacement.position if replacement else None)
                    stale = self.placement.stale_builder(j, u, age, replacement)
                    if (age < round(42 * FPS) and not changed and not stale) or (
                        u and u.is_constructing_scv
                    ):
                        continue
                    if changed:
                        self.emit("reroute", step=j.index, site=tuple(replacement.position))
                    ai.manager_hub.building_manager.remove_unit(j.actor)
                    if u:
                        ai.mediator.assign_role(tag=j.actor, role=UnitRole.GATHERING)
                if j.target:
                    self.placement.avoid[Point2(j.target)] = loop + round(8 * FPS)
            elif (
                j.op == "warp"
                and age < 42
                or j.op != "warp"
                and u
                and u._proto.orders
                and age < j.end - j.start + round(10 * FPS)
                or j.op != "warp"
                and age < 44
            ):
                continue
            self.retry(j, loop)

    def economy(self, loop):
        ai = self.ai
        if self.terran:
            if self.wall is None:
                for d in ai.structures(U.SUPPLYDEPOT).ready:
                    d(A.MORPH_SUPPLYDEPOT_LOWER)
            else:
                for depot, raise_depot in self.wall.orders(loop, ai.structures, ai.enemy_units):
                    ability = (
                        A.MORPH_SUPPLYDEPOT_RAISE if raise_depot else A.MORPH_SUPPLYDEPOT_LOWER
                    )
                    if depot(ability):
                        self.emit(
                            "depot_order",
                            tag=depot.tag,
                            site=tuple(depot.position),
                            action="raise" if raise_depot else "lower",
                            wall=depot.tag in self.wall.wall_tags,
                            last_threat=self.wall.last_threat,
                        )
            orbitals = ai.structures(U.ORBITALCOMMAND).ready
            scanner = (
                scan_reserve(orbitals)
                if self.end_reason and getattr(ai, "director", None)
                else None
            )
            for cc in orbitals:
                if cc.energy >= (100 if cc.tag == scanner else 50):
                    crystals = [
                        u
                        for u in ai.mineral_field
                        if u.is_visible and dist(u.position, cc.position) < 12
                    ]
                    if not crystals and self.end_reason and getattr(ai, "director", None):
                        crystals = [
                            u
                            for u in ai.mineral_field
                            if u.is_visible
                            and u.mineral_contents
                            and any(
                                not h.is_flying and dist(u.position, h.position) < 12
                                for h in ai.townhalls.ready
                            )
                        ]
                    if crystals:
                        cc(
                            A.CALLDOWNMULE_CALLDOWNMULE,
                            max(crystals, key=lambda u: u.mineral_contents),
                        )
        elif loop >= self.next_boost:
            self.next_boost = loop + 12
            ready = [u for u in ai.townhalls.ready if u.energy >= 50]
            while self.boosts and loop > self.boosts[0][0] + round(FPS * 19):
                self.boosts.pop(0)
            if ready and self.boosts and loop >= self.boosts[0][0]:
                at, source = self.boosts[0]
                target = ai.unit_tag_dict.get(self.link.get(source))
                if (
                    target
                    and target.is_ready
                    and (not target.is_idle or loop > at + 5 * FPS)
                    and ready[0](A.EFFECT_CHRONOBOOSTENERGYCOST, target)
                ):
                    self.emit("chrono", tag=target.tag)
                    self.boosts.pop(0)
            elif ready and self.end_reason:
                target = chrono_target(
                    ai.structures.ready, continuation=bool(getattr(ai, "director", None))
                )
                if target:
                    ready[0](A.EFFECT_CHRONOBOOSTENERGYCOST, target)

    def actor(self, j):
        ai = self.ai
        if j.kind in ADVANCED_TRAIN and not ai.structures(U[ADVANCED_TRAIN[j.kind][1]]).ready:
            return None
        if j.kind in RESEARCH_TECH and not ai.structures(U[RESEARCH_TECH[j.kind]]).ready:
            return None
        if j.op in ("morph", "addon", "land"):
            u = ai.unit_tag_dict.get(self.link.get(j.producer))
            if not u or not u.is_idle or not u.is_ready or u.is_flying or u.tag in self.relocations:
                return None
            if u.tag in ai.unit_tags_received_action or (j.op == "addon" and u.add_on_tag):
                return None
            if (
                self.legacy
                and j.op == "land"
                and u.type_id == U.FACTORY
                and u.has_techlab
                and keep_cyclone_lab(j, self.jobs, ai.state.game_loop)
            ):
                return None
            if j.op == "land" and any(
                k.op == "addon"
                and k.producer == j.producer
                and k.start < j.start
                and k.done is None
                for k in self.jobs
            ):
                return None
            if (
                j.op == "morph"
                and j.kind == "WARPGATE"
                and any(
                    k.op == "train"
                    and k.producer == j.producer
                    and k.start < j.start
                    and k.done is None
                    for k in self.jobs
                )
            ):
                return None
            return u
        if j.op == "research":
            producer = RESEARCH[j.kind][0]
        elif j.op == "warp":
            producer = "WARPGATE"
        else:
            producer = PRODUCER[j.kind]
        names = {producer}
        if producer == "COMMANDCENTER":
            names.add("ORBITALCOMMAND")
        pinned = self.link.get(j.producer)
        choices = []
        for u in ai.structures.ready:
            if self.support and u.tag == self.support.actual and j.kind != "CYCLONE":
                continue
            if (
                u.type_id.name not in names
                or u.is_flying
                or u.tag in ai.unit_tags_received_action
                or u.tag in self.relocations
            ):
                continue
            if j.op == "warp":
                ability = warpgate_abilities[
                    ai.game_data.units[U[j.kind].value].creation_ability.id
                ]
                if ability not in u.abilities or any(
                    k.op == "warp"
                    and k.actor == u.tag
                    and k.issued is not None
                    and k.started is None
                    for k in self.jobs
                ):
                    continue
            if producer not in {"NEXUS", "COMMANDCENTER"} and not self.terran and not u.is_powered:
                continue
            if j.kind in LAB and not u.has_techlab:
                continue
            if (
                u.add_on_tag
                and (addon := ai.unit_tag_dict.get(u.add_on_tag))
                and not addon.is_ready
            ):
                continue
            if u._proto.orders and (not u.has_reactor or len(u._proto.orders) > 1):
                continue
            if not (self.legacy and j.kind == "CYCLONE") and reserved_producer(
                j, self.jobs, self.link, u.tag, ai.state.game_loop
            ):
                continue
            choices.append(u)
        return min(
            choices, key=lambda u: (u.tag != pinned, len(u._proto.orders), u.tag), default=None
        )

    async def perform(self, j, loop):
        ai = self.ai
        if j.op == "build":
            return await self.placement.place(j)
        if j.op == "merge":
            pair = archon_donors(j, self.link, ai.unit_tag_dict, ai.unit_tags_received_action)
            if not pair:
                return False
            j.actor = pair[0].tag
            ai.request_archon_morph(pair)
            return True
        u = self.actor(j)
        if not u:
            return False
        j.actor = u.tag
        if j.op == "train":
            return u.train(U[j.kind], queue=not u.is_idle)
        if j.op == "morph":
            if j.kind == "WARPGATE":
                if UpgradeId.WARPGATERESEARCH not in ai.state.upgrades:
                    return False
                return u(A.MORPH_WARPGATE)
            if not ai.structures(U.BARRACKS).ready:
                return False
            return u(A.UPGRADETOORBITAL_ORBITALCOMMAND)
        if j.op == "research":
            return u.research(UpgradeId[j.kind])
        if j.op == "addon":
            blocked = not await self.placement.pad_available(u)
            if (blocked or j.attempts >= 2) and j.index not in self.moved:
                # Another unit can briefly cross this footprint. Give it
                # time to clear before lifting a producer deliberately.
                if not j.attempts and loop < j.start + 2 * FPS:
                    j.retry = loop + 8
                    return False
                if u(A["LIFT_" + u.type_id.name]):
                    self.relocations[u.tag] = (j, u.position, u.type_id, loop)
                    self.moved.add(j.index)
                    j.retry = loop + 24
                    self.emit("relocate", step=j.index, tag=u.tag, site=tuple(u.position))
                return False
            if blocked:
                j.retry = loop + 24
                return False
            suffix = "TECHLAB" if j.kind.endswith("TECHLAB") else "REACTOR"
            return u(A[f"BUILD_{suffix}_{u.type_id.name}"])
        if j.op == "land":
            j.target = landing_target(j, self.jobs)
            return u(A["LIFT_" + j.kind])
        if j.op == "warp":
            ability = warpgate_abilities[ai.game_data.units[U[j.kind].value].creation_ability.id]
            # SC2 can return a successful placement query for a spot still
            # occupied by a unit. Otherwise each retry hits the same Adept.
            site = Point2(j.site)
            if self.placement.adaptive:
                tiles = self.placement.warp_sites(j, ai.units)
            else:
                tiles = warp_tiles(site, nearby(site, 3), ai.units)
            if ai.motion.exits:
                tiles = [p for p in tiles if ai.motion.exits.reachable(p)]
            if tiles:
                legal = await ai.can_place(ability, tiles)
                for spot, valid in zip(tiles, legal, strict=True):
                    if valid:
                        j.target = tuple(spot)
                        return u.warp_in(U[j.kind], spot)
            if self.placement.adaptive or waiting_for_power(j, self.jobs, loop):
                j.retry = loop + 8
                return False
            ai.mediator.request_warp_in(build_from=u, unit_type=U[j.kind], target=Point2(j.site))
            return True
        raise ValueError(f"Unknown operation {j.op}")

    async def recover_addons(self, loop):
        for tag, (j, origin, kind, started) in list(self.relocations.items()):
            u = self.ai.unit_tag_dict.get(tag)
            if not u or (u.type_id == kind and u.is_idle and loop > started + 36):
                if u:
                    self.emit("relocated", tag=tag, step=j.index, site=tuple(u.position))
                    parent = next(
                        (k for k in self.jobs if k.op == "build" and k.tag == j.producer), None
                    )
                    if parent and parent.site == j.site:
                        parent.target = tuple(u.position)
                    if self.placement.adaptive:
                        self.placement.adaptive.reserve(j.index - 1, kind.name, u.position)
                self.relocations.pop(tag)
                continue
            if u.is_flying and u.is_idle and loop >= j.retry:
                extended = loop - started > 8 * FPS
                point = await self.placement.open_pad(j, origin, extended)
                if point is None and extended and not self.placement.adaptive:
                    point = await self.ai.find_placement(
                        kind, origin, max_distance=10, placement_step=1
                    )
                if point:
                    u(A["LAND_" + kind.name], point)
                j.retry = loop + 24

    async def adapt_cyclones(self, loop, minerals, gas):
        """Pay for a real Tech Lab if the old Factory would train without one."""
        ai = self.ai
        if loop < self.next_lab or minerals < 50 or gas < 25:
            return False
        for source, start in self.extra_labs.items():
            if start > loop + 18 * FPS:
                continue
            u = ai.unit_tag_dict.get(self.link.get(source))
            if (
                not u
                or u.type_id != U.FACTORY
                or u.has_add_on
                or not u.is_idle
                or not u.is_ready
                or u.tag in ai.unit_tags_received_action
                or u.tag in self.relocations
            ):
                continue
            if any(
                j.producer == source
                and (
                    j.op == "land"
                    and j.issued is not None
                    or j.op == "train"
                    and j.start < start
                    and j.waiting
                )
                for j in self.jobs
            ):
                continue
            self.next_lab = loop + round(2 * FPS)
            if await self.placement.pad_available(u) and u(A.BUILD_TECHLAB_FACTORY):
                self.emit("extra_lab", tag=u.tag, site=tuple(u.position))
                return True
        return False

    async def build_support(self, loop, minerals, gas):
        """One additional paid Factory and Lab for affected pre-revert replays."""
        j, ai = self.support, self.ai
        if (
            loop < j.start
            or loop < j.retry
            or not any(k.kind == "CYCLONE" and k.waiting for k in self.jobs)
        ):
            return
        if j.actual is not None:
            factory = ai.unit_tag_dict.get(j.actual)
            if (
                factory
                and factory.is_ready
                and factory.is_idle
                and not factory.add_on_tag
                and minerals >= 50
                and gas >= 25
            ):
                j.retry = loop + round(2 * FPS)
                if await self.placement.pad_available(factory):
                    factory(A.BUILD_TECHLAB_FACTORY)
            return
        if j.issued is not None:
            if j.actor in ai.mediator.get_building_tracker_dict or loop - j.issued < 20 * FPS:
                return
            j.issued = None
        if (
            j.attempts >= 3
            or minerals < 150
            or gas < 100
            or not any(k.kind == "FACTORY" and k.op == "build" and k.started for k in self.jobs)
        ):
            return
        j.retry = loop + round(3 * FPS)
        if await self.placement.place(j, extra=True):
            j.attempts += 1
            j.issued = loop
            self.emit("support_order", actor=j.actor, site=j.target)

    async def restore_supply(self, loop, supply):
        """One paid provider at home, separate from all replay sites and steps."""
        ai = self.ai
        if self.extra_supply or loop < self.next_supply:
            return False
        if supply is not None and not needs_extra_supply(
            supply,
            self.jobs,
            ai.supply_left,
            loop,
            lambda kind: ai.calculate_supply_cost(U[kind]),
        ):
            return False
        self.next_supply = loop + round(3 * FPS)
        # A Depot and a Pylon both use an integer-centred two-by-two footprint.
        center = tuple(int(axis) for axis in ai.start_location)
        extra = Order(-2, "build", self.supply, loop, 0, -2, 0, center)
        if not await self.placement.place(extra, extra=True):
            return False
        self.extra_supply = extra
        self.emit("extra_supply_order", actor=extra.actor, site=extra.target, kind=self.supply)
        return True

    async def factory_tech(self, loop):
        """Build a lab only with room. Ares TechUp retries a blocked pad every tick."""
        ai = self.ai
        factories = ai.structures(U.FACTORY).ready
        if any(f.has_techlab for f in factories):
            return True
        if loop >= self.next_lab and ai.can_afford(U.FACTORYTECHLAB):
            self.next_lab = loop + round(5 * FPS)
            for f in factories:
                if f.is_idle and not f.has_add_on and await self.placement.pad_available(f):
                    f(A.BUILD_TECHLAB_FACTORY)
                    break
        return False

    def invest(self, loop, groups):
        """Schedule reviewed purchases before freeflow can spend the entire bank."""
        ai = self.ai
        goals = (
            self.bio_upgrades
            if groups.strategy == "Macro"
            else research(self.terran, groups.strategy)
        )
        upgrades = [
            UpgradeId[name] for name in goals if not ai.pending_or_complete_upgrade(UpgradeId[name])
        ]
        save = False
        if upgrades and groups.strategy == "Timing":
            ai.register_behavior(
                UpgradeController(upgrades, ai.start_location, auto_tech_up_enabled=False)
            )
            lab = (
                U.BARRACKSTECHLAB
                if self.terran
                else (
                    U.TWILIGHTCOUNCIL if upgrades[0] == UpgradeId.BLINKTECH else U.CYBERNETICSCORE
                )
            )
            save = bool(ai.structures(lab).ready.idle) and not ai.can_afford(upgrades[0])

        counts = Counter(unit.type_id.name for unit in ai.units)
        name, producer, deficit = investment(self.terran, counts)
        kind, facility = U[name], U[producer]
        deficit -= int(ai.already_pending(kind))
        needs_tech = not ai.structure_present_or_pending(facility)
        if needs_tech:
            # TechUp follows the actual Barracks → Factory → Starport or
            # Gateway → Core → Robotics Facility chain, including pending sites.
            ai.register_behavior(TechUp(desired_tech=kind, base_location=ai.start_location))
            if ai.tech_requirement_progress(facility) == 1:
                save |= not ai.can_afford(facility)
        elif deficit > 0 and ai.structures(facility).ready.idle and ai.tech_ready_for_unit(kind):
            ai.register_behavior(
                SpawnController(
                    army_composition_dict={kind: {"proportion": 1.0, "priority": 0}},
                    maximum=deficit,
                    freeflow_mode=True,
                )
            )
            save |= ai.supply_left >= ai.calculate_supply_cost(kind) and not ai.can_afford(kind)
        # Ares spends in registration order. Preserve the Starport or Medivac
        # purchase and use the remaining bank for opportunistic bio research.
        if upgrades and groups.strategy == "Macro" and not needs_tech and not save:
            ai.register_behavior(
                UpgradeController(upgrades, ai.start_location, auto_tech_up_enabled=False)
            )
        return kind, needs_tech, self.saving.hold(loop, save)

    async def scale_addons(self, loop):
        ai = self.ai
        if loop < self.next_lab or ai.minerals < 400 or ai.vespene < 150:
            return
        for kind in (U.FACTORY, U.BARRACKS, U.STARPORT):
            producers = ai.structures(kind).ready
            target = addon_goal(
                kind.name,
                len(producers),
                sum(p.has_techlab for p in producers),
                sum(p.has_reactor for p in producers),
            )
            if not target:
                continue
            ability = A["BUILD_" + target + "_" + kind.name]
            if any(any(o.ability.id == ability for o in p.orders) for p in producers):
                continue
            for actor in producers:
                if (
                    actor.has_add_on
                    or not actor.is_idle
                    or actor.is_flying
                    or actor.tag in self.relocations
                    or actor.tag in ai.unit_tags_received_action
                    or loop < self.pad_retry.get(actor.tag, 0)
                ):
                    continue
                self.pad_retry[actor.tag] = loop + round(8 * FPS)
                if await self.placement.pad_available(actor):
                    self.next_lab = loop + round(2 * FPS)
                    actor(ability, subtract_cost=True, can_afford_check=True)
                    return

    async def terran_capacity(self, loop, lines):
        ai = self.ai
        await self.scale_addons(loop)
        ai.register_behavior(GasBuildingController(to_count=min(6, 2 * len(ai.townhalls))))
        # At most one successful builder assignment for research or capacity.
        construction = MacroPlan()
        goals = list(self.bio_upgrades)
        if goals:
            if not ai.structure_present_or_pending(U.ENGINEERINGBAY):
                construction.add(BuildStructure(ai.start_location, U.ENGINEERINGBAY))
            elif (
                not ai.structure_present_or_pending(U.ARMORY)
                and ai.minerals >= 500
                and ai.vespene >= 200
            ):
                construction.add(BuildStructure(ai.start_location, U.ARMORY))
            for level in (1, 2, 3):
                for part in ("WEAPONS", "ARMORS"):
                    goal = f"TERRANINFANTRY{part}LEVEL{level}"
                    if goal not in goals:
                        goals.append(goal)
            ai.register_behavior(
                UpgradeController(
                    [UpgradeId[g] for g in goals], ai.start_location, auto_tech_up_enabled=False
                )
            )
        ai.register_behavior(TerranBatch(self.relocations))
        waiting = {k for k, retry in self.facility_retry.items() if loop < retry}
        facility = next_facility(True, lines, ai.structures, scaled=True, waiting=waiting)
        if facility and ai.minerals >= 400 and ai.can_afford(U[facility]):
            self.facility_retry[facility] = loop + round(3 * FPS)
            construction.add(BuildStructure(ai.start_location, U[facility], production=True))
        ai.register_behavior(construction)

    async def follow_up(self, loop, *, training_only=False):
        if getattr(self.ai, "director", None):
            await self.ai.replay_production.update(self.ai.director.update(self.ai))
            return
        if loop < self.next_macro:
            return
        self.next_macro = loop + 8
        ai = self.ai
        ai.register_behavior(AutoSupply(base_location=ai.start_location))
        groups = None if training_only else getattr(ai.motion, "groups", None)
        macro = groups and groups.strategy == "Macro"
        scaled = (
            macro
            and self.terran
            and self.end_reason
            and loop >= 420 * FPS
            and ai.minerals >= 400
            and ai.townhalls
            and ai.structure_present_or_pending(U.BARRACKS)
            and ai.structure_present_or_pending(U.FACTORY)
            and ai.structure_present_or_pending(U.STARPORT)
        )
        if groups and ai.townhalls and not scaled:
            priority, needs_tech, saving = self.invest(loop, groups)
        committed = not training_only and getattr(ai.motion, "ground_commitment", False)
        if macro or committed:
            lines = len(mineral_bases(ai))
            workers, expansion = growth(ai, lines, limit=2 if committed else None)
        else:
            workers = min(66, 22 * max(1, len(ai.townhalls)))
            expansion = (
                3 if len(ai.workers) > 15 * len(ai.townhalls) or len(ai.townhalls) < 2 else 0
            )
        ai.register_behavior(TerranHalls(workers) if scaled else BuildWorkers(to_count=workers))
        if (
            not training_only
            and expansion
            and not getattr(ai.motion, "prism_commitment", False)
            and (not ai.townhalls or not groups or allow_expansion(groups, loop - self.end_loop))
            and ai.minerals >= 400
        ):
            controller = FieldExpansion if macro or committed else ExpansionController
            ai.register_behavior(controller(to_count=expansion))
        if not ai.townhalls:
            return
        if scaled:
            await self.terran_capacity(loop, lines)
            return
        if self.terran:
            if training_only or (groups and saving):
                lab = any(f.has_techlab for f in ai.structures(U.FACTORY).ready)
            else:
                ai.register_behavior(UpgradeCCs(to=U.ORBITALCOMMAND))
                lab = await self.factory_tech(loop)
            army = {
                U.MARINE: {"proportion": 0.7, "priority": 1},
                U.SIEGETANK if lab else U.HELLION: {"proportion": 0.15, "priority": 2},
                U.MEDIVAC: {"proportion": 0.15, "priority": 2},
            }
        else:
            if not training_only:
                ai.register_behavior(RestorePower())
            army = {
                U.ZEALOT: {"proportion": 0.35, "priority": 2},
                U.STALKER: {"proportion": 0.50, "priority": 1},
                U.IMMORTAL: {"proportion": 0.15, "priority": 2},
            }
        if not training_only:
            ai.register_behavior(GasBuildingController(to_count=min(5, 2 * len(ai.townhalls))))
        exits = getattr(ai.motion, "exits", None)
        target = exits.rally() if exits else None
        spawns = army
        if groups:
            if saving:
                return
            # Freeflow ignores fractions. Only invest() may order these units.
            spawns = {kind: info for kind, info in army.items() if kind != priority}
            army[priority]["priority"] = 0
            if not self.terran:
                army[priority]["proportion"] = 0.25
                army[U.STALKER]["proportion"] = 0.40
                if len(ai.units(U.STALKER)) > max(4, 2 * len(ai.units(U.ZEALOT))):
                    spawns[U.ZEALOT]["priority"] = 0
        ai.register_behavior(
            SpawnController(army_composition_dict=spawns, freeflow_mode=True, spawn_target=target)
        )
        if training_only or (groups and needs_tech):
            return
        if macro or committed:
            facility = next_facility(self.terran, lines, ai.structures)
            if facility and ai.can_afford(U[facility]):
                # BuildStructure checks prerequisite progress and permits just
                # one worker travelling to start this type of building at a time.
                ai.register_behavior(BuildStructure(ai.start_location, U[facility]))
                return
        if self.terran and U.SIEGETANK in army:
            # Scale the same Factory infrastructure without asking TechUp to
            # queue labs on every other Factory that has a blocked footprint.
            army = army.copy()
            army[U.HELLION] = army.pop(U.SIEGETANK)
        ai.register_behavior(
            ProductionController(army_composition_dict=army, base_location=ai.start_location)
        )

    async def run(self):
        ai = self.ai
        loop = ai.state.game_loop
        self.economy(loop)
        if self.relocations:
            await self.recover_addons(loop)
        if self.end_reason:
            await self.follow_up(loop)
            return
        self.observe(loop)
        await self.reconcile(loop)
        if reason := handoff_reason(loop, self.last_change, self.deadline, self.jobs):
            return self.finish(reason)
        remaining = [j for j in self.jobs if j.waiting]
        # A third base can take over a minute to finish. Once every remaining
        # site has its own observed tag, normal training cannot fill a replay
        # order. Continue observing the structures until the real handoff.
        if not remaining and only_construction_left(loop, self.cutoff, self.jobs):
            if not self.training:
                self.emit("training", pending=[j.index for j in self.jobs if j.done is None])
            self.training = True
            self.workers_per_gas = 3
            await self.follow_up(loop, training_only=True)
            return
        self.training = False
        need = sum(
            self.costs[j.kind].vespene
            for j in remaining
            if j.op != "land" and j.start - loop < 65 * FPS
        )
        self.workers_per_gas = 3 if ai.vespene < max(100, need + 20) else 0
        builders = [
            j for j in self.jobs if j.op == "build" and j.issued is not None and j.started is None
        ]
        minerals = ai.minerals - sum(self.costs[j.kind].minerals for j in builders)
        gas = ai.vespene - sum(self.costs[j.kind].vespene for j in builders)
        if (
            self.support
            and self.support.issued is not None
            and self.support.actual is None
            and loop - self.support.issued < 18 * FPS
        ):
            minerals -= 150
            gas -= 100
        if self.extra_labs and await self.adapt_cyclones(loop, minerals, gas):
            return
        next_build = next((j for j in remaining if j.op == "build"), None)
        # A forward Pylon can still be in transit at 15/15. Only accelerate
        # the next supply step, never a later home Pylon in the same frame.
        blocked, supply = supply_priority(
            self.jobs,
            self.supply,
            ai.supply_left,
            ai.supply_cap,
            loop,
            lambda kind: ai.calculate_supply_cost(U[kind]),
            continuation=bool(getattr(ai, "director", None)),
            bases=ai.townhalls,
        )
        self.placement.move_out(loop, supply)
        if (
            getattr(ai, "director", None)
            and minerals >= 350
            and supply is None
            and not self.extra_supply
            and loop >= self.next_supply
            and final_supply_gap(
                self.jobs,
                self.supply,
                ai.supply_left,
                ai.supply_cap,
                loop,
                lambda kind: ai.calculate_supply_cost(U[kind]),
            )
            and await self.restore_supply(loop, None)
        ):
            return
        if supply and preserve_build_order(supply, self.jobs, loop):
            if minerals >= 350 and ai.supply_cap >= 38 and await self.restore_supply(loop, supply):
                return
            supply = None
            blocked = False
        if blocked:
            if supply:
                remaining.remove(supply)
                remaining.insert(0, supply)
            elif loop >= self.next_supply and not any(
                j.kind == self.supply and j.done is None for j in self.jobs
            ):
                ai.register_behavior(AutoSupply(base_location=ai.start_location))
                self.next_supply = loop + 44
        for j in remaining:
            if loop < j.retry:
                continue
            lead = 1.5
            if j.op == "build":
                lead = 6 if j.kind in BASES else 3.5
                if j is not next_build and j is not supply and loop < j.start + 16 * FPS:
                    continue
                if any(
                    j.start - k.start > 3 * FPS
                    and loop - k.issued < (26 if self.placement.remote(k) else 12) * FPS
                    for k in builders
                ):
                    continue
            due = min(j.start, self.labs.get(j.index, j.start))
            if due - loop > lead * FPS and j is not supply:
                continue
            if j is not supply and awaiting_construction(
                j, self.jobs, loop, continuation=bool(getattr(ai, "director", None))
            ):
                continue
            if j.op != "land":
                price = self.costs[j.kind]
                if waiting_for_lab(j, self.jobs, loop):
                    gas -= price.vespene
                    continue
                blocker = purchase_blocker(
                    j,
                    price,
                    minerals,
                    gas,
                    ai.supply_left,
                    lambda kind: ai.calculate_supply_cost(U[kind]),
                    lambda kind: ai.tech_requirement_progress(U[kind]) >= 1,
                )
                if blocker:
                    if blocker == "minerals":
                        minerals -= price.minerals
                    continue
            if await self.perform(j, loop):
                j.attempts += 1
                j.issued = loop
                self.emit("issued", kind=j.kind, step=j.index, actor=j.actor, target=j.target)
                return
            if j.op == "build":
                j.retry = loop + 12
        if self.support:
            await self.build_support(loop, minerals, gas)
