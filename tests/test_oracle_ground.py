"""Private seat, observed pairs and real assembly through GroupDispatch."""

from types import SimpleNamespace as Record

import pytest
import test_group_dispatch
from test_zerg_squads import Tile, unit

from tools.replay_bots import field_strategy, trial
from tools.replay_bots.field_strategy import ORACLE_GROUND, compatible
from tools.replay_bots.field_wave import FieldWave
from tools.replay_bots.oracle_ground import OracleGround
from tools.replay_bots.player import group_strategy

plans = test_group_dispatch.plans
motion = test_group_dispatch.motion
squad = test_group_dispatch.squad


def test_only_reviewed_oracle_seat(plans, tmp_path, monkeypatch):
    plan = plans[1]
    plan["goals"][0]["kind"] = "ORACLE"
    plan.update(style="Harass", move={"intent": "oracle", "loop": 4900})
    assert not compatible(plan, ORACLE_GROUND)
    monkeypatch.setattr(field_strategy, "reviewed_oracle", lambda candidate: candidate == plan)
    assert not compatible(plan, "All-in")
    assert not compatible(plan, "Timing")
    assert not compatible(plan, "Macro")
    groups = {"2": dict(test_group_dispatch.review(plan), strategy=ORACLE_GROUND)}
    assert trial.group_end(plans, None, 4, 9000, groups, None) == 9000
    trial.write_inputs(tmp_path, plans, None, {}, groups=groups)
    assert group_strategy(tmp_path / "1", {"stepped": True}, plans[0]) is None
    assert group_strategy(tmp_path / "2", {"stepped": True}, plan) == ORACLE_GROUND
    with pytest.raises(ValueError):
        group_strategy(tmp_path / "2", {"stepped": True}, dict(plan, cutoff=1))


@pytest.fixture
def gate(motion):
    ai = motion.ai
    ai.units = []
    ai.structures = []
    ai.expansion_locations_list = [Tile((10 + 20 * i, 10)) for i in range(3)]
    ai.townhalls = [
        Record(is_ready=True, is_flying=False, position=p) for p in ai.expansion_locations_list
    ]
    ai.mineral_field = [
        Record(is_visible=True, mineral_contents=900, position=p)
        for p in ai.expansion_locations_list
    ]
    motion.started = 4900
    motion.exits = Record(rally=lambda: Tile((32, 10)))
    motion.wave = FieldWave(ai, motion.emit)
    return OracleGround(motion, ORACLE_GROUND)


def cycle(gate, index):
    ai = gate.motion.ai
    ai.units = [unit(index * 2 + i, name="STALKER") for i in range(2)]
    for u in ai.units:
        u.is_ready = False
    gate.observe(5000 + 500 * index)
    for u in ai.units:
        u.is_ready = True
    gate.observe(5080 + 500 * index)


@pytest.mark.parametrize(
    "reason", ["unfinished", "flying", "depleted", "fog", "duplicate", "inland"]
)
def test_recount_only_established_lines(gate, reason):
    ai = gate.motion.ai
    third = ai.townhalls[2]
    if reason == "unfinished":
        third.is_ready = False
    elif reason == "flying":
        third.is_flying = True
    elif reason == "depleted":
        ai.mineral_field[2].mineral_contents = 0
    elif reason == "fog":
        ai.mineral_field[2].is_visible = False
    elif reason == "duplicate":
        third.position = ai.townhalls[0].position
    else:
        third.position = Tile((80, 10))
    gate.observe(7400)
    assert gate.bases == 2
    third.is_ready = True
    gate.observe(9400)
    assert gate.bases == (3 if reason == "unfinished" else 2)


def test_handoff_commits_despite_missing_oracle_and_second_line(gate):
    ai = gate.motion.ai
    gate.motion.started = None
    ai.opening.end_reason = None
    gate.observe(1)
    cycle(gate, 1)
    assert gate.rounds == 1 and not gate.bases
    ai.opening.end_reason = "complete"
    ai.townhalls = ai.townhalls[:1]
    gate.observe(7400)
    assert gate.bases == 2


def test_no_credit_for_singletons_double_observations_or_other_units(gate):
    ai = gate.motion.ai
    for i in range(4):
        u = unit(i, name="STALKER")
        ai.units = [u]
        u.is_ready = False
        gate.observe(100 * i)
        u.is_ready = True
        gate.observe(100 * i + 80)
    ai.units = [unit(i, name="STALKER") for i in range(100, 105)]
    for u in ai.units:
        u.is_ready = True
    gate.observe(1000)
    assert gate.rounds == 0
    cycle(gate, 10)
    gate.observe(11000)
    assert gate.rounds == 1


@pytest.mark.parametrize("bases", [2, 3])
def test_pairs_do_not_replace_physical_assembly(gate, bases):
    ai = gate.motion.ai
    ai.townhalls = ai.townhalls[:bases]
    army = [unit(i + 50, name="STALKER") for i in range(4 * bases + 2)]
    for u in army:
        u.is_idle = True
    for i in range(2 * bases - 1):
        cycle(gate, i)
    gate.direct(army)
    assert not gate.active
    cycle(gate, 2 * bases)
    ai.enemy_units = [unit(777, point=(11, 10), name="MARINE")]
    gate.direct(army)
    assert not gate.active
    ai.enemy_units = []
    ai.unit_tags_received_action = {army[0].tag}
    air = unit(300, name="PHOENIX")
    air.is_flying = air.is_idle = True
    gate.direct([*army, air])
    assert not gate.active
    ai.unit_tags_received_action.clear()
    army[0].position = Tile((10, 10))
    gate.direct(army)
    assert not gate.active
    army[0].position = Tile((32, 10))
    gate.direct([*army, air])
    assert gate.active == {u.tag for u in army}
    assert gate.motion.wave.original == gate.active and gate.motion.wave.engagement


def test_extra_cycles_relax_only_escort_margin(gate):
    gate.motion.ai.townhalls.pop()
    for i in range(4):
        cycle(gate, i)
    army = [unit(i, name="STALKER") for i in range(9)]
    assert not gate.release(12000, army)
    cycle(gate, 4)
    assert not gate.release(12000, army[:8])
    cycle(gate, 5)
    assert not gate.release(12000, army[:7])
    assert gate.release(12000, army[:8])


def warp(gate, tag, now, kind="STALKER", *, complete=True):
    troop = unit(tag, name=kind)
    troop.is_ready = False
    gate.motion.ai.units = [troop]
    gate.observe(now)
    if complete:
        troop.is_ready = True
        gate.observe(now + 80)
    return troop


def working_gate(tag, *, powered=True, ready=True):
    return Record(tag=tag, type_id=Record(name="WARPGATE"), is_powered=powered, is_ready=ready)


@pytest.mark.parametrize("reason", ["complete", "interrupted"])
def test_one_gate_recovery_requires_production_and_assembly(gate, reason):
    ai = gate.motion.ai
    gate.motion.started = None
    ai.opening.end_reason = reason
    ai.townhalls = ai.townhalls[:1]
    ai.structures = [working_gate(1), working_gate(2, powered=False), working_gate(3, ready=False)]
    army = [unit(i + 50, name="STALKER") for i in range(10)]
    for u in army:
        u.is_idle = True
    for i, kind in enumerate(
        ["STALKER", "ADEPT", "ZEALOT", "STALKER", "ADEPT", "ZEALOT", "STALKER"]
    ):
        warp(gate, i, 5000 + i * 500, kind)
    assert gate.rounds == 3
    last = warp(gate, 7, 8500, complete=False)
    gate.observe(12000)
    gate.direct(army)
    assert gate.rounds == 3 and not gate.launched
    last.is_ready = True
    gate.observe(12004)
    gate.observe(12008)
    assert gate.rounds == 4
    army[0].position = Tile((10, 10))
    gate.direct(army)
    assert not gate.launched
    army[0].position = Tile((32, 10))
    gate.direct(army)
    assert gate.active == {u.tag for u in army}


@pytest.mark.parametrize("count", [0, 2, 3])
def test_single_gate_credit_needs_exactly_one_powered_gate_at_start(gate, count):
    ai = gate.motion.ai
    for i in range(4):
        ai.structures = [working_gate(tag) for tag in range(count)]
        u = warp(gate, i, 8000 + 500 * i, complete=False)
        ai.structures = [working_gate(1)]
        u.is_ready = True
        gate.observe(8100 + 500 * i)
    assert gate.rounds == 0 and gate.unpaired is None


def test_pre_handoff_adepts_and_ready_only_units_do_not_count(gate):
    ai = gate.motion.ai
    ai.opening.end_reason = None
    ai.units = [unit(i, name="ADEPT") for i in range(2)]
    for u in ai.units:
        u.is_ready = False
    gate.observe(7000)
    ai.opening.end_reason = "complete"
    for u in ai.units:
        u.is_ready = True
    gate.observe(7100)
    ai.units = [unit(i, name="ZEALOT") for i in range(2, 4)]
    for u in ai.units:
        u.is_ready = True
    gate.observe(7200)
    assert gate.rounds == 0


def test_third_line_increases_floor_until_launch(gate):
    ai = gate.motion.ai
    ai.townhalls[2].is_ready = False
    for i in range(4):
        cycle(gate, i)
    ai.townhalls[2].is_ready = True
    gate.observe(6700)
    army = [unit(i + 50, name="STALKER") for i in range(14)]
    assert gate.bases == 3 and not gate.release(6800, army)
    ai.townhalls.pop()
    cycle(gate, 4)
    cycle(gate, 5)
    assert not gate.release(8000, army[:-1])
    assert gate.release(8000, army)
    gate.observe(8100)
    assert gate.rounds == 6 and gate.bases == 3


def test_singleton_never_consumes_a_paired_start_twice(gate):
    ai = gate.motion.ai
    ai.structures = [working_gate(1)]
    warp(gate, 40, 4500)
    cycle(gate, 0)
    assert gate.unpaired == 40 and gate.rounds == 1
    warp(gate, 41, 5500, "ZEALOT")
    assert gate.unpaired is None and gate.rounds == 2
