"""ByuN vs Dark, Game 5. Frame observations are isolated from the editable simulation."""

from dataclasses import dataclass

from ..model import BYUN, Build, Cue, seed
from .spec import CC, HORIZON, LOOPS, MAIN, MOVES, Order, Plan, Queue, Step

# The only scheduling input extracted from these rows is the order and ownership.
# Two operational moves are included in addition to the 33 starts. The early
# Factory nudge doesn't change attachments and isn't a build-order priority.
ROWS = (
    (382, "d1", "Supply Depot"),
    (895, "r1", "Barracks"),
    (988, "g1", "Refinery"),
    (1949, "oc1", "Orbital Command", MAIN),
    (2232, "cc2", CC),
    (2466, "r2", "Barracks"),
    (2667, "rr", "Reactor", "r1"),
    (2766, "d2", "Supply Depot"),
    (2970, "g2", "Refinery"),
    (3233, "f1", "Factory"),
    (3529, "rl", "Tech Lab", "r2"),
    (3843, "oc2", "Orbital Command", "cc2"),
    (3984, "stim", "Stimpack", "r2"),
    (4383, "s1", "Starport"),
    (4478, "fr", "Reactor", "f1"),
    (4974, "d3", "Supply Depot"),
    (5115, "d4", "Supply Depot"),
    (5228, "swap", "Swap", "f1", "s1"),
    (5640, "eb", "Engineering Bay"),
    (5822, "fl", "Tech Lab", "f1"),
    (5899, "g3", "Refinery"),
    (5956, "d5", "Supply Depot"),
    (6246, "d6", "Supply Depot"),
    (6273, "wp", "Infantry Weapons Level 1", "eb"),
    (6639, "d7", "Supply Depot"),
    (6913, "shield", "Combat Shield", "r2"),
    (7188, "d8", "Supply Depot"),
    (7726, "d9", "Supply Depot"),
    (7941, "lift", "Lift & land", "f1"),
    (7963, "cc3", CC),
    (8114, "fr2", "Reactor", "f1"),
    (8564, "r3", "Barracks"),
    (8587, "r4", "Barracks"),
    (8720, "armor", "Infantry Armor Level 1", "eb"),
    (8886, "r5", "Barracks"),
)
TIMES = {row[1]: row[0] / LOOPS for row in ROWS}

# UnitBornEvent frames, by production location. Exclude the twelve starting workers.
BIRTHS = (
    (
        MAIN,
        "SCV",
        (
            284,
            555,
            826,
            1135,
            1406,
            1677,
            1948,
            2814,
            3106,
            3377,
            3648,
            3919,
            4190,
            4461,
            4852,
            5145,
            5546,
            6045,
            6339,
            6905,
            7176,
            7522,
            8380,
            9124,
        ),
    ),
    ("cc2", "SCV", (4865, 5156, 5550, 6049, 6365, 6907, 7178, 7525, 8383, 9127)),
    ("r1", "Reaper", (2658,)),
    (
        "r1",
        "Marine",
        (
            3890,
            3893,
            4449,
            4452,
            4848,
            4851,
            5247,
            5250,
            5646,
            5649,
            6088,
            6093,
            6487,
            6492,
            6910,
            6913,
            7309,
            7312,
            7708,
            7711,
            8107,
            8110,
            8506,
            8509,
            8905,
            8908,
            9304,
            9307,
        ),
    ),
    ("r2", "Marine", (4524, 5160, 5559, 5958, 6357, 6917, 7316, 7715, 8114, 8513, 8912, 9311)),
    ("s1", "Medivac", (6127, 6127, 8181, 8206)),
    ("f1", "Siege Tank", (7157, 7876)),
)
LOSSES = {
    "Reaper": (7662,),
    "Marine": (
        9078,
        9085,
        9099,
        9102,
        9139,
        9140,
        9143,
        9204,
        9292,
        9310,
        9320,
        9325,
        9332,
        9342,
        9350,
        9356,
        9368,
        9392,
    ),
}
# Three Marines were already training at 7:00. They affect the bank and
# reserved supply but never count as completed units inside this horizon.
PIPELINE = (("r1", "Marine", (9703, 9707)), ("r2", "Marine", (9710,)))
MULES = (2519, 3934, 4565, 5727, 6057, 8370)
SCANS = (6818, 8469, 8797)
MULE_ENDS = (4029, 5441, 6075, 7237, 7563)
BASE_COMPLETIONS = (0, 3832)  # Third still building at 7:00.
DEPOT_COMPLETIONS = (862, 3246, 5454, 5595, 6436, 6726, 7119, 7668, 8206)

# Game 5 UnitDoneEvent loops, in start order. Unfinished foundations at 7:00
# have no completion in this track. No structures die in this interval.
STRUCTURE_ENDS = {
    CC: BASE_COMPLETIONS,
    "Supply Depot": DEPOT_COMPLETIONS,
    "Refinery": (1468, 3450, 6379),
    "Barracks": (1935, 3506),
    "Factory": (4193,),
    "Starport": (5183,),
    "Engineering Bay": (6200,),
    "Reactor": (3467, 5278, 8914),
    "Tech Lab": (3929, 6222),
}
STRUCTURE_STARTS = {
    kind: ((0,) if kind == CC else ()) + tuple(f for f, _, name, *_ in ROWS if name == kind)
    for kind in STRUCTURE_ENDS
}


def structures_at(t):
    """Completed and pending by physical type. Upgrades, lifting and swaps reuse tags."""
    frame = round(t * LOOPS, 6)
    result = {}
    for kind, starts in STRUCTURE_STARTS.items():
        complete = sum(f <= frame for f in STRUCTURE_ENDS[kind])
        result[kind] = (complete, sum(f <= frame for f in starts) - complete)
    return result


@dataclass(frozen=True)
class Drop:
    marines: int
    medivacs: int
    ready: int
    depart: int
    unload: int
    attack: int


# Extracted from the replay by tools/drop_benchmark.py. All four times are game loops.
GAME5_DROP = Drop(16, 2, 6127, 6181, 6525, 6751)
GAME5_HASH = "ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076"


def is_game5(build):
    """Keep replay statistics off variations, edited copies and unrelated games."""
    if (
        build.plan
        or build.matchup != "TvZ"
        or build.player != "ByuN"
        or build.origin not in (BYUN, GAME5_HASH)
    ):
        return False
    expected = seed() if build.source == "Spawning Tool" else original()
    include_moves = build.origin != GAME5_HASH

    def signature(b):
        return [
            (c.structure, c.parent, c.at)
            for c in b.cues
            if c.enabled and c.at < expected.cutoff and (include_moves or c.structure not in MOVES)
        ]

    return signature(build) == signature(expected)


# Only reorder the original priority slots. Keep any custom insertions, queue
# contents, scan reservations and producer identities in the user's draft.
BASE_ORDER = tuple(TIMES)


def _third_before(uid):
    order = list(BASE_ORDER)
    order.remove("cc3")
    order.insert(order.index(uid), "cc3")
    return tuple(order)


# Queue the Factory Reactor while saving for Barracks #2. The swap and
# Depots precede Stim so the late Tech Lab doesn't stall the whole economy.
_FAST_THIRD = (
    "d1",
    "r1",
    "g1",
    "oc1",
    "cc2",
    "rr",
    "d2",
    "g2",
    "f1",
    "oc2",
    "s1",
    "cc3",
    "fr",
    "r2",
    "d3",
    "d4",
    "swap",
    "rl",
    "eb",
    "fl",
    "g3",
    "stim",
    "d5",
    "d6",
    "wp",
    "d7",
    "r3",
    "d8",
    "r4",
    "d9",
    "r5",
    "lift",
    "fr2",
    "armor",
    "shield",
)
ORDERS = {
    "ByuN order": BASE_ORDER,
    "1-1-1 → third → 2-1-1": _FAST_THIRD,
    "Third after Starport": _third_before("fr"),
    "Third before second Barracks": _third_before("r2"),
}


def try_order(plan, title):
    known = {s.uid: s for s in plan.steps if s.uid in TIMES}
    chosen = iter(known[uid] for uid in ORDERS[title] if uid in known)
    plan.steps = [next(chosen) if s.uid in known else s for s in plan.steps]


def byun_plan():
    p = Plan(queues={MAIN: Queue(orders=[Order(unit="SCV")], repeat=True)})
    for _, uid, kind, *links in ROWS:
        p.insert(
            len(p.steps),
            Step(
                uid=uid,
                kind=kind,
                owner=links[0] if links else "",
                target=links[1] if len(links) > 1 else "",
            ),
        )
    p.queues["r1"] = Queue(
        orders=[Order(unit="Reaper"), Order(unit="Marine", after="rr")], repeat=True
    )
    p.queues["r2"] = Queue(orders=[Order(unit="Marine", after="rl")], repeat=True)
    p.queues["f1"] = Queue(orders=[Order(unit="Siege Tank", after="fl") for _ in range(2)])
    p.queues["s1"] = Queue(orders=[Order(unit="Medivac", after="swap") for _ in range(4)])
    return p


def make_cue(step, names, at, supply=None):
    parent = parent_id = ""
    if step.kind in (*MOVES, "Reactor", "Tech Lab"):
        parent, parent_id = names[step.owner].split(" ", 1)
        if step.kind == "Swap":
            parent_id += " ↔ " + names[step.target]
    return Cue(at=at, structure=step.kind, parent=parent, parent_id=parent_id, supply=supply)


def original():
    plan = byun_plan()
    names = plan.names()
    return Build(
        name="ByuN · Game 5",
        player="ByuN",
        source="Replay",
        matchup="TvZ",
        origin=BYUN,
        version="3.7.1.47484",
        cutoff=HORIZON,
        cues=[make_cue(s, names, TIMES[s.uid]) for s in plan.steps],
    )


def production_at(t, surviving=False):
    frame = round(t * LOOPS, 6)
    count = {"SCV": 12}
    for _, kind, frames in BIRTHS:
        count[kind] = count.get(kind, 0) + sum(f <= frame for f in frames)
    if surviving:
        for kind, frames in LOSSES.items():
            count[kind] -= sum(f <= frame for f in frames)
    return count


@dataclass(frozen=True)
class Sample:
    frame: int
    minerals: int
    gas: int
    mineral_rate: int
    gas_rate: int
    used: int
    cap: int


def sample_at(t):
    return next((s for s in reversed(SAMPLES) if s.frame <= t * LOOPS), SAMPLES[0])


# Resource balances are sampled by the game about every seven seconds.
SAMPLES = (
    Sample(1, 50, 0, 0, 0, 12, 15),
    Sample(160, 40, 0, 335, 0, 13, 15),
    Sample(320, 70, 0, 671, 0, 14, 15),
    Sample(480, 45, 0, 671, 0, 14, 15),
    Sample(640, 90, 0, 699, 0, 15, 15),
    Sample(800, 130, 0, 727, 0, 15, 15),
    Sample(960, 65, 0, 727, 0, 16, 23),
    Sample(1120, 35, 0, 755, 0, 16, 23),
    Sample(1280, 130, 0, 727, 0, 17, 23),
    Sample(1440, 175, 0, 811, 0, 18, 23),
    Sample(1600, 210, 12, 755, 67, 18, 23),
    Sample(1760, 305, 32, 755, 179, 19, 23),
    Sample(1920, 410, 48, 783, 156, 19, 23),
    Sample(2080, 310, 18, 867, 156, 20, 23),
    Sample(2240, 10, 38, 867, 156, 20, 23),
    Sample(2400, 115, 58, 895, 156, 20, 23),
    Sample(2560, 15, 78, 895, 179, 21, 23),
    Sample(2720, 85, 48, 979, 179, 21, 23),
    Sample(2880, 50, 64, 1063, 156, 22, 23),
    Sample(3040, 85, 84, 1035, 156, 22, 23),
    Sample(3200, 140, 104, 979, 156, 23, 23),
    Sample(3360, 65, 24, 1007, 156, 23, 31),
    Sample(3520, 75, 48, 1007, 179, 26, 31),
    Sample(3680, 95, 59, 1007, 291, 27, 31),
    Sample(3840, 220, 99, 895, 335, 27, 46),
    Sample(4000, 60, 35, 1035, 313, 28, 46),
    Sample(4160, 50, 75, 1063, 313, 31, 46),
    Sample(4320, 145, 115, 1287, 313, 32, 46),
    Sample(4480, 0, 5, 1287, 335, 34, 46),
    Sample(4640, 40, 45, 1343, 358, 36, 46),
    Sample(4800, 65, 81, 1483, 335, 37, 46),
    Sample(4960, 85, 117, 1651, 313, 41, 46),
    Sample(5120, 75, 157, 1679, 313, 41, 46),
    Sample(5280, 0, 197, 1539, 313, 46, 46),
    Sample(5440, 0, 37, 1623, 335, 46, 46),
    Sample(5600, 160, 77, 1287, 335, 51, 62),
    Sample(5760, 85, 113, 1511, 335, 53, 62),
    Sample(5920, 45, 128, 1427, 335, 55, 62),
    Sample(6080, 30, 164, 1791, 313, 57, 62),
    Sample(6240, 90, 204, 1651, 313, 60, 62),
    Sample(6400, 35, 19, 1791, 313, 60, 62),
    Sample(6560, 125, 75, 1931, 425, 66, 70),
    Sample(6720, 140, 135, 1931, 492, 68, 70),
    Sample(6880, 115, 191, 2015, 492, 68, 78),
    Sample(7040, 235, 147, 1987, 492, 73, 78),
    Sample(7200, 225, 78, 1931, 470, 76, 86),
    Sample(7360, 75, 38, 1819, 470, 83, 86),
    Sample(7520, 155, 98, 1931, 470, 83, 86),
    Sample(7680, 155, 58, 1819, 492, 84, 94),
    Sample(7840, 370, 118, 1791, 515, 87, 94),
    Sample(8000, 130, 124, 1763, 515, 87, 94),
    Sample(8160, 85, 180, 1763, 492, 92, 94),
    Sample(8320, 290, 236, 1763, 470, 92, 102),
    Sample(8480, 65, 296, 1763, 470, 92, 102),
    Sample(8640, 300, 356, 1847, 492, 95, 102),
    Sample(8800, 235, 316, 2015, 492, 95, 102),
    Sample(8960, 215, 372, 1819, 492, 100, 102),
    Sample(9120, 450, 432, 1819, 515, 96, 102),
    Sample(9280, 685, 484, 1847, 470, 92, 102),
)


def recording():
    """Reconstruct observed order and production gaps without scheduling buildings by time."""
    from .engine import Decision, Recorded
    from .spec import UNITS

    plan = byun_plan()
    orders = [
        (row[0], Decision(s.kind, s.owner, s)) for row, s in zip(ROWS, plan.steps, strict=True)
    ]
    for owner, kind, frames in (*BIRTHS, *PIPELINE):
        for birth in frames:
            start = max(0, birth - UNITS[kind].loops)
            orders.append((start, Decision(kind, owner, available=start)))
    return Recorded(
        [d for _, d in sorted(orders, key=lambda o: o[0])],
        sorted([(f, "MULE") for f in MULES] + [(f, "Scan") for f in SCANS]),
        sorted((f, k) for k, frames in LOSSES.items() for f in frames),
    )


def variation(plan, forecast, name):
    names = plan.names()
    cues = []
    for step in plan.steps:
        if start := forecast.actions.get(step.uid):
            cues.append(make_cue(step, names, start.at, start.supply))
    return Build(
        name=name,
        player="ByuN",
        source="Planner",
        matchup="TvZ",
        origin=BYUN,
        version=plan.version,
        plan=plan.model_copy(deep=True),
        cutoff=HORIZON,
        cues=cues,
    )
