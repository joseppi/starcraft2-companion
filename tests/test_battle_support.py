"""Participant observations, energy use and the squad's attention budget."""

from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from companion.opponents.tracker import FPS
from tools.replay_bots.battle_support import Scanner, consume, scan_reserve
from tools.replay_bots.pressure import Pressure


class Actor(Record):
    def __init__(self, kind, tag, *abilities, position=(10, 10), energy=0, flying=False):
        super().__init__(
            type_id=Record(name=kind),
            tag=tag,
            position=position,
            energy=energy,
            health=120,
            health_max=120,
            shield=0,
            health_percentage=1,
            weapon_cooldown=0,
            abilities=[Record(name=a) for a in abilities],
            casts=[],
            buffs=[],
            orders=[],
            is_idle=True,
            is_ready=True,
            is_flying=flying,
            is_transforming=False,
            is_armored=False,
            is_structure=False,
            order_target=None,
        )

    def __call__(self, action, target=None):
        self.casts.append((action.name, target))
        return True


def battle(race):
    home = Mock()
    home.towards.return_value = (10, 10)
    ai = Record(
        state=Record(game_loop=1000),
        unit_tags_received_action=set(),
        enemy_units=[],
        enemy_structures=[],
        all_own_units=[],
    )
    return Pressure(Record(ai=ai, home=home, target=(100, 100), send=Mock()), None, race)


def test_one_scan_is_kept_on_the_most_charged_orbital_and_responds_to_own_damage_late():
    m = battle("Terran")
    first = Actor("ORBITALCOMMAND", 1, "SCANNERSWEEP_SCAN", energy=35)
    second = Actor("ORBITALCOMMAND", 2, "SCANNERSWEEP_SCAN", energy=56)
    assert scan_reserve([first]) is None
    assert scan_reserve([first, second]) == 2
    m.ai.townhalls = Record(ready=[first, second])
    scout = Actor("MARINE", 3, position=(60, 42))
    scan = m.scanner
    scout.buffs = [Record(name="STIMPACK")]
    scan.hurt(1000, scout, 10)
    assert scan.hit is None
    scan.hurt(1000, scout, 18)
    assert not scan.reveal(m.ai, 1004, [])
    m.ai.unit_tags_received_action = {second.tag}
    assert not scan.reveal(m.ai, 1018, [])
    m.ai.unit_tags_received_action.clear()
    assert scan.reveal(m.ai, 1030, [])
    assert not first.casts
    assert second.casts == [("SCANNERSWEEP_SCAN", (60, 42))]
    scan.hurt(1040, scout, 40)
    assert not scan.reveal(m.ai, 1060, [])
    assert not scan.hit


def test_scan_is_skipped_when_fire_is_explained_detection_present_or_damage_is_stale():
    m = battle("Terran")
    orbital = Actor("ORBITALCOMMAND", 2, "SCANNERSWEEP_SCAN", energy=110)
    m.ai.townhalls = Record(ready=[orbital])
    scan = Scanner()
    worker = Actor("SCV", 1)
    scan.hurt(1000, worker, 20)
    assert not scan.reveal(m.ai, 1020, [Record(position=(11, 12), can_attack=True)])
    assert not scan.hit
    scan.hurt(1100, worker, 30)
    m.ai.all_own_units = [Actor("RAVEN", 11)]
    assert not scan.reveal(m.ai, 1120, [])
    m.ai.all_own_units.clear()
    scan.hurt(1200, worker, 30)
    assert not scan.reveal(m.ai, 1300, [])
    assert not orbital.casts


def test_consume_needs_low_energy_and_a_safe_healthy_nearby_base():
    m = battle("Zerg")
    unit = Actor("VIPER", 1, "VIPERCONSUMESTRUCTURE_VIPERCONSUME", flying=True, energy=140)
    base = Actor("HIVE", 2)
    base.health = 1600
    m.ai.townhalls = Record(ready=[base])
    assert not consume(m.ai, [unit], set(), [])
    unit.energy = 50
    assert not consume(m.ai, [unit], set(), [Record(position=(20, 20))])
    assert not consume(m.ai, [unit], {1}, [])
    base.health_percentage = 0.6
    assert not consume(m.ai, [unit], set(), [])
    base.health_percentage = 1
    assert consume(m.ai, [unit], set(), []) == unit.tag
    assert unit.casts == [("VIPERCONSUMESTRUCTURE_VIPERCONSUME", base)]


@pytest.mark.parametrize(
    "kind,channel", [("VIPER", "ViperConsumeStructure"), ("GHOST", "ChannelSnipe")]
)
def test_orders_do_not_cancel_a_channel(kind, channel):
    m = battle("Zerg" if kind == "VIPER" else "Terran")
    unit = Actor(kind, 1)
    unit.orders = [Record(ability=Record(link_name=channel))]
    m.orders(100, [unit], (100, 100), [])
    m.motion.send.assert_not_called()


def test_ghost_saves_emp_for_shields_and_energy_and_does_not_repeat_an_active_snipe():
    m = battle("Terran")
    ghost = Actor("GHOST", 1, "EMP_EMP", "EFFECT_GHOSTSNIPE")
    enemies = [Actor("ZERGLING", tag, position=(12, 12)) for tag in range(2, 6)]
    for e in enemies:
        e.is_biological = True
        e.health = e.health_max = 35
    assert not m.ability(ghost, enemies, enemies, [])
    victim = enemies[0]
    victim.health = victim.health_max = 200
    assert m.ability(ghost, enemies, enemies, [])
    assert ghost.casts[-1] == ("EFFECT_GHOSTSNIPE", victim)
    assert not m.ability(ghost, enemies, enemies, [])
    m.ai.state.game_loop += round(2 * FPS)
    assert m.ability(ghost, enemies, enemies, [])
    for e in enemies:
        e.energy = 85
    assert m.ability(ghost, enemies, enemies, [])
    assert ghost.casts[-1] == ("EMP_EMP", victim.position)


def test_viper_cloud_avoids_ground_allies_and_bomb_needs_a_cluster():
    m = battle("Zerg")
    viper = Actor(
        "VIPER", 1, "BLINDINGCLOUD_BLINDINGCLOUD", "PARASITICBOMB_PARASITICBOMB", flying=True
    )
    ranged = [Actor("MARINE", tag, position=(13, 12)) for tag in range(2, 5)]
    for e in ranged:
        e.ground_range = 5
    assert not m.ability(viper, ranged, ranged, [Actor("ROACH", 7, position=(14, 12))])
    assert m.ability(viper, ranged, ranged, [viper])
    assert viper.casts[-1] == ("BLINDINGCLOUD_BLINDINGCLOUD", (13, 12))
    air = [Actor("MUTALISK", i, flying=True, position=(10, y)) for i, y in enumerate((5, 10, 15))]
    assert not m.ability(viper, air, [], [])
    for unit in air:
        unit.position = (12, 12)
    assert m.ability(viper, air, [], [])
    assert viper.casts[-1] == ("PARASITICBOMB_PARASITICBOMB", air[0])


def test_feedback_timewarp_and_alignment_only_spend_one_special_order_per_decision():
    m = battle("Protoss")
    templar = Actor("HIGHTEMPLAR", 1, "FEEDBACK_FEEDBACK")
    ship = Actor("MOTHERSHIP", 2, "EFFECT_TIMEWARP", flying=True)
    ray = Actor("VOIDRAY", 3, "EFFECT_VOIDRAYPRISMATICALIGNMENT", flying=True)
    enemies = [Actor("GHOST", i, position=(13, 12)) for i in range(4, 7)]
    enemies[-1].energy = 140
    enemies[0].is_armored = True
    m.orders(100, [templar, ship, ray], (100, 100), enemies)
    assert templar.casts == [("FEEDBACK_FEEDBACK", enemies[-1])]
    assert not ship.casts and not ray.casts
    m.orders(115, [ship, ray], (100, 100), enemies)
    assert ship.casts == [("EFFECT_TIMEWARP", (13, 12))]
    m.orders(130, [ray], (100, 100), enemies)
    assert ray.casts == [("EFFECT_VOIDRAYPRISMATICALIGNMENT", None)]


def test_straggling_medivac_boosts_towards_the_army_not_away_from_it():
    m = battle("Terran")
    marine = Actor("MARINE", 1, position=(80, 80))
    support = Actor("MEDIVAC", 2, "EFFECT_MEDIVACIGNITEAFTERBURNERS", flying=True)
    support.is_moving = True
    support.order_target = (1, 1)
    m.orders(100, [marine, support], (100, 100), [])
    assert not support.casts
    support.order_target = marine.position
    m.orders(120, [marine, support], (100, 100), [])
    assert support.casts == [("EFFECT_MEDIVACIGNITEAFTERBURNERS", None)]
