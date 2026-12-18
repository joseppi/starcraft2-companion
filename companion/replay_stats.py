"""Derived supply, research spans, and cumulative casualty counts for replay playback."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass

from .opponents.tracker import FPS
from .replay_timeline import ARMY, BASES, UNIT_ORDER, WORKERS
from .research import LEGACY_COMMANDS, research_command

# Standard supply cost per unit across all three races.
UNIT_SUPPLY: dict[str, float] = {
    # Terran
    "SCV": 1,
    "Reaper": 1,
    "Marine": 1,
    "Marauder": 2,
    "Ghost": 2,
    "Hellion": 2,
    "Hellbat": 2,
    "Siege Tank": 3,
    "Widow Mine": 2,
    "Cyclone": 2,
    "Thor": 6,
    "Medivac": 2,
    "Viking": 2,
    "Liberator": 3,
    "Banshee": 3,
    "Raven": 2,
    "Battlecruiser": 6,
    # Protoss
    "Probe": 1,
    "Zealot": 2,
    "Stalker": 2,
    "Adept": 2,
    "Sentry": 2,
    "High Templar": 2,
    "Dark Templar": 2,
    "Archon": 4,
    "Immortal": 4,
    "Colossus": 6,
    "Disruptor": 3,
    "Observer": 1,
    "Warp Prism": 2,
    "Phoenix": 2,
    "Oracle": 3,
    "Void Ray": 4,
    "Tempest": 5,
    "Carrier": 6,
    "Mothership": 8,
    "Mothership Core": 2,
    # Zerg
    "Drone": 1,
    "Zergling": 0.5,
    "Baneling": 0.5,
    "Queen": 2,
    "Roach": 2,
    "Ravager": 3,
    "Hydralisk": 2,
    "Lurker": 3,
    "Infestor": 2,
    "Swarm Host": 3,
    "Ultralisk": 6,
    "Mutalisk": 2,
    "Corruptor": 2,
    "Viper": 3,
    "Brood Lord": 4,
    "Overlord": 0,
    "Overseer": 0,
    "Transport Overlord": 0,
}

WORKER_FOR_RACE = {
    "Terran": "SCV",
    "Protoss": "Probe",
    "Zerg": "Drone",
}

# Standard LotV (minerals, gas) cost per unit.
UNIT_COST: dict[str, tuple[int, int]] = {
    # Terran
    "SCV": (50, 0),
    "Reaper": (50, 50),
    "Marine": (50, 0),
    "Marauder": (100, 25),
    "Ghost": (150, 125),
    "Hellion": (100, 0),
    "Hellbat": (100, 0),
    "Siege Tank": (150, 125),
    "Widow Mine": (75, 25),
    "Cyclone": (125, 50),
    "Thor": (300, 200),
    "Medivac": (100, 100),
    "Viking": (150, 75),
    "Liberator": (150, 125),
    "Banshee": (150, 100),
    "Raven": (100, 150),
    "Battlecruiser": (400, 300),
    # Protoss
    "Probe": (50, 0),
    "Zealot": (100, 0),
    "Stalker": (125, 50),
    "Adept": (100, 25),
    "Sentry": (50, 100),
    "High Templar": (50, 150),
    "Dark Templar": (125, 125),
    "Archon": (175, 275),
    "Immortal": (275, 100),
    "Colossus": (300, 200),
    "Disruptor": (150, 150),
    "Observer": (25, 75),
    "Warp Prism": (250, 0),
    "Phoenix": (150, 100),
    "Oracle": (150, 150),
    "Void Ray": (250, 150),
    "Tempest": (250, 175),
    "Carrier": (350, 250),
    "Mothership": (400, 400),
    "Mothership Core": (100, 100),
    # Zerg
    "Drone": (50, 0),
    "Zergling": (25, 0),
    "Baneling": (50, 25),
    "Queen": (150, 0),
    "Roach": (75, 25),
    "Ravager": (100, 100),
    "Hydralisk": (100, 50),
    "Lurker": (150, 150),
    "Infestor": (100, 150),
    "Swarm Host": (100, 75),
    "Ultralisk": (275, 200),
    "Mutalisk": (100, 100),
    "Corruptor": (150, 100),
    "Viper": (100, 200),
    "Brood Lord": (300, 250),
    "Overlord": (100, 0),
    "Overseer": (150, 50),
    "Transport Overlord": (125, 25),
}

# Approximate LotV Faster-speed research durations in game seconds.
RESEARCH_SECONDS: dict[str, int] = {
    "Stimpack": 100,
    "Combat Shield": 79,
    "Concussive Shells": 43,
    "Infernal Pre-Igniter": 79,
    "Drilling Claws": 79,
    "Smart Servos": 79,
    "Mag-Field Accelerator": 100,
    "Cloaking Field": 79,
    "Hyperflight Rotors": 100,
    "Personal Cloaking": 86,
    "Enhanced Shockwaves": 79,
    "Hi-Sec Auto Tracking": 57,
    "Neosteel Frame": 79,
    "Neosteel Armor": 100,
    "Yamato Cannon": 100,
    "Advanced Ballistics": 79,
    "Rapid Reignition System": 57,
    "Caduceus Reactor": 57,
    "Interference Matrix": 57,
    "Corvid Reactor": 79,
    "Moebius Reactor": 57,
    "Warp Gate research": 100,
    "Blink": 121,
    "Charge": 100,
    "Resonating Glaives": 100,
    "Psionic Storm": 79,
    "Shadow Stride": 100,
    "Flux Vanes": 57,
    "Tectonic Destabilizers": 100,
    "Extended Thermal Lance": 100,
    "Gravitic Boosters": 57,
    "Gravitic Drive": 57,
    "Anion Pulse-Crystals": 64,
    "Metabolic Boost": 79,
    "Adrenal Glands": 93,
    "Pneumatized Carapace": 43,
    "Centrifugal Hooks": 79,
    "Grooved Spines": 71,
    "Muscular Augments": 71,
    "Seismic Spines": 57,
    "Adaptive Talons": 57,
    "Burrow": 71,
    "Tunneling Claws": 79,
    "Glial Reconstitution": 79,
    "Neural Parasite": 79,
    "Chitinous Plating": 79,
    "Anabolic Synthesis": 43,
}

_MAX_RESEARCH_SPAN = round(260 * FPS)
TECH_COMPLETE_WINDOW = round(20 * FPS)


@dataclass(frozen=True, slots=True)
class Supply:
    total: int
    army: int
    workers: int
    cap: int | None = None


@dataclass(frozen=True, slots=True)
class Economy:
    minerals: int
    gas: int
    min_rate: int
    gas_rate: int
    min_lost: int
    gas_lost: int
    food_made: int | None = None


@dataclass(frozen=True, slots=True)
class ResearchSpan:
    pid: int
    kind: str
    start: int
    end: int
    completed: bool


@dataclass(frozen=True, slots=True)
class UpgradeState:
    done: tuple[tuple[str, int | None], ...]
    active: tuple[tuple[str, int | None, float], ...]


def research_duration_frames(kind: str) -> int:
    """Return estimated Faster-speed research duration in game loops."""
    if kind in RESEARCH_SECONDS:
        return round(RESEARCH_SECONDS[kind] * FPS)
    if kind.endswith(" Level 1"):
        return round(114 * FPS)
    if kind.endswith(" Level 2"):
        return round(136 * FPS)
    if kind.endswith(" Level 3"):
        return round(157 * FPS)
    return round(100 * FPS)


def _split_tier(kind: str) -> tuple[str, str, int | None]:
    for level in (1, 2, 3):
        suffix = f" Level {level}"
        if kind.endswith(suffix):
            return kind[: -len(suffix)], kind, level
    return kind, kind, None


def supply_at(snapshot, caps: tuple[tuple[int, int], ...], frame: int) -> Supply:
    """Compute total, army, and worker supply from snapshot counts and food_made samples."""
    workers = sum(c.count for c in snapshot.units if c.kind in WORKERS)
    army = int(sum(c.count * UNIT_SUPPLY.get(c.kind, 0) for c in snapshot.units if c.kind in ARMY))
    total = workers + army
    cap = None
    if caps:
        idx = bisect_right(caps, (frame, 10**9)) - 1
        if idx >= 0:
            cap = caps[idx][1]
    return Supply(total=total, army=army, workers=workers, cap=cap)


def economy_at(samples: tuple[tuple[int, Economy], ...], frame: int) -> Economy | None:
    """Return latest recorded PlayerStatsEvent economy sample at or before frame."""
    if not samples:
        return None
    idx = bisect_right(samples, frame, key=lambda item: item[0]) - 1
    return samples[idx][1] if idx >= 0 else None


def income_arrows(rate0: int, rate1: int, *, gas: bool = False) -> tuple[int, int]:
    """Return (leader_idx, count 0..3) comparing collection rates."""
    diff = rate0 - rate1
    if diff == 0:
        return -1, 0
    thresholds = (100, 250, 450) if gas else (200, 500, 900)
    mag = abs(diff)
    count = sum(mag >= t for t in thresholds)
    if not count:
        return -1, 0
    return (0 if diff > 0 else 1), count


def format_res(value: int) -> str:
    """Format resource counts compactly (e.g. 950 -> '950', 4200 -> '4.2k')."""
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)


def battle_cost(counts) -> tuple[int, int]:
    """Return (minerals, gas) lost for a Counter/mapping of unit_name -> count."""
    minerals = 0
    gas = 0
    items = counts.items() if hasattr(counts, "items") else counts
    for kind, n in items:
        m, g = UNIT_COST.get(kind, (0, 0))
        minerals += m * n
        gas += g * n
    return minerals, gas


def units_supply(entries) -> int:
    """Return total supply cost for an iterable of (unit_name, count) pairs."""
    items = entries.items() if hasattr(entries, "items") else entries
    return int(sum(n * UNIT_SUPPLY.get(kind, 0) for kind, n in items))


def battle_eligible(battle) -> bool:
    """Keep fights with >= 3 units lost, a lost base, or >= 300 total resources lost."""
    if len(battle.losses) >= 3:
        return True
    total = 0
    for loss in battle.losses:
        if loss.name in BASES:
            return True
        m, g = UNIT_COST.get(loss.name, (0, 0))
        total += m + g
    return total >= 300


def extract_research(game, timelines) -> tuple[ResearchSpan, ...]:
    """Match completed and late uncompleted upgrades to BasicCommandEvent starts."""
    commands: dict[tuple[int, str], list[int]] = {}
    if game is not None:
        pids = {t.pid for t in timelines}
        legacy = getattr(game, "base_build", None) == 47185
        for event in getattr(game, "game_events", ()) or ():
            if getattr(event, "name", None) != "BasicCommandEvent":
                continue
            player = getattr(event, "player", None)
            pid = getattr(player, "pid", getattr(event, "pid", None))
            if pid not in pids:
                continue
            ability = getattr(event, "ability_name", "") or ""
            kind = research_command(ability) if ability else None
            if not kind and legacy:
                kind = LEGACY_COMMANDS.get(
                    (getattr(event, "ability_link", None), getattr(event, "command_index", None))
                )
            if kind:
                commands.setdefault((pid, kind), []).append(event.frame)
        for frames in commands.values():
            frames.sort()

    spans: list[ResearchSpan] = []
    for timeline in timelines:
        pid = timeline.pid
        completed_kinds = set()
        for upg in timeline.upgrades:
            completed_kinds.add(upg.kind)
            ready = upg.frame
            candidates = [
                f
                for f in commands.get((pid, upg.kind), ())
                if 0 <= f < ready and ready - f <= _MAX_RESEARCH_SPAN
            ]
            if candidates:
                start = candidates[-1]
            else:
                start = max(0, ready - research_duration_frames(upg.kind))
            spans.append(
                ResearchSpan(pid=pid, kind=upg.kind, start=start, end=ready, completed=True)
            )

        for (cmd_pid, kind), frames in commands.items():
            if cmd_pid != pid or kind in completed_kinds or not frames:
                continue
            cmd_frame = frames[-1]
            est_end = cmd_frame + research_duration_frames(kind)
            if est_end > timeline.end:
                spans.append(
                    ResearchSpan(
                        pid=pid,
                        kind=kind,
                        start=cmd_frame,
                        end=est_end,
                        completed=False,
                    )
                )
    spans.sort(key=lambda s: (s.start, s.end, s.kind))
    return tuple(spans)


def upgrades_at(timeline, spans: tuple[ResearchSpan, ...], frame: int) -> UpgradeState:
    """Return collapsed completed upgrades and active in-progress research at frame."""
    pid = timeline.pid
    completed_families: dict[str, tuple[str, int | None]] = {}
    completed_order: list[str] = []
    completed_kinds: set[str] = set()

    for upg in timeline.upgrades:
        if upg.frame > frame:
            break
        completed_kinds.add(upg.kind)
        family, kind, level = _split_tier(upg.kind)
        if level is None and frame > upg.frame + TECH_COMPLETE_WINDOW:
            continue
        if family not in completed_families:
            completed_order.append(family)
        completed_families[family] = (kind, level)

    done = tuple(completed_families[f] for f in completed_order)

    active_list: list[tuple[str, int | None, float]] = []
    seen_active: set[str] = set()
    for span in spans:
        if span.pid != pid or span.kind in completed_kinds or span.kind in seen_active:
            continue
        if span.start <= frame < span.end:
            seen_active.add(span.kind)
            _, kind, level = _split_tier(span.kind)
            progress = max(0.0, min(1.0, (frame - span.start) / max(1, span.end - span.start)))
            active_list.append((kind, level, progress))

    return UpgradeState(done=done, active=tuple(active_list))


def cumulative_losses(battlefield, pid: int, frame: int) -> tuple[tuple[str, int], ...]:
    """Return cumulative lost unit counts for pid up to frame in UNIT_ORDER."""
    if battlefield is None:
        return ()
    entries = (
        battlefield.casualties
        if battlefield.casualties
        else ((m.frame, m.owner, m.name) for m in battlefield.losses)
    )
    counts: Counter[str] = Counter()
    for entry_frame, owner, name in entries:
        if entry_frame <= frame and owner == pid:
            counts[name] += 1
    return tuple((kind, counts[kind]) for kind in UNIT_ORDER if counts[kind])
