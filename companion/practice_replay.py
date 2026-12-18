"""Verify offline multiplayer recordings with no Battle.net map or lobby attributes."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from sc2reader import utils
from sc2reader.decoders import BitPackedDecoder

from .opponents.tracker import participants

MODS = [
    b"Mods/Liberty.SC2Mod",
    b"Mods/Swarm.SC2Mod",
    b"Mods/Void.SC2Mod",
    b"Mods/VoidMulti.SC2Mod",
]
RACES = {"Terr": "Terran", "Prot": "Protoss", "Zerg": "Zerg"}
RESULTS = {0: "Undecided", 1: "Win", 2: "Loss", 3: "Tie"}


class TrackerOnlyError(ValueError):
    """A local recording can be studied but lacks the full replay inputs."""


@dataclass(frozen=True)
class Player:
    pid: int
    name: str
    team_id: int
    play_race: str
    result: str


def load_local_details(game, details):
    # sc2reader 1.9 drops the local mod list on modern clients. Verify the
    # stock multiplayer dependencies from the structured field, never the path.
    raw = BitPackedDecoder(game.archive.read_file("replay.details")).read_struct()
    desc = game.raw_data["replay.initData"]["game_description"]
    if (
        game.versions[1] != 5
        or raw[14] != MODS
        or desc["cache_handles"]
        or desc["has_extension_mod"]
        or desc["has_nonBlizzardExtensionMod"]
        or desc["game_options"]["battle_net"]
        or desc["is_coop_mode"]
        or desc["game_speed"] != 4
        or details["game_speed"] != 4
        or not details["map_name"].strip()
        or not details["file_time"]
    ):
        raise ValueError("Unverified local multiplayer settings.")
    if not game.opt.get("study"):
        raise TrackerOnlyError(
            "Companion cannot verify this replay's map or read its commands. "
            "Use Import replay to review the recorded timings in Practice history."
        )
    game.tracker_only = True
    game.speed = "Faster"
    game.expansion = "LotV"
    game.map_name = details["map_name"]
    game.date = datetime.fromtimestamp(utils.windows_to_unix(details["file_time"]), UTC)


def load_local_players(game):
    """Bind tracker IDs to lobby slots, opposing teams and independent result records."""
    meta = json.loads(game.archive.read_file("replay.gamemetadata.json"))
    details = game.raw_data["replay.details"]["players"]
    slots = game.raw_data["replay.initData"]["lobby_state"]["slots"]
    setup = [e for e in game.tracker_events if e.name == "PlayerSetupEvent"]
    by_team = {p["team"]: p for p in details}
    by_pid = {p["PlayerID"]: p for p in meta["Players"]}
    users = [e.uid for e in setup if e.type == 1]
    if (
        meta["Title"] != game.map_name
        or meta["GameVersion"] != game.release_string
        or game.frames <= 0
        or len(details) != 2
        or len(by_team) != 2
        or len(meta["Players"]) != 2
        or len(by_pid) != 2
        or any(type(pid) is not int or not 1 <= pid <= 16 for pid in by_pid)
        or len(setup) != 2
        or not users
        or len(set(users)) != len(users)
        or {e.pid for e in setup} != by_pid.keys()
        or {e.sid for e in setup} != {i for i, slot in enumerate(slots) if slot["control"]}
    ):
        raise ValueError("Local replay participants do not match.")

    players = []
    for event in setup:
        slot = slots[event.sid]
        detail = by_team[slot["team_id"]]
        player = by_pid[event.pid]
        if (
            event.frame != 0
            or event.type not in (1, 2)
            or slot["control"] != event.type + 1
            or detail["control"] != slot["control"]
            or slot["observe"]
            or detail["observe"]
            or event.uid != slot["user_id"]
            or (event.uid is None) != (event.type == 2)
            or not detail["name"].strip()
            or RACES[player["AssignedRace"]] != detail["race"]
            or RESULTS[detail["result"]] != player["Result"]
        ):
            raise ValueError("Conflicting local replay player data.")
        # sc2reader exposes the lobby's zero-based team as a one-based team ID.
        players.append(
            Player(event.pid, detail["name"], detail["team"] + 1, detail["race"], player["Result"])
        )
    # SaveReplay before a final score records 0 / Undecided on both sides.
    # Preserve these games in Practice history without inventing a winner.
    if sorted(p.result for p in players) not in (
        ["Loss", "Win"],
        ["Tie", "Tie"],
        ["Undecided", "Undecided"],
    ):
        raise ValueError("Conflicting local replay results.")
    game.players = players
    participants(game)
