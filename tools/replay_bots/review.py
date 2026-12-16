"""Re-score saved private matches and check scheduling against recorded observations.

Read only the requested attempt folders. No SC2, installed worker, or current
verification badge is needed. A score describes its original recording only.
"""

import argparse
import json
from collections import Counter
from hashlib import sha256
from math import dist
from pathlib import Path

from companion.opponents.rules import SUPPLIERS, facing
from companion.opponents.tracker import FPS
from tools.queenbot_combat import WINDOW
from tools.queenbot_opening import SUPPLY, Opening, orient

from . import measure, offline
from .schedule import (
    Order,
    handoff_reason,
    only_construction_left,
    purchase_blocker,
    supply_priority,
)


def resource_blocker(job, price, sample, left, zerg):
    """Probe the next due cost. Samples cannot establish tech readiness or reservations."""
    if zerg:
        if price.vespene > sample["gas"]:
            return "gas"
        if offline.SPACE.get(job.kind, 0) > max(left, 0):
            return "supply"
        lead = 75 if job.kind == "HATCHERY" else 0
        return "minerals" if price.minerals > sample["minerals"] + lead else None
    return purchase_blocker(
        job,
        price,
        sample["minerals"],
        sample["gas"],
        left,
        lambda k: offline.SPACE.get(k, 0),
        lambda _: True,
    )


def observations(plan, score, events):
    """Reconstruct pending work from the log. Only the scorer establishes completions."""
    zerg = plan["race"] == "Zerg"
    if zerg:
        book = Opening(orient(plan, score["spawn"]))
        jobs = book.jobs
    else:
        jobs = [Order(i, **g) for i, g in enumerate(facing(plan, score["spawn"]), 1)]
    deadline = max(g["end"] for g in plan["goals"]) + round(90 * FPS)
    completed = {g["step"]: round(g["actual"] * FPS) for g in score["goals"] if g["confirmed"]}
    sites = {s["step"]: s for s in score["sites"] + score["pads"] + score["warps"] if s["placed"]}
    prices = {}
    counts = Counter()
    latest = 0
    previous = -1
    # Compare observations through handoff, even if a final economy sample
    # appears just after the handoff event on the same game loop.
    for event in events:
        loop, kind = event["loop"], event["event"]
        if loop < previous:
            raise ValueError("Observations out of order.")
        previous = loop
        if score["handoff"] is not None and loop > round(score["handoff"] * FPS):
            break
        if kind == "opening":
            prices = event.get("costs", {})
        step = event.get("step")
        if step and 1 <= step <= len(jobs):
            job = jobs[step - 1]
            if kind == "issued":
                job.issued = loop
            elif kind == "retry":
                counts["retries"] += 1
                job.issued = job.started = None
                if zerg:
                    job.tag = None
                else:
                    job.actual = None
            elif kind == "foundation" and step in sites:
                site = sites[step]
                if site.get("loop", loop) == loop and tuple(site["xy"]) == tuple(event["site"]):
                    job.started = latest = loop
                    if zerg:
                        job.tag = event["tag"]
                    else:
                        job.actual = event["tag"]
        if kind != "economy":
            continue
        for job in jobs:
            at = completed.get(job.index)
            if job.done is None and at is not None and at <= loop:
                job.done = at
                if zerg:
                    book.completed += 1
                if job.issued is None:
                    job.issued = at
                latest = max(latest, at)
        counts["samples"] += 1
        left = event["cap"] - event["supply"]
        counts["at_cap"] += left <= 0
        counts["training_window"] += only_construction_left(loop, plan["cutoff"], jobs, zerg=zerg)
        if zerg:
            book.last_progress = latest
            counts["stall_or_deadline"] += not book.complete and (
                book.blocked(loop) or loop >= deadline
            )
            blocked = any(SUPPLY.get(j.kind, 0) > max(0, left) for j in book.due(loop))
            due = next(book.due(loop, supply_blocked=blocked), None)
            counts["supply_candidate"] += bool(blocked and due and due.kind == "OVERLORD")
        else:
            counts["stall_or_deadline"] += handoff_reason(loop, latest, deadline, jobs) in (
                "stall",
                "deadline",
            )
            blocked, supply = supply_priority(
                jobs,
                SUPPLIERS[plan["race"]],
                left,
                event["cap"],
                loop,
                lambda k: offline.SPACE.get(k, 1),
            )
            counts["supply_candidate"] += bool(blocked and supply)
            due = next((j for j in jobs if j.waiting and j.start <= loop), None)
        if due and due.kind in prices and (zerg or due.op != "land"):
            counts["priced"] += 1
            reason = resource_blocker(due, offline.Price(*prices[due.kind]), event, left, zerg)
            if reason:
                counts["low_" + reason] += 1
    return dict(counts)


def movement(events, move):
    """Measure squad displacement separately from its dispatch or combat result."""
    if "started" not in move:
        return None
    wave = next((e for e in events if e["event"] == "wave"), None)
    if wave is None:
        raise ValueError("Missing group for recorded move.")
    release = round(move["started"] * FPS)
    samples = [
        e
        for e in events
        if e["event"] == "positions" and release - 4 * FPS <= e["loop"] < wave["loop"] + WINDOW
    ]
    group = set(wave["tags"])
    carriers = {
        tag
        for e in samples
        for tag, kind, *_, cargo in e["units"]
        if tag in group and kind in {"MEDIVAC", "WARPPRISM"} and group.intersection(cargo)
    }
    # Passengers disappear from the ground while aboard. Count only ships
    # observed carrying squad members on a transport mission.
    lead = carriers if move.get("loaded") else group
    origin = {}
    seen = set()
    moved = set()
    halfway = None
    for sample in samples:
        loop = sample["loop"]
        for tag, _, x, y, *_ in sample["units"]:
            if tag not in lead:
                continue
            if loop <= release or tag not in origin:
                origin[tag] = (x, y)
            if loop < release:
                continue
            seen.add(tag)
            if dist(origin[tag], (x, y)) >= 3:
                moved.add(tag)
        if halfway is None and lead and 2 * len(moved) >= len(lead):
            halfway = measure.seconds(loop)
    return {
        "compared_to": move["compared_to"],
        "lead": "transports" if move.get("loaded") else "army",
        "members": len(lead),
        "seen": len(seen),
        "moved": len(moved),
        "half_at": halfway,
        "delta": round(halfway - move["reference"], 2) if halfway is not None else None,
    }


def review(folder):
    """Require the exact two inputs, both recordings and normal game evidence."""
    folder = Path(folder)
    game = measure.load(folder / "result.json")
    if game["stage"] != "Complete":
        raise ValueError("Incomplete match. See the saved failure record.")
    if not game.get("recording") or not game.get("peer") or game["peer"] == game["recording"]:
        raise ValueError("Two independent recordings are required.")
    plans = measure.paired_inputs(folder, game)
    sides = []
    for slot, plan in enumerate(plans, 1):
        if game["passive"] == slot:
            continue
        score = measure.assess(folder, slot)
        side = {
            "slot": slot,
            "player": plan["player"],
            "race": plan["race"],
            "plan": game["plans"][slot - 1],
            "recorded_result": score["status"],
            "issues": score["issues"],
        }
        if "goals" in score:
            side.update(
                confirmed=score["confirmed"],
                queues=score["queues"],
                steps=score["total"],
                spawn=score["spawn"],
                handoff=score["handoff"],
                sustained=score["sustained"],
                milestone=score["timing"],
                departure=score["move"].get("launch_delta"),
                outliers=[g for g in score["goals"] if abs(g.get("delta", 0)) > 30],
            )
            trace = (folder / str(slot) / "events.jsonl").read_bytes()
            side["trace"] = sha256(trace).hexdigest()
            try:
                events = list(map(json.loads, trace.splitlines()))
                side["observations"] = observations(plan, score, events)
                side["movement"] = movement(events, score["move"])
                if not side["observations"].get("samples"):
                    side["diagnostic_error"] = "No recorded economy samples."
            except (KeyError, ValueError, TypeError, IndexError) as exc:
                side["diagnostic_error"] = str(exc)
        sides.append(side)
    return {
        "attempt": str(folder),
        "controller_at_start": game.get("controller"),
        "controller_at_exit": game.get("controller_after"),
        "step": game["step"],
        "passive": game["passive"],
        "historical": sides,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folders", type=Path, nargs="+", help="Saved games/<pair>/<attempt> folders"
    )
    failed = False
    for folder in parser.parse_args().folders:
        try:
            result = review(folder)
            failed |= any("diagnostic_error" in side for side in result["historical"])
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            result = {"attempt": str(folder), "error": str(exc)}
            failed = True
        print(json.dumps(result), flush=True)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
