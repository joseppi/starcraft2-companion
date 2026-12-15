"""Turn observations into small, own-player-only values. Never expose a raw response."""

from dataclasses import dataclass, replace

from s2clientprotocol import raw_pb2 as raw
from s2clientprotocol import sc2api_pb2 as sc

from companion.planning.spec import LOOPS

ALIASES = {
    "SupplyDepot": "Supply Depot",
    "SupplyDepotLowered": "Supply Depot",
    "Barracks": "Barracks",
    "BarracksFlying": "Barracks",
    "Refinery": "Refinery",
    "RefineryRich": "Refinery",
}


@dataclass(frozen=True)
class Event:
    loop: int
    name: str
    number: int
    state: str


@dataclass(frozen=True)
class Sample:
    loop: int
    minerals: int
    gas: int
    used: int
    cap: int
    workers: int
    events: tuple[Event, ...]
    result: str = ""

    @property
    def seconds(self):
        return self.loop / LOOPS


def unit_names(game):
    units = game.request("data", unit_type_id=True).units
    result = {u.unit_id: ALIASES[u.name] for u in units if u.name in ALIASES}
    if set(result.values()) != set(ALIASES.values()):
        raise RuntimeError("SC2 did not provide the required Terran unit IDs.")
    return result


class Tracker:
    """One per attempt. A command and an actual construction start are different."""

    def __init__(self, player, names):
        self.player = player
        self.names = names
        self.seen = {}
        self.counts = {}
        self.last = None

    def read(self, response):
        result = next(
            (
                sc.Result.Name(p.result)
                for p in response.player_result
                if p.player_id == self.player
            ),
            "",
        )
        obs = response.observation
        pc = obs.player_common
        if result and (not obs.HasField("player_common") or obs.game_loop == 0xFFFFFFFF):
            return replace(self.last, events=(), result=result) if self.last else None
        if pc.player_id != self.player or not obs.HasField("raw_data"):
            raise ValueError("SC2 did not return this participant's observation.")
        if self.last and obs.game_loop < self.last.loop:
            raise ValueError("Game time rewound. Start a fresh attempt.")
        events = []
        for u in obs.raw_data.units:
            if (
                u.owner != self.player
                or u.alliance != raw.Self
                or u.display_type != raw.Visible
                or not u.tag
            ):
                continue
            name = self.names.get(u.unit_type)
            if not name or not u.HasField("build_progress"):
                continue
            complete = u.build_progress >= 1
            if u.tag not in self.seen:
                number = self.counts.get(name, 0) + 1
                self.counts[name] = number
                self.seen[u.tag] = (name, number, complete)
                events.append(
                    Event(
                        obs.game_loop,
                        name,
                        number,
                        "present" if complete else "started",
                    )
                )
            else:
                key, number, done = self.seen[u.tag]
                if not done and complete:
                    events.append(Event(obs.game_loop, key, number, "complete"))
                    self.seen[u.tag] = (key, number, True)
        for tag in obs.raw_data.event.dead_units:
            if tag in self.seen:
                name, number, done = self.seen.pop(tag)
                events.append(Event(obs.game_loop, name, number, "lost" if done else "interrupted"))
        self.last = Sample(
            obs.game_loop,
            pc.minerals,
            pc.vespene,
            pc.food_used,
            pc.food_cap,
            pc.food_workers,
            tuple(events),
            result,
        )
        return self.last
