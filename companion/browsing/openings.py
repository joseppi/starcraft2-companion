"""Read-only, player-perspective cards and their observed opening events."""

import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from ..discovery import EVENTS
from ..opponents.tracker import LIMIT
from ..planning.benchmarks import fingerprint, observed
from ..planning.catalog import CATALOG
from ..planning.profiles import PROFILES
from ..planning.readiness import PRODUCTION_LIMIT
from ..planning.reference import GAME5_HASH, is_game5
from ..research import RESEARCH_NAMES, replay_label
from .engagements.evidence import FINAL_WINDOW, HORIZON, Engagement, TerranProduction
from .intent import assess, reactive_all_in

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
FOCUS = PRODUCTION_LIMIT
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


def verified_side(build):
    """Identify a Build Card by its current recorded or reviewed cue sequence."""
    if track := observed(build):
        return build.origin, track.pid
    return reviewed_side(build)


def label_for(raw):
    return LABELS.get(raw.upper()) or replay_label(raw)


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


class Estimate(Record):
    frame: int = Field(ge=1, le=LIMIT)
    counts: tuple[tuple[str, PositiveInt], ...] = Field(min_length=1, max_length=4)
    order_frame: int | None = Field(default=None, ge=1, le=LIMIT)

    @model_validator(mode="after")
    def order_after_completion(self):
        if self.order_frame is not None and self.order_frame < self.frame:
            raise ValueError("The group cannot receive an order before it is ready.")
        return self


class ResearchOrder(Record):
    """A direct research order backed by the same player's later completion."""

    name: str
    frame: PositiveInt
    ready: PositiveInt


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
    estimate: Estimate | None = None
    engagement: Engagement | None = None
    # Legacy saves have no order evidence. An empty tuple means the replay was checked.
    research: tuple[ResearchOrder, ...] | None = None
    renamed: bool = False
    favorite: bool = False
    practice_match: bool = False

    @model_validator(mode="after")
    def check_evidence(self):
        if self.engagement and (not self.frames or self.engagement.order.frame > self.frames):
            raise ValueError("The opening order must fall within the recorded replay.")
        seen = set()
        for order in self.research or ():
            if (
                order.name not in RESEARCH_NAMES
                or order.name in seen
                or order.frame > self.end
                or not order.frame < order.ready <= (self.frames or self.end)
            ):
                raise ValueError("Invalid opening research order.")
            seen.add(order.name)
        return self

    @property
    def needs_order_check(self):
        """Old summaries do not retain all transport orders or late combat events."""
        if not self.frames:
            return False
        if not self.engagement or self.engagement.role == "Harass":
            return self.frames <= HORIZON + FINAL_WINDOW
        # A split opener needs two ships and at least one passenger in each,
        # and must be smaller than the selected army.
        return self.engagement.order.total > 4

    def with_terran_production(self, steps):
        """Use the same verified construction starts on import and on cached recordings."""
        e = self.engagement
        v = e and e.investment
        if self.race != "Terran" or not v or not v.third or v.third.abandoned or v.terran:
            return self
        third = v.third.frame
        if third > min(self.end, e.first):
            return self
        # Ignore relocations, add-ons and starts that never completed. If the
        # Starport is missing, we cannot establish the order of the two decisions.
        kinds = ("Barracks", "Factory", "Starport")
        builds = [s for s in steps if s.action == "Build" and s.ready and s.name in kinds]
        if len({s.name for s in builds}) < len(kinds) or any(s.frame == third for s in builds):
            return self
        production = TerranProduction(
            counts=tuple(
                sum(s.count for s in builds if s.name == k and s.frame < third) for k in kinds
            ),
            first_starport=min(s.frame for s in builds if s.name == "Starport"),
        )
        updated = v.model_copy(update={"terran": production})
        return self.model_copy(update={"engagement": e.model_copy(update={"investment": updated})})

    @property
    def interrupted(self):
        return self.engagement is not None and self.engagement.role == "Interrupted"

    @property
    def replay_only(self):
        return self.interrupted or (
            self.engagement is not None and reactive_all_in(self.engagement)
        )

    @property
    def defending(self):
        return self.engagement is not None and self.engagement.role == "Defense"

    @property
    def opener(self):
        if not self.engagement:
            return ""
        early = self.engagement.opener
        return early.role if early else "No opener"

    @property
    def badge(self):
        # A legacy practice record without replay length or an order still
        # has its original curated label. A replay uses one inferred plan.
        if not self.engagement and self.frames is None:
            return self.tag
        return assess(self).style

    @property
    def id(self):
        return f"{self.origin}:{self.pid}"

    @property
    def race(self):
        return next(r for r in RACES if r[0] == self.matchup[0])

    @property
    def practice_available(self):
        return self.race == "Terran" and not self.practice_match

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
                self.badge,
                "Proxy" if self.tag == "Proxy" else "",
                self.map_name,
                self.version,
                self.creator,
                self.event,
                self.played,
                *(self.engagement.terms if self.engagement else ()),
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
