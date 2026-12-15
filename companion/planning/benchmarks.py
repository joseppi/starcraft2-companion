"""Reviewed practice milestones. Bind them to the recording and actual cue sequence."""

import hashlib
import json
from dataclasses import dataclass

from .profiles import PROFILES, PracticeTarget
from .reference import GAME5_DROP, is_game5
from .spec import LOOPS


@dataclass(frozen=True)
class Milestone:
    at: float
    title: str
    evidence: str
    recorded: bool = True
    practice_target: bool = False

    @property
    def color(self):
        return "#ffc454" if self.recorded and self.practice_target else "#81bfff"


def fingerprint(build):
    actions = [
        (c.structure, c.parent, c.parent_id, c.at, c.supply) for c in build.cues if c.enabled
    ]
    data = json.dumps([build.origin, build.matchup, actions], ensure_ascii=True)
    return hashlib.sha256(data.encode()).hexdigest()


def observed(build):
    track = build.track
    if (
        track
        and build.source == "Replay"
        and not build.plan
        and build.cutoff * LOOPS <= track.end
        and track.signature == fingerprint(build)
    ):
        return track
    return None


def milestones(build):
    """Primary goal first. The caller filters by its own display horizon."""
    if build.plan:
        return ()
    if is_game5(build) and build.matchup == "TvZ":
        target = GAME5_DROP
        return (
            Milestone(
                target.ready / LOOPS,
                f"{target.marines} Marines + {target.medivacs} Medivacs",
                "First drop force ready. Same units verified through the unload.",
                practice_target=True,
            ),
        )
    profile = PROFILES.get(fingerprint(build))
    if not profile:
        if (track := observed(build)) and track.ready is not None:
            marks = [
                Milestone(
                    track.ready / LOOPS,
                    track.target,
                    "Observed production milestone. The units alive here may include defenders.",
                )
            ]
            if track.contact:
                marks.append(
                    Milestone(
                        track.contact / LOOPS,
                        "Enemy-side kill",
                        "First recorded kill by a non-Reaper army unit near the opposing base. Contact may have started earlier.",
                    )
                )
            return tuple(m for m in marks if m.at < build.cutoff)
        return ()
    replay, _, marks = profile
    return tuple(
        Milestone(
            mark[0] / LOOPS if replay else mark[0],
            *mark[1:],
            recorded=bool(replay),
            practice_target=bool(replay) and (i == 0 or isinstance(mark, PracticeTarget)),
        )
        for i, mark in enumerate(marks)
    )
