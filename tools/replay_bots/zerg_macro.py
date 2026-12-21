"""Spend spare Larvae and recover Zerg production after a replay opening.

Runs only inside the private Ares worker. Keep QueenBot's own mining, injects,
upgrades and unit control. Its stock macro uses an all-Queen army and assumes
that a generic production controller can replace a destroyed Spawning Pool.
"""

from collections import Counter
from math import dist

from ares.behaviors.macro import (
    AutoSupply,
    BuildWorkers,
    ExpansionController,
    GasBuildingController,
    MacroPlan,
    SpawnController,
    TechUp,
    UpgradeController,
)
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.ids.upgrade_id import UpgradeId

from companion.opponents.tracker import FPS
from tools.queenbot_ares import ABILITIES
from tools.queenbot_opening import SUPPLY
from tools.replay_bots.continuity import (
    TECH,
    Recovery,
    choose_larva,
    expansion_limit,
    larva_limit,
    missing_tech,
    queen_room,
    spend_on_army,
    trained_units,
)
from tools.replay_bots.ling_roach import army_options
from tools.replay_bots.zerg_growth import Growth, active, next_site


class MiningExpansion(ExpansionController):
    def __init__(self, bases, growth):
        super().__init__(to_count=bases, max_pending=1)
        self.growth = growth

    def _get_next_expansion_location(self, ai, mediator):
        return next_site(ai, mediator)

    def execute(self, ai, config, mediator):
        if super().execute(ai, config, mediator):
            self.growth.next_base = ai.time + 30
            return True
        return False


class ZergMacro:
    def __init__(self, ai):
        self.ai = ai
        self.recovery = Recovery()
        self.den = Recovery()
        self.growth = Growth()
        self.next_army = 0
        self.limit = 1

    async def update(self):
        ai = self.ai
        ready = {s.type_id.name for s in ai.structures.ready}
        if "GREATERSPIRE" in ready:
            ready.add("SPIRE")
        self.recovery.observe(ready)
        if not ai.opening.end_reason or not ai.build_order_runner.build_completed:
            return
        if getattr(ai, "director", None):
            await ai.replay_production.update(ai.director.update(ai))
            return

        halls = ai.townhalls.ready
        if ai.motion.all_in or ai.motion.committed_swarm:
            if halls:
                await self.reinforce(halls, ready)
            return
        if not halls:
            if ai.workers and not ai.townhalls:
                ai.register_behavior(ExpansionController(to_count=1))
            return

        home = min(halls, key=lambda h: dist(h.position, ai.start_location)).position
        workers = int(ai.supply_workers)
        mining = sum(
            any(dist(h.position, m.position) < 12 for m in ai.mineral_field) for h in halls
        )
        pending = {kind for kind in TECH if ai.structure_pending(U[kind])}
        late = active(ai)
        # A support Den is optional. Rebuild through the same vision and bank
        # checks as its first placement, never ahead of Drones or a lost Pool.
        essential = self.recovery.seen - {"HYDRALISKDEN"} if late else self.recovery.seen
        missing = missing_tech(essential, ready, pending)
        if missing and workers >= 6 and await self.recovery.place(ai, U[missing], ai.event):
            return

        plan = MacroPlan()
        # A registered construction worker still has to reach the site and pay.
        # Save its cost until a foundation appears. With a tiny economy, rebuild
        # Drones first even if no suitable builder could be selected.
        saving = {kind for kind in pending if ai.mediator.get_building_counter[U[kind]]}
        if missing:
            saving.add(missing)
        prices = [ai.calculate_cost(U[k]) for k in saving]
        self.reserve_m = sum(p.minerals for p in prices)
        self.reserve_g = sum(p.vespene for p in prices)
        exhausted = sum(g.is_ready and not g.vespene_contents for g in ai.gas_buildings)
        if workers >= 12 and ai.vespene < self.reserve_g:
            # A lost Nest, Den or Spire may also have cost us our last Extractor.
            plan.add(GasBuildingController(to_count=exhausted + 1))
        if saving and workers >= 12 and ai.minerals < self.reserve_m + 100:
            ai.register_behavior(plan)
            return

        plan.add(AutoSupply(base_location=home))
        target = min(70, 22 * max(1, mining))
        bases = expansion_limit(workers, len(halls) - mining)
        developed = late and workers >= 60 and len(halls) >= 3
        if late:
            self.growth.observe(ai)
        if developed:
            target, bases = self.growth.targets(ai, halls)
            if (
                not saving
                and "SPAWNINGPOOL" in ready
                and ready.intersection({"LAIR", "HIVE"})
                and "HYDRALISKDEN" not in (ready | pending)
                and self.growth.hydras(ai)
                and ai.supply_army >= 40
                and ai.minerals >= 500
                and ai.vespene >= 250
                and await self.den.place(ai, U.HYDRALISKDEN, ai.event)
            ):
                return
        drones = int(ai.already_pending(U.DRONE))
        grow = workers + drones < target
        if grow and workers < 16:
            plan.add(BuildWorkers(to_count=workers + 1))

        pool = "SPAWNINGPOOL" in ready
        expand = (
            pool
            and not saving
            and len(halls) < bases
            and not ai.structure_pending(U.HATCHERY)
            and not (ai.mediator.get_did_enemy_rush and ai.supply_army < 16)
        )
        if pool and workers >= 16 and not saving:
            self.economy(plan, home, ready, workers, len(halls), exhausted, developed)
            if expand:
                if late:
                    plan.add(MiningExpansion(len(halls) + 1, self.growth))
                else:
                    plan.add(ExpansionController(to_count=bases, max_pending=1))

        if ai.state.game_loop >= self.next_army and spend_on_army(
            workers, mining, ai.minerals, drones, expand and not developed
        ):
            # A failed site search or the last ten Drones must not disable bursts.
            recovering = grow and (not developed or workers < 70)
            self.limit = larva_limit(ai, recovering, saving, expand and not developed)
            if late:
                self.options = ["ZERGLING"] if pool else []
                if (
                    developed
                    and pool
                    and "HYDRALISKDEN" in ready
                    and len(ai.units(U.ZERGLING)) >= 24
                    and len(ai.units(U.HYDRALISK)) + ai.already_pending(U.HYDRALISK)
                    < self.growth.hydras(ai)
                    and ai.minerals >= self.reserve_m + 150
                    and ai.vespene >= self.reserve_g + 175
                ):
                    self.options.insert(0, "HYDRALISK")
            else:
                choose = army_options if ai.motion.ling_roach else trained_units
                self.options = choose(ready, Counter(u.type_id.name for u in ai.units))
            plan.add(self)
        if grow and workers >= 16:
            plan.add(BuildWorkers(to_count=workers + 1))
        ai.register_behavior(plan)

        if saving or not pool:
            return
        if ai.time < 300 and ai.mediator.get_did_enemy_rush:
            await ai.macro_manager._build_spines()
        if (
            not ai.motion.ling_roach
            and not ai.motion.ling_bane_macro
            and ai.minerals > 500
            and ai.vespene >= 200
        ):
            await ai.macro_manager._build_nydus_networks()

    async def reinforce(self, halls, ready):
        """Only restore essential production, make supply and reinforce the attack."""
        ai = self.ai
        if "SPAWNINGPOOL" not in ready:
            if ai.workers and not ai.structure_pending(U.SPAWNINGPOOL):
                await self.recovery.place(ai, U.SPAWNINGPOOL, ai.event)
            return
        plan = MacroPlan()
        plan.add(AutoSupply(base_location=halls.first.position))
        if ai.state.game_loop >= self.next_army:
            self.limit = 1
            swarm = ai.motion.committed_swarm
            self.options = swarm.options(ready, ai.units) if swarm else ["ZERGLING"]
            self.reserve_m = self.reserve_g = 0
            plan.add(self)
        ai.register_behavior(plan)

    def economy(self, plan, home, ready, workers, bases, exhausted, developed=False):
        ai = self.ai
        queens = len(ai.units(U.QUEEN))
        pending = int(ai.already_pending(U.QUEEN))
        if queen_room(bases, queens, pending) and (
            not ai.motion.ling_roach or queens + pending < 7
        ):
            plan.add(
                SpawnController(
                    army_composition_dict={U.QUEEN: {"proportion": 1.0, "priority": 0}},
                    maximum=1,
                )
            )
        if workers > 20:
            gases = 1 + (workers >= 32) + (workers >= 48)
            if developed and ai.vespene < 500 and ai.minerals >= 300:
                gases += 1 + (workers >= 70 and "HYDRALISKDEN" in ready)
            plan.add(GasBuildingController(to_count=gases + exhausted))
        if (
            "LAIR" not in ready
            and "HIVE" not in ready
            and (queens >= 7 or self.recovery.seen.intersection({"HYDRALISKDEN", "SPIRE"}))
        ):
            plan.add(TechUp(desired_tech=U.LAIR, base_location=home))
        if ai.supply_used > 170 and "HIVE" not in ready:
            plan.add(TechUp(desired_tech=U.HIVE, base_location=home))
        if ai.macro_manager.upgrades_enabled:
            upgrades = ai.macro_manager.required_upgrades
            if ai.motion.ling_bane_macro:
                # The normal upgrade controller checks prerequisites and
                # requests the Nest for Hooks. No free tech or duplicate orders.
                upgrades = [UpgradeId.ZERGLINGMOVEMENTSPEED]
                if workers >= 48 and bases >= 3:
                    upgrades.extend(
                        [
                            UpgradeId.CENTRIFICALHOOKS,
                            UpgradeId.ZERGMELEEWEAPONSLEVEL1,
                            UpgradeId.ZERGGROUNDARMORSLEVEL1,
                            UpgradeId.ZERGMELEEWEAPONSLEVEL2,
                            UpgradeId.ZERGGROUNDARMORSLEVEL2,
                        ]
                    )
                if developed and ai.supply_army >= 40 and ai.minerals >= 400 and ai.vespene >= 300:
                    if "HIVE" in ready:
                        upgrades.extend(
                            [
                                UpgradeId.ZERGLINGATTACKSPEED,
                                UpgradeId.ZERGMELEEWEAPONSLEVEL3,
                                UpgradeId.ZERGGROUNDARMORSLEVEL3,
                            ]
                        )
                    if "HYDRALISKDEN" in ready and self.growth.hydras(ai):
                        upgrades.extend(
                            [UpgradeId.EVOLVEGROOVEDSPINES, UpgradeId.EVOLVEMUSCULARAUGMENTS]
                        )
            plan.add(UpgradeController(upgrade_list=upgrades, base_location=home))

    def execute(self, ai, config, mediator):
        """Use distinct larvae and Burny’s updated ledger after every accepted order."""
        if ai.state.game_loop < self.next_army:
            return False
        ordered = 0
        for larva in ai.larva:
            if ordered >= self.limit or ai.num_larva_left < 1:
                break
            if larva.tag in ai.unit_tags_received_action:
                continue
            # Only extra purchases must leave headroom for tech and Bane morphs.
            minerals = ai.minerals - self.reserve_m
            gas = ai.vespene - self.reserve_g
            if ordered:
                minerals -= 250
                gas = max(0, gas - 125)
            kind = choose_larva(
                self.options,
                lambda name: ai.calculate_cost(U[name]),
                SUPPLY,
                minerals,
                gas,
                ai.supply_left,
            )
            if not kind or not ai.can_afford(U[kind]):
                break
            if not larva(ABILITIES[kind], subtract_cost=True, subtract_supply=True):
                break
            if kind == "HYDRALISK" and active(ai):
                # Spend the rest of this burst on the Ling/Bane screen.
                self.options = ["ZERGLING"]
            ai.num_larva_left -= 1
            ordered += 1
            self.next_army = ai.state.game_loop + round(0.5 * FPS)
            ai.event("reinforcement", kind=kind, actor=larva.tag)
        return ordered > 0
