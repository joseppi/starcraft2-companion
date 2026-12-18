"""Replay comparison for two verified player slots. All times are integer game loops."""

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from operator import attrgetter

from pydantic import TypeAdapter

from .model import Producer
from .opponents.tracker import LIMIT
from .planning.extract import TROOPS
from .planning.producers import extract_producers
from .planning.spec import LOOPS
from .research import completion_name, is_research

LOSS_WINDOW = round(10 * LOOPS)
WORKERS = {"SCV", "Probe", "Drone"}

# The replay overview follows production and expansion, independently of opening cues.
BASES = {"Command Center", "Nexus", "Hatchery"}
# Stable display order across seeks, even if a type disappears and is rebuilt.
# fmt: off
FACILITY_ORDER = (
    "Command Center", "Orbital Command", "Planetary Fortress", "Barracks", "Factory", "Starport",
    "Nexus", "Gateway", "Warp Gate", "Cybernetics Core", "Twilight Council", "Robotics Facility",
    "Robotics Bay", "Stargate", "Fleet Beacon", "Templar Archives", "Dark Shrine",
    "Hatchery", "Lair", "Hive", "Spawning Pool", "Baneling Nest", "Roach Warren", "Hydralisk Den",
    "Lurker Den", "Infestation Pit", "Ultralisk Cavern", "Spire", "Greater Spire", "Nydus Network",
)
# Preserve the original building identity through an upgrade, including for replacement.
FAMILY = {
    "Orbital Command": "Command Center", "Planetary Fortress": "Command Center",
    "Lair": "Hatchery", "Hive": "Hatchery", "Greater Spire": "Spire", "Warp Gate": "Gateway",
}
FACILITIES = frozenset(FACILITY_ORDER).difference(FAMILY)
# Protocol names include foundations that are intentionally absent from the UI.
DRONE_BUILDS = {
    "Hatchery", "SpawningPool", "BanelingNest", "RoachWarren", "HydraliskDen", "LurkerDenMP",
    "InfestationPit", "UltraliskCavern", "Spire", "NydusNetwork", "Extractor", "ExtractorRich",
    "RichExtractor", "SporeCrawler", "SpineCrawler", "EvolutionChamber",
}
UNIT_ORDER = (
    "SCV", "Reaper", "Marine", "Marauder", "Ghost", "Hellion", "Hellbat", "Siege Tank",
    "Widow Mine", "Cyclone", "Thor", "Medivac", "Viking", "Liberator", "Banshee", "Raven",
    "Battlecruiser",
    "Probe", "Zealot", "Stalker", "Adept", "Sentry", "High Templar", "Dark Templar",
    "Archon", "Immortal", "Colossus", "Disruptor", "Observer", "Warp Prism", "Phoenix",
    "Oracle", "Void Ray", "Tempest", "Carrier", "Mothership", "Mothership Core",
    "Drone", "Zergling", "Baneling", "Queen", "Roach", "Ravager",
    "Hydralisk", "Lurker", "Infestor", "Swarm Host", "Ultralisk", "Mutalisk",
    "Corruptor", "Viper", "Brood Lord", "Overlord", "Overseer", "Transport Overlord",
)
# fmt: on
# Workers and ordinary Overlords have positions, but do not form army groups.
ARMY = frozenset(UNIT_ORDER) - WORKERS - {"Overlord"}

# Ignore temporary summons, cocoons and spell effects. Mode changes keep one physical tag.
NAMES = {
    **{n.replace(" ", ""): n for n in FACILITY_ORDER + UNIT_ORDER},
    **{k: v for k, v in TROOPS.items() if v in UNIT_ORDER},
    "SiegeTankSieged": "Siege Tank",
    "LiberatorAG": "Liberator",
    "VikingAssault": "Viking",
    "ThorAP": "Thor",
    "WarpPrismPhasing": "Warp Prism",
    "ObserverSiegeMode": "Observer",
    "TemplarArchive": "Templar Archives",
    "OverseerSiegeMode": "Overseer",
    "OverlordTransport": "Transport Overlord",
    "LurkerMP": "Lurker",
    "LurkerDenMP": "Lurker Den",
    "SwarmHostMP": "Swarm Host",
    "SwarmHostBurrowedMP": "Swarm Host",
}


@dataclass(frozen=True, slots=True)
class Count:
    kind: str
    count: int
    lost: int


@dataclass(frozen=True, slots=True)
class Snapshot:
    frame: int
    units: tuple[Count, ...]
    facilities: tuple[Count, ...]


@dataclass(frozen=True, slots=True)
class Start:
    frame: int
    ready: int


@dataclass(frozen=True, slots=True)
class Marker:
    kind: str
    total: int
    starts: tuple[Start, ...]

    @property
    def frame(self):
        return self.starts[-1].frame


@dataclass(frozen=True, slots=True)
class Upgrade:
    """Research has a confirmed completion loop but no foundation or building count."""

    kind: str
    frame: int


@dataclass(frozen=True, slots=True)
class PlayerTimeline:
    origin: str
    pid: int
    end: int
    history: tuple[Snapshot, ...]
    losses: tuple[int, ...]
    buildings: tuple[Marker, ...]
    workers: tuple[int, ...] = ()
    producers: tuple[Producer, ...] = ()
    upgrades: tuple[Upgrade, ...] = ()

    @property
    def id(self):
        return f"{self.origin}:{self.pid}"

    def to_dict(self):
        """Return JSON-native data, including creator links when the tracker has them."""
        return _TIMELINE.dump_python(self, mode="json")

    @classmethod
    def from_dict(cls, data):
        """Restore without replay I/O. Reject broken ordering before any binary searches."""
        track = _TIMELINE.validate_python(data)
        if not track.history or track.history[0].frame != 0:
            raise ValueError("Missing initial replay state")
        previous = -1
        for state in track.history:
            if not previous < state.frame <= track.end:
                raise ValueError("Invalid snapshot order")
            previous = state.frame
            for row, order in ((state.units, UNIT_ORDER), (state.facilities, FACILITY_ORDER)):
                if len({item.kind for item in row}) != len(row) or any(
                    item.kind not in order or item.count < 0 or item.lost < 0 for item in row
                ):
                    raise ValueError("Invalid replay count")
        for frames in (track.workers, track.losses):
            if frames and (
                frames[0] < 0 or frames[-1] > track.end or list(frames) != sorted(frames)
            ):
                raise ValueError("Invalid replay event order")
        previous = 0
        for marker in track.buildings:
            if (
                len(marker.starts) != 1
                or not previous <= marker.frame <= marker.starts[0].ready <= track.end
                or marker.total < 1
                or marker.kind not in FACILITIES
            ):
                raise ValueError("Invalid replay construction")
            previous = marker.frame
        previous = 1
        seen = set()
        for upgrade in track.upgrades:
            if (
                not previous <= upgrade.frame <= track.end
                or not is_research(upgrade.kind)
                or upgrade.kind.casefold() in seen
            ):
                raise ValueError("Invalid replay upgrade")
            seen.add(upgrade.kind.casefold())
            previous = upgrade.frame
        return track

    def at(self, frame):
        """Return the last change at or before the cursor, independent of seek direction."""
        if not 0 <= frame <= self.end:
            raise ValueError("Cursor outside replay")
        return self.history[bisect_right(self.history, frame, key=attrgetter("frame")) - 1]

    def markers(self, first, last, *, width, spacing=52, group_bases=False):
        """Only repeated buildings can cluster. Keep every research level separate."""
        if not 0 <= first <= last <= self.end or width <= 0 or spacing <= 0:
            raise ValueError("Invalid timeline view")
        if first or last != self.end:
            visible = (m for m in (*self.buildings, *self.upgrades) if first <= m.frame <= last)
            return tuple(sorted(visible, key=attrgetter("frame")))
        groups = []
        previous = {}
        for marker in self.buildings:
            kind = marker.kind
            i = previous.get(kind)
            if i is not None and (group_bases or kind not in BASES):
                old = groups[i]
                if (marker.frame - old.starts[0].frame) * width < spacing * self.end:
                    groups[i] = Marker(kind, marker.total, old.starts + marker.starts)
                    continue
            previous[kind] = len(groups)
            groups.append(marker)
        return tuple(sorted((*groups, *self.upgrades), key=attrgetter("frame")))


_TIMELINE = TypeAdapter(PlayerTimeline)


@dataclass(slots=True)
class _Change:
    stock: Counter = field(default_factory=Counter)
    recent: Counter = field(default_factory=Counter)
    destroyed: Counter = field(default_factory=Counter)
    replaced: Counter = field(default_factory=Counter)


class _Player:
    def __init__(self):
        self.changes = defaultdict(_Change)
        self.starts = []
        self.upgrades = []
        self.losses = []
        self.workers = []
        self.opening = []

    def producers(self, pid):
        if not any(kind == "Command Center" and start == 0 for start, _, kind in self.starts):
            return ()
        rows = extract_producers(self.opening, pid, LIMIT)
        # A partial assignment could make one building appear idle. Let the
        # opening view use its reviewed or grouped fallback for the whole side.
        return tuple(rows) if all(row.complete_history for row in rows) else ()

    def lost(self, frame, kind):
        if kind in FACILITIES or kind in FAMILY:
            self.changes[frame].destroyed[FAMILY.get(kind, kind)] += 1
        else:
            self.losses.append(frame)
            self.changes[frame].recent[kind] += 1
            self.changes[frame + LOSS_WINDOW].recent[kind] -= 1

    def markers(self):
        # Completion order need not match start order. Starting bases contribute
        # to numbering without adding a fake construction event at 0:00.
        totals = Counter()
        for start, ready, kind in sorted(self.starts):
            totals[kind] += 1
            if start:
                yield Marker(kind, totals[kind], (Start(start, ready),))

    def snapshots(self, end):
        stock, recent, missing = Counter(), Counter(), Counter()
        self.changes[0]
        kinds = {k for c in self.changes.values() for k in (*c.stock, *c.destroyed)}
        units = [k for k in UNIT_ORDER if k in kinds]
        facilities = [k for k in FACILITY_ORDER if k in kinds]
        visible = {}
        for frame, change in sorted(self.changes.items()):
            if frame > end:
                break
            stock.update(change.stock)
            recent.update(change.recent)
            # A landing or upgrade cannot pay down a loss. Resolve simultaneous
            # losses and genuine completions together, regardless of tag order.
            missing.update(change.destroyed)
            missing -= change.replaced
            # Share unchanged immutable counts between successive cursor states.
            for kind in (*change.stock, *change.recent, *change.destroyed, *change.replaced):
                losses = missing if kind in FACILITIES else recent
                n = max(0, stock[kind])
                if n or losses[kind]:
                    visible[kind] = Count(kind, n, losses[kind])
                else:
                    visible.pop(kind, None)
            yield Snapshot(
                frame,
                tuple(visible[k] for k in units if k in visible),
                tuple(visible[k] for k in facilities if k in visible),
            )


@dataclass(slots=True)
class _Entity:
    owner: int
    start: int
    kind: str
    ready: bool
    reserves_drone: bool = False


def _kind(raw):
    name = raw.removesuffix("Flying").removesuffix("Burrowed")
    return NAMES.get(name, "")


def build_timelines(events, *, origin, players, end, recorder=None):
    """Build both sides in one pass over an already verified 1v1 replay.

    Pass the digest and slots from the paired index. This function consumes
    tracker events only and never performs a second catalog eligibility check.
    """
    slots = tuple(players)
    if len(slots) != 2 or slots[0] == slots[1] or end < 0:
        raise ValueError("Expected two replay participants and a valid duration")
    sides = {pid: _Player() for pid in slots}
    upgrades = set()
    entities = {}
    seen = set()
    sentries = set()
    previous = 0
    for e in events:
        frame = e.frame
        if frame > end:
            break
        if frame < previous:
            raise ValueError("Tracker events must be in game-loop order")
        previous = frame
        # Research belongs to a player, so these events have no unit tag.
        if e.name == "UpgradeCompleteEvent":
            if kind := completion_name(e, sides, upgrades):
                sides[e.pid].upgrades.append(Upgrade(kind, frame))
            continue
        if recorder is not None and e.name == "PlayerStatsEvent":
            recorder.stats(e, sides)
            continue
        if recorder is not None and e.name == "UnitPositionsEvent":
            recorder.positions(e, entities)
            continue
        tag = getattr(e, "unit_id", None)
        if tag is None:
            continue
        if e.name in ("UnitBornEvent", "UnitInitEvent"):
            # Credit upkeep to the owner even under temporary enemy control.
            pid = getattr(e, "upkeep_pid", e.control_pid)
            if pid not in sides or tag in seen:
                continue
            seen.add(tag)
            if getattr(e, "producer_id", None) in sentries:
                continue  # Hallucinations with a known Sentry creator.
            name = _kind(e.unit_type_name)
            if name == "Sentry":
                sentries.add(tag)
            unit = _Entity(pid, frame, name, False)
            entities[tag] = unit
        elif (unit := entities.get(tag)) is None:
            continue
        elif e.name == "UnitDoneEvent" and unit.ready:
            continue  # A duplicate completion cannot change the producer's ready time.

        side = sides[unit.owner]
        name = unit.kind
        if frame <= LIMIT:
            side.opening.append(e)
        if e.name == "UnitInitEvent":
            # The Drone tag may survive until the foundation completes. Reserve
            # it only during construction, including for hidden structures.
            unit.reserves_drone = e.unit_type_name in DRONE_BUILDS
            if unit.reserves_drone:
                side.changes[frame].stock["Drone"] -= 1
        elif e.name in ("UnitBornEvent", "UnitDoneEvent"):
            unit.ready = True
            if unit.reserves_drone:
                side.changes[frame].stock["Drone"] += 1
            if name in WORKERS:
                side.workers.append(frame)
            if name in FACILITIES:
                side.starts.append((unit.start, frame, name))
                side.changes[frame].replaced[name] += 1
            if name:
                side.changes[frame].stock[name] += 1
        elif e.name == "UnitTypeChangeEvent":
            current = _kind(e.unit_type_name)
            if unit.ready and current != name:
                if name:
                    side.changes[frame].stock[name] -= 1
                if current:
                    side.changes[frame].stock[current] += 1
            unit.kind = current
        elif e.name == "UnitDiedEvent":
            del entities[tag]
            if recorder is not None:
                recorder.change(e, unit)
            if not unit.ready:
                if unit.reserves_drone:
                    side.changes[frame].stock["Drone"] += 1
                continue
            if not name:
                continue
            side.changes[frame].stock[name] -= 1
            killer = getattr(e, "killing_player_id", getattr(e, "killer_pid", None))
            if killer in sides and killer != unit.owner:
                side.lost(frame, name)
                if recorder is not None:
                    source = getattr(e, "killing_unit_id", None)
                    actor = entities.get(source) if type(source) is int and source > 0 else None
                    known = actor and actor.ready and actor.owner == killer
                    recorder.loss(e, unit, actor.kind if known else "")
            continue
        if recorder is not None:
            recorder.change(e, unit)

    return tuple(
        PlayerTimeline(
            origin,
            pid,
            end,
            tuple(s.snapshots(end)),
            tuple(s.losses),
            tuple(s.markers()),
            tuple(s.workers),
            s.producers(pid),
            tuple(s.upgrades),
        )
        for pid, s in sides.items()
    )
