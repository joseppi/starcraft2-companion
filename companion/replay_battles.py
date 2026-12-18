"""Group recorded enemy kills in world coordinates, independently of playback speed."""

from bisect import bisect_right
from collections import Counter, deque
from dataclasses import dataclass, replace
from heapq import merge
from math import hypot
from operator import attrgetter

from .opponents.tracker import FPS
from .replay_timeline import ARMY, WORKERS

QUIET = round(12 * FPS)
RADIUS = 10
ARMY_RADIUS = 22
BASE_RADIUS = 16


@dataclass(frozen=True, slots=True)
class Loss:
    frame: int
    owner: int
    name: str
    x: float
    y: float
    killer_tag: int | None = None
    killer: str = ""


@dataclass(frozen=True, slots=True)
class Battle:
    """A stable identifier and only the losses visible at the requested replay loop."""

    number: int
    losses: tuple[Loss, ...]
    closed: int | None = None

    @property
    def label(self):
        # A..Z, then A1..Z1, A2..Z2 when past 26 battles. Never recycle a label.
        index, letter = divmod(self.number - 1, 26)
        return chr(65 + letter) if not index else f"{chr(65 + letter)}{index}"

    @property
    def start(self):
        return self.losses[0].frame

    @property
    def last(self):
        return self.losses[-1].frame

    @property
    def center(self):
        recent = self.losses
        if self.closed is None:
            i = bisect_right(recent, self.last - QUIET, key=attrgetter("frame"))
            recent = recent[i:]
        return centroid(recent)

    def counts(self, pid):
        return Counter(m.name for m in self.losses if m.owner == pid)

    @property
    def attacker(self):
        """One confirmed unit, never an inference from unit type or proximity."""
        first = self.losses[0]
        if (
            first.killer_tag
            and first.killer
            and all(
                m.killer_tag == first.killer_tag
                and m.killer == first.killer
                and m.owner == first.owner
                for m in self.losses
            )
        ):
            return first.killer
        return ""

    @property
    def harass(self):
        return any(m.name in WORKERS for m in self.losses)

    def at(self, frame):
        if frame < self.start:
            return None
        if self.closed is not None and frame >= self.closed:
            return self
        count = bisect_right(self.losses, frame, key=attrgetter("frame"))
        return replace(self, losses=self.losses[:count], closed=None)


def centroid(marks):
    return sum(m.x for m in marks) / len(marks), sum(m.y for m in marks) / len(marks)


def _base_anchor(frame, x, y, bases):
    """Return a stable anchor for the nearest active base within BASE_RADIUS, else None."""
    best, best_dist = None, BASE_RADIUS
    for b in bases:
        if b.frame <= frame and (b.until is None or frame < b.until):
            d = hypot(x - b.x, y - b.y)
            if d <= best_dist:
                best_dist = d
                best = (b.owner, round(b.x), round(b.y))
    return best


class _Fight:
    def __init__(self, base_anchor=None):
        self.losses = []
        self.recent = deque()
        self.army_losses = 0
        self.last_activity = 0
        self.base_anchor = base_anchor

    def add(self, loss):
        self.losses.append(loss)
        self.recent.append(loss)
        self.last_activity = max(self.last_activity, loss.frame)
        if loss.name in ARMY:
            self.army_losses += 1

    def collect_flanks(self, active):
        # A first hit on each flank can precede the close pair that establishes
        # the fight. Check against that original pair, never a chain of neighbors.
        if len(self.losses) != 2 or self.army_losses != 2:
            return
        pair = tuple(self.losses)
        for other in tuple(active):
            if len(other.losses) != 1 or not other.army_losses:
                continue
            if (
                self.base_anchor is not None
                and other.base_anchor is not None
                and self.base_anchor != other.base_anchor
            ):
                continue
            hit = other.losses[0]
            if any(hypot(m.x - hit.x, m.y - hit.y) <= ARMY_RADIUS for m in pair):
                self.add(hit)
                active.remove(other)
        if len(self.losses) > 2:
            # Only active hits have joined. Rebuild their order for replay seeks.
            self.losses.sort(key=attrgetter("frame"))
            self.recent = deque(self.losses)

    def distance(self, event, anchor=None):
        if self.base_anchor is not None and anchor is not None:
            if self.base_anchor != anchor:
                return float("inf")
            cx, cy = centroid(self.recent)
            return hypot(cx - event.x, cy - event.y)
        # A damage sample can keep a fight open past its last casualty. Keep that
        # location as the anchor so a batch of samples cannot move the front.
        cutoff = min(event.frame - QUIET, self.losses[-1].frame - 1)
        while self.recent[0].frame <= cutoff:
            self.recent.popleft()
        # A cluster of military deaths can spread over a wider front. Neither a
        # lone pickoff nor a worker raid should extend its reach into another fight.
        wide = self.army_losses >= 2 and event.name in ARMY
        x, y = centroid(self.recent)
        offset = hypot(x - event.x, y - event.y)
        nearest = float("inf")
        for mark in self.recent:
            radius = ARMY_RADIUS if wide and mark.name in ARMY else RADIUS
            # Follow a retreat without joining distant fronts through a chain of deaths.
            if offset <= 1.5 * radius:
                gap = hypot(mark.x - event.x, mark.y - event.y)
                if gap <= radius:
                    nearest = min(nearest, gap)
        return nearest


def battles(losses, end, *, contacts=(), bases=()):
    """Only losses start fights. Nearby damage samples reset the same quiet timer."""
    finished = []
    active = []
    for event in merge(losses, contacts, key=attrgetter("frame")):
        anchor = _base_anchor(event.frame, event.x, event.y, bases) if bases else None
        nearest, distance = None, float("inf")
        ongoing = []
        for fight in active:
            if fight.last_activity + QUIET <= event.frame:
                finished.append(fight)
                continue
            ongoing.append(fight)
            gap = fight.distance(event, anchor)
            if gap < distance:
                nearest, distance = fight, gap
        active = ongoing
        if not isinstance(event, Loss):
            if nearest is not None:
                nearest.last_activity = event.frame
            continue
        if nearest is None:
            nearest = _Fight(anchor)
            active.append(nearest)
        elif nearest.base_anchor is None and anchor is not None:
            nearest.base_anchor = anchor
        nearest.add(event)
        nearest.collect_flanks(active)
    fights = sorted(finished + active, key=lambda f: f.losses[0].frame)
    return tuple(
        Battle(i, tuple(fight.losses), min(end, fight.last_activity + QUIET))
        for i, fight in enumerate(fights, 1)
    )
