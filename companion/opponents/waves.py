"""Recognize later attacks without giving a worker the original map targets."""

from bisect import bisect_left
from collections import Counter, defaultdict
from math import dist

from .continuation import PASSENGERS, SUPPORT, TRANSPORT, TUNNEL_CARGO
from .moves import MOVE_EVENTS, selected_commands
from .tracker import FPS, products

UNLOAD = {
    "Zerg": "UnloadTargetOverlord",
    "Terran": "UnloadTargetMedivac",
    "Protoss": "UnloadTargetWarpPrism",
}


def transports(game, plan):
    """Pair a boarding order at home with the same ship unloading across the map.

    Selections show what the player tried to load. Record those types as
    candidates. The new match must still supply real units and cargo space.
    """
    pid, race = plan["pid"], plan["race"]
    home, enemy, cutoff = plan["origin"], plan["other"], plan["cutoff"]
    distance = dist(home, enemy)
    if not distance:
        return []
    roster = defaultdict(list)
    for at, owner, name, tag in products(game, game.frames):
        if owner == pid:
            roster[tag].append((at, name))

    def kind(tag, at):
        return next((k for when, k in reversed(roster.get(tag, ())) if when <= at), None)

    scripted = plan.get("move") or {}
    first = scripted.get("intent") == "drop" or scripted.get("payload")
    earliest = cutoff - round(45 * FPS)
    waiting = {}
    result = []
    carrier = TRANSPORT[race]
    for event, units in selected_commands(game, pid, game.frames):
        if units is None:
            break
        at = event.frame
        if at < earliest or not getattr(event, "location", None):
            continue
        where = event.location[:2]
        if event.ability_name == "RightClick":
            tag = getattr(getattr(event, "target", None), "id", None)
            if (
                kind(tag, at) != carrier
                or dist(home, where) >= distance * 0.55
                or dist(enemy, where) < max(distance * 0.5, dist(home, where))
                or (first and at < max(cutoff, scripted["loop"] + 22 * FPS))
            ):
                continue
            crew = Counter(kind(u.id, at) for u in units if not u.died_at or u.died_at > at)
            passengers = {k: min(8, n) for k, n in crew.items() if k in PASSENGERS[race]}
            if passengers and (tag not in waiting or at - waiting[tag][0] > 45 * FPS):
                waiting[tag] = (at, passengers, where)
        elif event.ability_name == UNLOAD[race]:
            for ship in units:
                if ship.id not in waiting or (ship.died_at and ship.died_at <= at):
                    continue
                start, passengers, origin = waiting.pop(ship.id)
                if (
                    at > cutoff
                    and 5 * FPS < at - start < 115 * FPS
                    and dist(enemy, where) < distance * 0.37
                    and dist(origin, where) > distance * 0.27
                ):
                    # Preserve the depth of the drop. Never send the worker
                    # coordinates from the old map or an enemy unit tag.
                    radius = dist(enemy, where)
                    zone = "main" if radius <= 15 else "natural" if radius <= 30 else "flank"
                    result.append([start, at, passengers, zone])
    return sorted(result, key=lambda row: row[0])


def tunnel_zone(home, enemy, site):
    """Keep attack depth, never an old map position or a retreat at home."""
    span = dist(home, enemy)
    near, far = dist(home, site), dist(enemy, site)
    if not span or near < span * 0.55 or far > min(span * 0.76, 1.1 * near):
        return None
    if far <= 30:
        return "main" if far <= 15 else "natural"
    dx, dy = enemy[0] - home[0], enemy[1] - home[1]
    cross = (site[1] - home[1]) * dx - (site[0] - home[0]) * dy
    lateral = cross / (span * span)
    if abs(lateral) < 0.13:
        return "front"
    flank = "left" if lateral > 0 else "right"
    return "wide_" + flank if abs(lateral) >= 0.30 else flank


def tunnels(game, plan):
    """A completed forward worm proves the exit. Only orders prove its intended cargo."""
    pid = plan["pid"]
    networks, exits, finished = {}, {}, {}
    for event in game.tracker_events:
        tag = getattr(event, "unit_id", None)
        if event.name == "UnitInitEvent" and event.control_pid == pid:
            name = event.unit_type_name.upper()
            if name == "NYDUSNETWORK":
                networks[tag] = event.frame
            elif name == "NYDUSCANAL" and event.frame > plan["cutoff"]:
                loc = event.location[:2]
                if zone := tunnel_zone(plan["origin"], plan["other"], loc):
                    exits[tag] = event.frame, zone
        elif event.name == "UnitDoneEvent" and (tag in exits or tag in networks):
            finished[tag] = event.frame
    first = min((finished[tag] for tag in networks if tag in finished), default=game.frames)
    attempts = [
        (start, finished[tag], zone, {})
        for tag, (start, zone) in exits.items()
        if tag in finished and first <= start < finished[tag]
    ]
    if not attempts:
        return []
    roster = defaultdict(list)
    for at, owner, name, tag in products(game, game.frames):
        if owner == pid:
            roster[tag].append((at, name))
    for event, units in selected_commands(game, pid, game.frames):
        if units is None:
            break
        tag = getattr(getattr(event, "target", None), "id", None)
        at = event.frame
        if (
            getattr(event, "ability_name", "") != "RightClick"
            or tag not in networks
            or tag not in finished
            or at < finished[tag]
        ):
            continue
        # The same unit may be ordered in repeatedly. Count once, for the
        # nearest corresponding emergence, never for two adjacent exits.
        attempt = min(
            (a for a in attempts if a[0] - 35 * FPS <= at <= a[1] + 15 * FPS),
            key=lambda a: abs(a[0] - at),
            default=None,
        )
        if attempt:
            for unit in units:
                kinds = reversed(roster.get(unit.id, ()))
                name = next((name for t, name in kinds if t <= at), None)
                if name in TUNNEL_CARGO and (not unit.died_at or unit.died_at > at):
                    attempt[3][unit.id] = name
    result = []
    for start, _, zone, crew in attempts:
        counts = Counter(crew.values())
        result.append([start, zone, {k: min(12, n) for k, n in counts.items()}])
    return result


def contacts(game, plan):
    """Sparse tracker sightings corroborate a move when it isn't an explicit attack."""
    result = defaultdict(list)
    other = plan["other"]
    radius = dist(other, plan["origin"]) * 0.62
    for event in game.tracker_events:
        if event.name == "UnitPositionsEvent":
            for unit, xy in event.units.items():
                if unit is not None and dist(xy[:2], other) <= radius:
                    result[unit.id].append(event.frame)
        elif event.name == "UnitDiedEvent" and dist(event.location[:2], other) <= radius:
            for tag in (event.unit_id, getattr(event, "killing_unit_id", None)):
                if tag:
                    result[tag].append(event.frame)
    return result


def confirmed(positions, selected, at):
    """At least two of the ordered troops were actually seen across the map."""
    forward = 0
    for tag in selected:
        times = positions.get(tag, ())
        index = bisect_left(times, at)
        if index < len(times) and times[index] - at <= 38 * FPS:
            forward += 1
            if forward >= 2:
                return True
    return False


def attacks(game, plan, roster):
    """Use only the issuing player's selected units with real production tags.

    A click on a mineral patch, a friendly transport, a scout or a hallucination
    cannot establish a push. Once selection tracking breaks, stop using it for
    the rest of the replay. Ignore repeated orders within the same engagement.
    """
    pid, other = plan["pid"], plan["other"]
    radius = dist(plan["origin"], other) * 0.55
    positions = contacts(game, plan)
    result = []
    first = (plan.get("move") or {}).get("loop")
    last = -10000
    previous = set()
    for event, units in selected_commands(game, pid, game.frames):
        at = event.frame
        if units is None:
            return result, at
        if (
            at <= plan["cutoff"]
            or (first and abs(at - first) < 12 * FPS)
            or event.name not in MOVE_EVENTS
            or event.ability_name not in {"Attack", "Move", "RightClick"}
            or not getattr(event, "location", None)
            or dist(event.location[:2], other) > radius
        ):
            continue
        if event.name == "TargetUnitCommandEvent":
            owner = getattr(getattr(getattr(event, "target", None), "owner", None), "pid", None)
            if owner is None or owner == pid:
                continue
        selected = {}
        for u in units:
            if u.died_at and u.died_at <= at:
                continue
            for when, kind in reversed(roster.get(u.id, ())):
                if when <= at:
                    selected[u.id] = kind
                    break
        combat = {tag for tag, kind in selected.items() if kind not in SUPPORT}
        if len(combat) < 3:
            continue
        if event.ability_name != "Attack" and not confirmed(positions, combat, at):
            continue
        fresh = len(combat - previous)
        if (at - last >= 24 * FPS or fresh >= max(3, len(combat) * 0.65)) and (
            not result or at - result[-1][0] >= 22 * FPS
        ):
            result.append([at, dict(Counter(selected.values()))])
            previous = combat
        last = at
    return result, None
