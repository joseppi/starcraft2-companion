"""Private Macro follow-ups use only the visible local fight and assembled troops."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import test_zerg_squads
from test_zerg_squads import Tile, lings, orders, unit

from tools.replay_bots import engagement
from tools.replay_bots.committed_swarm import ReinforcementGroup
from tools.replay_bots.field_wave import FieldWave

squad = test_zerg_squads.squad
FRONT = Tile((108, 10))
RALLY = Tile((32, 10))


def start(squad, strategy="Macro", supply=200, reason="follow_up"):
    motion = squad.motion
    motion.groups = SimpleNamespace(strategy=strategy)
    motion.wave = Mock(engagement=None)
    motion.reserve_group = ReinforcementGroup()
    motion.committed_swarm = None
    squad.ai.supply_cap = 200
    squad.ai.supply_left = 200 - supply
    squad.rally = RALLY
    army = lings(183, FRONT)
    squad.ai.units = army
    squad.launch(11217, army, reason)
    return army


def turn(squad, now, army, reserves, visible):
    squad.ai.units = army + reserves
    squad.advance(now, army, visible, squad.motion.target)
    return squad.stage(now, reserves, visible, support=squad.motion.reserve_group)


@pytest.mark.parametrize(
    "strategy,supply,reason",
    [
        ("Pressure", 200, "follow_up"),
        ("All-in", 200, "follow_up"),
        ("Macro", 199, "follow_up"),
        ("Macro", 200, "opening"),
    ],
)
def test_exclusive_gate(squad, strategy, supply, reason):
    army = start(squad, strategy, supply, reason)
    turn(squad, 11505, army, [], [])
    assert squad.front is None


@pytest.mark.parametrize("count, losing", [(12, True), (20, False), (20, True)])
def test_max_takes_over_an_existing_reinforcement_group(squad, count, losing):
    army = start(squad, supply=199)
    waiting = lings(count, RALLY, 500)
    enemy = [unit(-2, (110, 10), "MARINE")]
    turn(squad, 11229, army, waiting, enemy)
    support = squad.motion.reserve_group
    assert len(support.batch) == count and not squad.front
    for u in waiting:
        u.position = support.goal.towards(RALLY, 1)
    squad.motion.send.reset_mock()
    squad.ai.supply_left = 0
    squad.ai.combat.outmatched = lambda *_: losing
    turn(squad, 11241, army, waiting, enemy)
    assert squad.front
    tags = {u.tag for u in waiting}
    if losing:
        assert not tags.intersection(orders(squad, "attack"))
        if count < 16:
            assert not support.batch
            assert tags <= orders(squad, "move").keys()
        return
    assert tags <= orders(squad, "attack").keys()
    assert squad.front.departures == 1
    for u in waiting:
        u.position = FRONT
    turn(squad, 11253, army, waiting, enemy)
    assert tags <= squad.tags and not support.batch


def test_four_cohesive_batches_join_without_recalling_front(squad):
    army = start(squad, supply=190)
    squad.ai.supply_left = 0
    visible = [unit(-2, (110, 10), "MARINE")]
    for index, count in enumerate([31, 24, 20, 16, 24]):
        now = 11877 + index * 300
        batch = lings(count, RALLY, 500 + index * 100)
        turn(squad, now, army, batch, visible)
        squad.ai.supply_left = 30
        if index == 4:
            assert not squad.motion.reserve_group.batch
            break
        for u in batch:
            u.position = Tile((98, 10))
        turn(squad, now + 240, army, batch, visible)
        assert all(orders(squad, "attack")[u.tag] == FRONT for u in batch)
        for u in batch:
            u.position = FRONT
        turn(squad, now + 288, army, batch, visible)
        assert all(u.tag in squad.tags for u in batch)
        army.extend(batch)
    assert squad.motion.wave.launch.call_count == 4
    assert not set(range(183)).intersection(orders(squad, "move"))


def test_no_small_stream_unsafe_route_or_blind_commit(squad):
    army = start(squad)
    batch = lings(20, RALLY, 500)
    turn(squad, 11505, army, batch[:15], [])
    assert not squad.motion.reserve_group.batch
    squad.path = lambda start, end: []
    turn(squad, 11517, army, batch, [])
    assert not squad.motion.reserve_group.batch
    squad.path = lambda start, end: [end]
    turn(squad, 11601, army, batch, [])
    assert len(squad.motion.reserve_group.batch) == 20
    for u in batch:
        u.position = Tile((98, 10))
    turn(squad, 11877, army, batch, [])
    assert not set(orders(squad, "attack")).intersection(range(500, 520))


def test_overlapping_waves_cancel_on_local_defeat_and_rebuild(squad):
    army = start(squad)
    visible = [unit(-2, (110, 10), "MARINE")]
    reserves = lings(31, RALLY, 500)
    turn(squad, 11757, army, reserves, [])
    reserves.extend(lings(24, RALLY, 600))
    turn(squad, 11925, army, reserves, visible)
    assert len(squad.motion.reserve_group.batch) == 55
    squad.ai.supply_left = 45
    turn(squad, 12225, army[:88], reserves, visible)
    assert len(squad.tags) == 88
    squad.ai.combat.outmatched = lambda own, enemies: True
    turn(squad, 12237, army[:88], reserves, visible)
    assert not squad.tags and not squad.motion.reserve_group.batch
    for u in army[:88]:
        assert orders(squad, "move")[u.tag] == RALLY
    assert not squad.stage(12400, reserves, [])
    fresh = lings(24, RALLY, 800)
    assert not squad.stage(12897, reserves, [])
    assert squad.stage(12909, reserves + fresh, []) == reserves + fresh


def test_catastrophic_losses_override_favorable_estimate(squad):
    army = start(squad)
    visible = [unit(-2, (110, 10), "MARINE")]
    turn(squad, 11877, army, [], visible)
    turn(squad, 12225, army[:40], [], visible)
    assert not squad.tags


def test_sudden_losses_end_the_push_even_when_local_estimate_is_favorable(squad):
    army = start(squad)
    visible = [unit(-2, (110, 10), "MARINE")]
    turn(squad, 11877, army, [], visible)
    turn(squad, 12177, army[:110], [], visible)
    turn(squad, 12201, army[:92], [], visible)
    turn(squad, 12225, army[:65], [], visible)
    assert not squad.tags


def test_new_batch_does_not_replace_front_strength_or_feed_stragglers(squad):
    army = start(squad)
    visible = [unit(-2, (110, 10), "MARINE")]
    batch = lings(20, RALLY, 500)
    turn(squad, 11757, army, batch, [])
    for u in batch[:16]:
        u.position = Tile((98, 10))
    turn(squad, 12045, army, batch, visible)
    assert squad.motion.reserve_group.batch == {u.tag for u in batch[:16]}
    assert not set(orders(squad, "attack")).intersection(u.tag for u in batch[16:])
    squad.ai.combat.outmatched = Mock(return_value=True)
    turn(squad, 12225, army[:88], batch, visible)
    assert len(squad.ai.combat.outmatched.call_args.args[0]) == 88
    assert not squad.tags and not squad.motion.reserve_group.batch


def observed(squad, monkeypatch):
    army = start(squad)
    ai = squad.ai
    ai.enemy_start_locations = [squad.motion.target]
    ai.combat.outmatched = Mock(side_effect=AssertionError("second simulation"))
    wave = squad.motion.wave = FieldWave(ai, squad.motion.emit)
    wave.launch(11217, army)
    outcome = Mock(return_value="WIN_CLOSE")
    monkeypatch.setattr(engagement, "simulate", outcome)
    return army, outcome


def step(squad, now, army, visible, reserves=()):
    ai = squad.ai
    ai.units = army + list(reserves)
    ai.unit_tags_received_action.clear()
    ai.unit_tag_dict = {u.tag: u for u in ai.units}
    ai.state.game_loop = now
    ai.enemy_units = visible
    squad.motion.wave.observe()
    squad.advance(now, ai.units, visible, squad.motion.target)
    # The worker excludes survivors already given a retreat order this frame.
    ai.unit_tags_received_action.update(u.tag for u in army if u.tag not in squad.tags)
    return squad.stage(now, list(reserves), visible, support=squad.motion.reserve_group)


def test_confirmed_fight_survives_a_sight_gap_and_an_old_deadline(squad, monkeypatch):
    army, _ = observed(squad, monkeypatch)
    visible = [unit(-2, (110, 10), "MARINE")]
    for j in range(31):
        now = 11229 + j * 12
        army = army[: 183 - round(105 * j / 30)]
        for u in army:
            u.weapon_cooldown = (u.tag + j) % 9
        step(squad, now, army, visible)
    # A missing snapshot after gradual losses should not reverse a winning army.
    step(squad, now + 12, army, [])
    assert len(squad.tags) == 78
    assert squad.front.viable
    for i in range(1, 120):
        for u in army:
            u.weapon_cooldown = (u.tag + i) % 9
        step(squad, now + i * 24, army, visible)
    assert len(squad.tags) == 78
    assert not orders(squad, "move")
    step(squad, now + 120 * 24 + 60, army, [])
    assert not squad.tags


def test_rejoin_a_screened_group_instead_of_crossing_the_map(squad, monkeypatch):
    army, forecast = observed(squad, monkeypatch)
    incoming = lings(40, RALLY, 500)
    enemy = [unit(-2, (110, 10), "MARINE")]
    step(squad, 11229, army, enemy, incoming)
    for u in incoming:
        u.position = Tile((82, 10))
    forecast.return_value = "LOSS_CLOSE"
    step(squad, 11253, army, enemy, incoming)
    for u in incoming:
        u.position = Tile((92, 10))
    step(squad, 11265, army, enemy, incoming)
    assert squad.meeting and not squad.tags
    assert squad.meeting.point == Tile((98, 10))
    assert {orders(squad, "move")[u.tag] for u in army} == {squad.meeting.point}
    for u in army + incoming:
        u.position = squad.meeting.point
    assert not step(squad, 11277, [], [], army + incoming)
    assert step(squad, 11445, [], [], army + incoming) == army + incoming


def test_unsafe_forward_meeting_falls_back_and_requires_replacements(squad, monkeypatch):
    army, forecast = observed(squad, monkeypatch)
    enemy = [unit(-2, (110, 10), "MARINE")]
    reserves = lings(30, RALLY, 500)
    step(squad, 11229, army, enemy, reserves)
    forecast.return_value = "LOSS_DECISIVE"
    for u in reserves:
        u.position = Tile((90, 10))
    enemy.append(unit(-3, (97, 10), "HELLION"))
    for now in (11253, 11277, 11289):
        step(squad, now, army, enemy, reserves)
    assert not squad.tags and not squad.meeting
    assert orders(squad, "move")[army[0].tag] == RALLY
    for u in army:
        u.position = RALLY
    # Reaching max again on the same roster cannot immediately replace losses.
    assert not squad.stage(11749, army, [])
    assert squad.stage(12024, army, []) == army


def test_two_checks_still_require_eighty_percent_of_the_same_wave(squad):
    army = start(squad)
    batch = lings(25, RALLY, 500)
    enemy = [unit(-2, (110, 10), "MARINE")]
    turn(squad, 11229, army, batch, enemy)
    for u in batch[:20]:
        u.position = Tile((98, 10))
    turn(squad, 11253, army, batch, enemy)
    for u in batch[:16]:
        u.position = FRONT
    turn(squad, 11277, army, batch, enemy)
    assert squad.tags == {u.tag for u in army}
    for u in batch[:20]:
        u.position = FRONT
    turn(squad, 11301, army, batch, enemy)
    assert squad.tags == {u.tag for u in army + batch[:20]}


@pytest.mark.parametrize("supply", [199, 200])
@pytest.mark.parametrize("closing", [False, True])
def test_outbound_group_stops_at_the_first_severe_reading(squad, monkeypatch, supply, closing):
    army, forecast = observed(squad, monkeypatch)
    squad.ai.supply_left = 200 - supply
    batch = lings(18, RALLY, 500)
    enemy = [unit(-2, (110, 10), "MARINE")]
    step(squad, 11229, army, enemy, batch)
    for u in batch:
        u.position = Tile((98, 10))
    if closing:
        step(squad, 11253, army, enemy, batch)
        assert all(u.tag in orders(squad, "attack") for u in batch)
    squad.motion.send.reset_mock()
    forecast.return_value = "LOSS_EMPHATIC"
    step(squad, 11277, army, enemy, batch)
    assert not {u.tag for u in batch}.intersection(squad.tags)
    assert not {u.tag for u in batch}.intersection(orders(squad, "attack"))
    assert {u.tag for u in batch} <= orders(squad, "stop").keys()
    assert len(squad.tags) == len(army)
    forecast.return_value = "VICTORY_CLOSE"
    step(squad, 11301, army, enemy, batch)
    assert all(u.tag in orders(squad, "attack") for u in batch)
