"""Reviewed Zerg all-ins and the reserve movement shared with macro games."""

import json
from collections import Counter
from hashlib import sha256
from math import dist

from companion.opponents.tracker import FPS
from tools.queenbot_combat import center
from tools.replay_bots.ling_bane import threatens
from tools.replay_bots.macro_front import MIN_BATCH
from tools.replay_bots.zerg_squads import RADIUS, badly_wounded, size

# Domain-separated fingerprints of complete canonical plans. Never infer
# commitment from a build style, player name, map or generic army composition.
PINS = {
    "a413304960a7512b5ab141e920b4ebe29df56f78faab4f613a0317e688ace1d7": "mixed",
    "17b9049666e3bb88481c48f18f47f48aef7f48f398b7ce7c567b20d1dd34d799": "speed",
}


def variant(plan):
    # The isolated game worker does not ship the ticket authoring dependencies.
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return PINS.get(sha256(b"committed-swarm-v1:" + encoded).hexdigest())


class CommittedSwarm:
    def __init__(self, plan):
        kind = variant(plan)
        if not kind:
            raise ValueError("Unreviewed All-in opening.")
        self.assembling = None
        self.mixed = kind == "mixed"
        self.first = self.mixed  # The speed opening retains its own departure.
        self.banes = sum(g["count"] for g in plan["goals"] if g["kind"] == "BANELING")
        self.cycle = max(
            goal["end"] - goal["start"]
            for goal in plan["goals"]
            if goal["kind"] in {"ZERGLING", "ROACH"}
        )

    def options(self, ready, units):
        if self.mixed and "ROACHWARREN" in ready:
            counts = Counter(u.type_id.name for u in units)
            if counts["ZERGLING"] > counts["ROACH"] + counts["RAVAGER"]:
                return ["ROACH", "ZERGLING"]
        return ["ZERGLING"]

    def needs_bane(self, free_lings, alive_or_morphing):
        return self.mixed and free_lings > 6 and alive_or_morphing < self.banes

    def release(self, elapsed, gathered, available, *, morphing=False, forward=False):
        if not self.first:
            if len(gathered) < 8:
                self.assembling = None
                return False
            # The forward meeting already checked both groups and the cooldown.
            # Lings still hatching back home belong to the next batch.
            if forward:
                self.assembling = None
                return True
            # Give returning survivors and the next hatch a chance to join.
            # New arrivals must not keep restarting the wait.
            if self.assembling is None:
                self.assembling = elapsed
            if len(gathered) < 0.8 * len(available) and elapsed - self.assembling < round(6 * FPS):
                return False
            self.assembling = None
            return True
        # Allow one full training cycle. A delayed reinforcement may catch
        # up, but losing a Nest or the Warren cannot cancel the attack.
        if elapsed < self.cycle or len(gathered) < 8:
            return False
        if elapsed < self.cycle + round(12 * FPS):
            kinds = Counter(u.type_id.name for u in gathered)
            if kinds["ZERGLING"] < 6 or kinds["ROACH"] < 4 or len(gathered) < 0.8 * len(available):
                return False
            if morphing or kinds["BANELING"] < sum(u.type_id.name == "BANELING" for u in available):
                return False
        self.first = False
        return True


class ForwardRegroup:
    """Rendezvous with a batch already on its way. New hatches still stage at home."""

    def __init__(self, point, survivors, batch, closing, now):
        self.point = point
        self.survivors = {u.tag for u in survivors}
        self.batch = batch.copy()
        self.closing = closing.copy()
        self.tags = self.survivors | self.batch
        self.until = now + round(35 * FPS)
        self.check_at = 0
        self.cancel_reason = "home"

    def clear(self, squad, visible):
        return squad.safe(self.point) and not any(threatens(e, self.point) for e in visible)

    def safe_route(self, squad, now, troops, visible):
        if now < self.check_at:
            return True
        incoming = [
            u for u in troops if u.tag in self.batch and dist(u.position, self.point) > RADIUS
        ]
        if not incoming:
            return True
        self.check_at = now + round(FPS)
        # One straggler may arrive by a different road from the rest.
        middle = center(incoming)
        main = min(incoming, key=lambda u: dist(u.position, middle)).position
        rear = max(incoming, key=lambda u: dist(u.position, self.point)).position
        if not self.clear_path(squad, main, visible):
            return False
        return dist(main, rear) <= RADIUS or self.clear_path(squad, rear, visible)

    def clear_path(self, squad, origin, visible):
        path = squad.path(origin, self.point)
        if not path or dist(path[-1], self.point) > 2:
            return False
        return all(squad.safe(p) and not any(threatens(e, p) for e in visible) for p in path)

    def assemble(self, squad, now, troops, visible):
        """Return None to cancel, an empty list to wait or a joined group to relaunch."""
        if now >= self.until or not self.clear(squad, visible):
            self.cancel_reason = "timeout" if now >= self.until else "unsafe"
            return None
        live = {u.tag for u in troops} | squad.ai.unit_tags_received_action
        survivors = self.survivors & live
        batch = self.batch & live
        if len(survivors) < 4 or len(batch) < 8:
            self.cancel_reason = "losses"
            return None
        if not self.safe_route(squad, now, troops, visible):
            self.cancel_reason = "route"
            return None
        ready = []
        for u in troops:
            if u.tag not in self.tags:
                if dist(u.position, squad.rally) > RADIUS:
                    squad.motion.send(u, "move", squad.rally)
            elif u.tag in self.closing or dist(u.position, self.point) > RADIUS:
                # A guard can be inside the radius with an old attack order.
                self.closing.discard(u.tag)
                squad.motion.send(u, "move", self.point)
            else:
                ready.append(u)
        arrived = {u.tag for u in ready}
        if (
            now < squad.next_attack
            or len(batch & arrived) < max(8, 0.8 * len(batch))
            or len(survivors & arrived) < 0.8 * len(survivors)
            or size(ready) < 0.8 * size(u for u in troops if u.tag in self.tags)
        ):
            return []
        return ready


class ReinforcementGroup:
    """Keep the next batch separate from the wave already in combat."""

    def __init__(self):
        self.batch = set()
        self.next_route = 0

    def regroup(self, squad, now, group, front, visible):
        """Use an existing, screened way point behind the fight or fall back normally."""
        if len(group) < 8 or badly_wounded(group):
            return None
        if squad.front:
            for batch in squad.front.batches:
                if now >= batch.deadline:
                    continue
                # A batch at home cannot save a fight across the map.
                arrived = {
                    u.tag
                    for u in squad.ai.units
                    if u.tag in batch.tags and dist(u.position, batch.goal) <= 16
                }
                if len(arrived) < max(MIN_BATCH, 0.8 * len(batch.tags)):
                    continue
                meeting = self.meet(squad, now, group, front, visible, batch.goal, arrived, arrived)
                if meeting:
                    return meeting
            return None
        if len(self.batch) < 8 or now >= self.deadline:
            return None
        return self.meet(squad, now, group, front, visible, self.goal, self.batch, self.closing)

    @staticmethod
    def meet(squad, now, group, front, visible, goal, batch, closing):
        motion = squad.motion
        if (
            dist(goal, motion.target) >= dist(goal, motion.home)
            or dist(goal, motion.home) >= dist(front, motion.home)
            or dist(front, goal) < 10
        ):
            return None
        meeting = ForwardRegroup(goal, group, batch, closing, now)
        if not meeting.clear(squad, visible):
            return None
        path = squad.path(front, goal)
        if not path or dist(path[-1], goal) > 2:
            return None
        motion.emit(
            "squad",
            phase="regroup",
            goal=tuple(goal),
            survivors=len(group),
            incoming=len(batch),
        )
        return meeting

    def reinforce(self, squad, now, reserves):
        """Stage one cohort behind the live front without moving its center."""
        motion = squad.motion
        front = squad.anchor
        if not self.batch:
            if squad.hold_reinforcements:
                return
            if now < self.next_route or dist(front, motion.target) >= dist(front, motion.home):
                return
            group = [u for u in reserves if dist(u.position, squad.rally) <= RADIUS]
            if len(group) < 8:
                return
            self.next_route = now + round(3 * FPS)
            # A wall or a cliff can invalidate the nearest staging tile.
            points = (front.towards(squad.rally, gap) for gap in (8, 12, 16))
            goal = next(
                (
                    p
                    for p in points
                    if dist(p, motion.target) < dist(p, motion.home) and squad.safe(p)
                ),
                None,
            )
            if goal is None:
                return
            path = squad.path(squad.rally, goal)
            if not path or dist(path[-1], goal) > 2 or not all(map(squad.safe, path)):
                return
            self.batch = {u.tag for u in group}
            self.goal = goal
            self.deadline = now + round(35 * FPS)
            self.closing = set()
            self.attack_point = front
            motion.emit("squad", phase="reinforce", tags=sorted(self.batch), goal=tuple(goal))

        group = [u for u in reserves if u.tag in self.batch]
        # A unit already commanded this step is unavailable, not a casualty.
        self.batch.intersection_update({u.tag for u in group} | squad.ai.unit_tags_received_action)
        if (
            len(self.batch) < 8
            or now >= self.deadline
            or (not self.closing and not squad.safe(self.goal))
        ):
            self.batch.clear()
            return
        if squad.hold_reinforcements:
            for u in group:
                if not u.is_idle:
                    motion.send(u, "stop", None)
            return
        # Use the same living cohort at both checkpoints. Taking 80% of
        # the previous 80% lets just 13 of 20 reach the original army.
        required = max(8, 0.8 * len(self.batch))
        close = [u for u in group if dist(u.position, front) <= RADIUS]
        if len(close) >= required:
            squad.join(now, close)
            self.batch.clear()
            return
        ready = {u.tag for u in group if dist(u.position, self.goal) <= RADIUS}
        self.closing.intersection_update(self.batch)
        if self.closing or len(ready) >= required:
            self.closing.update(ready)
        if dist(front, self.attack_point) > RADIUS:
            self.attack_point = front
        for u in group:
            if u.tag in self.closing:
                motion.send(u, "attack", self.attack_point)
            elif dist(u.position, self.goal) > 2:
                motion.send(u, "move", self.goal)
