"""One side's evidence, handoff and tactical policy. No game client or external replay."""

import asyncio
import json
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock

import pytest

from companion.opponents import continuation as model
from companion.opponents import strategy, waves
from companion.opponents.tracker import FPS, STARTS
from tools.replay_bots import director, player, pressure

S = model.STRIDE


def test_replay_prices_use_the_live_morph_and_drone_adjustments_without_editing_ares():
    from enum import Enum, auto

    class Unit(Enum):
        GREATERSPIRE = auto()
        SPIRE = auto()
        ARMORY = auto()
        CYCLONE = auto()
        VIKINGFIGHTER = auto()
        ZERGLING = auto()

    def price(m, g):
        return Record(minerals=m, vespene=g)

    defaults = dict.fromkeys(Unit, price(100, 150))
    data = {
        Unit.GREATERSPIRE.value: Record(cost=price(350, 350), morph_cost=price(150, 200)),
        Unit.SPIRE.value: Record(cost=price(200, 150), cost_zerg_corrected=price(150, 150)),
        Unit.ARMORY.value: Record(cost=price(150, 50)),
        Unit.CYCLONE.value: Record(cost=price(150, 100)),
        Unit.VIKINGFIGHTER.value: Record(cost=price(125, 75)),
        Unit.ZERGLING.value: Record(cost=price(25, 0)),
    }
    active = player.replay_costs(defaults, data)
    assert active[Unit.GREATERSPIRE] == price(150, 200)
    assert active[Unit.SPIRE] == price(150, 150)
    assert active[Unit.ARMORY] == price(150, 50)
    assert active[Unit.CYCLONE] == price(150, 100)
    assert active[Unit.VIKINGFIGHTER] == price(125, 75)
    assert active[Unit.ZERGLING] is defaults[Unit.ZERGLING]
    assert defaults[Unit.GREATERSPIRE] == price(100, 150)
    assert player.replay_costs(defaults, {}) == defaults


def test_queen_route_pacing_leaves_priority_actions_alone():
    unit = Record(type_id=Record(name="QUEEN"), tag=7, orders=[], order_target=(8, 8))
    move = Record(ability=Record(name="MOVE_MOVE"), unit=unit, target=(8, 10))
    journey = Record(micros=[move])
    routes = {}
    assert player.redundant_queen_route(journey, 20, routes)
    move.target = (12, 21)
    assert not player.redundant_queen_route(journey, 21, routes)
    assert player.redundant_queen_route(journey, 32, routes)
    assert not player.redundant_queen_route(journey, 50, routes)
    assert not player.redundant_queen_route(Record(micros=[move, object()]), 51, routes)
    unit.orders = [Record(ability=Record(exact_id=Record(name="EFFECT_INJECTLARVA")))]
    assert player.redundant_queen_route(journey, 88, routes)
    move.ability.name = "EFFECT_TRANSFUSION"
    assert not player.redundant_queen_route(journey, 88, routes)


def test_chrono_boost_prefers_actual_production_after_handoff():
    from tools.replay_bots.schedule import chrono_target

    def building(name, buffs=(), idle=False):
        return Record(type_id=Record(name=name), buffs=buffs, is_idle=idle)

    active = [
        building("SHIELDBATTERY"),
        building("NEXUS", idle=True),
        building("FORGE", ["CHRONOBOOST"]),
        building("GATEWAY"),
    ]
    assert chrono_target(active, continuation=False) is active[0]
    assert chrono_target(active, continuation=True) is active[-1]
    assert chrono_target(active[:-1], continuation=True) is None


def test_transport_orders_require_a_known_passenger_and_exact_source_window():
    p = plan()
    d = profile(p)
    order = [58 * S, 64 * S, {"ZERGLING": 8}, "main"]
    model.validate({**d, "drops": [order]}, p)
    for invalid in [
        None,
        "bad",
        [True],
        [[]],
        [order] * 257,
        [[*order[:3], "enemy_tag"]],
        [order[:3]],
        [[54 * S, 60 * S, {"ZERGLING": 1}, "main"]],
        [[1, 64 * S, {"ZERGLING": 1}, "main"]],
        [[112 * S, 115 * S, {"ZERGLING": 2}, "main"]],
        [[58 * S, 64 * S, {}, "main"]],
        [[58 * S, 64 * S, {"ZERGLING": 9}, "main"]],
        [[58 * S, 64 * S, {"DRONE": 1}, "main"]],
        [[58 * S, 64 * S, {"MARINE": 1}, "main"]],
        [[58 * S, 64 * S, {"QUEEN": True}, "main"]],
    ]:
        with pytest.raises(ValueError):
            model.validate({**d, "drops": invalid}, p)


def test_tunnels_require_a_real_network_ground_crew_and_a_known_zone():
    p = plan()
    d = profile(p)
    order = [75 * S, "main", {"SWARMHOSTMP": 8, "QUEEN": 2}]
    with pytest.raises(ValueError):
        model.validate({**d, "tunnels": [order]}, p)
    d["samples"][2][6]["NYDUSNETWORK"] = 1
    model.validate({**d, "tunnels": [order, [90 * S, "front", {}]]}, p)
    for bad in (
        [],
        [order] * 129,
        [[60 * S, "main", {}]],
        [[160 * S, "front", {}]],
        [order, [72 * S, "natural", {}]],
        [[75 * S, "main", {"QUEEN": 13}]],
        [[75 * S, "main", {"OVERLORD": 1}]],
        [[75 * S, "main", {"MARINE": 2}]],
        [[75 * S, [146, 25], {"ZERGLING": 1}]],
    ):
        with pytest.raises(ValueError):
            model.validate({**d, "tunnels": bad}, p)


def test_delayed_tile_errors_release_only_the_matching_unstarted_building():
    from enum import Enum

    from s2clientprotocol import error_pb2

    from tools.replay_bots.schedule import RejectedSites

    kind = Enum("Building", {"ARMORY": 9}).ARMORY
    builder = Mock()
    ability = Record(id=Record(value=331), exact_id=Record(value=331))
    ai = Record(
        gas_type=None,
        rejected=RejectedSites(),
        manager_hub=Record(building_manager=builder),
        state=Record(game_loop=100),
        game_data=Record(units={9: Record(creation_ability=ability)}),
        unit_tag_dict={8: object()},
        event=Mock(),
        structures=[],
    )
    location = Record(position=(11.5, 6.5))
    denial = Record(unit_tag=8, ability_id=331, result=error_pb2.CantBuildLocationInvalid)
    for now in [100, 100, 201]:
        ai.state.game_loop = now
        player.release_invalid_site(ai, denial, kind, location)
    ai.state.game_loop = 301
    denial.ability_id = 339
    player.release_invalid_site(ai, denial, kind, location)
    denial.ability_id = 331
    ai.structures = [Record(type_id=kind, position=location.position)]
    player.release_invalid_site(ai, denial, kind, location)
    ai.structures = []
    player.release_invalid_site(ai, denial, kind, Record(position=(5, 6)))
    builder.remove_unit.assert_not_called()
    player.release_invalid_site(ai, denial, kind, location)
    builder.remove_unit.assert_called_once_with(8)
    assert ai.rejected.blocked(302, kind, location.position)
    assert not ai.rejected.blocked(302, kind, (5, 6))


def test_last_base_rebuild_can_use_an_idle_worker_without_a_mineral_patch():
    from s2clientprotocol import error_pb2

    from tools.replay_bots.schedule import recovery_builder

    workers = [Record(tag=i, is_carrying_resource=i == 1, position=(i, 0)) for i in range(1, 5)]
    assert recovery_builder(workers, (1, 1), {2}) is workers[2]
    assert recovery_builder(workers[:2], (1, 1), {2}) is None
    tracker = {1: {}, 2: {}}
    hall = Record(is_ready=True, is_flying=False)
    ai = Record(
        townhalls=[hall],
        mining=player.MiningPace(),
        manager_hub=Record(
            building_manager=Record(building_tracker=tracker, remove_unit=tracker.pop)
        ),
        unit_tag_dict={w.tag: w for w in workers},
        event=Mock(),
    )
    command = Record(unit_tags=[1, 2, 5])
    player.release_stranded_builder(ai, command, error_pb2.CantFindDropOff)
    assert 1 in tracker
    hall.is_ready = False
    player.release_stranded_builder(ai, command, error_pb2.CantBuildOnDenseTerrain)
    assert 1 in tracker
    player.release_stranded_builder(ai, command, error_pb2.CantFindDropOff)
    assert tracker == {2: {}}
    ai.event.assert_called_once_with("release_builder", actor=1)


def test_workers_can_return_cargo_to_another_base_after_the_local_base_falls():
    from s2clientprotocol import error_pb2

    workers = {
        i: Record(
            position=(54, 60),
            smart=Mock(return_value=True),
            tag=i,
            is_carrying_resource=i != 4,
            is_returning=i == 5,
        )
        for i in range(1, 7)
    }

    def base(x, ready=True, flying=False):
        return Record(tag=100 + x, position=(x, 60), is_ready=ready, is_flying=flying)

    home = base(22)
    ai = Record(
        townhalls=[base(12), base(52, ready=False), base(53, flying=True), home],
        manager_hub=Record(building_manager=Record(building_tracker={2: {}})),
        unit_tag_dict=workers,
        unit_tags_received_action={3},
        mining=player.MiningPace(),
        event=Mock(),
    )
    command = Record(unit_tags=list(range(1, 7)))
    player.release_stranded_builder(ai, command, error_pb2.CantFindDropOff)
    del workers[6]
    ai.mining.return_cargo(ai)
    ai.mining.return_cargo(ai)
    workers[1].smart.assert_called_once_with(home)
    for i in (2, 3, 4, 5):
        workers[i].smart.assert_not_called()
    ai.event.assert_called_once_with("redirect_cargo", actor=1, base=122)


def test_continuation_uses_regular_mining_and_keeps_each_workers_retry_timer():
    mining = Record(mineral_boost=True, locked_action_tags={}, workers_per_gas=2)
    pace = player.MiningPace()
    pace.locked[847] = 122.0
    for engine in (None, Record(goal=None)):
        assert pace.accept(mining, engine, 1000)
        assert mining.mineral_boost and not mining.locked_action_tags
    active = Record(goal=object())
    assert pace.accept(mining, active, 1000)
    assert not mining.mineral_boost
    assert mining.workers_per_gas == 2
    assert mining.locked_action_tags is pace.locked
    other = Record()
    assert not pace.accept(other, active, 1008)
    assert pace.accept(other, active, 1012)
    assert other.locked_action_tags[847] == 122.0
    assert not player.MiningPace().locked


def plan(**changes):
    return {
        "replay_sha256": "1" * 64,
        "map_sha256": "2" * 64,
        "release": "5.0.17.98745",
        "pid": 1,
        "race": "Zerg",
        "against": "Terran",
        "cutoff": 60 * S,
        "origin": (10, 10),
        "other": (150, 150),
        **changes,
    }


def profile(p):
    return {
        "version": model.VERSION,
        "year": 2026,
        "source": {k: p[k] for k in model.SOURCE},
        "end": 150 * S,
        "samples": [
            [0, 12, 1, 0, 0, {}, {}],
            [60 * S, 36, 2, 1, 4, {"ZERGLING": 12}, {"SPAWNINGPOOL": 1}],
            [70 * S, 40, 2, 2, 5, {"ZERGLING": 16}, {"SPAWNINGPOOL": 1, "BANELINGNEST": 1}],
            [
                80 * S,
                54,
                3,
                3,
                6,
                {"ZERGLING": 26, "BANELING": 12},
                {"SPAWNINGPOOL": 1, "BANELINGNEST": 1, "ROACHWARREN": 1},
            ],
            [
                120 * S,
                65,
                4,
                6,
                8,
                {"ROACH": 24, "RAVAGER": 8},
                {"SPAWNINGPOOL": 1, "ROACHWARREN": 1, "LAIR": 1},
            ],
            [
                146 * S,
                54,
                3,
                6,
                5,
                {"ROACH": 18, "RAVAGER": 8},
                {"SPAWNINGPOOL": 1, "ROACHWARREN": 1, "HIVE": 1},
            ],
            [150 * S, 4, 0, 0, 0, {"ZERGLING": 2}, {}],
        ],
        "research": [[50 * S, "ZERGLINGMOVEMENTSPEED"], [86 * S, "CENTRIFICALHOOKS"]],
        "waves": [[84 * S, {"ZERGLING": 15, "BANELING": 7}]],
        "lost": 115 * S,
    }


def event(name, frame, tag, kind="", pid=1, **values):
    return Record(
        name=name,
        frame=frame,
        unit_id=tag,
        unit_type_name=kind,
        control_pid=pid,
        pid=pid,
        location=(5, 6),
        **values,
    )


def source(p):
    tag = 0
    players, events = [], []
    for pid, race in enumerate((p["race"], p["against"]), 1):
        players.append(Record(pid=pid, team_id=pid, play_race=race))
        for kind, count in STARTS[race].items():
            for _ in range(count):
                tag += 1
                events.append(event("UnitBornEvent", 0, tag, kind, pid))
    game = Record(
        date=Record(year=2026),
        speed="Faster",
        frames=90 * S,
        release_string=p["release"],
        players=players,
        map_hash=p["map_sha256"],
        tracker_events=events,
        game_events=[],
    )
    return Record(game=game, digest=p["replay_sha256"])


def test_creep_pace_uses_own_foundations_in_a_mirror_not_commands_or_live_survivors():
    from tools.replay_bots.replay_zerg import CreepPace

    p = plan(against="Zerg")
    original = source(p)
    original.game.tracker_events.extend(
        [
            event("UnitInitEvent", 25 * S, 91, "CreepTumorQueen"),
            event("UnitInitEvent", 26 * S, 92, "CreepTumor", pid=2),
            event("UnitTypeChangeEvent", 27 * S, 91, "CreepTumorBurrowed"),
            event("UnitInitEvent", 29 * S, 93, "CreepTumor"),
            event("UnitDiedEvent", 39 * S, 91),
            event("UnitBornEvent", 45 * S, 95, "Roach"),
        ]
    )
    d = strategy.compile_strategy(original, p)
    assert d["creep"] == [25 * S, 29 * S]
    for invalid in [None, "bad", [True], [8, 3], [0], [d["end"] + 1], [1] * 4097]:
        with pytest.raises(ValueError):
            model.validate({**d, "creep": invalid}, p)
    pace = CreepPace(d)
    pace.observe([], 24 * S)
    assert not pace.offer(1, 24 * S)
    pace.observe([], 25 * S)
    assert pace.offer(1, 25 * S)
    assert not pace.offer(2, 25 * S)
    assert not pace.offer(1, 25 * S + 18)
    assert pace.offer(2, 25 * S + 18)
    tumor = Record(tag=100, type_id=Record(name="CREEPTUMORQUEEN"))
    pace.observe([tumor], 26 * S)
    tumor.type_id.name = "CREEPTUMORBURROWED"
    pace.observe([tumor], 27 * S)
    pace.observe([], 28 * S)
    assert not pace.offer(2, 28 * S)
    pace.observe([], 29 * S)
    assert pace.offer(2, 29 * S)
    tumor.tag = 101
    pace.observe([tumor], d["end"])
    assert not pace.offer(1, d["end"])
    pace.observe([], d["end"] * 2)
    assert pace.remaining == 2


@pytest.mark.parametrize("year", [2025, 2026])
def test_eligible_years_use_the_selected_players_own_records(year):
    p = plan()
    original = source(p)
    original.game.date.year = year
    original.game.tracker_events.append(event("UnitBornEvent", 64 * S, 91, "Roach"))
    data = strategy.compile_strategy(original, p)
    assert data["year"] == year and data["source"]["pid"] == p["pid"]
    assert data["samples"][-1][5] == {"ROACH": 1}
    assert director.Director(data, p).targets(data["end"]).army == {"ROACH": 1}


@pytest.mark.parametrize("leaver", [1, 2])
@pytest.mark.parametrize("cutoff", [60, 75])
def test_observer_recording_after_either_player_leaves_is_not_part_of_the_strategy(leaver, cutoff):
    p = plan(cutoff=cutoff * S)
    original = source(p)
    game = original.game
    game.game_events.extend(
        [
            Record(name="PlayerLeaveEvent", frame=10 * S, player=Record(pid=3)),
            Record(name="PlayerLeaveEvent", frame=70 * S, player=Record(pid=leaver)),
            Record(name="PlayerLeaveEvent", frame=72 * S, player=Record(pid=3 - leaver)),
        ]
    )
    game.tracker_events.extend(
        [
            event("UnitBornEvent", 64 * S, 91, "Roach"),
            event("UnitDiedEvent", 71 * S, 91),
            event("UnitBornEvent", 72 * S, 92, "Zergling"),
            event("UnitBornEvent", 73 * S, 93, "CreepTumor"),
            event("UpgradeCompleteEvent", 74 * S, 94, upgrade_type_name="GlialReconstitution"),
        ]
    )
    data = strategy.compile_strategy(original, p)
    assert data["end"] == max(70, cutoff) * S
    assert data["samples"][-1][5] == {"ROACH": 1}
    assert not data["research"] and not data["creep"]
    goal = director.Director(data, p).targets(data["end"])
    assert goal.expired and goal.army == {"ROACH": 1}
    assert game.frames == 90 * S
    assert game.tracker_events[-1].frame == 74 * S and len(game.game_events) == 3


def test_an_observer_leaving_without_a_player_exit_preserves_the_full_strategy():
    p = plan()
    original = source(p)
    game = original.game
    game.game_events.append(Record(name="PlayerLeaveEvent", frame=12 * S, player=Record(pid=3)))
    game.tracker_events.append(event("UnitBornEvent", 82 * S, 91, "Roach"))
    assert strategy.compile_strategy(original, p)["end"] == game.frames


@pytest.mark.parametrize("year", [2016, 2024, 2027, None])
def test_other_years_keep_the_existing_controller(year):
    p = plan()
    original = source(p)
    original.game.date.year = year
    assert strategy.compile_strategy(original, p) is None


@pytest.mark.parametrize("slot", [1, 2])
def test_both_starting_economies_are_required_even_when_only_one_side_plays(slot):
    p = plan(against="Zerg")
    original = source(p)
    lost = next(e for e in original.game.tracker_events if e.control_pid == slot)
    original.game.tracker_events.remove(lost)
    with pytest.raises(ValueError, match="12-worker"):
        strategy.compile_strategy(original, p)


def test_practice_replay_and_access_to_another_side_are_refused():
    p = plan()
    original = source(p)
    original.game.practice = True
    with pytest.raises(ValueError, match="review only"):
        strategy.compile_strategy(original, p)
    original.game.practice = False
    for changes in (
        {"pid": 2},
        {"race": "Protoss"},
        {"map_sha256": "a" * 64},
        {"replay_sha256": "3" * 64},
        {"release": "5.0.15.96163"},
    ):
        with pytest.raises(ValueError, match="different"):
            strategy.compile_strategy(original, plan(**changes))
    assert strategy.compile_strategy(original, plan(custom=True)) is None
    assert strategy.compile_strategy(original, p) is None


def test_strategy_keeps_actual_completions_morphs_and_losses_not_orders_or_other_players():
    p = plan()
    original = source(p)
    game = original.game
    game.game_events = [
        Record(
            frame=55 * S,
            name="Command",
            player=game.players[0],
            ability_name="EvolveMetabolicBoost",
        ),
        Record(
            frame=78 * S, name="Command", player=game.players[0], ability_name="EvolveAdrenalGlands"
        ),
    ]
    game.tracker_events.extend(
        [
            event("UnitInitEvent", 55 * S, 40, "SpawningPool"),
            event("UnitDoneEvent", 60 * S, 40),
            event("UnitInitEvent", 60 * S, 41, "BanelingNest"),
            event("UnitBornEvent", 62 * S, 42, "Queen"),
            event("UnitBornEvent", 63 * S, 50, "Zergling"),
            event("UnitBornEvent", 63 * S, 51, "Zergling"),
            event("UnitBornEvent", 64 * S, 52, "Marine", 2),
            event("UnitDoneEvent", 65 * S, 41),
            event("UnitTypeChangeEvent", 66 * S, 50, "BanelingCocoon"),
            event("UnitInitEvent", 67 * S, 55, "RoachWarren"),
            event("UnitDiedEvent", 68 * S, 55),
            event("UnitTypeChangeEvent", 69 * S, 50, "Baneling"),
            event("UpgradeCompleteEvent", 71 * S, 0, upgrade_type_name="zerglingmovementspeed"),
            event("UnitDiedEvent", 72 * S, 50),
            event("UpgradeCompleteEvent", 74 * S, 0, upgrade_type_name="SprayZerg"),
            event("UnitTypeChangeEvent", 78 * S, 13, "Lair"),
        ]
    )
    result = strategy.compile_strategy(original, p)
    model.validate(json.loads(json.dumps(result)), p)
    samples = {s[0]: s for s in result["samples"]}
    assert samples[63 * S][5] == {"ZERGLING": 2}
    assert samples[69 * S][5] == {"ZERGLING": 1, "BANELING": 1}
    assert samples[90 * S][5] == {"ZERGLING": 1}
    assert samples[90 * S][2:5] == [1, 0, 1]
    assert samples[90 * S][6] == {"SPAWNINGPOOL": 1, "BANELINGNEST": 1, "LAIR": 1}
    assert result["research"] == [[55 * S, "ZERGLINGMOVEMENTSPEED"]]
    assert "location" not in json.dumps(result)


def test_gateway_and_warp_in_hallucination_lift_and_attachment_history():
    p = plan(race="Protoss")
    original = source(p)
    original.game.tracker_events.extend(
        [
            event("UnitInitEvent", 20 * S, 50, "Gateway"),
            event("UnitDoneEvent", 30 * S, 50),
            event("UnitTypeChangeEvent", 45 * S, 50, "WarpGate"),
            event("UnitBornEvent", 50 * S, 51, "Sentry"),
            event("UnitBornEvent", 51 * S, 52, "Phoenix", producer_id=51),
            event("UnitInitEvent", 60 * S, 53, "Stalker"),
            event("UnitDoneEvent", 62 * S, 53),
        ]
    )
    final = strategy.compile_strategy(original, p)["samples"][-1]
    assert final[5:] == [{"SENTRY": 1, "STALKER": 1}, {"GATEWAY": 1}]
    p = plan(race="Terran")
    original = source(p)
    original.game.tracker_events.extend(
        [
            event("UnitInitEvent", 20 * S, 50, "Barracks"),
            event("UnitDoneEvent", 29 * S, 50),
            event("UnitInitEvent", 30 * S, 51, "BarracksReactor"),
            event("UnitDoneEvent", 39 * S, 51),
            event("UnitTypeChangeEvent", 43 * S, 50, "BarracksFlying"),
            event("UnitTypeChangeEvent", 43 * S, 51, "Reactor"),
            event("UnitTypeChangeEvent", 45 * S, 51, "FactoryReactor"),
            event("UnitBornEvent", 52 * S, 52, "HellionTank"),
            event("UnitTypeChangeEvent", 60 * S, 52, "Hellion"),
            event("UnitTypeChangeEvent", 70 * S, 52, "HellionTank"),
        ]
    )
    final = strategy.compile_strategy(original, p)["samples"][-1]
    assert final[5:] == [{"HELLIONTANK": 1}, {"BARRACKS": 1, "FACTORYREACTOR": 1}]


@pytest.mark.parametrize(
    "invalid",
    [
        {"year": 2023},
        {"version": False},
        {"source": {}},
        {"end": 4},
        {"extra": 1},
        {"lost": 75 * S},
        {"waves": [[85 * S, {"MARINE": 5}]]},
        {"waves": [[85 * S, {"QUEEN": 5}]]},
        {"waves": [[85 * S, {"ZERGLING": 2}]]},
        {"research": [[1, "FOO"], [2, "FOO"]]},
        {"samples": []},
    ],
)
def test_malformed_or_unbound_data_is_rejected(invalid):
    p = plan()
    with pytest.raises(ValueError, match="Invalid replay"):
        model.validate(profile(p) | invalid, p)


def test_even_in_a_mirror_a_profile_cannot_control_another_slot():
    p = plan(against="Zerg")
    d = profile(p)
    for changes in ({"pid": 2}, {"cutoff": 56 * S}, {"custom": True}):
        with pytest.raises(ValueError):
            director.Director(d, p | changes)


def test_recovery_delays_transition_then_resumes_same_attack_and_last_healthy_mix():
    p = plan()
    ctl = director.Director(profile(p), p)
    before = ctl.advance(68 * S, 36, 2, {"SPAWNINGPOOL"})
    assert not before.recovering and "BANELINGNEST" not in before.tech
    assert before.upgrades == ("ZERGLINGMOVEMENTSPEED",)
    damaged = ctl.advance(72 * S, 10, 1, set())
    assert damaged.recovering and ctl.clock == 64 * S
    assert ctl.advance(100 * S, 40, 2, set()).recovering
    assert not ctl.waiting_wave() and ctl.clock == 64 * S
    assert not ctl.advance(102 * S, 40, 2, {"SPAWNINGPOOL"}).recovering
    goal = ctl.advance(122 * S, 54, 3, {"SPAWNINGPOOL", "BANELINGNEST", "ROACHWARREN"})
    assert "BANELINGNEST" in goal.tech and "CENTRIFICALHOOKS" not in goal.upgrades
    assert ctl.waiting_wave() == (84 * S, {"ZERGLING": 15, "BANELING": 7})
    ctl.dispatched()
    assert ctl.waiting_wave() is None
    final = ctl.advance(250 * S, 60, 4, {"SPAWNINGPOOL", "ROACHWARREN", "HIVE"})
    assert final.expired and not final.recovering
    assert final.army == {"ROACH": 18, "RAVAGER": 8}
    assert "HIVE" in final.tech and "LAIR" not in final.tech
    assert final.workers >= 54 and final.bases >= 3
    assert final.upgrades[-1] == "CENTRIFICALHOOKS"
    assert ctl.advance(305 * S, 60, 4, {"SPAWNINGPOOL", "ROACHWARREN", "HIVE"}) == final


def test_unfinished_research_preserves_gas_without_changing_the_opening():
    p = plan(goals=[])
    ctl = director.Director(profile(p), p)
    assert ctl.bank_for_handoff(ctl.cutoff - 100, 40, 8)
    assert not ctl.bank_for_handoff(ctl.cutoff - round(90 * FPS), 40, 8)
    assert not ctl.bank_for_handoff(ctl.cutoff, 23, 8)
    assert not ctl.bank_for_handoff(ctl.cutoff, 40, 120)
    assert p["goals"] == []
    p["goals"] = [{"kind": "ZERGLINGMOVEMENTSPEED"}]
    included = director.Director(profile(p), p)
    assert not included.bank_for_handoff(included.cutoff, 40, 0)


def test_sustained_spare_income_can_reinforce_without_adding_tech_or_changing_the_attack():
    p = plan()
    ctl = director.Director(profile(p), p)
    tech = {"SPAWNINGPOOL", "ROACHWARREN", "BANELINGNEST", "LAIR"}
    for now in (60, 63):
        on_time = ctl.advance(now * S, 55, 3, tech, minerals=3200)
        assert on_time.army == ctl.targets(ctl.clock).army
    ready = ctl.advance(85 * S, 55, 3, tech, minerals=3200)
    exact = ctl.targets(ctl.clock)
    assert ready.tech == exact.tech and not ready.expired
    assert set(ready.army) == set(exact.army)
    assert 0 < director.supply(ready.army) - director.supply(exact.army) <= 24
    assert ctl.waiting_wave() == (84 * S, {"ZERGLING": 15, "BANELING": 7})
    damaged = ctl.advance(86 * S, 18, 1, set(), minerals=3600)
    assert damaged.recovering and damaged.army == ctl.targets(ctl.clock).army


def test_sustained_losses_can_fund_more_of_the_same_lines_before_expiry():
    p = plan()
    ctl = director.Director(profile(p), p)
    tech = {"SPAWNINGPOOL", "ROACHWARREN", "BANELINGNEST", "LAIR"}

    def observe(at, used=70, gas=85):
        return ctl.advance(at * S, 55, 3, tech, minerals=4600, gas=gas, used=used)

    assert observe(60).extra_producers == observe(65).extra_producers == 0
    caught_up = observe(100, used=200)
    assert caught_up.extra_producers == 0 and caught_up.gas == ctl.targets(ctl.clock).gas
    behind = observe(101)
    recorded = ctl.targets(ctl.clock)
    assert not behind.recovering and not behind.expired
    assert 0 < behind.extra_producers <= 3
    assert recorded.gas < behind.gas <= min(recorded.gas + 2, 6)
    assert behind.tech == recorded.tech and behind.bases == recorded.bases
    assert set(behind.army) == set(recorded.army)
    assert ctl.waiting_wave() == (84 * S, {"ZERGLING": 15, "BANELING": 7})
    assert observe(102, gas=750).gas == ctl.targets(ctl.clock).gas
    damaged = ctl.advance(103 * S, 15, 1, set(), minerals=4600, gas=85, used=38)
    assert damaged.recovering and not damaged.extra_producers
    assert damaged.gas == ctl.targets(ctl.clock).gas


def test_surplus_expands_the_final_army_only_after_expiry_and_never_while_recovering():
    p = plan()
    ctl = director.Director(profile(p), p)
    tech = {"SPAWNINGPOOL", "ROACHWARREN", "BANELINGNEST", "HIVE"}
    early = ctl.advance(60 * S, 55, 3, tech, minerals=3000)
    assert early.army == ctl.targets(ctl.clock).army
    assert "BANELINGNEST" in early.upcoming and "BANELINGNEST" not in early.tech
    final = ctl.targets(ctl.end)
    damaged = ctl.advance(240 * S, 11, 1, tech, minerals=3000)
    assert damaged.expired and damaged.recovering and damaged.army == final.army
    poor = ctl.advance(255 * S, 62, 3, tech, minerals=200)
    assert not poor.recovering and poor.army == final.army
    first = ctl.advance(260 * S, 62, 3, tech, minerals=2000)
    assert first.army.keys() == final.army.keys()
    assert all(n > final.army[k] for k, n in first.army.items())
    assert ctl.advance(260 * S + round(29 * FPS), 62, 3, tech, minerals=2500).army == first.army
    assert ctl.advance(295 * S, 62, 3, tech, minerals=150).army == first.army
    for t in range(300, 900, 30):
        rich = ctl.advance(t * S, 62, 3, tech, minerals=5000)
        assert director.supply(rich.army) + rich.workers + rich.queens * 2 <= 200
        assert rich.army.keys() == final.army.keys()
        assert rich.tech == final.tech
    assert 2 < rich.army["ROACH"] / rich.army["RAVAGER"] < 2.5


def test_sustained_excess_gas_sends_workers_back_to_minerals_until_the_stock_falls():
    p = plan()
    ctl = director.Director(profile(p), p)
    for now, minerals, gas, quota in (
        (60, 110, 340, 3),
        (61, 110, 650, 2),
        (62, 80, 980, 1),
        (63, 220, 680, 1),
        (64, 470, 450, 1),
        (65, 230, 320, 3),
        (66, 990, 980, 3),
        (67, 270, 2450, 0),
        (68, 160, 1280, 0),
        (69, 130, 320, 3),
        (70, 2350, 5900, 0),
        (71, 2400, 4600, 0),
        (72, 2200, 2050, 3),
        (73, 1000, 1800, 1),
        (74, 1700, 600, 3),
    ):
        goal = ctl.advance(now * S, 36, 2, {"SPAWNINGPOOL"}, minerals=minerals, gas=gas)
        assert goal.gas_staff == quota
        assert not goal.expired and goal.bases == 2


def test_spare_gas_after_the_last_transition_is_spent_before_refilling_the_reserve():
    p = plan()
    ctl = director.Director(profile(p), p)
    tech = {"SPAWNINGPOOL", "ROACHWARREN", "BANELINGNEST", "HIVE"}
    assert ctl.advance(60 * S, 55, 3, tech, minerals=4800, gas=3000).gas_staff == 3
    for now, gas, quota in ((300, 2400, 1), (301, 3000, 0), (302, 1800, 0), (303, 1050, 3)):
        goal = ctl.advance(now * S, 55, 3, tech, minerals=4800, gas=gas)
        assert goal.expired and goal.gas_staff == quota


def test_short_source_can_fund_one_extra_site_for_a_gas_limited_army_after_expiry():
    p = plan()
    data = profile(p)
    for row in data["samples"]:
        row[1] = min(row[1], 48)
        row[2] = min(row[2], 2)
        row[3] = min(row[3], 4)
    ctl = director.Director(data, p)
    tech = {"SPAWNINGPOOL", "ROACHWARREN", "HIVE"}
    for now in (60, 90, 120, 150, 182, 214):
        goal = ctl.advance(now * S, 48, 2, tech, minerals=2800, gas=10)
        assert goal.bases == 2 and goal.gas <= 4
    rich = ctl.advance(246 * S, 48, 2, tech, minerals=2800, gas=10)
    assert rich.expired and rich.bases == 3 and rich.gas == 5
    for now in (280, 320, 360):
        rich = ctl.advance(now * S, 48, 3, tech, minerals=2800, gas=10)
        assert rich.bases == 3 and rich.gas == 6 and set(rich.army) == {"ROACH", "RAVAGER"}
    delayed = ctl.advance(400 * S, 38, 2, tech, minerals=3000, gas=770)
    assert delayed.bases == 3 and delayed.gas == 6


def test_supply_cap_reserves_a_single_new_unit_and_releases_the_space_after_it_arrives():
    from dataclasses import replace

    goal = model.Goal(
        {"HYDRALISK": 24, "LURKERMP": 2},
        {},
        (),
        74,
        4,
        8,
        4,
        False,
        False,
        ("INFESTOR", "ULTRALISK", "ULTRALISKCAVERN"),
    )
    seen = {"HYDRALISK"}
    assert director.transition_room(goal, seen) == 6
    assert director.transition_room(goal, seen | {"ULTRALISK"}) == 2
    assert director.transition_room(goal, seen | {"ULTRALISK", "INFESTOR"}) == 0
    assert director.transition_room(replace(goal, recovering=True), seen) == 0
    assert director.transition_room(replace(goal, expired=True), seen) == 0


def test_surplus_does_not_multiply_detectors_or_transports():
    original = {"MARINE": 10, "MEDIVAC": 3, "RAVEN": 1}
    goal = model.Goal(original, {}, (), 40, 2, 4, 0, False, True)
    rich = director.reinforce(goal, 150)
    assert rich.army["MARINE"] > 10 and rich.army["MEDIVAC"] == 8
    assert rich.army["RAVEN"] == 1 and original["MARINE"] == 10


def test_cap_concurrent_goals_without_dropping_the_rare_unit():
    army = {"ZERGLING": 130, "BANELING": 35, "OVERSEER": 2, "ROACH": 19, "VIPER": 1}
    limited = director.fit_army(army, 90)
    assert 85 <= director.supply(limited) <= 90
    assert limited.keys() == army.keys() and limited["VIPER"] == 1
    assert limited["OVERSEER"] == 2 and army["ZERGLING"] == 130


def test_collapsing_army_does_not_replace_templars_consumed_into_archons():
    assert director.replacement_mix(
        {"ZEALOT": 10, "HIGHTEMPLAR": 2}, {"ARCHON": 1, "ZEALOT": 1}
    ) == {"ARCHON": 1, "ZEALOT": 10}
    assert director.replacement_mix({"ZERGLING": 10, "ROACH": 3}, {"RAVAGER": 2, "ROACH": 1}) == {
        "ZERGLING": 10,
        "RAVAGER": 2,
        "ROACH": 1,
    }


def test_waves_need_real_outgoing_troops_not_scouts_or_repeated_orders(monkeypatch):
    crew = [Record(id=i, died_at=None) for i in range(10)]
    roster = {i: [(42 * S, "ZERGLING")] for i in range(5)}
    story = []

    def order(at, selection, ability="Attack", point=(140, 140)):
        e = Record(
            frame=at * S, name="TargetPointCommandEvent", ability_name=ability, location=point
        )
        story.append((e, selection))

    order(65, crew[:2])
    order(66, crew[5:])
    order(68, crew, point=(30, 30))
    order(69, crew, "Move")
    order(70, crew)
    order(71, crew)
    order(78, None)
    order(88, crew)
    monkeypatch.setattr(waves, "selected_commands", lambda *args: iter(story))
    g = Record(frames=100 * S, tracker_events=[])
    assert waves.attacks(g, plan(), roster) == ([[70 * S, {"ZERGLING": 5}]], 78 * S)
    assert waves.attacks(g, plan(move={"loop": 70 * S}), roster) == ([], 78 * S)


def test_move_commands_need_tracker_corroboration():
    assert not waves.confirmed({17: [20]}, {17, 18}, 100)
    assert not waves.confirmed({17: [120], 18: [9000]}, {17, 18}, 100)
    assert waves.confirmed({17: [120], 18: [140]}, {17, 18}, 100)


def test_escort_continues_moving_without_reissuing_every_small_center_change():
    unit = Record(position=(0, 0), order_target=(8, 8))
    assert not pressure.needs_escort_move(unit, (9, 8), 5)
    assert pressure.needs_escort_move(unit, (12, 8), 5)
    unit.order_target = 11
    assert pressure.needs_escort_move(unit, (9, 8), 5)
    unit.order_target = None
    assert pressure.needs_escort_move(unit, (9, 8), 5)
    assert not pressure.needs_escort_move(unit, (2, 1), 5)


def test_units_from_fog_and_undetected_mines_are_not_direct_targets():
    unit = Record(is_visible=True, is_memory=False, can_be_attacked=False)
    assert not pressure.targetable(unit)
    unit.can_be_attacked = True
    assert pressure.targetable(unit)
    unit.is_memory = True
    assert not pressure.targetable(unit)
    unit.is_visible = unit.is_memory = False
    assert not pressure.targetable(unit)


def test_lifted_marines_wait_for_the_beam_to_end_before_taking_orders():
    unit = Record(buffs=[Record(name="GRAVITONBEAM")])
    assert pressure.incapacitated(unit)
    unit.buffs = [Record(name="ORACLESTASISTRAPTARGET")]
    assert pressure.incapacitated(unit)
    unit.buffs = [Record(name="STIMPACK")]
    assert not pressure.incapacitated(unit)
    unit.buffs = []
    assert not pressure.incapacitated(unit)


def test_local_squads_cannot_use_an_unseen_army_or_pull_the_first_wave():
    p = plan()
    ctl = director.Director(profile(p), p)
    units = [
        Record(type_id=Record(name="ZERGLING"), tag=i, is_hallucination=False) for i in range(20)
    ]
    ai = Record(
        units=Record(ready=units),
        combat=Record(stopped=True, wave=None),
        replay_production=Record(reserved_tags={2}),
        events=[],
    )
    ai.event = lambda event, **info: ai.events.append((event, info))
    motion = Record(ai=ai, picked={0, 1}, target=(140, 140))
    battle = pressure.Pressure(motion, ctl, "Zerg")
    army = battle.army()
    assert {u.tag for u in army} == set(range(3, 20))
    goal = ctl.advance(60 * S, 36, 2, {"SPAWNINGPOOL"})
    battle.since = 60 * S
    battle.launch(60 * S, army, goal)
    assert not battle.committed
    goal = ctl.advance(84 * S, 54, 3, {"SPAWNINGPOOL", "BANELINGNEST"})
    battle.launch(84 * S, army, goal)
    assert not battle.committed  # Missing the recorded Banes. Allow for a late Nest.
    goal = ctl.advance(90 * S, 54, 3, {"SPAWNINGPOOL", "BANELINGNEST"})
    battle.launch(90 * S, army, goal)
    assert len(battle.committed) == 15
    assert ai.events[0][1]["source"] == "recorded"
    foe = Record(tag=101)
    assert not battle.react(0, [foe])
    assert not battle.react(4, [foe])
    assert battle.react(round(FPS), [foe]) == [foe]
    assert not battle.react(100, [])
    assert not battle.react(101, [foe])


@pytest.mark.parametrize("race", ("Zerg", "Terran", "Protoss"))
def test_a_final_foundation_does_not_hold_a_recorded_attack(race):
    base = Record(kind="HATCHERY", done=None, started=None, tag=None)
    opening = Record(end_reason=None, training=False, book=Record(jobs=[base]))
    macro = AsyncMock()
    ai = Record(opening=opening, replay_production=Record(update=macro))
    control = Record(cutoff=300, update=Mock(return_value="advance"))
    force = pressure.Pressure(Record(ai=ai, target=(10, 10)), control, race)
    force.update = Mock()
    assert not asyncio.run(force.follow(310))
    force.update.assert_not_called()
    base.tag, base.started = 10, 320
    opening.training = True
    assert asyncio.run(force.follow(321))
    force.update.assert_called_once_with()
    if race == "Zerg":
        macro.assert_awaited_once_with("advance")
    else:
        macro.assert_not_awaited()


def test_survivors_can_join_another_recorded_push_without_a_duplicate_army():
    p = plan()
    data = profile(p)
    data["waves"] = [[i * S, {"ZERGLING": 12}] for i in (84, 105)]
    ctl = director.Director(data, p)
    units = [Record(type_id=Record(name="ZERGLING"), tag=i) for i in range(12)]
    ai = Record(event=lambda *a, **k: None)
    battle = pressure.Pressure(Record(ai=ai, target=(140, 140)), ctl, "Zerg")
    ctl.advance(60 * S, 54, 3, {"SPAWNINGPOOL"})
    battle.launch(84 * S, units, ctl.advance(84 * S, 54, 3, {"SPAWNINGPOOL"}))
    assert ctl.cursor == 1
    battle.launch(105 * S, [], ctl.advance(105 * S, 54, 3, {"SPAWNINGPOOL"}), units)
    assert ctl.cursor == 2 and len(battle.committed) == 12


def test_autonomous_reinforcements_consider_the_surviving_army():
    ctl = Record(waiting_wave=lambda: None, cursor=0, waves=[], clock=0)
    ai = Record(event=Mock())
    force = pressure.Pressure(Record(ai=ai, target=(140, 140)), ctl, "Terran")
    force.since = 0
    army = [Record(type_id=Record(name="MARINE"), tag=i) for i in range(36)]
    goal = model.Goal({"MARINE": 70}, {}, (), 60, 3, 0, 0, False, True)
    force.committed = {0}
    force.launch(round(33 * FPS), army[1:8], goal, army[:1])
    assert force.committed == {0}
    force.committed = set(range(24))
    force.launch(round(34 * FPS), army[24:30], goal, army[:24])
    assert force.committed == set(range(30))


@pytest.mark.parametrize(
    "race,escort", [("Terran", "MEDIVAC"), ("Protoss", "OBSERVER"), ("Zerg", "OVERSEER")]
)
def test_escort_returns_after_losing_every_fighter(race, escort):
    ship = Record(
        type_id=Record(name=escort),
        tag=10,
        position=(90, 90),
        order_target=(100, 100),
        buffs=[],
        is_idle=False,
        is_transforming=False,
    )
    goal = Record(recovering=True)
    ctl = Record(update=lambda _: goal, waiting_wave=lambda: None)
    ai = Record(
        state=Record(game_loop=100, dead_units=set()),
        unit_tags_received_action=set(),
        enemy_units=[],
        enemy_structures=[],
    )
    home = Mock()
    home.towards.return_value = (15, 15)
    motion = Record(ai=ai, target=(140, 140), home=home, send=Mock())
    battle = pressure.Pressure(motion, ctl, race)
    battle.committed = {10, 11}
    battle.army = lambda: [ship]
    battle.update()
    assert not battle.committed
    motion.send.assert_called_once_with(ship, "move", (15, 15))


def test_follow_the_troops_instead_of_waiting_between_two_fronts():
    fighters = [Record(position=(x, 30)) for x in (10, 11, 12, 90, 91)]
    assert pressure.escort_anchor(fighters, (2, 2)) == (12, 30)
    assert pressure.escort_anchor([], (2, 2)) == (2, 2)


@pytest.mark.parametrize(
    "kind", ["SIEGETANKSIEGED", "LIBERATORAG", "LURKERMPBURROWED", "WIDOWMINEBURROWED"]
)
def test_fleeting_loss_of_sight_does_not_make_siege_units_pack_up(kind):
    motion = Record(ai=Record(), target=(120, 120))
    battle = pressure.Pressure(motion, None, "Terran")
    asset = Record(type_id=Record(name=kind), tag=12, position=(30, 30))
    threat = Record(position=(34, 30), is_structure=False, is_flying=False)
    assert not battle.ready_to_pack(0, asset, motion.target, [])
    assert not battle.ready_to_pack(round(2 * FPS), asset, motion.target, [threat])
    assert not battle.ready_to_pack(round(3 * FPS), asset, motion.target, [])
    assert battle.ready_to_pack(round(6 * FPS), asset, motion.target, [])
    assert not battle.ready_to_pack(round(7 * FPS), asset, asset.position, [])


def test_mines_ignore_buildings_but_keep_watch_for_air_units():
    motion = Record(ai=Record(), target=(120, 120))
    battle = pressure.Pressure(motion, None, "Terran")
    mine = Record(type_id=Record(name="WIDOWMINEBURROWED"), tag=41, position=(20, 20))
    building = Record(position=(21, 21), is_structure=True, is_flying=False)
    flier = Record(position=(20, 21), is_structure=False, is_flying=True)
    assert not battle.ready_to_pack(0, mine, motion.target, [building])
    assert battle.ready_to_pack(round(3 * FPS), mine, motion.target, [building])
    assert not battle.ready_to_pack(round(4 * FPS), mine, motion.target, [flier])


def test_let_a_disruptor_finish_its_nova_before_following_again():
    home = Mock()
    home.towards.return_value = (2, 2)
    motion = Record(
        ai=Record(unit_tags_received_action=set()), home=home, target=(100, 100), send=Mock()
    )
    battle = pressure.Pressure(motion, None, "Protoss")
    unit = Record(
        type_id=Record(name="DISRUPTOR"),
        tag=9,
        position=(12, 12),
        is_transforming=False,
        buffs=[],
        order_target=None,
    )
    battle.ability = Mock(return_value=True)
    battle.orders(0, [unit], motion.target, [Record(position=(13, 12), is_flying=False)])
    battle.orders(round(1.7 * FPS), [unit], motion.target, [])
    motion.send.assert_not_called()
    battle.special.clear()
    battle.orders(round(3 * FPS), [unit], motion.target, [])
    motion.send.assert_called_once_with(unit, "move", motion.target)


def test_the_smallest_ending_army_can_still_take_initiative():
    p = plan()
    ctl = director.Director(profile(p), p)
    ai = Record(event=lambda *a, **k: None)
    battle = pressure.Pressure(Record(ai=ai, target=(140, 140)), ctl, "Terran")
    battle.since = 0
    ctl.dispatched()
    marine = Record(type_id=Record(name="MARINE"), tag=1)
    goal = model.Goal({"MARINE": 1}, {}, (), 12, 1, 0, 0, False, True)
    battle.launch(round(33 * FPS), [marine], goal)
    assert battle.committed == {1}


def test_ravens_skip_inflight_and_disabled_targets_across_squads(monkeypatch):
    ai = Record(state=Record(game_loop=1000))
    battle = pressure.Pressure(Record(ai=ai, target=(140, 140)), None, "Terran")
    sent = []

    def issue(actor, abilities, target):
        assert abilities == {"EFFECT_INTERFERENCEMATRIX"}
        sent.append(target.tag)
        return True

    monkeypatch.setattr(pressure, "cast", issue)
    raven = Record(type_id=Record(name="RAVEN"), position=(100, 100))
    targets = [
        Record(
            tag=i,
            is_mechanical=i == 1,
            is_psionic=i == 2,
            is_structure=False,
            buffs=[],
            position=(102, 101),
        )
        for i in range(3)
    ]
    assert battle.ability(raven, targets, [], [])
    ai.state.game_loop += 15
    assert battle.ability(raven, targets, [], [])
    assert sent == [1, 2]
    ai.state.game_loop += 102
    targets[1].buffs = [Record(name="RAVENSCRAMBLERMISSILE")]
    assert battle.ability(raven, targets, [], [])
    assert sent == [1, 2, 2]
    targets[1].buffs.clear()
    assert battle.ability(raven, targets, [], [])
    assert sent[-1] == 1


def test_committed_squad_keeps_going_past_a_home_proxy_then_checks_known_bases():
    seen = set()
    ai = Record(
        state=Record(dead_units=set()),
        start_location=(10, 10),
        is_visible=lambda p: p in seen,
        expansion_locations_list=[(10, 10), (50, 50), (140, 140)],
    )
    battle = pressure.Pressure(Record(ai=ai, target=(140, 140)), None, "Terran")
    proxy = Record(position=(11, 12), is_structure=True, tag=16)
    natural = Record(position=(87, 102), is_structure=True, tag=17)
    scout = Record(position=(5, 7), is_structure=False, tag=18)
    group = [Record(position=(10, 11))]
    assert battle.destination_for(group, [proxy, natural, scout]) == (140, 140)
    # The natural disappears into fog. It stays known until checked again.
    group[0].position = (139, 140)
    seen.update([(10, 10), (140, 140), (11, 12)])
    assert battle.destination_for(group, []) == (87, 102)
    group[0].position = (87, 101)
    seen.add((87, 102))
    assert battle.destination_for(group, []) == (50, 50)


@pytest.mark.parametrize(
    "race,hall,upgrade,ability,duration",
    [
        ("Terran", "CommandCenter", "BANSHEESPEED", "RESEARCHBANSHEESPEED", 1770),
        ("Terran", "CommandCenter", "DRILLCLAWS", "RESEARCHDRILLINGCLAWS", 1760),
        ("Protoss", "Nexus", "PSISTORMTECH", "RESEARCHPSISTORMTECH", 1312),
    ],
)
def test_long_research_requires_a_verified_start_and_respects_the_replay_year(
    race, hall, upgrade, ability, duration, monkeypatch
):
    from companion.opponents import compiler

    game = source(plan(race=race)).game
    game.tracker_events = [
        event("UnitBornEvent", 0, 10, hall),
        event("UpgradeCompleteEvent", 7000 + duration, 0, upgrade_type_name=upgrade),
    ]
    commands = {ability: []}
    monkeypatch.setattr(compiler, "player_commands", lambda *a: commands)
    with pytest.raises(ValueError, match="Unverified"):
        compiler.production(game, game.players[0], 10080)
    commands[ability].append(Record(frame=7000, ability_id=3))
    if upgrade == "DRILLCLAWS":
        with pytest.raises(ValueError, match="Unverified"):
            compiler.production(game, game.players[0], 10080)
        game.tracker_events[1:1] = [
            event("UnitInitEvent", 5100, 20, "Armory"),
            event("UnitDoneEvent", 6100, 20),
        ]
    goal = compiler.production(game, game.players[0], 10080)["goals"][-1]
    assert (goal["kind"], goal["start"], goal["end"]) == (upgrade, 7000, 7000 + duration)
    game.date.year = 2024
    with pytest.raises(ValueError, match="Unsupported"):
        compiler.production(game, game.players[0], 10080)


@pytest.mark.parametrize(
    "race,hall,producer,tech,unit,command,duration",
    [
        ("Terran", "CommandCenter", "Factory", "Armory", "Thor", "BUILDTHOR", 960),
        ("Protoss", "Nexus", "Stargate", "FleetBeacon", "Tempest", "TRAINTEMPEST", 736),
    ],
)
def test_advanced_opening_requires_a_real_order_after_the_tech_is_done(
    race, hall, producer, tech, unit, command, duration, monkeypatch
):
    from companion.opponents import compiler

    original = source(plan(race=race))
    game = original.game
    game.tracker_events = [
        event("UnitBornEvent", 0, 10, hall),
        event("UnitInitEvent", 3100, 20, producer),
        event("UnitDoneEvent", 4060, 20),
        event("UnitInitEvent", 4250, 30, tech),
        event("UnitDoneEvent", 5250, 30),
        event("UnitBornEvent", 5300 + duration, 40, unit, producer_id=20),
    ]
    player = game.players[0]
    commands = {command: []}
    monkeypatch.setattr(compiler, "player_commands", lambda *a: commands)
    with pytest.raises(ValueError, match="Unverified"):
        compiler.production(game, player, 6720)
    commands[command].append(Record(frame=5240, ability_id=3))
    with pytest.raises(ValueError, match="Unverified"):
        compiler.production(game, player, 6720)
    commands[command].append(Record(frame=5300, ability_id=3))
    goal = compiler.production(game, player, 6720)["goals"][-1]
    assert (goal["kind"], goal["start"], goal["end"], goal["producer"]) == (
        unit.upper(),
        5300,
        5300 + duration,
        20,
    )
    game.date.year = 2024
    with pytest.raises(ValueError, match="Unsupported"):
        compiler.production(game, player, 6720)


def test_private_preparation_uses_each_original_and_leaves_existing_pairs_alone(
    tmp_path, monkeypatch
):
    from tools.replay_bots import prepare

    plans = [plan(), plan(pid=2, race="Terran", against="Zerg")]
    monkeypatch.setattr(prepare, "bounded", lambda path, limit: path)
    monkeypatch.setattr(prepare, "inspect", lambda data: data.decode())
    monkeypatch.setattr(prepare, "pairing", lambda *args: plans)
    calls = []

    def compile(source, opening):
        calls.append((source, opening["pid"]))
        return {"source": source} if source != "older" else None

    monkeypatch.setattr(prepare, "compile_strategy", compile)
    args = (tmp_path, "pair", b"first", b"map", (300, 300))
    with pytest.raises(ValueError, match="support replay continuation"):
        prepare.prepare(*args, second=b"older", continuation=True)
    assert not list(tmp_path.iterdir())
    calls.clear()
    prepare.prepare(*args, second=b"second", continuation=True)
    assert calls == [("first", plans[0]["pid"]), ("second", 2)]
    path = tmp_path / "continuations" / "pair-2.json"
    assert json.loads(path.read_bytes()) == {"source": "second"}
    with pytest.raises(FileExistsError):
        prepare.prepare(*args)
    calls.clear()
    prepare.prepare(tmp_path, "ordinary", *args[2:])
    assert calls == []
    assert not (tmp_path / "continuations" / "ordinary-1.json").exists()


def test_practice_trials_require_two_bound_profiles_and_cannot_grant_a_badge(tmp_path):
    from tools.replay_bots import trial, verify

    plans = [plan(), plan(pid=2, race="Terran", against="Zerg")]
    data = [profile(plans[0]), profile(plans[1])]
    data[1]["samples"] = [
        [0, 12, 1, 0, 0, {}, {}],
        [150 * S, 24, 1, 2, 0, {"MARINE": 8}, {"BARRACKS": 2}],
    ]
    data[1].update(research=[], waves=[])
    folder = tmp_path / "continuations"
    folder.mkdir()
    for i, value in enumerate(data, 1):
        (folder / f"pair-{i}.json").write_text(json.dumps(value))
    assert trial.strategies(tmp_path, "pair", plans, 450, 0) == data
    assert trial.strategies(tmp_path, "pair", plans, None, 0) == [None, None]
    for through, passive in [(450, 1), (2701, 0), (300, 0), (True, 0)]:
        with pytest.raises(ValueError):
            trial.strategies(tmp_path, "pair", plans, through, passive)
    with pytest.raises(ValueError, match="continuation"):
        trial.strategies(tmp_path, "pair", plans[::-1], 450, 0)
    (tmp_path / "result.json").write_text(json.dumps({"continuations": ["one", "two"]}))
    with pytest.raises(ValueError, match="cannot verify"):
        verify.install(tmp_path, 1, None, None)


def test_known_contact_only_triggers_a_short_kite_during_cooldown():
    class Position(tuple):
        def towards(self, other, amount):
            assert amount == -1.5
            return (self[0] + amount, self[1])

    moves = []
    ai = Record(
        in_map_bounds=lambda p: True, is_visible=lambda p: True, in_pathing_grid=lambda p: True
    )
    battle = pressure.Pressure(
        Record(
            ai=ai,
            target=(90, 90),
            send=lambda u, action, point: moves.append((action, point)) or True,
        ),
        None,
        "Terran",
    )
    unit = Record(weapon_cooldown=0, position=Position((30, 32)))
    melee = Record(is_structure=False, can_attack_ground=True, ground_range=1, position=(32, 32))
    assert not battle.kite(unit, [melee])
    unit.weapon_cooldown = 7
    assert not battle.kite(unit, [])
    assert battle.kite(unit, [melee])
    assert moves == [("move", (28.5, 32))]
    ai.is_visible = lambda p: False
    assert not battle.kite(unit, [melee])
