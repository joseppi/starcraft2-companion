"""Prepare immutable input files for a private, stepped replay pair. No game launch."""

import argparse
import re
from pathlib import Path

from companion.map_depot import MAX_MAP
from companion.opponents.compiler import compile_player
from companion.opponents.rules import TAGS
from companion.opponents.sources import inspect
from companion.opponents.strategy import compile_strategy
from companion.opponents.tickets import MAX_REPLAY, atomic, bounded, digest, encode, validate


def pairing(games, participants, seconds, styles, data):
    """Use the original pair by default. Allow different games on the exact same map."""
    if len(games) != 2 or any(game.game.map_hash != digest(data) for game in games):
        raise ValueError("Both players require the same exact replay map.")
    pids = participants or (games[0].players[0][0], games[1].players[1][0])
    if len(set(zip((g.digest for g in games), pids, strict=True))) != 2:
        raise ValueError("Choose distinct replay participants.")
    plans = []
    for game, pid, cutoff, style in zip(games, pids, seconds, styles or (None, None), strict=True):
        if pid not in {p[0] for p in game.players} or not 1 <= cutoff <= game.maximum:
            raise ValueError("Select an available player and opening duration.")
        plan = compile_player(game.game, game.digest, pid, cutoff, data, style=style)
        validate(plan)
        plans.append(plan)
    for i, plan in enumerate(plans):
        if plan["against"] != plans[1 - i]["race"]:
            raise ValueError("A private pair must preserve each source matchup.")
    return plans


def prepare(
    root, pair, replay, arena, seconds, players=None, styles=None, second=None, continuation=False
):
    if not re.fullmatch(r"[a-z0-9-]{1,48}", pair):
        raise ValueError("Invalid trial ID.")
    paths = [root / "plans" / f"{pair}-{n}.json" for n in (1, 2)]
    profiles = [root / "continuations" / path.name for path in paths]
    if any(p.exists() for p in paths + profiles) or (root / "games" / pair).exists():
        raise FileExistsError("Use a new pair ID to preserve previous inputs and results.")
    game = inspect(bounded(replay, MAX_REPLAY))
    other = inspect(bounded(second, MAX_REPLAY)) if second else game
    data = bounded(arena, MAX_MAP)
    plans = pairing((game, other), players, seconds, styles, data)
    if continuation:
        strategies = [
            compile_strategy(source, plan)
            for source, plan in zip((game, other), plans, strict=True)
        ]
        if None in strategies:
            raise ValueError("Both original recordings must support replay continuation.")
        for path, strategy in zip(profiles, strategies, strict=True):
            atomic(path, encode(strategy))
    atomic(root / "maps" / (digest(data) + ".s2ma"), data)
    for path, plan in zip(paths, plans, strict=True):
        atomic(path, encode(plan))
    return plans


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("pair")
    parser.add_argument("replay", type=Path)
    parser.add_argument("arena", type=Path)
    parser.add_argument("--second", type=Path, help="Optional second source on the exact map.")
    parser.add_argument("--seconds", nargs=2, type=int, required=True)
    parser.add_argument("--players", nargs=2, type=int, help="Actual player IDs in source order.")
    parser.add_argument("--styles", nargs=2, choices=TAGS, help="After reviewing both players.")
    parser.add_argument(
        "--continuation", action="store_true", help="Prepare both strategies for a --through trial."
    )
    for plan in prepare(**vars(parser.parse_args())):
        print(plan["player"], plan["race"], plan["style"], len(plan["goals"]), "steps")
