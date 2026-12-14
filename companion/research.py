"""Terran research names, short icon labels and replay identifiers."""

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
