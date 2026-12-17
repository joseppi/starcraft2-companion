"""Practice policy. All scoring stays in the player's original game-loop clock."""

from dataclasses import dataclass, field, replace
from enum import StrEnum

from companion.model import Cue, loop_tenths
from companion.planning.reference import GAME5_DROP, ROWS
from companion.planning.spec import LOOPS

from .timing import SessionBuild, clock_text, difference
from .training_data import ATTACHED, TrainingData

type Key = tuple[str, int]


class Mode(StrEnum):
    ASSISTED = "Assisted"
    GUIDED = "Guided"
    CHALLENGE = "Challenge"


# The lift command in ROWS is a technique. The new attachment is the objective.
# Game 5's StarportReactor UnitTypeChangeEvent occurs at loop 5371.
REACTOR_LOOP = 5371
KEY_STEPS = {"d1", "r1", "g1", "cc2", "r2", "f1", "stim", "s1"}
MILESTONES = {
    (kind, 2 if uid in {"r2", "cc2"} else 1): loop
    for loop, uid, kind, *_ in ROWS
    if uid in KEY_STEPS
}
MILESTONES[ATTACHED, 1] = REACTOR_LOOP
GRACE = round(10 * LOOPS)


def title(key):
    name, number = key
    return f"{name} #{number}" if number > 1 else name


def training_schedule(build, targets):
    """Include the attachment in the practice review without saving another build."""
    attachment = Cue(at=REACTOR_LOOP / LOOPS, structure="Reactor", parent="Starport")
    cues = sorted([*build.cues, attachment], key=lambda c: c.at)
    if isinstance(build, SessionBuild):
        display = replace(build, cues=tuple(cues))
    else:
        display = build.model_copy(update={"cues": cues})
    steps = {**targets, (ATTACHED, 1): (attachment, REACTOR_LOOP)}
    return display, dict(sorted(steps.items(), key=lambda item: item[1][1]))


@dataclass
class Attempt:
    """One fresh attempt, independent of build copies, opponent and presentation."""

    mode: Mode = Mode.ASSISTED
    actual: dict[Key, int | None] = field(default_factory=dict)
    skipped: set[Key] = field(default_factory=set)
    pauses: set[Key] = field(default_factory=set)
    pending: dict[Key, int] = field(default_factory=dict)
    produced_at: int | None = None
    loop: int = 0
    data: TrainingData | None = None
    medivac_births: list[int] = field(default_factory=list)
    reliable: bool = False
    _starts: dict[Key, int | None] = field(default_factory=dict)
    _interrupted: set[Key] = field(default_factory=set)

    def _index(self, key):
        # A retry takes the slot vacated by a cancelled construction.
        name, number = key
        removed = sum(n == name and i < number for n, i in self._interrupted)
        return name, number - removed

    def observe(self, sample):
        self.reliable = self.data is not None and 0 <= sample.loop - self.loop <= 0.3 * LOOPS
        self.loop = sample.loop
        self.data = sample.training
        for e in sample.events:
            key = e.name, e.number
            if e.state == "interrupted":
                self._starts.pop(key, None)
                self._interrupted.add(key)
            elif e.state in {"started", "complete", "present"}:
                self._starts.setdefault(key, e.loop if e.state == "started" else None)
        pending = set()
        if self.data:
            if self.data.attached:
                self._starts.setdefault((ATTACHED, 1), self.loop)
            pending = {self._index(key) for key in self.data.pending}
            marines, medivacs = self.data.marines, self.data.medivacs
            if medivacs:
                # Bound the receipt history to the two units in this exercise.
                new = min(medivacs.produced, GAME5_DROP.medivacs) - len(self.medivac_births)
                self.medivac_births.extend([self.loop] * new)
            if (
                self.produced_at is None
                and marines
                and medivacs
                and marines.produced >= GAME5_DROP.marines
                and medivacs.produced >= GAME5_DROP.medivacs
            ):
                self.produced_at = self.loop
        self.actual = {self._index(key): value for key, value in self._starts.items()}
        self.pending = {k: self.pending.get(k, self.loop) for k in pending if k not in self.actual}

    @property
    def adaptive(self):
        return self.mode != Mode.CHALLENGE

    @property
    def count(self):
        return len(MILESTONES.keys() & self.actual.keys())

    @property
    def next_step(self):
        for key in MILESTONES:
            if key not in self.actual and key not in self.skipped and key not in self.pending:
                return key
        return None

    @property
    def offset(self):
        # Only the furthest resolved milestone in order sets the pace. A Starport
        # placed before Stim gets credit now but cannot silently skip research.
        offset = 0
        for key, reference in MILESTONES.items():
            if key in self.actual:
                if self.actual[key] is not None:
                    offset = self.actual[key] - reference
            elif key in self.skipped:
                continue
            elif key in self.pending:
                # A valid order releases the hold. The actual start, when observed,
                # replaces this provisional time in the presentation only.
                offset = max(offset, self.pending[key] - reference)
            else:
                break
        return offset

    @property
    def position(self):
        if not self.adaptive:
            return self.loop
        loop = max(0, self.loop - self.offset)
        return min(loop, MILESTONES.get(self.next_step, loop))

    @property
    def holding(self):
        key = self.next_step
        if key and self.adaptive and self.position == MILESTONES[key]:
            return key
        return None

    def skip(self):
        key = self.next_step
        if not self.adaptive or not key:
            return False
        self.skipped.add(key)
        return True

    def pause_due(self):
        key = self.holding
        return bool(
            self.mode == Mode.GUIDED
            and key
            and key not in self.pauses
            and self.loop - self.offset >= MILESTONES[key] + GRACE
            and self.data
            and self.reliable
            and not self.data.disrupted
            and key[0] in self.data.available
        )

    def focus(self, targets):
        """Keep exactly one hint. Let optional steps pass after a brief grace."""
        if not self.adaptive:
            return None
        if self.holding:
            return self.holding
        pos = self.position
        return next(
            (
                key
                for key, (_, loop) in targets.items()
                if key not in self.skipped
                and key not in self.actual
                and key not in self.pending
                and (key in MILESTONES or loop >= pos - 2 * LOOPS)
            ),
            None,
        )

    @property
    def production_text(self):
        if self.produced_at is not None:
            diff = difference(self.produced_at, GAME5_DROP.ready)[0]
            return f"Drop produced at {clock_text(self.produced_at)}  ({diff})"
        if not self.data or not self.data.marines or not self.data.medivacs:
            return "Waiting for production data"
        return (
            f"{self.data.marines.produced}/{GAME5_DROP.marines} Marines  ·  "
            f"{self.data.medivacs.produced}/{GAME5_DROP.medivacs} Medivacs"
        )

    def hint(self):
        if not self.adaptive:
            return ""
        key = self.holding
        if key == (ATTACHED, 1):
            return "Attach a Reactor. A Factory swap also counts."
        if key:
            return f"Waiting for {title(key)}"
        if not self.next_step:
            return self.production_text
        return f"Next milestone  ·  {title(self.next_step)}"

    def advice(self):
        missing = [k for k in MILESTONES if k not in self.actual]
        if (ATTACHED, 1) in missing and ("Starport", 1) in self.actual:
            return "Fit a Reactor to the Starport. A Factory swap also counts."
        if missing:
            return f"Try completing {title(missing[0])} next time."
        if self.data and self.data.marines and self.data.medivacs and self.produced_at is None:
            if self.data.medivacs.produced < GAME5_DROP.medivacs:
                return "Queue both Medivacs after attaching the Reactor."
            return "Keep Marine production going until you reach 16."
        if len(self.medivac_births) == 2:
            gap = self.medivac_births[1] - self.medivac_births[0]
            if gap > 5 * LOOPS:
                return (
                    f"Medivacs finished {loop_tenths(gap) / 10:.1f}s apart. "
                    "Try using both Reactor slots together."
                )
        deltas = [
            (self.actual[key] - goal, key)
            for key, goal in MILESTONES.items()
            if self.actual.get(key) is not None
        ]
        if deltas and (late := max(deltas))[0] > LOOPS:
            return f"Work on {title(late[1])} · {loop_tenths(late[0]) / 10:.1f}s behind ByuN."
        if self.produced_at is not None:
            return "All nine milestones and the drop completed."
        return "All nine milestones reached. Production timing unavailable."
