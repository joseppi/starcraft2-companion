"""Read-only, player-perspective cards and their observed opening events."""

import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..discovery import EVENTS
from ..opponents.tracker import FPS, LIMIT
from ..planning.benchmarks import fingerprint
from ..planning.catalog import CATALOG
from ..planning.profiles import PROFILES
from ..planning.reference import GAME5_HASH, is_game5
from ..research import COMPLETIONS

RACES = ("Terran", "Protoss", "Zerg")
LOCAL = "local"
LOCAL_EVENTS = {"wcs16": "WCS Global Finals · 2016", LOCAL: "Local replays"}
# Only individual replay digests identify a renamed or dropped file. An
# archive's digest describes the pack, not a particular game in it.
EVENT_BY_ORIGIN = {
    digest: key
    for key, event in EVENTS.items()
    if not event.archive
    for digest in event.files.values()
}
EVENT_BY_ORIGIN[GAME5_HASH] = "wcs16"
REVIEW = {
    (origin, pid): CATALOG[key]
    for key, (origin, pid, _) in PROFILES.items()
    if origin and key in CATALOG
}
REVIEW[GAME5_HASH, 1] = ("ByuN · 2-1-1 vs Dark", "16 Marines + 2 Medivacs", "Timing")
# The brief strategy description uses the same part of every game. The timeline
# also keeps later production and tech, up to 7:30 or the end of the game.
FOCUS = round(300 * FPS)
LABELS = {
    "GHOSTALTERNATE": "Ghost",
    "VIKINGFIGHTER": "Viking",
    "HELLIONTANK": "Hellbat",
    "LURKERMP": "Lurker",
    "LURKERDENMP": "Lurker Den",
    "SWARMHOSTMP": "Swarm Host",
    "OVERLORDTRANSPORT": "Transport Overlord",
    "NYDUSCANAL": "Nydus Worm",
    "TEMPLARARCHIVE": "Templar Archives",
    "WARPGATERESEARCH": "Warp Gate research",
    "BLINKTECH": "Blink",
    "ADEPTPIERCINGATTACK": "Resonating Glaives",
    "PSISTORMTECH": "Psionic Storm",
    "DARKTEMPLARBLINKUPGRADE": "Shadow Stride",
    "VOIDRAYSPEEDUPGRADE": "Flux Vanes",
    "TEMPESTGROUNDATTACKUPGRADE": "Tectonic Destabilizers",
    "ZERGLINGMOVEMENTSPEED": "Metabolic Boost",
    "OVERLORDSPEED": "Pneumatized Carapace",
    "CENTRIFICALHOOKS": "Centrifugal Hooks",
    "EVOLVEGROOVEDSPINES": "Grooved Spines",
    "EVOLVEMUSCULARAUGMENTS": "Muscular Augments",
}


def tournament(key):
    return EVENTS[key].name if key in EVENTS else LOCAL_EVENTS.get(key, "Local replays")


def ordered_events(available):
    """Keep the catalog's newest-first order even when only early rounds are saved."""
    order = (*EVENTS, *LOCAL_EVENTS)
    return [key for key in order if key in available] + sorted(available.difference(order))


def search_terms(query):
    """Allow a pasted matchup line as well as a space-separated list of names."""
    words = query.casefold().split()
    if len(words) > 1:
        words = [word for word in words if word not in {"vs", "vs.", "·"}]
    return tuple(dict.fromkeys(words))


def versus(query):
    """Names immediately around 'vs' are participants, even when a name is a unit term."""
    hit = re.search(r"([^\s·]+)\s+vs\.?\s+([^\s·]+)", query.casefold())
    return hit.groups() if hit else ()


def matches_players(card, names):
    if not names:
        return True
    participants = (card.player, card.opponent, *card.aliases)
    a, b = names
    return any(
        a in left.casefold() and b in right.casefold()
        for i, left in enumerate(participants)
        for j, right in enumerate(participants)
        if i != j
    )


def reviewed_side(build):
    """Only a known cue sequence can stand in for its reviewed participant."""
    if build.plan or build.track or build.source == "Replay":
        return None
    if is_game5(build):
        return GAME5_HASH, 1
    if profile := PROFILES.get(fingerprint(build)):
        return profile[:2]
    return None


def label_for(raw):
    """Keep unknown research readable even when its protocol predates our list."""
    kind = raw.upper()
    if kind in LABELS:
        return LABELS[kind]
    if raw.lower() in COMPLETIONS:
        return COMPLETIONS[raw.lower()]
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", raw).replace("Armors", "Armor")


class Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Step(Record):
    frame: int = Field(ge=1, le=LIMIT)
    name: str
    action: Literal["Build", "Morph", "Upgrade", "Unit", "Overlord", "Relocate", "Attach"]
    # Confirmed completion/landing of a start. A completion by itself is
    # never backdated using a guessed research or production duration.
    ready: int | None = None
    count: int = Field(default=1, ge=1, le=10000)
    supply: float | None = Field(default=None, gt=0, le=200)
    sample: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def evidence(self):
        if (
            (self.supply is None) != (self.sample is None)
            or self.ready is not None
            and self.ready < self.frame
        ):
            raise ValueError("Invalid recorded timing or supply sample.")
        return self


class Card(Record):
    origin: str = Field(pattern=r"^[a-f0-9]{64}$")
    pid: int = Field(ge=1, le=16)
    team: int
    player: str
    opponent: str
    aliases: tuple[str, ...] = ()
    matchup: str = Field(pattern=r"^[TPZ]v[TPZ]$")
    event: str
    map_name: str
    version: str
    played: str
    name: str
    tag: Literal["", "Eco", "Standard", "Harass", "Pressure", "Timing", "Proxy"]
    reviewed: bool
    end: int = Field(ge=0, le=LIMIT)
    frames: int | None = Field(default=None, ge=0)
    army: tuple[tuple[str, int], ...]
    favorite: bool = False

    @property
    def id(self):
        return f"{self.origin}:{self.pid}"

    @property
    def race(self):
        return next(r for r in RACES if r[0] == self.matchup[0])

    @property
    def creator(self):
        return tournament(self.event)

    @property
    def search(self):
        return " ".join(
            (
                self.name,
                self.player,
                self.opponent,
                *self.aliases,
                self.matchup,
                self.tag,
                self.map_name,
                self.version,
                self.creator,
                self.event,
                self.played,
                *(unit for unit, _ in self.army),
            )
        ).casefold()


class Recording(Record):
    card: Card
    steps: tuple[Step, ...]

    def production(self, frame):
        """Cumulative completed products, including units later lost or morphed."""
        return production(self.steps, frame)


def production(steps, frame):
    counts = Counter()
    for step in steps:
        if step.frame > frame:
            break
        if step.action == "Unit":
            counts[step.name] += step.count
    return counts


def title(race, tag, goals):
    """Summarize orders without claiming an attack, hit or retreat."""
    kinds = [g["kind"] for g in goals]
    if not kinds:
        return "No recorded opening"
    count = Counter(kinds)
    if race == "Zerg":
        if "HATCHERY" in kinds and "SPAWNINGPOOL" in kinds:
            start = (
                "Hatch first"
                if kinds.index("HATCHERY") < kinds.index("SPAWNINGPOOL")
                else "Pool first"
            )
        else:
            start = "Pool" if count["SPAWNINGPOOL"] else "Overlord"
        options = {
            "MUTALISK": "Mutalisk",
            "NYDUSNETWORK": "Nydus",
            "RAVAGER": "Ravager",
            "BANELING": "Ling–Bane",
            "ROACH": "Roach",
            "ROACHWARREN": "Roach Warren",
            "BANELINGNEST": "Baneling Nest",
            "LAIR": "Lair",
            "ZERGLINGMOVEMENTSPEED": "Ling speed",
            "ZERGLING": "Zergling",
            "QUEEN": "Queen",
        }
    elif race == "Protoss":
        gates = kinds[: kinds.index("NEXUS")].count("GATEWAY") if "NEXUS" in kinds else -1
        start = {0: "Nexus first", 1: "Gateway expand", 2: "Two-Gate expand"}.get(gates)
        if not start:
            start = f"{count['GATEWAY']} Gate" if count["GATEWAY"] else "Protoss"
        options = {
            "ORACLE": "Oracle",
            "BLINKTECH": "Blink",
            "DARKSHRINE": "Dark Shrine",
            "PHOTONCANNON": "Cannon",
            "ADEPTPIERCINGATTACK": "Glaives",
            "CHARGE": "Charge",
            "IMMORTAL": "Immortal",
            "WARPPRISM": "Warp Prism",
            "STARGATE": "Stargate",
            "ROBOTICSFACILITY": "Robotics",
            "TWILIGHTCOUNCIL": "Twilight",
            "STALKER": "Stalker",
            "ADEPT": "Adept",
            "PYLON": "Pylon",
        }
    else:
        start = "-".join(str(count[k]) for k in ("BARRACKS", "FACTORY", "STARPORT"))
        if not count["BARRACKS"]:
            start = "Depot first" if count["SUPPLYDEPOT"] else "Terran"
        options = {
            "BANSHEE": "Banshee",
            "BATTLECRUISER": "Battlecruiser",
            "STIMPACK": "Stim",
            "LIBERATOR": "Liberator",
            "WIDOWMINE": "Widow Mine",
            "RAVEN": "Raven",
            "SIEGETANK": "Tank",
            "HELLION": "Hellion",
            "CYCLONE": "Cyclone",
            "MEDIVAC": "Medivac",
            "MARAUDER": "Marauder",
            "REAPER": "Reaper",
            "MARINE": "Marine",
        }
    if tag == "Eco":
        start = {
            "Terran": "Fast 3 CC",
            "Protoss": "Fast third Nexus",
            "Zerg": "Fast third Hatchery",
        }[race]
    focus = next((name for k, name in options.items() if count[k]), "")
    return f"{start} · {focus}" if focus else start
