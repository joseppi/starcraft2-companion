"""Recover missing 2016 tracker fields for the reviewed King Sejong replay only."""

from collections import defaultdict, deque
from copy import copy
from itertools import takewhile

from .tracker import LIMIT

PATCH = "3.7.1.47484"

# These command IDs are build-specific. Keep every other event as decoded.
COMMANDS = {
    4672: "BuildBarracksTechLab",
    4673: "BuildBarracksReactor",
    4736: "BuildFactoryTechLab",
    4737: "BuildFactoryReactor",
    5248: "ResearchStimpack",
    5249: "ResearchCombatShield",
    5824: "BuildHatchery",
    5826: "BuildExtractor",
    5827: "BuildSpawningPool",
    5828: "BuildEvolutionChamber",
    5834: "BuildBanelingNest",
    5888: "ResearchZergMeleeWeaponsLevel1",
    5891: "ResearchZergGroundArmorsLevel1",
    6017: "Researchoverlordspeed",
    6049: "EvolveMetabolicBoost",
}
EGG_PRODUCTS = {272: ("DRONE", 1), 384: ("ZERGLING", 2), 400: ("OVERLORD", 1)}


def matches(release, digest, arena):
    if release != PATCH:
        return False
    from companion.map_depot import REVIEWED
    from companion.planning.reference import GAME5_HASH

    return digest == GAME5_HASH and arena == REVIEWED[GAME5_HASH][1]


def terran(events, digest):
    """Match the reviewed per-building queues back to actual owned tags."""
    from companion.planning.producer_records import PRODUCTION

    sites = {
        (e.frame, e.unit_type_name.upper()): e.unit_id
        for e in events
        if e.name in ("UnitBornEvent", "UnitInitEvent") and e.control_pid == 1
    }
    # The exported queues end at 7:00. The same two occupied Barracks and
    # two Orbitals finish one more cycle before 7:30, at their recorded exits.
    tail = {
        895: ((9703, "Marine"), (9707, "Marine")),
        2466: ((9710, "Marine"),),
        0: ((9929, "SCV"),),
        2232: ((9932, "SCV"),),
    }
    links = defaultdict(deque)
    for row in PRODUCTION[digest, 1]:
        start = row["start"]
        tag = sites.get((start, row["kind"].replace(" ", "").upper()))
        for frame, name in (*row.get("births", ()), *tail.get(start, ())):
            links[frame, name.replace(" ", "").upper()].append(tag)
    return links


def zerg(events):
    """A consumed Egg and all its products share an exact loop, not always a tile."""
    larvae = set()
    lings = set()
    cocoons = {}
    eggs = {}
    reverted = {}
    exits = {}
    links = defaultdict(deque)
    for e in events:
        tag = getattr(e, "unit_id", None)
        if e.name in ("UnitBornEvent", "UnitInitEvent") and e.control_pid == 2:
            if e.unit_type_name == "Larva":
                larvae.add(tag)
            elif e.unit_type_name == "Zergling":
                lings.add(tag)
            elif e.unit_type_name == "Hatchery":
                x, y = e.location[:2]
                exits[x, y - 3] = tag
            elif e.unit_type_name == "Queen":
                links[e.frame, "QUEEN"].append(exits.get(tuple(e.location[:2])))
        elif e.name == "UnitTypeChangeEvent" and tag in larvae:
            if e.unit_type_name == "Egg":
                eggs[tag] = e.frame
            elif e.unit_type_name == "Larva" and tag in eggs:
                reverted[tag] = e.frame
        elif e.name == "UnitTypeChangeEvent" and tag in lings:
            if e.unit_type_name == "BanelingCocoon":
                cocoons[tag] = e.frame
            elif e.unit_type_name == "Zergling" and tag in cocoons:
                reverted[tag] = e.frame
        elif e.name == "UnitDiedEvent" and reverted.get(tag) == e.frame and e.killer_pid is None:
            if tag in cocoons:
                # This build replaces a completed cocoon with a new unit tag.
                if e.frame - cocoons[tag] == 320:
                    links[e.frame, "BANELING", tuple(e.location[:2])].append(tag)
                continue
            product = EGG_PRODUCTS.get(e.frame - eggs[tag])
            if product:
                kind, amount = product
                links[e.frame, kind].extend([tag] * amount)
    return links


def recover(replay, digest, pid):
    """Normalize copies for compilation only. Never change the shared replay or its patch."""
    if not matches(replay.release_string, digest, replay.map_hash):
        raise ValueError("The opening does not match the reviewed replay and map.")
    events = list(takewhile(lambda e: e.frame <= LIMIT, replay.tracker_events))
    links = terran(events, digest) if pid == 1 else zerg(events)
    result = copy(replay)
    result.tracker_events = list(replay.tracker_events)
    for i, event in enumerate(events):
        if event.name != "UnitBornEvent" or event.control_pid != pid or not event.frame:
            continue
        kind = event.unit_type_name.upper()
        key = (
            (event.frame, kind, tuple(event.location[:2]))
            if kind == "BANELING"
            else (event.frame, kind)
        )
        queue = links.get(key)
        if queue:
            producer = queue.popleft()
            if not producer or getattr(event, "producer_id", None) not in (None, producer):
                raise ValueError(f"Unverified producer for {kind} at loop {event.frame}.")
            birth = copy(event)
            birth.producer_id = producer
            result.tracker_events[i] = birth
    if any(links.values()):
        raise ValueError("The recorded births do not match the production queues.")
    result.game_events = list(replay.game_events)
    for i, event in enumerate(replay.game_events):
        if event.frame > LIMIT:
            break
        ability = COMMANDS.get(getattr(event, "ability_id", None))
        if ability and not event.ability_name:
            command = copy(event)
            command.ability_name = ability
            result.game_events[i] = command
    return result
