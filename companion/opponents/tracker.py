"""Race- and slot-aware replay evidence shared by import and local trials."""

from collections import defaultdict
from copy import copy

FPS = 22.4
LIMIT = 10080
PATCHES = frozenset(
    {
        "5.0.12.91115",
        "5.0.13.92174",
        "5.0.13.92440",
        "5.0.14.93272",
        "5.0.14.93333",
        "5.0.14.94137",
        "5.0.15.95841",
        "5.0.15.96163",
        "5.0.15.96592",
        "5.0.15.96883",
        "5.0.17.98745",
    }
)
STARTS = {
    "Terran": {"SCV": 12, "COMMANDCENTER": 1},
    "Protoss": {"PROBE": 12, "NEXUS": 1},
    "Zerg": {"DRONE": 12, "HATCHERY": 1, "OVERLORD": 1},
}
BASES = {"COMMANDCENTER", "HATCHERY", "NEXUS"}
GAS = {"REFINERY", "ASSIMILATOR", "EXTRACTOR"}
RICH_GAS = {k + "RICH": k for k in GAS}


def structure_kind(kind):
    """Canonical command targets across rich gas and alternate appearance IDs."""
    if kind == "GHOSTALTERNATE":
        return "GHOST"
    return RICH_GAS.get(kind, kind)


ARMY = frozenset(
    [
        "MARINE",
        "REAPER",
        "MARAUDER",
        "GHOST",
        "HELLION",
        "WIDOWMINE",
        "SIEGETANK",
        "CYCLONE",
        "THOR",
        "VIKINGFIGHTER",
        "MEDIVAC",
        "LIBERATOR",
        "RAVEN",
        "BANSHEE",
        "BATTLECRUISER",
        "ZEALOT",
        "ADEPT",
        "STALKER",
        "SENTRY",
        "HIGHTEMPLAR",
        "DARKTEMPLAR",
        "ARCHON",
        "OBSERVER",
        "WARPPRISM",
        "IMMORTAL",
        "COLOSSUS",
        "DISRUPTOR",
        "ORACLE",
        "PHOENIX",
        "VOIDRAY",
        "TEMPEST",
        "CARRIER",
        "MOTHERSHIP",
        "QUEEN",
        "ZERGLING",
        "BANELING",
        "ROACH",
        "RAVAGER",
        "OVERSEER",
        "HYDRALISK",
        "LURKERMP",
        "MUTALISK",
        "CORRUPTOR",
        "INFESTOR",
        "SWARMHOSTMP",
        "VIPER",
        "BROODLORD",
        "ULTRALISK",
        "OVERLORDTRANSPORT",
    ]
)
MORPHS = {
    "BANELINGCOCOON": "BANELING",
    "RAVAGERCOCOON": "RAVAGER",
    "OVERLORDCOCOON": "OVERSEER",
    "TRANSPORTOVERLORDCOCOON": "OVERLORDTRANSPORT",
    "LURKERMPEGG": "LURKERMP",
    "BROODLORDCOCOON": "BROODLORD",
}


def standard_economy(race, units):
    """Verify distinct, known tags for exactly the required starting economy."""
    required = STARTS.get(race)
    if not required or not all(len(units.get(k, ())) == n for k, n in required.items()):
        return False
    tags = {tag for kind in required for tag in units[kind]}
    return (
        len(tags) == sum(required.values())
        and all(type(tag) is int and tag > 0 for tag in tags)
        and sum(len(units.get(k, ())) for k in ("DRONE", "SCV", "PROBE")) == 12
        and sum(len(units.get(k, ())) for k in BASES) == 1
    )


def starting_units(replay):
    """Return both slots and their frame-zero tags after validating the economy."""
    players = {p.pid: p for p in replay.players}
    if (
        replay.speed != "Faster"
        or len(replay.players) != 2
        or len(players) != 2
        or any(getattr(p, "team_id", None) is None for p in players.values())
        or len({p.team_id for p in players.values()}) != 2
    ):
        raise ValueError("Choose a Faster 1v1 replay.")
    initial = defaultdict(lambda: defaultdict(set))
    for e in replay.tracker_events:
        if e.frame > 0:
            break
        if e.name == "UnitBornEvent" and e.control_pid in players:
            initial[e.control_pid][e.unit_type_name.upper()].add(getattr(e, "unit_id", None))
    claimed = set()
    for pid, p in players.items():
        # Some sc2reader versions leave the plural Russian race untranslated.
        # Keep the original replay object intact and verify the same frame-zero tags.
        if p.play_race == "Зерги":
            players[pid] = p = copy(p)
            p.play_race = "Zerg"
        units = initial[pid]
        if not standard_economy(p.play_race, units):
            raise ValueError(
                "Both players need a verified 12-worker starting economy. "
                "Zerg requires 12 starting Drones."
            )
        tags = {tag for kind in STARTS[p.play_race] for tag in units[kind]}
        if not claimed.isdisjoint(tags):
            raise ValueError("Ambiguous 12-worker start. Players share unit tags.")
        claimed.update(tags)
    return players, initial


def participants(replay):
    """Require two distinct, opposing slots and their actual frame-zero economy."""
    return starting_units(replay)[0]


def products(replay, limit=LIMIT):
    """Yield (frame, owner, unit type, tag) once per army product.

    Protoss warp-ins are foundations followed by UnitDone. Siege transitions,
    changelings, hallucination effects and cancelled morphs are not new products.
    """
    owned = {}
    pending = {}
    sentries = set()
    for e in replay.tracker_events:
        if e.frame > limit:
            break
        tag = getattr(e, "unit_id", None)
        if e.name in ("UnitBornEvent", "UnitInitEvent"):
            owned[tag] = e.control_pid
            kind = structure_kind(e.unit_type_name.upper())
            if getattr(e, "producer_id", None) in sentries:
                # Hallucinations arrive in the tracker as normal births.
                continue
            if kind == "SENTRY":
                sentries.add(tag)
            if e.name == "UnitInitEvent":
                pending[tag] = kind
                continue
        elif e.name == "UnitDoneEvent":
            kind = pending.pop(tag, None)
        elif e.name == "UnitTypeChangeEvent":
            kind = e.unit_type_name.upper()
            if kind in MORPHS:
                pending[tag] = MORPHS[kind]
                continue
            if pending.pop(tag, None) != kind:
                continue
        else:
            continue
        if e.frame and kind in ARMY and tag in owned:
            yield e.frame, owned[tag], kind, tag
