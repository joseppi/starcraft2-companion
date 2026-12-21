"""Use synthetic pins so the private openings never enter the test tree."""

from hashlib import sha256
from unittest.mock import Mock

import pytest
import test_group_dispatch
import test_zerg_squads
from test_zerg_squads import lings, unit

from companion.opponents.tickets import encode
from companion.opponents.tracker import FPS
from tools.replay_bots import committed_swarm, trial
from tools.replay_bots.committed_swarm import CommittedSwarm, ReinforcementGroup
from tools.replay_bots.player import group_strategy

plans = test_group_dispatch.plans
squad = test_zerg_squads.squad


@pytest.fixture
def mixed(plans, monkeypatch):
    plan = plans[0]
    plan.update(race="Zerg", style="Pressure", against="Zerg")
    plan["goals"] = [
        {"kind": "ROACH", "count": 12, "start": 900, "end": 1332},
        {"kind": "ZERGLING", "count": 16, "start": 1000, "end": 1384},
        {"kind": "BANELING", "count": 1, "start": 1500, "end": 1819},
    ]
    pin = sha256(b"committed-swarm-v1:" + encode(plan)).hexdigest()
    monkeypatch.setitem(committed_swarm.PINS, pin, "mixed")
    return plan


def test_review_and_full_plan_must_agree(mixed, plans, tmp_path):
    def review():
        return {"1": dict(test_group_dispatch.review(mixed), strategy="All-in")}

    seat = tmp_path / "1"
    session = {"stepped": True}
    assert group_strategy(seat, session, mixed) is None
    with pytest.raises(ValueError):
        trial.group_end(plans, 2, 4, 0, {"1": test_group_dispatch.review(mixed)}, 720)
    assert trial.group_end(plans, 2, 4, 0, review(), 720) == 16128
    trial.write_inputs(tmp_path, plans, None, {}, groups=review())
    assert group_strategy(seat, session, mixed) == "All-in"
    assert group_strategy(tmp_path / "2", session, plans[1]) is None
    mixed["goals"][0]["count"] += 1
    with pytest.raises(ValueError):
        trial.group_end(plans, 2, 4, 0, review(), 720)
    trial.write_inputs(tmp_path, plans, None, {}, groups=review())
    with pytest.raises(ValueError):
        group_strategy(seat, session, mixed)
    with pytest.raises(ValueError):
        CommittedSwarm(mixed)


def test_mixed_waits_one_cycle_and_keeps_the_baneling(mixed, squad):
    swarm = CommittedSwarm(mixed)
    group = lings(12) + [unit(i, name="ROACH") for i in range(20, 32)]
    group.extend([unit(40, name="RAVAGER"), unit(41, name="BANELING")])
    assert not swarm.release(431, group, group)
    assert not swarm.release(432, group[:-1], group)
    assert not swarm.release(432, group[:-1], group[:-1], morphing=True)
    assert not swarm.release(432, group, group + lings(18, start=80))
    assert not swarm.release(432, squad.stage(432, group, [unit(90, (14, 10))]), group)
    assert swarm.release(444, squad.stage(444, group, []), group)
    assert not swarm.release(900, lings(7), lings(7))
    assert swarm.release(900, lings(8), lings(8))


def test_warren_loss_does_not_stall_a_surviving_cohort(mixed):
    swarm = CommittedSwarm(mixed)
    army = lings(10)
    assert swarm.options({"SPAWNINGPOOL"}, army) == ["ZERGLING"]
    assert swarm.options({"SPAWNINGPOOL", "ROACHWARREN"}, army) == ["ROACH", "ZERGLING"]
    assert not swarm.release(432, army, army)
    assert swarm.release(720, army, army, morphing=True)


def test_only_replace_the_recorded_bane_from_spare_lings(mixed):
    swarm = CommittedSwarm(mixed)
    assert swarm.needs_bane(7, 0)
    assert not swarm.needs_bane(6, 0)
    assert not swarm.needs_bane(7, 1)


@pytest.mark.parametrize(("fast", "ranged"), [(16, 35), (47, 50)])
def test_packed_mixed_wave_keeps_moving_past_its_rally(mixed, squad, fast, ranged):
    squad.motion.committed_swarm = CommittedSwarm(mixed)
    army = lings(fast) + [unit(100 + i, name="ROACH") for i in range(ranged)]
    target = test_zerg_squads.launched(squad, army)
    # The bulk still fits in four tiles as the leading Lings round a corner.
    for i, u in enumerate(army):
        x = 8 if i < 7 else (i % 9 - 4) * 0.75
        u.position = test_zerg_squads.Tile((32 + x, 10 + (i // 9 - 5) * 0.6))
    squad.advance(112, army, [], target)
    assert len(test_zerg_squads.orders(squad, "attack")) == len(army)
    assert not test_zerg_squads.orders(squad, "move")
    assert squad.split is None


def test_lings_cannot_leave_the_ranged_line_behind(mixed, squad):
    squad.motion.committed_swarm = CommittedSwarm(mixed)
    army = lings(80) + [unit(100 + i, name="ROACH") for i in range(14)]
    target = test_zerg_squads.launched(squad, army)
    for u in army[:80]:
        u.position = test_zerg_squads.Tile((55, 10))
    squad.advance(112, army, [], target)
    squad.motion.send.reset_mock()
    squad.advance(208, army, [], target)
    assert not test_zerg_squads.orders(squad, "attack")
    assert len(test_zerg_squads.orders(squad, "move")) == len(army)


def test_speed_variant_only_selects_follow_up_batches(mixed, monkeypatch):
    monkeypatch.setattr(committed_swarm, "variant", lambda plan: "speed")
    swarm = CommittedSwarm(mixed)
    assert not swarm.mixed
    assert not swarm.needs_bane(30, 0)
    assert swarm.options({"SPAWNINGPOOL", "ROACHWARREN"}, lings(16)) == ["ZERGLING"]
    assert not swarm.release(0, lings(2), lings(20))
    assert swarm.release(0, lings(16), lings(16))


def test_follow_up_waits_briefly_for_the_rest_of_the_army(mixed):
    swarm = CommittedSwarm(mixed)
    swarm.first = False
    army = lings(80)
    assert not swarm.release(100, army[:47], army)
    assert not swarm.release(160, army[:63], army)
    assert swarm.release(172, army[:64], army)
    # Each launch gets its own wait. Losing the rally restarts it too.
    assert not swarm.release(600, army[:47], army)
    assert not swarm.release(720, [], army)
    assert not swarm.release(780, army[:47], army)
    assert swarm.release(780 + round(6 * FPS), army[:47], army)


def test_unreviewed_reserves_hold_the_rally_during_an_attack(squad):
    reserves = lings(20, start=30)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "follow_up")
    squad.anchor = unit(80, (100, 10)).position
    assert not squad.stage(12, reserves, [])
    assert squad.tags == set(range(12))
    assert not test_zerg_squads.orders(squad, "attack")
    assert set(test_zerg_squads.orders(squad, "move").values()) <= {squad.rally}


def test_active_front_adds_only_a_cohesive_batch(squad):
    from tools.replay_bots.field_wave import FieldWave

    support = ReinforcementGroup()
    original = lings(12, (100, 10))
    reserves = lings(10, start=20)
    squad.rally = reserves[0].position
    squad.launch(0, original, "committed_swarm")
    squad.anchor = original[0].position
    wave = squad.motion.wave = FieldWave(squad.ai, squad.motion.emit)
    wave.launch(0, original)
    squad.stage(12, reserves[:7], [], support=support)
    assert not support.batch
    squad.stage(24, reserves, [], support=support)
    assert len(support.batch) == 10 and len(squad.tags) == 12
    assert support.goal == (92, 10)
    for u in reserves[:7]:
        u.position = support.goal
    squad.stage(36, reserves, [], support=support)
    assert not test_zerg_squads.orders(squad, "attack")
    reserves[7].position = support.goal
    squad.stage(48, reserves, [], support=support)
    assert len(test_zerg_squads.orders(squad, "attack")) == 8
    for u in reserves[:8]:
        u.position = squad.anchor
    squad.stage(60, reserves, [], support=support)
    assert not support.batch
    assert squad.tags == set(range(12)) | set(range(20, 28))
    assert squad.initial == 20
    assert wave.original == set(range(12))
    assert set(wave.cooldowns) == squad.tags


def test_two_checkpoints_use_one_reinforcement_cohort(squad):
    from tools.replay_bots.field_wave import FieldWave

    support = ReinforcementGroup()
    original = lings(12, (100, 10))
    reserves = lings(20, start=30)
    squad.rally = reserves[0].position
    squad.launch(0, original, "opening")
    squad.anchor = original[0].position
    wave = squad.motion.wave = FieldWave(squad.ai, squad.motion.emit)
    wave.launch(0, original)
    squad.stage(12, reserves, [], support=support)
    for u in reserves[:16]:
        u.position = support.goal
    squad.stage(24, reserves, [], support=support)
    assert len(support.batch) == 20 and len(support.closing) == 16
    for u in reserves[:13]:
        u.position = squad.anchor
    squad.stage(36, reserves, [], support=support)
    assert len(squad.tags) == 12 and len(support.batch) == 20
    for u in reserves[13:16]:
        u.position = squad.anchor
    squad.stage(48, reserves, [], support=support)
    assert len(squad.tags) == 28 and not support.batch
    assert wave.original == set(range(12))


def test_no_safe_rally_cancels_the_outbound_order_once(squad):
    support = ReinforcementGroup()
    reserves = lings(10, start=20)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "opening")
    squad.anchor = unit(80, (100, 10)).position
    squad.stage(12, reserves, [], support=support)
    assert support.batch
    squad.motion.send.reset_mock()
    squad.ai.mediator.is_position_safe = lambda **kw: False
    squad.stage(24, reserves, [], support=support)
    assert not support.batch and squad.rally is None
    squad.stage(36, reserves, [], support=support)
    assert set(test_zerg_squads.orders(squad, "stop")) == set(range(20, 30))
    assert squad.motion.send.call_count == 10


def test_temporary_commands_do_not_reduce_the_departure_count(squad):
    support = ReinforcementGroup()
    reserves = lings(20, start=30)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "opening")
    squad.anchor = unit(80, (100, 10)).position
    squad.stage(12, reserves, [], support=support)
    squad.ai.unit_tags_received_action = {u.tag for u in reserves[13:]}
    for u in reserves[:13]:
        u.position = squad.anchor
    squad.stage(24, reserves[:13], [], support=support)
    assert len(support.batch) == 20 and len(squad.tags) == 12
    squad.ai.unit_tags_received_action = set(support.batch)
    squad.stage(36, [], [], support=support)
    assert len(support.batch) == 20


def test_more_replacements_than_originals_do_not_reverse_the_attack(squad):
    from tools.replay_bots.field_wave import FieldWave

    original = [unit(i, (102 + i % 4, 8.5 + i // 4)) for i in range(16)]
    reserves = [unit(20 + i, (98 + i % 4, 7.5 + i // 4)) for i in range(24)]
    squad.rally = unit(90).position
    squad.launch(0, original, "opening")
    wave = squad.motion.wave = FieldWave(squad.ai, squad.motion.emit)
    wave.launch(0, original)
    squad.join(12, reserves)
    for i, u in enumerate(original):
        u.position = test_zerg_squads.Tile((104.5 + i % 4, 8.5 + i // 4))
    squad.advance(24, original + reserves, [], squad.motion.target)
    assert not test_zerg_squads.orders(squad, "move")
    commands = test_zerg_squads.orders(squad, "attack")
    assert all(commands[u.tag] == squad.motion.target for u in original)
    assert all(commands[u.tag][0] > u.position[0] for u in reserves)
    for u in reserves:
        u.position = original[0].position
    squad.advance(36, original + reserves, [], squad.motion.target)
    assert not squad.vanguard and len(squad.tags) == 40


@pytest.mark.parametrize("reason", ["threat", "collapse", "loss", "timeout", "unsafe"])
def test_reserves_leave_transit(squad, reason):
    support = ReinforcementGroup()
    reserves = lings(8, start=20)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "opening")
    squad.anchor = unit(80, (100, 10)).position
    squad.stage(12, reserves, [], support=support)
    assert len(support.batch) == 8
    threats = []
    if reason == "threat":
        threats = [unit(90, (14, 10))]
    elif reason == "collapse":
        squad.tags.clear()
    elif reason == "loss":
        reserves.pop()
    elif reason == "unsafe":
        squad.ai.mediator.is_position_safe = lambda **kw: kw["position"][0] < 80
    for u in reserves:
        u.position = unit(81, (46, 10)).position
    squad.motion.send.reset_mock()
    squad.stage(900 if reason == "timeout" else 24, reserves, threats, support=support)
    assert not support.batch
    assert all(p[0] < 46 for p in test_zerg_squads.orders(squad, "move").values())
    assert squad.motion.send.call_count == len(reserves)


def test_no_route_or_home_front_does_not_feed(squad):
    support = ReinforcementGroup()
    reserves = lings(10, start=20)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "opening")
    squad.stage(12, reserves, [], support=support)
    assert not support.batch
    squad.anchor = unit(80, (100, 10)).position
    path = squad.ai.mediator.find_raw_path
    path.side_effect = lambda **kw: []
    for loop in (24, 36, 48):
        squad.stage(loop, reserves, [], support=support)
    assert not support.batch
    assert path.call_count == 1


def test_obstructed_approach_and_early_collapse(squad):
    support = ReinforcementGroup()
    reserves = lings(8, start=20)
    squad.rally = reserves[0].position
    squad.launch(0, lings(12), "opening")
    squad.anchor = unit(80, (100, 10)).position
    squad.ai.in_pathing_grid = lambda p: p != (92, 10)
    squad.stage(12, reserves, [], support=support)
    assert support.goal == (88, 10)
    squad.tags.clear()
    squad.motion.send.reset_mock()
    assert not squad.stage(24, reserves, [], support=support)
    assert test_zerg_squads.orders(squad, "move") == {u.tag: squad.rally for u in reserves}


def withdrawing_army(mixed, squad):
    motion = squad.motion
    motion.committed_swarm = CommittedSwarm(mixed)
    support = motion.reserve_group = ReinforcementGroup()
    group = lings(40, (120, 10))
    squad.rally = unit(90).position
    squad.launch(0, group, "committed_swarm")
    squad.anchor = unit(300, (108, 10)).position
    batch = lings(16, start=100)
    support.reinforce(squad, 24, batch)
    assert support.goal == (100, 10)
    motion.send.reset_mock()
    return group[:16], batch, support


def test_regroup_cancels_the_old_attack_for_guards_at_the_meeting(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    guards = batch[:6]
    support.closing = {u.tag for u in guards}
    for u in guards:
        u.position = support.goal
    squad.advance(48, survivors, [], squad.motion.target)
    squad.motion.send.reset_mock()
    assert not squad.stage(60, survivors + batch, [], support=support)
    assert all(test_zerg_squads.orders(squad, "move").get(u.tag) == support.goal for u in guards)
    squad.motion.send.reset_mock()
    assert not squad.stage(72, survivors + batch, [], support=support)
    assert not set(test_zerg_squads.orders(squad, "move")) & {u.tag for u in guards}


def test_regroup_checks_the_main_batch_when_a_straggler_takes_a_safe_route(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    squad.advance(48, survivors, [], squad.motion.target)
    for u in batch:
        u.position = (58, 10)
    batch[-1].position = (50, 32)
    ambush = unit(-100, (79, 10), "SIEGETANKSIEGED")
    ambush.ground_range = 13

    def roads(start, target, **_):
        return [(79, start[1]), target]

    squad.ai.mediator.find_raw_path.side_effect = roads
    squad.motion.send.reset_mock()
    assert not squad.stage(60, survivors + batch, [ambush], support=support)
    assert not squad.meeting
    assert squad.motion.emit.call_args.kwargs["reason"] == "route"
    assert set(test_zerg_squads.orders(squad, "move").values()) == {squad.rally}


def test_regroup_rechecks_the_reinforcement_route_from_the_last_runner(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    squad.advance(48, survivors, [], squad.motion.target)
    assert not squad.stage(60, survivors + batch, [], support=support)
    assert squad.meeting
    squad.motion.send.reset_mock()
    for u in batch[:-1]:
        u.position = support.goal
    ambush = unit(-100, (70, 10), "SIEGETANKSIEGED")
    ambush.ground_range = 13
    squad.ai.mediator.find_raw_path.side_effect = lambda **kw: [ambush.position, kw["target"]]
    assert not squad.stage(96, survivors + batch, [ambush], support=support)
    assert not squad.meeting
    assert squad.motion.emit.call_args.kwargs["reason"] == "route"
    assert set(test_zerg_squads.orders(squad, "move").values()) == {squad.rally}


def test_regroup_stops_busy_survivors_next_turn_if_home_is_cut(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    squad.advance(48, survivors, [], squad.motion.target)
    squad.ai.mediator.is_position_safe = lambda **kw: kw["position"][0] > 70
    enemy = unit(-4, (13, 10), "MARINE")
    squad.ai.unit_tags_received_action = {u.tag for u in survivors}
    assert not squad.stage(48, batch, [enemy], support=support)
    assert not squad.meeting
    squad.ai.unit_tags_received_action.clear()
    squad.motion.send.reset_mock()
    assert not squad.stage(60, survivors + batch, [enemy], support=support)
    assert set(test_zerg_squads.orders(squad, "stop")) == {u.tag for u in survivors}
    squad.motion.send.reset_mock()
    squad.stage(72, survivors + batch, [enemy], support=support)
    assert not test_zerg_squads.orders(squad, "stop")


def test_regroup_waits_for_the_slow_roaches_in_both_groups(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    squad.advance(48, survivors, [], squad.motion.target)
    for team in (survivors, batch):
        for u in team[:-3]:
            u.position = support.goal
        for u in team[-3:]:
            u.type_id = unit(-1, name="ROACH").type_id
    troops = survivors + batch
    assert not squad.stage(360, troops, [], support=support)
    for u in troops:
        u.position = support.goal
    assert squad.stage(384, troops, [], support=support) == troops


def test_an_assembled_forward_wave_does_not_wait_for_home_production(mixed):
    swarm = CommittedSwarm(mixed)
    swarm.first = False
    troops = lings(62)
    assert not swarm.release(300, troops[:34], troops)
    assert swarm.release(312, troops[:34], troops, forward=True)
    assert not swarm.release(324, [], troops, forward=True)
    assert not swarm.release(336, troops[:34], troops)


def test_regroup_with_an_outbound_batch_and_leave_no_solo_runners(mixed, squad):
    survivors, batch, support = withdrawing_army(mixed, squad)
    enemy = unit(-2, (122, 10), "MARINE")
    squad.advance(48, survivors, [enemy], squad.motion.target)
    assert not squad.tags
    assert set(test_zerg_squads.orders(squad, "move").values()) == {(100, 10)}
    home = squad.rally
    troops = survivors + batch
    late = unit(300, (19, 10))
    # A new Ling waits at home. No release without both cohorts.
    for u in survivors:
        u.position = support.goal
    squad.motion.send.reset_mock()
    assert not squad.stage(360, troops + [late], [], support=support)
    orders = test_zerg_squads.orders(squad, "move")
    assert orders.pop(late.tag) == home
    assert set(orders) == {u.tag for u in batch}
    for u in batch:
        u.position = support.goal
    ready = squad.stage(372, troops + [late], [], support=support)
    assert ready == troops
    squad.launch(372, ready, "committed_swarm")
    assert squad.anchor == support.goal
    assert squad.rally == home
    assert squad.motion.emit.call_args.kwargs["rally"] == support.goal
    assert squad.motion.emit.call_args.kwargs["spread"] == 0
    assert not support.batch
    assert not squad.stage(384, [late], [], support=support)


@pytest.mark.parametrize("reason", ["macro", "weak", "scattered", "blocked", "danger", "short"])
def test_regroup_only_behind_a_safe_committed_front(mixed, squad, reason):
    survivors, batch, support = withdrawing_army(mixed, squad)
    visible = []
    if reason == "macro":
        squad.motion.committed_swarm = None
    elif reason == "weak":
        for u in survivors:
            u.health_percentage = 0.2
    elif reason == "scattered":
        support.goal = unit(80, (60, 10)).position
    elif reason == "blocked":
        squad.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    elif reason == "danger":
        visible.append(unit(-3, (100, 10), "SIEGETANKSIEGED"))
        visible[0].ground_range = 13
    else:
        support.batch = {u.tag for u in batch[:7]}
    squad.advance(48, survivors, visible, squad.motion.target)
    assert not squad.tags
    assert set(test_zerg_squads.orders(squad, "move").values()) == {squad.rally}


@pytest.mark.parametrize("reason", ["timeout", "ambush", "cut", "lost", "home"])
def test_cancel_forward_regroup_as_soon_as_safety_changes(mixed, squad, reason):
    survivors, batch, support = withdrawing_army(mixed, squad)
    squad.advance(48, survivors, [], squad.motion.target)
    assert set(test_zerg_squads.orders(squad, "move").values()) == {support.goal}
    squad.motion.send.reset_mock()
    now = 60
    visible = []
    if reason == "timeout":
        now += round(36 * FPS)
    elif reason == "ambush":
        visible.append(unit(-2, (103, 10), "HELLION"))
    elif reason == "cut":
        squad.ai.in_pathing_grid = lambda p: p != support.goal
    elif reason == "lost":
        batch = batch[:5]
    else:
        visible.append(unit(-2, (11, 10), "MARINE"))
    assert not squad.stage(now, survivors + batch, visible, support=support)
    assert all(test_zerg_squads.orders(squad, "move")[u.tag] == squad.rally for u in survivors)
    assert not support.batch


def test_a_successful_all_in_keeps_the_front_for_one_short_window(mixed, squad):
    squad.motion.committed_swarm = CommittedSwarm(mixed)
    squad.rally = unit(90).position
    group = lings(108, (110, 10))
    squad.launch(0, group, "committed_swarm")
    squad.motion.wave = Mock()
    extra = lings(19, (110, 10), start=200)
    squad.join(24, extra)
    survivors = group[:44] + extra[:17]
    for u in survivors[:15]:
        u.weapon_cooldown = 5
    outbound = lings(28, (80, 10), start=300)
    enemy = unit(-2, (112, 10), "SCV")
    squad.advance(48, survivors + outbound, [enemy], squad.motion.target)
    assert squad.tags == {u.tag for u in survivors}
    assert set(test_zerg_squads.orders(squad, "attack")) == squad.tags
    assert squad.ai.event.call_args.kwargs["phase"] == "press"
    # More units arriving cannot buy another window or contribute to the old volley.
    squad.join(60, outbound[:8])
    squad.advance(60, survivors, [enemy], squad.motion.target)
    assert squad.tags
    squad.advance(48 + round(4 * FPS), survivors, [enemy], squad.motion.target)
    assert not squad.tags
    assert squad.ai.event.call_args.kwargs["reason"] == "losses"


@pytest.mark.parametrize("condition", ["attacking", "ordinary", "idle", "remote", "overmatched"])
def test_elapsed_time_does_not_recall_an_all_in_still_destroying_production(
    mixed, squad, condition
):
    if condition != "ordinary":
        squad.motion.committed_swarm = CommittedSwarm(mixed)
    group = lings(64, (110, 10))
    squad.rally = unit(90).position
    squad.launch(0, group, "committed_swarm")
    if condition == "overmatched":
        squad.ai.combat.outmatched = lambda *_: True
    if condition != "idle":
        for u in group[:21]:
            u.weapon_cooldown = 5
            if condition == "remote":
                u.position = (20, 10)
    building = unit(-2, (112, 10), "BARRACKS")
    now = round(100 * FPS)
    squad.advance(now, group, [building], squad.motion.target)
    if condition != "attacking":
        assert not squad.tags
        return
    assert set(test_zerg_squads.orders(squad, "attack")) == squad.tags == {u.tag for u in group}
    assert squad.press_until is None
    for u in group:
        u.weapon_cooldown = 0
    squad.advance(now + round(5 * FPS), group, [building], squad.motion.target)
    assert not squad.tags
    assert squad.motion.emit.call_args.kwargs["reason"] == "stalled"


@pytest.mark.parametrize("reason", ["ordinary", "scattered", "collapse", "weak", "injured", "home"])
def test_a_lost_fight_still_breaks_off_at_half_strength(mixed, squad, reason):
    if reason != "ordinary":
        squad.motion.committed_swarm = CommittedSwarm(mixed)
    troops = lings(76, (110, 10))
    squad.rally = unit(90).position
    squad.launch(0, troops, "committed_swarm")
    fighters = troops[:34]
    for u in fighters[: 1 if reason == "collapse" else 15]:
        u.weapon_cooldown = 5
    enemy = unit(-2, (111, 10), "MARINE")
    if reason == "scattered":
        for u in fighters[:15]:
            u.position = unit(90, (80, 10)).position
    if reason == "weak":
        squad.ai.combat.outmatched = lambda *_: True
    if reason == "home":
        for u in fighters + [enemy]:
            u.position = squad.rally
    if reason == "injured":
        for u in fighters:
            u.health_percentage = 0.3
    squad.advance(48, fighters, [enemy], squad.motion.target)
    assert not squad.tags
    assert not test_zerg_squads.orders(squad, "attack")


def test_healthy_stragglers_cannot_prop_up_a_wounded_front(mixed, squad):
    squad.motion.committed_swarm = CommittedSwarm(mixed)
    squad.rally = unit(90).position
    group = lings(40, (110, 10))
    squad.launch(0, group, "committed_swarm")
    for u in group[:10]:
        u.health_percentage = 0.2
        u.weapon_cooldown = 5
    for u in group[10:20]:
        u.position = unit(90, (80, 10)).position
    squad.advance(48, group[:20], [unit(-2, (112, 10), "SCV")], squad.motion.target)
    assert not squad.tags
    assert squad.press_until is None


def test_losing_vision_ends_the_extension_immediately(mixed, squad):
    squad.motion.committed_swarm = CommittedSwarm(mixed)
    troops = lings(32, (110, 10))
    squad.rally = unit(90).position
    squad.launch(0, troops, "committed_swarm")
    for u in troops[:12]:
        u.weapon_cooldown = 5
    squad.advance(24, troops[:15], [unit(-1, (110, 12), "SCV")], squad.motion.target)
    assert squad.tags
    squad.advance(36, troops[:15], [], squad.motion.target)
    assert not squad.tags
