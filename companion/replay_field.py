"""Spatial evidence recorded alongside the two production timelines, in game loops."""

from dataclasses import dataclass
from math import isfinite

from .replay_battles import Loss, battles
from .replay_timeline import BASES, FACILITY_ORDER, FAMILY, UNIT_ORDER


def map_kind(raw, kind):
    """Use the tracker's unit identity without adding temporary workers to production."""
    if raw.endswith("Flying"):
        return None
    if kind in FACILITY_ORDER:
        return kind, "base" if FAMILY.get(kind, kind) in BASES else "structure"
    if kind in UNIT_ORDER:
        return kind, "army"
    if raw == "MULE":
        return raw, "army"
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

    def visible(self, frame):
        return self.frame <= frame and (self.until is None or frame < self.until)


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
    contacts: tuple[Mark, ...] = ()

    def battles(self, end):
        return battles(self.losses, end, contacts=self.contacts)

    @property
    def bounds(self):
        """Fit the entire recording, when terrain is missing."""
        events = self.structures + self.sightings + self.births + self.losses
        if not events:
            return None
        x = [e.x for e in events]
        y = [e.y for e in events]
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

    def __init__(self):
        self.by_index = {}
        self.current = {}
        self.kinds = {}
        self.pending = {}
        self.structures = []
        self.sightings = []
        self.births = []
        self.losses = []
        self.contacts = []

    def forget(self, tag, frame):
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
        elif event.name in ("UnitDoneEvent", "UnitTypeChangeEvent", "UnitOwnerChangeEvent"):
            if event.name == "UnitDoneEvent" and (where := self.pending.pop(tag, None)):
                self.observe(event.frame, tag, unit, where, birth=True)
                return
            old = self.current.get(tag)
            if old and old.role == "army" and self.kinds.get(tag) == (old.name, old.role):
                return  # A mode change doesn't refresh the time of a sighting.
            old = self.forget(tag, event.frame)
            # A type change alone cannot locate a landing.
            where = point(getattr(event, "location", None))
            if not where and old and old.role != "army":
                where = (old.x, old.y)
            self.observe(event.frame, tag, unit, where)

    def loss(self, event, unit, killer):
        if unit.kind in UNIT_ORDER and (xy := point(getattr(event, "location", None))):
            tag = getattr(event, "killing_unit_id", None) if killer else None
            self.losses.append(Loss(event.frame, unit.owner, unit.kind, *xy, tag, killer))

    def finish(self):
        return Battlefield(
            tuple(self.structures),
            tuple(self.sightings),
            tuple(self.losses),
            tuple(self.births),
            tuple(self.contacts),
        )
