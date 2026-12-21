"""Read-only opening diagnostics. This module cannot launch SC2 or issue verification."""

from bisect import bisect_right
from collections import Counter, defaultdict
from typing import NamedTuple

from companion.opponents.moves import dispatch_time, objective
from companion.opponents.rules import PRODUCER, SUPPLIERS, facing, legacy_cyclones
from companion.opponents.tracker import BASES, FPS, GAS, STARTS
from tools.queenbot_combat import FirstWave
from tools.queenbot_opening import MORPH_FROM, SUPPLY, Opening, orient
from tools.queenbot_replay import FOUNDATIONS

from .dependencies import requires
from .ling_bane import committed_build
from .natural_bust import natural_wave
from .schedule import (
    Order,
    cyclone_labs,
    cyclone_overflow,
    handoff_reason,
    preserve_build_order,
    purchase_blocker,
    supply_priority,
)

# Boundary tests only. In game we always read costs from the actual client.
SPACE = {
    **SUPPLY,
    "SCV": 1,
    "MARINE": 1,
    "REAPER": 1,
    "SIEGETANK": 3,
    "THOR": 6,
    "BATTLECRUISER": 6,
    "TEMPEST": 4,
    "HELLION": 2,
    "MEDIVAC": 2,
    "CYCLONE": 3,
    "MARAUDER": 2,
    "WIDOWMINE": 2,
    "VIKINGFIGHTER": 2,
    "RAVEN": 2,
    "BANSHEE": 3,
    "PROBE": 1,
    "STALKER": 2,
    "ADEPT": 2,
    "ZEALOT": 2,
    "SENTRY": 2,
    "ORACLE": 3,
    "OBSERVER": 1,
    "PHOENIX": 2,
    "IMMORTAL": 4,
    "WARPPRISM": 2,
}


class Price(NamedTuple):
    minerals: int
    vespene: int


def zerg_attack(plan):
    """Describe the ordinary opening controller and its inputs, without predicting contact."""
    move = plan.get("move") or {}
    intent = objective(plan)
    goals = plan["goals"]
    products = Counter()
    for goal in goals:
        products[goal["kind"]] += goal["count"]
    result = {
        "intent": intent,
        "controller": None,
        "selection": move.get("group"),
        "dispatch_from": dispatch_time(plan),
        "last_drone": max((g["end"] for g in goals if g["kind"] == "DRONE"), default=None),
        "ling_births": products["ZERGLING"],
        "bane_morphs": products["BANELING"],
        "transport_morphs": products["OVERLORDTRANSPORT"],
        "networks": products["NYDUSNETWORK"],
        "natural_bust_eligible": natural_wave(plan) is not None,
    }
    if intent == "speed":
        result["controller"] = "LingBaneAllIn" if committed_build(plan) else "GroundSquad"
    elif intent in {"roach", "mutalisk"}:
        wave = FirstWave(
            Opening(orient(plan, plan["origin"])).jobs,
            dispatch=result["dispatch_from"],
            prefer_air=intent == "mutalisk",
            through=move.get("loop"),
        )
        result["controller"] = "FirstWave"
        result["wave_jobs"] = dict(Counter(j.kind for j in wave.jobs))
        result["reserved_roaches"] = wave.reserve
    return result


def tracker_samples(game, pid):
    """Sparse source observations. A low balance can be *after* a purchase."""
    return [
        {
            "loop": e.frame,
            "cap": e.food_made,
            "supply": e.food_used,
            "minerals": e.minerals_current,
            "gas": e.vespene_current,
        }
        for e in game.tracker_events
        if e.name == "PlayerStatsEvent" and e.pid == pid and e.frame <= 450 * FPS
    ]


def producer_kind(kind, operation):
    """Source tags survive a lift, an Orbital upgrade or a Gateway conversion."""
    if operation == "train":
        return PRODUCER[kind]
    if operation == "addon":
        return kind.removesuffix("TECHLAB").removesuffix("REACTOR")
    if operation == "morph":
        return {"ORBITALCOMMAND": "COMMANDCENTER", "WARPGATE": "GATEWAY"}.get(kind)
    if operation == "land":
        return "COMMANDCENTER" if kind == "ORBITALCOMMAND" else kind
    return None


def graph(plan, prices):
    """Check producers and tech. Estimated training overlaps are diagnostic only."""
    race = plan["race"]
    first = dict.fromkeys(STARTS[race], 0)
    sources = {plan.get("main"): next(k for k in STARTS[race] if k in BASES)}
    count = Counter(STARTS[race])
    queue = defaultdict(list)
    issues, overlaps, early = [], 0, 0
    legacy = legacy_cyclones(plan)
    for index, g in enumerate(plan["goals"], 1):
        kind, op = g["kind"], g.get("op")
        if op == "build":
            sources[g["tag"]] = kind
        if expected := producer_kind(kind, op):
            tag = g.get("producer")
            if not tag or tag not in sources:
                issues.append([index, kind, "missing producer"])
            elif sources[tag] != expected:
                issues.append([index, kind, f"producer is {sources[tag]}, expected {expected}"])
            elif op == "train":
                queue[tag] = [end for end in queue[tag] if end > g["start"] + 2]
                overlaps += bool(queue[tag])
                queue[tag].append(g["end"])
        if op != "land":
            for need in requires(kind, op):
                if need == "TECHLAB" and legacy and kind == "CYCLONE":
                    continue
                # A Terran producer may inherit another building's Tech Lab.
                if need.endswith("TECHLAB"):
                    need = "TECHLAB"
                if need not in first:
                    issues.append([index, kind, need])
                elif first[need] > g["start"] + 2:
                    early += 1
            if prices.get(kind, (0, 0))[1] and not any(gas in first for gas in GAS):
                issues.append([index, kind, "gas"])
            if parent := MORPH_FROM.get(kind):
                count[parent] -= 1
                if count[parent] < 0:
                    issues.append([index, kind, parent])
            count[kind] += g["count"]
            first.setdefault(kind, g["end"])
            if kind.endswith("TECHLAB"):
                first.setdefault("TECHLAB", g["end"])
    return {"missing": issues, "queue_overlaps": overlaps, "early_dependencies": early}


def decision_checks(plan, samples=(), prices=None):
    """Exercise scheduling on the source timeline and on deliberately blocked inputs.

    Each prefix assumes the earlier *source* events. No state is predicted,
    and neither a requested command nor a resource balance proves a completion.
    """
    prices = prices or {}
    zerg = plan["race"] == "Zerg"
    book = Opening(orient(plan, plan["origin"])) if zerg else None
    if zerg:
        jobs = book.jobs
    else:
        jobs = [Order(i, **g) for i, g in enumerate(facing(plan, plan["origin"]), 1)]
    counts = Counter()
    loops = [e["loop"] for e in samples]
    if loops != sorted(loops):
        raise ValueError("Observations out of order.")
    findings = graph(plan, prices)
    if legacy_cyclones(plan):
        labs, extra = cyclone_labs(jobs)
        counts["legacy_labs"] = len(labs) + len(extra)
        counts["support_factory"] = int(cyclone_overflow(jobs) is not None)
    if zerg:
        if not book.blocked(plan["cutoff"] + round(66 * FPS)):
            raise ValueError("No Zerg stall recovery.")
    else:
        end = max(j.end for j in jobs)
        deadline = end + round(90 * FPS)
        if handoff_reason(deadline, 0, deadline, jobs) != "deadline":
            raise ValueError("No production deadline.")
    for j in jobs:
        at = j.goal.start if zerg else j.start
        # The replay provides the previous completions. No following job is
        # made available early to satisfy a prerequisite.
        for prev in jobs[: j.index - 1]:
            end = prev.goal.end if zerg else prev.end
            if end <= at:
                prev.done = end
        counts["steps"] += 1
        sample = bisect_right(loops, at) - 1
        state = samples[sample] if sample >= 0 and at - loops[sample] <= 12 * FPS else None
        if state is not None:
            counts["sampled"] += 1
            left = state["cap"] - state["supply"]
            if j.kind in SPACE and left < SPACE[j.kind]:
                counts["tight_supply"] += 1
            if j.kind in prices and (zerg or j.op != "land"):
                price = Price(*prices[j.kind])
                counts["priced"] += 1
                if zerg:
                    lead = 75 if j.kind == "HATCHERY" else 0
                    if price.vespene > state["gas"]:
                        counts["low_gas"] += 1
                    elif price.minerals > state["minerals"] + lead:
                        counts["low_minerals"] += 1
                else:
                    reason = purchase_blocker(
                        j,
                        price,
                        state["minerals"],
                        state["gas"],
                        left,
                        lambda kind: SPACE.get(kind, 0),
                        lambda _: True,
                    )
                    if reason:
                        counts["low_" + reason] += 1
        if zerg:
            if j.kind in SUPPLY:
                offered = next(book.due(at, supply_blocked=True), None)
                if offered and offered.kind == "OVERLORD":
                    counts["accelerate_supply"] += 1
                elif book.needs_extra_overlord(0, 40):
                    counts["extra_supply"] += 1
            if j.kind in FOUNDATIONS and not j.goal.site:
                raise ValueError("Missing foundation site.")
        elif j.op in {"train", "warp"}:
            blocked, supply = supply_priority(
                jobs, SUPPLIERS[plan["race"]], 0, 40, at, lambda kind: SPACE.get(kind, 1)
            )
            if blocked and not supply:
                counts["extra_supply"] += 1
            elif supply:
                if supply.index < j.index or supply.issued is not None:
                    raise ValueError("Tried to order the same supply provider twice.")
                name = (
                    "hold_supply" if preserve_build_order(supply, jobs, at) else "accelerate_supply"
                )
                counts[name] += 1
        j.issued = j.started = at
    return {**findings, **counts}
