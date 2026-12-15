"""Descriptive opening milestones. No attack or player intention inferred from a title."""

from collections import Counter
from math import dist

from ..model import ReplayTrack, stamp
from .benchmarks import fingerprint
from .extract import TROOPS, extract
from .producers import extract_producers
from .spec import CC, LOOPS


def encounters(game, pid, last):
    """Count only opposing kills, separating losses near home and kills near the enemy."""
    origins = {}
    owners = {}
    engagement = disruption = None
    proxy = False
    for event in game.tracker_events:
        if event.frame > last:
            break
        if event.name in ("UnitBornEvent", "UnitInitEvent"):
            owner, kind = event.control_pid, event.unit_type_name
            owners[event.unit_id] = owner, kind
            if not event.frame and kind in ("CommandCenter", "Nexus", "Hatchery"):
                origins[owner] = event.location
            if (
                owner == pid
                and kind == "Barracks"
                and event.frame < 95 * LOOPS
                and len(origins) == 2
                and pid in origins
            ):
                other = next(x for k, x in origins.items() if k != pid)
                proxy |= dist(event.location, other) < dist(event.location, origins[pid]) * 0.75
            continue
        if event.name != "UnitDiedEvent" or pid not in origins:
            continue
        owner, raw = owners.get(event.unit_id, (0, ""))
        killer = event.killing_player_id
        if not owner or not killer or owner == killer:
            continue
        if (
            owner == pid
            and not disruption
            and (
                raw == "SCV"
                or (dist(event.location, origins[pid]) < 30 and raw not in ("MULE", "KD8Charge"))
            )
        ):
            disruption = event.frame, "SCV lost" if raw == "SCV" else "Loss near home"
        if killer == pid and not engagement and owner in origins:
            _, unit = owners.get(event.killing_unit_id, (0, ""))
            if (
                unit in TROOPS
                and unit not in ("Reaper", "SCV", "MULE")
                and dist(event.location, origins[owner]) < 40
            ):
                engagement = event.frame
    return proxy, disruption, engagement


def milestone(units, buildings, proxy):
    """Earliest co-existence of the named units, never cumulative training counts."""
    starts = buildings[CC][0]
    third = starts[2] if len(starts) >= 3 else None
    fast = third is not None and third < 215 * LOOPS

    def goal(names):
        changes = sorted(
            (t, k, 1 - 2 * i)
            for k in names
            for i, series in enumerate(units.get(k, ()))
            for t in series
        )
        alive = Counter()
        for j, (frame, kind, delta) in enumerate(changes):
            alive[kind] += delta
            if j + 1 < len(changes) and changes[j + 1][0] == frame:
                continue
            if all(alive[k] >= n for k, n in names.items()):
                return frame
        return None

    # Start with the first air unit; require its cargo to be alive for combined milestones.
    air = [
        (births[0], k)
        for k in ("Medivac", "Viking", "Raven", "Liberator", "Banshee", "Battlecruiser")
        if (births := units.get(k, ([],))[0])
    ]
    first = min(air)[1] if air and min(air)[0] <= 345 * LOOPS else None
    three_rax = sum(f <= 180 * LOOPS for f in buildings.get("Barracks", ([],))[0]) >= 3
    candidates = []
    if proxy:
        candidates.extend(
            [
                ("2 Marauders", {"Marauder": 2}),
                ("4 Marines", {"Marine": 4}),
                ("2 Reapers", {"Reaper": 2}),
            ]
        )
    if first == "Medivac":
        candidates.extend(
            [
                ("2 Mines + Medivac", {"Widow Mine": 2, "Medivac": 1}),
                ("Tank + Medivac", {"Siege Tank": 1, "Medivac": 1}),
                ("2 Medivacs", {"Medivac": 2}),
                ("Medivac", {"Medivac": 1}),
            ]
        )
    elif first:
        candidates.append((first, {first: 1}))
    candidates.extend(
        [
            ("6 Marines + 2 Marauders", {"Marine": 6, "Marauder": 2}),
            ("Siege Tank", {"Siege Tank": 1}),
            ("4 Hellions", {"Hellion": 4}),
            ("2 Cyclones", {"Cyclone": 2}),
            ("8 Marines", {"Marine": 8}),
            ("4 Marines", {"Marine": 4}),
            ("2 Reapers", {"Reaper": 2}),
        ]
    )
    for title, names in candidates:
        ready = goal(names)
        if not ready or ready > 360 * LOOPS:
            continue
        if first and title != first and not proxy and ready - min(air)[0] > 45 * LOOPS:
            continue
        if proxy:
            tag = "Proxy"
        elif fast:
            tag = "Eco"
        elif three_rax:
            tag = "Timing"
        elif title in ("2 Mines + Medivac", "Banshee", "Liberator"):
            tag = "Harass"
        elif title == "2 Medivacs":
            tag = "Timing"
        elif first == "Medivac" or title in ("4 Hellions", "2 Cyclones"):
            tag = "Pressure"
        else:
            tag = "Standard"
        return title, ready, tag
    return None


def inspect_opening(game, player, build):
    last = min(game.frames, round(480 * LOOPS))
    units, buildings = extract(game.tracker_events, player.pid, last)
    if CC not in buildings or not units.get("SCV"):
        return
    proxy, loss, contact = encounters(game, player.pid, last)
    producers = extract_producers(game.events, player.pid, last)
    result = milestone(units, buildings, proxy)
    if not result and not producers:
        return
    # A shortened game can still have verified production without an army milestone.
    target, ready, tag = result or ("", None, "")
    horizon = min(last, max(ready or 0, round(300 * LOOPS)))
    disruption = f"{loss[1]} at {stamp(loss[0] / LOOPS)}" if loss and loss[0] <= horizon else ""
    opponent = next(p.name for p in game.players if p.pid != player.pid)
    build.track = ReplayTrack(
        signature=fingerprint(build),
        pid=player.pid,
        end=last,
        units=units,
        buildings=buildings,
        producers=producers,
        target=target,
        ready=ready,
        tag=tag,
        opponent=opponent,
        played=game.date.date().isoformat(),
        disruption=disruption,
        contact=contact,
    )
