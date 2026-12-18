"""Estimate the first Zerg wave from completed units of one family."""

from itertools import pairwise

from ..opponents.tracker import FPS, LIMIT
from ..planning.counts import Recording
from .openings import Estimate

ROACHES = ("Roach", "Ravager")
LINGS = ("Zergling", "Baneling")
MUTAS = ("Mutalisk",)
FAMILIES = (ROACHES, LINGS, MUTAS)

# The first qualifying group starts the search. Bound continuous production,
# separate later batches and tolerate a single isolated loss.
WINDOW = round(60 * FPS)
PAUSE = round(20 * FPS)
LOSS_WINDOW = round(8 * FPS)


def family(point):
    if point:
        names = dict(point.counts).keys()
        return next((kinds for kinds in FAMILIES if names and names <= set(kinds)), None)
    return None


def first_wave(seed, units, *, losses=None, attacks=None):
    """Keep the original family and minimum. Never sum successive reinforcements."""
    kinds = family(seed)
    if not kinds:
        return seed
    events = {k: units[k] for k in kinds if k in units}
    recording = Recording(events, {})
    # A morph removes its parent from the living count, but isn't a casualty.
    deaths = sorted(
        t
        for k, (_, exits) in events.items()
        for t in (losses.get(k, ()) if losses is not None else exits)
        if t >= seed.frame
    )
    end = min(seed.frame + WINDOW, LIMIT)
    for first, second in pairwise(deaths):
        if second - first <= LOSS_WINDOW:
            end = min(end, first - 1)
            break
    if end <= seed.frame:
        return seed

    batches = {t for born, _ in events.values() for t in born if seed.frame < t <= end}
    groups = {seed.frame: dict(seed.counts)}
    last = seed.frame
    morph = kinds[1] if len(kinds) > 1 else None
    minimum = sum(groups[last].values())
    required = groups[last].get(morph, 0)
    for frame in sorted(batches):
        if frame - last > PAUSE:
            break
        last = frame
        alive, _ = recording.units_at(frame / FPS)
        if (
            all(n > 0 for n in alive.values())
            and sum(alive.values()) >= minimum
            and alive.get(morph, 0) >= required
        ):
            groups[frame] = alive

    def rank(frame):
        counts = groups[frame]
        # A completed morph can leave the headcount unchanged. Otherwise keep
        # the earliest completion, even if a replacement later restores it.
        return sum(counts.values()), counts.get(morph, 0), -frame

    best = max(groups, key=rank)
    peak, morphs, _ = rank(best)
    order = None
    if attacks:
        # Ignore small scouting orders while production is ramping up. A group
        # ordered together at >=75% of peak can precede a few reinforcements.
        supported = {}
        for ready, at in attacks(kinds, seed.frame, min(last + PAUSE, end)):
            if ready in groups:
                size, transformed, _ = rank(ready)
                if 4 * size >= 3 * peak and transformed >= morphs:
                    supported.setdefault(ready, at)
        if supported:
            best = max(supported, key=rank)
            order = supported[best]
    return Estimate(frame=best, counts=tuple(groups[best].items()), order_frame=order)
