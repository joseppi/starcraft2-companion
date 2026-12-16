"""Exercise player roles and coaching from synthetic local protocol messages."""

from itertools import product
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from s2clientprotocol import raw_pb2 as raw
from s2clientprotocol import sc2api_pb2 as sc

from companion.play import client, profiles, queenbot, replay_match
from companion.play.telemetry import Event, Tracker, unit_names


def practice_game(pid, spec, info):
    game = client.LocalGame(SimpleNamespace(pid=100 + pid), None, spec)
    game.status = sc.in_game
    game.request = Mock(
        side_effect=lambda action, **_: (
            info if action == "game_info" else SimpleNamespace(player_id=pid)
        )
    )
    return game


@pytest.mark.parametrize(("human", "opponent"), tuple(product(client.RACES, repeat=2)))
def test_offline_participants_join_and_verify_by_id_including_mirrors(human, opponent):
    spec = client.MatchSpec(human=human, opponent=opponent, use_hotkeys=False)
    info = sc.ResponseGameInfo(map_name=spec.arena)
    # A bot can report first, including in a mirror.
    other = info.player_info.add(
        player_id=1,
        type=sc.Computer,
        race_requested=client.RACES[opponent],
        difficulty=client.LEVELS[spec.difficulty],
    )
    mine = info.player_info.add(
        player_id=2,
        type=sc.Participant,
        race_actual=client.RACES[human],
        race_requested=client.RACES[human],
    )
    player = practice_game(2, spec, info)
    player.join(b"map")
    create, join = player.request.call_args_list
    assert create.kwargs["player_setup"][1]["race"] == client.RACES[opponent]
    assert join.kwargs["race"] == client.RACES[human]
    assert player.verify() == spec.arena
    player.restart()
    assert any(call.args == ("restart_game",) for call in player.request.call_args_list)
    invalid = next(value for key, value in client.RACES.items() if key != human)
    mine.race_actual = invalid
    with pytest.raises(RuntimeError):
        player.verify()
    mine.race_actual = client.RACES[human]

    other.type = sc.Participant
    bot = practice_game(1, spec, info)
    for game, race, controller in ((player, human, False), (bot, opponent, True)):
        replay_match.join(game, race, range(6), controller=controller)
        command = game.request.call_args.kwargs
        assert command["race"] == client.RACES[race]
        assert ("feature_layer" in command["options"]) == controller
        assert not command["options"]["raw_affects_selection"]
    seats = [(player, human), (bot, opponent)]
    replay_match.verify(seats, spec.arena)
    mine.race_actual = invalid
    with pytest.raises(RuntimeError):
        replay_match.verify(seats, spec.arena)
    mine.race_actual = client.RACES[human]
    bot.player = player.player
    with pytest.raises(RuntimeError, match="distinct"):
        replay_match.verify(seats, spec.arena)


@pytest.mark.parametrize("human", client.RACES)
def test_dark_preset_keeps_the_human_controls_even_when_both_play_zerg(human):
    info = sc.ResponseGameInfo(map_name=queenbot.ARENA)
    spec = queenbot.QueenMatch(False, human)
    player, bot = (practice_game(i, spec, info) for i in (1, 2))
    for game, race, controller in ((player, human, False), (bot, "Zerg", True)):
        queenbot.join(game, race, range(6), controller=controller)
        command = game.request.call_args.kwargs
        assert command["options"]["score"] == controller
        assert ("feature_layer" in command["options"]) == controller
        assert command["race"] == client.RACES[race]
        info.player_info.add(
            player_id=game.player, type=sc.Participant, race_requested=command["race"]
        )
    queenbot.verify(player, bot, human)
    info.player_info[1].race_actual = client.RACES["Protoss"]
    with pytest.raises(RuntimeError):
        queenbot.verify(player, bot, human)


@pytest.mark.parametrize(
    ("race", "worker", "key"),
    [
        ("Terran", "SCV", "Barracks"),
        ("Zerg", "Drone", "SpawningPool"),
        ("Protoss", "Probe", "Gateway"),
    ],
)
def test_profile_checks_only_the_human_worker_commands(race, worker, key):
    keys = f"{race}Build/{worker}=V\n{key}/{worker}=B\nBarracks/Drone=Z"
    assert profiles.controls(keys.encode(), race) == {key: "VB"}


def seen(obs, tag, unit_type, progress, owner=7):
    return obs.raw_data.units.add(
        tag=tag,
        unit_type=unit_type,
        build_progress=progress,
        owner=owner,
        display_type=raw.Visible,
        alliance=raw.Self if owner == 7 else raw.Enemy,
    )


@pytest.mark.parametrize(
    ("race", "home", "building", "name", "transformed"),
    [
        ("Zerg", "Hatchery", "SpawningPool", "Spawning Pool", "Lair"),
        ("Protoss", "Nexus", "Gateway", "Gateway", "WarpGate"),
    ],
)
def test_human_timing_uses_own_foundations_and_preserves_numbers_through_morphs(
    race, home, building, name, transformed
):
    data = sc.ResponseData()
    for uid, kind in enumerate([home, building, transformed, "Egg", "Overlord"], 1):
        data.units.add(unit_id=uid, name=kind, ability_id=100 + uid, available=True)
    names = unit_names(Mock(request=Mock(return_value=data)), race=race)
    tracker = Tracker(7, names)
    response = sc.ResponseObservation()
    obs = response.observation
    obs.player_common.player_id = 7
    obs.game_loop = 300
    seen(obs, 1, 1, 0.1)
    seen(obs, 2, 1, 1)
    structure = seen(obs, 3, 2, 0.3)
    seen(obs, 4, 2, 0.1, owner=2)
    seen(obs, 5, 5, 1)
    egg = seen(obs, 6, 4, 0.3)
    egg.orders.add(ability_id=105, progress=0.1)
    sample = tracker.read(response)
    assert sample.events[:3] == (
        Event(300, home, 2, "started"),
        Event(300, home, 1, "present"),
        Event(300, name, 1, "started"),
    )
    assert sample.events[3:] == ((Event(300, "Overlord", 1, "started"),) if race == "Zerg" else ())
    obs.game_loop += 5
    structure.build_progress = 1
    assert tracker.read(response).events == (Event(305, name, 1, "complete"),)
    obs.game_loop += 5
    obs.raw_data.units[1 if race == "Zerg" else 2].unit_type = 3
    assert not tracker.read(response).events
    obs.player_common.player_id = 2
    with pytest.raises(ValueError, match="participant"):
        tracker.read(response)
