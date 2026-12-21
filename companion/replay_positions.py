"""Own-side army samples from a completed bot match, joined to tracker lifetimes."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from operator import itemgetter

from .replay_field import Mark, point
from .replay_motion import BUCKET, lerp
from .replay_timeline import ARMY

POSITION_INTERVAL = 24
MAX_SIDE_POINTS = 200_000
# Allow for the participant's step size, but never bridge a missed observation.
MAX_GAP = POSITION_INTERVAL + 8


@dataclass(slots=True)
class Track:
    owner: int
    tag: int
    name: str
    start: int
    stop: int
    points: list[tuple[int, float, float]]

    def at(self, frame):
        i = max(0, bisect_right(self.points, frame, key=itemgetter(0)) - 1)
        t, x, y = self.points[i]
        if t < frame and i + 1 < len(self.points):
            end, u, v = self.points[i + 1]
            if end - t > MAX_GAP:
                # The unit may have boarded a transport. Do not draw a crossing.
                return None
            x, y = lerp((x, y), (u, v), (frame - t) / (end - t))
        return Mark(
            min(t, frame),
            self.owner,
            self.name,
            x,
            y,
            "army",
            tag=self.tag,
            estimated=t != frame,
            sampled=True,
        )


class RecordedArmy:
    """Only override estimates for sampled, living units. Leave battle evidence alone."""

    def __init__(self):
        self.buckets = defaultdict(list)
        self.bounds = None

    def add(self, track):
        # Fit the schematic map once, after matching the owner, tag and lifetime.
        _, x, y = track.points[0]
        left, bottom, right, top = self.bounds or (x, y, x, y)
        for frame, x, y in track.points:
            if frame >= track.stop:
                break  # A death location can anchor the final leg without being a sample.
            left, bottom = min(left, x), min(bottom, y)
            right, top = max(right, x), max(top, y)
        self.bounds = left, bottom, right, top
        for bucket in range(track.start // BUCKET, (track.stop - 1) // BUCKET + 1):
            self.buckets[bucket].append(track)

    def on_map(self, frame, ordinary):
        observed = {
            track.tag: track.at(frame)
            for track in self.buckets.get(frame // BUCKET, ())
            if track.start <= frame < track.stop
        }
        other = []
        for mark in ordinary:
            if mark.tag not in observed:
                other.append(mark)
            elif observed[mark.tag] is None and mark.frame == frame and not mark.estimated:
                # Tracker cells can fill a gap, but snapping to one mid-path causes jitter.
                # Keep the unit individual without changing the original combat contact.
                observed[mark.tag] = replace(mark, sampled=True)
        return tuple(other) + tuple(m for m in observed.values() if m is not None)


class PositionRecorder:
    def __init__(self, rows, end):
        self.rows = rows
        self.end = end
        self.active = {}
        self.army = RecordedArmy()

    @classmethod
    def load(cls, log, origin, players, end):
        """A missing or invalid optional log must never cost us the replay."""
        if (
            not isinstance(log, dict)
            or log.keys() != {"version", "origin", "samples"}
            or type(log.get("version")) is not int
            or log["version"] != 1
            or log.get("origin") != origin
            or not isinstance(samples := log.get("samples"), list)
            or not 0 < len(samples) <= 2 * MAX_SIDE_POINTS
        ):
            return None
        rows = defaultdict(list)
        counts = dict.fromkeys(players, 0)
        for row in samples:
            if not isinstance(row, list) or len(row) != 5:
                return None
            owner, tag, frame, x, y = row
            if (
                type(owner) is not int
                or owner not in counts
                or type(tag) is not int
                or not 0 < tag <= 0xFFFFFFFF
                or type(frame) is not int
                or not 0 <= frame <= end
                or point((x, y)) is None
            ):
                return None
            points = rows[owner, tag]
            counts[owner] += 1
            if counts[owner] > MAX_SIDE_POINTS or (points and frame <= points[-1][0]):
                return None
            points.append((frame, x, y))
        return cls(rows, end)

    def change(self, event, unit):
        # A Ling, its cocoon and the resulting Baneling share one tag.
        key = unit.owner, event.unit_id
        if key not in self.rows:
            return
        died = event.name == "UnitDiedEvent"
        name = unit.kind if not died and unit.ready and unit.kind in ARMY else None
        where = point(getattr(event, "location", None))
        if key in self.active:
            if name == self.active[key][0]:
                return
            self.close(key, event.frame, where if died else None)
        if name:
            self.active[key] = name, event.frame, where

    def close(self, key, stop, death=None):
        name, start, birth = self.active.pop(key)
        rows = self.rows[key]
        points = rows[bisect_left(rows, (start,)) : bisect_left(rows, (stop,))]
        if not points:
            return
        # Use the tracker at the ends of short intervals. Never extend a track
        # to the end of a game after capture stopped or reached its size limit.
        if start < points[0][0] <= start + MAX_GAP and birth:
            points.insert(0, (start, *birth))
        if death and stop - points[-1][0] <= MAX_GAP:
            points.append((stop, *death))
        # A morph can lack a location until its first sample. Only bridge that
        # short delay, never backfill a later sighting across a missed interval.
        if points[0][0] - start > POSITION_INTERVAL:
            start = points[0][0]
        stop = min(stop, points[-1][0] + POSITION_INTERVAL + 1)
        self.army.add(Track(*key, name, start, stop, points))

    def finish(self):
        for key in list(self.active):
            self.close(key, self.end + 1)
        return self.army if self.army.buckets else None
