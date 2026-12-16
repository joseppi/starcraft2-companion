"""Compile a local ZvT replay into a verified QueenBot opening. Never launches SC2."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from companion.imports import MAX_REPLAY, decode_replay
from companion.map_depot import MAX_MAP
from companion.opponents.layout import layout, map_layout
from companion.opponents.zerg import compile_opening, orient, validate

__all__ = ["compile_plan", "layout", "map_layout"]


def compile_plan(data, seconds, map_data=None):
    """Use only the exact, digest-verified local map edition and a bounded opening."""
    from companion.opponents.tracker import participants

    replay = decode_replay(data)
    opening = compile_opening(replay, seconds)
    opening.update(map_layout(opening, map_data))
    participants(replay)
    for start in (opening["origin"], opening["other"]):
        validate(orient(opening, start))
    return {
        "replay_sha256": sha256(data).hexdigest(),
        "release": replay.release_string,
        "map_name": replay.map_name,
        **opening,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replay", type=Path)
    parser.add_argument(
        "--until", type=int, required=True, help="Opening endpoint in game seconds, up to 450"
    )
    parser.add_argument(
        "--map", type=Path, help="Exact local SC2Map or s2ma if unavailable in the cache"
    )
    parser.add_argument("--out", type=Path, required=True, help="New private JSON file")
    args = parser.parse_args()
    with args.replay.open("rb") as stream:
        data = stream.read(MAX_REPLAY + 1)
    map_data = None
    if args.map:
        with args.map.open("rb") as stream:
            map_data = stream.read(MAX_MAP + 1)
    plan = compile_plan(data, args.until, map_data)
    with args.out.open("x", encoding="utf-8") as file:
        json.dump(plan, file, indent=2)
    print(f"{len(plan['goals'])} opening steps for {plan['map_name']}")


if __name__ == "__main__":
    main()
