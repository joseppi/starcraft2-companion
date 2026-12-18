"""Production checkpoints for replay sides without a reviewed army."""

from bisect import bisect_right
from collections import defaultdict
from functools import partial

from ..opponents.moves import OUTGOING
from ..opponents.tracker import FPS, LIMIT
from ..planning.counts import Recording
from ..planning.readiness import REVIEWED, terran_estimate
from ..replay_timeline import LOSS_WINDOW, PlayerTimeline
from .openings import FOCUS, Estimate
from .zerg_waves import LINGS, MUTAS, ROACHES, family, first_wave

EARLY = round(360 * FPS)
MUTALISKS = round(390 * FPS)
PRESSURE = {"Pressure", "Timing", "Proxy"}
GATEWAY = ("Stalker", "Adept", "Zealot")


def _group(units, through, kinds, minimum=1, *, after=0, require=()):
    """First loop with the core and its support alive. Support cannot replace fighters."""
    if after > through or any(name not in units for name, _ in require):
        return None
    names = (*kinds, *(name for name, _ in require))
    events = {k: units[k] for k in names if k in units}
    recording = Recording(events, {})
    frames = {max(t, after) for born, _ in events.values() for t in born if t <= through}
    for frame in sorted(frames):
        alive, _ = recording.units_at(frame / FPS)
        if any(n < 0 for n in alive.values()) or sum(alive.get(k, 0) for k in kinds) < minimum:
            continue
        if all(alive.get(k, 0) >= n for k, n in require):
            return Estimate(frame=frame, counts=tuple(alive.items()))
    return None


def _first(*groups):
    return min((g for g in groups if g), key=lambda g: g.frame, default=None)


def _zerg(tag, units, through):
    def morph(name, count):
        # A Ling–Bane or Ravager wave needs the completed morphs as well as its size.
        born = units.get(name, ((), ()))[0]
        return ((name, count),) if sum(t <= FOCUS for t in born) >= count else ()

    group = partial(_group, units, through)
    if point := _group(units, max(through, MUTALISKS), MUTAS, OUTGOING["mutalisk"][1]):
        return point
    if point := group(ROACHES, OUTGOING["roach"][1], require=morph("Ravager", 1)):
        return point
    if tag in PRESSURE:
        return group(LINGS, OUTGOING["speed"][1], require=morph("Baneling", 2))
    if tag in {"Standard", "Eco"}:
        # A home force can cover several bases. No selection or move is implied.
        return (
            group(("Hydralisk",), 3)
            or _first(
                group(("Zergling",), 6, require=(("Queen", 4),)),
                group(("Zergling",), 12, require=(("Queen", 3),)),
            )
            or group(("Queen",), 6)
        )
    return None


def _protoss(tag, units, upgrades, through):
    group = partial(_group, units, through)
    blink = upgrades.get("Blink")
    if point := group(("Oracle",), OUTGOING["oracle"][1]) or group(("Dark Templar",), 2):
        return point
    if blink and (point := group(("Stalker",), OUTGOING["blink"][1], after=blink)):
        return point
    if point := group(("Immortal",), OUTGOING["immortal"][1]):
        return point
    # A later upgrade must not suppress a valid earlier Gateway group. When Blink
    # is in this window, don't backdate it to Stalkers that died before research.
    gateway = not blink or blink > through
    if tag in PRESSURE and gateway and (point := group(GATEWAY, OUTGOING["gateway"][1])):
        return point
    if point := _first(
        group(("Phoenix",), 2),
        group(("Void Ray",)),
        group(GATEWAY, 2, require=(("Warp Prism", 1),)),
        *(group((unit,)) for unit in ("Archon", "Disruptor", "Colossus", "Tempest", "Carrier")),
    ):
        return point
    if tag in {"Standard", "Eco"} and gateway:
        return _first(
            group(GATEWAY, 4),
            group(GATEWAY, 3, require=(("Sentry", 1),)),
            group(GATEWAY, 2, require=(("Observer", 1),)),
        )
    return None


def estimate(race, tag, units, upgrades, *, losses=None, attacks=None):
    """Use completed, coexisting units. A production checkpoint never infers an order."""
    if race == "Terran":
        if point := terran_estimate(units, tag == "Proxy"):
            return Estimate(frame=point.frame, counts=point.counts)
        return None

    # A later tech transition must not replace an already complete opening.
    for through in (EARLY, LIMIT):
        if race == "Zerg" and (point := _zerg(tag, units, through)):
            return first_wave(point, units, losses=losses, attacks=attacks)
        if race == "Protoss" and (point := _protoss(tag, units, upgrades, through)):
            return point
    return None


def wave_card(card):
    return (
        card.race == "Zerg"
        and not card.practice_match
        and (card.origin, card.pid) not in REVIEWED
        and family(card.estimate) is not None
    )


def needs_estimate(card, *, waves=False):
    if waves:
        return wave_card(card) and not card.estimate.order_frame
    return not card.estimate and not card.practice_match and (card.origin, card.pid) not in REVIEWED


def from_history(card, steps, data, *, waves=False):
    """Recover a checkpoint from an older verified snapshot without opening the replay."""
    if not needs_estimate(card, waves=waves):
        return card
    track = PlayerTimeline.from_dict(data)
    if track.id != card.id or track.end < card.end:
        return card
    worker = {"Terran": "SCV", "Zerg": "Drone", "Protoss": "Probe"}[card.race]
    if not any(row.kind == worker and row.count == 12 for row in track.at(0).units):
        return card
    units = defaultdict(lambda: ([], []))
    losses = defaultdict(list)
    previous = {}
    for state in track.history:
        if state.frame > card.end:
            break
        current = {row.kind: row.count for row in state.units}
        if card.race == "Zerg":
            # Only the rolling enemy-kill counter distinguishes a casualty
            # from a morph in an older timeline. Account for expired losses.
            for row in state.units:
                if row.lost:
                    times = losses[row.kind]
                    recent = len(times) - bisect_right(times, state.frame - LOSS_WINDOW)
                    if row.lost > 200:
                        return card
                    times.extend([state.frame] * (row.lost - recent))
        for name in current.keys() | previous.keys():
            delta = current.get(name, 0) - previous.get(name, 0)
            if delta and state.frame:
                if abs(delta) > 200:
                    return card
                units[name][delta < 0].extend([state.frame] * abs(delta))
        previous = current
    upgrades = {s.name: s.frame for s in steps if s.action == "Upgrade" and s.frame <= card.end}
    point = estimate(card.race, card.tag, units, upgrades, losses=losses)
    return card.model_copy(update={"estimate": point}) if point else card
