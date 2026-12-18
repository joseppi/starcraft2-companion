"""Terran practice cues and research identifiers for all three replay races."""

import re

# Display name -> (badge, research command, tracker completion, extra aliases).
RESEARCH = {
    "Stimpack": ("Stim", "ResearchStimpack", "Stimpack", ("Stim", "Stim Packs")),
    "Combat Shield": ("CS", "ResearchCombatShield", "ShieldWall", ("Combat Shields",)),
    "Concussive Shells": ("Conc", "ResearchConcussiveShells", "PunisherGrenades", ()),
    "Infernal Pre-Igniter": (
        "Blue",
        "ResearchInfernalPreIgniter",
        "HighCapacityBarrels",
        ("Blue Flame",),
    ),
    "Drilling Claws": ("Drill", "ResearchDrillingClaws", "DrillClaws", ()),
    "Smart Servos": ("Servo", "ResearchSmartServos", "SmartServos", ("Transformation Servos",)),
    "Mag-Field Accelerator": (
        "Mag",
        "ResearchCycloneLockOnDamageUpgrade",
        "CycloneLockOnDamageUpgrade",
        (),
    ),
    "Cloaking Field": ("Bans", "ResearchBansheeCloak", "BansheeCloak", ("Banshee Cloak",)),
    "Hyperflight Rotors": ("Rotor", "ResearchBansheeSpeed", "BansheeSpeed", ()),
    "Personal Cloaking": (
        "Ghost",
        "ResearchPersonalCloaking",
        "PersonalCloaking",
        ("Personal Cloak",),
    ),
    "Enhanced Shockwaves": ("EMP", "ResearchEnhancedShockwaves", "EnhancedShockwaves", ()),
    "Hi-Sec Auto Tracking": ("HiSec", "ResearchHiSecAutoTracking", "HiSecAutoTracking", ()),
    "Neosteel Frame": ("Frame", "ResearchNeosteelFrame", "NeosteelFrame", ()),
    "Neosteel Armor": (
        "Steel",
        "UpgradeStructureArmor",
        "TerranBuildingArmor",
        ("Building Armor",),
    ),
    "Yamato Cannon": (
        "Yama",
        "ResearchWeaponRefit",
        "BattlecruiserEnableSpecializations",
        ("Weapon Refit",),
    ),
    "Advanced Ballistics": (
        "Lib",
        "ResearchLiberatorAGRangeUpgrade",
        "LiberatorAGRangeUpgrade",
        ("Liberator Range",),
    ),
    "Rapid Reignition System": (
        "Boost",
        "ResearchMedivacIncreaseSpeedBoost",
        "MedivacIncreaseSpeedBoost",
        (),
    ),
    "Caduceus Reactor": ("Med", "ResearchMedivacCaduceusReactor", "MedivacCaduceusReactor", ()),
    "Interference Matrix": ("IM", "ResearchRavenInterferenceMatrix", "RavenInterferenceMatrix", ()),
    "Corvid Reactor": ("Rav", "ResearchRavenEnergyUpgrade", "RavenEnergyUpgrade", ()),
    "Moebius Reactor": ("Moe", "ResearchMoebiusReactor", "MoebiusReactor", ()),
}
for group, badge, command, tracker, short in (
    ("Infantry Weapons", "W", "UpgradeTerranInfantryWeapons", "TerranInfantryWeapons", "Weapons"),
    ("Infantry Armor", "A", "UpgradeTerranInfantryArmor", "TerranInfantryArmors", "Armor"),
    ("Vehicle Weapons", "VW", "UpgradeVehicleWeapons", "TerranVehicleWeapons", ""),
    ("Ship Weapons", "SW", "UpgradeShipWeapons", "TerranShipWeapons", ""),
    (
        "Vehicle and Ship Plating",
        "VA",
        "ResearchTerranVehicleAndShipArmorsLevel",
        "TerranVehicleAndShipArmors",
        "",
    ),
):
    for level in (1, 2, 3):
        names = [group, "Terran " + group]
        if short:
            names.append(short)
        if badge == "VA":
            names.extend(
                ["Vehicle and Ship Armor", "Terran Vehicle and Ship Armor", "Vehicle Plating"]
            )
        aliases = tuple(
            alias
            for name in names
            for alias in (f"{name} {level}", f"{level} {name}", f"{name} Level {level}")
        )
        RESEARCH[f"{group} Level {level}"] = (
            f"{badge}{level}",
            f"{command}{level}",
            f"{tracker}Level{level}",
            aliases,
        )


def key(name):
    return "".join(c for c in name.casefold() if c.isalnum())


ALIASES = {
    key(alias): name
    for name, (_, command, tracker, aliases) in RESEARCH.items()
    for alias in (name, command, tracker, *aliases)
}
COMMANDS = {command: name for name, (_, command, _, _) in RESEARCH.items()}
COMPLETIONS = {key(tracker): name for name, (_, _, tracker, _) in RESEARCH.items()}

# These are display names, separate from the Terran commands the practice editor accepts.
REPLAY_UPGRADES = {
    **COMPLETIONS,
    "warpgateresearch": "Warp Gate research",
    "blinktech": "Blink",
    "adeptpiercingattack": "Resonating Glaives",
    "psistormtech": "Psionic Storm",
    "darktemplarblinkupgrade": "Shadow Stride",
    "voidrayspeedupgrade": "Flux Vanes",
    "tempestgroundattackupgrade": "Tectonic Destabilizers",
    "zerglingmovementspeed": "Metabolic Boost",
    "zerglingattackspeed": "Adrenal Glands",
    "overlordspeed": "Pneumatized Carapace",
    "centrificalhooks": "Centrifugal Hooks",
    "evolvegroovedspines": "Grooved Spines",
    "evolvemuscularaugments": "Muscular Augments",
    "interferencematrix": "Interference Matrix",
    "observergraviticbooster": "Gravitic Boosters",
    "graviticdrive": "Gravitic Drive",
    "phoenixrangeupgrade": "Anion Pulse-Crystals",
    "lurkerrange": "Seismic Spines",
    "diggingclaws": "Adaptive Talons",
    "charge": "Charge",
    "extendedthermallance": "Extended Thermal Lance",
    "burrow": "Burrow",
    "tunnelingclaws": "Tunneling Claws",
    "glialreconstitution": "Glial Reconstitution",
    "neuralparasite": "Neural Parasite",
    "chitinousplating": "Chitinous Plating",
    "anabolicsynthesis": "Anabolic Synthesis",
    "frenzy": "Frenzy",
}


def replay_label(raw):
    """Keep unknown tracker names readable without requiring a supported practice cue."""
    if name := REPLAY_UPGRADES.get(raw.lower()):
        return name
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", raw).replace("Armors", "Armor")


def is_research(raw):
    # The tracker also issues an upgrade event whenever a player earns a spray.
    return isinstance(raw, str) and bool(raw.strip()) and not raw.lower().startswith("spray")


def completion_name(event, players, seen):
    """Keep the first actual research completion per player, across tracker aliases."""
    if event.frame <= 0 or event.pid not in players or not is_research(event.upgrade_type_name):
        return None
    name = replay_label(event.upgrade_type_name)
    identity = event.pid, name.casefold()
    if identity in seen:
        return None
    seen.add(identity)
    return name


def completions(events, players, end):
    """First confirmed completion of each upgrade for each participant, in replay order."""
    seen = set()
    for event in events:
        if event.frame > end:
            break
        if event.name == "UpgradeCompleteEvent" and (name := completion_name(event, players, seen)):
            yield event.pid, name, event.frame


LEGACY_COMMANDS = {
    (164, 0): "Stimpack",
    (164, 1): "Combat Shield",
    (164, 2): "Concussive Shells",
    (161, 0): "Hi-Sec Auto Tracking",
    (161, 1): "Neosteel Armor",
    **{(161, n + 1): f"Infantry Weapons Level {n}" for n in (1, 2, 3)},
    **{(161, n + 5): f"Infantry Armor Level {n}" for n in (1, 2, 3)},
}
COMMANDS.update(
    {
        "ResearchCloakingField": "Cloaking Field",
        "ResearchCaduceusReactor": "Caduceus Reactor",
        "ResearchCorvidReactor": "Corvid Reactor",
        "ResearchInterferenceMatrix": "Interference Matrix",
        "ResearchTransformationServos": "Smart Servos",
    }
)

# sc2reader has several names for the same order across LotV protocols.
# A name alone is never a cue. Match it to a completion for that player.
REPLAY_COMMANDS = {
    **COMMANDS,
    "ResearchWarpGate": "Warp Gate research",
    "ResearchPsiStorm": "Psionic Storm",
    "ResearchGravitySling": "Tectonic Destabilizers",
    "ResearchAnionPulseCrystals": "Anion Pulse-Crystals",
    "UpgradesShields3": "Protoss Shields Level 3",
}
for command, group in (
    ("UpgradeGroundWeapons", "Protoss Ground Weapons"),
    ("UpgradeGroundArmor", "Protoss Ground Armor"),
    ("UpgradeAirWeapons", "Protoss Air Weapons"),
    ("UpgradeAirArmor", "Protoss Air Armor"),
    ("UpgradeShields", "Protoss Shields"),
    ("EvolveMeleeAttacks", "Zerg Melee Weapons"),
    ("EvolveMissileAttacks", "Zerg Missile Weapons"),
    ("EvolveGroundCarapace", "Zerg Ground Armor"),
    ("EvolveFlyerAttacks", "Zerg Flyer Weapons"),
    ("EvolveFlyerCarapace", "Zerg Flyer Armor"),
):
    for level in (1, 2, 3):
        display = f"{group} Level {level}"
        REPLAY_COMMANDS[f"{command}{level}"] = display
        REPLAY_UPGRADES[key(display.replace("Armor", "Armors"))] = display

RESEARCH_NAMES = frozenset(REPLAY_UPGRADES.values())


def research_command(ability):
    if name := REPLAY_COMMANDS.get(ability):
        return name
    for prefix in ("Research", "Evolve"):
        if ability.startswith(prefix):
            name = replay_label(ability.removeprefix(prefix))
            return name if name in RESEARCH_NAMES else None
    return None
