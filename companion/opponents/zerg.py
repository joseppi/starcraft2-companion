"""Compile and validate a Zerg opening from a replay participant.

Use a ProducerReplay loaded at level 4. Tracker completions define products, even
when a single game command starts several Eggs or several commands are cancelled.
This module has no game client or desktop dependencies.
"""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from math import dist, floor

from . import continuation, game5
from .tracker import FPS, PATCHES, participants, structure_kind

FOUNDATIONS = frozenset(
    {
        "HATCHERY",
        "EXTRACTOR",
        "SPAWNINGPOOL",
        "ROACHWARREN",
        "BANELINGNEST",
        "EVOLUTIONCHAMBER",
        "SPINECRAWLER",
        "SPORECRAWLER",
        "HYDRALISKDEN",
        "LURKERDENMP",
        "ULTRALISKCAVERN",
        "INFESTATIONPIT",
        "SPIRE",
        "NYDUSNETWORK",
    }
)
EGGS = frozenset(
    {
        "DRONE",
        "OVERLORD",
        "ZERGLING",
        "ROACH",
        "HYDRALISK",
        "INFESTOR",
        "MUTALISK",
        "CORRUPTOR",
        "SWARMHOSTMP",
    }
)
MORPHS = {
    "BANELINGCOCOON": "BANELING",
    "RAVAGERCOCOON": "RAVAGER",
    "TRANSPORTOVERLORDCOCOON": "OVERLORDTRANSPORT",
    "OVERLORDCOCOON": "OVERSEER",
}
# Game command and duration in Faster game loops on the supported builds.
ADVANCED_RESEARCH = {
    "TUNNELINGCLAWS": ("EvolveTunnelingClaws", 1760),
    "EVOLVEGROOVEDSPINES": ("ResearchEvolveGroovedSpines", 1120),
    "EVOLVEMUSCULARAUGMENTS": ("ResearchEvolveMuscularAugments", 1440),
}
RESEARCH = {
    **ADVANCED_RESEARCH,
    "ZERGLINGMOVEMENTSPEED": ("EvolveMetabolicBoost", 1760),
    "OVERLORDSPEED": ("Researchoverlordspeed", 960),
    "BURROW": ("ResearchBurrow", 1600),
    "ZERGMELEEWEAPONSLEVEL1": ("ResearchZergMeleeWeaponsLevel1", 2560),
    "ZERGMISSILEWEAPONSLEVEL1": ("ResearchZergMissileWeaponsLevel1", 2560),
    "ZERGGROUNDARMORSLEVEL1": ("ResearchZergGroundArmorsLevel1", 2560),
    "GLIALRECONSTITUTION": ("EvolveGlialReconstitution", 1760),
    "CENTRIFICALHOOKS": ("EvolveCentrifugalHooks", 1600),
}
LAIR_LOOPS = 1279
QUEEN_LOOPS = 800
SUPPORTED = FOUNDATIONS | EGGS | set(MORPHS.values()) | RESEARCH.keys() | {"QUEEN", "LAIR", "HIVE"}
REQUIRES = {
    "QUEEN": "SPAWNINGPOOL",
    "ZERGLING": "SPAWNINGPOOL",
    "LAIR": "SPAWNINGPOOL",
    "HIVE": "INFESTATIONPIT",
    "ZERGLINGMOVEMENTSPEED": "SPAWNINGPOOL",
    "ROACHWARREN": "SPAWNINGPOOL",
    "BANELINGNEST": "SPAWNINGPOOL",
    "SPINECRAWLER": "SPAWNINGPOOL",
    "SPORECRAWLER": "SPAWNINGPOOL",
    "ROACH": "ROACHWARREN",
    "GLIALRECONSTITUTION": "ROACHWARREN",
    "TUNNELINGCLAWS": "ROACHWARREN",
    "EVOLVEGROOVEDSPINES": "HYDRALISKDEN",
    "EVOLVEMUSCULARAUGMENTS": "HYDRALISKDEN",
    "BANELING": "BANELINGNEST",
    "CENTRIFICALHOOKS": "BANELINGNEST",
    "HYDRALISKDEN": "LAIR",
    "HYDRALISK": "HYDRALISKDEN",
    "LURKERDENMP": "HYDRALISKDEN",
    "ULTRALISKCAVERN": "HIVE",
    "SWARMHOSTMP": "INFESTATIONPIT",
    "INFESTATIONPIT": "LAIR",
    "INFESTOR": "INFESTATIONPIT",
    "OVERLORDTRANSPORT": "LAIR",
    "OVERSEER": "LAIR",
    "SPIRE": "LAIR",
    "MUTALISK": "SPIRE",
    "CORRUPTOR": "SPIRE",
    "NYDUSNETWORK": "LAIR",
    "ZERGMELEEWEAPONSLEVEL1": "EVOLUTIONCHAMBER",
    "ZERGMISSILEWEAPONSLEVEL1": "EVOLUTIONCHAMBER",
    "ZERGGROUNDARMORSLEVEL1": "EVOLUTIONCHAMBER",
}
MORPH_FROM = {
    "RAVAGER": "ROACH",
    "BANELING": "ZERGLING",
    "OVERSEER": "OVERLORD",
    "OVERLORDTRANSPORT": "OVERLORD",
}
Point = tuple[float, float]


@dataclass(frozen=True)
class Goal:
    kind: str
    start: int
    end: int
    count: int = 1
    site: Point | None = None


def foundation_xy(name, event, commands, *, computer=False, extended=False):
    """Match the exact command to its tracker tile. Towers have even footprints."""
    x, y = event.location[:2]
    offset = 0 if name in {"SPINECRAWLER", "SPORECRAWLER", "SPIRE"} else 0.5
    expected = (x + offset, y + offset)
    if computer:
        # Local Computer slots have no player command stream. The caller
        # has already paired the owned foundation with its recorded UnitDone.
        return expected
    ability = "BuildExtractor" if name == "EXTRACTOR" else "Build" + event.unit_type_name
    for action in (ability, "repeat_site"):
        for command in reversed(commands.get(action, ())):
            if command.frame > event.frame:
                continue
            # A distant Drone may take over 20s to arrive. Allow up to
            # 25s only for the explicit build order at the exact site.
            explicit = (
                extended and action == ability and getattr(command, "ability_name", None) == ability
            )
            if event.frame - command.frame > (560 if explicit else 448):
                break
            if tuple(command.location[:2]) == expected:
                return expected
    raise ValueError(f"No matching placement for {name} at {expected}, loop {event.frame}")


def link_eggs(eggs, births):
    """Pair births by full creator tag, including recycle count."""
    for tag, products in births.items():
        (kind, end), amount = products.most_common(1)[0]
        if (
            len(products) != 1
            or amount != (2 if kind == "ZERGLING" else 1)
            or tag not in eggs
            or not 0 < eggs[tag] < end
        ):
            raise ValueError(f"Unverified Egg {tag} for {kind}")
        yield Goal(kind, eggs[tag], end, amount)


def _zero_index_roach(replay, pid, birth, eggs):
    """Some trackers omit the creator fields when the Larva has index zero.

    Require the same player's selected Larva, exact morph duration, terminal
    type change and removal at the birth site. Never use proximity alone.
    """
    from companion.opponents.moves import selected_commands

    start = birth.frame - 432
    tags = {tag for tag, at in eggs.items() if at == start and tag >> 18 == 0}
    if len(tags) != 1:
        return None
    tag = tags.pop()
    events = [
        e
        for e in replay.tracker_events
        if e.frame == birth.frame and getattr(e, "unit_id", None) == tag
    ]
    if not any(
        e.name == "UnitTypeChangeEvent" and e.unit_type_name.upper() == "LARVA" for e in events
    ) or not any(
        e.name == "UnitDiedEvent" and e.killer_pid is None and e.location == birth.location
        for e in events
    ):
        return None
    for event, units in selected_commands(replay, pid, start):
        if (
            event.frame == start
            and getattr(event, "ability_name", "") == "MorphRoach"
            and any(unit.id == tag for unit in units or ())
        ):
            return tag
    return None


def _queued_speed(replay, pid, start):
    """Verify which Hatchery freed its production queue for Overlord speed."""
    from companion.opponents.moves import selected_commands

    producers = {
        e.producer_id
        for e in replay.tracker_events
        if e.name == "UnitBornEvent"
        and e.control_pid == pid
        and e.unit_type_name.upper() == "QUEEN"
        and abs(e.frame - start) <= 2
        and getattr(e, "producer_id", None)
    }
    if not producers:
        return False
    queued = set()
    for event, units in selected_commands(replay, pid, start):
        if event.frame <= start - QUEEN_LOOPS:
            continue
        if units is None:
            return False
        ids = {unit.id for unit in units}
        ability = getattr(event, "ability_name", "") or ""
        if ability.startswith("Cancel"):
            queued.difference_update(ids)
        elif ability == RESEARCH["OVERLORDSPEED"][0] and len(ids) == 1:
            queued.update(producers & ids)
    return bool(queued)


def _research_start(name, end, commands, *, replay=None, pid=None):
    cmd, duration = RESEARCH[name]
    matches = [c.frame for c in commands[cmd] if abs((end - c.frame) - duration) <= 2]
    if not matches:
        if (
            name == "OVERLORDSPEED"
            and pid is not None
            and _queued_speed(replay, pid, end - duration)
        ):
            return end - duration
        raise ValueError(f"Unverified {name} at {end}")
    return min(matches, key=lambda f: abs(end - f - duration))


def standard_start(replay, zerg):
    """Keep the original Zerg screening helper subject to both players' starts."""
    try:
        players = participants(replay)
    except ValueError:
        return False
    return zerg.pid in players and players[zerg.pid].play_race == "Zerg"


def compile_opening(replay, seconds, *, pid=None, source_digest=None):
    """Include births, morphs and upgrades finished by the cutoff.

    Foundations begun by the cutoff qualify if the replay later confirms their
    completion. No extra production is inferred from cancelled starts or kills.
    """
    builds = {"5.0.14.93272", "5.0.14.94137", "5.0.15.95841"}
    players = participants(replay)
    if pid is not None:
        if pid not in players or players[pid].play_race != "Zerg":
            raise ValueError("Select the Zerg participant by player ID.")
        builds.update(PATCHES)
        if game5.matches(replay.release_string, source_digest, replay.map_hash):
            builds.add(game5.PATCH)
    if replay.release_string not in builds or replay.speed != "Faster":
        raise ValueError("Check patch-specific costs, durations and match speed")
    limit = floor(seconds * FPS + 0.5)
    if not 0 < limit <= min(replay.frames, round(450 * FPS)):
        raise ValueError("Opening cutoff must be in the first 7:30 of the game")
    if pid is None and sorted(p.play_race for p in players.values()) != ["Terran", "Zerg"]:
        raise ValueError("Expected one Zerg and one Terran")
    # A translated race may be exposed on a copy. Command events reference
    # the original participant object, so recover it by the verified slot.
    slot = pid if pid is not None else next(i for i, p in players.items() if p.play_race == "Zerg")
    zerg = next(p for p in replay.players if p.pid == slot)
    commands = defaultdict(list)
    previous = None
    last_target = 0
    for e in replay.game_events:
        if e.frame > limit:
            break
        if getattr(e, "player", None) is zerg and e.name.endswith("CommandEvent"):
            # Some updates carry their own build ability, including successive
            # Extractors. Only infer an unnamed target from a prompt repeat.
            if (
                e.name in {"UpdateTargetPointCommandEvent", "UpdateTargetUnitCommandEvent"}
                and e.ability_name == "RightClick"
            ):
                # Rapid repeated build clicks can omit the ability name. Only
                # a completed foundation on the exact same tile can use one.
                if (
                    pid is not None
                    and e.name == "UpdateTargetPointCommandEvent"
                    and getattr(e, "location", None)
                ):
                    commands["repeat_site"].append(e)
                if previous is not None and 0 <= e.frame - last_target <= 32:
                    commands[previous.ability_name].append(e)
                    last_target = e.frame
            else:
                commands[e.ability_name].append(e)
                previous = e
                last_target = e.frame
    computer = pid is not None and getattr(zerg, "is_human", None) is False and not commands
    extended = (
        not computer
        and pid is not None
        and (getattr(getattr(replay, "date", None), "year", None) in continuation.YEARS)
    )
    completed = {e.unit_id: e.frame for e in replay.tracker_events if e.name == "UnitDoneEvent"}
    owned = set()
    halls = {}
    eggs = {}
    cocoons = {}
    hosts = set()
    locusts = set()
    births = defaultdict(Counter)
    goals = []
    excluded = Counter()
    for e in replay.tracker_events:
        if e.frame > limit:
            break
        tag = getattr(e, "unit_id", None)
        kind = structure_kind(getattr(e, "unit_type_name", "").upper())
        if e.name in {"UnitBornEvent", "UnitInitEvent"} and e.control_pid == zerg.pid:
            owned.add(tag)
            if not e.frame:
                if kind == "HATCHERY":
                    origin = tuple(p + 0.5 for p in e.location[:2])
                    halls[tag] = origin
                continue
            if e.name == "UnitInitEvent":
                if kind.startswith("CREEPTUMOR"):
                    continue
                if tag not in completed:
                    excluded[kind] += 1
                    continue
                if kind not in FOUNDATIONS or (
                    kind in {"LURKERDENMP", "ULTRALISKCAVERN"} and not extended
                ):
                    raise ValueError(f"Unsupported foundation {kind}")
                xy = foundation_xy(kind, e, commands, computer=computer, extended=extended)
                goals.append(Goal(kind, e.frame, completed[tag], site=xy))
                if kind == "HATCHERY":
                    halls[tag] = xy
            elif kind in EGGS:
                if kind == "SWARMHOSTMP" and (not extended or not commands["MorphSwarmHost"]):
                    raise ValueError(f"Unsupported birth {kind}")
                creator = getattr(e, "producer_id", None)
                if creator is None and pid is not None and kind == "ROACH":
                    creator = _zero_index_roach(replay, pid, e, eggs)
                if not creator:
                    raise ValueError(
                        f"Missing Egg creator for {kind} at loop {e.frame}. Choose an earlier cutoff."
                    )
                births[creator][kind, e.frame] += 1
                if kind == "SWARMHOSTMP":
                    hosts.add(tag)
            elif (
                kind in {"LOCUSTMP", "LOCUSTMPFLYING"} and getattr(e, "producer_id", None) in hosts
            ):
                # The free temporary summons are not separate Larva orders.
                locusts.add(tag)
                excluded[kind] += 1
            elif kind == "LOCUSTMPPRECURSOR" and getattr(e, "producer_id", None) in locusts:
                excluded[kind] += 1
            elif kind == "BANELING" and replay.release_string == game5.PATCH:
                source = getattr(e, "producer_id", None)
                if source not in cocoons or cocoons[source] != (kind, e.frame - 320):
                    raise ValueError(f"Unverified Baneling morph at loop {e.frame}.")
                goals.append(Goal(kind, cocoons.pop(source)[1], e.frame))
            elif kind == "QUEEN":
                creator = getattr(e, "producer_id", None)
                if creator not in halls:
                    raise ValueError(
                        f"Unknown Queen producer at loop {e.frame}. Choose an earlier cutoff."
                    )
                goals.append(Goal(kind, e.frame - QUEEN_LOOPS, e.frame, site=halls[creator]))
            elif kind not in {"LARVA", "BROODLING"} and not kind.startswith(
                ("BEACON", "CHANGELING")
            ):
                raise ValueError(f"Unsupported birth {kind}")
        elif e.name == "UnitTypeChangeEvent" and tag in owned:
            if kind == "EGG":
                eggs[tag] = e.frame
            elif kind in MORPHS:
                cocoons[tag] = (MORPHS[kind], e.frame)
            elif tag in cocoons:
                product, start = cocoons.pop(tag)
                if kind == product:
                    goals.append(Goal(kind, start, e.frame))
            elif kind == "LAIR":
                start = e.frame - LAIR_LOOPS
                if not any(abs(c.frame - start) <= 2 for c in commands["UpgradeToLair"]):
                    raise ValueError("Unverified Lair morph")
                goals.append(Goal(kind, start, e.frame, site=halls[tag]))
            elif kind == "HIVE":
                if not extended:
                    raise ValueError("Hive is beyond the trial opening")
                start = e.frame - 1599
                if (
                    not any(abs(c.frame - start) <= 2 for c in commands["UpgradeToHive"])
                    or tag not in halls
                ):
                    raise ValueError("Unverified Hive morph")
                goals.append(Goal(kind, start, e.frame, site=halls[tag]))
        elif e.name == "UpgradeCompleteEvent" and e.pid == zerg.pid and e.frame:
            name = e.upgrade_type_name.upper()
            if name.startswith(("SPRAY", "REWARDDANCE", "GAMEHEART")):
                continue
            if name not in RESEARCH or (
                name in ADVANCED_RESEARCH
                and getattr(getattr(replay, "date", None), "year", None) not in continuation.YEARS
            ):
                raise ValueError(f"Unsupported research {name}")
            start = _research_start(name, e.frame, commands, replay=replay, pid=pid)
            goals.append(Goal(name, start, e.frame))
    goals.extend(link_eggs(eggs, births))
    goals.sort(key=lambda g: (g.start, g.end))
    return {
        "map_sha256": replay.map_hash,
        "origin": origin,
        "cutoff": limit,
        "excluded": dict(excluded),
        "goals": [asdict(g) for g in goals],
    }


def orient(plan, start, expansions=()):
    """Translate sites only for the two verified spawns in the caller's map.

    A few maps reflect the expansion layout across a diagonal. Choose their
    transform offline from neutral resources, then snap to actual gas and bases.
    Preserve a deliberate macro Hatchery at home.
    """
    origin = tuple(plan["origin"])
    other = tuple(plan["other"])
    if tuple(start) not in (origin, other) or origin == other:
        raise ValueError("Unverified spawn")
    gases = {tuple(p): tuple(q) for p, q in plan["opposite_gas"]}

    def target(site, kind):
        if site is None:
            return None
        site = tuple(site)
        if tuple(start) == origin:
            return site
        if kind == "EXTRACTOR":
            return gases[site]
        dx, dy = (a - b for a, b in zip(site, origin, strict=True))
        if plan["swap"]:
            dx, dy = dy, dx
        sx, sy = plan.get("signs", (-1, -1))
        result = (other[0] + sx * dx, other[1] + sy * dy)
        if plan["swap"] and kind in {"HATCHERY", "QUEEN", "LAIR", "HIVE"} and expansions:
            nearest = min(expansions, key=lambda xy: dist(result, xy))
            if dist(result, nearest) < 3.5:
                return tuple(nearest)
        return result

    goals = [Goal(**item) for item in plan["goals"]]
    return [replace(g, site=target(g.site, g.kind)) for g in goals]


def validate(goals):
    """Reject unsupported scripts before the worker takes control of the opening."""
    if not goals or len(goals) > 512:
        raise ValueError("Expected a bounded opening")
    supply = Counter({"OVERLORD": 1})
    previous = 0
    for goal in goals:
        if (
            goal.kind not in SUPPORTED
            or not previous <= goal.start < goal.end
            or goal.start > round(FPS * 450)
            or goal.end > round(FPS * 540)
            or goal.count != (2 if goal.kind == "ZERGLING" else 1)
        ):
            raise ValueError(f"Bad opening goal {goal}")
        if goal.kind in FOUNDATIONS and not goal.site:
            raise ValueError("Missing foundation position")
        requirement = REQUIRES.get(goal.kind)
        if requirement and not supply[requirement]:
            raise ValueError(f"{goal.kind} needs {requirement}")
        if goal.kind in {"CENTRIFICALHOOKS", "TUNNELINGCLAWS", "HIVE"} and not supply["LAIR"]:
            raise ValueError(f"{goal.kind} needs LAIR")
        if parent := MORPH_FROM.get(goal.kind):
            if not supply[parent]:
                raise ValueError(f"Missing morph source {parent}")
            supply[parent] -= 1
        previous = goal.start
        supply[goal.kind] += goal.count
