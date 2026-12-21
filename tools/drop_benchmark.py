"""Identify the first confirmed Marine drop from a local replay, without preset counts or times."""

from collections import defaultdict
from math import dist

from companion.opponents.selection import SelectionTracker
from companion.planning.reference import Drop
from companion.planning.spec import LOOPS


def first_drop(game, pid):
    """Match load orders to a remote unload and the same infantry's attack order."""
    births = {}
    bases = {}
    for e in game.events:
        if e.name == "UnitBornEvent":
            if e.control_pid == pid:
                births[e.unit_id] = (e.unit_type_name, e.frame)
            if not e.frame and e.unit_type_name in ("CommandCenter", "Hatchery", "Nexus"):
                bases[e.control_pid] = e.location
    if len(bases) != 2 or pid not in bases:
        raise ValueError("Expected a 1v1 replay with known starting locations.")
    home = bases.pop(pid)
    away = next(iter(bases.values()))

    def across_map(point):
        return dist(point, away) < dist(point, home)

    tracker = SelectionTracker()
    tracker.handleInitGame(None, game)
    loads = defaultdict(list)
    flights = []
    landing = None
    for e in game.events:
        # Game-event slots include observers. Birth owners use participant IDs.
        if getattr(getattr(e, "player", None), "pid", None) != pid:
            continue
        handler = getattr(tracker, "handle" + e.name, None)
        if handler:
            handler(e, game)
        if not e.name.endswith("CommandEvent"):
            continue
        selected = {u.id for u in e.player.selection[10] if u.id in births}
        if not selected or e.player.selection_errors:
            continue
        kinds = {births[tag][0] for tag in selected}
        target = getattr(getattr(e, "target", None), "id", None)
        point = getattr(e, "location", ())[:2]
        if kinds == {"Marine"} and target in births and births[target][0] == "Medivac":
            loads[target].append((e.frame, selected))
        if len(point) != 2 or not across_map(point):
            continue
        if kinds == {"Medivac"} and e.ability_name == "UnloadTargetMedivac":
            if not all(loads[tag] for tag in selected):
                continue
            last_load = max(loads[tag][-1][0] for tag in selected)
            depart = next((f for f, group in flights if f > last_load and group == selected), None)
            if depart:
                landing = (selected, depart, e.frame, point)
        elif kinds == {"Medivac"} and e.name.endswith("PointCommandEvent"):
            flights.append((e.frame, selected))
        elif landing and kinds == {"Marine"} and e.ability_name == "Attack":
            transports, depart, unload, site = landing
            passengers = set().union(*(loads[tag][-1][1] for tag in transports))
            if selected != passengers or dist(point, site) > 25:
                continue
            ready = max(births[tag][1] for tag in selected | transports)
            return Drop(len(selected), len(transports), ready, depart, unload, e.frame)
    raise ValueError("No matching load, flight, unload and attack selections found.")


if __name__ == "__main__":
    import sys

    from companion.imports import MAX_REPLAY, decode_replay

    with open(sys.argv[1], "rb") as stream:
        game = decode_replay(stream.read(MAX_REPLAY + 1))
    player = next(p for p in game.players if p.play_race == "Terran")
    result = first_drop(game, player.pid)
    print(result)
    for name in ("ready", "depart", "unload", "attack"):
        print(name, round(getattr(result, name) / LOOPS, 3))
