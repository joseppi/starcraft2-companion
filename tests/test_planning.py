import os
from collections import Counter

import pytest
from pydantic import ValidationError

from companion.model import Build, Cue, groups, layout
from companion.planning.engine import mineral_income, simulate
from companion.planning.reference import (
    BIRTHS,
    LOSSES,
    MULES,
    ORDERS,
    SCANS,
    TIMES,
    byun_plan,
    original,
    production_at,
    recording,
    try_order,
    variation,
)
from companion.planning.spec import (
    ACTIONS,
    CC,
    HORIZON,
    LOOPS,
    MAIN,
    MOVES,
    UNITS,
    Order,
    Plan,
    Queue,
    Step,
)
from companion.service import Service
from tools.planner_check import before, early_third, scenarios


def test_seven_minute_reference():
    assert all(len(order) == len(TIMES) and set(order) == set(TIMES) for order in ORDERS.values())
    reference = original()
    assert reference.cutoff == 420
    assert len(reference.visible) == 35
    assert [s.structure for s in reference.visible if s.structure in MOVES] == list(MOVES)
    assert TIMES["cc3"] == 7963 / LOOPS
    assert TIMES["r5"] == 8886 / LOOPS
    assert len(groups(reference)) == 34
    assert production_at(275) == {
        "SCV": 34,
        "Marine": 16,
        "Reaper": 1,
        "Medivac": 2,
        "Siege Tank": 0,
    }
    assert production_at(360) == {
        "SCV": 42,
        "Marine": 28,
        "Reaper": 1,
        "Medivac": 2,
        "Siege Tank": 2,
    }
    assert production_at(420)["Marine"] == 40
    assert production_at(420, True)["Marine"] == 22
    assert production_at(420, True)["Reaper"] == 0


@pytest.mark.skipif(not os.environ.get("SC2_TEST_REPLAY"), reason="Local Game 5 replay optional")
def test_planner_matches_replay_frames():
    import sc2reader

    from companion.imports import events

    g = sc2reader.load_replay(os.environ["SC2_TEST_REPLAY"], load_map=False)
    pid = next(p.pid for p in g.players if p.name == "ByuN")
    cues = events(g.events, pid, g.base_build)
    assert [(c.structure, c.at) for c in cues if c.enabled and c.at < 420] == [
        (c.structure, c.at) for c in original().visible if c.structure not in MOVES
    ]
    assert g.release_string == original().version
    raw = [e for e in g.events if 0 < e.frame <= 420 * LOOPS]
    born = Counter(
        (e.unit_type_name, e.frame)
        for e in raw
        if e.name == "UnitBornEvent" and e.control_pid == pid
    )
    for _, k, frames in BIRTHS:
        for f in frames:
            assert born[k.replace(" ", ""), f] > 0
            born[k.replace(" ", ""), f] -= 1
    assert not any(n for (k, _), n in born.items() if k in {v.replace(" ", "") for v in UNITS})
    assert [
        e.frame
        for e in raw
        if e.name == "UnitBornEvent" and e.control_pid == pid and e.unit_type_name == "MULE"
    ] == list(MULES)
    assert [
        e.frame for e in raw if getattr(e, "ability_name", "") == "ScannerSweep" and e.pid == pid
    ] == list(SCANS)
    for k, frames in LOSSES.items():
        assert [
            e.frame
            for e in raw
            if e.name == "UnitDiedEvent"
            and e.unit
            and e.unit.owner
            and e.unit.owner.pid == pid
            and e.unit.name == k
        ] == list(frames)
    for k, e_type in (("swap", "StarportFlying"), ("lift", "FactoryFlying")):
        assert any(
            e.name == "UnitTypeChangeEvent"
            and e.unit_type_name == e_type
            and e.frame / LOOPS == TIMES[k]
            for e in raw
        )


def test_reconstruction_keeps_measured_decisions_separate():
    recorded = recording()
    assert all(not d.available for d in recorded.decisions if d.step)
    recreation = simulate(byun_plan(), recorded)
    assert not recreation.blocked
    assert set(recreation.actions) == set(TIMES)
    for t, tolerance in [(120, 3), (240, 8), (360, 15), (420, 15)]:
        assert (
            max(abs(recreation.actions[k].at - at) for k, at in TIMES.items() if at <= t)
            < tolerance
        )
    assert recreation.actions["d1"].at != TIMES["d1"]
    for t in (275, 360, 420):
        assert +Counter(recreation.at(t).produced) == +Counter(production_at(t))
    assert recreation.at(420).training == {"Marine": 3}
    assert recreation.at(420).lost == {k: len(v) for k, v in LOSSES.items()}
    assert len(recreation.mule_calls) == len(MULES)
    assert len(recreation.scan_calls) == len(SCANS)


@pytest.mark.parametrize(
    "plan",
    [p for _, p in scenarios()] + [early_third()],
    ids=[n for n, _ in scenarios()] + ["control"],
)
def test_edit_invariants(plan):
    previous = plan.model_dump_json()
    a = simulate(plan)
    assert plan.model_dump_json() == previous
    assert not a.blocked
    assert list(a.actions) == [s.uid for s in plan.steps]
    assert a.at(-1) == a.samples[0]
    assert a.at(900) == a.samples[-1]
    assert a.at(420).at == HORIZON
    assert all(s.at < t.at for s, t in zip(a.samples, a.samples[1:]))
    for s in a.samples:
        assert s.minerals >= 0 and s.gas >= 0
        assert s.used <= s.cap <= 200
        assert sum(s.patches) + sum(s.refineries) + s.building + s.travelling == s.produced["SCV"]
        assert s.used == sum(
            (s.produced.get(k, 0) + s.training.get(k, 0)) * v.supply for k, v in UNITS.items()
        )
        assert all(0 <= workers <= 3 for workers in s.refineries)
    for prev, s in zip(a.samples, a.samples[1:]):
        assert s.minerals + s.spent[0] == pytest.approx(
            prev.minerals + prev.spent[0] + prev.income * (s.at - prev.at)
        )
        assert s.gas + s.spent[1] == pytest.approx(
            prev.gas + prev.spent[1] + prev.gas_income * (s.at - prev.at)
        )
    for start in [*a.units, *a.actions.values()]:
        cost = (ACTIONS if start.uid else UNITS)[start.kind]
        assert start.before[0] >= cost.minerals - 1e-6 and start.before[1] >= cost.gas - 1e-6
        assert start.end - start.at == pytest.approx(cost.duration)
    b = variation(plan, a, "Variation")
    assert len(b.visible) == len(plan.steps)
    assert Build.model_validate_json(b.model_dump_json()) == b
    assert layout(b, 6)


def test_affordability_and_plan_identity():
    p = byun_plan()
    a = simulate(p)
    before(p, "cc3", "r2")
    b = simulate(p)
    assert 95 < a.actions["cc2"].at < 105
    assert 105 < a.actions["r2"].at < 115
    assert 135 < a.actions["f1"].at < 150
    assert 185 < a.actions["s1"].at < 205
    assert b.actions["cc3"].at < b.actions["r2"].at < a.actions["cc3"].at
    assert b.at(275).produced["SCV"] > a.at(275).produced["SCV"] > production_at(275)["SCV"]
    assert b.at(275).produced["Marine"] < a.at(275).produced["Marine"]
    assert len(b.at(275).patches) == 3
    assert a.at(420).lost == {}
    assert simulate(byun_plan()) == a


def test_fast_third_uses_factory_reactor_before_late_stim():
    p = byun_plan()
    try_order(p, "1-1-1 → third → 2-1-1")
    forecast = simulate(p)
    starts = forecast.actions
    assert starts["s1"].at < starts["cc3"].at < starts["fr"].at < starts["r2"].at
    assert starts["swap"].end < starts["stim"].at
    assert forecast.at(275).produced["Medivac"] == 2
    assert starts["r5"].at < starts["shield"].at
    assert not forecast.blocked


def test_worker_priority_and_orbital_reservation():
    p = byun_plan()
    before(p, "oc2", "s1")
    a = simulate(p)
    first, second = a.actions["oc1"], a.actions["oc2"]
    trained = [u for u in a.units if u.kind == "SCV"]
    assert trained[0].at == 0 and trained[0].before == (50, 0)
    assert max(u.end for u in trained if u.at < first.at) == first.at
    assert all(u.end <= second.at or u.at >= second.end for u in trained if u.owner == "cc2")
    assert any(second.at <= u.at < second.end and u.owner == MAIN for u in trained)
    assert any(u.at >= second.end and u.owner == "cc2" for u in trained)
    p.queues[MAIN].paused = True
    assert not any(u.owner == MAIN for u in simulate(p).units)


def test_attachments_research_and_finite_queues():
    p = byun_plan()
    a = simulate(p)
    action = a.actions
    assert action["fr"].end <= action["swap"].at
    assert action["s1"].end <= action["swap"].at
    assert action["swap"].end <= action["fl"].at
    assert action["rl"].end <= action["stim"].at
    assert action["stim"].end <= action["shield"].at
    assert action["wp"].end <= action["armor"].at
    assert any(u.owner == "r2" and action["stim"].at < u.at < action["stim"].end for u in a.units)
    assert len([u for u in a.units if u.kind == "Medivac"]) == 4
    assert min(u.at for u in a.units if u.kind == "Medivac") >= action["swap"].end
    tanks = [u for u in a.units if u.kind == "Siege Tank"]
    assert len(tanks) == 2 and tanks[0].at >= action["fl"].end
    assert tanks[-1].end <= action["lift"].at < action["lift"].end <= action["fr2"].at
    first = [u for u in a.units if u.owner == "r1"]
    assert first[0].kind == "Reaper" and first[0].end <= action["rr"].at
    assert first[1].at >= action["rr"].end and first[2].at < first[1].end
    p.queues["r1"].repeat = False
    assert [u.kind for u in simulate(p).units if u.owner == "r1"] == ["Reaper", "Marine"]
    p.queues["r1"].paused = True
    assert not [u for u in simulate(p).units if u.owner == "r1"]


def test_queue_edits_and_restrictions():
    p = byun_plan()
    q = p.queues["r1"]
    q.enqueue("Marine")
    assert q.orders[1].after == "" and q.orders[-1].after == "rr"
    q.loop(0)
    assert q.next_order(999).unit == "Reaper"
    q.loop(2)
    assert q.next_order(999) is None
    q.loop(1)
    q.move(2, 0)
    assert not q.repeat
    q.loop(0)
    q.remove(2)
    assert not q.repeat
    q.enqueue("Medivac")
    with pytest.raises(ValidationError):
        Plan.model_validate(p.model_dump())
    with pytest.raises(ValidationError):
        Plan(steps=[Step(uid="dup", kind=CC), Step(uid="dup", kind=CC)])
    with pytest.raises(ValidationError):
        Plan(scans=[420])


def test_queue_blockers_and_removed_dependencies():
    p = byun_plan()
    p.queues["r1"] = Queue(orders=[Order(unit="Marauder")], repeat=True)
    b = simulate(p)
    assert b.idle["r1"] == "Needs Tech Lab"
    assert not any(u.kind == "Marauder" for u in b.units)
    p.remove("r2")
    a = simulate(p)
    assert "r2" not in p.queues and "rl" in a.blocked
    p = byun_plan()
    p.remove("rr")
    assert not p.queues["r1"].orders[1].after
    p.remove("d1")
    a = simulate(p)
    assert not a.actions and a.blocked["r1"] == "Needs Supply Depot"
    assert a.at(420).used == 15
    p = byun_plan()
    before(p, "g1", "stim")
    assert "Refinery" in simulate(p).blocked["rr"]
    p = byun_plan()
    p.insert(0, Step(kind=CC))
    assert simulate(p).blocked["cc3"] == "Three-base limit"


def test_rates_and_energy():
    assert mineral_income(0) == 0
    assert mineral_income(10) < mineral_income(16) < mineral_income(24) == mineral_income(27)
    assert mineral_income(24) - mineral_income(23) < mineral_income(5) - mineral_income(4)
    p = byun_plan()
    a = simulate(p)
    assert not a.scan_calls
    assert a.mule_calls[0] == a.actions["oc1"].end
    p.scans = [120, 120]
    b = simulate(p)
    assert (
        b.scan_calls[0] == pytest.approx(120)
        and b.scan_calls[1] >= b.actions["oc1"].end + 50 / 0.7875
    )
    assert b.mule_calls[0] > a.mule_calls[0]
    assert b.at(120).scans == 1 and b.at(120).mules == 0
    assert b.at(160).minerals + b.at(160).spent[0] < a.at(160).minerals + a.at(160).spent[0]


def test_save_reopen_only_inputs_and_practice_cues(tmp_path):
    path = tmp_path / "test.sqlite"
    service = Service(path)
    original = service.get(1).model_dump_json()
    p = byun_plan()
    before(p, "cc3", "r2")
    p.queues["r1"].repeat = False
    a = simulate(p)
    b = variation(p, a, "Earlier third")
    key = service.save(b)
    assert service.active == 1 and service.selected == key
    with pytest.raises(ValueError, match="Edit priorities"):
        service.patch(key, {"cues": [Cue(at=3, structure=CC).model_dump()]})
    service.engine.dispose()
    reopened = Service(path)
    assert reopened.get(1).model_dump_json() == original
    assert reopened.get(key) == b
    assert simulate(reopened.get(key).plan) == a
    patched = reopened.patch(key, {"favorite": True})
    assert patched.favorite
    reopened.control("start", key)
    assert reopened.snapshot()["manual"] and reopened.get(key).cutoff == 420
    reopened.engine.dispose()
