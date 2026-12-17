"""Opening-only scheduling and observation for private Ares / QueenBot trials.

Nothing here starts SC2 or changes QueenBot's default strategy. The participant
provides observations, checks affordability and dispatches at most one new job
per update. Only observed products count toward completion.
"""

from dataclasses import dataclass
from math import dist

from companion.opponents.zerg import (
    EGGS,
    FOUNDATIONS,
    FPS,
    MORPH_FROM,
    REQUIRES,
    SUPPORTED,
    Goal,
    Point,
    orient,
    validate,
)
from tools.queenbot_placement import candidate_sites

__all__ = [
    "MORPH_FROM",
    "REQUIRES",
    "SUPPLY",
    "SUPPORTED",
    "Job",
    "Opening",
    "baneling_ability",
    "fallback_sites",
    "hold_defense_site",
    "leaves_exit",
    "orient",
    "validate",
]

# Cost per order. A Zergling order makes two, a Ravager morph adds one.
SUPPLY = {
    "QUEEN": 2,
    "DRONE": 1,
    "ZERGLING": 1,
    "ROACH": 2,
    "RAVAGER": 1,
    "INFESTOR": 2,
    "HYDRALISK": 2,
    "SWARMHOSTMP": 3,
    "MUTALISK": 2,
    "CORRUPTOR": 2,
}


def baneling_ability(offered, links):
    """Use a live Zergling's commands. A numeric ID can change between builds."""
    for ability in offered:
        if links.get(ability) in {"MorphToBaneling", "MorphZerglingToBaneling"}:
            return ability
    return None


def leaves_exit(grid, site, size, route):
    """Test the projected footprint on a copy of the Ares x/y pathing grid."""
    masked = grid.copy()
    left, bottom = (int(value - size / 2) for value in site)
    for x in range(left, left + size):
        for y in range(bottom, bottom + size):
            masked[x, y] = float("inf")
    return bool(route(masked))


def hold_defense_site(goal, candidate, loop):
    """Give miners crossing a replay Spine or Spore site time to move on."""
    return (
        goal.kind in {"SPINECRAWLER", "SPORECRAWLER"}
        and loop < goal.start + round(FPS * 2)
        and dist(candidate, goal.site) > 3
    )


def fallback_sites(site, bases, center, resources, *, even):
    """Rank alternatives across all bases by distance to the requested building."""
    # Keep the pilot's mining lane checks. Close bases can be on opposite
    # sides of a planned building, so don't exhaust a single base first.
    points = {}
    for base in sorted(bases, key=lambda p: dist(site, p)):
        preferred = site if dist(base, site) <= 17 else None
        for x, y in candidate_sites(base, center, preferred, resources, []):
            point = (x - 0.5, y - 0.5) if even else (x, y)
            if point != site:
                points[point] = None
    # Stable ties preserve the nearer base's preference for its open side.
    return sorted(points, key=lambda p: dist(site, p))


@dataclass
class Job:
    index: int
    goal: Goal
    issued: int | None = None
    actor: int | None = None
    target: Point | None = None
    started: int | None = None
    tag: int | None = None
    amount: int = 0
    done: int | None = None
    retry: int = 0
    attempts: int = 0

    @property
    def kind(self):
        return self.goal.kind

    def assign(self, loop, actor, site=None):
        self.issued = loop
        self.actor = actor
        self.target = site
        self.attempts += 1

    def release(self, loop):
        if self.started is not None or self.amount:
            raise ValueError("Cannot reassign confirmed production")
        self.issued = self.actor = self.target = None
        self.retry = loop + 12

    def lost_foundation(self, loop, dead):
        """Only reopen an unfinished site on positive evidence its structure died."""
        if (
            self.kind not in FOUNDATIONS
            or self.started is None
            or self.done is not None
            or self.tag not in dead
        ):
            return False
        self.started = self.tag = None
        self.release(loop)
        return True


class Opening:
    def __init__(self, goals):
        validate(goals)
        self.jobs = [Job(n, g) for n, g in enumerate(goals, 1)]
        self.last_progress = 0
        self.seen = set()
        self.completed = 0

    @property
    def complete(self):
        return self.completed == len(self.jobs)

    def outstanding(self, kind):
        return (j for j in self.jobs if j.kind == kind and j.issued is not None and j.done is None)

    def claim_egg(self, loop, kind, tag):
        """SC2 may select a sibling Larva. Bind the actual Egg to one order."""
        key = ("EGG", tag, True)
        if kind not in EGGS or key in self.seen:
            return None
        self.seen.add(key)
        waiting = [j for j in self.outstanding(kind) if j.started is None]
        if not waiting:
            return None
        job = min(waiting, key=lambda j: (j.actor != tag, j.issued))
        job.actor = tag
        job.started = loop
        self.last_progress = loop
        return job

    def observe(self, loop, kind, tag, *, ready, site=None):
        """One foundation and one completion per tag, even after losses or morphs."""
        key = (kind, tag, ready)
        if key in self.seen:
            return None
        self.seen.add(key)
        candidates = list(self.outstanding(kind))
        if kind in FOUNDATIONS:
            if ready:
                job = next((j for j in candidates if j.tag == tag), None)
            else:
                job = min(
                    (j for j in candidates if j.tag is None),
                    key=lambda j: dist(j.target or j.goal.site, site),
                    default=None,
                )
        else:
            job = next((j for j in candidates if j.actor == tag), None)
            if job is None:
                job = next(iter(candidates), None)
        if job is None:
            return None
        if not ready:
            job.tag = tag
            job.started = loop
        else:
            job.amount += 1
            if job.amount == job.goal.count:
                job.done = loop
                if job.goal.count == 1:
                    job.tag = tag
                self.completed += 1
        self.last_progress = loop
        return job

    def needs_extra_overlord(self, supply_left, supply_cap):
        """A passive opponent may leave more units alive than the source did."""
        if supply_cap >= 200 or any(j.kind == "OVERLORD" and j.done is None for j in self.jobs):
            return False
        needed = sum(SUPPLY.get(j.kind, 0) for j in self.jobs if j.issued is None)
        # A new foundation frees one Drone. Each unfinished Hatchery adds six.
        released = sum(j.kind in FOUNDATIONS and j.started is None for j in self.jobs)
        bases = sum(j.kind == "HATCHERY" and j.done is None for j in self.jobs)
        return needed > supply_left + released + min(6 * bases, 200 - supply_cap)

    def due(self, loop, *, supply_blocked=False):
        """Keep same-kind ordering. Let independent work run during tech and larva waits."""
        offered = set()
        next_site = None
        if supply_blocked and not any(self.outstanding("OVERLORD")):
            helper = next((j for j in self.jobs if j.kind == "OVERLORD" and j.issued is None), None)
            if helper and loop >= helper.retry:
                offered.add(helper.kind)
                yield helper
        for job in self.jobs:
            if job.issued is not None or job.kind in offered:
                continue
            offered.add(job.kind)
            if job.kind in FOUNDATIONS:
                # Hatcheries send a worker earlier than other buildings. Don't
                # jump a preceding site or a short retry. Let later buildings
                # through if the preferred one remains blocked past its start.
                if next_site is None:
                    next_site = job
                elif loop < next_site.goal.start + round(4 * FPS):
                    continue
            # Send expansion workers ahead of the reference foundation time.
            lead = 10 if job.kind == "HATCHERY" else 3
            if loop >= job.retry and loop + round(lead * FPS) >= job.goal.start:
                yield job

    def blocked(self, loop, grace_seconds=65):
        """An intentional gap in the build is not a stall."""
        expected = min(
            (j.goal.start if j.issued is None else j.goal.end for j in self.jobs if j.done is None),
            default=loop,
        )
        return loop > max(self.last_progress, expected) + round(grace_seconds * FPS)
