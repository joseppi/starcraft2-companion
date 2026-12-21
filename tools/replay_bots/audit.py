"""Measure opening compatibility on local replays, without running a bot or saving tickets."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from companion.imports import MAX_REPLAY, decode_replay
from companion.map_depot import DIGEST, MAX_MAP
from companion.opponents.compiler import compile_player
from companion.opponents.tickets import bounded, checked, digest, validate
from companion.opponents.tracker import FPS, PATCHES, participants, products
from tools.replay_bots.offline import decision_checks, tracker_samples, zerg_attack


def compile_side(game, source, pid, limit, data, *, prices=None):
    seconds = min(limit, int(game.frames / FPS))
    try:
        if seconds < 1:
            raise ValueError("No complete second of play.")
        if game.release_string not in PATCHES:
            raise ValueError("Unvalidated replay version.")
        if data is None:
            raise ValueError("Missing or mismatched map.")
        plan = compile_player(game, source, pid, seconds, data)
        validate(plan)
    except ValueError as exc:
        return {"seconds": seconds, "error": str(exc)}
    result = {
        "seconds": seconds,
        "goals": len(plan["goals"]),
        "tag": plan["style"],
        "kinds": dict(Counter(j["kind"] for j in plan["goals"])),
        "move": plan.get("move"),
    }
    if prices is not None:
        try:
            if plan["race"] == "Zerg":
                result["zerg_attack"] = zerg_attack(plan)
            result["diagnostics"] = decision_checks(plan, tracker_samples(game, pid), prices)
        except ValueError as exc:
            # A scheduler regression must stay visible. Dropping this game
            # would also silently remove the unaffected side from the sample.
            result["diagnostic_error"] = str(exc)
    return result


def audit_game(source, raw, maps, cutoffs, *, prices=None):
    game = decode_replay(raw)
    players = participants(game)
    army = defaultdict(list)
    for frame, pid, kind, _ in products(game):
        army[pid].append((round(frame / FPS, 2), kind))
    arena = game.map_hash
    data = None
    if DIGEST.fullmatch(arena or ""):
        data = checked(maps / f"{arena}.s2ma", arena, MAX_MAP)
    results = []
    for pid, player in players.items():
        tests = {str(n): compile_side(game, source, pid, n, data, prices=prices) for n in cutoffs}
        results.append(
            {"pid": pid, "race": player.play_race[0], "units": army[pid], "tests": tests}
        )
    return {"sha": source, "map": arena, "patch": game.release_string, "players": results}


def scan(replays, maps, cutoffs, *, prices=None):
    """Deduplicate by actual file contents. Excluded games never affect frequencies."""
    seen = set()
    for path in sorted(replays.iterdir()):
        if path.suffix.casefold() != ".sc2replay" or not path.is_file():
            continue
        source = None
        try:
            raw = bounded(path, MAX_REPLAY)
            source = digest(raw)
            if source in seen:
                continue
            seen.add(source)
            yield audit_game(source, raw, maps, cutoffs, prices=prices)
        except (ValueError, OSError) as exc:
            yield {"sha": source, "excluded": str(exc)}


def summarize(rows):
    by_race = defaultdict(Counter)
    samples = Counter()
    coverage = defaultdict(Counter)
    checks = defaultdict(Counter)
    excluded = Counter()
    games = 0
    for row in rows:
        if "excluded" in row:
            excluded[row["excluded"]] += 1
            continue
        games += 1
        sides = row["players"]
        for i, player in enumerate(sides):
            race = player["race"]
            units = sorted({kind for _, kind in player["units"]})
            for group in (race, race + "v" + sides[1 - i]["race"]):
                samples[group] += 1
                by_race[group].update(units)
        for limit in sides[0]["tests"]:
            ok = ["goals" in p["tests"][limit] for p in sides]
            tally = coverage[limit]
            tally["compiled"] += sum(ok)
            tally["both"] += all(ok)
            tally["either"] += any(ok)
            for player, success in zip(sides, ok, strict=True):
                tally[player["race"]] += success
                result = player["tests"][limit]
                if "diagnostic_error" in result:
                    checks[limit]["errors"] += 1
                if "diagnostics" in result:
                    stats = result["diagnostics"]
                    checks[limit]["sides"] += 1
                    checks[limit]["missing"] += len(stats["missing"])
                    checks[limit].update({k: v for k, v in stats.items() if k != "missing"})
    groups = {}
    for group, n in sorted(samples.items()):
        kinds = by_race[group]
        common = [
            k
            for k, count in kinds.most_common()
            if (count * 5 >= n if len(group) == 1 else n >= 20 and count * 100 >= 35 * n)
        ]
        groups[group] = {"sides": n, "counts": dict(kinds.most_common()), "common": common}
    return {
        "games": games,
        "openings": 2 * games,
        "excluded": dict(excluded),
        "coverage": dict(coverage),
        "checks": dict(checks),
        "frequencies": groups,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("replays", type=Path, help="Folder of .SC2Replay files")
    parser.add_argument("maps", type=Path, help="Local map folder containing <sha256>.s2ma")
    parser.add_argument("output", type=Path, help="New .jsonl file for per-game results")
    parser.add_argument("--seconds", type=int, nargs="+", default=[240, 300, 450])
    parser.add_argument(
        "--checks", action="store_true", help="Check scheduling and Zerg opening attacks offline"
    )
    parser.add_argument("--costs", type=Path, help="Local JSON of worker prices by unit or upgrade")
    args = parser.parse_args()
    prices = {} if args.checks else None
    if args.costs:
        prices = json.loads(bounded(args.costs, 256 * 1024))
        if not isinstance(prices, dict) or not all(
            isinstance(v, list) and len(v) == 2 and all(type(n) is int and n >= 0 for n in v)
            for v in prices.values()
        ):
            parser.error("Prices must be pairs of mineral and gas costs.")
    if not all(1 <= n <= 450 for n in args.seconds):
        parser.error("Choose opening cutoffs between 1 and 450 seconds.")
    if not (args.replays.is_dir() and args.maps.is_dir()):
        parser.error("Provide the original replay and local map directories.")
    with args.output.open("x", encoding="utf-8") as out:
        for record in scan(args.replays, args.maps, sorted(set(args.seconds)), prices=prices):
            print(json.dumps(record, separators=(",", ":")), file=out, flush=True)
    with args.output.open(encoding="utf-8") as stream:
        print(json.dumps(summarize(map(json.loads, stream)), indent=2))


if __name__ == "__main__":
    main()
