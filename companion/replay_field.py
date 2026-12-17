"""Spatial evidence recorded alongside the two production timelines, in game loops."""

from bisect import bisect_right
from dataclasses import dataclass
from math import isfinite
from operator import attrgetter

from .replay_timeline import BASES, FACILITY_ORDER, FAMILY, LOSS_WINDOW, UNIT_ORDER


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

    def visible(self, frame):
        return self.frame <= frame and (self.until is None or frame < self.until)


@dataclass(frozen=True, slots=True)
class Scene:
    structures: tuple[Mark, ...]
    sightings: tuple[Mark, ...]
    losses: tuple[Mark, ...]


def recent(events, frame):
    key = attrgetter("frame")
    start = bisect_right(events, frame - LOSS_WINDOW, key=key)
    return events[start : bisect_right(events, frame, lo=start, key=key)]


@dataclass(frozen=True, slots=True)
class Battlefield:
    structures: tuple[Mark, ...]
    sightings: tuple[Mark, ...]
    losses: tuple[Mark, ...]
    bounds: tuple[float, float, float, float] | None

    def at(self, frame):
        """Seeking in either direction uses only observations up to the requested loop."""
        return Scene(
            tuple(site for site in self.structures if site.visible(frame)),
            tuple(m for m in recent(self.sightings, frame) if m.visible(frame)),
            recent(self.losses, frame),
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
        self.flying = set()
        self.structures = []
        self.sightings = []
        self.losses = []

    def forget(self, tag, frame):
        old = self.current.pop(tag, None)
        if old is not None:
            old.until = frame
        return old

    def observe(self, frame, tag, unit, where):
        if not where or tag in self.flying:
            return
        if unit.kind in FACILITY_ORDER:
            role = "base" if FAMILY.get(unit.kind, unit.kind) in BASES else "structure"
            events = self.structures
        elif unit.ready and unit.kind in UNIT_ORDER:
            role = "army"
            events = self.sightings
        else:
            return
        self.forget(tag, frame)
        marker = Mark(frame, unit.owner, unit.kind, *where, role, unit.ready)
        self.current[tag] = marker
        events.append(marker)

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
                self.observe(event.frame, tag, unit, point(raw))

    def change(self, event, unit):
        tag = event.unit_id
        index = getattr(event, "unit_id_index", tag >> 18)
        if event.name in ("UnitBornEvent", "UnitInitEvent"):
            self.by_index[index] = tag
            if event.unit_type_name.endswith("Flying"):
                self.flying.add(tag)
            if unit.kind in FACILITY_ORDER:
                self.observe(event.frame, tag, unit, point(getattr(event, "location", None)))
        elif event.name == "UnitDiedEvent":
            if self.by_index.get(index) == tag:
                del self.by_index[index]
            self.forget(tag, event.frame)
            self.flying.discard(tag)
        elif event.name in ("UnitDoneEvent", "UnitTypeChangeEvent", "UnitOwnerChangeEvent"):
            old = self.forget(tag, event.frame)
            if event.name == "UnitTypeChangeEvent":
                if event.unit_type_name.endswith("Flying"):
                    self.flying.add(tag)
                else:
                    self.flying.discard(tag)
            # A type change alone does not tell us where a flying building landed.
            if old and old.role != "army" and unit.kind in FACILITY_ORDER:
                self.observe(event.frame, tag, unit, (old.x, old.y))

    def loss(self, event, unit):
        if unit.kind in UNIT_ORDER and (xy := point(getattr(event, "location", None))):
            self.losses.append(Mark(event.frame, unit.owner, unit.kind, *xy, "loss"))

    def finish(self):
        # A fixed schematic for missing terrain. Never reframe in response to a seek.
        events = self.structures + self.sightings + self.losses
        bounds = None
        if events:
            x = [e.x for e in events]
            y = [e.y for e in events]
            bounds = min(x) - 12, min(y) - 12, max(x) + 12, max(y) + 12
        return Battlefield(
            tuple(self.structures), tuple(self.sightings), tuple(self.losses), bounds
        )
