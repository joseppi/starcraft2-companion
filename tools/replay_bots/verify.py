"""Install a local ticket only after replaying its recorded evidence through the scorer."""

import argparse
from pathlib import Path

from companion.imports import MAX_REPLAY
from companion.map_depot import MAX_MAP
from companion.opponents import controller
from companion.opponents.tickets import atomic, checked, digest, encode, save, timing_path
from companion.play.client import SUPPORTED_BUILD

from .measure import assess, load, paired_inputs
from .player import (
    GROUP_TRIAL,
    NATURAL_BUST_TRIAL,
    NATURAL_WALL_TRIAL,
    RAMP_ESCORT_TRIAL,
    WALL_TRIAL,
)


def tested_controller(trial, game):
    """Reconstruct the identifier from the frozen files, never today's code alone."""
    identifier = game.get("controller")
    if (
        not identifier
        or identifier != game.get("controller_after")
        or game.get("step") != controller.PLAY_STEP
    ):
        raise ValueError("Missing or changed controller. A new local trial is required.")
    folder = trial / "source"
    source = controller.manifest(folder, controller.sources(folder))
    runtime = load(trial / "runtime.json")
    if (
        source != game.get("source")
        or identifier != controller.fingerprint(source, runtime, game["step"])
        or identifier != controller.current()
    ):
        raise ValueError("This worker or runtime differs from the tested controller. Retest it.")
    return identifier


def timing_notes(library, proof, score):
    """Save display-only details separately so historical cards remain byte-identical."""
    outliers = [[g["step"], g["delta"]] for g in score["goals"] if abs(g["delta"]) > 30]
    if outliers:
        atomic(
            timing_path(library, proof),
            encode({"steps": outliers, "milestone": score["signature"]}),
        )


def install(trial, slot, maps, library):
    game = load(trial / "result.json")
    if "group_dispatch" in game or any(
        (trial / side / GROUP_TRIAL).exists() for side in ("1", "2")
    ):
        raise ValueError("A group dispatch experiment cannot verify either opening.")
    if "ramp_escort" in game or any(
        (trial / side / RAMP_ESCORT_TRIAL).exists() for side in ("1", "2")
    ):
        raise ValueError("A ramp-escort experiment cannot verify either opening.")
    if "raised_wall" in game or any((trial / side / WALL_TRIAL).exists() for side in ("1", "2")):
        raise ValueError("A raised-wall experiment cannot verify either opening.")
    if "natural_wall" in game or any(
        (trial / side / NATURAL_WALL_TRIAL).exists() for side in ("1", "2")
    ):
        raise ValueError("A natural-wall experiment cannot verify either opening.")
    if "natural_bust" in game or any(
        (trial / side / NATURAL_BUST_TRIAL).exists() for side in ("1", "2")
    ):
        raise ValueError("A natural-bust experiment cannot verify either opening.")
    if "continuations" in game:
        raise ValueError("A long practice simulation cannot verify an opening.")
    if slot not in (1, 2) or game.get("build") != SUPPORTED_BUILD or game["passive"] == slot:
        raise ValueError("This is not a controlled participant on the supported client.")
    if (
        not isinstance(game.get("plans"), list)
        or len(game["plans"]) != 2
        or not game.get("peer")
        or game.get("recording") == game["peer"]
    ):
        raise ValueError("Verification needs both input digests and two independent recordings.")
    identifier = tested_controller(trial, game)
    plan = paired_inputs(trial, game)[slot - 1]
    score = assess(trial, slot)
    if (
        not score
        or score["status"] != "Passed"
        or score["issues"]
        or score["confirmed"] != len(plan["goals"])
        or not score["sustained"]
        or not score["move"]["passed"]
        or plan.get("custom")
        or score["source"] != plan["replay_sha256"]
        or score["pid"] != plan["pid"]
    ):
        raise ValueError("Ticket has no matching local pass.")
    replay = checked(trial / "trial.SC2Replay", game["recording"], MAX_REPLAY)
    peer = checked(trial / "peer.SC2Replay", game["peer"], MAX_REPLAY)
    data = checked(maps / (plan["map_sha256"] + ".s2ma"), plan["map_sha256"], MAX_MAP)
    if not replay or not peer or not data:
        raise ValueError("Missing or modified recording or map.")
    placements = score["sites"] + score["pads"] + score["warps"]
    deltas = [goal["delta"] for goal in score["goals"]]
    proof = {
        "controller": identifier,
        "status": score["status"],
        "build": game["build"],
        "plan": digest(encode(plan)),
        "recording": game["recording"],
        "peer": game["peer"],
        "passive": bool(game["passive"]),
        "confirmed": score["confirmed"],
        "within_30s": sum(abs(delta) <= 30 for delta in deltas),
        "largest_delta": max(deltas, key=abs),
        "spawn": score["spawn"],
        "timing": score["timing"],
        "launch_delta": score["move"].get("launch_delta") if plan.get("move") else None,
        "placements": len(placements),
        "max_offset": max((item["offset"] for item in placements), default=0),
    }
    atomic(library / "recordings" / (game["recording"] + ".SC2Replay"), replay)
    atomic(library / "recordings" / (game["peer"] + ".SC2Replay"), peer)
    timing_notes(library, proof, score)
    return save(library, plan, data, evidence=proof)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", type=Path)
    parser.add_argument("slot", type=int, choices=(1, 2))
    parser.add_argument("maps", type=Path)
    parser.add_argument("library", type=Path)
    args = parser.parse_args()
    print(install(args.trial, args.slot, args.maps, args.library))
