"""Translate a manual opening into temporary priorities, without replacing the saved format."""

from collections import defaultdict, deque
from math import ceil

from ..model import BYUN, Build, Cue
from .engine import simulate
from .reference import byun_plan, make_cue
from .spec import (
    ACTIONS,
    ADDONS,
    CC,
    LOOPS,
    MAIN,
    MOVES,
    PRODUCERS,
    RESEARCH,
    Order,
    Plan,
    Queue,
    Step,
)


def reference_steps(cues):
    """Match the two ByuN exports, including the swap omitted by the timed table."""
    plan = byun_plan()
    names = plan.names()
    available = defaultdict(deque)
    for step in plan.steps:
        cue = make_cue(step, names, 0)
        available[cue.structure, cue.parent].append(step)
    steps = []
    for cue in cues:
        matches = available[cue.structure, cue.parent]
        if not matches:
            return None
        step = matches.popleft()
        if cue.parent_id and cue.parent_id != make_cue(step, names, 0).parent_id:
            return None
        steps.append(step)
    ids = {s.uid for s in steps}
    if not {"r1", "r2", "rr", "rl", "s1", "fr", "fl"} <= ids:
        return None
    if "swap" not in ids:
        # The Starport takes the Factory Reactor before the Factory can add its Lab.
        positions = {s.uid: i for i, s in enumerate(steps)}
        after = max(positions["fr"], positions["s1"], positions.get("d4", -1))
        slot = min(after + 1, positions["fl"])
        steps.insert(slot, available["Swap", "Factory"].popleft())
    plan.steps = steps
    plan.queues = {k: v for k, v in plan.queues.items() if k == MAIN or k in ids}
    return plan, [s for s in steps if s.uid in ids]


def imported_steps(cues):
    plan = Plan(queues={MAIN: Queue(orders=[Order(unit="SCV")], repeat=True)})
    steps = []
    sites = defaultdict(list, {CC: [MAIN]})
    attached = {}
    last_research = {}
    bases = 0

    def producer(kind, number=""):
        options = sites[kind]
        if not options:
            return ""
        if number:
            return next((uid for n, uid in enumerate(options, 1) if number == f"#{n}"), "")
        return next((uid for uid in options if not attached.get(uid)), options[0])

    for i, cue in enumerate(cues):
        kind = cue.structure
        if kind not in ACTIONS:
            raise ValueError(f"{kind} has no planner cost yet. Edit its time manually.")
        step = Step(uid=str(i), kind=kind)
        if kind == "Orbital Command":
            if bases >= len(sites[CC]):
                raise ValueError("Orbital Command needs another Command Center first.")
            step.owner = sites[CC][bases]
            bases += 1
        elif kind in (*ADDONS, *MOVES):
            number, _, dest = cue.parent_id.partition(" ↔ ")
            step.owner = producer(cue.parent, number)
            if not step.owner:
                parent = f"{cue.parent} {number}".strip()
                raise ValueError(f"{kind} needs {parent} first.")
            if kind == "Swap":
                step.target = next((uid for uid, name in plan.names().items() if name == dest), "")
                if not step.target:
                    raise ValueError("Swap needs a second production building.")
                attached[step.owner], attached[step.target] = (
                    attached.get(step.target),
                    attached.get(step.owner),
                )
            elif kind == "Lift & land":
                attached.pop(step.owner, None)
            else:
                if attached.get(step.owner):
                    # Imports commonly omit lifting off an earlier attachment.
                    plan.insert(len(plan.steps), Step(kind="Lift & land", owner=step.owner))
                attached[step.owner] = kind
        elif kind in RESEARCH:
            facility = RESEARCH[kind][0]
            options = sites[facility]
            if not options:
                raise ValueError(f"{kind} needs {facility} first.")

            def last_used(uid):
                return last_research.get(uid, -1)

            step.owner = min(options, key=last_used)
            if facility in PRODUCERS:
                lab = next((uid for uid, addon in attached.items() if addon == "Tech Lab"), "")
                own_labs = [uid for uid in options if attached.get(uid) == "Tech Lab"]
                if own_labs:
                    step.owner = min(own_labs, key=last_used)
                elif lab:
                    # An imported lab can be built by a different producer and handed over.
                    plan.insert(len(plan.steps), Step(kind="Swap", owner=lab, target=step.owner))
                    attached[lab], attached[step.owner] = attached.get(step.owner), "Tech Lab"
            last_research[step.owner] = i
        plan.insert(len(plan.steps), step)
        sites[kind].append(step.uid)
        steps.append(step)
    return plan, steps


def reorder(build: Build, source: int, target: int) -> tuple[list[Cue], int]:
    """Compute a complete candidate before changing any part of the Review draft."""
    cues = [c.model_copy() for c in build.cues]
    moved = cues[source]
    if not moved.enabled or not cues[target].enabled:
        raise ValueError("Use enabled rows for both ends of a move.")
    first, last = sorted((source, target))
    cues.insert(target, cues.pop(source))
    active = [c for i, c in enumerate(cues) if c.enabled and (i <= last or c.at < build.cutoff)]
    start = sum(c.enabled for c in cues[:first])
    reference = reference_steps(active) if build.origin == BYUN else None
    plan, steps = reference or imported_steps(active)
    # Keep exact replay values above the edit. The economy still needs to see these
    # purchases and must not spend their resources earlier than the original start.
    earliest = {
        s.uid: ceil(c.at * LOOPS - 1e-8) for c, s in zip(active[:start], steps[:start], strict=True)
    }
    forecast = simulate(plan, earliest=earliest)
    if forecast.blocked:
        uid, reason = next(iter(forecast.blocked.items()))
        name = plan.names()[uid]
        if reason.startswith("Needs "):
            raise ValueError(f"{name} needs {reason[6:].removesuffix(' first')} first.")
        raise ValueError(f"{name} cannot start before 7:00. {reason}.")
    for cue, step in zip(active[start:], steps[start:], strict=True):
        action = forecast.actions[step.uid]
        cue.at, cue.supply = action.at, action.supply
    cues.sort(key=lambda c: c.at)
    for order, cue in enumerate(cues):
        cue.order = order
    return cues, moved.order
