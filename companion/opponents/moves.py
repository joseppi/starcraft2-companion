"""Recognize the selected player's first relevant move without importing enemy orders."""

from collections import Counter
from copy import copy
from math import dist
from types import SimpleNamespace

from .tracker import FPS, LIMIT, products

# Do not mistake a scouting Ling or one early Marine for the intended wave.
OUTGOING = {
    "hellions": ({"HELLION"}, 3),
    "bio": ({"MARINE", "MARAUDER"}, 6),
    "blink": ({"STALKER"}, 3),
    "gateway": ({"STALKER", "ADEPT", "ZEALOT"}, 2),
    "immortal": ({"IMMORTAL", "WARPPRISM"}, 1),
    "speed": ({"ZERGLING", "BANELING"}, 6),
    "roach": ({"ROACH", "RAVAGER"}, 3),
    "mutalisk": ({"MUTALISK"}, 3),
    "banshee": ({"BANSHEE"}, 1),
    "oracle": ({"ORACLE"}, 1),
    "drop": ({"MEDIVAC"}, 1),
}
CONTROL_GROUPS = {
    "SelectionEvent",
    "SetControlGroupEvent",
    "GetControlGroupEvent",
    "AddToControlGroupEvent",
}
MOVE_EVENTS = {"TargetPointCommandEvent", "TargetUnitCommandEvent"}
PRISM_CAPACITY = {"ADEPT": 4, "ZEALOT": 4, "SENTRY": 4, "STALKER": 4, "IMMORTAL": 2}


def objective(plan):
    count = Counter()
    for j in plan["goals"]:
        count[j["kind"]] += j["count"]
    style = plan["style"]
    if style == "Proxy":
        return "proxy" if plan["race"] != "Zerg" else None
    if style in {"Standard", "Eco"}:
        return None
    if plan["race"] == "Zerg":
        if count["MUTALISK"] and (style == "Harass" or count["ROACH"] < 3):
            return "mutalisk"
        if count["ROACH"]:
            return "roach"
        return "speed"
    if style == "Harass":
        if count["WIDOWMINE"] and count["MEDIVAC"]:
            return "drop"
        if count["ORACLE"]:
            return "oracle"
        if count["BANSHEE"]:
            return "banshee"
    if count["BLINKTECH"]:
        return "blink"
    if count["IMMORTAL"]:
        return "immortal"
    if count["HELLION"] >= 3 and style == "Pressure":
        return "hellions"
    if plan["race"] == "Protoss":
        return "gateway"
    return "bio"


def minimum_group(intent, selection, planned):
    kinds, minimum = OUTGOING[intent]
    if intent == "bio" and selection["MEDIVAC"] >= 2 and planned["MEDIVAC"] >= 2:
        return selection["MEDIVAC"]
    count = sum(selection[k] for k in kinds)
    if intent == "roach" and planned["RAVAGER"] and not selection["RAVAGER"]:
        return 0
    return count if count >= minimum else 0


def selected_at(units, pid, frame):
    counts = Counter()
    for unit in units:
        if getattr(unit.owner, "pid", None) != pid or (unit.died_at and unit.died_at <= frame):
            continue
        # unit.name can be its final form, e.g. a later Ravager or Siege Tank.
        for at, kind in reversed(unit.type_history.items()):
            if at <= frame:
                counts[kind.name.upper()] += 1
                break
    return counts


def selected_commands(replay, pid, limit):
    """Track a private copy of this player's selection. Yield None on a tracking error."""
    from sc2reader.engine.plugins.selection import SelectionTracker

    player = SimpleNamespace()
    tracker = SelectionTracker()
    tracker.handleInitGame(None, SimpleNamespace(entities=[player]))
    for event in replay.game_events:
        if event.frame > limit:
            break
        if getattr(getattr(event, "player", None), "pid", None) != pid:
            continue
        name = getattr(event, "name", "")
        if name in CONTROL_GROUPS:
            command = copy(event)
            command.player = player
            getattr(tracker, "handle" + name)(command, replay)
        elif name == "DeleteControlGroupEvent":
            player.selection[event.control_group] = []
        elif name.endswith("CommandEvent") or getattr(event, "ability_id", 0):
            yield event, None if player.selection_errors else player.selection[10]


def prism_load(event, selection, pid, planned):
    """A right-click onto a friendly Prism can precede the Immortal itself."""
    target = getattr(event, "target", None)
    if not target or getattr(event, "ability_name", "") != "RightClick":
        return None
    if not selected_at([target], pid, event.frame)["WARPPRISM"]:
        return None
    crew = selected_at(selection, pid, event.frame)
    for kind, capacity in PRISM_CAPACITY.items():
        if amount := min(crew[kind], planned[kind], capacity):
            return event.frame, target.id, {"kind": kind, "count": amount}
    return None


def marine_load(event, selection, pid, boarding):
    """Track only Marines explicitly ordered into a friendly Medivac."""
    target = getattr(event, "target", None)
    if not target or getattr(event, "ability_name", "") != "RightClick":
        return
    if not selected_at([target], pid, event.frame)["MEDIVAC"]:
        return
    passengers = boarding.setdefault(target.id, {})
    for unit in selection:
        if selected_at([unit], pid, event.frame)["MARINE"]:
            passengers[unit.id] = event.frame


def double_drop(boarding, selection, frame, planned):
    """Separate a two-transport drop from a ground push with Medivac support."""
    recent = []
    for unit in selection:
        if unit.id in boarding:
            tags = {tag for tag, at in boarding[unit.id].items() if frame - at <= 20 * FPS}
            if len(tags) >= 4:
                recent.append(tags)
    if len(recent) != 2:
        return None
    # The same control group can be ordered into both ships. Never count
    # a Marine twice or assume either transport holds more than eight.
    space = sum(min(8, len(tags)) for tags in recent)
    count = min(space, len(recent[0] | recent[1]), planned["MARINE"])
    if count >= 12:
        return {"kind": "MARINE", "count": count}
    return None


def recorded_move(replay, plan):
    """Get timing only. Never copy a replay target or a future enemy location.

    The first outgoing group may head out slightly before finishing its
    upgrade. Use the actual selection and the command destination. Allow up
    to one combat window after the production cutoff, always capped at 7:30.
    Incomplete selection evidence leaves the opening on its readiness trigger.
    """
    intent = objective(plan)
    if intent not in OUTGOING:
        return None
    pid = plan["pid"]
    limit = min(LIMIT, plan["cutoff"] + round(100 * FPS))
    planned = Counter()
    earliest = 0
    for goal in plan["goals"]:
        kind = goal["kind"]
        planned[kind] += goal["count"]
        if (
            kind in {"ZERGLINGMOVEMENTSPEED", "BANELING", "STIMPACK", "BLINKTECH"}
            and intent in {"speed", "bio", "blink"}
            and planned[kind] == 1
        ):
            earliest = max(earliest, goal["end"] - round(23 * FPS))
    distance = dist(plan["origin"], plan["other"])
    # A Sentry can send a hallucinated Oracle to scout before the Stargate
    # even finishes. Match each selected Protoss tag to its actual birth.
    births = None
    if plan["race"] == "Protoss":
        births = {tag: at for at, owner, _, tag in products(replay, limit) if owner == pid}
    payload = None
    boarding = {}
    hellion_pair = None
    check_drop = intent == "bio" and planned["MEDIVAC"] >= 2 and planned["MARINE"] >= 12
    for event, selection in selected_commands(replay, pid, limit):
        if selection is None:
            return None
        if births is not None:
            selection = [u for u in selection if births.get(u.id, limit + 1) <= event.frame]
            if not selection:
                continue
        if intent == "immortal" and planned["WARPPRISM"]:
            target = getattr(event, "target", None)
            if target and target.id in births:
                payload = prism_load(event, selection, pid, planned) or payload
        if check_drop:
            marine_load(event, selection, pid, boarding)
        if (
            event.frame >= earliest
            and getattr(event, "name", "") in MOVE_EVENTS
            and event.ability_name in {"RightClick", "Attack", "Move"}
            and getattr(event, "location", None)
            and dist(event.location[:2], plan["other"]) < distance * 0.60
        ):
            units = selected_at(selection, pid, event.frame)
            # A two-Hellion raid can precede a second pair. Prefer a larger
            # recorded wave, but retain the first pair if none followed.
            if intent == "hellions" and units["HELLION"] == 2 and not hellion_pair:
                hellion_pair = {
                    "intent": intent,
                    "loop": event.frame,
                    "group": 2,
                    "ability": event.ability_name,
                }
            if count := minimum_group(intent, units, planned):
                move = {
                    "intent": intent,
                    "loop": event.frame,
                    "group": count,
                    "ability": event.ability_name,
                }
                if (
                    payload
                    and event.frame - payload[0] <= 12 * FPS
                    and any(u.id == payload[1] for u in selection)
                ):
                    move["payload"] = payload[2]
                if (
                    check_drop
                    and units["MEDIVAC"] == 2
                    and (crew := double_drop(boarding, selection, event.frame, planned))
                ):
                    move["payload"] = crew
                return move
    return hellion_pair


def hellion_size(plan):
    """Wait for the recorded pair or the first four, whichever comes first."""
    move = plan.get("move") or {}
    total = sum(g["kind"] == "HELLION" for g in plan["goals"])
    return min(total, 4, max(2, move.get("group", 4)))


def gateway_size(plan):
    """Two forward Stalkers can leave while the next pair is still training."""
    move = plan.get("move") or {}
    planned = sum(g["count"] for g in plan["goals"] if g["kind"] in OUTGOING["gateway"][0])
    return min(planned, 4, move.get("group", 4))


def dispatch_time(plan):
    """Rally before the recorded move. Allow both transports time to load."""
    move = plan.get("move")
    if not move:
        return 0
    lead = 12 if move.get("intent") == "bio" and move.get("payload") else 3
    return max(0, move["loop"] - round(lead * FPS))
