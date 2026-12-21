"""Approximate replay paths. Recorded fixes always override inferred orders."""

import itertools
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass, replace
from math import ceil, cos, dist, sin, sqrt

from .opponents.moves import CONTROL_GROUPS, MOVE_EVENTS
from .opponents.selection import SelectionTracker
from .opponents.tracker import FPS
from .replay_field import Mark, point
from .replay_workers import MAP_WORKERS, MINING, REPAIRS, assignments, worker_action, worker_on_map

# Approximate game units per Faster second. Upgrades and temporary buffs vary.
SPEED = {
    "Zergling": 5.5,
    "Baneling": 4.1,
    "Reaper": 5.25,
    "Hellion": 5.95,
    "Medivac": 4.2,
    "Overlord": 1.4,
    "Ultralisk": 4.1,
    "Mutalisk": 5.6,
    "Stalker": 4.13,
    "Phoenix": 5.95,
    "Siege Tank": 3.15,
}
MOVE = {"Attack", "AttackMove", "Move", "ScanMove", "RightClick", "Patrol"}
STOP = {"Stop", "HoldPosition"}
BUCKET = round(5 * FPS)


@dataclass(frozen=True, slots=True)
class Order:
    frame: int
    target: tuple | None
    queued: bool = False
    action: str = "move"
    target_end: int | None = None


def _update_selection(tracker, event, game, invalid):
    """A fresh active selection cannot repair a damaged saved group."""
    player, group = event.player, event.control_group
    reset = (
        event.name == "SelectionEvent" and event.mask_type == "ZeroIndices" and not event.mask_data
    )
    if reset and group == 10:
        player.selection_errors = 0
    getattr(tracker, "handle" + event.name)(event, game)
    if event.name == "GetControlGroupEvent":
        if group in invalid:
            player.selection_errors += 1
    elif event.name == "DeleteControlGroupEvent":
        invalid.discard(group)
    elif group != 10:
        if player.selection_errors:
            invalid.add(group)
        elif reset or event.name == "SetControlGroupEvent":
            invalid.discard(group)


def orders(game, owners, workers):
    """Use a private full decode. Never update selection state on a shared replay."""
    tracker = SelectionTracker()
    tracker.handleInitGame(None, game)
    result = defaultdict(list)
    moving = {}
    invalid_groups = defaultdict(set)
    for event in game.game_events:
        player = getattr(event, "player", None)
        if player is None or player.pid not in owners:
            continue
        pid, name = player.pid, event.name
        if name in CONTROL_GROUPS:
            _update_selection(tracker, event, game, invalid_groups[pid])
            if name != "DeleteControlGroupEvent":
                moving.pop(pid, None)
            continue
        if not name.endswith("CommandEvent") or player.selection_errors:
            continue
        ability = event.ability_name or ""
        queued = event.flag.get("queued", False)
        update = name.startswith("UpdateTarget")
        if update:
            if pid not in moving:
                continue
            # An updated target can carry an unrelated ability label. It belongs
            # to the player's original command, including its shift-queue flag.
            move, ability, worker_queued = moving[pid]
        else:
            move = name in MOVE_EVENTS and (ability in MOVE or event.flag.get("smart_click"))
            worker_queued = queued
            moving.pop(pid, None)
            if move or ability == "Gather" or ability in REPAIRS:
                moving[pid] = move, ability, queued
        target = point(getattr(event, "location", None))
        if not target and ability not in STOP and ability not in MINING:
            continue
        tags = [u.id for u in player.selection[10] if owners[pid].get(u.id, -1) >= event.frame]
        action = (
            worker_action(game, event, ability, move) if any(t in workers for t in tags) else None
        )
        if not move and ability not in STOP:
            if not action:
                continue
            tags = [t for t in tags if t in workers]
        target_end = None
        if ability in REPAIRS and getattr(event, "target_unit_id", None):
            target_end = getattr(getattr(event, "target", None), "died_at", None)
        for i, tag in enumerate(tags):
            dest = target
            if target and len(tags) > 1 and action != "base_repair":
                # Spread a group around a single click instead of stacking all its icons.
                r = 0.62 * sqrt(i)
                dest = target[0] + r * cos(i * 2.4), target[1] + r * sin(i * 2.4)
            if tag in workers:
                if update and worker_queued and result[tag] and result[tag][-1].queued:
                    result[tag].pop()
                result[tag].append(Order(event.frame, dest, worker_queued, action, target_end))
            else:
                result[tag].append(Order(event.frame, dest, queued))
    return result


def lerp(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


@dataclass(slots=True)
class Leg:
    mark: Mark
    start: int
    stop: int
    a: tuple
    b: tuple

    def at(self, frame):
        if frame == self.mark.frame or self.a == self.b == (self.mark.x, self.mark.y):
            return self.mark
        x, y = lerp(self.a, self.b, (frame - self.start) / (self.stop - self.start))
        return replace(self.mark, x=x, y=y, estimated=True)


def trim(route, frame):
    """Interrupt travel at the current position and discard later waypoints."""
    following = None
    while route[-1][0] > frame:
        following = route.pop()
    at, current = route[-1]
    if at < frame:
        if following:
            after, target = following
            current = lerp(current, target, (frame - at) / (after - at))
        route.append((frame, current))


def legs(mark, commands, end, fix):
    """Follow queued destinations to the next reliable fix, easing out drift near it."""
    first = mark.frame
    speed = SPEED.get(mark.name, 3.5) / FPS
    xy = mark.x, mark.y
    route = [(first, xy)]
    for cmd in commands:
        if not first <= cmd.frame < end:
            continue
        if not cmd.queued:
            trim(route, cmd.frame)
        at, current = route[-1]
        if cmd.target:
            at = max(at, cmd.frame)
            if at > route[-1][0]:
                route.append((at, current))
            route.append((at + max(1, ceil(dist(current, cmd.target) / speed)), cmd.target))
    trim(route, end)
    current = route[-1][1]
    if fix:
        # A long gap without orders is not evidence that the unit spent it all moving.
        correction = max(
            first, end - min(round(FPS * 15), max(BUCKET, ceil(dist(current, fix) / speed)))
        )
        if correction > first:
            for i, (t, p) in enumerate(route):
                if t == correction:
                    break
                if t > correction:
                    prev, a = route[i - 1]
                    route.insert(i, (correction, lerp(a, p, (correction - prev) / (t - prev))))
                    break
        for i, (t, p) in enumerate(route):
            if t > correction:
                weight = (t - correction) / (end - correction)
                route[i] = (
                    t,
                    (p[0] + (fix[0] - current[0]) * weight, p[1] + (fix[1] - current[1]) * weight),
                )
    for (t, a), (stop, b) in itertools.pairwise(route):
        if t >= stop:
            continue
        yield Leg(mark, t, stop, a, b)


class Motion:
    def __init__(self, field, game):
        self.buckets = defaultdict(list)
        self.workers = {}
        owners = defaultdict(dict)
        samples = defaultdict(list)
        for m in (*field.births, *field.sightings):
            if m.tag is not None:
                samples[m.tag].append(m)
                owners[m.owner][m.tag] = max(
                    owners[m.owner].get(m.tag, 0), (m.until or game.frames + 1) - 1
                )
        workers = {tag for tag, marks in samples.items() if marks[0].name in MAP_WORKERS}
        commands = orders(game, owners, workers)
        deaths = {
            e.unit_id: (e.frame, point(getattr(e, "location", None)))
            for e in game.tracker_events
            if e.name == "UnitDiedEvent"
        }
        for tag, marks in samples.items():
            marks.sort(key=lambda m: m.frame)
            actions = commands[tag]
            if tag in workers:
                actions = assignments(marks, actions, SPEED.get(marks[0].name, 3.5) / FPS)
                self.workers[tag] = actions
            times = [c.frame for c in actions]
            for i, m in enumerate(marks):
                end = m.until if m.until is not None else game.frames + 1
                if end <= m.frame:
                    continue
                fix = None
                if i + 1 < len(marks) and marks[i + 1].frame == end:
                    nxt = marks[i + 1]
                    fix = nxt.x, nxt.y
                elif tag in deaths and deaths[tag][0] == end:
                    fix = deaths[tag][1]
                lo = bisect_right(times, m.frame - 1)
                hi = bisect_right(times, end - 1)
                for leg in legs(m, actions[lo:hi], end, fix):
                    for bucket in range(leg.start // BUCKET, (leg.stop - 1) // BUCKET + 1):
                        self.buckets[bucket].append(leg)

    def at(self, frame):
        return tuple(
            leg.at(frame)
            for leg in self.buckets.get(frame // BUCKET, ())
            if leg.start <= frame < leg.stop
        )

    def on_map(self, frame):
        mobile = []
        for mark in self.at(frame):
            if mark.tag in self.workers:
                mark = worker_on_map(mark, frame, self.workers[mark.tag])
                if mark is None:
                    continue
            mobile.append(mark)
        return tuple(mobile)
