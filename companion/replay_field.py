"""Spatial evidence recorded alongside the two production timelines, in game loops."""

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING

from .opponents.rules import ADDONS, EVEN, FLYERS
from .planning.extract import BUILDINGS
from .replay_battles import Loss, battles
from .replay_timeline import BASES, FACILITY_ORDER, FAMILY, UNIT_ORDER

if TYPE_CHECKING:
    from .replay_positions import RecordedArmy
    from .replay_stats import Economy, ResearchSpan

# The production comparison intentionally counts a smaller set. Map-only objects
# must never affect its inventory, losses, or archived timeline format.
STRUCTURES = {
    **BUILDINGS,
    **{name.replace(" ", ""): name for name in FACILITY_ORDER},
    **{
        name.replace(" ", ""): name
        for name in (
            "Pylon",
            "Assimilator",
            "Forge",
            "Photon Cannon",
            "Shield Battery",
            "Extractor",
            "Evolution Chamber",
            "Spine Crawler",
            "Spore Crawler",
            "Creep Tumor",
            "Tech Lab",
            "Reactor",
        )
    },
    **{
        producer + addon.replace(" ", ""): producer + " " + addon
        for producer in ("Barracks", "Factory", "Starport")
        for addon in ("Tech Lab", "Reactor")
    },
    "SupplyDepotLowered": "Supply Depot",
    "CreepTumorQueen": "Creep Tumor",
    "CreepTumorBurrowed": "Creep Tumor",
    "LurkerDenMP": "Lurker Den",
    "TemplarArchive": "Templar Archives",
    "NydusCanal": "Nydus Worm",
    "AutoTurret": "Auto-Turret",
    "OracleStasisTrap": "Stasis Ward",
}
SUMMONS = {
    "MULE": "MULE",
    "LocustMP": "Locust",
    "LocustMPFlying": "Locust",
    "Broodling": "Broodling",
    "BroodlingEscort": "Broodling",
    "Interceptor": "Interceptor",
    "InfestorTerran": "Infested Terran",
}
MOVING = {name + "FLYING" for name in FLYERS} | {"SPORECRAWLERUPROOTED", "SPINECRAWLERUPROOTED"}
EVEN_FOOTPRINT = (
    EVEN | ADDONS | {"TECHLAB", "REACTOR", "SUPPLYDEPOTLOWERED", "GREATERSPIRE", "AUTOTURRET"}
)
EVEN_STRUCTURES = {name for raw, name in STRUCTURES.items() if raw.upper() in EVEN_FOOTPRINT}


def map_kind(raw, kind):
    """Resolve the tracker form without inventing a site for a building in transit."""
    if raw.upper() in MOVING:
        return None
    name = STRUCTURES.get(raw.removeprefix("Rich").removesuffix("Rich"))
    if name:
        return name, "base" if FAMILY.get(name, name) in BASES else "structure"
    if kind in UNIT_ORDER:
        return kind, "army"
    if raw.startswith("Changeling"):
        return "Changeling", "army"
    if raw in SUMMONS:
        return SUMMONS[raw], "army"
    return None


@dataclass(slots=True)
class Mark:
    frame: int
    owner: int
    name: str
    x: float
    y: float
    role: str
    ready: bool = True
    # Closed by the recorder when a tag dies, changes form or gets a newer fix.
    until: int | None = None
    tag: int | None = None
    estimated: bool = False
    repair_order: bool = False
    sampled: bool = False

    def visible(self, frame):
        return self.frame <= frame and (self.until is None or frame < self.until)


@dataclass(slots=True)
class Relocation:
    """A confirmed return to the ground, pending a location from the recording."""

    tag: int
    owner: int
    name: str
    role: str
    lifted: int
    frame: int
    until: int | None = None
    upgrade: tuple[int, str] | None = None


@dataclass(frozen=True, slots=True)
class Scene:
    structures: tuple[Mark, ...]
    sightings: tuple[Mark, ...]
    births: tuple[Mark, ...] = ()


@dataclass(frozen=True, slots=True)
class Battlefield:
    structures: tuple[Mark, ...]
    sightings: tuple[Mark, ...]
    losses: tuple[Loss, ...]
    births: tuple[Mark, ...] = ()
    relocations: tuple[Relocation, ...] = ()
    contacts: tuple[Mark, ...] = ()
    casualties: tuple[tuple[int, int, str], ...] = ()
    supply_caps: tuple[tuple[int, int, int], ...] = ()
    economy: tuple[tuple[int, int, "Economy"], ...] = ()
    research: tuple["ResearchSpan", ...] = ()
    recorded: "RecordedArmy | None" = None

    def battles(self, end):
        bases = tuple(s for s in self.structures if s.role == "base")
        return battles(self.losses, end, contacts=self.contacts, bases=bases)

    @property
    def bounds(self):
        """Fit the entire recording, including recovered landings, when terrain is missing."""
        events = self.structures + self.sightings + self.births + self.losses
        x = [e.x for e in events]
        y = [e.y for e in events]
        if self.recorded is not None and self.recorded.bounds:
            left, bottom, right, top = self.recorded.bounds
            x.extend((left, right))
            y.extend((bottom, top))
        if not x:
            return None
        return min(x) - 12, min(y) - 12, max(x) + 12, max(y) + 12

    def at(self, frame):
        """Seeking in either direction uses only observations up to the requested loop."""
        return Scene(
            tuple(site for site in self.structures if site.visible(frame)),
            tuple(m for m in self.sightings if m.visible(frame)),
            tuple(m for m in self.births if m.visible(frame)),
        )


def point(value):
    if not isinstance(value, (tuple, list)) or len(value) < 2:
        return None
    x, y = value[:2]
    if all(type(n) in (float, int) and 0 <= n <= 1024 and isfinite(n) for n in (x, y)):
        return x, y
    return None


class FieldRecorder:
    """Only accepted timeline entities can contribute markers or enemy losses."""

    def __init__(self, *, samples=None):
        self.samples = samples
        self.by_index = {}
        self.current = {}
        self.kinds = {}
        self.pending = {}
        self.moving = {}
        self.unlocated = {}
        self.relocations = []
        self.structures = []
        self.sightings = []
        self.births = []
        self.losses = []
        self.contacts = []
        self.casualties = []
        self.supply_caps = []
        self.economy = []

    def forget(self, tag, frame):
        if gap := self.unlocated.pop(tag, None):
            gap.until = frame
        old = self.current.pop(tag, None)
        if old is not None:
            old.until = frame
        return old

    def observe(self, frame, tag, unit, where, *, birth=False):
        if not where or tag not in self.kinds:
            return
        name, role = self.kinds[tag]
        events = self.structures
        if role == "army":
            if not unit.ready:
                self.pending[tag] = where
                return
            events = self.births if birth else self.sightings
        elif name not in EVEN_STRUCTURES and all(type(v) is int for v in where):
            # Foundations and later tracker sightings use the same integer cells.
            # Only grounded buildings with odd footprints sit on half tiles.
            where = point((where[0] + 0.5, where[1] + 0.5))
            if where is None:
                return
        self.forget(tag, frame)
        marker = Mark(frame, unit.owner, name, *where, role, unit.ready, tag=tag)
        self.current[tag] = marker
        events.append(marker)
        return marker

    def positions(self, event, entities):
        # The engine-free reader provides raw indices, not sc2reader unit objects.
        for sample in getattr(event, "positions", ()) or ():
            if not isinstance(sample, (tuple, list)) or len(sample) != 2:
                continue
            index, raw = sample
            if type(index) is not int:
                continue
            tag = self.by_index.get(index)
            if (unit := entities.get(tag)) is not None:
                marker = self.observe(event.frame, tag, unit, point(raw))
                # UnitPositionsEvent samples units that dealt or took damage. Births,
                # mode changes and estimated movement are not evidence of combat.
                if marker is not None and marker.name in UNIT_ORDER:
                    self.contacts.append(marker)

    def change(self, event, unit):
        if self.samples is not None:
            self.samples.change(event, unit)
        tag = event.unit_id
        index = getattr(event, "unit_id_index", tag >> 18)
        if event.name in ("UnitBornEvent", "UnitInitEvent", "UnitTypeChangeEvent"):
            if kind := map_kind(event.unit_type_name, unit.kind):
                self.kinds[tag] = kind
            else:
                self.kinds.pop(tag, None)
        if event.name in ("UnitBornEvent", "UnitInitEvent"):
            self.by_index[index] = tag
            where = point(getattr(event, "location", None))
            self.observe(event.frame, tag, unit, where, birth=True)
        elif event.name == "UnitDiedEvent":
            if self.by_index.get(index) == tag:
                del self.by_index[index]
            self.forget(tag, event.frame)
            self.kinds.pop(tag, None)
            self.pending.pop(tag, None)
            self.moving.pop(tag, None)
        elif event.name in ("UnitDoneEvent", "UnitTypeChangeEvent", "UnitOwnerChangeEvent"):
            if event.name == "UnitDoneEvent" and (where := self.pending.pop(tag, None)):
                self.observe(event.frame, tag, unit, where, birth=True)
                return
            old = self.current.get(tag)
            if old and old.role == "army" and self.kinds.get(tag) == (old.name, old.role):
                return  # A mode change doesn't refresh the time of a sighting.
            where = point(getattr(event, "location", None))
            gap = self.unlocated.get(tag)
            if (
                gap is not None
                and gap.owner == unit.owner
                and gap.name == "Command Center"
                and gap.upgrade is None
                and event.name == "UnitTypeChangeEvent"
                and event.unit_type_name in ("OrbitalCommand", "PlanetaryFortress")
                and not where
            ):
                # Keep the original flight for command lookup. Only its grounded form changed.
                gap.upgrade = (event.frame, self.kinds[tag][0])
                return
            old = self.forget(tag, event.frame)
            # A type change alone cannot locate a landing or a re-rooted crawler.
            if not where and old and old.role != "army":
                where = (old.x, old.y)
            if event.name == "UnitTypeChangeEvent":
                raw = event.unit_type_name.upper()
                if raw in MOVING:
                    self.moving[tag] = event.frame
                elif tag in self.moving and tag in self.kinds:
                    lifted = self.moving.pop(tag)
                    if not where:
                        gap = Relocation(tag, unit.owner, *self.kinds[tag], lifted, event.frame)
                        self.relocations.append(gap)
                        self.unlocated[tag] = gap
            self.observe(event.frame, tag, unit, where)

    def stats(self, event, players):
        if event.pid in players:
            from .replay_stats import Economy

            raw_cap = getattr(event, "food_made", None)
            cap = int(raw_cap) if isinstance(raw_cap, (int, float)) and 0 < raw_cap <= 200 else None
            if cap is not None:
                self.supply_caps.append((event.frame, event.pid, cap))
            self.economy.append(
                (
                    event.frame,
                    event.pid,
                    Economy(
                        minerals=max(0, int(getattr(event, "minerals_current", 0) or 0)),
                        gas=max(0, int(getattr(event, "vespene_current", 0) or 0)),
                        min_rate=max(0, int(getattr(event, "minerals_collection_rate", 0) or 0)),
                        gas_rate=max(0, int(getattr(event, "vespene_collection_rate", 0) or 0)),
                        min_lost=max(0, int(getattr(event, "minerals_lost", 0) or 0)),
                        gas_lost=max(0, int(getattr(event, "vespene_lost", 0) or 0)),
                        food_made=cap,
                    ),
                )
            )

    def loss(self, event, unit, killer):
        if unit.kind in UNIT_ORDER:
            self.casualties.append((event.frame, unit.owner, unit.kind))
            if xy := point(getattr(event, "location", None)):
                tag = getattr(event, "killing_unit_id", None) if killer else None
                self.losses.append(Loss(event.frame, unit.owner, unit.kind, *xy, tag, killer))

    def finish(self):
        return Battlefield(
            tuple(self.structures),
            tuple(self.sightings),
            tuple(self.losses),
            tuple(self.births),
            tuple(self.relocations),
            tuple(self.contacts),
            tuple(self.casualties),
            tuple(self.supply_caps),
            tuple(self.economy),
            recorded=self.samples.finish() if self.samples is not None else None,
        )
