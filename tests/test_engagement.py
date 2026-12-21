"""A moving front is independent of the first scored contact and the game limit."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_zerg_squads import Tile, unit

from tools.replay_bots import engagement
from tools.replay_bots.field_wave import FieldWave


@pytest.fixture
def scenario(monkeypatch):
    army = [unit(i, (100, 10), "MARINE") for i in range(24)]
    enemies = [unit(100 + i, (104, 10), "STALKER") for i in range(8)]
    ai = SimpleNamespace(
        enemy_units=enemies,
        enemy_structures=[],
        unit_tag_dict={u.tag: u for u in army},
        start_location=Tile((10, 10)),
        enemy_start_locations=[Tile((135, 10))],
        state=SimpleNamespace(game_loop=100, dead_units=set()),
    )
    wave = FieldWave(ai, Mock())
    wave.launch(100, army)
    simulator = Mock(return_value="VICTORY_CLOSE")
    monkeypatch.setattr(engagement, "simulate", simulator)

    def test_at(now, *, fire=0, home=(), route=(), deaths=()):
        for i, u in enumerate(army):
            u.weapon_cooldown = fire if i < 10 else 0
        ai.state.game_loop = now
        ai.state.dead_units = set(deaths)
        wave.observe()
        return wave.engagement.assess(
            now,
            army[0].position,
            army,
            army + list(home) + list(route),
            enemies,
            {u.tag for u in route},
        )

    return army, enemies, wave, simulator, test_at


@pytest.mark.parametrize("kind", ["MARINE", "STALKER", "ZERGLING"])
def test_winning_after_105_seconds_requires_fresh_evidence(scenario, kind):
    army, enemies, wave, _simulate, tick = scenario
    for u in army:
        u.type_id.name = kind
    tick(2425)
    assert tick(2449, fire=8).action == "press"
    assert tick(2461).action == "press"  # between shots
    assert wave.started == 100
    enemies.clear()
    assert tick(2473).action == "press"
    assert tick(2561).action == "advance"
    wave.productive = True
    assert tick(3041).action == "stalled"


def test_real_progress_beats_age_but_not_lateral_motion(scenario):
    army, enemies, _wave, _, tick = scenario
    enemies.clear()
    tick(2300)
    for u in army:
        u.position = Tile((108, 10))
    assert tick(2453).action == "advance"
    for u in army:
        u.position = Tile((107, 14))
    assert tick(3001).action == "stalled"


def test_unsupported_and_hidden_targets_do_not_turn_into_predictions(scenario):
    _army, enemies, _, simulate, tick = scenario
    enemies[0].is_memory = True
    enemies[1].is_hallucination = True
    enemies[2].is_visible = False
    enemies[3].can_be_attacked = False
    enemies[4].position = Tile((10, 12))
    enemies[5].type_id.name = "PROBE"
    enemies[6].type_id.name = "MEDIVAC"
    enemies[7].can_attack_ground = False
    assert tick(100).action == "advance"
    simulate.assert_not_called()
    enemies[7].can_attack_ground = True
    enemies[7].is_flying = True
    tick(112)
    assert tick(160).action == "withdraw"
    simulate.assert_not_called()


def test_only_local_attackers_and_real_reinforcements_count(scenario):
    army, enemies, _wave, simulate, tick = scenario
    army[0].type_id.name = "MEDIVAC"
    army[1].position = Tile((40, 10))
    army[2].is_transforming = True
    army[3].buffs = [SimpleNamespace(name="STASIS")]
    enemies[0].is_memory = True
    reserves = [unit(200 + i, (11, 10), "MARINE") for i in range(30)]
    support = [unit(300 + i, (79, 10), "MARINE") for i in range(8)]
    simulate.return_value = "LOSS_CLOSE"
    tick(100, home=reserves, route=support)
    check = tick(112, home=reserves, route=support)
    assert check.arriving == 0 and check.home == 30 and check.front == 20
    assert {u.tag for u in simulate.call_args.args[1]} == set(range(4, 24))
    assert {u.tag for u in simulate.call_args.args[2]} == set(range(101, 108))
    assert simulate.call_count == 1
    for u in support:
        u.position = Tile((83, 10))
    check = tick(136, home=reserves, route=support)
    assert check.arriving == 8 and check.action == "regroup"
    assert tick(148, home=reserves, route=support).action == "regroup"
    simulate.return_value = "VICTORY_DECISIVE"
    assert tick(172, fire=10, home=reserves, route=support).action == "press"


def test_repeated_loss_overrides_stim_and_old_kills(scenario):
    _, _, wave, simulate, tick = scenario
    wave.productive = True
    simulate.return_value = "LOSS_DECISIVE"
    assert tick(100, fire=8).action != "withdraw"
    assert tick(112).action != "withdraw"
    assert tick(148, fire=12).action == "withdraw"


def test_real_deaths_override_a_favorable_forecast_and_disappearances_do_not(scenario):
    army, _enemies, _wave, _, tick = scenario
    tick(100)
    tags = {u.tag for u in army[-10:]}
    del army[-10:]
    assert tick(112, fire=8).action != "withdraw"
    assert tick(120, fire=12, deaths=tags).action == "withdraw"


def test_recently_seen_worker_deaths_count_without_simulating_workers(scenario):
    _, enemies, _, simulate, tick = scenario
    for e in enemies:
        e.type_id.name = "SCV"
    tick(100)
    lost = [e.tag for e in enemies[:3]]
    del enemies[:3]
    assert tick(112, deaths=lost).action == "press"
    simulate.assert_not_called()


def test_simulation_failure_cannot_crash_the_worker_or_publish_a_win(scenario):
    _, _, _, simulate, tick = scenario
    simulate.side_effect = ValueError("unsupported unit")
    check = tick(100)
    assert check.forecast is None and check.action == "advance"


@pytest.mark.parametrize("count", [16, 17, 40])
def test_large_home_reserve_cannot_time_out_a_productive_front(scenario, count):
    army, enemies, wave, _, tick = scenario
    del army[8:]
    reserve = [unit(i + 300, (11, 10), "MARINE") for i in range(count)]
    for i in range(42):
        report = tick(100 + i * 12, fire=8 if i % 2 else 0, home=reserve)
    assert report.pressing and report.home == count and report.front == 8
    assert wave.active
    enemies.clear()
    assert tick(1200, home=reserve).action == "stalled"


def test_major_force_changes_refresh_the_prediction_without_repeated_queries(scenario):
    army, enemies, _, simulate, tick = scenario
    assert tick(100).forecast == "VICTORY_CLOSE"
    enemies.pop()
    tick(104)
    assert simulate.call_count == 1
    enemies.extend(unit(i + 500, (101, 10), "STALKER") for i in range(30))
    simulate.return_value = "LOSS_DECISIVE"
    assert tick(108).danger
    tick(112)
    assert simulate.call_count == 2
    enemies.clear()
    assert tick(116).forecast is None
    enemies.append(unit(-3, (101, 10), "MARINE"))
    simulate.return_value = "VICTORY_CLOSE"
    assert tick(120).forecast == "VICTORY_CLOSE"
    del army[4:]
    tick(124)
    assert simulate.call_count == 4
