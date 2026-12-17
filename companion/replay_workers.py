"""Worker assignments for the replay map. Economy counts use the unfiltered tracker."""

from bisect import bisect_right
from dataclasses import replace
from math import ceil, dist
from operator import attrgetter

from .replay_timeline import WORKERS

MAP_WORKERS = WORKERS | {"MULE"}
TOWN_HALLS = {
    "CommandCenter",
    "OrbitalCommand",
    "PlanetaryFortress",
    "Hatchery",
    "Lair",
    "Hive",
    "Nexus",
}
GAS = {"Refinery", "Assimilator", "Extractor"}
REPAIRS = {"SCVRepair", "MULERepair", "Repair"}
MINING = {"Gather", "ReturnCargo"}


def worker_action(game, event, ability, move):
    """Distinguish a smart click on a patch from a move or an attack on a unit."""
    if ability in MINING or ability.startswith("Build"):
        return "work"
    if ability == "Stop":
        return "stop"
    if ability == "HoldPosition":
        return "hold"
    repair = ability in REPAIRS
    if not move and not repair:
        return None
    if repair or ability == "RightClick" or event.flag.get("smart_click"):
        # Fogged targets may share a zero tag. Use the type recorded at this click.
        types = getattr(getattr(game, "datapack", None), "units", {})
        target = types.get(getattr(event, "target_unit_type", None)) or getattr(
            event, "target", None
        )
        name = getattr(target, "name", "") or ""
        if repair:
            return "base_repair" if name in TOWN_HALLS else "repair"
        if "MineralField" in name or "Geyser" in name:
            return "work"
        owner = getattr(event, "control_player_id", None)
        if name.replace("Rich", "") in GAS and owner in (None, 0, event.player.pid):
            return "work"
        if name in TOWN_HALLS and owner == event.player.pid:
            return "work"
    return "move"


def assignments(marks, commands, speed):
    """Resolve shift queues once so a seek needs no prior playback state."""
    result = []
    arrivals = []
    for cmd in commands:
        start = cmd.frame
        arrived = False
        if not cmd.queued:
            while result and result[-1].frame > start:
                result.pop()
                arrivals.pop()
        elif result:
            start = max(start, arrivals[-1])
            previous = result[-1]
            if cmd.action == "work" and previous.action in {"repair", "base_repair"} and cmd.target:
                # The replay gives no repair-complete event. Keep the pull visible
                # until the workers could reach their queued resource destination.
                start += ceil(dist(previous.target, cmd.target) / speed)
                arrived = True
        sample = marks[max(0, bisect_right(marks, start, key=attrgetter("frame")) - 1)]
        origin = sample.x, sample.y
        if result and result[-1].frame >= sample.frame and result[-1].target:
            origin = result[-1].target
        arrival = start
        if cmd.target and cmd.action != "base_repair" and not arrived:
            arrival += ceil(dist(origin, cmd.target) / speed)
        action = cmd.action
        if action == "stop":
            action = "hold" if result and result[-1].action != "work" else "work"
        result.append(replace(cmd, frame=start, queued=False, action=action))
        arrivals.append(arrival)
    return result


def worker_on_map(mark, frame, actions):
    i = bisect_right(actions, frame, key=attrgetter("frame")) - 1
    if i < 0 or actions[i].action == "work":
        return None
    order = actions[i]
    if order.target_end is not None and frame >= order.target_end:
        return None
    if order.action == "base_repair" and mark.frame < order.frame:
        # Old spawn points can be several bases away. Show the estimated repair
        # assignment at the target until a real position is recorded.
        return replace(
            mark, x=order.target[0], y=order.target[1], estimated=True, repair_order=True
        )
    return mark
