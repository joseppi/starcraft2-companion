"""Bounded, player-specific evidence carried separately from a scored opening.

The worker never needs replay files, chat, opponents' observations or targets on
the original map. The same evidence works at either spawn on an adapted map.
"""

from dataclasses import dataclass

from .rules import ADDONS, BUILDINGS
from .tracker import ARMY, BASES, FPS, GAS, PATCHES, STARTS

VERSION = 1
YEARS = {2025, 2026}
STRIDE = round(5 * FPS)
MAX_GAME = round(2 * 60 * 60 * FPS)
SOURCE = ("replay_sha256", "map_sha256", "release", "pid", "race", "against", "cutoff")
BASE_MORPHS = {"ORBITALCOMMAND", "PLANETARYFORTRESS", "LAIR", "HIVE"}
TECH = {
    "Zerg": {
        "SPAWNINGPOOL",
        "ROACHWARREN",
        "BANELINGNEST",
        "EVOLUTIONCHAMBER",
        "HYDRALISKDEN",
        "INFESTATIONPIT",
        "SPIRE",
        "GREATERSPIRE",
        "NYDUSNETWORK",
        "LAIR",
        "HIVE",
        "LURKERDENMP",
        "ULTRALISKCAVERN",
    },
    "Terran": (BUILDINGS["Terran"] | ADDONS | {"ORBITALCOMMAND", "PLANETARYFORTRESS"})
    - BASES
    - GAS
    - {"SUPPLYDEPOT", "MISSILETURRET", "SENSORTOWER", "BUNKER"},
    "Protoss": BUILDINGS["Protoss"] - BASES - GAS - {"PYLON", "PHOTONCANNON", "SHIELDBATTERY"},
}
FORCES = {
    "Zerg": {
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
    },
    "Terran": {
        "MARINE",
        "REAPER",
        "MARAUDER",
        "GHOST",
        "HELLION",
        "HELLIONTANK",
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
    },
}
FORCES["Protoss"] = ARMY - FORCES["Zerg"] - FORCES["Terran"] - {"QUEEN"}
SUPPORT = {"MEDIVAC", "OVERSEER", "OVERLORDTRANSPORT", "WARPPRISM", "OBSERVER", "RAVEN"}
TRANSPORT = {"Zerg": "OVERLORDTRANSPORT", "Terran": "MEDIVAC", "Protoss": "WARPPRISM"}
PASSENGERS = {
    "Zerg": {"ZERGLING", "BANELING", "ROACH", "RAVAGER", "HYDRALISK", "QUEEN", "LURKERMP"},
    "Terran": {
        "MARINE",
        "MARAUDER",
        "GHOST",
        "REAPER",
        "SIEGETANK",
        "WIDOWMINE",
        "HELLION",
        "HELLIONTANK",
        "CYCLONE",
        "THOR",
    },
    "Protoss": {
        "ZEALOT",
        "ADEPT",
        "STALKER",
        "IMMORTAL",
        "HIGHTEMPLAR",
        "DARKTEMPLAR",
        "SENTRY",
        "ARCHON",
        "DISRUPTOR",
    },
}


TUNNEL_CARGO = PASSENGERS["Zerg"] | {"INFESTOR", "SWARMHOSTMP", "ULTRALISK"}


@dataclass(frozen=True)
class Goal:
    """Concurrent targets, never lifetime production totals."""

    army: dict[str, int]
    tech: dict[str, int]
    upgrades: tuple[str, ...]
    workers: int
    bases: int
    gas: int
    queens: int
    recovering: bool
    expired: bool
    upcoming: tuple[str, ...] = ()
    extra_producers: int = 0
    gas_staff: int = 3


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def counts(values, allowed, limit):
    return (
        isinstance(values, dict)
        and values.keys() <= allowed
        and all(integer(n, 1, limit) for n in values.values())
    )


def _valid(data, plan):
    if (
        set(data) - {"creep", "drops", "tunnels"}
        != {"version", "year", "source", "end", "samples", "research", "waves", "lost"}
        or not integer(data["version"], VERSION, VERSION)
        or type(data["year"]) is not int
        or data["year"] not in YEARS
        or plan.get("custom")
        or plan["release"] not in PATCHES
        or data["source"] != {key: plan[key] for key in SOURCE}
        or type(data["source"]["pid"]) is not int
        or plan["race"] not in STARTS
        or not integer(data["end"], plan["cutoff"], MAX_GAME)
    ):
        return False
    race, end = plan["race"], data["end"]
    if "creep" in data:
        starts = data["creep"]
        if race != "Zerg" or not isinstance(starts, list) or len(starts) > 4096:
            return False
        last = 1
        for at in starts:
            if not integer(at, last, end):
                return False
            last = at
    samples = data["samples"]
    if not isinstance(samples, list) or not 1 <= len(samples) <= 2 + end // STRIDE:
        return False
    last = -1
    for at, workers, bases, gas, queens, army, tech in samples:
        if not (
            integer(at, last + 1, end)
            and (at == end or at % STRIDE == 0)
            and integer(workers, 0, 200)
            and integer(bases, 0, 100)
            and integer(gas, 0, 100)
            and integer(queens, 0, 100 if race == "Zerg" else 0)
            and counts(army, FORCES[race], 400)
            and counts(tech, TECH[race], 100)
        ):
            return False
        last = at
    if samples[0] != [0, 12, 1, 0, 0, {}, {}] or last != end:
        return False
    research = data["research"]
    if not isinstance(research, list) or len(research) > 160:
        return False
    seen = set()
    last = 0
    for at, name in research:
        if not (
            integer(at, last, end)
            and isinstance(name, str)
            and 1 <= len(name) <= 64
            and name.isascii()
            and name.isalnum()
            and name.isupper()
            and name not in seen
        ):
            return False
        last = at
        seen.add(name)

    lost = data["lost"]
    if lost is not None and not integer(lost, 0, end):
        return False
    if "tunnels" in data:
        tunnels = data["tunnels"]
        if race != "Zerg" or not isinstance(tunnels, list) or not 1 <= len(tunnels) <= 128:
            return False
        first = next((row[0] for row in samples if "NYDUSNETWORK" in row[6]), None)
        last = plan["cutoff"] + 1
        for start, zone, crew in tunnels:
            if not (
                integer(start, last, end)
                and first is not None
                and first <= start + STRIDE
                and zone in {"main", "natural", "front", "left", "right", "wide_left", "wide_right"}
                and counts(crew, TUNNEL_CARGO, 12)
                and (not crew or lost is None or start < lost + 35 * FPS)
            ):
                return False
            last = start
    drops = data.get("drops", [])
    if not isinstance(drops, list) or len(drops) > 256:
        return False
    last = max(1, plan["cutoff"] - round(45 * FPS))
    for pickup, landing, passengers, zone in drops:
        if not (
            integer(pickup, last, end)
            and integer(landing, plan["cutoff"] + 1, (lost - 1 if lost is not None else end))
            and 5 * FPS < landing - pickup < 115 * FPS
            and counts(passengers, PASSENGERS[race], 8)
            and passengers
            and zone in {"main", "natural", "flank"}
        ):
            return False
        last = pickup
    if not isinstance(data["waves"], list) or len(data["waves"]) > 1 + end // STRIDE:
        return False
    last = plan["cutoff"]
    for at, group in data["waves"]:
        if not (
            integer(at, last + 1, (lost - 1 if lost is not None else end))
            and counts(group, FORCES[race], 400)
            and sum(n for k, n in group.items() if k not in SUPPORT) >= 3
        ):
            return False
        last = at
    return True


def validate(data, plan):
    """Fail closed on mismatched sides, practice profiles or malformed input."""
    try:
        if _valid(data, plan):
            return
    except (TypeError, KeyError, ValueError, IndexError, AttributeError):
        pass
    raise ValueError("Invalid replay continuation. Prepare this opening again.")
