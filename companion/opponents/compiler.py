"""Compile one participant's observed opening. No downloads or game launch."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
from math import dist

from .layout import map_layout
from .moves import recorded_move, selected_commands
from .rules import (
    ADDONS,
    BUILDINGS,
    EVEN,
    FLYERS,
    PRODUCER,
    PRODUCTION,
    RESEARCH,
    TAGS,
    TRAIN,
    VERSION,
    facing,
    forward_structure,
)
from .tracker import ARMY, BASES, FPS, LIMIT, PATCHES, participants, structure_kind
from .zerg import compile_opening, orient, validate

TEMPORARY = {
    "MULE",
    "KD8CHARGE",
    "ADEPTPHASESHIFT",
    "AUTOTURRET",
    "ORACLESTASISTRAP",
    "FORCEFIELD",
    "DISRUPTORPHASED",
    "PARASITICBOMBDUMMY",
    "INTERCEPTOR",
    "REAPERPLACEMENT",
    "REAPERKD8CHARGE",
    "POINTDEFENSEDRONE",
}
RESEARCH_COMMANDS = {
    "WARPGATERESEARCH": "ResearchWarpGate",
    "BLINKTECH": "ResearchBlink",
    "STIMPACK": "ResearchStimpack",
    "CHARGE": "ResearchCharge",
    "SHIELDWALL": "ResearchCombatShield",
    "BANSHEECLOAK": "ResearchCloakingField",
    "PUNISHERGRENADES": "ResearchConcussiveShells",
    "INTERFERENCEMATRIX": "ResearchInterferenceMatrix",
    "ADEPTPIERCINGATTACK": "ResearchAdeptPiercingAttack",
}


def center(e, kind):
    offset = 0 if kind in EVEN or kind in ADDONS else 0.5
    return tuple(v + offset for v in e.location[:2])


@dataclass(frozen=True)
class LandingOrder:
    frame: int
    ability_name: str
    location: tuple
    selected: frozenset


def player_commands(replay, player, limit):
    """Include location amendments only while the same landing is being edited."""
    commands = defaultdict(list)
    landing = None
    for event, units in selected_commands(replay, player.pid, limit):
        if landing and getattr(event, "name", "") == "UpdateTargetPointCommandEvent":
            xy = tuple(event.location[:2])
            # A paired landing can be edited with just one of the flying
            # buildings still selected. Only that building inherits the edit.
            selection = frozenset(u.id for u in units or ())
            if (
                event.frame - landing.frame <= 32
                and selection
                and selection <= landing.selected
                and all(v % 1 == 0.5 for v in xy)
            ):
                action = landing.ability_name
                commands[action].append(LandingOrder(event.frame, action, xy, selection))
            continue
        landing = None
        if not getattr(event, "ability_id", 0):
            continue
        action = event.ability_name.upper()
        land = action.startswith("LAND") and action[4:] in FLYERS
        addon = action.startswith("BUILD") and action[5:] in ADDONS
        if (land or addon) and getattr(event, "location", None):
            order = LandingOrder(
                event.frame, action, tuple(event.location[:2]), frozenset(u.id for u in units or ())
            )
            commands[action].append(order)
            if land:
                landing = order
        else:
            commands[action].append(event)
    return commands


def landing_site(
    commands, kind, lifted, landed, addons, *, tag=None, occupied=(), until=None, sole=False
):
    """A flying producer can start an add-on directly, without a Land order."""
    events = [
        c
        for action in ("LAND" + kind, "BUILD" + kind + "TECHLAB", "BUILD" + kind + "REACTOR")
        for c in commands[action]
        if lifted - 3 <= c.frame <= landed
        and getattr(c, "location", None)
        and (not getattr(c, "selected", ()) or tag in c.selected)
        and tuple(c.location[:2]) not in occupied
    ]
    if not events:
        raise ValueError(f"Unresolved landing for {kind}.")
    # Two Barracks can receive both landing clicks while selected together.
    # A later single-building command and matching add-on foundation identify
    # which one took which pad. Only look through the current grounded period.
    if len(events) > 1 and until is not None:
        for suffix in ("REACTOR", "TECHLAB"):
            for order in commands["BUILD" + kind + suffix]:
                if (
                    landed <= order.frame < until
                    and getattr(order, "selected", ()) == {tag}
                    and order.location in addons.get((kind, order.frame), ())
                    and any(e.location == order.location for e in events)
                ):
                    return order.location
    # Other producers of this type may build add-ons while this one is flying.
    # A queued add-on can start several loops after the producer touches
    # down. It still needs an observed foundation on that exact pad.
    # Multiple amendments in the same frame are ordered in the replay.
    events.sort(key=lambda e: e.frame)
    for candidate in reversed(events):
        position = tuple(candidate.location[:2])
        if candidate.ability_name.upper().startswith("LAND") or any(
            dist(position, p) < 1
            for frame in range(landed, landed + 33)
            for p in addons.get((kind, frame), ())
        ):
            return position
    # A player can cancel the add-on after landing, then build it again
    # later. Require an actual foundation on that exact pad, one possible
    # producer and no intervening lift. Never infer a pad from a click alone.
    if sole and tag and until:
        confirmed = {
            c.location
            for c in events
            if getattr(c, "selected", ()) == {tag}
            and any(
                producer == kind and landed <= frame < until and c.location in sites
                for (producer, frame), sites in addons.items()
            )
        }
        if len(confirmed) == 1:
            return confirmed.pop()
    raise ValueError(f"Unresolved add-on landing for {kind}.")


def production(replay, player, limit):
    """Recover completed products, addon pad ownership and confirmed landings."""
    pid, race = player.pid, player.play_race
    commands = player_commands(replay, player, limit)
    completed = {e.unit_id: e.frame for e in replay.tracker_events if e.name == "UnitDoneEvent"}
    addons = defaultdict(list)
    lifts = defaultdict(list)
    producers = Counter()
    for event in replay.tracker_events:
        # A later add-on can corroborate an earlier landing, but only
        # production through the selected cutoff becomes a goal.
        if event.frame > LIMIT:
            break
        if event.name == "UnitTypeChangeEvent" and event.unit_type_name.upper().endswith("FLYING"):
            lifts[event.unit_id].append(event.frame)
        if event.name != "UnitInitEvent" or event.control_pid != pid:
            continue
        unit = event.unit_type_name.upper()
        if unit in PRODUCTION:
            producers[unit] += 1
        elif unit in ADDONS:
            parent = unit.removesuffix("TECHLAB").removesuffix("REACTOR")
            x, y = event.location[:2]
            addons[parent, event.frame].append((x - 2.5, y + 0.5))
    active = {}
    flying = {}
    owned = set()
    sentries = set()
    halls = {}
    goals = []
    boosts = []
    skipped = Counter()

    def goal(op, kind, start, end, tag=0, producer=0, site=None):
        goals.append(
            {
                "op": op,
                "kind": kind,
                "start": max(0, start),
                "end": end,
                "count": 1,
                "site": site,
                "tag": tag,
                "producer": producer or 0,
            }
        )

    for e in replay.tracker_events:
        at = e.frame
        if at > limit:
            break
        name = e.name
        tag = getattr(e, "unit_id", None)
        kind = structure_kind(getattr(e, "unit_type_name", "").upper())
        if name in ("UnitBornEvent", "UnitInitEvent") and e.control_pid == pid:
            owned.add(tag)
            if not at:
                if kind in BASES:
                    halls[tag] = center(e, kind)
                    active[tag] = kind, halls[tag]
                continue
            if kind in TEMPORARY or kind.startswith(("BEACON", "SPRAY", "CHANGELING")):
                continue
            if kind == "SENTRY":
                sentries.add(tag)
            if getattr(e, "producer_id", None) in sentries:
                skipped[kind] += 1
                continue
            if name == "UnitInitEvent":
                end = completed.get(tag)
                if end is None:
                    skipped[kind] += 1
                    continue
                if kind in BUILDINGS[race]:
                    pos = center(e, kind)
                    goal("build", kind, at, end, tag, site=pos)
                    active[tag] = kind, pos
                elif kind in ADDONS:
                    # Addons occupy the two cells immediately right of their producer.
                    parent = kind.removesuffix("TECHLAB").removesuffix("REACTOR")
                    pad = center(e, kind)
                    site = pad[0] - 2.5, pad[1] + 0.5
                    parents = [
                        t
                        for t, (k, xy) in active.items()
                        if t not in flying and k == parent and dist(xy, site) < 1
                    ]
                    if len(parents) != 1:
                        raise ValueError(f"Unresolved {kind} pad at {site}.")
                    goal("addon", kind, at, end, tag, parents[0], site)
                elif kind in TRAIN["GATEWAY"]:
                    if end <= limit:
                        goal("warp", kind, at, end, tag, site=center(e, kind))
                else:
                    raise ValueError(f"Unsupported construction {kind}.")
            elif kind in PRODUCER:
                parent = getattr(e, "producer_id", None)
                if parent not in active:
                    raise ValueError(f"Missing producer for {kind}.")
                producer = PRODUCER[kind]
                if active[parent][0] not in {
                    producer,
                    "ORBITALCOMMAND" if kind == "SCV" else producer,
                }:
                    skipped[kind] += 1
                    continue
                duration = TRAIN[producer][kind]
                goal("train", kind, at - duration, at, tag, parent)
            elif kind in ARMY:
                raise ValueError(f"Unsupported army unit {kind}.")
            elif kind not in {"MINERALFIELD", "RICHMINERALFIELD"}:
                raise ValueError(f"Unsupported product {kind}.")
        elif name == "UnitDiedEvent":
            active.pop(tag, None)
        elif name == "UnitTypeChangeEvent" and tag in owned:
            if kind.endswith("FLYING") and kind[:-6] in FLYERS and tag in active:
                flying[tag] = at
            elif tag in flying and kind in FLYERS:
                lifted = flying.pop(tag)
                occupied = {
                    xy
                    for t, (k, xy) in active.items()
                    if t != tag and t not in flying and k in FLYERS
                }
                until = next((frame for frame in lifts[tag] if frame > at), LIMIT + 1)
                pos = landing_site(
                    commands,
                    kind,
                    lifted,
                    at,
                    addons,
                    tag=tag,
                    occupied=occupied,
                    until=until,
                    sole=producers[kind] == 1,
                )
                goal("land", kind, lifted, at, tag, tag, pos)
                active[tag] = kind, pos
            elif kind == "ORBITALCOMMAND" and active.get(tag, ("",))[0] == "COMMANDCENTER":
                goal("morph", kind, at - 560, at, tag, tag)
                active[tag] = kind, active[tag][1]
            elif kind == "WARPGATE" and tag in active:
                goal("morph", kind, at - 160, at, tag, tag)
            elif kind in {"PLANETARYFORTRESS", "ARCHON"}:
                raise ValueError(f"Unsupported morph {kind}.")
        elif name == "UpgradeCompleteEvent" and e.pid == pid and at:
            kind = e.upgrade_type_name.upper()
            if kind.startswith(("SPRAY", "REWARDDANCE", "GAMEHEART")):
                continue
            if kind not in RESEARCH:
                raise ValueError(f"Unsupported research {kind}.")
            duration = RESEARCH[kind][1]
            candidates = [
                c.frame
                for c in commands[RESEARCH_COMMANDS.get(kind, "").upper()]
                if 0 < at - c.frame <= duration + 160
            ]
            goal("research", kind, min(candidates, default=at - duration), at)

    if len(halls) != 1:
        raise ValueError("Missing starting base.")
    main, origin = next(iter(halls.items()))
    if race == "Protoss":
        # 5.0.14 shifted the ID by one ability. sc2reader labels the new ID
        # NexusMassRecall for that patch, so the display name is unreliable.
        chrono_id = 23104 if replay.release_string.startswith(("5.0.12.", "5.0.13.")) else 23136
        for events in commands.values():
            for e in events:
                if e.ability_id == chrono_id and getattr(e, "target_unit_id", None) in owned:
                    boosts.append((e.frame, e.target_unit_id))
    goals.sort(key=lambda g: (g["start"], g["end"]))
    return {
        "map_sha256": replay.map_hash,
        "origin": origin,
        "main": main,
        "cutoff": limit,
        "excluded": dict(skipped),
        "goals": goals,
        "boosts": sorted(boosts),
    }


def classify(opening, race):
    """Tag from this player's own actions, independently from the Terran library."""
    goals = opening["goals"]
    count = Counter(g["kind"] for g in goals)
    if any(g["start"] < 240 * FPS and forward_structure(g, opening) for g in goals):
        return "Proxy"
    if (
        count["MUTALISK"] >= 3
        or count["ORACLE"]
        or count["BANSHEE"]
        or (count["WIDOWMINE"] and count["MEDIVAC"])
    ):
        return "Harass"
    if (
        count["STIMPACK"]
        or count["BLINKTECH"]
        or count["BANELING"] >= 2
        or (count["MEDIVAC"] >= 2 and count["MARINE"] >= 8)
    ):
        return "Timing"
    if (
        count["ROACH"] >= 3
        or count["RAVAGER"]
        or count["HELLION"] >= 4
        or count["STALKER"] >= 4
        or count["ADEPT"] >= 4
        or count["ZERGLING"] >= 9
    ):
        return "Pressure"
    threshold = {"Terran": 185, "Protoss": 215, "Zerg": 150}[race]
    if (
        sum(
            g["kind"] in BASES and g.get("op", "build") == "build" and g["start"] < threshold * FPS
            for g in goals
        )
        >= 2
    ):
        return "Eco"
    return "Standard"


def inject_sites(replay, pid, limit):
    """First injection request per own Hatchery. Repeated clicks are not extra larvae."""
    halls = {}
    for event in replay.tracker_events:
        if event.frame > limit:
            break
        if (
            event.name in {"UnitInitEvent", "UnitBornEvent"}
            and event.control_pid == pid
            and event.unit_type_name.upper() == "HATCHERY"
        ):
            halls[event.unit_id] = center(event, "HATCHERY")
    seen = set()
    sites = []
    for e in replay.game_events:
        if e.frame > limit:
            break
        tag = getattr(e, "target_unit_id", None)
        if (
            tag in halls
            and tag not in seen
            and getattr(getattr(e, "player", None), "pid", None) == pid
            and getattr(e, "ability_name", "") == "SpawnLarva"
        ):
            seen.add(tag)
            sites.append((e.frame, halls[tag]))
    return sites


def compile_player(replay, digest, pid, seconds, map_data, *, style=None):
    """Only allow data from an identified participant on the verified map bytes."""
    players = participants(replay)
    if pid not in players:
        raise ValueError("Select one of the replay participants.")
    if replay.release_string not in PATCHES:
        raise ValueError(f"Replay patch {replay.release_string} has not been validated.")
    limit = round(FPS * seconds)
    if not 0 < limit <= min(LIMIT, replay.frames):
        raise ValueError("Opening must finish by 7:30 and within the replay.")
    p = players[pid]
    enemy = next(o for i, o in players.items() if i != pid)
    if p.play_race == "Zerg":
        opening = compile_opening(replay, seconds, pid=pid)
        opening["injects"] = inject_sites(replay, pid, limit)
    else:
        opening = production(replay, p, limit)
    opening.update(map_layout(opening, map_data))
    if not 0 < len(opening["goals"]) <= 512:
        raise ValueError("No compatible opening within the selected time.")
    for start in [opening["origin"], opening["other"]]:
        if p.play_race == "Zerg":
            validate(orient(opening, start))
        else:
            for g in facing(opening, start):
                if not 0 <= g["start"] < g["end"] <= round(540 * FPS):
                    raise ValueError("Unbounded opening step.")
                if g["site"] and not all(0 <= v <= 512 for v in g["site"]):
                    raise ValueError("Site is outside this map.")
    tag = style or classify(opening, p.play_race)
    if tag not in TAGS:
        raise ValueError("Unknown style.")
    plan = {
        **opening,
        "version": VERSION,
        "pid": pid,
        "replay_sha256": digest,
        "release": replay.release_string,
        "player": p.name,
        "opponent": enemy.name,
        "race": p.play_race,
        "against": enemy.play_race,
        "map_name": replay.map_name,
        "style": tag,
    }
    plan["move"] = recorded_move(replay, plan)
    return plan


def compile_bytes(data, pid, seconds, map_data, *, style=None):
    from companion.imports import decode_replay

    return compile_player(
        decode_replay(data), sha256(data).hexdigest(), pid, seconds, map_data, style=style
    )
