"""Compare observed starts with the selected opening, keeping its saved copy intact."""

from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass

from companion.model import ADDONS, loop_tenths, stamp
from companion.planning.benchmarks import observed
from companion.planning.reference import GAME5_DROP, GAME5_HASH, ROWS, is_game5
from companion.planning.spec import LOOPS
from companion.research import RESEARCH, RESEARCH_NAMES

from . import shared

HOME_BASE = {"Terran": "Command Center", "Zerg": "Hatchery", "Protoss": "Nexus"}


@dataclass(frozen=True)
class RecordedStart:
    """A session cue. The saved Terran Build schema stays unchanged."""

    at: float
    structure: str
    supply: int | None
    parent: str = ""
    parent_id: str = ""
    enabled: bool = True

    @property
    def label(self):
        return self.structure


@dataclass(frozen=True)
class SessionBuild:
    name: str
    player: str
    race: str
    matchup: str
    origin: str
    cutoff: int
    cues: tuple[RecordedStart, ...]
    game5: bool = False
    source = "Replay"
    plan = track = None

    @property
    def visible(self):
        return self.cues


def trainer_available(build):
    """Keep the nine reviewed milestones off edited and shortened practice builds."""
    verified = build.game5 if isinstance(build, SessionBuild) else is_game5(build)
    return verified and build.cutoff * LOOPS > GAME5_DROP.ready


def coaching_build(side):
    if side.build:
        return side.build.model_copy(deep=True)
    recording = side.recording
    if not recording:
        raise ValueError("This opening needs its replay timing data.")
    cues = []
    for step in shared.opening_steps(recording):
        if step.frame >= side.duration * LOOPS:
            break
        # A tracker reports morph and research completions. Never compare those
        # against live construction starts. An egg needs a confirmed birth.
        if step.action != "Build" and not (step.action == "Overlord" and step.ready):
            continue
        supply = int(step.supply) if step.supply is not None and step.sample == step.frame else None
        cues.extend(RecordedStart(step.frame / LOOPS, step.name, supply) for _ in range(step.count))
    card = recording.card
    # The order can be within the selected duration even if its completion isn't.
    orders = {order.name: order.frame for order in getattr(card, "research", None) or ()}
    game5 = (
        side.origin == card.origin == GAME5_HASH
        and side.pid == card.pid == 1
        and side.race == "Terran"
        and card.matchup == "TvZ"
        and not getattr(card, "practice_match", False)
    )
    if game5:
        # Also support reviewed openings saved before research orders were recorded.
        for loop, _, kind, *_ in ROWS:
            if loop >= side.duration * LOOPS:
                break
            if kind == "Orbital Command":
                cues.append(RecordedStart(loop / LOOPS, kind, None))
            elif kind in RESEARCH:
                orders[kind] = loop
    cues.extend(
        RecordedStart(loop / LOOPS, name, None)
        for name, loop in orders.items()
        if loop < side.duration * LOOPS
    )
    if not cues:
        raise ValueError("No recorded construction or research starts for this opening.")
    # Give the upgrade the first hint on simultaneous construction and research.
    cues.sort(key=lambda c: (c.at, c.structure not in RESEARCH_NAMES))
    return SessionBuild(
        side.title,
        side.player,
        side.race,
        recording.card.matchup,
        side.origin,
        side.duration,
        tuple(cues),
        game5,
    )


def clock_text(loop):
    tenths = loop_tenths(loop)
    return f"{stamp(tenths // 10)}.{tenths % 10}"


def difference(actual, target):
    """Signed tenths for the Play table. Avoid displaying negative zero."""
    tenths = loop_tenths(actual - target)
    if not tenths:
        return "0.0s", "#b6ddff"
    sign, color = ("+", "#ffca77") if tenths > 0 else ("−", "#72e6ca")
    return f"{sign}{abs(tenths) / 10:.1f}s", color


def practice_targets(build):
    """Return exact Game 5 reference loops only for the unchanged Game 5 build."""
    targets = {}
    if not is_game5(build):
        return build, targets
    timed = build.model_copy(deep=True)
    starts = defaultdict(list)
    producers = {}
    for loop, uid, kind, *parent in ROWS:
        if loop >= timed.cutoff * LOOPS:
            break
        producers[uid] = kind
        name = f"{producers[parent[0]]} {kind}" if kind in ADDONS else kind
        starts[name].append(loop)
    counts = Counter()
    for cue in timed.visible:
        name = f"{cue.parent} {cue.structure}" if cue.structure in ADDONS else cue.structure
        index = counts[name]
        counts[name] += 1
        if index < len(starts[name]):
            loop = starts[name][index]
            cue.at = loop / LOOPS
            # SC2 reports the initial Command Center as present at game start.
            number = index + (2 if name == "Command Center" else 1)
            targets[name, number] = (cue, loop)
    return timed, targets


def selected_targets(build):
    """Use verified replay loops where available, or the user's saved cue times."""
    if isinstance(build, SessionBuild):
        timed = deepcopy(build)
        seen = Counter({HOME_BASE[build.race]: 1})
        targets = {}
        for cue in timed.visible:
            seen[cue.structure] += 1
            targets[cue.structure, seen[cue.structure]] = cue, round(cue.at * LOOPS)
        return timed, targets
    if is_game5(build):
        return practice_targets(build)
    timed = build.model_copy(deep=True)
    track = observed(build)
    targets = {}
    seen = Counter({"Command Center": 1})
    for cue in timed.visible:
        name = f"{cue.parent} {cue.structure}" if cue.structure in ADDONS else cue.structure
        seen[name] += 1
        loop = round(cue.at * LOOPS)
        if track and name in track.buildings:
            starts = track.buildings[name][0]
            i = seen[name] - 1
            # A cancelled order or a different producer can change the ordinal.
            # Don't transfer that start to an unrelated cue.
            if i < len(starts) and abs(starts[i] - loop) < LOOPS:
                loop = starts[i]
        cue.at = loop / LOOPS
        targets[name, seen[name]] = (cue, loop)
    return timed, targets
