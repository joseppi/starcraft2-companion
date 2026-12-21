"""Private post-opening dispatch controls without SC2 or the optional Ares runtime."""

import json
from collections import Counter
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_zerg_squads
from test_zerg_squads import Tile, orders, unit

from companion.opponents.tickets import digest, encode, key_for
from companion.opponents.tracker import FPS
from tools.replay_bots import reviewed_army, trial, verify
from tools.replay_bots.field_wave import FieldWave
from tools.replay_bots.group_dispatch import GroupDispatch, home_threats
from tools.replay_bots.player import GROUP_TRIAL, group_strategy
from tools.replay_bots.reviewed_army import Saving, allow_expansion, investment, research

squad = test_zerg_squads.squad


@pytest.fixture
def plans():
    return [
        {
            "race": race,
            "against": other,
            "style": "Standard",
            "version": 1,
            "pid": i,
            "cutoff": 6720,
            "replay_sha256": "a" * 64,
            "map_sha256": "b" * 64,
            "goals": [{"kind": kind, "start": 900, "end": 1200, "count": 2}],
        }
        for i, (race, other, kind) in enumerate(
            [("Terran", "Protoss", "MARINE"), ("Protoss", "Terran", "STALKER")], 1
        )
    ]


def review(plan):
    return {"strategy": "Macro", "ticket": key_for(plan), "plan_sha256": digest(encode(plan))}


@pytest.mark.parametrize("seat", [1, 2])
def test_review_binds_only_the_selected_seat_and_preserves_cutoff(plans, tmp_path, seat):
    groups = {str(seat): review(plans[seat - 1])}
    old = trial.trial_end(plans, 3 - seat, 4, 105, None)
    assert trial.group_end(plans, 3 - seat, 4, old, groups, None) == old
    assert trial.group_end(plans, 3 - seat, 4, old, groups, 720) == 16128
    assert trial.group_end(plans, 3 - seat, 4, old, groups, 900) == 20160
    assert trial.group_end(plans, 3 - seat, 4, old, groups, 1200) == 26880
    result = {}
    trial.write_inputs(tmp_path, plans, None, result, groups=groups)
    assert result == {"group_dispatch": groups}
    for i, plan in enumerate(plans, 1):
        root = tmp_path / str(i)
        assert json.loads((root / "plan.json").read_bytes()) == plan
        assert group_strategy(root, {"stepped": True}, plan) == ("Macro" if i == seat else None)
    root = tmp_path / str(seat)
    for session in (
        {"stepped": False},
        {"stepped": True, "continuation": {}},
        {"stepped": True, "paced": True},
    ):
        with pytest.raises(ValueError):
            group_strategy(root, session, plans[seat - 1])
    with pytest.raises(ValueError):
        group_strategy(root, {"stepped": True}, plans[2 - seat])
    for data in ({}, result):
        trial.write(tmp_path / "result.json", data)
        for slot in (1, 2):
            with pytest.raises(ValueError, match="group dispatch"):
                verify.install(tmp_path, slot, tmp_path, tmp_path)
        if not data:
            (root / GROUP_TRIAL).unlink()


@pytest.mark.parametrize(
    "case", ["seat", "passive", "ticket", "digest", "pressure", "proxy", "all_in", "early", "late"]
)
def test_incompatible_dispatch_requests_fail_closed(plans, case):
    plan = plans[0]
    if case == "proxy":
        plan["style"] = "Proxy"
    if case == "all_in":
        plan.update(
            race="Zerg",
            against="Terran",
            style="Timing",
            goals=[
                {"kind": k, "start": i, "count": n}
                for i, (k, n) in enumerate([("DRONE", 5), ("ZERGLING", 24), ("BANELING", 6)], 1)
            ],
        )
    row = review(plan)
    if case == "ticket":
        row["ticket"] = "f" * 64
    if case == "digest":
        plan["goals"][0]["count"] += 1
    if case == "pressure":
        row["strategy"] = "Pressure"
    groups = {"3" if case == "seat" else "1": row}
    with pytest.raises(ValueError):
        trial.group_end(
            plans,
            1 if case == "passive" else 2,
            4,
            9000,
            groups,
            {"early": 100, "late": 1201}.get(case, 720),
        )


@pytest.fixture
def motion(squad):
    motion = squad.motion
    motion.move = None
    motion.cutoff = 6720
    motion.ai.opening = SimpleNamespace(end_reason="complete")
    motion.ai.state.game_loop = 12000
    motion.ai.supply_cap = 200
    motion.ai.supply_left = 10
    motion.last = {}
    motion.fight = Mock()
    return motion


@pytest.mark.parametrize(("kind", "count"), [("MARINE", 60), ("STALKER", 30), ("ZERGLING", 120)])
@pytest.mark.parametrize("strategy", ["Macro", "Pressure"])
def test_late_army_requires_a_gathered_force_without_a_clock_delay(motion, kind, count, strategy):
    gate = GroupDispatch(motion, strategy)
    army = [unit(i, name=kind) for i in range(count)]
    assert not gate.release(12000, army[:-1])
    motion.ai.supply_left = 11
    assert not gate.release(12000, army)
    motion.ai.supply_left = 10
    motion.ai.opening.end_reason = None
    assert not gate.release(12000, army)
    motion.ai.opening.end_reason = "complete"
    assert gate.release(12000, army)
    assert motion.emit.call_args.kwargs["used"] == 190
    assert motion.emit.call_args.kwargs["strategy"] == strategy


def test_standard_respects_timing_and_only_sends_available_fighters(motion):
    motion.move = {"loop": 7812}
    gate = GroupDispatch(motion, "Standard")
    army = [unit(i, name="MARINE") for i in range(17)]
    for u in army:
        u.is_idle = True
    army[12].is_idle = False
    army[13].is_transforming = True
    army[14].buffs = [SimpleNamespace(name="STASIS")]
    motion.ai.unit_tags_received_action = {15}
    army[16].position = Tile((10, 10))
    motion.ai.state.game_loop = 7800
    gate.direct(army)
    assert not motion.fight.called
    assert set(orders(gate.stage, "move")) == {16}
    motion.ai.state.game_loop = 7812
    gate.direct(army)
    motion.fight.assert_called_once_with(army[:12], motion.target)
    assert gate.active == set(range(12))


def test_blocked_rally_never_dispatches_from_the_map_count(motion):
    army = [unit(i, (10, 10), "MARINE") for i in range(90)]
    for u in army:
        u.is_idle = True
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    GroupDispatch(motion, "Macro").direct(army)
    assert not motion.fight.called and not motion.send.called


def idle_army(count, point=(32, 10), name="MARINE"):
    army = [unit(i, point, name) for i in range(count)]
    for fighter in army:
        fighter.is_idle = True
    return army


def test_outside_rally_and_open_route_are_both_required(motion):
    army = idle_army(40, name="STALKER")
    gate = GroupDispatch(motion, "Macro")
    motion.exits = SimpleNamespace(rally=lambda: None)
    gate.direct(army)
    assert not motion.fight.called
    motion.exits.rally = lambda: Tile((55, 10))
    gate.direct(army)
    assert set(orders(gate.stage, "move")) == set(range(40))
    assert not motion.fight.called
    for u in army:
        u.position = Tile((55, 10))
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    gate.direct(army)
    assert not motion.fight.called
    motion.ai.state.game_loop += 100
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: [kw["target"]]
    gate.direct(army)
    motion.fight.assert_called_once_with(army, motion.target)


def test_a_ready_half_army_waits_for_the_other_half(motion):
    army = idle_army(120)
    for u in army[60:]:
        u.position = Tile((11, 10))
    gate = GroupDispatch(motion, "Macro")
    gate.direct(army)
    assert not motion.fight.called
    for u in army[60:]:
        u.position = Tile((32, 10))
    gate.direct(army)
    motion.fight.assert_called_once_with(army, motion.target)


def test_stalled_force_changes_waypoint_without_spamming_idle_units(motion):
    army = idle_army(40, name="STALKER")
    gate = GroupDispatch(motion, "Macro")
    via = Tile((47, 21))
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: [via, kw["target"]]
    gate.direct(army)
    for u in army:
        motion.last[u.tag] = ("attack", motion.target)
    motion.ai.state.game_loop += 12
    gate.direct(army)
    assert motion.fight.call_count == 1
    motion.ai.state.game_loop += 48
    gate.direct(army)
    motion.fight.assert_called_with(army, via)
    motion.ai.enemy_units = [unit(100, (34, 10))]
    motion.ai.state.game_loop += 12
    gate.direct(army)
    motion.fight.assert_called_with(army, motion.target)


def reviewed(motion, strategy, race, *facilities):
    ai = motion.ai
    ai.opening.end_loop = 12000
    ai.state.upgrades = []
    ai.supply_workers = 30
    ai.race = SimpleNamespace(name=race)
    ai.mineral_field = []
    ai.structures = []
    for kind in facilities:
        building = unit(100, (10, 10), kind)
        building.is_ready = True
        building.radius = 1.5
        ai.structures.append(building)
    motion.intent = None
    motion.wave = SimpleNamespace(
        failures=0, active=False, started=None, launch=Mock(), finish=Mock()
    )
    return GroupDispatch(motion, strategy)


@pytest.mark.parametrize("marching", [False, True])
@pytest.mark.parametrize("kind", ["OVERSEER", "OVERSEERSIEGEMODE"])
def test_one_overseer_never_summons_the_late_macro_army(motion, marching, kind):
    gate = reviewed(motion, "Macro", "Terran")
    front, *reserves = idle_army(7, (16, 10))
    if marching:
        gate.active = {front.tag}
        motion.wave.active = True
    reserves[0].is_idle = False
    scout = unit(-1, (15, 10), kind)
    scout.is_flying, scout.can_attack_ground = True, False
    army = [front, *reserves]
    motion.ai.enemy_units = [scout]
    gate.stage.rally = Tile((25, 10))
    gate.next_rally = 13000
    for step in range(4):
        motion.ai.state.game_loop = now = 12000 + 48 * step
        scout.position = Tile((15 + step * 3, 10))
        assert home_threats(motion.ai, gate) == []
        gate.direct(army)
        assert not orders(gate, "attack")
        assert reserves[0].tag not in orders(gate, "move")
        motion.wave.finish.assert_not_called()
        if marching:
            assert gate.active == {front.tag}
            fighters, waypoint = motion.fight.call_args.args
            assert fighters == [front]
            assert waypoint[0] > max(front.position[0], scout.position[0])
    motion.ai.townhalls.append(unit(100, (45, 10), "ORBITALCOMMAND"))
    raider = unit(-2, (46, 10), "ROACH")
    motion.ai.enemy_units.append(raider)
    threats = home_threats(motion.ai, gate)
    assert threats == [raider]
    assert gate.defend(now + 12, army, threats) == army
    if marching:
        motion.wave.finish.assert_called_once_with(now + 12, "defense")


@pytest.mark.parametrize("other", ["pressure", "standard", "early", "raid", "protoss", "combat"])
def test_scout_exception_does_not_weaken_other_defenses(motion, other):
    strategy = other.title() if other in {"pressure", "standard"} else "Macro"
    gate = reviewed(motion, strategy, "Protoss" if other == "protoss" else "Terran")
    if other == "early":
        motion.ai.supply_left = 100
    army = idle_army(12, (18, 10))
    scout = unit(-1, (15, 10), "OVERSEER" if other != "raid" else "MEDIVAC")
    scout.is_flying, scout.can_attack_ground = True, other == "combat"
    motion.ai.enemy_units = [scout]
    assert home_threats(motion.ai, gate) == [scout]
    assert gate.defend(12000, army, [scout]) == army
    motion.send.assert_not_called()


def test_terran_timing_requires_research_and_present_escort(motion):
    gate = reviewed(motion, "Timing", "Terran", "STARPORT", "BARRACKSTECHLAB")
    army = idle_army(22, (20, 10))
    for name in ("SHIELDWALL", "STIMPACK"):
        gate.direct(army)
        assert not gate.active
        motion.ai.state.upgrades.append(SimpleNamespace(name=name))
    gate.direct(army)
    assert not gate.active
    support = unit(55, (20, 10), "MEDIVAC")
    support.is_flying = support.is_idle = True
    support.can_attack_ground = False
    army.append(support)
    gate.direct(army)
    motion.wave.launch.assert_called_once_with(12000, army)
    assert support.tag in gate.active


def test_midfield_pocket_clear_and_reachable(motion):
    gate = reviewed(motion, "Pressure", "Terran")
    motion.ai.mineral_field = [unit(-1, (20, 10))]
    army = idle_army(30, (10, 10))
    gate.direct(army)
    x, y = gate.stage.rally
    assert 10 < x < 26 and abs(y - 10) >= 9
    assert len(orders(gate.stage, "move")) == len(army)
    gate.direct(army)
    assert motion.send.call_count == len(army)
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    motion.ai.state.game_loop += 100
    gate.direct(army)
    assert gate.stage.rally is None
    assert not motion.fight.called


def test_terran_rally_finds_an_open_pocket_next_to_a_crowded_ramp(motion):
    gate = reviewed(motion, "Macro", "Terran")
    # The direct lane, its shoulders and the base footprints are all occupied.
    # A nearby seven-tile clearing is reachable off the mineral line.
    motion.ai.in_pathing_grid = lambda p: 19 <= p[0] <= 25 and 14 <= p[1] <= 20
    army = idle_army(68, (10, 10))
    gate.direct(army)
    assert gate.stage.rally == (22, 17)
    assert len(orders(gate.stage, "move")) == len(army)
    assert not motion.fight.called
    for u in army:
        u.position = gate.stage.rally
    motion.ai.state.game_loop += 100
    gate.direct(army)
    assert len(gate.active) == 68
    motion.fight.assert_called_once_with(army, motion.target)


def test_terran_rally_rejects_an_isolated_pocket_and_a_mineral_line(motion):
    gate = reviewed(motion, "Macro", "Terran")
    motion.ai.in_pathing_grid = lambda p: 19 <= p[0] <= 25 and 14 <= p[1] <= 20
    army = idle_army(68, (10, 10))
    motion.ai.mineral_field = [unit(-1, (22, 21))]
    gate.direct(army)
    assert gate.stage.rally is None
    motion.ai.mineral_field = []
    motion.ai.mediator.find_raw_path.side_effect = lambda **kw: (
        [kw["target"]] if kw["target"][0] < 40 else []
    )
    motion.ai.state.game_loop += 100
    gate.direct(army)
    assert gate.stage.rally is None
    assert not motion.send.called and not motion.fight.called


@pytest.mark.parametrize("reason", ["available", "unsafe", "minerals", "blocked", "macro"])
def test_standard_army_can_use_a_clear_inner_rally_after_the_depot(motion, reason):
    gate = reviewed(motion, "Macro" if reason == "macro" else "Standard", "Terran")
    ai = motion.ai
    ai.mediator.get_own_nat = Tile((40, 10))
    ai.in_pathing_grid = lambda p: 16 <= p[0] <= 22 and 7 <= p[1] <= 13
    if reason == "minerals":
        ai.mineral_field = [unit(-1, (21, 14))]
    elif reason == "unsafe":
        ai.mediator.is_position_safe = lambda **kw: kw["position"] != (22, 13)
    elif reason == "blocked":
        ai.mediator.find_raw_path.side_effect = lambda **kw: []
    army = idle_army(20, (10, 10))
    gate.direct(army)
    assert not motion.fight.called
    if reason == "available":
        assert gate.stage.rally == (19, 10)
        assert len(orders(gate.stage, "move")) == len(army)
        for u in army:
            u.position = gate.stage.rally
        ai.state.game_loop += 12
        gate.direct(army)
        assert gate.active == {u.tag for u in army}
    else:
        assert gate.stage.rally is None
        assert not motion.send.called


def test_in_transit_counts_even_if_idle_half_already_ready(motion):
    gate = reviewed(motion, "Standard", "Protoss", "GATEWAY")
    army = idle_army(20, name="STALKER")
    for u in army[10:]:
        u.is_idle = False
        u.position = Tile((10, 10))
    gate.direct(army)
    assert not gate.active and not motion.send.called
    for u in army[10:]:
        motion.last[u.tag] = ("move", gate.stage.rally)
        u.position = gate.stage.rally
    gate.direct(army)
    assert len(gate.active) == 20
    extra = unit(55, name="STALKER")
    extra.is_idle = True
    motion.ai.state.game_loop += 400
    gate.direct([*army, extra])
    assert extra.tag not in gate.active
    motion.wave.launch.assert_called_once()


def test_protoss_timing_research_then_release_or_bounded_fallback(motion):
    gate = reviewed(motion, "Timing", "Protoss", "CYBERNETICSCORE")
    army = idle_army(10, name="STALKER")
    assert not gate.release(12000, army)
    motion.ai.state.upgrades.append(SimpleNamespace(name="WARPGATERESEARCH"))
    assert gate.release(12012, army)
    motion.ai.state.upgrades.clear()
    gate = GroupDispatch(motion, "Timing")
    assert gate.release(12000 + round(151 * FPS), army)


def test_score_only_the_first_actual_grouped_gateway_release(motion):
    gate = reviewed(motion, "Timing", "Protoss", "CYBERNETICSCORE")
    motion.move = {"intent": "gateway", "loop": 3577}
    army = idle_army(10, name="STALKER")
    assert not gate.release(12000, army, army)
    assert not motion.emit.called
    motion.ai.state.upgrades.append(SimpleNamespace(name="WARPGATERESEARCH"))
    assert gate.release(12012, army, army)
    assert gate.release(12500, army, army)
    waves = [call for call in motion.emit.call_args_list if call.args == ("wave",)]
    assert len(waves) == 1
    assert waves[0].kwargs == {"intent": "gateway", "tags": sorted(u.tag for u in army)}


def test_timing_lost_lab_and_small_group_fallback(motion):
    gate = reviewed(motion, "Timing", "Terran")
    assert not gate.release(12000, idle_army(25))
    assert gate.release(12000 + round(52 * FPS), idle_army(25))
    report = motion.emit.call_args.kwargs
    assert report["missing_research"] == ["SHIELDWALL", "STIMPACK"]
    assert report["composition"] == {"MARINE": 25}


def test_slow_stragglers_release_exactly_two_thirds_after_wait(motion):
    gate = reviewed(motion, "Standard", "Protoss", "GATEWAY")
    field = idle_army(15, name="STALKER")
    troops = field[:10]
    assert not gate.release(12000, troops, field)
    elapsed = 12000 + round(30 * FPS)
    assert not gate.release(elapsed - 1, troops, field)
    assert not gate.release(elapsed, troops[:-1], field)
    assert gate.release(elapsed, troops, field)
    assert motion.emit.call_args.kwargs["available_power"] == 30


def test_late_army_timeout_calls_owner_without_launching_a_small_raid(motion):
    gate = reviewed(motion, "Pressure", "Protoss")
    army = idle_army(30, name="STALKER")
    motion.ai.enemy_start_locations = [motion.target]
    motion.wave = FieldWave(motion.ai, motion.emit)
    motion.wave.launch = Mock(wraps=motion.wave.launch)
    motion.wave.finish = Mock(wraps=motion.wave.finish)
    gate.direct(army)
    assert motion.wave.started == 12000
    motion.ai.state.game_loop += round(106 * FPS)
    gate.direct(army)
    motion.wave.finish.assert_called_once_with(motion.ai.state.game_loop, "timeout")
    assert not motion.wave.active
    motion.ai.state.game_loop += round(20 * FPS)
    gate.direct(army[:10])
    assert not gate.active
    motion.wave.launch.assert_called_once()


def test_pressure_defensive_recall_needs_another_full_army(motion):
    gate = reviewed(motion, "Pressure", "Protoss")
    army = idle_army(30, name="STALKER")
    motion.ai.supply_left = 80
    motion.ai.state.upgrades.append(SimpleNamespace(name="BLINKTECH"))
    gate.direct(army)
    assert not gate.active and not motion.fight.called
    motion.ai.supply_left = 10
    gate.direct(army)
    motion.wave.active = True
    gate.defend(12012, army, [unit(-1, (15, 10), "MARINE")])
    motion.wave.finish.assert_called_once_with(12012, "defense")
    motion.wave.active = False
    motion.ai.state.game_loop += 400
    gate.direct(army[:13])
    assert not gate.active
    motion.ai.state.game_loop += round(180 * FPS)
    gate.direct(army[:13])
    assert not gate.active
    gate.direct(army)
    assert len(gate.active) == 30


@pytest.mark.parametrize("strategy", ["Standard", "Timing", "Macro"])
def test_local_marines_keep_an_army_from_turning_for_a_single_stalker(motion, strategy):
    gate = reviewed(motion, strategy, "Terran")
    front = idle_army(20, (105, 10))
    guards = [unit(50 + i, (22, 10), "MARINE") for i in range(4)]
    threats = [unit(-1, (15, 10), "STALKER")]
    motion.ai.enemy_units = threats
    gate.active = {u.tag for u in front}
    motion.wave.started, motion.wave.active = 11988, True
    assert gate.defend(12000, front + guards, threats) == guards
    assert gate.active == {u.tag for u in front}
    motion.fight.assert_called_once_with(front, motion.target)
    motion.wave.finish.assert_not_called()
    # The next observation can still require the army at home.
    assert gate.defend(12012, front + guards[:3], threats) == front + guards[:3]
    assert not gate.active
    motion.wave.finish.assert_called_once_with(12012, "defense")


@pytest.mark.parametrize(
    "reason",
    ["disabled", "busy", "wounded", "far", "tank", "air", "split", "base", "larger", "pressure"],
)
def test_inadequate_local_defense_still_recalls_the_army(motion, reason):
    gate = reviewed(motion, "Pressure" if reason == "pressure" else "Standard", "Terran")
    front = idle_army(12, (100, 10))
    guards = [unit(50 + i, (20, 10), "MARINE") for i in range(4)]
    threats = [unit(-1, (15, 10), "MARINE"), unit(-2, (16, 10), "MARINE")]
    if reason == "disabled":
        guards[0].is_transforming = True
    elif reason == "busy":
        motion.ai.unit_tags_received_action.add(guards[0].tag)
    elif reason == "wounded":
        guards[0].health_percentage = 0.3
    elif reason == "far":
        guards[0].position = Tile((46, 10))
    elif reason == "tank":
        threats = [unit(-1, (15, 10), "SIEGETANKSIEGED")]
    elif reason == "air":
        threats = [unit(-1, (15, 10), "MEDIVAC")]
        threats[0].is_flying = True
    elif reason == "split":
        threats[1].position = Tile((4, 10))
    elif reason == "base":
        motion.ai.townhalls[0].health_percentage = 0.3
    elif reason == "larger":
        threats.append(unit(-3, (16, 10), "MARINE"))
    gate.active = {u.tag for u in front}
    motion.wave.active, motion.wave.started = True, 11950
    assert gate.defend(12000, front + guards, threats) == front + guards
    assert not gate.active
    motion.wave.finish.assert_called_once_with(12000, "defense")
    motion.fight.assert_not_called()


@pytest.mark.parametrize("reverse", [False, True])
def test_either_threat_can_reach_a_damaged_natural(motion, reverse):
    gate = reviewed(motion, "Standard", "Terran")
    natural = unit(-20, (36, 10), "COMMANDCENTER")
    natural.health_percentage = 0.25
    motion.ai.townhalls.append(natural)
    threats = [unit(-2, (17, 10), "MARINE"), unit(-3, (24, 10), "MARINE")]
    if reverse:
        threats.reverse()
    guards = [unit(50 + i, (22, 10), "MARINE") for i in range(4)]
    assert not gate.local_defenders(guards, threats)
    natural.health_percentage = 1
    assert gate.local_defenders(guards, threats) == guards


def test_zerg_owner_keeps_its_own_wave_telemetry(motion):
    motion.zerg = True
    motion.wave = Mock()
    army = idle_army(120, name="ZERGLING")
    gate = GroupDispatch(motion, "Macro")
    assert gate.release(12000, army, army)
    motion.wave.launch.assert_not_called()


def test_prism_support_move_excludes_passengers_and_uses_a_real_escort(motion):
    cargo = [unit(10 + i, (30, 20), "ADEPT") for i in range(2)]
    observer = unit(30, (30, 20), "OBSERVER")
    prism = unit(31, (29, 22), "WARPPRISM")
    first = unit(32, (12, 12), "IMMORTAL")
    first.is_idle = True
    motion.squad = lambda: [prism, *cargo]
    motion.exits = Mock()
    escorts = [unit(i, (28, 12 + i), "STALKER") for i in range(3)]
    motion.send.return_value = True
    party = [first, observer, prism, *cargo]
    assert not reviewed_army.stage_immortal(motion, party)
    motion.send.assert_not_called()
    assert reviewed_army.stage_immortal(motion, party + escorts)
    motion.send.assert_called_once_with(first, "move", escorts[1].position)


@pytest.mark.parametrize(
    "reason", ["missing", "moving", "issued", "unsafe", "blocked", "unreachable", "near", "far"]
)
def test_prism_staging_requires_an_idle_immortal_and_a_safe_exit(motion, reason):
    first = unit(32, (12, 12), "IMMORTAL")
    first.is_idle = reason != "moving"
    motion.squad = lambda: [unit(10, name="WARPPRISM")]
    motion.exits = Mock()
    motion.exits.reachable.return_value = reason != "unreachable"
    if reason == "issued":
        motion.ai.unit_tags_received_action.add(first.tag)
    if reason == "blocked":
        motion.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    if reason == "unsafe":
        motion.ai.mediator.is_position_safe = lambda **kw: kw["position"] != (20, 12)
        motion.ai.mediator.find_raw_path.side_effect = lambda **kw: [(20, 12), kw["target"]]
    rally = {"near": (14, 12), "far": (85, 10)}.get(reason, (28, 12))
    team = [unit(i, rally, "STALKER") for i in range(4)]
    if reason != "missing":
        team.append(first)
    assert not reviewed_army.stage_immortal(motion, team)
    motion.send.assert_not_called()


def test_macro_bio_uses_only_the_replay_facilities_without_holding_dispatch(motion):
    plan = {
        "race": "Terran",
        "against": "Zerg",
        "goals": [{"kind": "MARINE"}, {"kind": "BARRACKSTECHLAB"}],
    }
    upgrades = reviewed_army.bio_research(plan)
    assert upgrades == ("STIMPACK", "SHIELDWALL")
    plan["goals"].append({"kind": "ENGINEERINGBAY"})
    assert reviewed_army.bio_research(plan) == (
        "STIMPACK",
        "TERRANINFANTRYWEAPONSLEVEL1",
        "TERRANINFANTRYARMORSLEVEL1",
        "SHIELDWALL",
    )
    for change in (
        {"against": "Terran"},
        {"race": "Protoss"},
        {"goals": [{"kind": "MARINE"}]},
        {"goals": [{"kind": "BARRACKSTECHLAB"}]},
    ):
        assert not reviewed_army.bio_research(plan | change)
    assert not GroupDispatch(motion, "Macro").missing_research()


def test_investment_targets_and_bounded_savings(motion):
    assert investment(True, Counter(MARINE=15)) == ("MEDIVAC", "STARPORT", 2)
    assert investment(True, Counter(MARINE=15, MEDIVAC=2))[-1] == 0
    assert investment(False, Counter(STALKER=10, IMMORTAL=1)) == ("IMMORTAL", "ROBOTICSFACILITY", 2)
    assert research(True, "Timing") == ("SHIELDWALL", "STIMPACK")
    assert research(False, "Timing") == ("WARPGATERESEARCH",)
    assert not research(True, "Macro")
    gate = reviewed(motion, "Timing", "Terran")
    assert not allow_expansion(gate, 0)
    assert allow_expansion(gate, 151 * FPS)
    gate.launched = True
    assert allow_expansion(gate, 0)
    assert allow_expansion(GroupDispatch(motion, "Pressure"), 0)
    reserve = Saving()
    assert reserve.hold(0, True)
    assert not reserve.hold(9 * FPS, True)
    assert not reserve.hold(10 * FPS, False)


def defended_expansion(motion, strategy="Standard", count=15):
    gate = reviewed(motion, strategy, "Terran")
    base = unit(-2, (50, 20), "COMMANDCENTER")
    base.is_ready = True
    base.radius = 2.5
    motion.ai.townhalls.append(base)
    motion.ai.structures.append(base)
    army = idle_army(count, (50, 10))
    raid = [unit(-3, (49, 12), "SIEGETANK")]
    assert gate.defend(11988, army, raid) == army
    return gate, base, army


def test_standard_departs_once_after_defense_without_moving_the_rally(motion):
    gate, _, army = defended_expansion(motion)
    gate.stage.rally = Tile((20, 10))
    army[-1].is_idle = False
    army[-2].health_percentage = 0.49
    motion.ai.unit_tags_received_action.add(army[-3].tag)
    gate.direct(army)
    motion.fight.assert_called_once_with(army[:12], motion.target)
    assert gate.stage.rally == (20, 10)
    assert gate.defended is None
    motion.send.assert_not_called()


@pytest.mark.parametrize(
    "reason",
    [
        "damaged",
        "lost",
        "lifted",
        "expired",
        "busy",
        "cooldown",
        "unsafe",
        "path",
        "minerals",
        "cutoff",
        "incomplete",
        "split",
        "enemy_side",
        "retry",
        "unfinished_at_raid",
    ],
)
def test_expansion_never_waives_the_release_checks(motion, reason):
    gate, base, army = defended_expansion(motion)
    if reason == "damaged":
        base.health_percentage = 0.49
    elif reason == "lost":
        motion.ai.townhalls.remove(base)
    elif reason == "lifted":
        base.is_flying = True
    elif reason == "expired":
        motion.ai.state.game_loop = 11988 + round(6 * FPS) + 1
    elif reason == "busy":
        for u in army[:4]:
            u.is_idle = False
    elif reason == "cooldown":
        gate.next_batch = 12001
    elif reason == "unsafe":
        gate.stage.safe = lambda p: p[0] < 40
    elif reason == "path":
        gate.path_to_front = lambda p: False
    elif reason == "minerals":
        motion.ai.mineral_field = [unit(-4, (x, y)) for x in (45, 55) for y in (5, 15)]
    elif reason == "cutoff":
        motion.cutoff = 12001
    elif reason == "incomplete":
        motion.ai.opening.end_reason = None
    elif reason == "split":
        army.append(unit(100, (10, 10), "MARINE"))
        for u in army[:3]:
            u.position = Tile((10, 10))
    elif reason == "enemy_side":
        motion.target = Tile((60, 10))
    elif reason == "retry":
        gate.retry_at = 12001
    else:
        base.is_ready = False
        gate.defend(11999, army, [unit(-5, (50, 10), "MARINE")])
        base.is_ready = True
    gate.direct(army)
    assert not gate.active
    motion.wave.launch.assert_not_called()
    if reason == "busy":
        assert not set(orders(gate.stage, "move")) & set(range(4))


@pytest.mark.parametrize("strategy", ["Macro", "Timing", "Pressure"])
def test_other_terran_strategies_keep_their_home_rally(motion, strategy):
    gate, _, army = defended_expansion(motion, strategy, 60)
    gate.direct(army)
    assert not gate.active and gate.defended is None
    assert len(orders(gate.stage, "move")) == 60


@pytest.mark.parametrize("reason", ["busy", "assembly", "path", "unavailable"])
def test_macro_wait_diagnostic_is_bounded_and_defense_keeps_priority(motion, reason):
    gate, _, army = defended_expansion(motion, "Macro", 60)
    raid = [unit(-3, (49, 12), "OVERSEER")]
    raid[0].is_flying = True
    assert gate.defend(12000, army, raid) == army
    assert motion.emit.call_count == 1
    assert motion.emit.call_args.kwargs["reason"] == "defense"
    motion.ai.state.game_loop += round(5 * FPS)
    gate.stage.rally = Tile((20, 10))
    gate.next_rally = 13000
    if reason == "busy":
        for u in army:
            u.is_idle = False
    elif reason == "path":
        for u in army:
            u.position = gate.stage.rally
        gate.path_to_front = lambda p: False
    elif reason == "unavailable":
        motion.ai.unit_tags_received_action.update(u.tag for u in army)
    gate.direct(army)
    gate.direct(army)
    waits = [call.kwargs for call in motion.emit.call_args_list if call.args == ("group_wait",)]
    assert [event["reason"] for event in waits] == ["defense", reason]
    assert not gate.active


def test_only_idle_defenders_can_leave_as_orders_finish(motion):
    gate, _, army = defended_expansion(motion)
    for fighter in army:
        fighter.is_idle = False
    gate.direct(army)
    motion.send.assert_not_called()
    assert not gate.active
    motion.ai.state.game_loop += 12
    for fighter in army[:12]:
        fighter.is_idle = True
    gate.direct(army)
    motion.fight.assert_called_once_with(army[:12], motion.target)


def test_recall_outlasts_a_single_raid_and_needs_recent_defense(motion):
    gate, _, army = defended_expansion(motion)
    gate.active = {u.tag for u in army}
    motion.wave.started, motion.wave.active = 11900, True
    assert gate.defend(12000, army, [unit(-4, (49, 12), "SIEGETANK")]) == army
    motion.wave.finish.assert_called_once_with(12000, "defense")
    motion.wave.active = False
    motion.ai.state.game_loop = gate.next_batch
    gate.direct(army)
    assert not gate.active
    assert len(orders(gate.stage, "move")) == len(army)


def test_pocket_route_does_not_replace_the_final_group_path(motion):
    gate, _, army = defended_expansion(motion)
    gate.path_to_front = Mock(side_effect=[True, False])
    gate.stage.rally = Tile((20, 10))
    gate.next_rally = 13000
    gate.direct(army)
    assert not gate.active
    assert gate.retry_at == 12000 + round(3 * FPS)
    assert gate.assembling is None
    motion.wave.launch.assert_not_called()


@pytest.mark.parametrize(
    ("near", "far", "wall", "sent"),
    [
        (7, 5, False, 12),
        (7, 5, True, 0),
        (12, 4, True, 0),
        (12, 3, True, 12),
        (60, 15, True, 60),
    ],
)
def test_defended_pickup_requires_connected_power_and_counts_all_reserves(
    motion, near, far, wall, sent
):
    gate, _, army = defended_expansion(motion, count=near + far)
    for i, u in enumerate(army):
        u.position = Tile((54 if i < near else 47, 8 + i % 5))
    ai = motion.ai
    ai.in_pathing_grid = Mock(side_effect=lambda p: not wall or p[0] != 50)
    ai.mediator.find_raw_path.side_effect = lambda start, target, **kw: (
        [target] if not wall or (start[0] > 50) == (target[0] > 50) else []
    )
    # Isolate the pocket from normal return-to-rally orders.
    gate.terran_rally = Mock(return_value=None)
    gate.direct(army)
    assert gate.active == {u.tag for u in army[:sent]}
    assert ai.in_pathing_grid.call_count <= 9 + 17 * 17
    assert ai.mediator.find_raw_path.call_count <= 2
    if sent:
        motion.fight.assert_called_once_with(army[:sent], motion.target)
        event = next(c.kwargs for c in motion.emit.call_args_list if c.args == ("group_dispatch",))
        assert (event["power"], event["available_power"]) == (sent, near + far)
    else:
        motion.fight.assert_not_called()
        motion.wave.launch.assert_not_called()


def test_defended_pickup_cannot_cut_corners_or_use_air_to_meet_ground_minimum(motion):
    gate, _, army = defended_expansion(motion, count=13)
    army[-1].is_flying = True
    army[-2].position = Tile((55.9, 15.9))
    motion.ai.in_pathing_grid = lambda p: p not in {(54, 15), (56, 15), (55, 14), (55, 16)}
    gate.direct(army)
    assert not gate.active
    motion.wave.launch.assert_not_called()


@pytest.mark.parametrize("race", ["Terran", "Protoss"])
def test_active_groups_ignore_passive_contacts_but_keep_real_raids(motion, race):
    gate = reviewed(motion, "Macro", race)
    gate.active = {1, 2, 3}
    army = [
        unit(i, (14, 10), k)
        for i, k in enumerate(
            (
                "OBSERVER",
                "OBSERVERSIEGEMODE",
                "OVERLORD",
                "OVERSEER",
                "OVERLORDTRANSPORT",
                "WARPPRISM",
                "BANSHEE",
                "ZEALOT",
            )
        )
    ]
    for u in army:
        u.is_flying = True
        u.can_attack_ground = False
    army[-2].can_attack_ground = True
    army[-2].can_be_attacked = False
    army[-1].is_hallucination = True
    motion.ai.enemy_units = army
    assert home_threats(motion.ai, gate) == army[4:7]


def test_a_screen_of_reserves_can_intercept_three_lings_without_recalling(motion):
    gate = reviewed(motion, "Macro", "Terran")
    front = idle_army(73, (105, 10))
    guards = [unit(i + 100, (20, 10), "MARINE") for i in range(6)]
    raid = [unit(-1 - i, (14, 10)) for i in range(3)]
    gate.active = {u.tag for u in front}
    motion.wave.started, motion.wave.active = 11988, True
    assert gate.defend(12000, front + guards, raid) == guards
    assert gate.active == {u.tag for u in front}
    motion.wave.finish.assert_not_called()
    assert gate.defend(12012, front + guards[:2], raid) == front + guards[:2]
    motion.wave.finish.assert_called_once_with(12012, "defense")


@pytest.mark.parametrize("race", ["Terran", "Protoss"])
@pytest.mark.parametrize("hazard", ["occupant", "blocked", "unsafe"])
def test_a_moving_rendezvous_rechecks_its_route_and_screen(motion, race, hazard):
    gate = reviewed(motion, "Macro", race)
    forward = Tile((105, 10))
    troops = idle_army(15, forward)
    gate.active = {u.tag for u in troops}
    gate.stage.rally = Tile((30, 10))
    assert gate.meet_reinforcements(forward, troops, [])
    initial = gate.meeting
    motion.send.reset_mock()
    motion.last = {u.tag: ("move", initial) for u in troops}
    visible = []
    if hazard == "blocked":
        gate.stage.path = lambda *_: []
    elif hazard == "unsafe":
        gate.stage.safe = lambda *_: False
    else:
        visible = [unit(999, initial, "SIEGETANKSIEGED")]
        visible[0].ground_range = 13
    assert not gate.meet_reinforcements(forward, troops, visible)
    assert not orders(gate, "move")
    assert set(orders(gate, "stop")) == gate.active


def test_a_blocked_meeting_can_be_replaced_without_recalling(motion):
    gate = reviewed(motion, "Macro", "Terran")
    forward = Tile((105, 10))
    troops = idle_army(15, forward)
    gate.active = {u.tag for u in troops}
    gate.meeting = Tile((95, 10))
    gate.stage.path = lambda start, end: [] if end[0] == 95 else [end]
    assert gate.meet_reinforcements(forward, troops, [])
    assert gate.meeting == Tile((91, 10))
    assert set(orders(gate, "move").values()) == {gate.meeting}


@pytest.mark.parametrize("interrupt", ["none", "order", "recall", "death", "end", "support"])
def test_deployed_tank_rejoins_its_own_wave_without_releasing_home_guards(motion, interrupt):
    gate = reviewed(motion, "Macro", "Terran")
    front = idle_army(16, (99, 10))
    tank = unit(90, (92, 10), "SIEGETANK")
    tank.is_idle = True
    parked = unit(91, (12, 10), "SIEGETANKSIEGED")
    deployed = unit(tank.tag, tank.position, "SIEGETANKSIEGED")
    motion.ai.unit_tag_dict = {tank.tag: deployed, parked.tag: parked}
    gate.active = {u.tag for u in front + [tank]}
    gate.launched = True
    motion.wave.started, motion.wave.active = 11988, True
    gate.direct(front)
    motion.fight.assert_called_once_with(front, motion.target)
    assert parked.tag not in gate.active
    if interrupt == "recall":
        gate.recall(12001, "withdraw")
    if interrupt == "end":
        motion.wave.active = False
    if interrupt in {"death", "support"}:
        motion.ai.unit_tag_dict.pop(tank.tag)
        if interrupt == "support":
            motion.ai.unit_tag_dict[tank.tag] = unit(90, (92, 10), "MEDIVAC")
    motion.ai.state.game_loop += 12
    gate.direct(front)
    if interrupt not in ("none", "order"):
        assert tank.tag not in gate.active
        return
    motion.ai.unit_tag_dict[tank.tag] = tank
    if interrupt == "order":
        motion.ai.unit_tags_received_action = {tank.tag}
        motion.ai.state.game_loop += 12
        gate.direct(front + [tank])
        assert tank not in motion.fight.call_args.args[0]
        motion.ai.unit_tags_received_action.clear()
    motion.fight.reset_mock()
    motion.ai.state.game_loop += 12
    gate.direct(front + [tank])
    motion.fight.assert_called_once_with(front + [tank], motion.target)
    assert tank.tag not in orders(gate.stage, "move")
