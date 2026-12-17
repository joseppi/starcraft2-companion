"""Production requirements used by offline diagnostics and opening recovery."""

from math import dist

from companion.opponents.rules import ADVANCED_TRAIN, LAB, PRODUCER, RESEARCH, RESEARCH_TECH
from companion.opponents.tracker import GAS, structure_kind
from companion.opponents.zerg import REQUIRES

TECH = {
    **REQUIRES,
    **RESEARCH_TECH,
    "BARRACKS": "SUPPLYDEPOT",
    "FACTORY": "BARRACKS",
    "STARPORT": "FACTORY",
    "ARMORY": "FACTORY",
    "FUSIONCORE": "STARPORT",
    **{kind: tech for kind, (_, tech) in ADVANCED_TRAIN.items()},
    "ORBITALCOMMAND": "BARRACKS",
    "BUNKER": "BARRACKS",
    "GATEWAY": "PYLON",
    "CYBERNETICSCORE": "GATEWAY",
    "ADEPT": "CYBERNETICSCORE",
    "STALKER": "CYBERNETICSCORE",
    "SENTRY": "CYBERNETICSCORE",
    "ROBOTICSFACILITY": "CYBERNETICSCORE",
    "STARGATE": "CYBERNETICSCORE",
    "FLEETBEACON": "STARGATE",
    "TWILIGHTCOUNCIL": "CYBERNETICSCORE",
    "WARPGATE": "WARPGATERESEARCH",
}


def requires(kind, operation):
    if tech := TECH.get(kind):
        yield tech
    if operation == "train":
        yield PRODUCER[kind]
    elif operation == "warp":
        yield "WARPGATE"
    elif operation == "research":
        yield RESEARCH[kind][0]
    elif operation == "addon":
        yield kind.removesuffix("TECHLAB").removesuffix("REACTOR")
    if kind in LAB:
        yield "TECHLAB"


def dependencies(jobs, structures, gas, costs):
    """Kinds still needed by unfinished steps, considering surviving producers."""
    present = {
        structure_kind(s.type_id.name.removesuffix("FLYING")).removesuffix("LOWERED")
        for s in structures
    }
    if "WARPGATE" in present:
        present.add("GATEWAY")
    if any(k.endswith("TECHLAB") for k in present):
        present.add("TECHLAB")
    todo = [j for j in jobs if j.done is None]
    needs = {k for j in todo for k in requires(j.kind, getattr(j, "op", None))}
    if any(getattr(j, "op", None) == "warp" for j in todo):
        needs.add("GATEWAY")
    if sum(costs[j.kind].vespene for j in todo if j.kind in costs) > gas and not present & GAS:
        needs.update(GAS)
    # A missing dependency can itself have lost a prerequisite.
    missing = set()
    while needs:
        kind = needs.pop()
        if kind in present or kind in missing:
            continue
        missing.add(kind)
        if kind in TECH:
            needs.add(TECH[kind])
    return missing


def replacements(ai, jobs, costs, recovered, powered_by):
    """Reopen at most two prior paid steps, each once, on observed death only."""
    dead = ai.state.dead_units
    if not dead or len(recovered) >= 2 or all(j.done is not None for j in jobs):
        return
    needed = dependencies(jobs, ai.structures, ai.vespene, costs)
    pinned = {
        j.producer
        for j in jobs
        if j.done is None and getattr(j, "op", None) in {"addon", "land", "morph"}
    }
    for i, job in enumerate(jobs):
        actual = getattr(job, "actual", job.tag)
        if job.done is None or actual not in dead or i in recovered:
            continue
        kind = job.kind
        if kind in {"NEXUS", "COMMANDCENTER", "HATCHERY"}:
            continue
        if getattr(job, "op", "build") not in {"build", "addon"}:
            continue
        if not hasattr(job, "op") and kind not in {*TECH.values(), "EXTRACTOR"}:
            continue
        essential = kind in needed or (kind.endswith("TECHLAB") and "TECHLAB" in needed)
        if kind == "PYLON":
            essential |= any(n == i and jobs[k].done is None for k, n in powered_by.items()) or any(
                s.is_ready and not s.is_powered and dist(s.position, job.target) <= 6.5
                for s in ai.structures
                if s.type_id.name not in {"NEXUS", "PYLON", "ASSIMILATOR"}
            )
        if essential or job.tag in pinned:
            recovered.add(i)
            yield job, actual
            if len(recovered) >= 2:
                return
