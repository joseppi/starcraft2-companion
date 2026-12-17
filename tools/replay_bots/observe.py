"""Replay a private review's own-unit changes through the current observers.

Run with the private worker interpreter. The comparison never joins a game,
issues orders, grades matches or installs tickets. Saved commands identify
pending jobs. Only unit state and upgrades may produce observations.
"""

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

EVENTS = {
    "initial",
    "opening",
    "raw",
    "producer",
    "upgrade",
    "deaths",
    "issued",
    "retry",
    "support_order",
    "extra_gas_order",
    "extra_supply_order",
    "handoff",
    "product",
    "foundation",
}


def inputs(folder, side, *, trace=None):
    from companion.opponents.tracker import standard_economy

    plan = json.loads((folder / "plan.json").read_bytes())
    original = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if trace is None:
        trace = (folder / "events.jsonl").read_bytes()
    if sha256(original).hexdigest() != side["plan"] or sha256(trace).hexdigest() != side["trace"]:
        raise ValueError("The opening or observations changed. Review the recording again.")
    if plan.get("custom") or plan["race"] != side["race"]:
        raise ValueError("Expected the reviewed replay participant.")
    events = []
    end = None
    for row in map(json.loads, trace.splitlines()):
        loop = row["loop"]
        if end is not None and loop > end:
            break
        if row["event"] in EVENTS:
            if events and events[-1]["loop"] > loop:
                raise ValueError("Nonchronological observations.")
            events.append(row)
        if row["event"] == "handoff":
            # The worker may write raw evidence after the callback in this same frame.
            end = loop
    first = next((e for e in events if e["event"] == "initial"), None)
    if first is None or first["spawn"] not in (plan["origin"], plan["other"]):
        raise ValueError("Missing or invalid starting observation.")
    units = defaultdict(set)
    for e in events:
        if e["event"] == "raw" and e["loop"] == first["loop"]:
            units[e["kind"]].add(e["tag"])
    if first["race"] != plan["race"] or not standard_economy(plan["race"], units):
        raise ValueError("Expected a complete 12-worker opening observation.")
    return plan, events


def pending_order(controller, jobs, event, zerg):
    """Populate only dispatch metadata. Never use a saved completion as input."""
    op = event["event"]
    loop = event["loop"]
    if op in ("issued", "retry") and event["step"]:
        job = jobs[event["step"] - 1]
        if op == "issued":
            if zerg:
                job.assign(loop, event["actor"], event.get("target"))
            else:
                job.actor, job.issued, job.target = event["actor"], loop, event.get("target")
        elif zerg:
            job.release(loop)
        else:
            controller.retry(job, loop)
    elif zerg and op == "extra_gas_order":
        controller.extra_gas.site = tuple(event["site"])
    elif not zerg and op == "support_order" and controller.support:
        controller.support.issued = loop
        controller.support.target = event["site"]
    elif not zerg and op == "extra_supply_order":
        controller.extra_supply = SimpleNamespace(target=event["site"])


def replay(plan, events, *, commands_only=False):
    from sc2.game_data import Cost
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId
    from sc2.position import Point2

    from companion.opponents.tracker import BASES
    from tools.queenbot_ares import ReplayOpening
    from tools.replay_bots.production import Production

    def unit(row):
        return SimpleNamespace(
            tag=row["tag"],
            type_id=UnitTypeId[row["kind"]],
            is_hallucination=False,
            is_ready=row["ready"],
            build_progress=int(row["ready"]),
            position=Point2(row["xy"]),
            orders=(),
            _proto=SimpleNamespace(orders=()),
        )

    first = next(e for e in events if e["event"] == "initial")
    start = first["loop"]
    own = [unit(e) for e in events if e["event"] == "raw" and e["loop"] == start]
    live = {u.tag: u for u in own}
    opening = next(e for e in events if e["event"] == "opening")
    costs = {k: Cost(*v) for k, v in opening["costs"].items()}
    enemy = plan["origin"] if first["spawn"] == plan["other"] else plan["other"]
    ai = SimpleNamespace(
        start_location=Point2(first["spawn"]),
        enemy_start_locations=[Point2(enemy)],
        expansion_locations_list=[],
        state=SimpleNamespace(game_loop=start, upgrades=set()),
        all_own_units=own,
        unit_tag_dict=live,
        townhalls=SimpleNamespace(first=next(u for u in own if u.type_id.name in BASES)),
        workers=[u for u in own if u.type_id.name in {"PROBE", "SCV", "DRONE"}],
        build_order_runner=SimpleNamespace(build_completed=False, build_step=0),
        scout_manager=SimpleNamespace(_morph_overseer=None),
        game_data=SimpleNamespace(
            units={
                UnitTypeId[k].value: SimpleNamespace(cost=v)
                for k, v in costs.items()
                if k in UnitTypeId.__members__
            }
        ),
        calculate_cost=lambda key: costs[key.name],
    )
    observed = []

    def emit(event, **values):
        if event in ("foundation", "product") and values["step"]:
            observed.append(dict(loop=ai.state.game_loop, event=event, **values))

    zerg = plan["race"] == "Zerg"
    controller = (ReplayOpening if zerg else Production)(ai, plan, emit)
    jobs = controller.book.jobs if zerg else controller.jobs
    for loop, rows in groupby(events, key=lambda e: e["loop"]):
        batch = list(rows)
        ai.state.game_loop = loop
        changes = []
        if not commands_only:
            for e in batch:
                if e["event"] == "raw" and loop != start:
                    obj = unit(e)
                    live[obj.tag] = obj
                    changes.append(obj)
                elif e["event"] == "upgrade" and e["kind"] in UpgradeId.__members__:
                    ai.state.upgrades.add(UpgradeId[e["kind"]])
                elif e["event"] == "deaths":
                    for tag in e["tags"]:
                        live.pop(tag, None)
            # Queue snapshots precede raw events in some logs. Apply them after births.
            for e in batch:
                if e["event"] == "producer" and e["tag"] in live:
                    actor = live[e["tag"]]
                    actor._proto.orders = range(e["queued"])
                    actor.position = Point2(e["xy"])
                    actor.type_id = UnitTypeId[e["kind"]]
        ai.all_own_units = changes
        if zerg:
            controller.observe()
        else:
            controller.observe(loop)
        for e in batch:
            if e["event"] == "handoff":
                return observed
            pending_order(controller, jobs, e, zerg)
    return observed


def compare(plan, events, observed, control):
    """Compare tag, frame and exact site, reporting same-product reassignments separately."""
    expected = [
        e
        for e in events
        if e["event"] in ("product", "foundation")
        and e["step"]
        and plan["goals"][e["step"] - 1].get("op") != "land"
    ]
    result = {
        "command_only_credits": len(control),
        "queue_samples": sum(e["event"] == "producer" for e in events),
        "excluded_landings": sum(g.get("op") == "land" for g in plan["goals"]),
    }
    for kind in ("product", "foundation"):

        def counts(rows, *, with_step, event=kind):
            return Counter(
                (
                    e["kind"],
                    e["tag"],
                    e["loop"],
                    tuple(e["site"]) if event == "foundation" else None,
                    e["step"] if with_step else None,
                )
                for e in rows
                if e["event"] == event
            )

        saved, seen = (counts(group, with_step=False) for group in (expected, observed))
        original, assigned = (counts(group, with_step=True) for group in (expected, observed))
        result[kind] = {
            "expected": saved.total(),
            "matched": (saved & seen).total(),
            "additional": (seen - saved).total(),
            "same_step": (original & assigned).total(),
            "missing_steps": sorted(key[-1] for key in (original - assigned).elements()),
            "unexpected_steps": sorted(key[-1] for key in (assigned - original).elements()),
        }
    return result


def squad_state(events):
    """Rebuild the friendly roster at the recorded selection, even after handoff."""
    units = {}
    upgrades = set()
    wave = None
    last = -1
    for row in events:
        if wave and row["loop"] > wave["loop"]:
            break
        if row["loop"] < last:
            raise ValueError("Nonchronological squad observations.")
        last = row["loop"]
        event = row["event"]
        if event == "wave" and wave is None:
            # Raw observations for this exact loop can follow the decision.
            wave = row
        elif event == "raw":
            units[row["tag"]] = dict(row)
        elif event == "positions":
            for tag, _, x, y, *_ in row["units"]:
                if tag in units:
                    units[tag]["xy"] = (x, y)
        elif event == "deaths":
            for tag in row["tags"]:
                units.pop(tag, None)
        elif event == "upgrade":
            upgrades.add(row["kind"])
    return wave, units, upgrades


def squad_choice(plan, start, observed, trace):
    """Run current selection on an earlier observation. No orders or tactical prediction."""
    from sc2.units import Units

    from companion.opponents.moves import dispatch_time, objective
    from tools.queenbot_combat import FirstWave
    from tools.queenbot_opening import Opening, orient
    from tools.replay_bots.tactics import Movement, Point2, U, UpgradeId

    intent = objective(plan)
    if not intent or intent == "proxy":
        return None
    wave, units, upgrades = squad_state(map(json.loads, trace.splitlines()))
    if not wave:
        return {"intent": intent, "loop": None}
    loop = wave["loop"]
    roster = [
        SimpleNamespace(
            tag=tag,
            type_id=U[row["kind"]],
            position=Point2(row["xy"]),
            is_ready=row["ready"],
            is_hallucination=False,
        )
        for tag, row in units.items()
    ]
    move = plan.get("move") or {}
    if intent in {"roach", "mutalisk"}:
        book = Opening(orient(plan, start))
        for obj in observed:
            if obj["event"] == "product" and obj["loop"] <= loop:
                job = book.jobs[obj["step"] - 1]
                job.tag, job.done = obj["tag"], obj["loop"]
        group = FirstWave(
            book.jobs,
            dispatch=dispatch_time(plan),
            prefer_air=intent == "mutalisk",
            through=move.get("loop"),
        )
        group.launch(loop, roster, home=start)
        chosen = group.tags
    else:
        enemy = plan["other"] if start == plan["origin"] else plan["origin"]
        tech = {UpgradeId[k] for k in upgrades if k in UpgradeId.__members__}
        ai = SimpleNamespace(
            start_location=Point2(start),
            enemy_start_locations=[Point2(enemy)],
            state=SimpleNamespace(game_loop=loop, upgrades=tech),
        )
        ai.units = Units(roster, ai)
        movement = Movement(ai, plan, None)
        chosen = {u.tag for u in movement.squad(wave.get("rally"))} if movement.ready() else set()
    recorded = set(wave["tags"])
    return {
        "intent": intent,
        "loop": loop,
        "source_selection": move.get("group"),
        "recorded": dict(Counter(units.get(t, {}).get("kind", "UNKNOWN") for t in recorded)),
        "current": dict(Counter(units[t]["kind"] for t in chosen)),
        "same_tags": recorded == chosen,
        "overlap": len(recorded & chosen),
    }


def compare_side(folder, side, *, squads=False):
    trace = (folder / "events.jsonl").read_bytes() if squads else None
    plan, events = inputs(folder, side, trace=trace)
    observed = replay(plan, events)
    result = compare(plan, events, observed, replay(plan, events, commands_only=True))
    if squads:
        start = next(e["spawn"] for e in events if e["event"] == "initial")
        result["squad"] = squad_choice(plan, start, observed, trace)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("review", type=Path, help="Local JSONL from tools.replay_bots.review")
    parser.add_argument("--squads", action="store_true", help="Compare first attack selections")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(Path(sys.prefix).resolve().parent), str(root)]
    os.environ.update(SC2PATH=str(root / "no-auto-start"), LOGURU_LEVEL="WARNING")
    checked = 0
    failed = False
    with args.review.open(encoding="utf-8-sig") as source:
        for record in map(json.loads, source):
            for side in record.get("historical", ()):
                if "confirmed" not in side:
                    continue
                folder = Path(record["attempt"]) / str(side["slot"])
                result = {"side": str(folder), "race": side["race"]}
                try:
                    result.update(compare_side(folder, side, squads=args.squads))
                    failed |= bool(result["command_only_credits"]) or any(
                        result[k]["matched"] != result[k]["expected"] or result[k]["additional"]
                        for k in ("product", "foundation")
                    )
                    checked += 1
                except (OSError, KeyError, ValueError, TypeError, IndexError, StopIteration) as exc:
                    result["error"] = str(exc) or "Incomplete observation trace."
                    failed = True
                print(json.dumps(result), flush=True)
    return int(failed or not checked)


if __name__ == "__main__":
    raise SystemExit(main())
