"""Bounded forward rallies for a maxed Macro ground army."""

from dataclasses import dataclass, field
from math import dist

from companion.opponents.tracker import FPS

MIN_BATCH = 16


@dataclass
class Batch:
    tags: set
    goal: object
    deadline: int
    closing: bool = False
    trailing: set = field(default_factory=set)
    attack_point: object = None


class MacroFront:
    def __init__(self, initial, now, support):
        self.batches = []
        self.departures = 0
        self.next_route = 0
        self.viable = False
        self.initial = initial
        self.history = []
        # The army may reach 200 while an earlier batch is crossing. Adopt
        # its existing goal and expiry. Stage cancels smaller outbound orders.
        if len(support.batch) >= MIN_BATCH:
            self.batches.append(
                Batch(support.batch.copy(), support.goal, support.deadline, bool(support.closing))
            )
            self.departures = 1
            self.next_route = now + round(6 * FPS)

    def assess(self, now, survivors, local, contact, weak, wounded):
        # Never count units still crossing the map as strength at the front.
        self.history.append((now, survivors))
        while self.history[0][0] < now - 2 * FPS - 4:
            self.history.pop(0)
        collapsing = 10 * survivors < 7 * max(count for _, count in self.history)
        self.viable = bool(
            contact and not weak and not wounded and not collapsing and len(local) >= MIN_BATCH
        )
        return self.viable and 4 * len(local) >= self.initial

    def dispatch(self, squad, now, reserves, support):
        front = squad.anchor
        motion = squad.motion
        free = [
            u for u in reserves if u.tag not in support.batch and dist(u.position, squad.rally) <= 6
        ]
        if (
            self.departures >= 4
            or now < self.next_route
            or len(free) < MIN_BATCH
            or dist(front, squad.rally) < 30
            or (squad.contact is not None and not self.viable)
        ):
            return
        self.next_route = now + round(3 * FPS)
        for gap in (10, 15, 20):
            goal = front.towards(squad.rally, gap)
            if not squad.safe(goal):
                continue
            path = squad.path(squad.rally, goal)
            if not path or dist(path[-1], goal) > 2 or not all(map(squad.safe, path)):
                continue
            tags = {u.tag for u in free}
            self.batches.append(Batch(tags, goal, now + round(35 * FPS)))
            self.departures += 1
            self.next_route = now + round(6 * FPS)
            motion.emit("squad", phase="reinforce", tags=sorted(tags), goal=tuple(goal))
            return

    def reinforce(self, squad, now, reserves, support):
        if not squad.hold_reinforcements:
            self.dispatch(squad, now, reserves, support)
        available = {u.tag: u for u in reserves}
        # The shared set reserves morph donors and lets stage cancel stale moves.
        support.batch.clear()
        for batch in self.batches.copy():
            batch.tags.intersection_update(available.keys() | squad.ai.unit_tags_received_action)
            group = [available[t] for t in sorted(batch.tags) if t in available]
            if (
                len(batch.tags) < MIN_BATCH
                or now >= batch.deadline
                or (not batch.closing and not squad.safe(batch.goal))
            ):
                self.batches.remove(batch)
                continue
            front = squad.anchor
            close = [u for u in group if dist(u.position, front) <= 8]
            # A second 80% check on only the early arrivals would admit 64%.
            # Released stragglers remain part of the denominator while alive.
            if batch.trailing:
                batch.trailing.intersection_update(u.tag for u in squad.ai.units)
            required = max(MIN_BATCH, 0.8 * (len(batch.tags) + len(batch.trailing)))
            if len(close) >= required and self.viable:
                squad.join(now, close)
                self.batches.remove(batch)
                continue

            ready = [u for u in group if dist(u.position, batch.goal) <= 6]
            if not batch.closing and self.viable and len(ready) >= required:
                batch.closing = True
                batch.trailing = batch.tags - {u.tag for u in ready}
                batch.tags -= batch.trailing
            support.batch.update(batch.tags)
            if (
                batch.closing
                and self.viable
                and (batch.attack_point is None or dist(front, batch.attack_point) > 6)
            ):
                batch.attack_point = front
            for u in group:
                if u.tag not in batch.tags:
                    continue
                if batch.closing and self.viable:
                    squad.motion.send(u, "attack", batch.attack_point)
                elif batch.closing or squad.hold_reinforcements:
                    if not u.is_idle:
                        squad.motion.send(u, "stop", None)
                elif dist(u.position, batch.goal) > 2:
                    squad.motion.send(u, "move", batch.goal)
