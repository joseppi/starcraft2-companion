"""Join orders to physical units, deaths, and base locations in game-loop order."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import dist
from typing import TYPE_CHECKING

from ...opponents.tracker import products
from ...replay_timeline import BASES, UNIT_ORDER, WORKERS, build_timelines
from .evidence import END, FIGHTERS, TRANSPORTS, Composition, Selection

if TYPE_CHECKING:
    from ..attack_orders import Command

Point = tuple[float, float]
ATTACK = {"Attack", "AttackMove"}
UNITS = frozenset(UNIT_ORDER)
INDEX = {name: i for i, name in enumerate(UNIT_ORDER)}
# Include physical objectives that are absent from the unit inventory.
STRUCTURES = {
    "Pylon",
    "Nexus",
    "Hatchery",
    "Lair",
    "Hive",
    "Command Center",
    "Planetary Fortress",
    "Orbital Command",
    "SupplyDepot",
    "SupplyDepotLowered",
    "Bunker",
    "Gateway",
    "Warp Gate",
    "Factory",
    "Barracks",
    "Starport",
    "MissileTurret",
    "SpineCrawler",
    "SporeCrawler",
    "ShieldBattery",
    "PhotonCannon",
    "Cybernetics Core",
    "SensorTower",
    *(
        building + addon
        for building in ("Factory", "Barracks", "Starport")
        for addon in ("Reactor", "TechLab")
    ),
}
OBJECTS = UNITS | STRUCTURES
VISION = {"Overseer", "Observer", "Overlord"}
PRODUCTION = {"Barracks", "Factory", "Starport", "Gateway", "Stargate", "Robotics Facility"}


def composition(units: dict[int, str]) -> Composition:
    return tuple(sorted(Counter(units.values()).items(), key=lambda p: (-p[1], INDEX[p[0]])))


@dataclass(frozen=True, slots=True)
class Loss:
    frame: int
    tag: int
    owner: int
    kind: str
    killer: int | None
    xy: Point

    def involves(self, ids):
        return self.tag in ids or self.killer in ids


@dataclass(slots=True)
class Order:
    command: "Command"
    frame: int
    xy: Point
    progress: float
    ids: dict[int, str]
    pending: dict[int, str]
    ready: int
    alive: dict[str, int]
    target_owner: int | None
    target_kind: str

    @property
    def attack(self):
        return self.command.ability in ATTACK and bool(FIGHTERS.intersection(self.ids.values()))

    @property
    def share(self):
        fighters = sum(kind in FIGHTERS for kind in self.ids.values())
        return fighters / max(1, sum(n for kind, n in self.alive.items() if kind in FIGHTERS))

    def overlap(self, other):
        return len(self.ids.keys() & other.ids.keys()) / max(len(self.ids), len(other.ids))

    def selection(self):
        grouped = defaultdict(list)
        for tag, kind in self.ids.items():
            grouped[kind].append(tag)
        return Selection(
            frame=self.frame,
            index=self.command.index,
            ability=self.command.ability,
            xy=self.xy,
            target=self.command.target or None,
            ready=self.ready,
            members=tuple((kind, tuple(grouped[kind])) for kind, _ in composition(self.ids)),
            pending=composition(self.pending),
        )


@dataclass(slots=True)
class Hall:
    tag: int
    start: int
    xy: Point
    modes: list = field(default_factory=list)
    ready: int | None = None
    gone: int | None = None
    cancelled: bool = False


@dataclass(frozen=True, slots=True)
class Sample:
    frame: int
    workers: int | None
    minerals: int | None
    income: int | None
    army_lost: int | None = None
    assets: int | None = None
    assets_lost: int | None = None


@dataclass(slots=True)
class Side:
    pid: int
    race: str
    home: Point
    away: Point
    end: int
    losses: list[Loss]
    minerals: list[Point]
    orders: list[Order] = field(default_factory=list)
    halls: list[Hall] = field(default_factory=list)
    samples: list[Sample] = field(default_factory=list)
    seen: list[tuple[int, int, Point]] = field(default_factory=list)
    workers: list[int] = field(default_factory=list)
    upgrades: list[tuple[str, int]] = field(default_factory=list)
    production: dict[int, tuple[str, int]] = field(default_factory=dict)
    completed: dict[int, int] = field(default_factory=dict)
    destroyed: dict[int, int] = field(default_factory=dict)
    output: list[int] = field(default_factory=list)
    mules: dict[int, tuple[int, int | None]] = field(default_factory=dict)
    trained: list[int] = field(default_factory=list)
    groups: list[tuple[int, dict[int, str], int]] = field(default_factory=list)
    loads: list[tuple[int, int, dict[int, str], int]] = field(default_factory=list)
    worker_orders: list[Order] = field(default_factory=list)

    def progress(self, xy):
        dx, dy = self.away[0] - self.home[0], self.away[1] - self.home[1]
        return ((xy[0] - self.home[0]) * dx + (xy[1] - self.home[1]) * dy) / (dx * dx + dy * dy)

    def locations(self, frame):
        sites = []
        flying = building = 0
        unknown = False
        for hall in self.halls:
            if frame < hall.start or (hall.gone and frame >= hall.gone):
                continue
            if hall.ready is None or frame < hall.ready:
                building += 1
                continue
            _, lifted, xy = next(item for item in reversed(hall.modes) if item[0] <= frame)
            if lifted:
                flying += 1
            elif not xy or not self.minerals:
                unknown = True
            elif (
                not any(dist(a, xy) < 14 for a in sites)
                and sum(dist(m, xy) <= 12 for m in self.minerals) >= 6
            ):
                sites.append(xy)
        return sites, building, flying, unknown


def point(event):
    loc = getattr(event, "location", None)
    return tuple(loc[:2]) if loc and len(loc) >= 2 else None


class History:
    """Observe the same filtered entities as Units alive, including morph downtime."""

    def __init__(self, sides, commands):
        self.sides = sides
        self.owners = {}
        self.by_index = {}
        self.states = defaultdict(list)
        self.raw = {}
        self.hallucinations = set()
        self.halls = {}
        self.landings = defaultdict(list)
        self.cancels = set()
        for cmd in commands:
            if cmd.ability in {"CancelBuilding", "Cancel", "CancelLast"}:
                self.cancels.update((cmd.frame, tag) for tag in cmd.tags)
            elif (
                cmd.ability in {"LandCommandCenter", "LandOrbitalCommand"}
                and cmd.xy
                and not cmd.queued
            ):
                for tag in cmd.tags:
                    self.landings[tag].append(cmd)

    def landing(self, tag, lifted, landed):
        # A player can order a control group of bases to land. Only infer the
        # destination if exactly one selected base was airborne at that order.
        for cmd in reversed(self.landings[tag]):
            if lifted <= cmd.frame <= landed:
                for other in cmd.tags:
                    hall = self.halls.get(other)
                    if other == tag or not hall or (hall.gone and hall.gone <= cmd.frame):
                        continue
                    if next((lift for f, lift, _ in reversed(hall.modes) if f <= cmd.frame), False):
                        return None
                return cmd.xy
        return None

    def events(self, events):
        for event in events:
            if self.raw.get(getattr(event, "producer_id", None)) == "Sentry":
                # The timeline excludes known hallucinations before calling change().
                # Distinguish those tags from a genuinely incomplete selection.
                self.hallucinations.add(event.unit_id)
            if event.name == "PlayerStatsEvent" and event.pid in self.sides:
                self.sides[event.pid].samples.append(
                    Sample(
                        event.frame,
                        getattr(event, "workers_active_count", None),
                        getattr(event, "minerals_used_current_army", None),
                        getattr(event, "minerals_collection_rate", None),
                        getattr(event, "minerals_lost_army", None),
                        getattr(event, "minerals_used_current", None),
                        getattr(event, "minerals_lost", None),
                    )
                )
            yield event

    def positions(self, event, entities):
        for index, xy in getattr(event, "positions", ()):
            tag = self.by_index.get(index)
            unit = entities.get(tag)
            if unit and unit.ready and unit.kind in UNITS:
                self.sides[unit.owner].seen.append((event.frame, tag, xy))

    def change(self, event, unit):
        tag = event.unit_id
        index = getattr(event, "unit_id_index", tag >> 18)
        frame = event.frame
        side = self.sides[unit.owner]
        states = self.states[tag]
        if event.name == "UnitDiedEvent":
            self.by_index.pop(index, None)
            if tag in side.production:
                side.destroyed[tag] = frame
            if tag in side.mules:
                side.mules[tag] = (side.mules[tag][0], frame)
            if hall := self.halls.get(tag):
                hall.gone = frame
                hall.cancelled = hall.ready is None and (frame, tag) in self.cancels
            killer = getattr(event, "killing_player_id", getattr(event, "killer_pid", None))
            xy = point(event)
            if killer in self.sides and killer != side.pid and xy and states:
                kind = states[-1][1]
                if kind in OBJECTS and (unit.ready or kind in STRUCTURES):
                    side.losses.append(
                        Loss(
                            frame, tag, side.pid, kind, getattr(event, "killing_unit_id", None), xy
                        )
                    )
            states.append((frame, "", None))
            return
        if event.name not in {
            "UnitBornEvent",
            "UnitInitEvent",
            "UnitTypeChangeEvent",
            "UnitDoneEvent",
        }:
            return
        if event.name != "UnitDoneEvent":
            self.raw[tag] = event.unit_type_name
        raw = self.raw.get(tag, "")
        kind = unit.kind or raw
        if not states and kind in PRODUCTION:
            side.production[tag] = (kind, frame)
        if unit.ready and tag in side.production:
            side.completed.setdefault(tag, frame)
        if not states:
            self.owners[tag] = side.pid
            self.by_index[index] = tag
            if raw == "MULE":
                side.mules[tag] = (frame, None)
            if kind in BASES and (xy := point(event)):
                hall = Hall(tag, frame, xy, [(frame, False, xy)])
                self.halls[tag] = hall
                side.halls.append(hall)
        if hall := self.halls.get(tag):
            if unit.ready and hall.ready is None:
                hall.ready = frame
            at, flying, _ = hall.modes[-1]
            lifted = raw.endswith("Flying")
            if flying != lifted:
                xy = self.landing(tag, at, frame) if flying else None
                hall.modes.append((frame, lifted, xy))
        if states and states[-1][1] == kind and (states[-1][2] is not None) == unit.ready:
            return
        states.append((frame, kind, frame if unit.ready else None))
        if frame and unit.ready:
            if kind in WORKERS:
                side.workers.append(frame)
            elif kind in FIGHTERS:
                side.trained.append(frame)

    def loss(self, event, unit, killer):
        # change also sees structures that have no timeline icon, such as a Pylon.
        pass

    def at(self, tag, frame):
        for at, kind, ready in reversed(self.states.get(tag, ())):
            if at <= frame:
                return kind, ready
        return "", None

    def selection(self, pid, frame, tags):
        ids = {}
        pending = {}
        ready = 0
        for tag in tags:
            if tag in self.hallucinations:
                continue
            if self.owners.get(tag) != pid:
                # Missing or foreign tags cannot be unambiguously assigned.
                return None
            kind, when = self.at(tag, frame)
            if not kind:
                return None
            if kind not in UNITS:
                continue  # Eggs, cocoons, production buildings and transient summons.
            if when is None:
                pending[tag] = kind
            else:
                ids[tag] = kind
                ready = max(ready, when)
        return (ids, pending, ready) if ids else None


def read_sides(game, origin, perspectives, stream):
    """Call only after both starting economies have been verified."""
    players = list(perspectives.values())
    if not all(p.base for p in players) or players[0].base == players[1].base:
        return ()
    commands = stream.commands
    if not any(c.ability in ATTACK and c.xy and not c.queued for c in commands):
        return ()
    end = min(game.frames, END)
    minerals = []
    for event in game.tracker_events:
        if event.frame:
            break
        if (
            event.name == "UnitBornEvent"
            and "MineralField" in event.unit_type_name
            and (xy := point(event))
        ):
            minerals.append(xy)
    losses = []
    sides = {
        p.player.pid: Side(
            p.player.pid, p.player.play_race, p.base, players[1 - i].base, end, losses, minerals
        )
        for i, p in enumerate(players)
    }
    history = History(sides, commands)
    tracks = build_timelines(
        history.events(game.tracker_events), origin=origin, players=sides, end=end, recorder=history
    )
    timelines = {t.pid: t for t in tracks}
    for track in tracks:
        sides[track.pid].upgrades = [(u.kind, u.frame) for u in track.upgrades]
    # Count completed army products, excluding repeated sieges, lifts and cancelled morphs.
    for frame, pid, _, _ in products(game, end):
        if pid in sides:
            sides[pid].output.append(frame)
    for cmd in commands:
        if cmd.queued or not cmd.tags or not cmd.xy or cmd.frame > end or cmd.frame < 1:
            continue
        selected = history.selection(cmd.pid, cmd.frame, cmd.tags)
        if not selected:
            continue
        ids, pending, ready = selected
        # A player can send the workers separately before joining the army.
        # Save that evidence without turning a worker move into an army order.
        workers_only = all(kind in WORKERS for kind in ids.values())
        if workers_only and len(ids) < 4:
            continue
        s = sides[cmd.pid]
        alive = {u.kind: u.count for u in timelines[cmd.pid].at(cmd.frame).units if u.count}
        if any(n > alive.get(k, 0) for k, n in Counter(ids.values()).items()):
            continue
        orders = s.worker_orders if workers_only else s.orders
        orders.append(
            Order(
                cmd,
                cmd.frame,
                cmd.xy,
                s.progress(cmd.xy),
                ids,
                pending,
                ready,
                alive,
                history.owners.get(cmd.target),
                history.at(cmd.target, cmd.frame)[0],
            )
        )
    # Inspect joint selections only for sides with an actual transport unload.
    carriers = {
        tag
        for s in sides.values()
        for r in s.orders
        if r.command.ability.startswith("Unload")
        for tag, kind in r.ids.items()
        if kind in TRANSPORTS
    }
    if carriers:
        for pid, frame, target, tags in stream.targets:
            if target not in carriers or frame > end or history.owners.get(target) != pid:
                continue
            selected = history.selection(pid, frame, tags)
            if (
                selected
                and len(selected[0]) == len(tags)
                and FIGHTERS.issuperset(selected[0].values())
            ):
                sides[pid].loads.append((frame, target, selected[0], selected[2]))
        for pid, frame, tags in stream.groups:
            if not carriers.intersection(tags) or frame > end:
                continue
            selected = history.selection(pid, frame, tags)
            if (
                selected
                and len(selected[0]) == len(tags)
                and FIGHTERS.intersection(selected[0].values())
            ):
                sides[pid].groups.append((frame, selected[0], selected[2]))
    return tuple(sides.values())
