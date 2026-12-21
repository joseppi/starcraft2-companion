"""Private tactics are selected by an explicit review of a compatible opening."""

import json

import pytest
import test_group_dispatch

from tools.replay_bots import trial
from tools.replay_bots.field_strategy import compatible, inland_third
from tools.replay_bots.player import HOLD_RAID, group_strategy

plans = test_group_dispatch.plans


def opening(plan, *buildings):
    plan["goals"].extend(
        {"kind": kind, "count": 1, "start": 1100, "end": 1300} for kind in buildings
    )
    return plan


def test_timing_and_pressure_are_not_interchangeable(tmp_path, plans):
    plan = opening(plans[0], "BARRACKS", "BARRACKSTECHLAB", "FACTORY", "STARPORT")
    group = {"1": dict(test_group_dispatch.review(plan), strategy="Timing")}
    assert trial.group_end(plans, 0, 4, 8000, group, None) == 8000
    trial.write_inputs(tmp_path, plans, None, {}, groups=group)
    assert group_strategy(tmp_path / "1", {"stepped": True}, plan) == "Timing"
    assert not compatible(plan, "Pressure")
    assert not compatible(plan, "All-in")
    assert not (tmp_path / "1" / HOLD_RAID).exists()


def test_transfer_only_for_an_inland_third_without_a_planned_landing(plans):
    plan = opening(plans[0], "FACTORY", "BARRACKS", "COMMANDCENTER", "COMMANDCENTER")
    assert inland_third(plan)
    assert compatible(plan, "Pressure")
    plan["goals"][-1]["op"] = "land"
    assert not inland_third(plan)
    assert not compatible(plan, "Pressure")


@pytest.mark.parametrize("passive", [0, 2])
def test_only_the_passive_macro_control_holds_the_hellion_raid(tmp_path, plans, passive):
    plan = opening(plans[0], "HELLION", "HELLION", "HELLION")
    plan["style"] = "Pressure"
    plan["move"] = {"intent": "hellions", "loop": 3100, "group": 2}
    group = {"1": test_group_dispatch.review(plan)}
    trial.group_end(plans, passive, 4, 8000, group, None)
    trial.write_inputs(tmp_path, plans, None, {"passive": passive}, groups=group)
    assert (tmp_path / "1" / HOLD_RAID).exists() == bool(passive)
    assert not (tmp_path / "2" / HOLD_RAID).exists()
    assert json.loads((tmp_path / "1/plan.json").read_bytes()) == plan


def test_key_upgrade_and_raid_variants_require_a_matching_plan(plans):
    plan = opening(plans[1], "GATEWAY", "GATEWAY", "ROBOTICSFACILITY")
    plan["style"] = "Pressure"
    plan["move"] = {"intent": "gateway", "loop": 3560, "group": 2}
    assert compatible(plan, "Timing")
    assert not compatible(plan, "Pressure")
    plan["move"]["intent"] = "blink"
    assert not compatible(plan, "Pressure")
    opening(plan, "BLINKTECH")
    assert compatible(plan, "Pressure")
    assert not compatible(plan, "Timing")
    plan["move"].update(intent="immortal", payload={"kind": "ADEPT", "count": 2})
    assert not compatible(plan, "All-in")
    opening(plan, "IMMORTAL", "WARPPRISM", "ADEPT", "ADEPT")
    assert not compatible(plan, "All-in")
    plan["goals"] = [g for g in plan["goals"] if g["kind"] != "BLINKTECH"]
    assert compatible(plan, "All-in")
