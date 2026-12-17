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

from companion.opponents.tracker import FPS
from tools.queenbot_ares import ABILITIES
from tools.queenbot_opening import SUPPLY
from tools.replay_bots.continuity import (
    TECH,
    Recovery,
    choose_larva,
    expansion_limit,
    missing_tech,
    queen_room,
    spend_on_army,
    trained_units,
)


class ZergMacro:
    def __init__(self, ai):
        self.ai = ai
        self.recovery = Recovery()
        self.next_army = 0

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
        missing = missing_tech(self.recovery.seen, ready, pending)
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
        drones = int(ai.already_pending(U.DRONE))
        grow = workers + drones < target
        if grow and workers < 16:
            plan.add(BuildWorkers(to_count=workers + 1))

        pool = "SPAWNINGPOOL" in ready
        bases = expansion_limit(workers, len(halls) - mining)
        expand = (
            pool
            and not saving
            and len(halls) < bases
            and not ai.structure_pending(U.HATCHERY)
            and not (ai.mediator.get_did_enemy_rush and ai.supply_army < 16)
        )
        if pool and workers >= 16 and not saving:
            self.economy(plan, home, ready, workers, len(halls), exhausted)
            if expand:
                plan.add(ExpansionController(to_count=bases, max_pending=1))

        if ai.state.game_loop >= self.next_army and spend_on_army(
            workers, mining, ai.minerals, drones, expand
        ):
            self.options = trained_units(ready, Counter(u.type_id.name for u in ai.units))
            plan.add(self)
        if grow and workers >= 16:
            plan.add(BuildWorkers(to_count=workers + 1))
        ai.register_behavior(plan)

        if saving or not pool:
            return
        if ai.time < 300 and ai.mediator.get_did_enemy_rush:
            await ai.macro_manager._build_spines()
        if ai.minerals > 500 and ai.vespene >= 200:
            await ai.macro_manager._build_nydus_networks()

    def economy(self, plan, home, ready, workers, bases, exhausted):
        ai = self.ai
        queens = len(ai.units(U.QUEEN))
        if queen_room(bases, queens, int(ai.already_pending(U.QUEEN))):
            plan.add(
                SpawnController(
                    army_composition_dict={U.QUEEN: {"proportion": 1.0, "priority": 0}},
                    maximum=1,
                )
            )
        if workers > 20:
            gases = 1 + (workers >= 32) + (workers >= 48)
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
            plan.add(
                UpgradeController(
                    upgrade_list=ai.macro_manager.required_upgrades, base_location=home
                )
            )

    def execute(self, ai, config, mediator):
        """One legal Larva order. Leave subsequent frames free for worker production."""
        larva = next((u for u in ai.larva if u.tag not in ai.unit_tags_received_action), None)
        if not larva or ai.num_larva_left < 1:
            return False
        kind = choose_larva(
            self.options,
            lambda name: ai.calculate_cost(U[name]),
            SUPPLY,
            ai.minerals - self.reserve_m,
            ai.vespene - self.reserve_g,
            ai.supply_left,
        )
        if not kind or not ai.can_afford(U[kind]):
            return False
        if not larva(ABILITIES[kind], subtract_cost=True, subtract_supply=True):
            return False
        ai.num_larva_left -= 1
        self.next_army = ai.state.game_loop + round(0.5 * FPS)
        ai.event("reinforcement", kind=kind, actor=larva.tag)
        return True
