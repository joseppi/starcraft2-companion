"""Synchronize one participant's own production and attacks after the opening."""

from bisect import bisect_right
from collections import Counter
from dataclasses import replace

from companion.opponents.continuation import SUPPORT, Goal, validate
from companion.opponents.tracker import ARMY, FPS

# Conservative supply estimates for the current client. The live actor always
# checks SC2's own resources and supply before submitting a training order.
WEIGHT = {
    "ZERGLING": 0.5,
    "BANELING": 0.5,
    "MARINE": 1,
    "REAPER": 1,
    "OVERSEER": 0,
    "OVERLORDTRANSPORT": 0,
    "OBSERVER": 1,
    "RAVAGER": 3,
    "LURKERMP": 3,
    "SWARMHOSTMP": 3,
    "VIPER": 3,
    "GHOST": 3,
    "SIEGETANK": 3,
    "LIBERATOR": 3,
    "ORACLE": 3,
    "BANSHEE": 3,
    "CYCLONE": 3,
    "VOIDRAY": 4,
    "IMMORTAL": 4,
    "ARCHON": 4,
    "BROODLORD": 4,
    "TEMPEST": 4,
    "DISRUPTOR": 4,
    "COLOSSUS": 6,
    "CARRIER": 6,
    "MOTHERSHIP": 8,
    "ULTRALISK": 6,
    "THOR": 6,
    "BATTLECRUISER": 6,
}
ESSENTIAL = {
    "SPAWNINGPOOL",
    "ROACHWARREN",
    "BANELINGNEST",
    "HYDRALISKDEN",
    "SPIRE",
    "INFESTATIONPIT",
    "ULTRALISKCAVERN",
    "LURKERDENMP",
    "LAIR",
    "BARRACKS",
    "FACTORY",
    "STARPORT",
    "ARMORY",
    "FUSIONCORE",
    "GHOSTACADEMY",
    "GATEWAY",
    "CYBERNETICSCORE",
    "ROBOTICSFACILITY",
    "STARGATE",
    "TWILIGHTCOUNCIL",
    "TEMPLARARCHIVE",
    "ROBOTICSBAY",
    "FLEETBEACON",
    "DARKSHRINE",
}


def strength(army):
    return sum(WEIGHT.get(k, 2) * n for k, n in army.items() if k not in SUPPORT)


def supply(army):
    return sum(WEIGHT.get(k, 2) * n for k, n in army.items())


def fit_army(army, room):
    """Keep the mix attainable when a worker peak overlaps a later army peak."""
    used = supply(army)
    if used <= room:
        return dict(army)
    result = {k: max(1, int(n * room / used)) if WEIGHT.get(k) != 0 else n for k, n in army.items()}
    # Keep rarer unit types. Rounding may leave a fractional Zergling slot.
    while supply(result) > room:
        kind = max((k for k in result if WEIGHT.get(k) != 0), key=lambda k: result[k])
        result[kind] -= 1
        if not result[kind]:
            del result[kind]
    return result


def transition_room(goal, seen):
    """Keep room for one first unit when an army approaches 200 supply."""
    if goal.recovering or goal.expired:
        return 0
    upcoming = ((goal.army.keys() | set(goal.upcoming)) & ARMY) - seen
    # The donors already occupy supply. Don't block the very units needed
    # for a merge or morph to reserve room for their result.
    upcoming -= {"ARCHON", "RAVAGER", "BROODLORD", "BANELING", "LURKERMP"}
    return max((WEIGHT.get(name, 2) for name in upcoming), default=0)


def reinforce(goal, extra):
    """Spend a surplus on the last recorded composition, never on a new counter."""
    room = 200 - goal.workers - 2 * goal.queens - supply(goal.army)
    if extra <= 0 or room <= 0:
        return goal
    # Keep scouts and transports at their recorded count. Medivacs scale
    # with the bio army they heal, up to a full complement.
    force = {k: n for k, n in goal.army.items() if k not in SUPPORT or k == "MEDIVAC"}
    if not strength(force):
        return goal
    factor = min(room, extra) / supply(force)
    army = goal.army.copy()
    for kind, count in force.items():
        more = int(count * factor)
        if kind == "MEDIVAC":
            more = min(more, max(0, 8 - count))
        army[kind] += more
    return replace(goal, army=army)


def replacement_mix(previous, ahead):
    """Keep losses replaceable without duplicating consumed morph donors."""
    result = previous.copy()
    for kind, count in ahead.items():
        result[kind] = max(result.get(kind, 0), count)
    for child, parents in (
        ("ARCHON", ("HIGHTEMPLAR", "DARKTEMPLAR")),
        ("BANELING", ("ZERGLING",)),
        ("RAVAGER", ("ROACH",)),
        ("LURKERMP", ("HYDRALISK",)),
        ("BROODLORD", ("CORRUPTOR",)),
    ):
        if ahead.get(child, 0) > previous.get(child, 0):
            for parent in parents:
                if parent in ahead:
                    result[parent] = ahead[parent]
                else:
                    result.pop(parent, None)
    return result


def healthy(samples):
    """Last meaningful force before a collapse, favoring a sustained final transition."""
    scores = [strength(row[5]) for row in samples]
    peak = max(scores)
    # A new, smaller force may have replaced a much larger early army. Use
    # a recent baseline unless even its high point is just a handful of survivors.
    recent = max(
        score for row, score in zip(samples, scores) if samples[-1][0] - row[0] <= 150 * FPS
    )
    threshold = max(min(peak, 6), peak * 0.48, recent * 0.72)
    candidates = [i for i, score in enumerate(scores) if score >= threshold]
    if not candidates or not peak:
        raise ValueError("No recorded combat force.")
    return candidates[-1]


def available(names):
    tech = {k.removesuffix("FLYING") for k in names}
    if "GREATERSPIRE" in tech:
        tech.add("SPIRE")
    if "HIVE" in tech:
        tech.add("LAIR")
    if "WARPGATE" in tech:
        tech.add("GATEWAY")
    return tech


def gas_staff(minerals, gas, previous, expired):
    """Release miners during a glut and avoid switching on each purchase."""
    # Once every transition has arrived there is no reason to mine a
    # second army's worth of gas just because minerals are abundant too.
    if gas >= 2000 and (minerals < 350 or gas >= 2 * minerals or (expired and gas >= 2800)):
        return 0
    if (
        (gas >= 900 and minerals < 500)
        or (gas >= 1200 and 2 * gas >= 3 * minerals)
        or (expired and gas >= 2000)
    ):
        return min(previous, 1)
    if gas >= 600 and minerals < 350:
        return min(previous, 2)
    if (gas >= 400 and minerals < 700) or (expired and gas >= 1200):
        return previous
    return 3


class Director:
    """One clock for macro and squads. It cannot see the adversary or change strategy."""

    def __init__(self, data, plan):
        validate(data, plan)
        self.samples = data["samples"]
        self.times = [s[0] for s in self.samples]
        self.end = data["end"]
        self.cutoff = plan["cutoff"]
        self.research = data["research"]
        self.waves = data["waves"]
        self.drops = data.get("drops", ())
        self.tunnels = data.get("tunnels", ())
        self.lost = data["lost"]
        self.final = healthy(self.samples)
        self.cursor = 0
        self.loop = None
        self.clock = 0
        self.recovering = False
        self.seen = set()
        self.goal = None
        self.extra = 0
        self.next_growth = 0
        self.extra_gas = 0
        self.surplus_since = None
        # A morph or research begun before the cutoff but confirmed afterwards
        # is deliberately absent from the completion-scored opening.
        planned = {j["kind"] for j in plan.get("goals", ())}
        ongoing = {k for at, k in self.research if at <= self.cutoff}
        ongoing.update(
            self.samples[self.index(self.cutoff)][6].keys() & {"LAIR", "HIVE", "GREATERSPIRE"}
        )
        self.carry_gas = min(250, 100 * len(ongoing - planned))

    def bank_for_handoff(self, loop, workers, gas):
        """Only keep using existing gas workers for a verified pending expense."""
        return (
            self.goal is None
            and loop >= self.cutoff - round(60 * FPS)
            and workers >= 24
            and gas < self.carry_gas
        )

    def index(self, at):
        return max(0, bisect_right(self.times, at) - 1)

    def targets(self, at):
        """The build comes from this side alone, including through a map transfer."""
        expired = at >= self.end
        index = self.index(at)
        current = self.samples[index]
        # Use a short production lead. Foundations and tech objectives remain
        # on their own recorded schedule. A lost army takes time to re-form.
        ahead = self.index(at + round(18 * FPS))
        last = self.index(at - round(30 * FPS))
        army = self.samples[ahead][5]
        if expired:
            army = self.samples[self.final][5]
        else:
            recent = max(self.samples[last : index + 1], key=lambda s: strength(s[5]))
            if strength(army) < strength(recent[5]) * 0.55:
                # Preserve a newly reached transition even during a lost fight.
                # Never add together the peak counts of the same type.
                army = replacement_mix(recent[5], army)
        # Keep production through temporary losses in the source game. In a
        # long match after its end, maintain the economy behind its last real force.
        base = self.final if expired else index
        start = self.index(self.times[base] - round(90 * FPS))
        window = self.samples[start : base + 1]
        workers = max(
            max(row[1] for row in window), self.samples[self.index(at + int(12 * FPS))][1]
        )
        bases = max(1, min(6, max(row[2] for row in window)))
        gas = min(2 * bases, max(row[3] for row in window))
        queens = min(10, max(row[4] for row in window))
        workers = max(12, min(90, workers))
        concurrent = self.samples[self.final if expired else ahead]
        if workers + 2 * queens + supply(army) > 200:
            workers = min(workers, max(12, concurrent[1]))
            queens = min(queens, concurrent[4])
        army = fit_army(army, 200 - workers - 2 * queens)
        buildings = Counter()
        for row in window:
            buildings |= Counter(row[6])
        if expired:
            buildings |= Counter(current[6])
        # Do not lock in conflicting add-ons after a swap, or request a new
        # Lair just because the recorded one morphed into a Hive.
        for kind in tuple(buildings):
            if kind.endswith(("REACTOR", "TECHLAB")):
                buildings[kind] = self.samples[base][6].get(kind, 0)
        if buildings["HIVE"]:
            buildings.pop("LAIR", None)
        if buildings["GREATERSPIRE"]:
            buildings.pop("SPIRE", None)
        studies = tuple(k for when, k in self.research if when <= at)
        # A new production line can cost more gas than the next minute of
        # income. Budget for it without issuing any construction early.
        upcoming = ()
        if not expired:
            later = self.index(at + round(60 * FPS))
            upcoming = tuple(
                dict.fromkeys(
                    kind
                    for row in self.samples[index + 1 : later + 1]
                    for kind in (*row[6], *row[5])
                    if not buildings[kind] and kind not in army
                )
            )
        return Goal(
            army,
            dict(+buildings),
            studies,
            workers,
            bases,
            gas,
            queens,
            self.recovering,
            expired,
            upcoming,
        )

    def advance(self, loop, workers, bases, ready, *, minerals=0, gas=0, used=None):
        """Pause the sequence for real damage. Income and recovery keep running."""
        if self.loop is not None and loop <= self.loop:
            return self.goal
        now = available(ready)
        if self.loop is None:
            self.clock = min(self.cutoff, loop)
        else:
            elapsed = loop - self.loop
            if not self.recovering:
                self.clock += elapsed
        self.loop = loop
        goal = self.targets(self.clock)
        self.seen.update(now & ESSENTIAL)
        missing = (self.seen & available(goal.tech)) - now
        floor = 0.80 if self.recovering else 0.58
        damaged = (
            workers < floor * goal.workers
            or not bases
            or (bases < 2 and goal.bases >= 3 and workers < 0.80 * goal.workers)
        )
        self.recovering = bool(damaged or missing)
        # A player who didn't suffer the replay's economic losses has more
        # income. Keep the attack schedule and unit mix, with a small reserve
        # at home. Leave enough in the bank for the recorded tech transition.
        if (
            not self.recovering
            and not goal.expired
            and minerals >= 1600
            and workers >= max(28, goal.workers * 0.8)
        ):
            if self.surplus_since is None:
                self.surplus_since = loop
            elif loop - self.surplus_since >= 20 * FPS:
                spare = min(24, strength(goal.army), (minerals - 1200) // 75)
                goal = reinforce(goal, spare)
                # The same buildings may no longer replace casualties fast
                # enough. Help busy lines catch up without a new unit type,
                # base, or attack. A maxed-out army needs no extra capacity.
                desired = workers + 2 * goal.queens + supply(goal.army)
                if (
                    used is not None
                    and min(200, desired) - used >= 16
                    and loop - self.surplus_since >= 40 * FPS
                    and workers >= 36
                    and minerals >= 2400
                ):
                    extra = min(3, (int(minerals) - 1400) // 900)
                    sites = goal.gas
                    if sites and gas < 300:
                        limit = min(2 * bases, workers // 8)
                        sites += min(extra, 2, max(0, limit - sites))
                    goal = replace(goal, gas=sites, extra_producers=extra)
        else:
            self.surplus_since = None
        if goal.expired and not self.recovering:
            # A short source can end on just a few units. Keep rebuilding
            # the same mix and increase its size only with actual spare income.
            if loop >= self.next_growth and minerals >= 1100 and workers >= 0.8 * goal.workers:
                self.extra = min(200, self.extra + min(18, int(minerals - 400) // 50))
                self.next_growth = loop + round(30 * FPS)
                if goal.gas and gas < 180 and self.extra >= 30:
                    # A two-base game can run out of gas while replacing
                    # Ravagers, tanks or tech units long after the replay ends.
                    # Require repeated surplus and fund at most one more site.
                    sites = goal.bases
                    if self.extra >= 60 and minerals >= 1800 and goal.workers >= 32:
                        sites = min(6, sites + 1)
                    ceiling = min(2 * sites, goal.workers // 8)
                    if goal.gas + self.extra_gas < ceiling:
                        self.extra_gas += 1
            goal = reinforce(goal, self.extra)
            # Sustained surplus can justify extra capacity on existing
            # production lines. A new counter or a tech switch never follows.
            goal = replace(
                goal,
                bases=max(goal.bases, (goal.gas + self.extra_gas + 1) // 2),
                gas=goal.gas + self.extra_gas,
                extra_producers=min(self.extra // 18, goal.workers // 8, 6),
            )
        previous = self.goal.gas_staff if self.goal else 3
        self.goal = replace(
            goal,
            recovering=self.recovering,
            gas_staff=gas_staff(minerals, gas, previous, goal.expired),
        )
        return self.goal

    def update(self, ai):
        """Supply the same observation to production and tactics within a game step."""
        if self.loop == ai.state.game_loop:
            return self.goal
        previous = self.goal
        goal = self.advance(
            ai.state.game_loop,
            int(ai.supply_workers),
            len(ai.townhalls.ready),
            {s.type_id.name for s in ai.structures.ready},
            minerals=ai.minerals,
            gas=ai.vespene,
            used=ai.supply_cap - ai.supply_left,
        )
        if (
            previous is None
            or previous.recovering != goal.recovering
            or previous.expired != goal.expired
        ):
            ai.event(
                "continuation",
                source_loop=self.clock,
                workers=goal.workers,
                army=goal.army,
                recovering=goal.recovering,
                expired=goal.expired,
            )
        return goal

    def waiting_wave(self):
        if self.recovering or self.cursor >= len(self.waves):
            return None
        at, group = self.waves[self.cursor]
        return (at, group) if at <= self.clock else None

    def dispatched(self):
        self.cursor += 1
