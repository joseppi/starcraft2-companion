"""Small, immutable replay facts persisted with a single player's opening."""

from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator

from ...opponents.tracker import FPS
from ...replay_timeline import ARMY, UNIT_ORDER

HORIZON = round(12 * 60 * FPS)
END = round(13 * 60 * FPS)
DRONE_WINDOW = round(7 * 60 * FPS)
FINAL_WINDOW = round(30 * FPS)
TRANSPORTS = {"Medivac", "Warp Prism", "Transport Overlord"}
FIGHTERS = ARMY - TRANSPORTS - {"Observer", "Raven", "Overseer"}
Composition = tuple[tuple[str, PositiveInt], ...]
Role = Literal["Attack", "Pressure", "All-in", "Defense", "Contest", "Harass", "Interrupted"]


def check_counts(counts):
    names = {name for name, _ in counts}
    if len(names) != len(counts) or not names.issubset(UNIT_ORDER):
        raise ValueError("Invalid unit composition.")


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Selection(Evidence):
    """One exact command. Members are grouped by their type at this loop."""

    frame: int = Field(gt=0, le=END)
    index: NonNegativeInt
    ability: str
    xy: tuple[float, float]
    target: int | None = None
    ready: NonNegativeInt
    members: tuple[tuple[str, tuple[PositiveInt, ...]], ...] = Field(min_length=1)
    pending: Composition = ()

    @property
    def counts(self) -> Composition:
        return tuple((kind, len(tags)) for kind, tags in self.members)

    @property
    def total(self):
        return sum(len(tags) for _, tags in self.members)

    @model_validator(mode="after")
    def check_members(self):
        check_counts(self.counts)
        check_counts(self.pending)
        tags = {tag for _, ids in self.members for tag in ids}
        if (
            self.ready > self.frame
            or len(tags) != self.total
            or any(not ids for _, ids in self.members)
        ):
            raise ValueError("The selection must contain distinct completed units.")
        return self


class SecondDrop(Evidence):
    """The other transport in one split load, with its own unload time and passengers."""

    load_frame: PositiveInt
    order: Selection


class Opener(Evidence):
    role: Literal["Harass", "Poke", "Scout", "Drop"]
    order: Selection
    # For unloads only, retain where the ship and its payload were linked.
    load_frame: PositiveInt | None = None
    load_method: Literal["Load target", "Joint selection", "Passenger orders"] | None = None
    prior: Selection | None = None
    second: SecondDrop | None = None

    @property
    def counts(self) -> Composition:
        if not self.second:
            return self.order.counts
        totals = Counter(dict(self.order.counts))
        totals.update(dict(self.second.order.counts))
        return tuple(sorted(totals.items(), key=lambda p: (-p[1], UNIT_ORDER.index(p[0]))))

    @model_validator(mode="after")
    def check_load(self):
        if self.role == "Drop":
            if not self.load_method or not self.load_frame or self.load_frame >= self.order.frame:
                raise ValueError("Missing or late cargo evidence.")
        elif self.load_frame is not None or self.load_method is not None:
            raise ValueError("Unexpected cargo evidence.")
        if self.second:
            other = self.second.order
            first_tags = {tag for _, ids in self.order.members for tag in ids}
            trips = (self.order, other)
            ships = [
                tuple(k for k, ids in trip.members if k in TRANSPORTS for _ in ids)
                for trip in trips
            ]
            if (
                self.role != "Drop"
                or self.load_method != "Load target"
                or len(ships[0]) != 1
                or ships[0] != ships[1]
                or any(
                    trip.total < 2 or trip.pending or not trip.ability.startswith("Unload")
                    for trip in trips
                )
                or self.second.load_frame >= self.order.frame
                or other.frame < self.order.frame
                or any(first_tags.intersection(ids) for _, ids in other.members)
            ):
                raise ValueError(
                    "A split drop requires two distinct loads before the first unload."
                )
        if self.prior and (self.role != "Drop" or self.prior.frame >= self.order.frame):
            raise ValueError("The previous raid must precede the drop.")
        return self


class Expansion(Evidence):
    """First construction start with this many concurrent town halls."""

    frame: PositiveInt
    abandoned: bool = False


class MineralInvestment(Evidence):
    """Change in mineral value of completed assets, including losses."""

    start: NonNegativeInt
    end: PositiveInt
    army: NonNegativeInt
    total: PositiveInt

    @property
    def share(self):
        return self.army / self.total


class HomeFight(Evidence):
    """The heaviest short burst of worker deaths near this player's bases before departure."""

    start: PositiveInt
    end: PositiveInt
    lost: PositiveInt
    workers_before: PositiveInt
    enemy_fighters_lost: NonNegativeInt
    income_before: PositiveInt
    income_low: NonNegativeInt
    earlier_pull: bool = False
    workers_completed_after: NonNegativeInt = 0


class DronePause(Evidence):
    """The break in Drone completions overlapping an early army order."""

    start: PositiveInt
    resumed: PositiveInt | None = None
    army_before: NonNegativeInt
    reinforcements: NonNegativeInt
    drones_before_contact: NonNegativeInt


class TerranProduction(Evidence):
    """Completed facilities counted by construction start, before the third CC."""

    counts: tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt]
    first_starport: PositiveInt

    @property
    def before_111(self):
        return self.counts in ((1, 0, 0), (1, 1, 0))


class Investment(Evidence):
    """Replay facts for judging the opening independently of the encounter."""

    through: int = Field(gt=0, le=END)
    second: Expansion | None = None
    third: Expansion | None = None
    fourth: Expansion | None = None
    upgrades: tuple[tuple[str, PositiveInt], ...] = ()
    recent_workers: NonNegativeInt
    army_share: float = Field(ge=0, le=1)
    production: Composition = ()
    terran: TerranProduction | None = None
    # Four successive half-minutes, centered on the selected order.
    output: tuple[NonNegativeInt, NonNegativeInt, NonNegativeInt, NonNegativeInt] = (0, 0, 0, 0)
    minerals: MineralInvestment | None = None
    next_worker: PositiveInt | None = None
    following_workers: NonNegativeInt = 0
    workers_lost_before: NonNegativeInt = 0
    first_worker_loss: PositiveInt | None = None
    home_fight: HomeFight | None = None
    drone_pause: DronePause | None = None
    workers_killed: NonNegativeInt = 0
    workers_killed_by_group: NonNegativeInt = 0


class Engagement(Evidence):
    """The first commitment, including any earlier, distinct action."""

    role: Role
    order: Selection
    first: PositiveInt
    first_counts: Composition
    first_pending: Composition = ()
    first_complete: PositiveInt | None = None
    complete_counts: Composition = ()
    opener: Opener | None = None
    first_loss: PositiveInt | None = None
    involved_loss: PositiveInt | None = None
    selected_loss: PositiveInt | None = None
    objective_cancelled: bool = False
    cancellation: PositiveInt | None = None
    nearby_sample: PositiveInt | None = None
    nearby_units: NonNegativeInt = 0
    bases: NonNegativeInt | None = None
    building: NonNegativeInt = 0
    flying: NonNegativeInt = 0
    workers: NonNegativeInt
    income: NonNegativeInt | None = None
    army_minerals: NonNegativeInt | None = None
    last_worker: PositiveInt | None = None
    mules: NonNegativeInt | None = None
    workers_lost: NonNegativeInt = 0
    workers_before: NonNegativeInt | None = None
    income_before: NonNegativeInt | None = None
    income_low: NonNegativeInt | None = None
    investment: Investment | None = None
    final_fight: bool = False

    @property
    def encounter(self):
        # The detector uses these subtypes to choose a wave. The encounter
        # itself can be observed independently of the inferred strategy.
        return "Attack" if self.role in ("All-in", "Pressure") else self.role

    @property
    def terms(self):
        yield self.encounter
        yield from (name for name, _ in self.order.counts)
        if self.opener:
            yield self.opener.role
            if self.opener.second:
                yield "Split drop"
            yield from (name for name, _ in self.opener.counts)

    @model_validator(mode="after")
    def check_timing(self):
        check_counts(self.first_counts)
        check_counts(self.first_pending)
        check_counts(self.complete_counts)
        if bool(self.first_complete) != bool(self.complete_counts) or (
            self.first_complete and self.first_complete < self.first
        ):
            raise ValueError("The first complete order must belong to this push.")
        if not self.first_counts or self.first > self.order.frame:
            raise ValueError("The first command must precede or equal the chosen command.")
        if self.selected_loss and self.selected_loss <= self.order.frame:
            raise ValueError("A selected unit had already died.")
        if self.opener and (
            self.opener.order.frame >= self.first
            or (self.opener.second and self.opener.second.order.frame >= self.first)
            or sum(n for _, n in self.opener.counts) >= self.order.total
        ):
            raise ValueError("An opener must be a smaller earlier group.")
        return self
