"""Unit targets for opening cards. Only replay checkpoints supply unit names and counts."""

import re
from dataclasses import dataclass

from .spec import UNITS

ARMY = (set(UNITS) - {"SCV"}) | {"Hellbat"}
_SHORT = {"Siege Tank": "Tank", "Widow Mine": "Mine"}
_NAMES = {**{k: k for k in ARMY}, **{v: k for k, v in _SHORT.items()}}
_UNIT = re.compile(r"\b(?:(\d+) )?(" + "|".join(sorted(_NAMES)) + r")s?\b")

# Reviewed groups not spelled out on their markers. Bind these to the exact opening,
# so an unrelated future "Third CC online" never inherits PiG's army.
_GROUPS = {
    # Triple Prong has five types. Prioritize the four fighting types over the transport.
    "e6620b53213bd9c8a28f56dbca5655db518d6041d5fcb9ed2c83a88fbd1ac01f": {
        "Widow Mine": 2,
        "Liberator": 1,
        "Siege Tank": 2,
        "Marine": 10,
    },
    "b4a4342eb81282c516fc80d62eefdda23e8d4937ca6d7bd8281728d47248f974": {
        "Hellbat": 6,
        "Medivac": 1,
        "Marine": 4,
    },
    "aafd3f7ef9ea44394488b387c24dd2e5815d75c3f74ed104280c728c34b807ca": {
        "Marine": 9,
        "Cyclone": 1,
        "Medivac": 1,
    },
}
_SUPPORT = (
    ("Hellion", 3),
    ("Cyclone", 2),
    ("Siege Tank", 1),
    ("Marine", 6),
    ("Marauder", 2),
    ("Reaper", 3),
)


def describe(units):
    def label(kind, count):
        name = _SHORT.get(kind, kind)
        return name if count == 1 else f"{count} {name}s"

    return " + ".join(label(kind, count) for kind, count in units.items())


def force(mark, alive, key=None):
    """Keep reviewed attack counts exact. Automatic checkpoints describe living units."""
    required = _GROUPS.get(key) if mark.practice_target else None
    if not required:
        required = {_NAMES[name]: int(n or 1) for n, name in _UNIT.findall(mark.title)}
    if not required or any(alive.get(k, 0) < n for k, n in required.items()):
        return {}
    return required if mark.practice_target else {k: alive[k] for k in required}


def supporting_units(alive, core, later):
    """Keep automatic summaries to three types and leave room for verified targets."""
    support = {}
    for kind, minimum in _SUPPORT:
        if len(core.keys() | later.keys()) + len(support) >= 3:
            break
        if kind in core or kind in later or alive.get(kind, 0) < minimum:
            continue
        # Leave small home infantry groups out of air harassment. A Tank or a
        # Medivac with substantial bio production is a different checkpoint.
        if kind == "Marine" and support and "Medivac" not in core and "Siege Tank" not in support:
            continue
        support[kind] = alive[kind]
    return support


@dataclass(frozen=True)
class Composition:
    title: str = ""
    army: tuple[tuple[str, int], ...] = ()
    primary: str = ""


def composition(marks, recording, key, *, proxy=False):
    """Reserve space for verified follow-ups before filling spare slots with support."""
    if not marks or not recording or recording.sheet:
        return Composition()
    goal = marks[0]
    alive, _ = recording.units_at(goal.at)
    primary = force(goal, alive, key)
    if not primary:
        return Composition()
    later = {}
    for mark in marks[1:]:
        if not mark.practice_target or mark.at <= goal.at:
            continue
        counts, _ = recording.units_at(mark.at)
        for kind, n in force(mark, counts).items():
            if n > max(primary.get(kind, 0), later.get(kind, 0)):
                later[kind] = n
    # A confirmed group or a mine drop should not pick up unrelated home defenders.
    complete_group = goal.practice_target and (len(primary) > 1 or "Matrix" in goal.title)
    if not (complete_group or proxy or "Widow Mine" in primary):
        primary = {**supporting_units(alive, primary, later), **primary}
    # A follow-up can increase an existing target without adding another icon.
    army = tuple((primary | later).items())[:4]
    units = {kind for kind, _ in army}
    first = describe({k: n for k, n in primary.items() if k in units})
    if goal.title == "Banshee + Cloak":
        first = first.replace("Banshee", "Cloaked Banshee")
    elif goal.title == "2 Ravens + Matrix":
        first += " + Matrix"
    follow_up = describe({k: n for k, n in later.items() if k in units})
    return Composition(f"{first} → {follow_up}" if follow_up else first, army, first)
