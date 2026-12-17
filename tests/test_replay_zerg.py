"""Run the post-handoff decision loop without an installed SC2 or QueenBot."""

import asyncio
from collections import Counter
from enum import Enum
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock

import pytest

from tools.replay_bots import replay_zerg as replay
from tools.replay_bots.player import gas_quota


def test_tumor_can_extend_toward_a_missing_tech_site_without_sealing_it():
    def job(site):
        return Record(
            kind="ROACHWARREN", issued=None, done=None, goal=Record(site=site, start=5583)
        )

    origin = (42.5, 114.5)
    jobs = [job((53.5, 123.5)), job((51.5, 118.5))]

    def covered(site):
        return False

    def legal(site):
        return site == (49.5, 119.5) or site == (48.5, 120.5)

    assert replay.opening_tumor(origin, jobs, 4300, covered, legal) == (48.5, 120.5)
    assert replay.opening_tumor(origin, jobs, 4300, lambda site: True, legal) is None
    assert replay.opening_tumor(origin, jobs, 5520, covered, legal) is None
    assert replay.opening_tumor(origin, jobs, 4300, covered, lambda site: False) is None
    jobs[0].issued = 4290
    assert replay.opening_tumor(origin, jobs, 4300, covered, legal) is None


IDS = Enum("Unit", sorted(replay.BUILDS | replay.PRODUCES | {"EGG", "LARVA", "EXTRACTORRICH"}))
G = Enum("Upgrade", "ARMOR1 ARMOR2 SHROUD")
RESEARCH = {
    "ARMOR1": replay.Research(G.ARMOR1, "EVOLUTIONCHAMBER"),
    "ARMOR2": replay.Research(G.ARMOR2, "EVOLUTIONCHAMBER", "LAIR", "ARMOR1"),
    "SHROUD": replay.Research(G.SHROUD, "INFESTATIONPIT"),
}
SPELL = Enum("Ability", sorted(replay.PRODUCES | RESEARCH.keys() | {"REBIND"}))


def test_late_hatchery_does_not_suspend_mining_for_the_next_lair_and_nest():
    opening = Record(end_reason=None, workers_per_gas=0)
    economy = Record(goal=None, bank_for_handoff=Mock(return_value=False))
    owner = Record(state=Record(game_loop=6400), supply_workers=40, vespene=8)
    production = Record(workers_per_gas=3, ai=owner)
    assert gas_quota(opening, economy, production) == 0
    economy.bank_for_handoff.return_value = True
    assert gas_quota(opening, economy, production) == 3
    economy.goal = Record()
    assert gas_quota(opening, economy, production) == 3
    production.workers_per_gas = 1
    opening.end_reason = "complete"
    assert gas_quota(opening, economy, production) == 1
    assert gas_quota(opening, None, None) is None


def test_frozen_wave_and_continuation_tags_reserve_live_morph_donors():
    ai = Bot()
    wave, committed, free = [ai.add("ZERGLING") for _ in range(3)]
    ai.combat.wave = Record(phase="executing", tags=frozenset({wave.tag}))
    ai.motion.pressure = Record(committed={committed.tag})
    stock = replay.Stock(ai, {})
    assert stock.idle["ZERGLING"] == [free]
    assert not ai.motion.picked and ai.combat.wave.tags == {wave.tag}


def test_same_rejected_creep_site_backs_off_without_blocking_a_new_site_or_new_queen():
    history = {}
    target = Record(x=41.0, y=122.0)
    delays = [replay.creep_backoff(history, 2, target) for _ in range(10)]
    assert delays[:3] == [48, 96, 192]
    assert delays[-1] == round(60 * replay.FPS)
    assert replay.creep_backoff(history, 3, target) == 48
    assert replay.creep_backoff(history, 3, Record(x=42.4, y=121.6)) == 96
    assert replay.creep_backoff(history, 2, Record(x=43, y=117)) == 48


def test_workers_harvesting_inside_extractors_are_not_replaced(ai):
    ai.supply_workers = 15
    assert not ai.step(goal(workers=15))
    ai.supply_workers = 14
    assert ai.step(goal(workers=15)) == "DRONE"


def test_injection_pairs_persist_at_five_bases_and_replace_lost_queens_or_hatcheries():
    queens = [Record(tag=i, position=(i * 10, 0)) for i in range(1, 6)]
    homes = [Record(tag=i + 10, position=(i * 10, 1)) for i in range(1, 6)]
    pairs = replay.injection_pairs(queens, homes, {})
    assert pairs == {1: 11, 2: 12, 3: 13, 4: 14}
    queens[2].position = (50, 0)
    assert replay.injection_pairs(queens, homes, pairs) == pairs
    assert replay.injection_pairs(queens[1:], homes[2:], pairs) == {3: 13, 4: 14, 5: 15}
    assert replay.injection_pairs(queens[:2], homes, {}) == {1: 11, 2: 12}
    assert not replay.injection_pairs(queens, [], pairs)
    assert not replay.injection_pairs([], homes, pairs)


def goal(**changes):
    values = {
        "army": {},
        "tech": {},
        "upgrades": (),
        "bases": 1,
        "gas": 0,
        "queens": 0,
        "workers": 12,
        "recovering": False,
        "expired": False,
        "extra_producers": 0,
        "gas_staff": 3,
        "upcoming": (),
    }
    return Record(**(values | changes))


class Point(tuple):
    @property
    def position(self):
        return self

    def towards(self, _, amount):
        return Point((self[0] + amount, self[1]))


class Bot:
    def __init__(self):
        self.game_data = Record(
            units={
                IDS[k].value: Record(creation_ability=Record(exact_id=SPELL[k]))
                for k in replay.PRODUCES
            },
            upgrades={k.value: Record(research_ability=Record(exact_id=SPELL[k.name])) for k in G},
            abilities={SPELL.REBIND.value: Record(link_name="MorphToBaneling")},
        )
        self.all_own_units = []
        self.start_location = Point((10, 10))
        self.game_info = Record(map_center=Point((50, 50)))
        self.townhalls = Record(ready=[])
        self.workers = []
        self.gas_buildings = []
        self.all_gas_buildings = []
        self.vespene_geyser = []
        self.mineral_field = [Record(position=Point((9, 12)), mineral_contents=800)]
        self.minerals = self.vespene = 1000
        self.supply_left, self.supply_cap, self.supply_used = 20, 50, 30
        self.num_larva_left = 1
        self.unit_tags_received_action = set()
        self.state = Record(upgrades=set(), game_loop=7100)
        self.combat = Record(stopped=False, wave=Record(phase="off", tags=set()))
        self.motion = Record(picked=set())
        self.prices = {}
        self.events = []
        self.find_placement = AsyncMock(return_value=Point((14, 14)))
        self.has_creep = Mock(return_value=True)
        self.location_is_blocked = Mock(return_value=False)
        self.mediator = Record(
            get_building_counter=Counter(),
            get_ground_grid=object(),
            is_position_safe=Mock(return_value=True),
            can_place_structure=Mock(return_value=True),
            get_own_expansions=[(Point((40, 40)), 1.0), (Point((60, 60)), 2.0)],
            build_with_specific_worker=Mock(return_value=True),
        )
        self.add("HATCHERY")
        self.add("SPAWNINGPOOL")
        self.add("LARVA")
        for _ in range(12):
            self.workers.append(self.add("DRONE"))
        self.mediator.select_worker = Mock(return_value=self.workers[0])

    def add(self, name, order=None, ready=True):
        u = Mock(
            tag=len(self.all_own_units) + 1,
            type_id=Record(name=name),
            is_ready=ready,
            position=self.start_location,
            is_idle=not order,
            abilities=set(SPELL),
            orders=[],
            passengers=[],
            return_value=True,
        )
        if order:
            u.orders = [Record(ability=Record(exact_id=SPELL[order]), progress=0)]
        if name in {"HATCHERY", "LAIR", "HIVE"} and ready:
            self.townhalls.ready.append(u)
        self.all_own_units.append(u)
        return u

    def event(self, event, **data):
        self.events.append((event, data))

    def calculate_cost(self, key):
        m, g = self.prices.get(key.name, (50, 0))
        return Record(minerals=m, vespene=g)

    def can_afford(self, key, check_supply_cost=True):
        cost = self.calculate_cost(key)
        return self.minerals >= cost.minerals and self.vespene >= cost.vespene

    def can_feed(self, key):
        return self.calculate_supply_cost(key) <= self.supply_left

    def calculate_supply_cost(self, key):
        return {"OVERLORD": 0, "OVERSEER": 0, "BANELING": 0, "BROODLORD": 2, "ULTRALISK": 6}.get(
            key.name, 1
        )

    def step(self, target, loops=12):
        self.state.game_loop += loops
        self.events.clear()
        asyncio.run(self.controller.update(target))
        orders = [data for event, data in self.events if event == "continuation_order"]
        assert len(orders) <= 1
        return orders[0]["kind"] if orders else None


@pytest.fixture
def ai(monkeypatch):
    monkeypatch.setattr(replay, "_catalog", lambda: (IDS.__members__, RESEARCH))
    bot = Bot()
    bot.controller = replay.ReplayZerg(bot)
    return bot


def test_macro_hatchery_requires_spare_income_and_larva_pressure_at_home(ai):
    ai.minerals = 2300
    ai.num_larva_left = 0
    ai.workers.extend(ai.add("DRONE") for _ in range(25))
    target = goal(workers=37, army={"ZERGLING": 50}, expired=True, extra_producers=2)
    assert ai.step(target) == "HATCHERY"
    assert ai.mediator.build_with_specific_worker.call_args.kwargs["pos"] == Point((14, 14))
    assert not ai.controller.gas_base
    ai.mediator.build_with_specific_worker.reset_mock()
    ai.num_larva_left = 4
    ai.step(target, loops=200)
    ai.mediator.build_with_specific_worker.assert_not_called()


@pytest.mark.parametrize(
    "kind, prerequisites",
    [
        ("ZERGLING", []),
        ("ROACH", ["ROACHWARREN"]),
        ("INFESTOR", ["LAIR", "INFESTATIONPIT"]),
        ("SWARMHOSTMP", ["LAIR", "INFESTATIONPIT"]),
        ("HYDRALISK", ["LAIR", "HYDRALISKDEN"]),
        ("VIPER", ["HIVE", "INFESTATIONPIT"]),
        ("ULTRALISK", ["HIVE", "INFESTATIONPIT", "ULTRALISKCAVERN"]),
        ("MUTALISK", ["LAIR", "SPIRE"]),
        ("CORRUPTOR", ["LAIR", "SPIRE"]),
    ],
)
def test_follow_the_earned_army_only(ai, kind, prerequisites):
    for tech in prerequisites:
        ai.add(tech)
    target = goal(army={kind: 4}, expired=True)
    assert ai.step(target) == kind
    assert ai.num_larva_left == 0
    ai.num_larva_left = 1
    assert ai.step(target, 1) is None
    assert ai.step(target) is None
    ai.add("LARVA")
    assert ai.step(target) == kind


@pytest.mark.parametrize(
    "unit, parent, prereqs, cocoon",
    [
        ("RAVAGER", "ROACH", ["ROACHWARREN"], "RAVAGERCOCOON"),
        ("BANELING", "ZERGLING", ["BANELINGNEST"], "BANELINGCOCOON"),
        ("LURKERMP", "HYDRALISK", ["LAIR", "HYDRALISKDEN", "LURKERDENMP"], "LURKERMPEGG"),
        ("BROODLORD", "CORRUPTOR", ["HIVE", "INFESTATIONPIT", "GREATERSPIRE"], "BROODLORDCOCOON"),
        ("OVERSEER", "OVERLORD", ["LAIR"], "OVERLORDCOCOON"),
    ],
)
def test_morph_needs_a_free_parent_then_counts_the_cocoon_once(ai, unit, parent, prereqs, cocoon):
    for tech in prereqs:
        ai.add(tech)
    donor = ai.add(parent)
    target = goal(army={unit: 1})
    ai.combat.wave = Record(phase="push", tags={donor.tag})
    assert ai.step(target) == parent
    donor.assert_not_called()
    ai.combat.stopped = True
    ai.motion.picked = {donor.tag}
    ai.add("EGG", parent)
    assert ai.step(target) is None
    ai.motion.picked.clear()
    before = ai.supply_left
    assert ai.step(target) == unit
    assert ai.supply_left == before - ai.calculate_supply_cost(IDS[unit])
    donor.assert_called_once_with(
        SPELL.REBIND if unit == "BANELING" else SPELL[unit],
        subtract_cost=True,
        subtract_supply=True,
    )
    ai.all_own_units.remove(donor)
    ai.add(cocoon, unit, ready=False)
    assert ai.step(target) is None
    stock = replay.Stock(ai, ai.controller.products)
    assert stock.pending[unit] == 1


def test_morphed_counts_and_burrowed_forms_preserve_the_intended_mix(ai):
    ai.add("ROACHWARREN")
    ai.add("ROACHBURROWED")
    ai.add("RAVAGERBURROWED")
    ai.add("EGG", "ZERGLING")
    target = goal(army={"ROACH": 1, "RAVAGER": 1, "ZERGLING": 2})
    assert ai.step(target) is None
    assert ai.step(goal(army={"RAVAGER": 2, "ROACH": 1})) == "ROACH"


@pytest.mark.parametrize(
    ("parent", "morph", "technology"),
    [("ZERGLING", "BANELING", "BANELINGNEST"), ("ROACH", "RAVAGER", "ROACHWARREN")],
)
@pytest.mark.parametrize("reason", ["expired", "recovering"])
def test_replacements_keep_the_original_ratio_even_when_under_strength(
    ai, parent, morph, technology, reason
):
    ai.add(technology)
    for _ in range(4):
        ai.add(parent)
    ai.add(morph)
    army = {parent: 40, morph: 10}
    # One of five is already morphed. Do not spend the remaining donors
    # chasing an absolute target that assumed a full, healthy army.
    assert ai.step(goal(army=army, **{reason: True})) == parent
    assert not ai.controller.reserved_tags
    # The next batch can grow the whole composition in proportion.
    for _ in range(5):
        ai.add(parent)
    assert ai.step(goal(army=army, **{reason: True})) == morph


def test_extra_hatcheries_follow_ongoing_larva_pressure_one_at_a_time_after_expiry(ai):
    ai.num_larva_left = 0
    ai.workers.extend(ai.add("DRONE") for _ in range(35))
    target = goal(workers=47, army={"ZERGLING": 140}, expired=True, extra_producers=6)
    ai.add("HATCHERY")
    ai.minerals = 1800
    assert ai.step(target) != "HATCHERY"
    ai.minerals = 4000
    assert ai.step(target, 200) == "HATCHERY"
    second = ai.add("HATCHERY", ready=False)
    assert ai.step(target, 200) != "HATCHERY"
    second.is_ready = True
    ai.townhalls.ready.append(second)
    assert ai.step(target, 200) == "HATCHERY"
    ai.add("HATCHERY")
    assert ai.step(target, 200) != "HATCHERY"


def test_recovery_keeps_drones_on_minerals_while_gas_is_banked(ai):
    ai.add("EXTRACTOR").vespene_contents = 1000
    ai.minerals = 220
    target = goal(gas=3, gas_staff=1, recovering=True)
    well = Mock(return_value=Record(position=Point((11, 12))))
    ai.controller.geyser = well
    assert ai.step(target) is None
    well.assert_not_called()
    ai.vespene = 380
    ai.step(target)
    well.assert_called_once()


def test_source_timing_and_first_morph_do_not_wait_for_a_full_army(ai):
    ai.add("BANELINGNEST")
    ai.add("ZERGLING")
    ai.add("ZERGLING")
    army = {"ZERGLING": 40, "BANELING": 2}
    assert ai.step(goal(army=army, expired=True)) == "BANELING"
    ai.add("BANELING")
    assert ai.step(goal(army=army)) == "BANELING"


def test_research_waits_for_observed_prerequisite_even_with_idle_second_lab(ai):
    ai.add("LAIR")
    ai.add("EVOLUTIONCHAMBER", "ARMOR1")
    spare = ai.add("EVOLUTIONCHAMBER")
    target = goal(upgrades=("ARMOR2",))
    assert ai.step(target) is None
    ai.state.upgrades.add(G.ARMOR1)
    spare.abilities.clear()
    assert ai.step(target) is None
    spare.abilities.add(SPELL.ARMOR2)
    assert ai.step(target) == "ARMOR2"
    ai.state.upgrades.add(G.ARMOR2)
    assert ai.step(target) is None


def test_missing_upgrade_never_prevents_legal_reinforcement(ai):
    ai.game_data.upgrades.clear()
    ai.controller = replay.ReplayZerg(ai)
    ai.add("LAIR")
    ai.add("INFESTATIONPIT")
    assert ai.step(goal(upgrades=("SHROUD", "UNKNOWN"), army={"ZERGLING": 4})) == "ZERGLING"
    assert ai.controller.unsupported == {"SHROUD", "UNKNOWN"}


def test_lost_tech_waits_for_builders_then_retries_and_resumes(ai):
    pool = ai.all_own_units.pop(1)
    target = goal(army={"ROACH": 2})
    ai.mediator.get_building_counter[IDS.SPAWNINGPOOL] = 1
    assert ai.step(target) is None
    ai.mediator.get_building_counter.clear()
    ai.find_placement.return_value = None
    assert ai.step(target) is None
    ai.find_placement.return_value = Point((14, 14))
    assert ai.step(target) is None
    assert ai.step(target, 120) == "SPAWNINGPOOL"
    ai.all_own_units.append(pool)
    assert ai.step(target, 48) == "ROACHWARREN"
    ai.add("ROACHWARREN", ready=False)
    assert ai.step(target) is None
    ai.all_own_units[-1].is_ready = True
    assert ai.step(target) == "ROACH"


def test_queued_warren_never_blocks_replacing_its_destroyed_pool(ai):
    pool = ai.all_own_units.pop(1)
    ai.mediator.get_building_counter[IDS.ROACHWARREN] = 1
    target = goal(army={"ROACH": 3}, recovering=True)
    assert ai.step(target) == "SPAWNINGPOOL"
    ai.all_own_units.append(pool)
    assert not ai.step(target, 80)
    ai.mediator.get_building_counter.clear()
    ai.add("ROACHWARREN")
    assert ai.step(target) == "ROACH"


def test_hive_and_greater_spire_are_morphs_and_hatchery_jobs_need_idle_bases(ai):
    target = goal(army={"BROODLORD": 1})
    assert ai.step(target) == "LAIR"
    ai.townhalls.ready[0].type_id.name = "LAIR"
    ai.add("INFESTATIONPIT")
    ai.add("SPIRE")
    assert ai.step(target, 1400) == "HIVE"
    ai.townhalls.ready[0].type_id.name = "HIVE"
    assert ai.step(target) == "GREATERSPIRE"
    ai.add("GREATERSPIRE")
    assert ai.step(target) == "CORRUPTOR"


def test_recently_lost_tech_is_restored_even_between_batches(ai):
    den = ai.add("ROACHWARREN")
    assert ai.step(goal()) is None
    ai.all_own_units.remove(den)
    assert ai.step(goal()) == "ROACHWARREN"


def test_emergency_drones_and_supply_precede_an_army_and_limit_gas(ai):
    ai.all_own_units = ai.all_own_units[:-6]
    ai.workers = ai.workers[:-6]
    ai.supply_left = 0
    well = ai.add("EXTRACTORRICH")
    well.vespene_contents = 1000
    target = goal(army={"ZERGLING": 10}, recovering=True, gas=1)
    assert ai.step(target) == "OVERLORD"
    assert ai.controller.workers_per_gas == 1
    ai.num_larva_left = 1
    ai.add("EGG", "OVERLORD")
    assert ai.step(target) is None
    ai.supply_left = 8
    ai.add("LARVA")
    assert ai.step(target) == "DRONE"


def test_reservations_wait_for_tech_and_allow_only_surplus_spending(ai):
    ai.prices.update(ROACHWARREN=(150, 0), LAIR=(150, 100))
    target = goal(army={"ZERGLING": 4}, tech={"LAIR": 1})
    ai.mediator.get_building_counter[IDS.ROACHWARREN] = 1
    ai.minerals = 190
    assert ai.step(target) is None
    ai.minerals, ai.vespene = 350, 50
    ai.gas_buildings = [object()]
    assert ai.step(target) == "ZERGLING"


def test_replace_exhausted_wells_and_skip_occupied_geysers(ai):
    ai.mediator.can_place_structure.side_effect = AssertionError("no grid size for Extractors")
    ai.mediator.is_position_safe.side_effect = lambda *, grid, position: position != (15, 15)
    used = ai.add("EXTRACTOR")
    used.vespene_contents = 0
    ai.all_gas_buildings = [used]
    ai.vespene_geyser = [
        Record(position=Point(xy), vespene_contents=2000, is_visible=True)
        for xy in [(10, 10), (15, 15)]
    ]
    assert ai.step(goal(gas=1)) == "EXTRACTOR"
    assert ai.mediator.build_with_specific_worker.call_args.kwargs["pos"] is ai.vespene_geyser[1]


def test_depleted_base_replaced_once_and_blocked_sites_skipped(ai):
    ai.mineral_field = [
        Record(position=point, mineral_contents=800) for point, _ in ai.mediator.get_own_expansions
    ]
    ai.mediator.can_place_structure.side_effect = [False, True]
    assert ai.step(goal()) == "HATCHERY"
    assert ai.mediator.build_with_specific_worker.call_args.kwargs["pos"] == (60, 60)
    ai.add("HATCHERY", ready=False)
    assert ai.step(goal(), 50) is None


def test_gas_starvation_finds_a_fresh_cluster_instead_of_waiting_forever(ai):
    ai.vespene = 0
    ai.prices["LAIR"] = (150, 100)
    ai.vespene_geyser = [Record(position=Point((58, 60)), is_visible=False, vespene_contents=0)]
    target = goal(tech={"LAIR": 1})
    assert ai.step(target) is None
    assert ai.step(target) == "HATCHERY"
    assert ai.mediator.build_with_specific_worker.call_args.kwargs["pos"] == (60, 60)
    ai.add("HATCHERY", ready=False)
    assert ai.step(target, 80) is None


def test_queue_reconciliation_and_late_loss_restore_only_the_missing_unit(ai):
    base = ai.townhalls.ready[0]
    base.orders = [Record(ability=Record(exact_id=SPELL.QUEEN))]
    base.is_idle = False
    target = goal(queens=1, expired=True)
    assert ai.step(target) is None
    base.is_idle, base.orders = True, []
    queen = ai.add("QUEEN")
    assert ai.step(target) is None
    ai.all_own_units.remove(queen)
    assert ai.step(target, 14_000) == "QUEEN"


def test_overlord_supply_cap_and_large_units(ai):
    ai.add("HIVE")
    ai.add("INFESTATIONPIT")
    ai.add("ULTRALISKCAVERN")
    ai.supply_left = 4
    target = goal(army={"ULTRALISK": 1})
    assert ai.step(target) == "OVERLORD"
    ai.supply_cap = 200
    ai.num_larva_left = 1
    ai.add("LARVA")
    assert ai.step(target) is None


def test_nydus_cargo_is_not_dead_or_an_available_morph_parent(ai):
    ai.add("LAIR")
    ai.add("ROACHWARREN")
    passenger = Record(tag=1000, type_id=IDS.ROACH)
    for name in ("NYDUSNETWORK", "NYDUSCANAL"):
        ai.add(name).passengers = [passenger]
    stock = replay.Stock(ai, ai.controller.products)
    assert stock.live["ROACH"] == 1
    assert not stock.idle["ROACH"]
    assert ai.step(goal(army={"ROACH": 1})) is None


def test_saving_for_a_paid_morph_reserves_its_donor_and_allows_surplus_growth(ai):
    ai.add("ROACHWARREN")
    donor = ai.add("ROACH")
    ai.prices["RAVAGER"] = (25, 75)
    ai.vespene = 50
    ai.gas_buildings = [object()]
    target = goal(army={"RAVAGER": 1, "ZERGLING": 2})
    assert ai.step(target) == "ZERGLING"
    assert ai.controller.reserved_tags == {donor.tag}
    ai.vespene = 75
    assert ai.step(target) == "RAVAGER"


def test_rejected_order_cannot_earn_completion_and_gets_a_delayed_retry(ai):
    larva = ai.all_own_units[2]
    larva.return_value = False
    target = goal(army={"ZERGLING": 2})
    assert ai.step(target) is None
    assert ai.num_larva_left == 1
    larva.return_value = True
    assert ai.step(target) is None
    assert ai.step(target, 50) == "ZERGLING"


def test_transport_uses_an_idle_overlord_over_creep(ai):
    ai.add("LAIR")
    far = ai.add("OVERLORD")
    far.position = Point((70, 70))
    nearby = ai.add("OVERLORD")
    ai.has_creep.side_effect = lambda point: point == ai.start_location
    assert ai.step(goal(army={"OVERLORDTRANSPORT": 1})) == "OVERLORDTRANSPORT"
    far.assert_not_called()
    nearby.assert_called_once()
    assert ai.controller.reserved_tags == {nearby.tag}


def test_committed_followup_keeps_its_idle_units_and_morphs_only_reserves(ai):
    ai.add("ROACHWARREN")
    front = ai.add("ROACH")
    spare = ai.add("ROACH")
    ai.motion.pressure = Record(committed={front.tag})
    assert ai.step(goal(army={"RAVAGER": 1})) == "RAVAGER"
    front.assert_not_called()
    spare.assert_called_once()


def test_missing_hall_waits_for_morph_then_rebuilds_an_actual_loss(ai):
    base = ai.townhalls.ready.pop()
    base.type_id.name = "LAIR"
    base.is_ready = False
    assert ai.step(goal()) is None
    ai.mineral_field.append(Record(position=Point((42, 42)), mineral_contents=800))
    ai.all_own_units.remove(base)
    assert ai.step(goal()) == "HATCHERY"


def test_supported_targets_match_the_shared_continuation_contract():
    from companion.opponents.continuation import FORCES, TECH

    assert TECH["Zerg"] == set(replay.TECH)
    assert FORCES["Zerg"] <= replay.PRODUCES
