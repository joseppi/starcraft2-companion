"""Cohesion and ownership checks without the optional Ares runtime."""

from math import dist
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from companion.opponents.tracker import FPS
from tools.replay_bots.pressure import Pressure, choose
from tools.replay_bots.zerg_squads import (
    GroundSquad,
    assemble,
    follow_up,
    morph_parents,
)


class Tile(tuple):
    def towards(self, point, gap):
        scale = gap / max(1, dist(self, point))
        return Tile(a + (b - a) * scale for a, b in zip(self, point, strict=True))


def unit(tag, point=(32, 10), name="ZERGLING"):
    return Record(
        tag=tag,
        position=Tile(point),
        type_id=Record(name=name),
        health_percentage=1.0,
        is_visible=True,
        is_memory=False,
        can_be_attacked=True,
        is_hallucination=False,
        is_structure=False,
        is_flying=False,
        is_transforming=False,
        is_idle=False,
        buffs=[],
    )


def lings(n, point=(32, 10), start=0):
    return [unit(i, point) for i in range(start, start + n)]


@pytest.fixture
def squad():
    home = Tile((10, 10))
    ai = Record(
        state=Record(game_loop=100, dead_units=set()),
        townhalls=[unit(-1, home, "HATCHERY")],
        start_location=home,
        in_map_bounds=lambda p: True,
        in_pathing_grid=lambda p: True,
        is_visible=lambda p: False,
        unit_tags_received_action=set(),
        mediator=Record(
            get_own_nat=Tile((26, 10)),
            get_ground_grid=None,
            is_position_safe=lambda **kw: True,
            find_raw_path=Mock(side_effect=lambda **kw: [kw["target"]]),
        ),
        combat=Record(stopped=True, wave=None, outmatched=lambda group, threats: False),
        replay_production=Record(reserved_tags=set()),
        enemy_units=[],
        enemy_structures=[],
        event=Mock(),
    )
    motion = Record(
        ai=ai,
        home=home,
        target=Tile((135, 10)),
        adaptive=None,
        picked=set(),
        gathering=set(),
        emit=ai.event,
        send=Mock(),
    )
    return GroundSquad(motion)


def orders(squad, action):
    return {
        u.tag: target
        for (u, order, target), _ in squad.motion.send.call_args_list
        if order == action
    }


def launched(squad, units):
    ready = squad.stage(100, units, [])
    assert ready == units
    squad.launch(100, ready, "test")
    return squad.motion.target


@pytest.mark.parametrize("present", [0, 12, 19, 20, 24])
def test_only_the_cohort_physically_together_can_leave(squad, present):
    fronts = lings(present)
    remote = lings(24 - present, (90, 85), start=present)
    ready = squad.stage(100, fronts + remote, [])
    assert set(orders(squad, "move")) == {u.tag for u in remote}
    assert assemble(ready, follow_up(56, 4)) == (fronts if present >= 20 else [])
    assert not orders(squad, "attack")


def test_distant_survivors_do_not_qualify_newborns_for_reinforcement(squad):
    remote = lings(20, (120, 10))
    home = lings(2, start=20)
    assert not assemble(squad.stage(100, remote + home, []), follow_up(55, 3))
    squad.launch(105, home, "test")
    assert not squad.stage(120, lings(24, start=50), [])
    assert squad.tags == {20, 21}


def test_preserve_small_opening_and_morph_members_even_when_they_arrive_last():
    group = lings(18)
    assert not assemble(group[:5], 6, opening=True)
    assert not assemble(group, 6, opening=True, needs_banes=True)
    group[-1].type_id.name = "BANELING"
    chosen = assemble(group, 6, opening=True, needs_banes=True)
    assert len(chosen) == 6 and group[-1] in chosen
    assert not assemble(group[:6], 18, opening=True)
    assert len(assemble(group[:8], follow_up(19, 1))) == 8
    assert not assemble(group[:12], follow_up(30, 2))
    assert len(assemble(group, follow_up(30, 2))) == 18


def test_spare_lings_cover_only_the_deficit_before_the_next_egg(squad):
    jobs = [
        Record(done=None, kind="BANELING", actor=3),
        Record(done=None, kind="BANELING", actor=None, goal=Record(start=100)),
        Record(done=None, kind="ZERGLING", goal=Record(end=101, count=2)),
        Record(done=None, kind="BANELING", actor=None, goal=Record(start=102)),
        Record(done=None, kind="BANELING", actor=None, goal=Record(start=103)),
    ]
    assert morph_parents(jobs, lings(6), squad.motion.home) == {0, 3}


def test_recheck_unsafe_unreachable_and_reopened_rallies(squad):
    troops = lings(24, (5, 5))
    squad.ai.in_pathing_grid = lambda p: p != (32, 10)
    squad.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    assert not squad.stage(100, troops, [])
    assert squad.rally is None and not squad.motion.send.called
    squad.ai.mediator.find_raw_path.side_effect = lambda **kw: [kw["target"]]
    squad.ai.mediator.is_position_safe = lambda **kw: kw["position"] != (20, 10)
    squad.stage(200, troops, [])
    assert squad.rally == (16, 10)
    assert set(orders(squad, "move").values()) == {(16, 10)}
    squad.ai.in_pathing_grid = lambda p: p != (16, 10)
    squad.stage(212, troops, [])
    assert squad.rally == (32, 10)


def test_local_defenders_engage_while_distant_pairs_form_a_second_group(squad):
    locals_ = lings(2, (10, 10))
    remote = lings(6, (85, 10), start=2)
    threat = [unit(-2, (14, 10), "MARINE")]
    assert not squad.stage(100, locals_ + remote, threat)
    assert set(orders(squad, "attack")) == {0, 1}
    assert set(orders(squad, "move")) == set(range(2, 8))
    for u in remote[:2]:
        u.position = squad.rally
    squad.motion.send.reset_mock()
    squad.stage(112, locals_ + remote, threat)
    assert set(orders(squad, "attack")) == {0, 1}
    for u in remote[2:]:
        u.position = squad.rally
    party = locals_ + remote
    squad.stage(124, party, threat)
    assert set(orders(squad, "attack")) == set(range(8))
    squad.motion.send.reset_mock()
    squad.stage(136, party, [])
    assert not orders(squad, "attack")
    assert set(orders(squad, "move")) == set(range(8))


def test_emergency_uses_nearest_reserve_and_does_not_send_every_hatch(squad):
    troops = lings(6, (35, 10)) + lings(6, (85, 10), start=6)
    squad.ai.townhalls[0].health_percentage = 0.3
    squad.stage(100, troops, [unit(-2, (10, 15), "MARINE")])
    assert set(orders(squad, "attack")) == set(range(6))
    assert set(orders(squad, "move")) == set(range(6, 12))


@pytest.mark.parametrize("distance", [33, 76])
def test_critical_hatch_does_not_summon_distant_hatches_one_pair_at_a_time(squad, distance):
    squad.ai.townhalls[0].health_percentage = 0.3
    threat = [unit(-2, (10, 15), "MARINE")]
    pair = lings(2, (10 + distance, 15))
    squad.stage(100, pair, threat)
    assert not orders(squad, "attack")
    assert set(orders(squad, "move")) == {0, 1}
    for u in pair:
        u.position = Tile((32, 15))
    squad.stage(112, pair, threat)
    assert not orders(squad, "attack")


def test_rescue_is_one_call_per_attack_and_only_fills_the_gap(squad):
    squad.ai.townhalls[0].health_percentage = 0.3
    threat = [unit(-2, (10, 15), "MARINE")]
    nearby = lings(4, (10, 10))
    flank = lings(6, (33, 15), start=4)
    squad.stage(100, nearby + flank, threat)
    assert set(orders(squad, "attack")) == set(range(6))
    # Losses must not turn every new hatch into another rescue order.
    squad.motion.send.reset_mock()
    squad.stage(112, flank[2:], threat)
    assert not orders(squad, "attack")
    squad.stage(124, flank[2:], [])
    squad.stage(136, flank[2:], threat)
    assert set(orders(squad, "attack")) == {6, 7, 8, 9}


def test_lings_wait_for_banes_in_transit_but_do_not_regroup_under_fire(squad):
    group = lings(18) + [unit(20, name="BANELING")]
    target = launched(squad, group)
    for u in group[:-1]:
        u.position = Tile((55, 10))
    squad.advance(112, group, [], target)
    assert orders(squad, "move")[20] == (55, 10)
    assert not orders(squad, "attack")
    squad.advance(124, group, [unit(-2, (59, 10), "MARINE")], target)
    assert len(orders(squad, "attack")) == len(group)
    assert squad.contact == 124 and len(squad.arrived) == 18


def test_one_blocked_ling_returns_to_the_rally_without_stopping_the_core(squad):
    group = lings(20)
    target = launched(squad, group)
    for u in group[:-1]:
        u.position = Tile((49, 10))
    squad.advance(112, group, [], target)
    assert not orders(squad, "attack")
    squad.motion.send.reset_mock()
    squad.advance(112 + round(5 * FPS), group, [], target)
    assert set(orders(squad, "attack")) == squad.tags == set(range(19))
    assert orders(squad, "move") == {19: squad.rally}


def test_collapsed_wave_returns_then_uses_a_stronger_group_or_different_route(squad):
    group = lings(20)
    target = launched(squad, group)
    for u in group:
        u.position = Tile((90, 10))
    squad.advance(112, group[:10], [], target)
    assert not squad.tags and len(orders(squad, "move")) == 10
    assert not squad.stage(125, lings(30), [])
    assert not squad.stage(500, lings(24), [])
    assert len(squad.stage(500, lings(25), [])) == 25
    assert len(squad.stage(900, lings(20), [])) == 20
    assert squad.flank and squad.flank[1] != 10


def test_spent_banelings_are_only_discounted_near_ground_targets(squad):
    group = lings(6) + [unit(i, name="BANELING") for i in range(6, 12)]
    target = launched(squad, group)
    squad.advance(112, group, [unit(-2, (33, 11), "MARINE")], target)
    squad.advance(124, group[:6], [], target)
    assert squad.tags == set(range(6)) and squad.spent == 6
    squad.advance(136, group[:3], [], target)
    assert not squad.tags


@pytest.mark.parametrize("reason", ["stalled", "outmatched", "wounded"])
def test_retreat_when_the_route_or_battle_is_lost(squad, reason):
    troops = lings(20)
    target = launched(squad, troops)
    enemies = []
    if reason == "outmatched":
        enemies = [unit(-2, (35, 10), "SIEGETANK")]
        squad.ai.combat.outmatched = lambda *_: True
        squad.advance(101, troops, enemies, target)
        assert squad.tags
    elif reason == "wounded":
        for u in troops:
            u.health_percentage = 0.4
    squad.advance(100 + round(11 * FPS), troops, enemies, target)
    assert not squad.tags
    assert squad.ai.event.call_args.kwargs["reason"] == reason


@pytest.mark.parametrize("age", [0, 25, 45])
def test_late_recorded_push_cannot_degrade_to_a_token_pair(age):
    assert not choose(lings(2), {"ZERGLING": 24}, age * FPS)
    assert not choose(
        lings(2) + [unit(10, name="OVERSEER")],
        {"ZERGLING": 24, "OVERSEER": 1},
        age * FPS,
    )
    assert len(choose(lings(6), {"ZERGLING": 6}, age * FPS)) == 6


def test_mixed_wave_keeps_unplanned_pairs_at_the_rally_without_holding_a_full_army():
    pair = lings(2)
    roaches = [unit(i + 10, name="ROACH") for i in range(14)]
    assert not choose(pair + roaches[:1], {"ZERGLING": 24, "ROACH": 1}, 25 * FPS)
    assert choose(pair + roaches, {"ZERGLING": 24, "ROACH": 14}, 25 * FPS) == roaches
    assert choose(pair + roaches, {"BROODLORD": 4}, 41 * FPS) == roaches
    assert choose(pair + roaches, {"ZERGLING": 2, "ROACH": 14}, 0) == pair + roaches


def test_missing_recorded_attack_releases_the_next_window_without_a_push(squad):
    desired = {"ZERGLING": 24}
    ctl = Record(
        clock=100 + round(41 * FPS), waiting_wave=lambda: (100, desired), dispatched=Mock()
    )
    battle = Pressure(squad.motion, ctl, "Zerg")
    battle.launch(ctl.clock, lings(2), Record())
    ctl.dispatched.assert_called_once()
    assert not battle.committed and battle.last_push is None
    assert squad.ai.event.call_args.kwargs["phase"] == "missed"


def test_modern_replay_preserves_reservations_then_owns_only_the_gathered_tags(squad):
    ai = squad.ai
    ai.units = Record(ready=lings(24) + lings(8, (110, 30), start=24))
    squad.motion.picked = {0}
    squad.motion.gathering = {1}
    ai.replay_production.reserved_tags = {2}
    ai.unit_tags_received_action = {3}
    ai.units.ready[4].is_transforming = True
    goal = Record(army={"ZERGLING": 24}, recovering=False, expired=False)
    ctl = Record(clock=100, cursor=0, waves=[[100, goal.army]], lost=None, update=lambda _: goal)
    ctl.waiting_wave = lambda: ctl.waves[0] if not ctl.cursor else None
    ctl.dispatched = lambda: setattr(ctl, "cursor", 1)
    battle = Pressure(squad.motion, ctl, "Zerg")
    battle.update()
    assert not battle.committed and not orders(squad, "attack")
    assert set(orders(squad, "move")) == set(range(24, 32))
    ai.units.ready[4].is_transforming = False
    ai.state.game_loop += 12
    battle.update()
    assert battle.committed == battle.melee.tags == set(range(4, 24))
    assert set(orders(squad, "attack")) == battle.committed
    assert len(squad.motion.send.call_args_list) == 36
    ai.state.game_loop += 12
    ai.units.ready = ai.units.ready[14:]
    battle.update()
    assert not battle.committed and not battle.melee.tags
