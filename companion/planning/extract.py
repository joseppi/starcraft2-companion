"""Construct offline preview tracks from replay tracker events."""

from collections import defaultdict

from .spec import STRUCTURES, UNITS

BUILDINGS = {name.replace(" ", ""): name for name in STRUCTURES}
TROOPS = {name.replace(" ", ""): name for name in UNITS}
TROOPS.update(VikingFighter="Viking", HellionTank="Hellbat", MULE="MULE", GhostAlternate="Ghost")
BUILDINGS.update(RefineryRich="Refinery", RichRefinery="Refinery")


def extract(events, pid, last):
    """Count tags once. Mode changes keep their tag, including lift, land and add-on swaps."""
    units = defaultdict(lambda: ([], []))
    buildings = defaultdict(lambda: ([], [], [], []))
    live = {}
    pending = {}
    for e in events:
        frame = e.frame
        if frame > last:
            break
        tag = getattr(e, "unit_id", None)
        if e.name in ("UnitBornEvent", "UnitInitEvent") and e.control_pid == pid:
            raw = e.unit_type_name
            if raw in TROOPS:
                if e.name != "UnitBornEvent":
                    raise ValueError(f"Unexpected unit foundation {raw}")
                kind = TROOPS[raw]
                live[tag] = kind
                units[kind][0].append(frame)
                continue
            kind = BUILDINGS.get(raw)
            if raw.endswith(("Reactor", "TechLab")):
                kind = "Reactor" if raw.endswith("Reactor") else "Tech Lab"
            if kind:
                buildings[kind][0].append(frame)
                if e.name == "UnitInitEvent":
                    pending[tag] = kind
                else:
                    buildings[kind][1].append(frame)
                    live[tag] = kind
            elif e.name == "UnitInitEvent":
                raise ValueError(f"Unknown foundation {raw}")
        elif e.name == "UnitDoneEvent" and tag in pending:
            kind = pending.pop(tag)
            buildings[kind][1].append(frame)
            live[tag] = kind
        elif e.name == "UnitTypeChangeEvent" and live.get(tag) in ("Hellion", "Hellbat"):
            kind = TROOPS[e.unit_type_name]
            if kind != live[tag]:
                units[live[tag]][1].append(frame)
                live[tag] = kind
                units[kind][0].append(frame)
        elif e.name == "UnitDiedEvent":
            if tag in pending:
                buildings[pending.pop(tag)][3].append(frame)
            elif tag in live:
                kind = live.pop(tag)
                if kind in units:
                    units[kind][1].append(frame)
                else:
                    buildings[kind][2].append(frame)
    return dict(units), dict(buildings)
