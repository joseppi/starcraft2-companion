"""Offline replay evidence for reviewing practice benchmarks. No names or build titles needed."""

import argparse
import hashlib
import json
from math import dist
from pathlib import Path

import sc2reader
from sc2reader.engine.plugins.selection import SelectionTracker

from companion.planning.profiles import PROFILES
from companion.planning.reference import GAME5_DROP, GAME5_HASH
from companion.planning.spec import LOOPS


class Tracker(SelectionTracker):
    def _deselect(self, selection, mode, data):
        if mode == "OneIndices":
            return [x for i, x in enumerate(selection) if i not in data], any(
                i >= len(selection) for i in data
            )
        return super()._deselect(selection, mode, data)


combat = {
    "Marine",
    "Marauder",
    "Reaper",
    "Ghost",
    "Hellion",
    "HellionTank",
    "WidowMine",
    "Cyclone",
    "SiegeTank",
    "Thor",
    "VikingFighter",
    "Liberator",
    "Medivac",
    "Raven",
    "Banshee",
    "Battlecruiser",
}


def extract(game, pid):
    allbirths = {e.unit_id: e for e in game.events if e.name in ("UnitBornEvent", "UnitInitEvent")}
    starts = {
        e.control_pid: e.location
        for e in allbirths.values()
        if not e.frame and e.unit_type_name in ("CommandCenter", "Nexus", "Hatchery")
    }
    home = starts.pop(pid)
    foe, away = starts.popitem()

    def side(x):
        return round((dist(x[:2], home) - dist(x[:2], away)) / dist(home, away), 3)

    mine = {k: v for k, v in allbirths.items() if v.control_pid == pid}
    troops = {k: i for i, (k, e) in enumerate(mine.items()) if e.unit_type_name in combat}
    tracker = Tracker()
    tracker.handleInitGame(None, game)
    lost, orders, obs, tech, struct, morph = [], [], [], [], [], []
    for e in game.events:
        f = e.frame
        if f > LOOPS * 900:
            break
        if e.name == "UnitTypeChangeEvent" and e.unit_id in troops:
            morph.append([f, troops[e.unit_id], e.unit_type_name])
        if e.name == "UnitPositionsEvent":
            obs.extend([f, troops[u.id], side(x), x] for u, x in e.units.items() if u.id in troops)
        if e.name == "UnitDiedEvent" and e.unit_id in allbirths:
            victim = allbirths[e.unit_id]
            if (
                victim.control_pid in (pid, foe)
                and e.killer_pid in (pid, foe)
                and victim.control_pid != e.killer_pid
            ):
                killer = allbirths.get(e.killing_unit_id)
                lost.append(
                    [
                        f,
                        e.killer_pid == pid,
                        troops.get(e.killing_unit_id),
                        troops.get(e.unit_id),
                        side(e.location),
                        killer.unit_type_name if killer else "?",
                        victim.unit_type_name,
                        e.location,
                    ]
                )
        if e.name == "UnitDoneEvent" and e.unit_id in mine:
            struct.append([f, mine[e.unit_id].unit_type_name, mine[e.unit_id].frame])
        if (
            e.name == "UpgradeCompleteEvent"
            and e.pid == pid
            and f
            and "Spray" not in e.upgrade_type_name
        ):
            tech.append([f, e.upgrade_type_name])
        if getattr(getattr(e, "player", None), "pid", None) != pid:
            continue
        handler = getattr(tracker, "handle" + e.name, None)
        if handler:
            handler(e, game)
        if not e.name.endswith("CommandEvent"):
            continue
        group = sorted(troops[u.id] for u in e.player.selection[10] if u.id in troops)
        if not group:
            continue
        target = getattr(getattr(e, "target", None), "id", None)
        x = (getattr(e, "location", ()) or ())[:2]
        orders.append(
            [
                f,
                group,
                e.ability_name,
                side(x) if x else None,
                troops.get(target),
                x,
                e.player.selection_errors,
                e.name,
            ]
        )

    return {
        "morph": morph,
        "troops": {i: (mine[k].frame, mine[k].unit_type_name) for k, i in troops.items()},
        "obs": obs,
        "orders": orders,
        "lost": lost,
        "home": home,
        "away": away,
        "tech": tech,
        "struct": struct,
    }


def analyze(data):
    """Produce candidate evidence, not a claim about a player's strategy."""
    troops = {int(k): v for k, v in data["troops"].items()}
    evidence = [(f, i, x, l, False) for f, i, x, l in data["obs"]]
    hits = []
    home = []
    for f, ours, k, v, x, a, b, l in data["lost"]:
        tag = k if ours else v
        if tag is not None:
            evidence.append((f, tag, x, l, True))
        if ours and x >= 0.2 and k is not None and a != "Reaper":
            hits.append((f, k, a, b, l))
        if (
            x <= -0.35
            and not ours
            and (
                v is not None
                or b
                in (
                    "SCV",
                    "CommandCenter",
                    "Barracks",
                    "Factory",
                    "Starport",
                    "SupplyDepot",
                    "OrbitalCommand",
                )
            )
        ):
            home.append((f, b))

    # Reproduce the original detector separately for sensitivity checks.
    def clusters(threshold):
        region = sorted(
            (f, i, l, c) for f, i, x, l, c in evidence if x > 0 and troops[i][1] != "Reaper"
        )
        last = -10000
        for f, _, loc, _ in region:
            pack = [
                (s, j, kill)
                for s, j, p, kill in region
                if 0 <= f - s <= 15 * LOOPS and dist(loc, p) <= 25
            ]
            tags = sorted({j for _, j, _ in pack})
            if len(tags) >= threshold:
                if f - last > 30 * LOOPS:
                    yield {"frame": f, "units": tags, "loss": any(kill for _, _, kill in pack)}
                last = f

    # Keep distinct locations and distinct actors. A single unit can be important.
    waves = []
    for f, tag, kind, target, loc in hits:
        nearby = next(
            (
                w
                for w in reversed(waves)
                if f - w["last"] <= 15 * LOOPS and dist(w["site"], loc) <= 25
            ),
            None,
        )
        if nearby is None:
            nearby = {"first": f, "site": loc, "units": [], "victims": []}
            waves.append(nearby)
        nearby["last"] = f
        nearby["victims"].append(target)
        if tag not in nearby["units"]:
            nearby["units"].append(tag)
    for w in waves:
        w["births"] = [troops[i] for i in w["units"]]
    # Require evidence for each actor. A move order alone does not establish arrival.
    away = {}
    for f, i, x, _, _ in evidence:
        if x >= 0.2:
            away.setdefault(i, []).append(f)
    orders = []
    for f, group, ability, x, target, _, errors, _ in data["orders"]:
        if errors or not x or x < 0.2 or not any(troops[i][1] != "Reaper" for i in group):
            continue
        if any(f - o["frame"] < LOOPS * 20 and o["selected"] == group for o in reversed(orders)):
            continue
        seen = [i for i in group if any(0 <= s - f <= LOOPS * 65 for s in away.get(i, ()))]
        orders.append(
            {
                "frame": f,
                "selected": group,
                "action": ability,
                "seen": seen,
                "last_birth": max(troops[i][0] for i in group),
            }
        )
    disruption = next(
        (
            f
            for f, b in home
            if b == "SCV" or b not in combat or sum(0 <= f - s <= 15 * LOOPS for s, _ in home) >= 3
        ),
        None,
    )
    return {
        "original": list(clusters(3)),
        "stricter": list(clusters(4)),
        "waves": waves,
        "orders": orders,
        "home_losses": home,
        "disruption": disruption,
        "selection_errors": max((o[6] for o in data["orders"]), default=0),
        "transitions": {
            "structures": data["struct"],
            "upgrades": data["tech"],
            "transforms": data["morph"],
        },
    }


def inspect(path, pid):
    if path.stat().st_size > 8_000_000:
        raise ValueError("Replay exceeds the inspection size limit.")
    replay = path.read_bytes()
    digest = hashlib.sha256(replay).hexdigest()
    import io

    game = sc2reader.load_replay(io.BytesIO(replay), load_map=False)
    players = [p.pid for p in game.players if p.play_race == "Terran"]
    if len(game.players) != 2 or game.speed != "Faster" or not game.tracker_events:
        raise ValueError("Expected a Faster 1v1 replay with tracker events.")
    if pid is None and len(players) == 1:
        pid = players[0]
    if pid not in players:
        raise ValueError(f"Select the Terran player using --pid from {players}")
    enemy = next(p for p in game.players if p.pid != pid)
    data = extract(game, pid)
    marks = next((m for sha, player, m in PROFILES.values() if sha == digest and player == pid), ())
    if digest == GAME5_HASH:
        marks = [
            (GAME5_DROP.ready, "ByuN first drop", "Verified passenger and transport identities")
        ]
    return {
        "sha256": digest,
        "pid": pid,
        "matchup": "Tv" + enemy.play_race[0],
        "ai": not enemy.is_human,
        "reviewed": marks,
        "evidence": analyze(data),
        "events": data,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("replay", type=Path)
    cli.add_argument("--pid", type=int)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    if args.out.suffix.lower() != ".json":
        cli.error("Choose a JSON output path.")
    result = inspect(args.replay, args.pid)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        f"{len(result['evidence']['waves'])} contact groups, {len(result['reviewed'])} reviewed milestones"
    )
