"""Compile a compact post-opening strategy from one verified replay side."""

from collections import Counter, defaultdict
from types import SimpleNamespace

from companion.imports import require_opening_source

from . import continuation as model
from .compiler import RESEARCH_COMMANDS, require_support
from .rules import ADDONS, RESEARCH
from .tracker import BASES, FPS, GAS, PATCHES, products, starting_units, structure_kind
from .waves import attacks, transports, tunnels
from .zerg import RESEARCH as ZERG_RESEARCH

# Completions are authoritative. Commands refine the time to begin research,
# never create a new upgrade or turn a cancelled order into a completed one.
ALIASES = {
    **RESEARCH_COMMANDS,
    **{kind: info[0] for kind, info in ZERG_RESEARCH.items()},
    "ZERGLINGATTACKSPEED": "EvolveAdrenalGlands",
    "TERRANBUILDINGARMOR": "UpgradeStructureArmor",
    "PHOENIXRANGEUPGRADE": "ResearchAnionPulseCrystals",
    "OBSERVERGRAVITICBOOSTER": "ResearchGraviticBoosters",
}
MORPH_TIMES = {
    "LAIR": ("UpgradeToLair", 1280),
    "HIVE": ("UpgradeToHive", 1600),
    "GREATERSPIRE": ("MorphToGreaterSpire", 1600),
    "ORBITALCOMMAND": ("UpgradeToOrbitalCommand", 560),
    "PLANETARYFORTRESS": ("UpgradeToPlanetaryFortress", 800),
}
WORKERS = {"TERRAN": "SCV", "ZERG": "DRONE", "PROTOSS": "PROBE"}


def research_orders(name):
    if name in ALIASES:
        yield ALIASES[name].upper()
    yield "RESEARCH" + name
    yield "EVOLVE" + name
    if "LEVEL" in name:
        short = name.removeprefix("PROTOSS").replace("LEVEL", "").replace("ARMORS", "ARMOR")
        if short.startswith(("TERRANSHIP", "TERRANVEHICLE")):
            short = short.removeprefix("TERRAN")
        yield "UPGRADE" + short


def start_time(commands, name, end):
    if name in MORPH_TIMES:
        order, duration = MORPH_TIMES[name]
        orders = (order.upper(),)
    else:
        orders = research_orders(name)
        duration = (RESEARCH.get(name) or ZERG_RESEARCH.get(name) or (None, 0))[1]
    matches = [
        at
        for order in orders
        for at in commands.get(order, ())
        if 0 < end - at <= (duration + 160 if duration else 180 * FPS)
    ]
    if matches:
        # Prefer the last uninterrupted attempt, ignoring repeat clicks.
        at = matches[-1]
        return min(frame for frame in matches if at - frame <= FPS)
    # Some patches use ability IDs missing in the reader. A known duration
    # can recover the start. Otherwise use the observed completion itself.
    return max(1, end - duration)


def evidence(game, plan):
    """Emit replacements by unique tracker tag. A Hive still counts as one base."""
    pid, race = plan["pid"], plan["race"]
    tech = model.TECH[race]
    commands = defaultdict(list)
    for event in game.game_events:
        if getattr(getattr(event, "player", None), "pid", None) == pid:
            ability = getattr(event, "ability_name", "")
            if ability and ability.upper().startswith(("RESEARCH", "EVOLVE", "UPGRADE", "MORPH")):
                commands[ability.upper()].append(event.frame)
    done = {e.unit_id for e in game.tracker_events if e.name == "UnitDoneEvent"}
    worker = WORKERS[race.upper()]
    relevant = BASES | GAS | tech | {worker}
    changes = []
    research = {}
    roster = defaultdict(list)
    for at, owner, kind, tag in products(game, game.frames):
        if owner == pid and kind in model.FORCES[race] | {"QUEEN"}:
            changes.append((at, tag, kind))
            if kind != "QUEEN":
                roster[tag].append((at, kind))

    owned = set()
    for e in game.tracker_events:
        at = e.frame
        tag = getattr(e, "unit_id", None)
        if e.name == "UpgradeCompleteEvent" and e.pid == pid and at:
            name = e.upgrade_type_name.upper()
            if not name.startswith(("SPRAY", "REWARDDANCE", "GAMEHEART")):
                research.setdefault(name, start_time(commands, name, at))
        elif e.name in ("UnitInitEvent", "UnitBornEvent") and e.control_pid == pid:
            owned.add(tag)
            if e.name == "UnitInitEvent" and tag not in done:
                continue
            kind = structure_kind(e.unit_type_name.upper())
            if kind in relevant:
                changes.append((at, tag, kind))
            elif kind == "HELLIONTANK" and race == "Terran":
                # A factory can train a Hellbat directly. A mode switch is not a birth.
                changes.append((at, tag, kind))
                roster[tag].append((at, kind))
        elif e.name == "UnitTypeChangeEvent" and tag in owned:
            kind = e.unit_type_name.upper()
            if kind in MORPH_TIMES:
                changes.append((start_time(commands, kind, at), tag, kind))
            elif kind in ADDONS:
                changes.append((at, tag, kind))
            elif kind in {"TECHLAB", "REACTOR"}:
                changes.append((at, tag, None))
        elif e.name == "UnitDiedEvent" and tag in owned:
            changes.append((at, tag, None))
    return (
        sorted(changes, key=lambda change: change[0]),
        sorted([at, name] for name, at in research.items()),
        roster,
    )


def snapshots(changes, race, end):
    """Sample concurrent counts, retaining brief units such as exploding Banelings."""
    tags, totals = {}, Counter()
    worker = WORKERS[race.upper()]
    forces = model.FORCES[race]
    halls = BASES | model.BASE_MORPHS
    index = 0
    samples = []
    for at in (*range(0, end, model.STRIDE), end):
        peak = {}
        while index < len(changes) and changes[index][0] <= at:
            _, tag, kind = changes[index]
            index += 1
            if old := tags.pop(tag, None):
                totals[old] -= 1
            if kind:
                tags[tag] = kind
                totals[kind] += 1
                if kind in forces:
                    peak[kind] = max(peak.get(kind, 0), totals[kind])
        army = {
            k: max(n, peak.get(k, 0)) for k, n in totals.items() if k in forces and (n or k in peak)
        }
        tech = {k: n for k, n in totals.items() if k in model.TECH[race] and n}
        row = [
            at,
            totals[worker],
            sum(totals[k] for k in halls),
            sum(totals[k] for k in GAS),
            totals["QUEEN"],
            army,
            tech,
        ]
        if not samples or at == end or samples[-1][1:] != row[1:]:
            samples.append(row)
    return samples


def creep_starts(game, pid):
    """Keep actual placements, including ones later destroyed, without map coordinates."""
    starts = {}
    for event in game.tracker_events:
        if (
            event.name in {"UnitInitEvent", "UnitBornEvent"}
            and event.control_pid == pid
            and event.frame
            and event.unit_type_name.upper() in {"CREEPTUMORQUEEN", "CREEPTUMOR"}
        ):
            starts.setdefault(event.unit_id, event.frame)
    return sorted(starts.values())


def active_match(game, players):
    """Limit evidence to the 1v1, even if a tournament observer records much longer."""
    for event in game.game_events:
        if (
            getattr(event, "name", "") == "PlayerLeaveEvent"
            and getattr(getattr(event, "player", None), "pid", None) in players
            and 0 < event.frame < game.frames
        ):
            end = event.frame
            # Keep the original file and its full history available for review.
            return SimpleNamespace(
                frames=end,
                game_events=[e for e in game.game_events if e.frame <= end],
                tracker_events=[e for e in game.tracker_events if e.frame <= end],
            )
    return game


def compile_strategy(loaded, plan):
    """Only invoked on a preparation worker holding the actual verified original."""
    game = loaded.game
    year = getattr(getattr(game, "date", None), "year", None)
    if (
        year not in model.YEARS
        or plan.get("custom")
        or game.release_string not in PATCHES
        or game.frames > model.MAX_GAME
    ):
        return None
    require_opening_source(game)
    require_support(game, loaded.digest)
    players, _ = starting_units(game)
    if (
        loaded.digest != plan["replay_sha256"]
        or game.map_hash != plan["map_sha256"]
        or game.release_string != plan["release"]
        or plan["pid"] not in players
        or any(
            p.play_race != plan["race" if pid == plan["pid"] else "against"]
            for pid, p in players.items()
        )
    ):
        raise ValueError("The replay is different from the selected opening.")
    game = active_match(game, players)
    # A short game's selected opening can extend beyond the final command.
    # In that case carry the last active state straight into replacement play.
    end = max(plan["cutoff"], game.frames)
    changes, research, roster = evidence(game, plan)
    samples = snapshots(changes, plan["race"], end)
    if not any(row[5].keys() - model.SUPPORT for row in samples):
        return None
    waves, lost = attacks(game, plan, roster)
    data = {
        "version": model.VERSION,
        "year": year,
        "source": {key: plan[key] for key in model.SOURCE},
        "end": end,
        "samples": samples,
        "research": research,
        "waves": waves,
        "lost": lost,
    }
    if plan["race"] == "Zerg":
        data["creep"] = creep_starts(game, plan["pid"])
        if any("NYDUSNETWORK" in row[6] for row in samples) and (exits := tunnels(game, plan)):
            data["tunnels"] = exits
    if any(model.TRANSPORT[plan["race"]] in row[5] for row in samples) and (
        drops := transports(game, plan)
    ):
        data["drops"] = drops
    model.validate(data, plan)
    return data
