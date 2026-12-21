"""Observed contact and pressure outcomes must not follow from dispatch alone."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_zerg_squads import Tile, unit

from tools.replay_bots.field_wave import FieldWave


@pytest.fixture
def wave():
    ai = SimpleNamespace(
        state=SimpleNamespace(game_loop=100, dead_units=set()),
        start_location=Tile((0, 0)),
        enemy_start_locations=[Tile((100, 0))],
        enemy_units=[],
        enemy_structures=[],
        unit_tag_dict={},
    )
    wave = FieldWave(ai, Mock())
    army = [unit(i, (20, 2), "MARINE") for i in range(1, 5)]
    army.append(unit(5, (20, 2), "MEDIVAC"))
    ai.unit_tag_dict.update((u.tag, u) for u in army)
    wave.launch(100, army)
    return wave


def test_order_alone_is_neither_arrival_nor_damage(wave):
    wave.observe()
    assert wave.active and wave.contact is None
    wave.ai.state.dead_units = {1, 2, 3, 4}
    wave.observe()
    assert not wave.active and wave.failures == 1
    report = wave.emit.call_args.kwargs
    assert report["intended"] == 4 and report["lost_before_contact"] == 4
    assert report["crossed"] == report["arrived"] == report["engaged"] == 0
    assert report["spread"] is None
    wave.finish(150, "timeout")
    assert wave.failures == 1


def test_first_four_seconds_and_weapon_spread_are_separate(wave):
    ai = wave.ai
    ai.enemy_units = [unit(90, (85, 2), "ZERGLING")]
    for tag, loop in enumerate((180, 192, 299), 1):
        ai.unit_tag_dict[tag].position = Tile((82, 2))
        ai.unit_tag_dict[tag].weapon_cooldown = 10
        ai.state.game_loop = loop
        wave.observe()
    wave.finish(340, "timeout")
    report = wave.emit.call_args.kwargs
    assert report["contact"] == 180
    assert report["arrived"] == 2 and report["crossed"] == 3
    assert report["arrival_spread"] == 119
    assert report["engaged"] == 3 and report["spread"] == 119
    assert not report["productive"]


def test_distant_originals_are_separate_fights(wave):
    ai = wave.ai
    ai.unit_tag_dict[1].position = Tile((82, 2))
    ai.unit_tag_dict[2].position = Tile((82, 72))
    ai.enemy_units = [unit(90, (84, 2), "SCV"), unit(91, (84, 72), "SCV")]
    wave.observe()
    wave.finish(150, "timeout")
    report = wave.emit.call_args.kwargs
    assert report["crossed"] == 2 and report["arrived"] == 1
    assert report["arrival_spread"] == 0 and report["spread"] is None


def test_reinforcements_cannot_start_a_fight_or_credit_a_distant_fight(wave):
    ai = wave.ai
    wave.failures = 1
    extra = unit(9, (82, 72), "MARINE")
    ai.unit_tag_dict[9] = extra
    wave.launch(110, [extra])
    ai.state.game_loop = 120
    ai.enemy_units = [unit(tag, (84, 72), "SCV") for tag in range(90, 93)]
    wave.observe()
    assert wave.contact is None
    ai.state.game_loop = 124
    ai.unit_tag_dict[1].position = Tile((82, 2))
    ai.enemy_units.append(unit(93, (84, 2), "SCV"))
    wave.observe()
    ai.state.game_loop = 128
    ai.enemy_units.clear()
    ai.state.dead_units = {90, 91, 92}
    wave.observe()
    wave.finish(150, "withdraw")
    report = wave.emit.call_args.kwargs
    assert report["contact"] == 124 and report["kills"] == []
    assert report["failures"] == 2


def test_deaths_in_the_contact_observation_have_unknown_order(wave):
    ai = wave.ai
    ai.state.dead_units = {2}
    wave.observe()
    ai.state.game_loop += 4
    ai.state.dead_units = {3}
    ai.unit_tag_dict[1].position = Tile((82, 2))
    ai.enemy_units = [unit(90, (84, 2), "SCV")]
    wave.observe()
    ai.state.game_loop += 4
    ai.state.dead_units = {4}
    wave.observe()
    wave.finish(150, "timeout")
    report = wave.emit.call_args.kwargs
    assert report["lost_before_contact"] == report["lost_at_contact"] == 1


def test_reinforcements_do_not_rewrite_the_start_or_inflate_the_first_wave(wave):
    extra = unit(9, (50, 2), "MARINE")
    wave.ai.unit_tag_dict[9] = extra
    wave.launch(150, [extra])
    assert wave.started == 100
    wave.finish(200, "timeout")
    assert wave.emit.call_args.kwargs["intended"] == 4
    assert wave.emit.call_args.kwargs["reinforcements"] == 1
    wave.launch(300, [extra])
    wave.finish(400, "timeout")
    assert wave.failures == 2


def test_fog_lost_vision_and_home_defense_do_not_decide_pressure(wave):
    ai = wave.ai
    ai.enemy_units = [unit(i, (21, 2), "SCV") for i in range(90, 94)]
    wave.observe()
    for enemy in ai.enemy_units:
        enemy.position = Tile((80, 2))
        enemy.is_memory = True
    ai.unit_tag_dict[1].position = Tile((78, 2))
    wave.observe()
    assert wave.contact is None
    for enemy in ai.enemy_units:
        enemy.is_memory = False
    wave.observe()
    ai.enemy_units.clear()
    ai.state.game_loop += 50
    ai.state.dead_units = set(range(90, 94))
    wave.observe()
    assert not wave.productive
    wave.finish(200, "defense")
    assert wave.failures == 0


def test_observed_worker_losses_reset_consecutive_failures(wave):
    ai = wave.ai
    wave.failures = 1
    ai.unit_tag_dict[1].position = Tile((81, 2))
    ai.enemy_units = [unit(i, (84, 2), "SCV") for i in range(90, 93)]
    wave.observe()
    ai.enemy_units.clear()
    ai.state.dead_units = {90, 91}
    ai.state.game_loop += 4
    wave.observe()
    assert not wave.productive
    ai.state.dead_units = {92}
    ai.state.game_loop += 4
    wave.observe()
    assert wave.productive
    wave.finish(250, "timeout")
    assert wave.failures == 0


def test_original_fire_anywhere_is_separate_from_the_fixed_contact_disk(wave):
    ai = wave.ai
    ai.state.game_loop = 120
    extra = unit(9, (80, 80), "MARINE")
    ai.unit_tag_dict[9] = extra
    wave.launch(110, [extra])
    ai.unit_tag_dict[1].weapon_cooldown = extra.weapon_cooldown = 8
    wave.observe()
    ai.state.game_loop = 145
    ai.unit_tag_dict[2].position = Tile((82, 2))
    ai.enemy_units = [unit(90, (83, 2), "SCV")]
    wave.observe()
    # The first marine moves on to fight on the far side of the map, well
    # outside the original radius. A second original fighter fires with it.
    ai.state.game_loop = 201
    for tag in (1, 3):
        ai.unit_tag_dict[tag].position = Tile((80, 45))
        ai.unit_tag_dict[tag].weapon_cooldown = 12
    wave.observe()
    wave.finish(240, "withdraw")
    report = wave.emit.call_args.kwargs
    assert report["first_fire"] == 120
    assert report["fired"] == 2 and report["fire_spread"] == 81
    assert report["fired_home"] == 1 and report["fired_away"] == 2
    assert report["arrived"] == 1 and report["engaged"] == 0
    assert report["kills"] == [] and not report["productive"]
    wave.launch(250, [extra])
    wave.observe()
    wave.finish(260, "timeout")
    report = wave.emit.call_args.kwargs
    assert report["first_fire"] is None and report["fire_spread"] is None
    assert report["fired_home"] == report["fired_away"] == report["fired"] == 0
