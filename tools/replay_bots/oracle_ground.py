"""Private post-Oracle ground attack. Count observed production, not elapsed time."""

from companion.opponents.tracker import FPS
from tools.replay_bots.field_economy import mineral_bases
from tools.replay_bots.group_dispatch import GroupDispatch, home_threats


class OracleGround(GroupDispatch):
    def __init__(self, motion, strategy):
        super().__init__(motion, strategy)
        self.bases = 0
        self.rounds = 0
        self.seen = set()
        self.pending = {}
        self.completed = set()
        self.last_start = None

        self.single_starts = set()
        self.unpaired = None

    def observe(self, now):
        """Recheck working lines until launch. Keep the two-line minimum after a loss."""
        if self.launched:
            return
        ai = self.motion.ai
        if ai.opening.end_reason:
            lines = len(mineral_bases(ai))
            required = max(2, lines)
            if required > self.bases:
                self.bases = required
                self.motion.emit(
                    "ground_commit",
                    bases=required,
                    working=lines,
                    rounds=self.rounds,
                    oracle_selected=self.motion.started is not None,
                )

        for unit in ai.units:
            kind = unit.type_id.name
            if kind not in {"STALKER", "ADEPT", "ZEALOT"} or unit.is_hallucination:
                continue
            if unit.tag not in self.seen:
                self.seen.add(unit.tag)
                if unit.is_ready or (kind != "STALKER" and not self.bases):
                    continue
                self.record_start(now, unit.tag)
            if unit.is_ready:
                self.completed.add(unit.tag)
        self.finish_rounds(now)

    def record_start(self, now, tag):
        if self.last_start is None or now - self.last_start > 2 * FPS:
            self.last_start = now
            self.pending[now] = set()
            if (
                self.bases
                and sum(
                    gate.type_id.name == "WARPGATE" and gate.is_ready and gate.is_powered
                    for gate in self.motion.ai.structures
                )
                == 1
            ):
                self.single_starts.add(now)
        if self.last_start in self.pending:
            self.pending[self.last_start].add(tag)

    def finish_rounds(self, now):
        for start, tags in list(self.pending.items()):
            ready = tags & self.completed
            if len(ready) >= 2:
                self.credit(sorted(ready)[:2], "pair")
            elif now - start <= 2 * FPS or len(tags) > 1:
                continue
            elif start in self.single_starts:
                if not ready:
                    continue
                tag = next(iter(ready))
                if self.unpaired is None:
                    self.unpaired = tag
                    self.motion.emit("ground_single", tag=tag)
                else:
                    self.credit([self.unpaired, tag], "single_gate")
                    self.unpaired = None
            self.single_starts.discard(start)
            del self.pending[start]

    def credit(self, tags, source):
        self.rounds += 1
        self.motion.emit("ground_round", rounds=self.rounds, tags=tags, source=source)

    def direct(self, free):
        super().direct([u for u in free if not u.is_flying and u.can_attack_ground])

    def ready(self, now, group, power):
        if not self.bases or home_threats(self.motion.ai, self):
            return False
        if not super().ready(now, group, power):
            return False
        if self.active:
            return True
        required = 2 * self.bases
        extra = self.rounds - required
        # Prefer two escorts. After one or two additional completed cycles
        # relax only the escort margin, never the main body's size.
        return extra >= 0 and len(group) >= 2 * required + max(0, 2 - extra)
