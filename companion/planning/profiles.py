"""Review index keyed by cue fingerprint. Values hold replay SHA-256, player and marks.

Verified replay times use game loops. Sheet starts have an empty source hash and use seconds.
"""

from typing import NamedTuple


class PracticeTarget(NamedTuple):
    """Additional verified readiness goal alongside an opening's default goal."""

    frame: int
    title: str
    evidence: str


# The older timing sheet reverses the Factory and Orbital Command starts.
# Both cue orders share the same verified recording and practice milestones.
TANK_DROP_SHEET = "a6ecc4386a831c49fbb30af103fd0e245d43ac4817a95d04fb0e7e8b44d1ad15"
TANK_DROP = "4b431bc47bacd0cb38ad02d7e153848bea79d6d790146743fa44a28d333c82dc"

PROFILES = {
    "18a6290bae1582031027fdd8ab411bb99477f9a7a6bb50c191a5d05452dcedd0": (
        "26863f8f980a675e560468c1e1fc1b454e973607378ebc75152c624dfe3e1c14",
        1,
        (
            (5951, "4 Hellions + Banshee", "All five completed before the first Hellion loss."),
            (6231, "Third CC online", "Third Command Center completed."),
            (6035, "Hellion pressure", "First Zergling killed by a Hellion on the enemy side."),
        ),
    ),
    "e6620b53213bd9c8a28f56dbca5655db518d6041d5fcb9ed2c83a88fbd1ac01f": (
        "807976930f19f8d9386be2fd5ee7f634dc8c26ec74662ac5ab7ffcd8802fa7e3",
        1,
        (
            (
                7105,
                "Three forces ready",
                "Two Mines and a Medivac, a Liberator, and a 10 Marine / 2 Tank group. AI demonstration.",
            ),
            (
                8172,
                "Air and mine contact",
                "Liberator and Mines killed Probes at separate locations within one second.",
            ),
        ),
    ),
    "20a022b5e71519ea4ebd7fb59e21e2dd3ab1eeed32174627326726f89dd78f89": (
        "21cf70c5eb2de7934aa903d8ce4c6bb7fb90916d65d01f1587cdb897b8038a18",
        2,
        (
            (5919, "First Banshee", "First Banshee completed after the third CC."),
            (
                7118,
                "Cloak + 2 Banshees",
                "Cloak completed with both Banshees alive. Both later scored kills.",
            ),
            (7965, "Banshee · Queen kill", "First confirmed Banshee kill across the map."),
        ),
    ),
    "7a0faacf668cb58736ac7af2641692fc10c6ee3b4a96a6f19f7c5c160e2619b3": (
        "",
        0,
        (
            (161, "Third CC starts", "Saved construction start. No linked replay."),
            (267, "Two Barracks start", "Saved construction starts."),
        ),
    ),
    "a17c6e7ae5ace2db5c89554f898a060c0127524f6c6de385fb602dedd753613e": (
        "f4cf4d76535999b879f9f7ccb98f2c6364f9479a6b61decbba40cb1416102658",
        1,
        (
            (
                7025,
                "Battlecruiser ready",
                "One Battlecruiser later killed a Queen and workers. AI demonstration.",
            ),
            (7848, "Third CC online", "Third Command Center completed."),
            (7249, "BC · Queen kill", "First confirmed Battlecruiser kill across the map."),
        ),
    ),
    "b4a4342eb81282c516fc80d62eefdda23e8d4937ca6d7bd8281728d47248f974": (
        "6931d7e414fafa2979d29b4a2cbaf5bd2631d95f7f0b5cad9c8e9da65a08a162",
        1,
        (
            (
                5926,
                "6 Hellbats ready",
                "All six transformations completed. Four Marines, one Reaper and one Medivac accompanied them.",
            ),
            (
                5496,
                "6 Hellions ready",
                "Six Hellions completed before the Armory and transformation.",
            ),
            (
                5003,
                "Hellion pressure",
                "Two Hellions and one Reaper received an attack order toward the enemy side.",
            ),
            (
                6638,
                "Third CC starts",
                "Started during the attack, shortly before the replay ended. Completion was not recorded.",
            ),
        ),
    ),
    "56b74df70bd02201178bb4b9280dfde2d11bda3726a2dc10ce89891b11f6125c": (
        "",
        0,
        (
            (
                214,
                "Stim and +1 started",
                "Infantry Weapons Level 1 started after Stimpack. Saved starts only.",
            ),
            (229, "Combat Shield starts", "Saved research start."),
        ),
    ),
    "f93e53571604e72992eb2f04ae4a9dd84676c106bc69f717296c82762d01a293": (
        "78a1327ddc7299e0329405bc21eeec489883c7f5d0515145445e366298050e72",
        2,
        (
            (6888, "Raven + 2 Tanks", "Second Tank completed with the Raven alive."),
            (
                8670,
                "Attack order",
                "21 Marines and 2 Tanks selected for an attack order. Not confirmed arrival of the entire force.",
            ),
            PracticeTarget(
                7538,
                "21 Marines + 2 Tanks",
                "The last Marines in this group completed before any home losses. The attack order followed at 6:27.05.",
            ),
        ),
    ),
    "75d4120da4c4b0cb16d30fb02dc63f52e87e2471745b3aed8d0a9cf225a43735": (
        "0f4385ffea043511d6aab20713728bb4cbc405444e2752a598f080a3873b9a7c",
        2,
        (
            (
                5731,
                "2 Widow Mines + 1 Medivac",
                "Both Mines received the load order together 0.71 seconds after the Medivac finished.",
            ),
            (
                6247,
                "Third CC starts",
                "Construction begins before the drop lands. No SCVs lost at home.",
            ),
            (
                7332,
                "First unload order",
                "The first unload command targeted the enemy side. Both Mines burrowed later at 5:48.",
            ),
            (
                7847,
                "Third CC online",
                "Construction finished. Mining at the third is not confirmed.",
            ),
            (
                7903,
                "First Mine kill",
                "A Mine from the drop killed a Probe. A Liberator also hit the mineral line.",
            ),
        ),
    ),
    "4ebec1053b704f03102b7a4e41228a63850925b6cb82f3e76dc9fad7d2326437": (
        "9cbf1bf3ec45aa376aac115a4e4bbdeea291ac93892382ec38eee0772c22953e",
        1,
        (
            (
                5672,
                "2 Mines + Medivac",
                "Both Mines and the transport were observed on the opposing side.",
            ),
            (4538, "Hellion ready", "This Hellion killed Probes before the drop."),
        ),
    ),
    "739cd63646caecd79c20445b43e8d3f517428da8a6e75f620aa8c1031f0b4f18": (
        "2e5e67ec15118b553442875cf5336c39827fbaf42c85ccd84f573e0b52f37b0c",
        1,
        (
            (
                5920,
                "10 Marines + Tank + Medivac",
                "Selected together with a scouting Reaper. Tank and Marines confirmed on the far side.",
            ),
            (6678, "Tank · first Probe kill", "The Tank killed Probes at the opponent's base."),
        ),
    ),
    "8484ceaa7aa000c9320ec98a86768ddc14d64147d0cc3b0532e102f1fcc08c89": (
        "",
        0,
        (
            (
                118,
                "Concussive Shells start",
                "Saved TvP research start. Linked replay is versus Zerg AI and differs in timing.",
            ),
        ),
    ),
    "06215f05144fa92e6222c0daee7d0fd7d4eff02d4dac1988ebfc78b41846e609": (
        "bae6bcf35c8b2b033182a925478f98df9d22a5ebbc48e53e1f3767554871ded5",
        1,
        (
            (
                7028,
                "2 Ravens + Matrix",
                "Interference Matrix finished four loops before the second Raven. Readiness only.",
            ),
            (7663, "Third CC online", "Third Command Center completed."),
            (
                6835,
                "First pressure order",
                "Three Reapers, two Hellions and a Cyclone were ordered toward the opposing base.",
            ),
        ),
    ),
    "aafd3f7ef9ea44394488b387c24dd2e5815d75c3f74ed104280c728c34b807ca": (
        "93484bdec5b521f59a8f26ff2f079ec2a393dd74d022b9e7e6a1894b6c452fcc",
        1,
        (
            (
                7176,
                "Third CC online",
                "Expansion completion. An earlier Medivac order alone does not confirm a successful drop.",
            ),
            (5795, "Medivac ready", "First Medivac completed."),
            (
                9041,
                "Attack order",
                "Nine Marines, one Tank and a Medivac were ordered to attack on the opposing side.",
            ),
        ),
    ),
    "9d22144edbd2e89e2fabaa7a458ef5cde300a95f4e2916560a1e26bbb338f568": (
        "",
        0,
        ((312, "Third CC starts", "Saved construction start. No linked replay."),),
    ),
    "b8c2d0766f994da12bf4ee0d4460c9f694ea2d431c928714400bd9f3aa720591": (
        "4f7e381267be51e423f9c7e149925280e6832b8548fad8276b535b1f4efd32d7",
        2,
        (
            (5976, "Banshee + Cloak", "Cloak finished before the first Banshee killed an SCV."),
            (6266, "Banshee · first SCV kill", "First confirmed kill at the enemy base."),
            PracticeTarget(
                6689,
                "6 Marines + 2 Cyclones + 1 Tank",
                "Ground pressure ready. All nine received the attack order at 5:11.83 before any losses at home. Both Cyclones were later seen across the map.",
            ),
            (8544, "Third CC starts", "Construction started before the later fight at home."),
            (10144, "Third CC online", "Third Command Center completed."),
        ),
    ),
    TANK_DROP_SHEET: (
        "e162007409569b33278f3c39000cfce39e044fc7e490ef821746d9daf007cf4c",
        1,
        (
            (
                4787,
                "4 Marines + Tank + Medivac",
                "Four of the five Marines ordered to load were confirmed across the map with the Tank.",
            ),
            (5984, "Second drop ready", "Four more Marines, a second Tank and a second Medivac."),
            (5872, "First SCV kill", "A Marine killed an SCV at the opposing base."),
        ),
    ),
    "332e572006ac0e215a3f9202464d098c27943e44eb53b49df2359e06de27fcf3": (
        "b2231ea442e3fb9416cdad422bc6ed1dc648fc47808d55c494db8bdc68b10d47",
        1,
        (
            (
                5922,
                "6 Hellions + Liberator",
                "All six Hellions were alive when the Liberator finished. The first four had already moved out with the Reaper.",
            ),
            (
                5256,
                "4 Hellions ready",
                "These four Hellions and a Reaper received a joint order toward the enemy side.",
            ),
            (7021, "Liberator contact", "First recorded Drone kill by that Liberator."),
            (5737, "Hellion contact", "A Hellion destroyed a Creep Tumor across the map."),
        ),
    ),
    "8a00e603bad2eaf858829eacd0a343b0c87debcb3ef697390ceaac354c8e625d": (
        "8cf19fabcd92093cd4c1d174005927d63af06a313ace3ede9d1fe03e3bf5fc10",
        2,
        (
            (
                6664,
                "12 Marines + 6 Marauders",
                "The 18 units in the push were ready. A thirteenth Marine was alive and received separate orders.",
            ),
            (
                10018,
                "Third CC after fighting",
                "Recorded after losses at home. Treat this expansion as game-specific, not a practice target.",
            ),
            (
                6992,
                "Stim, +1 and Shield",
                "Stim finished last, after Infantry Weapons Level 1 and Combat Shield, before the first Marine loss.",
            ),
            (7460, "Marauder contact", "First recorded Stalker kill by a Marauder across the map."),
        ),
    ),
    "0ea4594e6a6930ffbd593b174ce17dbc7f8b2e306323d5b2879bc3ad2764d086": (
        "e7433d75a1eb110d89bd9d5d5798be5b2ef803b6cf9266f1e23625e9c4bcb29f",
        2,
        (
            (
                3661,
                "3 Marines + 2 Marauders",
                "Second Barracks built forward. Concussive Shells completed 0.36 s later, before all five moved together.",
            ),
            (4169, "Marauder contact", "A Marauder killed an Adept across the map."),
        ),
    ),
    "375b933d510e53711b89891bc9eb6cb250c99e2aec71c5ced4b6ce8b74b5ec37": (
        "5e5e14d2b4b6d5e4ef3220aaff8de4524382e3a49e1ec3b80c775817abd4a02b",
        2,
        (
            (
                7240,
                "3 Tanks + 2 Ravens",
                "Defensive force ready while the third Command Center was under construction. No attack implied.",
            ),
            (
                8298,
                "Third CC online",
                "Third Command Center completed after two additional Factories started.",
            ),
            (
                10606,
                "Attack order",
                "A 27-unit group received an attack order across the map. This followed a Reaper loss at home.",
            ),
        ),
    ),
    "7ed748034b0e847e3e47522270f52dc28049e7f3084fa429f7426182b4a08b60": (
        "561c0070af1004f7138fe62b7a98d909888daf9822582fd53656345b01779efb",
        2,
        (
            (
                5350,
                "3 Mines + Medivac",
                "All three Mines were alive when the Medivac finished. All four were selected together before departure.",
            ),
            (
                5439,
                "Move out",
                "The Medivac received its first order across the map after the loading commands.",
            ),
            (5991, "Unload order", "First unload command for that Medivac on the enemy side."),
            (
                6088,
                "First Mine kill",
                "A Probe died to the second Mine. All three Mines scored Probe kills.",
            ),
        ),
    ),
    "82104da0023ee37cfef4b61212c9731d5867cdfe1d1fb367b407f885b0e9bfdb": (
        "bc62710191d8a55a30743f949ddf01e6517c04dde2fa87e8c139e54e8fb1aedc",
        1,
        (
            (
                5965,
                "6 Hellions + Banshee",
                "The first Banshee joined six living Hellions. A Hellion had already crossed the map. This is a production target.",
            ),
            (5110, "Third CC online", "The third Command Center completed."),
            (5814, "6 Hellions ready", "The sixth Hellion finished before the first Hellion loss."),
            (7045, "Cloak complete", "The replay records completion of Banshee Cloak."),
        ),
    ),
    "ff840bf22a00bd36eb0063f2fa1b0bb99440c3c4b242523c10a07300fe9c9e6b": (
        "a296d97a7b4b4fc246784c94ff276339147c995e00d238aeae308156af1ce9b0",
        1,
        (
            (
                6177,
                "Tank + Cyclone + Raven",
                "The first Raven completed with one Tank and one Cyclone alive. A production checkpoint before the first worker loss.",
            ),
            (
                6515,
                "Third CC online",
                "The third Command Center completed before the first SCV loss.",
            ),
        ),
    ),
}

PROFILES[TANK_DROP] = PROFILES[TANK_DROP_SHEET]

# Apply the reviewed name and practice cutoff only to an exact raw replay import.
REPLAY_DEFAULTS = {
    TANK_DROP: ("One-Base Tank Drop", 268),
    "75d4120da4c4b0cb16d30fb02dc63f52e87e2471745b3aed8d0a9cf225a43735": (
        "Widow Mine Drop into 3 CC (Vindicta)",
        360,
    ),
    "332e572006ac0e215a3f9202464d098c27943e44eb53b49df2359e06de27fcf3": (
        "Clem - Hellion Liberator",
        268,
    ),
    "8a00e603bad2eaf858829eacd0a343b0c87debcb3ef697390ceaac354c8e625d": (
        "3 Rax - Stim +1 (Nicoract)",
        314,
    ),
    "0ea4594e6a6930ffbd593b174ce17dbc7f8b2e306323d5b2879bc3ad2764d086": (
        "Proxy Marauder (ByuN)",
        168,
    ),
    "375b933d510e53711b89891bc9eb6cb250c99e2aec71c5ced4b6ce8b74b5ec37": (
        "Three-Base Turtle Mech (Dolan)",
        330,
    ),
    "7ed748034b0e847e3e47522270f52dc28049e7f3084fa429f7426182b4a08b60": (
        "Clem · Mine drop vs ShoWTimE",
        245,
    ),
    "82104da0023ee37cfef4b61212c9731d5867cdfe1d1fb367b407f885b0e9bfdb": (
        "HeroMarine · 3 CC vs Serral",
        270,
    ),
    "ff840bf22a00bd36eb0063f2fa1b0bb99440c3c4b242523c10a07300fe9c9e6b": (
        "Maru · Raven vs Cure",
        282,
    ),
}
