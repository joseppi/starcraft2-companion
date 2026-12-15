"""Observed Terran counts and explicitly separate, partial build-sheet orders."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from typing import ClassVar

from ..model import Producer
from .benchmarks import fingerprint, observed
from .producer_records import PRODUCTION
from .profiles import PROFILES
from .recordings import RECORDINGS
from .reference import (
    BASE_COMPLETIONS,
    BIRTHS,
    GAME5_HASH,
    LOSSES,
    STRUCTURE_STARTS,
    is_game5,
    production_at,
    structures_at,
)
from .spec import ADDONS, CC, HORIZON, LOOPS, STRUCTURES

# Explicit unit rows only, in seconds. Repeated seconds represent a listed batch.
# Continuous-production instructions do not imply any number of extra units.
SHEET_ORDERS = {
    # https://lotv.spawningtool.com/build/200562/
    "7a0faacf668cb58736ac7af2641692fc10c6ee3b4a96a6f19f7c5c160e2619b3": {
        "Reaper": (87,),
        "Marine": (119, 228),
        "Hellion": (190,) * 4,
        "Liberator": (222,),
        "Medivac": (330, 330, 365, 365, 406),
        "Widow Mine": (382, 382, 405, 405),
    },
    # https://lotv.spawningtool.com/build/98497/ mentions Marines without a count.
    "56b74df70bd02201178bb4b9280dfde2d11bda3726a2dc10ce89891b11f6125c": {
        "Reaper": (87,),
        "Marine": (),
        "Marauder": (265, 265),
    },
    # https://lotv.spawningtool.com/build/124192/ (the linked AI demo is a different matchup)
    "8484ceaa7aa000c9320ec98a86768ddc14d64147d0cc3b0532e102f1fcc08c89": {
        "SCV": (0, 13, 25, 58, 71, 83, 126, 148),
        "Marine": (89, 107, 126, 144, 162),
        "Marauder": (118, 141, 172),
    },
    # https://lotv.spawningtool.com/build/47250/
    "9d22144edbd2e89e2fabaa7a458ef5cde300a95f4e2916560a1e26bbb338f568": {
        "Reaper": (97, 129),
        "Cyclone": (139,),
        "Siege Tank": (210, 253, 289, 337),
        "Raven": (221, 323),
        "Hellion": (322,),
    },
}


OTHER_MODE = {"Hellion": "Hellbat", "Hellbat": "Hellion"}


def unreplaced_losses(track, t):
    """Last completion before a loss, cleared by a replacement anywhere in the army."""
    if track.sheet:
        return {}
    frame = round(t * LOOPS, 6)
    result = {}
    for kind, (born, lost) in track.units.items():
        exits = bisect_right(lost, frame)
        if not exits or kind == "MULE":
            continue
        # A mode switch creates an exit and an arrival on the same frame.
        # Subtract paired events so a transformation neither kills nor
        # replaces a unit, including a batch transforming during a fight.
        if (other := OTHER_MODE.get(kind)) and other in track.units:
            arrivals, departures = track.units[other]
            losses = Counter(lost[:exits]) - Counter(arrivals)
            if not losses:
                continue
            trained = (Counter(born) + Counter(arrivals)) - (Counter(lost) + Counter(departures))
            last_birth = max((f for f in trained if f <= frame), default=-1)
            last_loss = max(losses)
        else:
            births = bisect_right(born, frame)
            last_birth = born[births - 1] if births else -1
            last_loss = lost[exits - 1]
        if last_loss > last_birth:
            result[kind] = last_birth
    return result


class GameFive:
    sheet = False
    third_start = STRUCTURE_STARTS[CC][2] / LOOPS
    units: ClassVar = {
        unit: (sorted(f for _, name, frames in BIRTHS if name == unit for f in frames), losses)
        for unit, losses in LOSSES.items()
    }

    def units_at(self, t):
        alive = production_at(t, surviving=True)
        if not alive["Siege Tank"]:
            del alive["Siege Tank"]
        frame = round(t * LOOPS, 6)
        workers = [bisect_right(frames, frame) for _, unit, frames in BIRTHS if unit == "SCV"]
        workers[0] += 12
        return alive, workers[: bisect_right(BASE_COMPLETIONS, frame)]

    buildings_at = staticmethod(structures_at)

    def card_events(self, cutoff):
        births = {"SCV": [0]}
        for _, name, frames in BIRTHS:
            births.setdefault(name, []).extend(frames)
        return _in_range(births, STRUCTURE_STARTS, cutoff)


def _in_range(births, starts, cutoff):
    """Reserve places for types appearing in this opening, including those later lost."""
    end = round(cutoff * LOOPS, 6)
    units = {
        name: tuple(sorted(f / LOOPS for f in frames if 0 < f <= end))
        for name, frames in births.items()
        if any(f <= end for f in frames)
    }
    return units, tuple(k for k, frames in starts.items() if frames and frames[0] <= end)


@dataclass
class Recording:
    units: dict
    buildings: dict
    sheet = False

    @property
    def third_start(self):
        starts = self.buildings[CC][0]
        return starts[2] / LOOPS if len(starts) >= 3 else None

    def units_at(self, t):
        f = round(t * LOOPS, 6)
        counts = {}
        for kind, (born, lost) in self.units.items():
            n = bisect_right(born, f) - bisect_right(lost, f)
            if n or kind == "SCV":
                counts[kind] = n
        return counts, []

    def buildings_at(self, t):
        f = round(t * LOOPS, 6)
        counts = {}
        for kind, series in self.buildings.items():
            started, done, lost, canceled = (bisect_right(times, f) for times in series)
            complete, pending = done - lost, started - done - canceled
            if complete or pending:
                counts[kind] = complete, pending
        return counts

    def card_events(self, cutoff):
        return _in_range(
            {name: data[0] for name, data in self.units.items()},
            {name: data[0] for name, data in self.buildings.items()},
            cutoff,
        )


@dataclass
class Sheet:
    third_start = None
    units: dict
    starts: dict
    sheet = True

    def units_at(self, t):
        return {k: bisect_right(times, t) if times else None for k, times in self.units.items()}, []

    def buildings_at(self, t):
        return {k: (n, 0) for k, times in self.starts.items() if (n := bisect_right(times, t))}

    def card_events(self, cutoff):
        return {k: tuple(t for t in times if t < cutoff) for k, times in self.units.items()}, tuple(
            self.starts
        )


def producers_for(build):
    """Only display events from this exact opening, player and selected cutoff."""
    if build.plan:
        return []
    game5 = build.cutoff <= HORIZON and is_game5(build)
    if game5:
        key = GAME5_HASH, 1
    elif track := observed(build):
        key = build.origin, track.pid
        if track.producers:
            return [r for r in track.producers if r.start < build.cutoff * LOOPS]
    else:
        profile = PROFILES.get(fingerprint(build))
        if not profile or build.cutoff * LOOPS > RECORDINGS.get(profile[:2], (0,))[0]:
            return []
        key = profile[:2]
    rows = [Producer.model_validate(r) for r in PRODUCTION.get(key, ())]
    return [r for r in rows if r.start < build.cutoff * LOOPS]


def counts_for(build):
    if build.plan:
        return None
    if build.cutoff <= HORIZON and is_game5(build):
        return GameFive()
    key = fingerprint(build)
    if track := observed(build):
        return Recording(track.units, track.buildings)
    if key not in PROFILES:
        return None
    sha, player, _ = PROFILES[key]
    if sha:
        data = RECORDINGS.get((sha, player))
        if data and build.cutoff * LOOPS <= data[0]:
            return Recording(data[1], data[2])
    elif key in SHEET_ORDERS:
        starts = {CC: [0]}
        for cue in build.visible:
            if cue.structure in STRUCTURES or cue.structure in ADDONS:
                starts.setdefault(cue.structure, []).append(cue.at)
        units = {
            k: times
            for k, times in SHEET_ORDERS[key].items()
            if not times or times[0] < build.cutoff
        }
        if units:
            return Sheet(units, starts)
    return None
