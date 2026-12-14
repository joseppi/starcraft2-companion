"""Editable plan inputs. Times are outputs, never a property of a priority."""

from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

HORIZON = 420
LOOPS = 22.4
MAIN = "home"
CC = "Command Center"
PRODUCERS = ("Barracks", "Factory", "Starport")
MOVES = ("Swap", "Lift & land")
ADDONS = ("Tech Lab", "Reactor")
TRAIN = {
    CC: ("SCV",),
    "Barracks": ("Marine", "Reaper", "Marauder", "Ghost"),
    "Factory": ("Hellion", "Siege Tank", "Widow Mine", "Cyclone", "Thor"),
    "Starport": ("Medivac", "Viking", "Liberator", "Banshee", "Raven", "Battlecruiser"),
}


@dataclass(frozen=True)
class Cost:
    minerals: int
    gas: int
    loops: int
    supply: int = 0
    tech: str = ""
    lab: bool = False

    @property
    def duration(self):
        return self.loops / LOOPS


# Game-loop durations, Faster. Game 5 predates the faster Stimpack upgrade.
# Other balance-sensitive values live here, separate from the event engine.
STRUCTURES = {
    "Supply Depot": Cost(100, 0, 480),
    "Barracks": Cost(150, 0, 1040, tech="Supply Depot"),
    "Refinery": Cost(75, 0, 480),
    CC: Cost(400, 0, 1600),
    "Factory": Cost(150, 100, 960, tech="Barracks"),
    "Starport": Cost(150, 100, 800, tech="Factory"),
    "Engineering Bay": Cost(125, 0, 560),
    "Bunker": Cost(100, 0, 640, tech="Barracks"),
    "Missile Turret": Cost(100, 0, 400, tech="Engineering Bay"),
    "Armory": Cost(150, 100, 1040, tech="Factory"),
    "Ghost Academy": Cost(150, 50, 640, tech="Barracks"),
    "Fusion Core": Cost(150, 150, 1040, tech="Starport"),
    "Sensor Tower": Cost(125, 100, 400, tech="Engineering Bay"),
}

UNITS = {
    "SCV": Cost(50, 0, 272, 1),
    "Marine": Cost(50, 0, 400, 1),
    "Reaper": Cost(50, 50, 720, 1),
    "Marauder": Cost(100, 25, 480, 2, lab=True),
    "Ghost": Cost(200, 100, 640, 2, "Ghost Academy", True),
    "Hellion": Cost(100, 0, 480, 2),
    "Siege Tank": Cost(150, 125, 720, 3, lab=True),
    "Widow Mine": Cost(75, 25, 640, 2),
    "Cyclone": Cost(150, 100, 720, 3, lab=True),
    "Thor": Cost(300, 200, 960, 6, "Armory", True),
    "Medivac": Cost(100, 100, 672, 2),
    "Viking": Cost(150, 75, 672, 2),
    "Liberator": Cost(150, 150, 960, 3),
    "Banshee": Cost(150, 100, 960, 3, lab=True),
    "Raven": Cost(100, 200, 960, 2, lab=True),
    "Battlecruiser": Cost(400, 300, 1440, 6, "Fusion Core", True),
}

# Facility (a Tech Lab is implied for production buildings) and upgrade requirements.
RESEARCH = {
    "Stimpack": ("Barracks", Cost(100, 100, 2720)),
    "Combat Shield": ("Barracks", Cost(100, 100, 1760)),
    "Concussive Shells": ("Barracks", Cost(50, 50, 960)),
    "Infantry Weapons Level 1": ("Engineering Bay", Cost(100, 100, 2560)),
    "Infantry Armor Level 1": ("Engineering Bay", Cost(100, 100, 2560)),
    "Cloaking Field": ("Starport", Cost(100, 100, 1760)),
    "Interference Matrix": ("Starport", Cost(50, 50, 1280)),
    "Yamato Cannon": ("Fusion Core", Cost(150, 150, 1600)),
    "Infernal Pre-Igniter": ("Factory", Cost(100, 100, 1760)),
    "Drilling Claws": ("Factory", Cost(75, 75, 1760, tech="Armory")),
}

ACTIONS = {
    **STRUCTURES,
    "Orbital Command": Cost(150, 0, 560, tech="Barracks"),
    "Reactor": Cost(50, 50, 800),
    "Tech Lab": Cost(50, 25, 400),
    "Swap": Cost(0, 0, 128),
    "Lift & land": Cost(0, 0, 160),
    **{k: cost for k, (_, cost) in RESEARCH.items()},
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Order(Input):
    unit: str
    # A queue entry may be gated on a specific add-on, move or other milestone.
    after: str = ""


class Queue(Input):
    orders: list[Order] = Field(default_factory=list, max_length=100)
    repeat: bool = False
    paused: bool = False

    def next_order(self, index):
        if self.paused or not self.orders:
            return None
        if index < len(self.orders):
            return self.orders[index]
        return self.orders[-1] if self.repeat else None

    def enqueue(self, unit):
        self.orders.insert(len(self.orders) - int(self.repeat), Order(unit=unit))

    def loop(self, index):
        if self.repeat and index == len(self.orders) - 1:
            self.repeat = False
        else:
            self.orders.append(self.orders.pop(index))
            self.repeat = True

    def remove(self, index):
        self.orders.pop(index)
        if index == len(self.orders):
            self.repeat = False

    def move(self, index, destination):
        self.orders.insert(destination, self.orders.pop(index))
        # A loop is always the last entry. Moving it earlier makes it finite.
        if self.repeat and (index == len(self.orders) - 1 or destination == len(self.orders) - 1):
            self.repeat = False


class Step(Input):
    uid: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=64)
    kind: str
    owner: str = ""
    target: str = ""

    @model_validator(mode="after")
    def known(self):
        if self.kind not in ACTIONS or self.uid == MAIN:
            raise ValueError("Invalid planner action")
        return self


class Plan(Input):
    version: Literal["byun-3.7.1-v1"] = "byun-3.7.1-v1"
    steps: list[Step] = Field(default_factory=list, max_length=120)
    queues: dict[str, Queue] = Field(default_factory=dict)
    scans: list[float] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def check(self):
        types = self.types()
        if len(types) != len(self.steps) + 1:
            raise ValueError("Building identifiers must be unique")
        for uid, queue in self.queues.items():
            allowed = TRAIN.get(types.get(uid), ())
            if not allowed or any(o.unit not in allowed for o in queue.orders):
                raise ValueError("Invalid production queue")
            if queue.repeat and not queue.orders:
                raise ValueError("Repeat requires a last unit")
        if any(not 0 <= t < HORIZON for t in self.scans):
            raise ValueError("Scan outside the simulation")
        return self

    def types(self):
        return {MAIN: CC, **{s.uid: s.kind for s in self.steps}}

    def names(self):
        names = {}
        counts = {}
        for uid, kind in self.types().items():
            counts[kind] = counts.get(kind, 0) + 1
            names[uid] = (
                f"{kind} #{counts[kind]}" if kind in TRAIN or kind == "Engineering Bay" else kind
            )
        return names

    def describe(self, step, names=None):
        names = names or self.names()
        if step.kind == "Swap":
            return f"{names.get(step.owner, '?')} ↔ {names.get(step.target, '?')}"
        if step.owner:
            return f"{names.get(step.owner, '?')} · {step.kind}"
        return names[step.uid]

    def insert(self, index, step):
        self.steps.insert(index, step)
        if step.kind in TRAIN:
            default = {CC: "SCV", "Barracks": "Marine"}.get(step.kind)
            self.queues[step.uid] = (
                Queue(orders=[Order(unit=default)], repeat=True) if default else Queue()
            )

    def remove(self, uid):
        self.steps = [s for s in self.steps if s.uid != uid]
        self.queues.pop(uid, None)
        for queue in self.queues.values():
            for o in queue.orders:
                if o.after == uid:
                    o.after = ""

    def move(self, uid, index):
        i = next(i for i, s in enumerate(self.steps) if s.uid == uid)
        self.steps.insert(index, self.steps.pop(i))

    def owners(self, kind):
        if kind in STRUCTURES:
            return []
        wanted = (
            (CC,)
            if kind == "Orbital Command"
            else (RESEARCH[kind][0],)
            if kind in RESEARCH
            else PRODUCERS
        )
        return [uid for uid, value in self.types().items() if value in wanted]
