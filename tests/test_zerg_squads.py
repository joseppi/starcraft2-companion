"""Cohesion and ownership checks without the optional Ares runtime."""

import json
from collections import defaultdict
from fractions import Fraction
from math import dist
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from companion.opponents.tracker import FPS
from tools.replay_bots.ling_bane import LingBaneAllIn, committed_build
from tools.replay_bots.pressure import Pressure, choose
from tools.replay_bots.ramp_escort import RampEscort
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
        health=35,
        weapon_cooldown=0,
        calculate_damage_vs_target=lambda target: (5, 0, 0),
        can_attack_ground=True,
        ground_range=5,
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
        expansion_locations_list=[],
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


def test_pathfinder_rally_is_json_safe_without_changing_the_live_point(squad):
    # Raw paths can use NumPy scalars in the worker. Use a standard-library
    # numeric type that the JSON encoder also cannot handle directly.
    point = Tile((Fraction(33), Fraction(41, 2)))
    squad.rally = point
    squad.launch(100, lings(8), "follow_up")
    data = json.loads(json.dumps(squad.motion.emit.call_args.kwargs))
    assert data["rally"] == [33, 20.5]
    assert squad.anchor is point


def test_large_reviewed_wave_keeps_moving_while_edges_spread(squad):
    army = lings(187)
    squad.motion.groups = Record(strategy="Macro")
    target = launched(squad, army)
    for i, u in enumerate(army):
        u.position = Tile((32 + (i % 17 - 8) * 0.85, 10 + (i // 17 - 5) * 0.85))
    squad.advance(112, army, [], target)
    assert set(orders(squad, "attack")) == set(range(187))
    assert not orders(squad, "move")
    assert squad.split is None


def test_large_reviewed_wave_still_regroups_a_real_split(squad):
    army = lings(187)
    squad.motion.groups = Record(strategy="Macro")
    target = launched(squad, army)
    for u in army[:85]:
        u.position = Tile((62, 10))
    squad.advance(112, army, [], target)
    assert not orders(squad, "attack")
    assert len(orders(squad, "move")) == 187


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


@pytest.mark.parametrize("reason", ["opening", "continuation", "follow_up"])
@pytest.mark.parametrize("elapsed", [12, round(100 * FPS)])
def test_clearing_the_final_objective_still_ends_the_attack(squad, reason, elapsed):
    group = lings(20)
    via = squad.motion.target if reason == "follow_up" else None
    squad.launch(100, squad.stage(100, group, []), reason, via=via)
    for u in group:
        u.position = squad.motion.target
    now = 100 + elapsed
    squad.advance(now, group, [], squad.motion.target)
    assert not squad.tags
    assert squad.ai.event.call_args.kwargs["reason"] == "cleared"
    assert set(orders(squad, "move")) == set(range(20))
    assert len(squad.stage(now + round(13 * FPS), lings(20, start=30), [])) == 20


def test_follow_up_keeps_the_survivors_after_clearing_the_field(squad):
    group = lings(23) + [unit(i, name="BANELING") for i in range(23, 30)]
    field = Tile((110, 10))
    squad.launch(100, squad.stage(100, group, []), "follow_up", via=field)
    for u in group:
        u.position = field
    squad.advance(112, group, [unit(-2, (112, 10), "MARINE")], squad.motion.target)
    assert set(orders(squad, "attack").values()) == {field}
    squad.motion.send.reset_mock()
    survivors = group[9:]
    squad.advance(124, survivors, [], squad.motion.target)
    assert squad.tags == {u.tag for u in survivors}
    assert not orders(squad, "move")
    assert orders(squad, "attack") == {u.tag: squad.motion.target for u in survivors}
    squad.advance(136, survivors, [], squad.motion.target)
    assert set(orders(squad, "attack").values()) == {squad.motion.target}
    assert [c.kwargs["phase"] for c in squad.ai.event.call_args_list].count("advance") == 1


@pytest.mark.parametrize("reason", ["losses", "wounded", "stalled"])
def test_clearing_an_intermediate_point_never_overrides_retreat(squad, reason):
    group = lings(20)
    field = Tile((110, 10))
    squad.launch(100, squad.stage(100, group, []), "follow_up", via=field)
    for u in group:
        u.position = field
    if reason == "wounded":
        for u in group:
            u.health_percentage = 0.4
    if reason == "losses":
        group = group[:10]
    now = 100 + round(100 * FPS) if reason == "stalled" else 112
    squad.advance(now, group, [], squad.motion.target)
    assert not squad.tags
    assert squad.ai.event.call_args.kwargs["reason"] == reason
    assert not orders(squad, "attack")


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


def test_only_committed_ling_bane_timings_skip_economic_follow_up():
    def job(kind, start, count=1):
        return {"kind": kind, "start": round(start * FPS), "count": count}

    goals = [
        job("DRONE", 90, 8),
        job("ZERGLING", 100, 6),
        job("ZERGLING", 165, 16),
        job("BANELING", 175, 6),
    ]
    plan = {"race": "Zerg", "against": "Terran", "style": "Timing", "goals": goals}
    assert committed_build(plan)
    assert not committed_build(dict(plan, against="Zerg"))
    assert not committed_build(dict(plan, style="Pressure"))
    assert not committed_build(dict(plan, goals=goals[:-1]))
    for extra in [job("DRONE", 172), job("LAIR", 187), job("ROACH", 187)]:
        assert not committed_build(dict(plan, goals=[*goals, extra]))


@pytest.fixture
def assault(squad):
    squad.ai.mediator.get_enemy_ramp = Record(bottom_center=Tile((120, 10)))
    squad.ai.mediator.get_enemy_nat = Tile((117, 10))
    squad.motion.started = 100
    squad.motion.intent = "speed"
    squad.motion.goals = [
        {"kind": "BANELING", "start": 3900 + i, "end": 4219 + i, "count": 1} for i in range(6)
    ]
    group = lings(24) + [unit(i, name="BANELING") for i in range(24, 30)]
    attack = LingBaneAllIn(squad.motion)
    attack.rally = Tile((32, 10))
    attack.launch(100, group, "follow_up", via=Tile((110, 10)))
    survivors = group[:8] + group[-3:]
    for u in survivors:
        u.position = Tile((110, 10))
    hellion = unit(-2, (111, 10), "HELLION")
    hellion.health = 5
    return attack, survivors, hellion


def test_six_lings_stage_apart_for_forward_morphs_and_wait_for_escort(assault):
    attack, _, _ = assault
    attack.motion.started = None
    attack.tags.clear()
    parents = lings(6, (10, 10))
    assert not attack.stage(2594, parents[:4], [])
    assert set(orders(attack, "move")) == set(range(4))
    assert not attack.stage(3013, parents, [])
    assert attack.parents == set(range(6))
    flank = orders(attack, "move")[0]
    assert flank[0] > 80 and abs(flank[1] - 10) > 10
    for u in parents:
        u.position = flank
    escort = lings(14, (32, 10), start=10)
    attack.motion.send.reset_mock()
    assert not attack.stage(3750, parents + escort, [])
    assert set(orders(attack, "move")) == {u.tag for u in escort}
    assert attack.rally[0] >= 100
    for u in parents:
        u.type_id.name = "BANELING"
    for u in escort:
        u.position = attack.rally
    assert not attack.stage(4230, parents + escort, [])
    for u in parents:
        u.position = attack.rally
    assert not attack.stage(4300, parents[:5] + escort, [])
    assert not attack.stage(4300, parents + escort[:9], [])
    assert not attack.stage(4300, parents + escort, [])
    assert attack.stage(4372, parents + escort, []) == parents + escort
    # When all six Banes were intercepted, don't hold the escort forever.
    assert attack.stage(4550, escort, []) == escort


def test_early_interception_falls_back_behind_the_fight(assault):
    attack, survivors, hellion = assault
    for u in survivors:
        u.position = Tile((82, 10))
    hellion.position = Tile((85, 10))
    hellion.health = 90
    attack.advance(112, survivors, [hellion], attack.motion.target)
    assert 55 <= attack.rally[0] < 76
    assert orders(attack, "move") == {u.tag: attack.rally for u in survivors}
    # The next pair goes to that same fallback without crossing the defender.
    attack.stage(220, lings(2), [hellion])
    assert 55 <= attack.rally[0] < 76


def test_wait_for_the_rest_instead_of_launching_half_the_army(assault):
    attack, _, _ = assault
    attack.motion.started = None
    attack.tags.clear()
    front = Tile((112, 10))
    army = lings(10, front) + [unit(i, front, "BANELING") for i in range(10, 16)]
    trailing = lings(16, (26, 10), start=100)
    assert not attack.stage(4250, army + trailing, [])
    assert not attack.stage(4350, army + trailing, [])
    assert orders(attack, "move") == {u.tag: front for u in trailing}
    for u in trailing:
        u.position = front
    attack.stage(4362, army + trailing, [])
    assert attack.stage(4410, army + trailing, []) == army + trailing


def test_disrupted_wave_waits_for_a_large_trailing_force_but_not_forever(assault):
    attack, _, _ = assault
    attack.motion.started = None
    attack.tags.clear()
    front = lings(8, (112, 10))
    rest = lings(12, (26, 10), start=40)
    assert not attack.stage(attack.deadline, front + rest, [])
    assert attack.stage(attack.deadline + round(21 * FPS), front + rest, []) == front


def test_follow_up_waits_for_the_previous_wave_to_join(assault):
    attack, survivors, _ = assault
    attack.advance(112, survivors, [], attack.motion.target)
    for u in survivors:
        u.position = Tile((122, 10))
    fresh = lings(10, attack.rally, start=40)
    assert not attack.stage(124, fresh + survivors, [])
    assert not attack.stage(196, fresh + survivors, [])
    for u in survivors:
        u.position = attack.rally
    assert attack.stage(208, fresh + survivors, []) == fresh + survivors


def test_half_of_a_regroup_cannot_depart_while_the_other_half_is_crossing(assault):
    attack, survivors, _ = assault
    front = survivors[:8]
    attack.advance(112, front, [], attack.motion.target)
    for u in front:
        u.position = attack.rally
    fresh = lings(8, (26, 10), start=40)
    assert not attack.stage(136, front + fresh, [])
    assert not attack.stage(364, front + fresh, [])
    for u in fresh:
        u.position = attack.rally
    assert attack.stage(424, front + fresh, []) == front + fresh


def test_small_reinforcements_join_an_active_fight_without_waiting_forever(assault):
    attack, group, _ = assault
    attack.initial = len(group)
    for u in group:
        u.position = Tile((132, 10))
    attack.advance(112, group, [unit(-1, (133, 10), "MARINE")], attack.motion.target)
    pair = lings(2, (112, 10), start=60)
    attack.motion.send.reset_mock()
    assert not attack.stage(124, pair, [])
    assert not orders(attack, "attack")
    assert not attack.stage(244, pair, [])
    assert set(orders(attack, "attack")) == {60, 61}
    assert attack.tags == {u.tag for u in group + pair}


def test_forward_rally_can_use_a_walkable_lane_beside_a_blocked_ramp(assault):
    attack, _, _ = assault
    attack.ai.in_pathing_grid = lambda p: p[1] != 10
    lane = [Tile((x, 17)) for x in range(28, 121, 2)]
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: lane
    assert not attack.stage(200, lings(2), [])
    assert attack.rally in lane and attack.rally[0] >= 100


def test_finish_lone_hellion_then_regroup_and_keep_attacking(assault):
    attack, survivors, hellion = assault
    target = attack.motion.target
    attack.advance(112, survivors, [hellion], target)
    assert orders(attack, "attack") == {i: hellion for i in range(8)}
    assert set(orders(attack, "move")) == {27, 28, 29}
    assert attack.tags == {u.tag for u in survivors}
    # SC2 can report the kill between two movement decisions.
    attack.observe_deaths({hellion.tag})
    attack.observe_deaths(set())
    attack.motion.send.reset_mock()
    attack.advance(124, survivors, [], target)
    assert not attack.tags and not orders(attack, "attack")
    assert orders(attack, "move") == {u.tag: attack.rally for u in survivors}
    assert attack.ai.event.call_args.kwargs["reason"] == "finished"
    assert 100 <= attack.rally[0] < 120
    pair = lings(2, (10, 10), start=31)
    attack.motion.send.reset_mock()
    assert not attack.stage(136, survivors + pair, [])
    assert orders(attack, "move") == {u.tag: attack.rally for u in pair}
    assert not attack.stage(184, survivors + pair, [])
    for u in pair:
        u.position = attack.rally
    wave = attack.stage(196, survivors + pair, [])
    assert wave == survivors + pair
    attack.launch(196, wave, "follow_up")
    attack.advance(208, wave, [], target)
    assert set(orders(attack, "attack")) == {27, 28, 29}
    for u in wave:
        if u.type_id.name == "BANELING":
            u.position = Tile((120, 10))
    attack.advance(220, wave, [], target)
    assert set(orders(attack, "attack")) == {u.tag for u in wave}
    # A second setback still waits for a new group at the front.
    attack.advance(232, wave[:4], [], target)
    assert not attack.tags and attack.rally[0] >= 100
    assert not attack.stage(244, wave[:4], [])
    more = lings(6, attack.rally, start=40)
    assert attack.stage(302, wave[:4] + more, []) == wave[:4] + more


@pytest.mark.parametrize(
    "block", ["healthy", "backup", "bunker", "weak", "cooldown", "far", "wounded", "deadline"]
)
def test_no_futile_hellion_chase(assault, block):
    attack, survivors, hellion = assault
    enemies = [hellion]
    now = 112
    if block == "healthy":
        hellion.health = 90
    elif block in ("backup", "bunker"):
        enemy = unit(-3, (116, 10), "BUNKER" if block == "bunker" else "MARINE")
        enemy.can_attack_ground = block != "bunker"
        enemies.append(enemy)
    elif block == "weak":
        attack.ai.combat.outmatched = lambda *_: True
    elif block == "cooldown":
        for u in survivors:
            u.weapon_cooldown = 20
    elif block == "far":
        hellion.position = Tile((116, 10))
    elif block == "wounded":
        for u in survivors:
            u.health_percentage = 0.3
    else:
        now = 100 + round(100 * FPS)
    attack.advance(now, survivors, enemies, attack.motion.target)
    assert not attack.tags and not orders(attack, "attack")
    assert orders(attack, "move") == {u.tag: attack.rally for u in survivors}
    assert attack.rally[0] > 80 and dist(attack.rally, hellion.position) > 8


@pytest.mark.parametrize("outcome", ["fog", "replaced", "timeout"])
def test_finish_never_infers_a_kill_or_switches_targets(assault, outcome):
    attack, survivors, hellion = assault
    attack.advance(112, survivors, [hellion], attack.motion.target)
    attack.motion.send.reset_mock()
    attack.observe_deaths({-3})
    if outcome == "replaced":
        hellion.tag = -4
    attack.advance(
        172 if outcome == "timeout" else 124,
        survivors,
        [] if outcome == "fog" else [hellion],
        attack.motion.target,
    )
    assert not attack.tags and not orders(attack, "attack")
    assert attack.ai.event.call_args.kwargs["reason"] == "losses"


def test_new_pairs_go_forward_while_the_wave_fights_and_join_together(assault):
    attack, survivors, _ = assault
    attack.initial = len(survivors)
    attack.advance(112, survivors, [], attack.motion.target)
    reinforcements = lings(8, (10, 10), start=40)
    attack.motion.send.reset_mock()
    assert not attack.stage(124, reinforcements, [])
    assert attack.rally[0] > 100
    assert orders(attack, "move") == {u.tag: attack.rally for u in reinforcements}
    for u in reinforcements[:2]:
        u.position = attack.rally
    assert not attack.stage(136, reinforcements, [])
    assert not orders(attack, "attack")
    for u in reinforcements:
        u.position = attack.rally
    assert not attack.stage(148, reinforcements, [])
    assert attack.tags == {u.tag for u in survivors + reinforcements}
    assert attack.initial == 19
    assert set(orders(attack, "attack")) == {u.tag for u in reinforcements}


def test_blocked_or_unsafe_rally_is_replaced_and_retried(assault):
    attack, _survivors, _ = assault
    attack.ai.mediator.get_enemy_ramp = None
    attack.ai.mediator.is_position_safe = lambda **kw: kw["position"][0] < 105
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    troops = lings(2)
    assert not attack.stage(112, troops, [])
    assert not orders(attack, "attack")
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: [kw["target"]]
    assert not attack.stage(200, troops, [])
    assert 80 < attack.rally[0] < 105
    assert orders(attack, "move") == {u.tag: attack.rally for u in troops}


def test_forward_regroup_has_a_deadline_even_without_a_full_fresh_wave(assault):
    attack, survivors, _ = assault
    attack.advance(112, survivors[:4], [], attack.motion.target)
    for u in survivors:
        u.position = attack.rally
    assert not attack.stage(124, survivors[:4], [])
    assert attack.stage(112 + round(30 * FPS), survivors[:4], []) == survivors[:4]


def wall_fight(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.via = None
    attack.rally = Tile((112, 10))
    for u in troops:
        u.position = Tile((115, 10))
    depot = unit(-10, (122, 10), "SUPPLYDEPOT")
    depot.is_structure = True
    depot.can_attack_ground = False
    return attack, troops, depot


@pytest.mark.parametrize("seen", [False, True])
def test_banes_reach_an_unconfirmed_or_lowered_ramp_before_the_escort(assault, seen):
    attack, troops, depot = wall_fight(assault)
    depot.type_id.name = "SUPPLYDEPOTLOWERED"
    structures = [depot] if seen else []
    attack.launch(112, troops, "follow_up")
    attack.advance(112, troops, structures, attack.motion.target)
    assert orders(attack, "attack") == {i: attack.motion.target for i in (27, 28, 29)}
    assert set(orders(attack, "move")) == set(range(8))
    assert all(point[0] <= 115 for point in orders(attack, "move").values())
    # Once the Banes have crossed, the escort must immediately take the same route.
    for u in troops[-3:]:
        u.position = Tile((122, 10))
    attack.motion.send.reset_mock()
    attack.advance(148, troops, structures, attack.motion.target)
    assert set(orders(attack, "attack")) == {u.tag for u in troops}


def test_bane_lead_has_a_deadline_and_reinforcements_cannot_run_past(assault):
    attack, troops, _ = wall_fight(assault)
    attack.launch(112, troops, "opening")
    attack.advance(112, troops, [], attack.motion.target)
    fresh = lings(8, attack.rally, start=50)
    attack.motion.send.reset_mock()
    assert not attack.stage(124, fresh, [])
    assert not orders(attack, "attack")
    attack.advance(224, troops, [], attack.motion.target)
    attack.stage(224, fresh, [])
    assert set(orders(attack, "attack")) == {u.tag for u in troops + fresh}


def test_press_inside_the_main_restarts_the_stall_clock_once(assault):
    attack, group, _ = assault
    for u in group:
        u.position = Tile((132, 10))
    scv = unit(-1, (134, 10), "SCV")
    timeout = attack.started + round(100 * FPS)
    attack.advance(timeout, group, [scv], attack.motion.target)
    assert attack.started == timeout
    attack.motion.emit.reset_mock()
    attack.advance(timeout + 12, group, [scv], attack.motion.target)
    assert attack.tags == {u.tag for u in group}
    assert attack.started == timeout
    assert not any(c.kwargs.get("phase") == "press" for c in attack.motion.emit.call_args_list)


def test_good_trade_inside_the_main_keeps_pressure_on_scv_line(assault):
    attack, group, _ = assault
    for u in group:
        u.position = Tile((132, 10))
    scv = unit(-1, (134, 10), "SCV")
    factory = unit(-2, (133, 10), "FACTORY")
    factory.is_structure = True
    factory.can_attack_ground = False
    attack.advance(112, group, [factory, scv], attack.motion.target)
    assert attack.tags == {u.tag for u in group}
    assert orders(attack, "attack") == {u.tag: scv for u in group}
    assert not orders(attack, "move")
    attack.motion.send.reset_mock()
    # Don't chase a lone fleeing worker out past the mineral line.
    scv.position = Tile((145, 18))
    attack.advance(124, group, [factory, scv], attack.motion.target)
    assert all(orders(attack, "attack")[u.tag] is factory for u in group[:8])


def test_defenders_before_workers_and_lifted_production_is_ignored(assault):
    attack, group, _ = assault
    attack.initial = len(group)
    for u in group:
        u.position = Tile((133, 10))
    marine = unit(-1, (135, 10), "MARINE")
    scv = unit(-2, (134, 10), "SCV")
    barracks = unit(-3, (133, 10), "BARRACKSFLYING")
    barracks.is_structure = barracks.is_flying = True
    attack.advance(112, group, [barracks, scv, marine], attack.motion.target)
    assert all(orders(attack, "attack")[u.tag] is marine for u in group[:8])
    attack.motion.send.reset_mock()
    attack.advance(124, group, [barracks, scv], attack.motion.target)
    assert all(orders(attack, "attack")[u.tag] is scv for u in group[:8])


def test_clearing_main_sends_survivors_to_remaining_ground_buildings(assault):
    attack, group, _ = assault
    attack.initial = len(group)
    attack.via = None
    for u in group:
        u.position = attack.motion.target
    hall = unit(-1, (116, 10), "ORBITALCOMMAND")
    hall.is_structure = True
    hall.can_attack_ground = False
    attack.advance(112, group, [hall], attack.motion.target)
    assert attack.tags == {u.tag for u in group}
    assert orders(attack, "attack") == {u.tag: hall.position for u in group}
    assert attack.objective([]) == attack.ai.mediator.get_enemy_nat
    hall.is_flying = True
    assert attack.objective([hall]) == attack.ai.mediator.get_enemy_nat


def test_visible_workers_just_beyond_contact_reopen_the_main(assault):
    attack, group, _ = assault
    attack.initial = len(group)
    attack.via = None
    for u in group:
        u.position = attack.motion.target
    worker = unit(-1, (144, 10), "SCV")
    attack.advance(112, group, [worker], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: worker for u in group}
    attack.advance(124, group, [], attack.motion.target)
    assert attack.objective([]) == attack.ai.mediator.get_enemy_nat
    assert attack.objective([worker]) == attack.motion.target
    attack.motion.send.reset_mock()
    attack.advance(136, group, [worker], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: worker for u in group}


@pytest.mark.parametrize("confirmed", [False, True])
def test_finishing_hellion_inside_does_not_block_reinforcements(assault, confirmed):
    attack, group, enemy = assault
    attack.via = None
    for u in group:
        u.position = Tile((132, 10))
    enemy.position = Tile((133, 10))
    factory = unit(-3, attack.motion.target, "FACTORY")
    factory.is_structure = True
    factory.can_attack_ground = False
    attack.advance(112, group, [enemy, factory], attack.motion.target)
    assert attack.finishing == enemy.tag
    if confirmed:
        attack.observe_deaths({enemy.tag})
    attack.advance(124, group, [factory], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: factory for u in group}
    fresh = lings(8, (112, 10), start=100)
    attack.stage(148, fresh, [factory])
    assert attack.tags == {u.tag for u in fresh + group}
    assert attack.finishing is None and not attack.killed


def test_lowered_depot_cannot_pin_the_army_in_an_empty_main(assault):
    attack, group, _ = assault
    attack.initial = len(group)
    attack.via = None
    for u in group:
        u.position = attack.motion.target
    depot = unit(-1, (139, 10), "SUPPLYDEPOTLOWERED")
    depot.is_structure = True
    depot.can_attack_ground = False
    attack.advance(112, group, [depot], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: attack.ai.mediator.get_enemy_nat for u in group}
    assert attack.main_cleared


def test_search_both_mineral_lines_once_and_fight_only_sighted_depots(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.main_cleared = True
    attack.leading_since = attack.via = None
    natural = attack.ai.mediator.get_enemy_nat = Tile((90, 10))
    for u in troops:
        u.position = natural
    attack.ai.is_visible = lambda p: dist(p, attack.motion.target) > 14
    attack.advance(112, troops, [], natural)
    site = attack.objective([])
    assert dist(site, attack.motion.target) == pytest.approx(12)
    assert set(orders(attack, "attack")) == {u.tag for u in troops}
    lowered = unit(-1, site, "SUPPLYDEPOTLOWERED")
    lowered.is_structure = True
    lowered.can_attack_ground = False
    for u in troops:
        u.position = site
    attack.motion.send.reset_mock()
    attack.advance(124, troops, [lowered], attack.objective([lowered]))
    assert orders(attack, "attack") == {u.tag: lowered for u in troops}
    attack.ai.is_visible = lambda p: True
    attack.advance(136, troops, [], site)
    assert not attack.tags


def test_lowered_depot_contact_cannot_keep_a_cleared_army_circling(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.main_cleared = True
    attack.leading_since = attack.via = None
    natural = attack.ai.mediator.get_enemy_nat
    for u in troops:
        u.position = natural
    depot = unit(-1, natural.towards(attack.motion.home, 5), "SUPPLYDEPOTLOWERED")
    depot.is_structure, depot.can_attack_ground = True, False
    for now in (112, 124):
        attack.advance(now, troops, [depot], attack.objective([depot]))
    assert orders(attack, "attack") == {u.tag: depot for u in troops}
    marine = unit(-2, natural, "MARINE")
    assert attack.objective([depot, marine]) == natural


def test_a_late_search_can_retry_after_a_temporary_block(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.main_cleared = True
    attack.leading_since = attack.via = None
    natural = attack.ai.mediator.get_enemy_nat
    for u in troops:
        u.position = natural
    attack.ai.in_pathing_grid = lambda p: False
    assert not attack.sweep(2280, troops, natural, [])
    attack.ai.in_pathing_grid = lambda p: True
    assert attack.sweep(2300, troops, natural, [])
    first = attack.objective([])
    attack.advance(2312, troops, [], first)
    assert attack.tags
    attack.withdraw(2324, troops, natural, [], True, "outmatched")
    assert not attack.tags
    assert attack.sweep(2600, troops, natural, [])
    assert attack.objective([]) == first


def test_cleanup_targets_the_defender_standing_on_a_lowered_depot(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.main_cleared = True
    attack.leading_since = attack.via = None
    attack.anchor = attack.ai.mediator.get_enemy_nat
    for u in troops:
        u.position = attack.anchor
    depot = unit(-1, attack.anchor.towards(attack.motion.home, 4), "SUPPLYDEPOTLOWERED")
    depot.is_structure, depot.can_attack_ground = True, False
    marine = unit(-2, depot.position, "MARINE")
    seen = [depot, marine]
    attack.advance(112, troops, seen, attack.objective(seen))
    assert orders(attack, "attack") == {u.tag: marine.position for u in troops}


def test_projected_escort_cannot_pass_the_banes_around_a_bend(assault):
    original, _, _ = assault
    attack = RampEscort(original.motion)
    rear = attack.hold = Tile((40, 58))
    site, last = Tile((40, 40)), Tile((40, 44))
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: [
        Tile((36, 50)),
        Tile((36, 46)),
        Tile((38, 42)),
        kw["target"],
    ]
    assert attack.escort_point(rear, last, site, 6) == Tile((36, 46))


def test_scan_releases_a_newly_blocked_site_without_visiting_it(assault):
    attack, troops, _ = assault
    attack.main_cleared = True
    attack.leading_since = None
    natural = attack.ai.mediator.get_enemy_nat
    assert attack.sweep(400, troops, natural, [])
    site = attack.objective([])
    assert site != natural
    attack.ai.in_pathing_grid = lambda p: p != site
    assert attack.objective([]) == natural
    attack.ai.in_pathing_grid = lambda p: True
    assert attack.sweep(500, troops, natural, [])
    assert attack.objective([]) == site


def test_empty_mineral_lines_lead_to_unseen_enemy_expansions(assault):
    attack, troops, _ = assault
    attack.main_cleared = True
    attack.leading_since = attack.via = None
    main = attack.motion.target = Tile((33.5, 24.5))
    natural = attack.ai.mediator.get_enemy_nat = Tile((26.5, 48.5))
    home = attack.motion.home = Tile((110.5, 139.5))
    third, other = Tile((56.5, 39.5)), Tile((24.5, 80.5))
    own_side = Tile((89.5, 96.5))
    attack.ai.expansion_locations_list = [home, main, other, own_side, third, natural]
    attack.ai.is_visible = lambda p: dist(p, main) <= 16 or dist(p, natural) <= 16
    for u in troops:
        u.position = natural
    attack.initial = len(troops)
    attack.advance(112, troops, [], natural)
    assert attack.objective([]) == third
    assert orders(attack, "attack") == {u.tag: third for u in troops}
    attack.ai.is_visible = lambda p: p == third
    assert attack.sweep(174, troops, third, [])
    assert attack.objective([]) == other
    assert not attack.sweep(226, troops, other, [])
    assert own_side not in attack.checked_sites


def test_no_turning_back_to_a_raised_depot_after_breaking_in(assault):
    attack, group, depot = wall_fight(assault)
    for u in group:
        u.position = attack.motion.target
    worker = unit(-1, (138, 11), "SCV")
    attack.advance(112, group, [depot, worker], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: worker for u in group}


def test_banes_lead_at_a_raised_wall_then_lings_take_the_gap(assault):
    attack, troops, depot = wall_fight(assault)
    attack.advance(112, troops, [depot], attack.motion.target)
    assert orders(attack, "attack") == {i: depot for i in (27, 28, 29)}
    assert set(orders(attack, "move")) == set(range(8))
    attack.motion.send.reset_mock()
    depot.type_id.name = "SUPPLYDEPOTLOWERED"
    attack.advance(124, troops, [depot], attack.motion.target)
    assert orders(attack, "attack") == {u.tag: attack.motion.target for u in troops}
    assert not orders(attack, "move")


@pytest.mark.parametrize("slot", [1, 2])
def test_ramp_escort_is_private_to_the_requested_raised_pair(tmp_path, slot):
    from tools.replay_bots import trial, verify
    from tools.replay_bots.player import ramp_escort_enabled

    plan = {
        "race": "Zerg",
        "against": "Terran",
        "style": "Timing",
        "move": {"intent": "speed"},
        "goals": [
            {"kind": "DRONE", "start": 10, "count": 8},
            {"kind": "ZERGLING", "start": 20, "count": 24},
            {"kind": "BANELING", "start": 30, "count": 6},
        ],
    }
    plans = [{"race": "Terran", "against": "Zerg"}]
    plans.insert(slot - 1, plan)
    defender = trial.wall_defender(plans, 0, None, True)
    assert trial.ramp_attacker(plans, defender, False, False) is None
    for wall, natural in ((None, False), (defender, True)):
        with pytest.raises(ValueError, match="ramp escort"):
            trial.ramp_attacker(plans, wall, natural, True)
    escort = trial.ramp_attacker(plans, defender, False, True)
    assert escort == slot
    result = {}
    trial.write_inputs(tmp_path, plans, defender, result, escort=escort)
    assert result == {"raised_wall": defender, "ramp_escort": slot}
    for i, opening in enumerate(plans, 1):
        assert ramp_escort_enabled(tmp_path / str(i), {"stepped": True}, opening) == (i == slot)
    for session in ({"stepped": False}, {"stepped": True, "continuation": {}}):
        with pytest.raises(ValueError, match="ramp-escort"):
            ramp_escort_enabled(tmp_path / str(slot), session, plan)
    for game in ({}, result):
        trial.write(tmp_path / "result.json", game)
        for seat in (1, 2):
            with pytest.raises(ValueError, match="ramp-escort"):
                verify.install(tmp_path, seat, tmp_path, tmp_path)
        if not game:
            (tmp_path / str(slot) / trial.RAMP_ESCORT_TRIAL).unlink()
    plan["style"] = "Pressure"
    with pytest.raises(ValueError, match="ramp escort"):
        trial.ramp_attacker(plans, defender, False, True)


@pytest.mark.parametrize("reason", ["bend", "exposed", "no_route", "behind", "partial"])
def test_ramp_escort_stays_behind_the_banes_around_a_bend(assault, reason):
    original, _, wall = wall_fight(assault)
    attack = RampEscort(original.motion)
    site = wall.position = Tile((36, 37))
    attack.ai.mediator.get_enemy_ramp = Record(bottom_center=site)
    rear = attack.rally = Tile((43, 54))
    army = lings(10, rear)
    banes = [unit(i, (35, 40), "BANELING") for i in range(10, 16)]
    bend, hold = Tile((35, 50)), Tile((35, 44))
    projected = site.towards(rear, 6)
    attack.ai.in_pathing_grid = lambda p: dist(p, projected) > 0.1
    attack.ai.mediator.is_position_safe = lambda **kw: reason != "exposed" or kw["position"] != bend
    route = [bend, hold, banes[0].position]
    if reason == "behind":
        route = [rear, Tile((43, 55)), banes[0].position]
    elif reason == "no_route":
        route = []
    elif reason == "partial":
        route.pop()
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: route
    attack.launch(100, army + banes, "opening")
    attack.breach(112, army + banes, attack.motion.target, [wall], wall)
    assert attack.hold == (hold if reason == "bend" else rear)
    assert orders(attack, "attack") == {u.tag: wall for u in banes}
    assert orders(attack, "move") == {u.tag: attack.hold for u in army}
    assert attack.ai.mediator.find_raw_path.call_count <= 2


def straight_exit(*, start, target, sensitivity, **_):
    if sensitivity != 1:
        return [target]
    return [start.towards(target, step) for step in (1, 2, 3)]


@pytest.mark.parametrize("case", ["refresh", "stale", "fog", "replaced", "timeout", "blocked"])
def test_witnessed_breach_waits_briefly_for_the_ground_grid(assault, case):
    original, _, depot = wall_fight(assault)
    attack = RampEscort(original.motion)
    attack.rally = Tile((112, 10))
    army = lings(10, (121.5, 10))
    banes = [unit(i, (121, 10), "BANELING") for i in range(10, 16)]
    main = attack.motion.target
    attack.launch(100, army + banes, "opening")
    attack.breach(112, army + banes, main, [depot], depot)
    attack.observe_deaths({depot.tag})
    attack.ai.is_visible = lambda p: True
    grid = attack.ai.mediator.get_ground_grid = defaultdict(lambda: 1.0)
    grid[depot.position] = float("inf")
    attack.ai.mediator.find_raw_path.side_effect = straight_exit
    attack.motion.send.reset_mock()
    attack.order_attack(124, army, main, [])
    assert attack.tags and not attack.motion.send.called
    assert attack.ai.event.call_args.kwargs["phase"] == "breach_wait"
    if case == "fog":
        attack.ai.is_visible = lambda p: False
    if case == "blocked":
        attack.ai.in_pathing_grid = lambda p: False
    if case == "timeout":
        attack.breaching_since = 1
    seen = [unit(-12, depot.position, "SUPPLYDEPOT")] if case == "replaced" else []
    attack.order_attack(136, army, main, seen)
    if case in {"refresh", "stale"}:
        assert attack.tags and not attack.motion.send.called
        if case == "refresh":
            grid[depot.position] = 1.0
        attack.order_attack(148, army, main, [])
        if case == "refresh":
            assert orders(attack, "attack") == {u.tag: main for u in army}
            return
        assert attack.tags and not attack.motion.send.called
        attack.order_attack(160, army, main, [])
    assert not attack.tags and not orders(attack, "attack")


@pytest.mark.parametrize("tile", [(124, 10), (125, 10)], ids=["middle", "exit"])
@pytest.mark.parametrize("reason", ["fog", "blocked", "replaced"])
def test_ramp_rechecks_the_whole_exit_after_a_grid_refresh(assault, tile, reason):
    original, _, depot = wall_fight(assault)
    attack = RampEscort(original.motion)
    attack.breaching_since = 100
    attack.ai.is_visible = lambda p: True
    site, main = depot.position, attack.motion.target
    grid = attack.ai.mediator.get_ground_grid = defaultdict(lambda: 1.0)
    attack.ai.mediator.find_raw_path.side_effect = straight_exit
    grid[site] = float("inf")
    assert attack.blocked_gap(112, site, site, main, []) == "refresh"

    # The old Depot has cleared from the cache, but the exit has changed.
    grid[site] = 1.0
    attack.ai.is_visible = lambda p: reason != "fog" or p != tile
    attack.ai.in_pathing_grid = lambda p: reason != "blocked" or p != tile
    seen = [unit(-12, tile, "SUPPLYDEPOT")] if reason == "replaced" else []
    assert attack.blocked_gap(124, site, site, main, seen) == reason


@pytest.mark.parametrize(
    "route",
    [
        [(123, 10), (124, 10), (125, 9)],
        [(122, 11), (122, 12), (123, 12), (124, 12), (125, 11), (125, 10)],
        [(124, 10), (125, 10)],
    ],
)
def test_ramp_rejects_adjusted_endpoints_long_detours_and_jumps(assault, route):
    original, _, depot = wall_fight(assault)
    attack = RampEscort(original.motion)
    attack.breaching_since = 100
    attack.ai.is_visible = lambda p: True
    attack.ai.mediator.get_ground_grid = defaultdict(lambda: 1.0)
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: route
    assert (
        attack.blocked_gap(112, depot.position, depot.position, attack.motion.target, []) == "exit"
    )


@pytest.mark.parametrize(
    "case", ["ordinary", "open", "held", "other_dead", "fog", "blocked", "replaced", "gap"]
)
def test_ramp_escort_follows_the_banes_only_through_a_confirmed_gap(assault, case):
    original, _, depot = wall_fight(assault)
    attack = original if case in {"ordinary", "open"} else RampEscort(original.motion)
    attack.rally = Tile((106, 10))
    army = lings(10, attack.rally)
    banes = [unit(i, (118, 10), "BANELING") for i in range(10, 16)]
    neighbor = unit(-11, (122, 14), "SUPPLYDEPOT")
    neighbor.is_structure, neighbor.can_attack_ground = True, False
    if case == "open":
        depot.type_id.name = neighbor.type_id.name = "SUPPLYDEPOTLOWERED"
    main = attack.motion.target
    attack.launch(100, army + banes, "opening")
    attack.advance(112, army + banes, [depot, neighbor], main)
    assert orders(attack, "attack") == {u.tag: main if case == "open" else depot for u in banes}
    moves = orders(attack, "move")
    assert set(moves) == {u.tag for u in army}
    if case in {"ordinary", "open"}:
        assert set(moves.values()) == {attack.rally}
        return
    for u in army:
        u.position = moves[u.tag]
        assert 4 < dist(u.position, depot.position) < 10
    attack.motion.send.reset_mock()
    attack.ai.is_visible = lambda p: case != "fog"
    attack.ai.mediator.get_ground_grid = defaultdict(lambda: 1.0)
    attack.ai.mediator.find_raw_path.side_effect = straight_exit
    seen = [neighbor]
    if case in {"held", "other_dead"}:
        seen.append(depot)
        if case == "other_dead":
            attack.observe_deaths({neighbor.tag})
            seen.remove(neighbor)
    else:
        attack.observe_deaths({depot.tag})
    if case == "blocked":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    if case == "replaced":
        seen.append(unit(-12, depot.position, "SUPPLYDEPOT"))
    attack.advance(124, army, seen, main)
    if case != "gap":
        assert not attack.tags and not orders(attack, "attack")
        assert attack.ai.event.call_args.kwargs["reason"] == "wall_held"
        return
    assert orders(attack, "attack") == {u.tag: main for u in army}
    assert not orders(attack, "move") and attack.wall is None
    attack.motion.send.reset_mock()
    attack.advance(136, army, seen, main)
    assert orders(attack, "attack") == {u.tag: main for u in army}
    assert sum(c.kwargs["phase"] == "breach_open" for c in attack.ai.event.call_args_list) == 1
    attack.advance(260, army, seen, main)
    assert not attack.tags


@pytest.mark.parametrize("obstacle", ["lowered", "decoy", "mixed"])
def test_no_bust_for_an_open_ramp_or_a_distant_depot(assault, obstacle):
    attack, troops, depot = wall_fight(assault)
    enemies = [depot]
    if obstacle == "lowered":
        depot.type_id.name = "SUPPLYDEPOTLOWERED"
    elif obstacle == "decoy":
        depot.position = Tile((114, 20))
    else:
        enemies.append(unit(-11, (122, 12), "SUPPLYDEPOTLOWERED"))
    attack.advance(112, troops, enemies, attack.motion.target)
    assert orders(attack, "attack") == {u.tag: attack.motion.target for u in troops}


def test_intercept_nearby_troops_instead_of_waiting_under_fire(assault):
    attack, troops, depot = wall_fight(assault)
    marine = unit(-11, (117, 10), "MARINE")
    attack.advance(112, troops, [depot, marine], attack.motion.target)
    for u in troops:
        enemy = marine if u.type_id.name == "ZERGLING" else depot
        assert orders(attack, "attack")[u.tag] is enemy


@pytest.mark.parametrize("lost", [True, False])
def test_failed_breach_regroups_without_feeding_the_escort(assault, lost):
    attack, troops, depot = wall_fight(assault)
    attack.advance(112, troops, [depot], attack.motion.target)
    attack.motion.send.reset_mock()
    remaining = troops[:8] if lost else troops
    attack.advance(124 if lost else 260, remaining, [depot], attack.motion.target)
    assert not attack.tags and not orders(attack, "attack")
    assert attack.ai.event.call_args.kwargs["reason"] == "wall_held"
    assert orders(attack, "move") == {u.tag: attack.rally for u in remaining}
    assert 95 < attack.rally[0] < 120


def test_fresh_group_waits_while_banes_are_committed_to_the_wall(assault):
    attack, troops, depot = wall_fight(assault)
    attack.advance(112, troops, [depot], attack.motion.target)
    fresh = lings(5, attack.rally, start=50) + [unit(55, attack.rally, "BANELING")]
    attack.motion.send.reset_mock()
    assert not attack.stage(124, fresh, [depot])
    assert not orders(attack, "attack")
    assert attack.tags == {u.tag for u in troops}


@pytest.mark.parametrize("confirmed", ["fog", "visible", "destroyed"])
def test_fog_alone_does_not_confirm_a_breach(assault, confirmed):
    attack, troops, depot = wall_fight(assault)
    attack.advance(112, troops, [depot], attack.motion.target)
    attack.motion.send.reset_mock()
    if confirmed == "destroyed":
        attack.observe_deaths({depot.tag})
    attack.ai.is_visible = lambda p: confirmed == "visible" and p == depot.position
    attack.advance(124, troops[:8], [], attack.motion.target)
    if confirmed == "fog":
        assert not attack.tags and not orders(attack, "attack")
        assert attack.ai.event.call_args.kwargs["reason"] == "wall_held"
    else:
        assert orders(attack, "attack") == {i: attack.motion.target for i in range(8)}


@pytest.mark.parametrize("change", ["banes", "open", "timeout"])
def test_failed_wall_waits_for_a_change_before_retrying(assault, change):
    attack, troops, depot = wall_fight(assault)
    attack.advance(112, troops, [depot], attack.motion.target)
    army = troops[:8]
    attack.advance(124, army, [depot], attack.motion.target)
    assert not attack.stage(136, army, [depot])
    assert not attack.stage(380, army, [depot])
    if change == "banes":
        army = army + [unit(i, attack.rally, "BANELING") for i in (40, 41)]
    elif change == "open":
        depot.type_id.name = "SUPPLYDEPOTLOWERED"
    now = 720 if change == "timeout" else 392
    assert attack.stage(now, army, [depot]) == army
    if change == "timeout":
        attack.motion.send.reset_mock()
        attack.launch(now, army, "follow_up")
        attack.advance(now, army, [depot], attack.motion.target)
        assert orders(attack, "attack") == {i: depot for i in range(8)}
        attack.advance(now + round(7 * FPS), army, [depot], attack.motion.target)
        assert not attack.tags


@pytest.mark.parametrize("size", [2, 6, 12])
def test_staging_reacts_to_interception_away_from_the_main_lane(assault, size):
    attack, _, _ = assault
    attack.tags.clear()
    attack.motion.started = None
    near = lings(size, (40, 35))
    distant = lings(2, (70, 10), start=100)
    enemy = unit(-1, (42, 35), "HELLION")
    assert not attack.stage(3750, near + distant, [enemy])
    if size >= 6:
        assert orders(attack, "attack") == {u.tag: enemy for u in near}
    else:
        for u in near:
            assert dist(orders(attack, "move")[u.tag], enemy.position) > 9
            assert orders(attack, "move")[u.tag] != attack.rally
    assert orders(attack, "move")[100] == orders(attack, "move")[101] == attack.rally


def test_staging_does_not_cancel_a_retreat_from_a_losing_fight(assault):
    attack, troops, enemy = assault
    enemy.health = 90
    attack.advance(112, troops, [enemy], attack.motion.target)
    attack.motion.send.reset_mock()
    assert not attack.stage(124, troops, [enemy])
    assert not orders(attack, "attack")
    assert orders(attack, "move") == {u.tag: attack.rally for u in troops}


def test_reinforce_a_fight_deep_in_the_main_from_a_more_distant_rally(assault):
    attack, troops, _ = assault
    attack.initial = len(troops)
    attack.via = None
    for u in troops:
        u.position = Tile((139, 10))
    enemy = unit(-2, (141, 10), "MARINE")
    attack.advance(112, troops, [enemy], attack.motion.target)
    fresh = lings(6, (112, 10), start=40)
    attack.motion.send.reset_mock()
    assert not attack.stage(124, fresh, [enemy])
    assert set(orders(attack, "attack")) == {u.tag for u in fresh}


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
