"""One army at one instant, independent of the practice duration and later targets."""

from collections import Counter
from dataclasses import dataclass

from ..model import precise, stamp
from ..opponents.tracker import LIMIT
from .army import composition, describe, force
from .benchmarks import Milestone, fingerprint, observed
from .counts import Recording, counts_for
from .inspection import army_checkpoint
from .profiles import PROFILES
from .recordings import RECORDINGS
from .reference import GAME5_DROP, GAME5_HASH, is_game5
from .spec import LOOPS

PRODUCTION_LIMIT = round(300 * LOOPS)
ESTIMATED = "Est. ready"
PRODUCED = "Produced by"


@dataclass(frozen=True)
class Benchmark:
    frame: int
    label: str
    counts: tuple[tuple[str, int], ...]
    evidence: str = ""

    @property
    def time(self):
        if self.label == "Order":
            return self.clock
        return precise(round(self.frame / LOOPS, 6))

    @property
    def clock(self):
        return stamp(self.frame * 10 // round(LOOPS * 10))

    @property
    def caption(self):
        return f"{self.label} {self.time}"

    @property
    def compact(self):
        labels = {
            "Group orders": "Orders",
            "Medivacs depart": "Depart",
            ESTIMATED: "Est.",
            PRODUCED: "By",
        }
        return f"{labels.get(self.label, self.label)} {self.time}"

    def footer(self, matchup):
        when = f"by {self.time}" if self.label == PRODUCED else self.compact
        return f"{matchup}  ·  {when}"

    @property
    def details(self):
        units = "  ·  ".join(f"{n} × {kind}" for kind, n in self.counts)
        return "  ·  ".join(filter(None, (self.caption, units)))

    def title_for(self, info):
        """Keep later waves and unrelated defenders out of the card's unit subtitle."""
        if self.label != "Ready" or self.counts == info.army:
            return info.title
        if self.counts == (("Banshee", 1),) and "Cloaked Banshee" in info.title:
            return "Cloaked Banshee"
        return describe(dict(self.counts))

    @property
    def hint(self):
        if self.evidence:
            return self.evidence
        if self.label == ESTIMATED:
            names = dict(self.counts)
            if "Queen" in names:
                return (
                    "Estimated defensive readiness across all bases. These units were alive "
                    "together and may have been at different Hatcheries."
                )
            if "Warp Prism" in names or "Observer" in names:
                return (
                    "The support unit and at least two Gateway fighters were alive together. "
                    "Their positions and orders are unknown."
                )
            return "Estimated readiness from recorded production. The group may include defenders."
        if self.label == "Cutoff":
            return "Practice cutoff. This opening has no recorded production benchmark."
        return "Completed by this time, including units later lost or morphed. This is not a move-out time."


def _reviewed():
    """Resolve the primary goal only. Catalog summaries can also include a later attack."""
    drop = GAME5_DROP
    yield (
        (GAME5_HASH, 1),
        Benchmark(
            drop.ready,
            "Ready",
            (("Marine", drop.marines), ("Medivac", drop.medivacs)),
            "First drop force ready. The same units were verified through the unload.",
        ),
    )
    yield (
        (GAME5_HASH, 2),
        Benchmark(
            6657,
            "Ready",
            (("Zergling", 18), ("Queen", 5)),
            "The last two Zerglings finished at 4:57.19. The Queens and Zerglings received "
            "separate orders at 5:00.22 and 5:00.27. No attack is inferred.",
        ),
    )
    for key, (origin, pid, marks) in PROFILES.items():
        if not origin or not marks or (origin, pid) not in RECORDINGS:
            continue
        frame, title, evidence = marks[0]
        end, units, buildings = RECORDINGS[origin, pid]
        mark = Milestone(frame / LOOPS, title, evidence, practice_target=True)
        alive, _ = Recording(units, buildings).units_at(mark.at)
        group = force(mark, alive, key)
        if group and frame <= end:
            yield (
                (origin, pid),
                Benchmark(frame, "Ready", tuple(group.items()), f"{title}. {evidence}"),
            )


REVIEWED = dict(_reviewed())


def terran_estimate(units, proxy):
    """Keep practice goals unchanged while giving opening cards a second search window."""
    if result := army_checkpoint(units, proxy, fallback_limit=LIMIT):
        title, frame, _ = result
        mark = Milestone(frame / LOOPS, title, "")
        group = composition([mark], Recording(units, {}), None, proxy=proxy)
        if group.army:
            return Benchmark(frame, ESTIMATED, group.army)
    return None


def build_benchmark(build, info):
    """Only attach recording evidence to an unchanged build with a matching player."""
    if build.plan:
        return None
    track = observed(build)
    if build.track and not track:
        return None
    if track:
        side = build.origin, track.pid
    elif is_game5(build):
        side = GAME5_HASH, 1
    elif profile := PROFILES.get(fingerprint(build)):
        side = profile[:2]
    else:
        side = None
    # Practice length is independent of the recorded group's readiness.
    if (point := REVIEWED.get(side)) and (not track or point.frame <= track.end):
        return point
    recording = Recording(track.units, track.buildings) if track else counts_for(build)
    if not recording or recording.sheet:
        return None
    if track and track.ready:
        if info.ready == track.ready and info.army:
            return Benchmark(track.ready, ESTIMATED, info.army)
        mark = Milestone(track.ready / LOOPS, track.target, "")
        group = composition([mark], recording, None, proxy=track.tag == "Proxy")
        if group.army:
            return Benchmark(track.ready, ESTIMATED, group.army)
    if track and not track.ready:
        point = terran_estimate(track.units, track.tag == "Proxy")
        if point and point.frame <= track.end:
            return point
    frame = min(PRODUCTION_LIMIT, track.end) if track else PRODUCTION_LIMIT
    births, _ = recording.card_events(frame / LOOPS)
    totals = Counter(
        {u: len(times) for u, times in births.items() if u not in {"SCV", "MULE"} and times}
    )
    return Benchmark(frame, PRODUCED, tuple(totals.most_common(4)))
