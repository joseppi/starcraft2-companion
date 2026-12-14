"""Faster-speed discrete-event forecast. Review can pin the unchanged prefix of an edit."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field, replace
from heapq import heappop, heappush
from math import ceil, inf

from .spec import (
    ACTIONS,
    ADDONS,
    CC,
    HORIZON,
    LOOPS,
    MAIN,
    MOVES,
    PRODUCERS,
    RESEARCH,
    STRUCTURES,
    TRAIN,
    UNITS,
    Plan,
    Step,
)

END = round(HORIZON * LOOPS)
MULE_LIFE = 1510
MULE_YIELD = 225
ENERGY_PERIOD = 50 / 0.7875
EPSILON = 1e-7


def mineral_income(workers):
    """Eight patches, five close. Diminishing returns for third workers."""
    return (
        (
            46 * min(workers, 10)
            + 32 * min(max(workers - 10, 0), 9)
            + 10 * min(max(workers - 19, 0), 5)
        )
        * 1.4
        / 60
    )


def split(count, bases):
    if not bases:
        return ()
    q, r = divmod(count, bases)
    return tuple(q + (i < r) for i in range(bases))


@dataclass(frozen=True)
class Snapshot:
    at: float
    minerals: float
    gas: float
    income: float
    gas_income: float
    patches: tuple[int, ...]
    refineries: tuple[int, ...]
    building: int
    travelling: int
    mules: int
    scans: int
    used: int
    cap: int
    produced: dict[str, int]
    training: dict[str, int]
    spent: tuple[int, int]
    lost: dict[str, int]
    unfinished: tuple[str, ...]


@dataclass(frozen=True)
class Start:
    uid: str
    kind: str
    at: float
    end: float
    owner: str
    before: tuple[float, float]
    supply: int
    waited: float
    reason: str


@dataclass
class Forecast:
    samples: list[Snapshot] = field(default_factory=list)
    actions: dict[str, Start] = field(default_factory=dict)
    units: list[Start] = field(default_factory=list)
    blocked: dict[str, str] = field(default_factory=dict)
    idle: dict[str, str] = field(default_factory=dict)
    supply_blocks: float = 0
    mule_calls: list[float] = field(default_factory=list)
    scan_calls: list[float] = field(default_factory=list)

    def at(self, t):
        t = max(0, min(t, HORIZON))
        # A game-loop boundary such as 2688 / 22.4 can land one ULP
        # after an exact slider second. Include its purchases and completions.
        s = self.samples[bisect_right(self.samples, t + 1e-9, key=lambda v: v.at) - 1]
        dt = max(0, t - s.at)
        return replace(s, at=t, minerals=s.minerals + s.income * dt, gas=s.gas + s.gas_income * dt)


@dataclass
class Facility:
    kind: str
    addon: str = ""
    research: str = ""
    moving: bool = False
    work: int = 0
    issued: int = 0
    orbital: bool = False
    energy: float = 0
    ready_at: int = 0

    @property
    def slots(self):
        return 2 if self.addon == "Reactor" else 1


@dataclass(frozen=True)
class Decision:
    """Optional independent replay validation input. Ordered purchases, no building times."""

    kind: str
    owner: str = ""
    step: Step | None = None
    available: int = 0


@dataclass(frozen=True)
class Recorded:
    decisions: list[Decision]
    calls: list[tuple[int, str]]
    losses: list[tuple[int, str]]


class Simulation:
    def __init__(self, plan: Plan, recorded: Recorded | None = None, *, earliest=None):
        self.plan = plan
        self.recorded = recorded
        self.earliest = earliest or {}
        self.forecast = Forecast()
        self.frame = 0
        self.events = []
        self.sequence = 0
        self.next_frame = END
        self.minerals = 50.0
        self.gas = 0.0
        self.spent = [0, 0]
        self.used = 12
        self.cap = 15
        self.produced = Counter(SCV=12)
        self.training = Counter()
        self.lost = Counter()
        self.started = Counter({CC: 1})
        self.done = Counter({CC: 1})
        self.finished = {MAIN}
        self.sites = {MAIN: Facility(CC)}
        self.names = plan.names()
        self.order = [s.uid for s in plan.steps if s.kind in PRODUCERS]
        self.index = 0
        self.wait_since = 0
        self.placement_ready = 0
        self.wait_reason = ""
        self.travel = 12
        self.builders = 0
        self.mules = 0
        self.scans = 0
        self.call_requests = []
        self.scan_times = sorted(round(t * LOOPS) for t in plan.scans)
        self.pending = (
            recorded.decisions if recorded else [Decision(s.kind, s.owner, s) for s in plan.steps]
        )
        self.active_gas = 0
        self.schedule(92, "arrive", 12)
        for t in self.scan_times:
            self.schedule(t, "wake")
        if recorded:
            for t, kind in recorded.calls:
                self.schedule(t, "request", kind)
            for t, kind in recorded.losses:
                self.schedule(t, "loss", kind)

    def schedule(self, frame, event, *args):
        self.sequence += 1
        heappush(self.events, (frame, self.sequence, event, args))

    def workers(self):
        return self.produced["SCV"] - self.builders - self.travel - self.lost["SCV"]

    def rates(self):
        bases = self.done[CC]
        refs = self.done["Refinery"]
        available = self.workers()
        gas = min(3 * self.active_gas, max(0, available - 1))
        self.patches = split(available - gas, bases)
        self.refineries = split(gas, self.active_gas) + (0,) * (refs - self.active_gas)
        # Smooth discrete deliveries. Allow for worker pathing and the cost of
        # maintaining two or more mineral lines below perfect saturation.
        efficiency = 0.97 if bases == 1 else 0.95
        self.income = (
            sum(map(mineral_income, self.patches)) * efficiency
            + self.mules * MULE_YIELD * LOOPS / MULE_LIFE
        )
        self.gas_income = gas * 0.9

    def snapshot(self):
        return Snapshot(
            self.frame / LOOPS,
            self.minerals,
            self.gas,
            self.income,
            self.gas_income,
            self.patches,
            self.refineries,
            self.builders,
            self.travel,
            self.mules,
            self.scans,
            self.used,
            self.cap,
            dict(self.produced),
            dict(+self.training),
            tuple(self.spent),
            dict(self.lost),
            tuple(s.kind for s in self.forecast.actions.values() if s.end > self.frame / LOOPS),
        )

    def transit(self, n, seconds):
        count = min(n, max(self.workers() - 1, 0))
        if count:
            self.travel += count
            self.schedule(self.frame + round(LOOPS * seconds), "arrive", count)

    def finish(self, event, args):
        if event == "arrive":
            self.travel -= args[0]
        elif event == "gas":
            self.active_gas += 1
        elif event == "expire":
            self.mules -= 1
        elif event == "request":
            self.call_requests.append(args[0])
        elif event == "loss":
            kind = args[0]
            if self.produced[kind] > self.lost[kind]:
                self.used -= UNITS[kind].supply
                self.lost[kind] += 1
        elif event == "trained":
            uid, kind = args
            self.sites[uid].work -= 1
            self.produced[kind] += 1
            self.training[kind] -= 1
            if kind == "SCV":
                self.transit(1, 2.4)
        elif event == "done":
            step = args[0]
            kind = step.kind
            self.done[kind] += 1
            self.finished.add(step.uid)
            if kind in STRUCTURES:
                self.builders -= 1
                self.transit(1, 1.8)
                self.sites[step.uid] = Facility(kind)
                if kind == CC:
                    self.cap = min(200, self.cap + 15)
                    self.transit(min(8, self.workers() // self.done[CC]), 6)
                if kind == "Supply Depot":
                    self.cap = min(200, self.cap + 8)
                if kind == "Refinery":
                    self.transit(3, 3.5)
                    self.schedule(self.frame + round(LOOPS * 3.5), "gas")
            else:
                site = self.sites[step.owner]
                if kind in RESEARCH:
                    site.research = ""
                    return
                site.moving = False
                if kind == "Orbital Command":
                    site.orbital = True
                    site.energy = 50
                elif kind in ADDONS:
                    site.addon = kind
                elif kind == "Swap":
                    other = self.sites[step.target]
                    other.moving = False
                    site.addon, other.addon = other.addon, site.addon
                elif kind == "Lift & land":
                    site.addon = ""

    def cast(self):
        orbitals = [s for s in self.sites.values() if s.orbital]
        if not orbitals:
            return
        if self.recorded is not None:
            while self.call_requests:
                caster = max(orbitals, key=lambda s: s.energy)
                if caster.energy < 50 - EPSILON:
                    self.energy_wake(caster)
                    break
                self.ability(caster, self.call_requests.pop(0))
            return
        while self.scan_times and self.scan_times[0] <= self.frame:
            caster = max(orbitals, key=lambda s: s.energy)
            if caster.energy < 50 - EPSILON:
                self.energy_wake(caster)
                return
            self.scan_times.pop(0)
            self.ability(caster, "Scan")
        for caster in orbitals:
            if caster.energy >= 50 - EPSILON:
                # Reserve one cast per upcoming scan until this base can regenerate it.
                if self.scan_times:
                    # Preserve the minimum energy needed for the planned scans.
                    due = [t for t in self.scan_times if t - self.frame < ENERGY_PERIOD * LOOPS]
                    if any(
                        sum(
                            int((s.energy + (t - self.frame) * 0.7875 / LOOPS + EPSILON) / 50)
                            for s in orbitals
                        )
                        <= n
                        for n, t in enumerate(due, 1)
                    ):
                        continue
                self.ability(caster, "MULE")
            self.energy_wake(caster)

    def energy_wake(self, caster):
        self.next_frame = min(
            self.next_frame,
            self.frame + max(1, ceil((50 - caster.energy) * LOOPS / 0.7875 - EPSILON)),
        )

    def ability(self, caster, kind):
        caster.energy -= 50
        if kind == "Scan":
            self.scans += 1
            self.forecast.scan_calls.append(self.frame / LOOPS)
        else:
            self.mules += 1
            self.forecast.mule_calls.append(self.frame / LOOPS)
            self.schedule(self.frame + MULE_LIFE, "expire")

    def prerequisite(self, kind):
        cost = ACTIONS[kind]
        if cost.tech and not self.done[cost.tech]:
            return f"Needs {cost.tech}"
        if kind == CC and self.started[CC] >= 3:
            return "Three-base limit"
        if kind == "Refinery" and self.started[kind] >= 2 * self.done[CC]:
            return "Needs another base for gas"
        if kind in RESEARCH and self.started[kind]:
            return "Already researched"
        if kind in STRUCTURES and self.workers() <= 0:
            return "Waiting for a builder"
        return ""

    def ready(self, step):
        kind = step.kind
        issue = self.prerequisite(kind)
        if issue or kind in STRUCTURES:
            return issue
        site = self.sites.get(step.owner)
        if not site:
            return "Needs " + self.names.get(step.owner, "a producer")
        if site.moving:
            return "Waiting for " + self.names[step.owner]
        if kind in RESEARCH:
            required = RESEARCH[kind][0]
            if site.kind != required:
                return "Needs " + required
            if required in PRODUCERS and site.addon != "Tech Lab":
                return "Needs " + required + " Tech Lab"
            return "Research slot busy" if site.research else ""
        if kind == "Orbital Command":
            if site.kind != CC or site.orbital:
                return "Needs an unupgraded Command Center"
            return "Finishing SCV" if site.work else ""
        if site.kind not in PRODUCERS:
            return "Select a production building"
        if kind in ADDONS and site.addon:
            return "Move the existing add-on first"
        if kind == "Swap":
            dest = self.sites.get(step.target)
            if not dest or dest.kind not in PRODUCERS or step.target == step.owner:
                return "Needs a different swap target"
            if dest.work or dest.moving or dest.research:
                return "Waiting for swap target"
            if not site.addon and not dest.addon:
                return "No add-on to transfer"
        if site.work or site.research:
            return "Producer busy"
        return ""

    def trainee(self, uid):
        q = self.plan.queues.get(uid)
        site = self.sites[uid]
        order = q.next_order(site.issued) if q else None
        if not order:
            return None, "Paused" if q and q.paused else "Queue empty"
        if order.after and order.after not in self.finished:
            return None, "Waiting for " + self.names.get(order.after, "a removed action")
        issue = self.unit_issue(uid, order.unit)
        return (None, issue) if issue else (order.unit, "")

    def unit_issue(self, uid, kind):
        site = self.sites.get(uid)
        cost = UNITS[kind]
        if not site or kind not in TRAIN.get(site.kind, ()):
            return "Waiting for producer"
        if site.moving or site.work >= site.slots:
            return "Producer busy"
        if cost.lab and site.addon != "Tech Lab":
            return "Needs Tech Lab"
        if cost.tech and not self.done[cost.tech]:
            return "Needs " + cost.tech
        if self.used + cost.supply > self.cap:
            return "Supply blocked"
        return ""

    def funding(self, cost, hold_m=0, hold_g=0):
        m = cost.minerals + hold_m - self.minerals
        g = cost.gas + hold_g - self.gas
        dm = (m / self.income if self.income else inf) if m > EPSILON else 0
        dg = (g / self.gas_income if self.gas_income else inf) if g > EPSILON else 0
        wait = max(dm, dg)
        if wait == 0:
            return ""
        if wait != inf:
            self.next_frame = min(
                self.next_frame, self.frame + max(1, ceil(wait * LOOPS - EPSILON))
            )
        return "Gas" if dg > dm else "Minerals"

    def purchase(self, kind, owner, step=None):
        cost = ACTIONS[kind] if step else UNITS[kind]
        end = self.frame + cost.loops
        start = Start(
            step.uid if step else "",
            kind,
            self.frame / LOOPS,
            end / LOOPS,
            owner,
            (self.minerals, self.gas),
            self.used,
            (self.frame - self.wait_since) / LOOPS if step else 0,
            self.wait_reason if step else "",
        )
        self.spent[0] += cost.minerals
        self.spent[1] += cost.gas
        self.minerals = max(0, self.minerals - cost.minerals)
        self.gas = max(0, self.gas - cost.gas)
        if step:
            self.forecast.actions[step.uid] = start
            self.started[kind] += 1
            if kind in STRUCTURES:
                self.builders += 1
                self.rates()
            elif kind in RESEARCH:
                self.sites[owner].research = kind
            else:
                self.sites[owner].moving = True
                if kind == "Swap":
                    self.sites[step.target].moving = True
            self.schedule(end, "done", step)
        else:
            self.forecast.units.append(start)
            self.sites[owner].work += 1
            self.sites[owner].ready_at = end
            self.sites[owner].issued += 1
            self.used += cost.supply
            self.training[kind] += 1
            self.schedule(end, "trained", owner, kind)

    def next_action(self):
        return self.pending[self.index] if self.index < len(self.pending) else None

    def advance_action(self):
        self.wait_since = self.frame
        self.wait_reason = ""
        self.index += 1

    def reconstruct(self):
        # Use the observed purchase order and production interruptions. Building
        # starts depend solely on resources, tech and the previous decisions.
        while d := self.next_action():
            if d.step:
                issue = self.ready(d.step) or self.funding(ACTIONS[d.kind])
            elif self.frame < d.available:
                self.next_frame = min(self.next_frame, d.available)
                issue = "Recorded production gap"
            else:
                issue = self.unit_issue(d.owner, d.kind) or self.funding(UNITS[d.kind])
            if issue:
                self.wait_reason = issue
                return
            self.purchase(d.kind, d.owner, d.step)
            self.advance_action()

    def workers_first(self):
        held = 0
        for uid, site in self.sites.items():
            if site.kind != CC or site.moving or site.work:
                continue
            d = self.next_action()
            if (
                d
                and d.kind == "Orbital Command"
                and d.owner == uid
                and self.done["Barracks"]
                and not site.orbital
            ):
                continue
            kind, issue = self.trainee(uid)
            if kind:
                issue = self.funding(UNITS[kind], held)
                if issue:
                    held += UNITS[kind].minerals
                else:
                    self.purchase(kind, uid)
            if issue == "Supply blocked":
                self.blocked_supply = True
            if issue:
                self.forecast.idle[uid] = issue
        return held

    def worker_reserve(self, kind):
        # A purchase must leave enough income to start the next SCV when its
        # current training cycle completes. Re-evaluate on every economic event.
        if self.used >= self.cap:
            return 0
        deadlines = []
        for uid, site in self.sites.items():
            if site.kind != CC or not site.work:
                continue
            q = self.plan.queues.get(uid)
            d = self.next_action()
            if d and d.kind == "Orbital Command" and d.owner == uid and self.done["Barracks"]:
                continue
            if (
                q
                and (order := q.next_order(site.issued))
                and (not order.after or order.after in self.finished)
            ):
                deadlines.append(site.ready_at)
        rate = max(0, self.income - (1.1 if kind in STRUCTURES else 0))
        reserve = 0
        for n, t in enumerate(sorted(deadlines)[: self.cap - self.used], 1):
            reserve = max(reserve, 50 * n - rate * (t - self.frame) / LOOPS)
        return reserve

    def pending_production(self, step):
        # Drain finite queue entries that can run on the current attachment.
        # Entries gated on the move itself or requiring the new lab don't count.
        if step.kind not in (*ADDONS, *MOVES):
            return False
        for uid in (step.owner, step.target):
            site = self.sites.get(uid)
            q = self.plan.queues.get(uid)
            if not site or not q or site.issued >= len(q.orders) - int(q.repeat):
                continue
            unit, issue = self.trainee(uid)
            if unit or (
                issue == "Supply blocked"
                and any(
                    start.end > self.frame / LOOPS and start.kind in (CC, "Supply Depot")
                    for start in self.forecast.actions.values()
                )
            ):
                return True
        return False

    def automatic(self):
        self.forecast.idle.clear()
        held_m = self.workers_first()
        held_g = 0
        reserved = set()
        while d := self.next_action():
            step = d.step
            cost = ACTIONS[d.kind]
            issue = self.ready(step)
            if self.frame < (earliest := self.earliest.get(step.uid, 0)):
                self.next_frame = min(self.next_frame, earliest)
                issue = "Preserving earlier timing"
            if not issue and self.pending_production(step):
                issue = "Finishing queue"
            if not issue:
                issue = self.funding(cost, held_m + self.worker_reserve(d.kind))
                if self.frame < self.placement_ready:
                    self.next_frame = min(self.next_frame, self.placement_ready)
                    issue = issue or "Placing orders"
                if issue:
                    held_m += cost.minerals
                    held_g = cost.gas
            if issue:
                self.wait_reason = issue
                if d.kind in (*ADDONS, *MOVES) and issue in (
                    "Producer busy",
                    "Waiting for swap target",
                    "Minerals",
                    "Gas",
                    "Placing orders",
                ):
                    reserved.update((step.owner, step.target))
                break
            self.purchase(d.kind, d.owner, step)
            self.advance_action()
            following = self.next_action()
            # Approximate placement and selection time. Repeated placements
            # can be shift-queued. Never change the timestamps in a replay.
            self.placement_ready = self.frame + (
                6 if following and following.kind == d.kind and d.kind in STRUCTURES else 24
            )
        for uid in self.order:
            site = self.sites.get(uid)
            if not site or site.kind not in PRODUCERS or site.moving:
                continue
            if uid in reserved:
                self.forecast.idle[uid] = "Reserved for " + d.kind
                continue
            while site.work < site.slots:
                kind, issue = self.trainee(uid)
                if kind:
                    issue = self.funding(
                        UNITS[kind],
                        held_m + self.worker_reserve(kind),
                        held_g if UNITS[kind].gas else 0,
                    )
                    if issue and (
                        not UNITS[kind].gas or self.gas_income or self.gas >= UNITS[kind].gas
                    ):
                        held_m += UNITS[kind].minerals
                        held_g += UNITS[kind].gas
                if issue:
                    self.forecast.idle[uid] = issue
                    if issue == "Supply blocked":
                        self.blocked_supply = True
                    break
                self.purchase(kind, uid)

    def run(self):
        while True:
            self.next_frame = END
            self.blocked_supply = False
            while self.events and self.events[0][0] <= self.frame:
                _, _, event, args = heappop(self.events)
                self.finish(event, args)
            self.rates()
            if self.frame < END:
                self.cast()
                self.rates()
                if self.recorded is None:
                    self.automatic()
                else:
                    self.reconstruct()
            self.forecast.samples.append(self.snapshot())
            if self.frame == END:
                break
            if self.events:
                self.next_frame = min(self.next_frame, self.events[0][0])
            seconds = (self.next_frame - self.frame) / LOOPS
            self.minerals += self.income * seconds
            self.gas += self.gas_income * seconds
            if self.blocked_supply or self.wait_reason == "Supply blocked":
                self.forecast.supply_blocks += seconds
            for site in self.sites.values():
                if site.orbital:
                    site.energy = min(200, site.energy + 0.7875 * seconds)
            self.frame = self.next_frame
        for d in self.pending[self.index :]:
            if d.step:
                issue = self.wait_reason
                if issue == "Gas" and not self.started["Refinery"]:
                    issue = "Needs a Refinery first"
                self.forecast.blocked[d.step.uid] = (
                    issue if not self.forecast.blocked else "Waiting for earlier priorities"
                )
        return self.forecast


def simulate(plan: Plan, recorded: Recorded | None = None, *, earliest=None):
    return Simulation(plan, recorded, earliest=earliest).run()
