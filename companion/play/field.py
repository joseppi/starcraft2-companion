"""A read-only spectator projection for Companion's own two-bot matches.

Each relay contributes its own side only. No raw response, SC2 socket, game
command or reference to the other player crosses this boundary.
"""

from collections import Counter
from dataclasses import dataclass
from math import isfinite
from threading import Lock

from s2clientprotocol import data_pb2, raw_pb2

from companion.browsing.openings import label_for
from companion.opponents.tracker import ARMY, FPS

FORMS = {
    "SIEGETANKSIEGED": "SiegeTank",
    "THORAP": "Thor",
    "LIBERATORAG": "Liberator",
    "VIKINGASSAULT": "VikingFighter",
    "OBSERVERSIEGEMODE": "Observer",
    "OVERSEERSIEGEMODE": "Overseer",
    "WARPPRISMPHASING": "WarpPrism",
    "SUPPLYDEPOTLOWERED": "SupplyDepot",
    "BARRACKSFLYING": "Barracks",
    "FACTORYFLYING": "Factory",
    "STARPORTFLYING": "Starport",
    "COMMANDCENTERFLYING": "CommandCenter",
    "ORBITALCOMMANDFLYING": "OrbitalCommand",
    "GHOSTALTERNATE": "Ghost",
}
WORKERS = {"SCV", "PROBE", "DRONE", "MULE"}
TOWNS = {
    "COMMANDCENTER",
    "ORBITALCOMMAND",
    "PLANETARYFORTRESS",
    "NEXUS",
    "HATCHERY",
    "LAIR",
    "HIVE",
}
PRODUCTION = {
    "BARRACKS",
    "FACTORY",
    "STARPORT",
    "GATEWAY",
    "WARPGATE",
    "ROBOTICSFACILITY",
    "STARGATE",
}
SKIP = {
    "LARVA",
    "EGG",
    "CREEPTUMOR",
    "CREEPTUMORQUEEN",
    "CREEPTUMORBURROWED",
    "KD8CHARGE",
    "INTERCEPTOR",
    "BROODLING",
    "PARASITICBOMBDUMMY",
    "POINTDEFENSEDRONE",
}


@dataclass(frozen=True, slots=True)
class Marker:
    tag: int
    name: str
    role: str
    x: float
    y: float
    radius: float
    health: float
    progress: float
    flying: bool


@dataclass(frozen=True, slots=True)
class Side:
    loop: int
    minerals: int
    gas: int
    supply: int
    cap: int
    workers: int
    army_supply: int
    units: tuple[Marker, ...]
    army: tuple[tuple[str, int], ...]
    buildings: tuple[tuple[str, int], ...]
    deaths: tuple[Marker, ...]


def kinds(data):
    result = {}
    for unit in data.units:
        raw = unit.name
        if not raw or raw.upper() in SKIP:
            continue
        name = FORMS.get(raw.upper(), raw.removesuffix("Burrowed"))
        kind = name.upper()
        if kind in WORKERS:
            role = "worker"
        elif kind in TOWNS:
            role = "base"
        elif kind in PRODUCTION:
            role = "production"
        elif kind in ARMY or kind == "HELLIONTANK":
            role = "army"
        elif data_pb2.Structure in unit.attributes:
            role = "structure"
        elif kind == "OVERLORD":
            role = "scout"
        else:
            continue
        result[unit.unit_id] = (label_for(name), role)
    return result


class Perspective:
    """One writer per side. Retain the latest positions and only confirmed deaths."""

    def __init__(self, owner):
        self.owner = owner
        self.names = {}
        self.last = None
        self.dead = set()
        self.flashes = {}
        self.order = {}

    def roster(self, counts):
        # Raw units can arrive in a different order each frame. Keep the
        # first-seen order through casualties, retraining and supply swings.
        return tuple(sorted(counts.items(), key=lambda item: self.order[item[0]]))

    def sample(self, obs):
        tick = obs.game_loop
        info = obs.player_common
        if not self.names or tick == 0xFFFFFFFF or info.player_id != self.owner:
            return None
        self.dead.update(obs.raw_data.event.dead_units)
        if self.last and tick < self.last.loop + 3:
            return None
        army, buildings = Counter(), Counter()
        spots = {}
        aboard = {}
        for u in obs.raw_data.units:
            if (
                u.owner != self.owner
                or u.alliance != raw_pb2.Self
                or u.display_type != raw_pb2.Visible
                or u.is_hallucination
                or not u.tag
                or not isfinite(u.pos.x)
                or not isfinite(u.pos.y)
            ):
                continue
            if u.unit_type not in self.names:
                continue
            name, role = self.names[u.unit_type]
            maximum = u.health_max + u.shield_max
            hp = (u.health + u.shield) / maximum if maximum else 1.0
            spots[u.tag] = Marker(
                u.tag,
                name,
                role,
                u.pos.x,
                u.pos.y,
                min(5, max(0.25, u.radius)),
                min(1.0, max(0.0, hp)),
                min(1.0, max(0.0, u.build_progress)),
                u.is_flying,
            )
            if u.build_progress >= 1:
                self.order.setdefault(name, (role != "base", len(self.order)))
                if role == "army":
                    army[name] += 1
                elif role in {"base", "production"}:
                    buildings[name] += 1
            for passenger in u.passengers:
                if passenger.unit_type in self.names:
                    aboard[passenger.tag] = self.names[passenger.unit_type]
        for tag, (name, role) in aboard.items():
            if role == "army" and tag not in spots:
                self.order.setdefault(name, (True, len(self.order)))
                army[name] += 1
        if self.last:
            for marker in self.last.units:
                if marker.tag in self.dead and marker.tag not in spots:
                    self.flashes[marker.tag] = tick, marker
        self.dead.clear()
        self.flashes = {k: v for k, v in self.flashes.items() if tick - v[0] < FPS * 1.4}
        self.last = Side(
            tick,
            info.minerals,
            info.vespene,
            info.food_used,
            info.food_cap,
            info.food_workers,
            info.food_army,
            tuple(spots.values()),
            self.roster(army),
            self.roster(buildings),
            tuple(marker for _, marker in self.flashes.values()),
        )
        return self.last


class Feed:
    """A two-slot mailbox. A slow or hidden window never queues old frames."""

    def __init__(self):
        self._lock = Lock()
        self._sides = [None, None]
        self.bounds = None
        self.pid = None  # The left participant's owned SC2 window, for activation only.

    def publish(self, slot, sample):
        with self._lock:
            self._sides[slot] = sample

    def snapshot(self):
        with self._lock:
            return tuple(self._sides)
