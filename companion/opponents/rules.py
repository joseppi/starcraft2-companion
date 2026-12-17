"""Production and placement rules shared by the compiler and private worker."""

from math import dist

from .tracker import BASES, GAS

VERSION = 1
TAGS = ("Eco", "Standard", "Harass", "Pressure", "Timing", "Proxy")
SUPPLIERS = {"Protoss": "PYLON", "Terran": "SUPPLYDEPOT", "Zerg": "OVERLORD"}
PRODUCTION = {"BARRACKS", "FACTORY", "STARPORT"}
FLYERS = PRODUCTION | {"COMMANDCENTER", "ORBITALCOMMAND"}
EVEN = {
    "SUPPLYDEPOT",
    "MISSILETURRET",
    "SENSORTOWER",
    "PYLON",
    "PHOTONCANNON",
    "SHIELDBATTERY",
    "DARKSHRINE",
    "SPIRE",
    "SPORECRAWLER",
    "SPINECRAWLER",
}
BUILDINGS = {
    "Terran": {
        "COMMANDCENTER",
        "SUPPLYDEPOT",
        "REFINERY",
        "BARRACKS",
        "FACTORY",
        "STARPORT",
        "ARMORY",
        "ENGINEERINGBAY",
        "MISSILETURRET",
        "GHOSTACADEMY",
        "FUSIONCORE",
        "SENSORTOWER",
        "BUNKER",
    },
    "Protoss": {
        "NEXUS",
        "PYLON",
        "GATEWAY",
        "ASSIMILATOR",
        "CYBERNETICSCORE",
        "FORGE",
        "PHOTONCANNON",
        "SHIELDBATTERY",
        "TWILIGHTCOUNCIL",
        "TEMPLARARCHIVE",
        "DARKSHRINE",
        "STARGATE",
        "FLEETBEACON",
        "ROBOTICSFACILITY",
        "ROBOTICSBAY",
    },
}
# Estimated starts in Faster game loops. Completions always come from the tracker.
TRAIN = {
    "COMMANDCENTER": {"SCV": 272},
    "BARRACKS": {"MARINE": 400, "REAPER": 720, "MARAUDER": 480, "GHOST": 640},
    "FACTORY": {"HELLION": 480, "SIEGETANK": 720, "WIDOWMINE": 480, "CYCLONE": 720, "THOR": 960},
    "STARPORT": {
        "MEDIVAC": 672,
        "VIKINGFIGHTER": 672,
        "LIBERATOR": 960,
        "BANSHEE": 960,
        "RAVEN": 768,
        "BATTLECRUISER": 1440,
    },
    "NEXUS": {"PROBE": 272},
    "GATEWAY": {
        "ZEALOT": 608,
        "STALKER": 672,
        "SENTRY": 512,
        "ADEPT": 672,
        "HIGHTEMPLAR": 880,
        "DARKTEMPLAR": 880,
    },
    "STARGATE": {"PHOENIX": 560, "ORACLE": 832, "VOIDRAY": 960, "TEMPEST": 960},
    "ROBOTICSFACILITY": {
        "OBSERVER": 480,
        "WARPPRISM": 800,
        "IMMORTAL": 880,
        "COLOSSUS": 1200,
        "DISRUPTOR": 800,
    },
}
PRODUCER = {kind: name for name, items in TRAIN.items() for kind in items}
LAB = {"SIEGETANK", "CYCLONE", "MARAUDER", "GHOST", "BANSHEE", "RAVEN", "THOR", "BATTLECRUISER"}
ADVANCED_TRAIN = {
    "THOR": ("BUILDTHOR", "ARMORY"),
    "TEMPEST": ("TRAINTEMPEST", "FLEETBEACON"),
    "BATTLECRUISER": ("TRAINBATTLECRUISER", "FUSIONCORE"),
}
ADVANCED_RESEARCH = {
    # The long opening must contain the command as well as a completion.
    # Durations bound the search across patches and Protoss acceleration.
    "HIGHCAPACITYBARRELS": ("FACTORYTECHLAB", 1760, "ResearchInfernalPreIgniter"),
    "CYCLONELOCKONDAMAGEUPGRADE": ("FACTORYTECHLAB", 2240, "ResearchCycloneLockOnDamageUpgrade"),
    "DRILLCLAWS": ("FACTORYTECHLAB", 1760, "ResearchDrillingClaws"),
    "BANSHEESPEED": ("STARPORTTECHLAB", 2240, "ResearchBansheeSpeed"),
    "PSISTORMTECH": ("TEMPLARARCHIVE", 1760, "ResearchPsiStormTech"),
    "TEMPESTGROUNDATTACKUPGRADE": ("FLEETBEACON", 2240, "ResearchGravitySling"),
    "BATTLECRUISERENABLESPECIALIZATIONS": ("FUSIONCORE", 2240, "ResearchWeaponRefit"),
}
RESEARCH_TECH = {"DRILLCLAWS": "ARMORY"}
# Tracker names mapped to their actual SC2 upgrade and producer.
RESEARCH = {
    **{kind: (producer, duration) for kind, (producer, duration, _) in ADVANCED_RESEARCH.items()},
    "STIMPACK": ("BARRACKSTECHLAB", 2240),
    "SHIELDWALL": ("BARRACKSTECHLAB", 1760),
    "PUNISHERGRENADES": ("BARRACKSTECHLAB", 960),
    "BANSHEECLOAK": ("STARPORTTECHLAB", 1760),
    "INTERFERENCEMATRIX": ("STARPORTTECHLAB", 1280),
    "TERRANINFANTRYWEAPONSLEVEL1": ("ENGINEERINGBAY", 2560),
    "TERRANINFANTRYARMORSLEVEL1": ("ENGINEERINGBAY", 2560),
    "TERRANVEHICLEWEAPONSLEVEL1": ("ARMORY", 2560),
    "WARPGATERESEARCH": ("CYBERNETICSCORE", 2240),
    "BLINKTECH": ("TWILIGHTCOUNCIL", 2240),
    "CHARGE": ("TWILIGHTCOUNCIL", 2240),
    "ADEPTPIERCINGATTACK": ("TWILIGHTCOUNCIL", 2240),
    "PROTOSSGROUNDWEAPONSLEVEL1": ("FORGE", 2560),
    "PROTOSSGROUNDARMORSLEVEL1": ("FORGE", 2560),
    "PROTOSSAIRWEAPONSLEVEL1": ("CYBERNETICSCORE", 2560),
    "EXTENDEDTHERMALLANCE": ("ROBOTICSBAY", 2240),
}
ADDONS = {producer + part for producer in PRODUCTION for part in ("TECHLAB", "REACTOR")}


def legacy_cyclones(plan):
    """5.0.12 and 5.0.13 allowed training Cyclones without a Tech Lab."""
    return (
        plan["race"] == "Terran"
        and plan["release"].startswith(("5.0.12.", "5.0.13."))
        and any(g["kind"] == "CYCLONE" for g in plan["goals"])
    )


def footprint_radius(kind):
    """Half the width on the build grid, including live Terran structure modes."""
    if kind in BASES or kind in {"ORBITALCOMMAND", "PLANETARYFORTRESS"}:
        return 2.5
    if kind in EVEN or kind in ADDONS or kind in {"SUPPLYDEPOTLOWERED", "TECHLAB", "REACTOR"}:
        return 1
    return 1.5


def forward_structure(goal, plan):
    """Only production structures on the opposing half define a proxy."""
    return (
        goal["kind"]
        in PRODUCTION | {"NEXUS", "GATEWAY", "ROBOTICSFACILITY", "STARGATE", "HATCHERY"}
        and goal.get("op", "build") == "build"
        and goal.get("site") is not None
        and dist(goal["site"], plan["other"]) < dist(goal["site"], plan["origin"])
    )


def point_for(plan, start, site, kind, expansions=()):
    """Translate a replay site into this actual spawn, respecting gas and base anchors."""
    origin, other = tuple(plan["origin"]), tuple(plan["other"])
    if tuple(start) not in (origin, other) or origin == other:
        raise ValueError("Unverified spawn.")
    if site is None:
        return None
    if tuple(start) == origin:
        return tuple(site)
    if kind in GAS:
        return {tuple(p): tuple(q) for p, q in plan["opposite_gas"]}[tuple(site)]
    dx, dy = site[0] - origin[0], site[1] - origin[1]
    if plan["swap"]:
        dx, dy = dy, dx
    sx, sy = plan.get("signs", (-1, -1))
    result = other[0] + sx * dx, other[1] + sy * dy
    if expansions and kind in BASES | {"ORBITALCOMMAND"}:
        closest = min(expansions, key=lambda p: dist(result, p))
        if dist(closest, result) < 3.5:
            return tuple(closest)
    return result


def facing(plan, start, expansions=()):
    """Return a fresh list. Landing sites determine the pad, which always faces right."""
    return [
        {**g, "site": point_for(plan, start, g.get("site"), g["kind"], expansions)}
        for g in plan["goals"]
    ]
