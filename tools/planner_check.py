"""Independent offline checks plus opt-in, hash-pinned public replay comparisons."""

import argparse
import hashlib
import io
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

from companion.model import stamp
from companion.planning.engine import simulate
from companion.planning.reference import (
    ORDERS,
    TIMES,
    byun_plan,
    production_at,
    recording,
    try_order,
)
from companion.planning.spec import CC, LOOPS, Order, Queue, Step

PUBLIC = {
    23933: "565614d111edfc6c36b6f3db60bc4a0f710ce1624e06dde63345c9753e9e0843",
    23939: "437803ac564f4c53ff034548e373003a8c140e1619086f5ba5acdf610dd68510",
    89095: "c6c3bfd8d5a4b5932febad4a9faeae664251689f1ae8baaea420cd8fab9cca4a",
}
UNITS = ("SCV", "Marine", "Medivac", "Siege Tank")


def line(values):
    return "| " + " | ".join(map(str, values)) + " |"


def table(columns, rows):
    return "\n".join([line(columns), line(["---"] * len(columns)), *(line(row) for row in rows)])


def troops(counts):
    return " / ".join(str(counts.get(k, 0)) for k in UNITS)


def before(plan, uid, target):
    ids = [s.uid for s in plan.steps if s.uid != uid]
    plan.move(uid, ids.index(target))


def scenarios():
    for title in ORDERS:
        p = byun_plan()
        try_order(p, title)
        yield title, p
    for title, uid, target in (
        ("Second Barracks before natural", "r2", "cc2"),
        ("Factory before second Barracks", "f1", "r2"),
        ("Delay second gas until Starport priority", "g2", "s1"),
    ):
        p = byun_plan()
        before(p, uid, target)
        yield title, p
    p = byun_plan()
    p.insert(7, Step(kind="Barracks"))
    yield "Extra Barracks after Reactor", p
    p = byun_plan()
    p.remove("d2")
    yield "Remove second Depot", p
    p = byun_plan()
    p.queues["r1"].repeat = False
    yield "Finite first Barracks queue", p


def early_third():
    # 89095 trades the first Barracks Reactor to the Factory for two Hellions.
    # Approximate the second handoff as one swap when both producers are ready.
    p = byun_plan()
    steps = {s.uid: s for s in p.steps}
    steps.update(
        to_factory=Step(uid="to_factory", kind="Swap", owner="r1", target="f1"),
        to_rax=Step(uid="to_rax", kind="Swap", owner="f1", target="r2"),
        oc3=Step(uid="oc3", kind="Orbital Command", owner="cc3"),
    )
    steps["rl"].owner = steps["stim"].owner = "r1"
    order = "d1 r1 g1 oc1 cc2 d2 f1 rr cc3 oc2 to_factory r2 rl g2 stim to_rax oc3 s1 fr d3 r3 g3"
    p.steps = [steps[uid] for uid in order.split()]
    p.queues = {uid: q for uid, q in p.queues.items() if uid in p.types()}
    p.queues["r1"] = Queue(
        orders=[Order(unit="Reaper"), Order(unit="Marine"), Order(unit="Marine", after="rl")],
        repeat=True,
    )
    p.queues["r2"] = Queue(orders=[Order(unit="Marine", after="to_rax")], repeat=True)
    p.queues["f1"] = Queue(orders=[Order(unit="Hellion", after="to_factory") for _ in range(2)])
    p.queues["s1"] = Queue()
    return p


def check_public():
    import httpx
    import sc2reader

    from companion.imports import MAX_REPLAY, events

    rows = []
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        for replay_id, digest in PUBLIC.items():
            url = f"https://lotv.spawningtool.com/{replay_id}/"
            with client.stream("GET", url + "download/") as response:
                response.raise_for_status()
                buf = bytearray()
                for piece in response.iter_bytes():
                    if len(buf) + len(piece) > MAX_REPLAY:
                        raise ValueError("Exceeded replay size limit")
                    buf.extend(piece)
            if hashlib.sha256(buf).hexdigest() != digest:
                raise ValueError(f"{url} no longer matches the reference replay")
            game = sc2reader.load_replay(io.BytesIO(buf), load_map=False)
            player = next(p for p in game.players if p.play_race == "Terran")
            cues = events(game.events, player.pid, game.base_build)
            births = Counter(
                e.unit_type_name
                for e in game.events
                if e.frame <= 275 * LOOPS
                and e.name == "UnitBornEvent"
                and e.control_pid == player.pid
            )
            plan = early_third() if replay_id == 89095 else byun_plan()
            run = simulate(plan)

            def pair(kind, n, uid, cues=cues, run=run):
                raw = [c.at for c in cues if c.enabled and c.structure == kind and c.at <= 275]
                if n >= len(raw):
                    return "—"
                return f"{stamp(raw[n])} / {stamp(run.actions[uid].at)}"

            rows.append(
                [
                    f"[{player.name} #{replay_id}]({url})",
                    pair(CC, 0, "cc2"),
                    pair("Barracks", 1, "r2"),
                    pair("Factory", 0, "f1"),
                    pair("Starport", 0, "s1"),
                    pair(CC, 1, "cc3"),
                    troops(births),
                    troops(run.at(275).produced),
                ]
            )
    return "\n".join(
        [
            "## Other replays",
            "",
            (
                "Times show replay / automatic forecast. The two classic 2-1-1 games use the unchanged ByuN plan. "
                "The early-third control uses its own priority order and two Hellions. Its third is treated as an immediately usable base. "
                "Numbers at 4:35 include starting workers and count units produced before losses."
            ),
            "",
            table(
                [
                    "Game",
                    "Natural",
                    "Rax 2",
                    "Factory",
                    "Starport",
                    "Third by 4:35",
                    "Recorded army",
                    "Forecast army",
                ],
                rows,
            ),
        ]
    )


def report(public=False):
    p = byun_plan()
    a = simulate(p)
    r = simulate(p, recording())
    assert len(a.actions) == len(r.actions) == len(p.steps)
    lines = [
        "# ByuN vs Dark · first seven minutes",
        "",
        (
            "The replay supplies 33 construction or research starts and two moves. "
            "Reconstruction uses the observed purchase order, unit production gaps inferred from births, losses and Orbital calls. "
            "Structure times are withheld from the scheduler. This is a calibration check on the source game."
        ),
        "",
        (
            "The editable forecast uses the order, queues and modeled income. It assumes continuous worker production, "
            "automatic MULEs, no combat losses and immediate use of a completed expansion. Each row uses game time on Faster."
        ),
        "",
    ]
    rows = []
    for limit in (120, 240, 360, 420):
        errors = [abs(r.actions[k].at - t) for k, t in TIMES.items() if t <= limit]
        rows.append([stamp(limit), len(errors), f"{median(errors):.1f}s", f"{max(errors):.1f}s"])
    lines += [
        table(["Through", "Starts", "Median reconstruction error", "Largest error"], rows),
        "",
        "## Production",
        "",
        "Counts are **SCVs / Marines / Medivacs / Siege Tanks**, including the initial 12 SCVs.",
        "",
        table(
            ["Time", "Recorded production", "Still alive", "Reconstruction", "Automatic forecast"],
            [
                [
                    stamp(t),
                    troops(production_at(t)),
                    troops(production_at(t, True)),
                    troops(r.at(t).produced),
                    troops(a.at(t).produced),
                ]
                for t in (275, 360, 420)
            ],
        ),
        "",
        "## Priority experiments",
        "",
    ]
    rows = []
    for name, plan in scenarios():
        run = simulate(plan)
        assert not run.blocked, run.blocked
        rows.append(
            [
                name,
                *[stamp(run.actions[k].at) for k in ("cc2", "r2", "f1", "s1", "cc3")],
                troops(run.at(275).produced),
                troops(run.at(420).produced),
            ]
        )
    lines.extend(
        [
            table(
                ["Change", "Natural", "Rax 2", "Factory", "Starport", "Third", "4:35", "7:00"], rows
            ),
            "",
        ]
    )
    if public:
        lines.extend([check_public(), ""])
    rows = []
    for s in p.steps:
        uid = s.uid
        rec = r.actions[uid]
        auto = a.actions[uid]
        rows.append(
            [
                p.describe(s),
                stamp(TIMES[uid]),
                stamp(rec.at),
                f"{rec.at - TIMES[uid]:+.1f}s",
                stamp(auto.at),
                f"{auto.at - TIMES[uid]:+.1f}s",
                auto.reason,
            ]
        )
    lines.extend(
        [
            "## Starts",
            "",
            table(
                [
                    "Priority",
                    "Replay",
                    "Reconstruction",
                    "Difference",
                    "Automatic",
                    "Difference",
                    "Last constraint",
                ],
                rows,
            ),
            "",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--public", action="store_true", help="Fetch three pinned public replays for comparison"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    text = report(args.public)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    plan = byun_plan()
    timings = []
    for _ in range(50):
        t = perf_counter()
        simulate(plan)
        timings.append((perf_counter() - t) * 1000)
    print(
        f"50 automatic forecasts, median {median(timings):.1f} ms, p95 {sorted(timings)[47]:.1f} ms"
    )
