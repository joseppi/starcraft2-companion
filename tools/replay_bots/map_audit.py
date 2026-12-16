"""Check Adaptive layouts offline. No game, downloads, ticket writes or verification."""

import argparse
import json
from collections import Counter
from dataclasses import asdict, replace
from functools import lru_cache
from pathlib import Path

from companion.imports import MAX_REPLAY, decode_replay
from companion.opponents import controller, starts
from companion.opponents.anchors import blueprint
from companion.opponents.moves import dispatch_time, objective
from companion.opponents.rules import PRODUCTION, footprint_radius
from companion.opponents.sites import (
    Allocator,
    destinations,
    estimated_creep,
    estimated_power,
    lanes,
    pad,
    shape,
)
from companion.opponents.tickets import Catalog, bounded, checked
from companion.opponents.tracker import FPS, participants
from companion.opponents.transfer import Transfers, editions
from companion.play.client import SUPPORTED_BUILD
from tools.queenbot_combat import raid_approach
from tools.replay_bots.offline import decision_checks, tracker_samples


@lru_cache(maxsize=8)
def recorded(directory, source, arena):
    """Keep the original economy only. Never reuse balances from another game or slot."""
    data = checked(directory / f"{source}.SC2Replay", source, MAX_REPLAY)
    if not data:
        raise ValueError("Missing or changed source replay for economy checks.")
    game = decode_replay(data)
    if game.map_hash != arena:
        raise ValueError("The source replay uses a different map edition.")
    return {
        (pid, player.play_race): tracker_samples(game, pid)
        for pid, player in participants(game).items()
    }


def inspect_sites(plan, pattern, terrain, sites):
    """Independently check the resulting footprints and the routes between them."""
    claimed = set()
    protected = lanes(terrain, terrain.sides[sites.home])
    bases = {b.center: b for b in terrain.bases}
    ready = {sites.home: 0}
    counts = Counter()
    grid = bytearray(terrain.walk)
    for i, a in sorted(pattern.anchors.items()):
        g = plan["goals"][i]
        kind, xy = g["kind"], sites.tiles[i]
        if a.shared is not None:
            if xy != sites.tiles[a.shared]:
                raise ValueError(f"Lost shared tile at step {i + 1}.")
            counts["shared"] += 1
            continue
        if a.role == "queen":
            if xy not in sites.bases:
                raise ValueError("Queen assigned to an unknown base.")
            continue
        warp = a.role == "warp"
        size = 1 if warp else int(2 * footprint_radius(kind))
        requires_pad = kind in PRODUCTION
        cells = set(shape(xy, size, requires_pad))
        if not claimed.isdisjoint(cells):
            raise ValueError(f"Overlapping reservation for {kind} at step {i + 1}.")
        if a.role == "gas":
            if xy not in bases[sites.bases[a.base]].gas or not terrain.gas_access(sites.home, xy):
                raise ValueError("No matching gas at the assigned base.")
        else:
            if not terrain.flat(xy, size) or not terrain.trail(sites.home, xy):
                raise ValueError(f"Inaccessible {kind} at step {i + 1}.")
            if a.role == "town":
                if xy != sites.bases[a.base]:
                    raise ValueError("Town hall misses its resource cluster.")
                ready[xy] = g["end"]
            elif not protected.isdisjoint(cells):
                raise ValueError(f"{kind} blocks an approach at step {i + 1}.")
            if requires_pad:
                if not terrain.flat(pad(xy), 2):
                    raise ValueError(f"Missing add-on clearance for step {i + 1}.")
                counts["addon_space"] += 1
            if a.power is not None:
                n = sites.powered_by[i]
                pylon = plan["goals"][n]
                if (
                    pylon["kind"] != "PYLON"
                    or pylon["end"] > g["start"] + 2 * FPS
                    or not estimated_power(terrain, xy, sites.tiles[n], warp=warp)
                ):
                    raise ValueError(f"No estimated power for step {i + 1}.")
                counts["power"] += 1
            if plan["race"] == "Zerg" and a.role not in {"town", "macro"}:
                if not any(
                    end <= g["start"] + FPS and estimated_creep(terrain, xy, bases[base], size)
                    for base, end in ready.items()
                ):
                    raise ValueError(f"No estimated creep for step {i + 1}.")
                counts["creep"] += 1
        counts[a.role] += 1
        if not warp:
            claimed.update(cells)
            for cell in cells:
                grid[terrain.index(cell)] = 0

    # Conservative test with every planned footprint occupied at once, including
    # lifted buildings, pads and Depots. Use the same height transitions as preflight.
    points = destinations(terrain, sites)
    costs, _ = replace(terrain, walk=bytes(grid)).distances(points.rally)
    if any(costs[terrain.index(pos)] < 0 for pos in asdict(points).values()):
        raise ValueError("An opening footprint disconnects a rally, attack or drop target.")
    targets = asdict(points)
    intent = objective(plan)
    if intent in {"oracle", "mutalisk", "banshee", "drop"}:
        line = sites.worker_line if intent == "mutalisk" else points.drop
        targets["air"] = raid_approach(
            sites.home, sites.enemy, sites.enemy_natural, line, terrain.playable
        )
    return dict(counts), targets


def check(plan, spec, terrain, start, *, prices=None, samples=(), block=False):
    """Run the same scheduling decisions on the original timeline at the new start."""
    spec.check(plan)
    key, sites = spec.for_spawn(start, terrain.sides[start].enemy.center)
    active = sites.apply(plan, spec.pattern, spec.arena, spec.target, key)
    if active["goals"] != [
        {**g, "site": sites.tiles.get(i)} for i, g in enumerate(plan["goals"])
    ] or dispatch_time(active) != dispatch_time(plan):
        raise ValueError("The opening order or dispatch schedule changed.")
    counts, targets = inspect_sites(active, spec.pattern, terrain, sites)
    checks = decision_checks(active, prices=prices, samples=samples)
    output = {
        "branch": key,
        "spawn": start,
        "steps": len(plan["goals"]),
        "sites": counts,
        "targets": targets,
        "schedule": checks,
        "intent": objective(active),
        "dispatch": dispatch_time(active),
        "relocated_pylons": len(spec.pattern.shifted),
    }
    if block:
        for i, a in sorted(spec.pattern.anchors.items()):
            if a.role not in {"production", "ramp", "defense"}:
                continue
            tile = tuple(map(int, sites.tiles[i]))
            alternate = Allocator(plan, spec.pattern, terrain, start, blocked=[tile]).allocate()
            if sites.tiles[i] == alternate.tiles[i]:
                raise ValueError("A denied building was assigned to the same tile.")
            inspect_sites(plan, spec.pattern, terrain, alternate)
            output["blocked_step"] = i + 1
            break
    return output


def scan(catalog, tickets, targets, revision, *, prices=None, block=False, replays=None):
    cache = Transfers()
    sources = []
    for ticket in sorted(tickets, key=lambda t: t.map_id):
        info = {
            "key": ticket.key,
            "race": ticket.race,
            "style": ticket.style,
            "mode": "adaptive",
            "controller": revision,
        }
        try:
            plan, archive = catalog.resolve(ticket)
            starts.require(catalog, plan)
            pattern = blueprint(plan, cache.terrain(ticket.map_id, archive))
            samples = ()
            if replays:
                data = recorded(replays, plan["replay_sha256"], ticket.map_id)
                samples = data.get((plan["pid"], plan["race"]))
                if not samples:
                    raise ValueError("No matching player statistics in the source replay.")
            info["economy_samples"] = len(samples)
            sources.append((info, plan, pattern, samples))
        except (OSError, ValueError) as exc:
            yield {**info, "result": "unsupported", "reason": str(exc)}
            continue
    for target in targets:
        try:
            board = cache.terrain(target.digest, catalog.map_data(target.digest))
        except (OSError, ValueError) as exc:
            yield {"target": target.digest, "result": "incompatible", "reason": str(exc)}
            continue
        for info, plan, pattern, samples in sources:
            case = {**info, "target": target.digest, "arena": target.label}
            try:
                spec = cache.layout(plan, pattern, target, board, revision)
            except (OSError, ValueError) as exc:
                yield {**case, "result": "incompatible", "reason": str(exc)}
                continue
            for home in board.starts:
                try:
                    row = check(
                        plan, spec, board, home, prices=prices, samples=samples, block=block
                    )
                    result = "review" if row["schedule"]["missing"] else "checked"
                    yield {**case, **row, "result": result}
                except ValueError as exc:
                    yield {**case, "result": "review", "spawn": home, "reason": str(exc)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path, help="Local replay-opponents directory")
    parser.add_argument("output", type=Path, help="New private JSONL report")
    parser.add_argument(
        "--ticket", action="append", help="Ticket key, repeat to select multiple openings"
    )
    parser.add_argument("--map", action="append", help="Installed map label or SHA-256, repeatable")
    parser.add_argument(
        "--block", action="store_true", help="Also deny the first ordinary building site"
    )
    parser.add_argument("--costs", type=Path, help="Local JSON of worker prices by unit or upgrade")
    parser.add_argument(
        "--replays", type=Path, help="Also check economy from original <sha256>.SC2Replay files"
    )
    args = parser.parse_args()
    prices = json.loads(bounded(args.costs, 256 * 1024)) if args.costs else {}
    if not isinstance(prices, dict) or not all(
        isinstance(v, list) and len(v) == 2 and all(type(n) is int and n >= 0 for n in v)
        for v in prices.values()
    ):
        parser.error("Prices must be pairs of mineral and gas costs.")
    catalog = Catalog(args.library, args.library, SUPPORTED_BUILD)
    tickets, errors = catalog.list()
    targets = editions(catalog, tickets)
    if args.ticket:
        tickets = [t for t in tickets if t.key in args.ticket]
        if set(args.ticket) - {t.key for t in tickets}:
            parser.error("Unknown or unavailable ticket.")
    if args.map:
        labels = {n for e in targets for n in (e.label, e.digest)}
        if set(args.map) - labels:
            parser.error("Unknown or unavailable map edition.")
        targets = [e for e in targets if e.label in args.map or e.digest in args.map]
    revision = controller.current()
    if not tickets or not targets or not revision:
        parser.error("Need installed tickets, maps and a local controller.")
    totals = Counter()
    with args.output.open("x", encoding="utf-8") as out:
        for row in scan(
            catalog,
            tickets,
            targets,
            revision,
            prices=prices,
            block=args.block,
            replays=args.replays,
        ):
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
            totals[row["result"]] += 1
    print(json.dumps({"offline": dict(totals), "unreadable": errors}))
    return int(bool(totals["review"] or errors))


if __name__ == "__main__":
    raise SystemExit(main())
