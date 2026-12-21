"""Private Terran and Protoss field armies keep real fights going and abandon stalls."""

from unittest.mock import Mock

import pytest
import test_group_dispatch
from test_group_dispatch import reviewed
from test_zerg_squads import Tile, orders, unit

from companion.opponents.tracker import FPS
from tools.replay_bots import engagement
from tools.replay_bots.field_wave import FieldWave

motion = test_group_dispatch.motion
squad = test_group_dispatch.squad
RALLY = Tile((32, 10))
FRONT = Tile((106, 10))


@pytest.fixture(params=[("Terran", "MARINE"), ("Protoss", "STALKER")])
def attack(request, motion, monkeypatch):
    race, name = request.param
    groups = reviewed(motion, "Macro", race)
    ai = motion.ai
    ai.enemy_start_locations = [motion.target]
    ai.unit_tag_dict = {}
    motion.wave = FieldWave(ai, motion.emit)
    groups.stage.rally = RALLY
    groups.terran_rally = lambda *_: RALLY
    motion.exits = Mock(rally=Mock(return_value=RALLY))
    army = [unit(i, FRONT, name) for i in range(60)]
    ai.enemy_units = [unit(200 + i, (110, 10), "ROACH") for i in range(12)]
    simulator = Mock(return_value="VICTORY_CLOSE")
    monkeypatch.setattr(engagement, "simulate", simulator)
    assert groups.release(12000, army, army)
    groups.active = {u.tag for u in army}

    def tick(now, shoot=0, reserve=(), dead=()):
        free = army + list(reserve)
        ai.state.game_loop = now
        ai.state.dead_units = set(dead)
        ai.unit_tag_dict = {u.tag: u for u in free}
        for u in army:
            u.weapon_cooldown = shoot
        motion.wave.observe()
        motion.fight.reset_mock()
        motion.send.reset_mock()
        groups.direct(free)

    return groups, army, simulator, tick


def test_reinforce_a_productive_front_instead_of_reversing(attack):
    groups, army, _, tick = attack
    for now in range(12012, 14349, 12):
        tick(now, 8 if now % 24 else 0)
    reserves = [unit(400 + i, RALLY, army[0].type_id.name) for i in range(8)]
    for u in reserves:
        u.is_idle = True
    tick(14352, 9, reserves)
    motion = groups.motion
    assert motion.wave.started == 12000 and len(motion.wave.original) == 60
    assert groups.active == {u.tag for u in army + reserves}
    assert not orders(groups.stage, "move")
    motion.fight.assert_called_once_with(army + reserves, motion.target)
    tick(14364, 0, reserves)
    assert groups.active and not orders(groups.stage, "move")


def test_stim_historic_kills_and_a_stale_target_do_not_extend_a_stall(attack):
    groups, army, _, tick = attack
    groups.motion.wave.productive = True
    tick(12012, 8)
    tick(12024, 8)
    tick(12000 + round(22 * FPS), 8)
    assert not groups.active and not groups.motion.wave.active
    assert orders(groups.stage, "move") == {u.tag: RALLY for u in army}


def test_home_defense_interrupts_the_strongest_fight(attack):
    groups, army, _, tick = attack
    tick(12012, 8)
    threats = [unit(400 + i, (12, 10), "ZERGLING") for i in range(23)]
    assert groups.defend(12024, army, threats) == army
    assert not groups.active and not groups.motion.wave.active


def test_retreat_after_a_sustained_mismatch_not_one_prediction(attack):
    groups, army, forecast, tick = attack
    forecast.return_value = "LOSS_EMPHATIC"
    tick(12012, 8)
    assert groups.active
    tick(12048, 6)
    assert not groups.active and not groups.motion.wave.active
    assert len(orders(groups.stage, "move")) == len(army)


def test_close_loss_meets_incoming_group_on_a_safe_nearby_tile(attack):
    groups, army, forecast, tick = attack
    forecast.return_value = "LOSS_CLOSE"
    for u in army[-16:]:
        u.position = Tile((85, 10))
    tick(12012, 8)
    for u in army[-16:]:
        u.position = Tile((87, 10))
    tick(12024)
    goals = orders(groups.stage, "move")
    assert set(goals) == {u.tag for u in army}
    first = goals[army[0].tag]
    assert 85 <= first[0] < 100
    assert groups.active and groups.motion.wave.active
    forecast.return_value = "VICTORY_DECISIVE"
    for u in army:
        u.position = first
    tick(12060, 8)
    assert groups.active and groups.motion.fight.called
