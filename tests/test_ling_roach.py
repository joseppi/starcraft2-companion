"""Pressure retains the saved production and keeps Queens on defense."""

from collections import Counter
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest
import test_group_dispatch

from tools.replay_bots import trial
from tools.replay_bots.continuity import choose_larva
from tools.replay_bots.ling_roach import (
    army_options,
    defensive_request,
    eligible,
    keep_queens_home,
)
from tools.replay_bots.player import group_strategy

plans = test_group_dispatch.plans


@pytest.fixture
def opening(plans):
    plan = plans[0]
    counts = {"HATCHERY": 2, "SPAWNINGPOOL": 1, "ROACHWARREN": 1, "QUEEN": 6, "ZERGLING": 14}
    goals = [{"kind": k, "count": n, "start": 900, "end": 1200} for k, n in counts.items()]
    plan.update(race="Zerg", goals=goals)
    return plan


def test_pressure_is_explicit_and_bound_to_the_reviewed_plan(tmp_path, plans, opening):
    session = {"stepped": True}
    assert group_strategy(tmp_path / "1", session, opening) is None
    groups = {"1": dict(test_group_dispatch.review(opening), strategy="Pressure")}
    assert trial.group_end(plans, 2, 4, 0, groups, 720) == 16128
    result = {}
    trial.write_inputs(tmp_path, plans, None, result, groups=groups)
    assert result["opening_only"] == [1]
    assert result["group_dispatch"]["1"]["strategy"] == "Pressure"
    assert group_strategy(tmp_path / "1", session, opening) == "Pressure"
    opening["goals"][0]["count"] += 1
    with pytest.raises(ValueError):
        trial.group_end(plans, 2, 4, 0, groups, 720)
    with pytest.raises(ValueError):
        group_strategy(tmp_path / "1", session, opening)


@pytest.mark.parametrize("change", [{"style": "Timing"}, {"move": {"loop": 1}}, {"race": "Terran"}])
def test_does_not_replace_another_wave(opening, change):
    assert not eligible(opening | change)
    opening["goals"][2]["kind"] = "BANELINGNEST"
    assert not eligible(opening)


def test_queen_guard_is_local_to_reviewed_zerg_waves():
    for strategy in ("Macro", "Standard", "Pressure"):
        assert keep_queens_home(Record(zerg=True, groups=Record(strategy=strategy)))
    assert keep_queens_home(Record(committed_swarm=object()))
    assert not keep_queens_home(Record(zerg=True, groups=None, pressure=object()))
    assert not keep_queens_home(Record(zerg=False, groups=object()))
    assert not keep_queens_home(None)


def test_queen_aggression_switches_at_handoff_only():
    original = Mock(return_value=True)
    requests = {"aggressive": original, "other": original}
    ai = Record(
        opening=Record(end_reason=None), combat_manager=Record(queen_bot_requests_dict=requests)
    )
    defensive_request(ai, "aggressive")
    assert requests["aggressive"]({})
    ai.opening.end_reason = "complete"
    assert not requests["aggressive"]({})
    original.assert_called_once_with({})
    assert requests["other"]({})


def test_opening_only_does_not_send_queens_before_handoff():
    original = Mock(return_value=True)
    requests = {"aggressive": original}
    ai = Record(
        opening=Record(end_reason=None), combat_manager=Record(queen_bot_requests_dict=requests)
    )
    defensive_request(ai, "aggressive", opening_only=True)
    assert not requests["aggressive"]({})
    ai.opening.end_reason = "complete"
    assert not requests["aggressive"]({})
    original.assert_not_called()


def test_warren_must_be_ready_and_short_gas_leaves_lings():
    counts = Counter(ZERGLING=14)
    pool = {"SPAWNINGPOOL"}
    assert not army_options({"ROACHWARREN"}, counts)
    assert army_options(pool, counts) == ["ZERGLING"]
    ready = pool | {"ROACHWARREN"}
    options = army_options(ready, counts)
    prices = {"ROACH": Record(minerals=75, vespene=25), "ZERGLING": Record(minerals=50, vespene=0)}
    supply = {"ROACH": 2, "ZERGLING": 1}
    assert choose_larva(options, prices.get, supply, 75, 25, 2) == "ROACH"
    assert choose_larva(options, prices.get, supply, 75, 24, 2) == "ZERGLING"
    assert army_options(ready, Counter(ZERGLING=14, ROACH=5)) == ["ZERGLING"]
