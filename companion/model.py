from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .maps import COMPANION_KEY
from .planning.spec import LOOPS, MOVES, Plan
from .research import RESEARCH

MATCHES = ["TvX", "TvZ", "TvP", "TvT"]
STRUCTURES = (
    "Supply Depot",
    "Barracks",
    "Refinery",
    "Orbital Command",
    "Command Center",
    "Reactor",
    "Factory",
    "Tech Lab",
    "Starport",
    "Engineering Bay",
    "Bunker",
    "Armory",
    "Missile Turret",
    "Sensor Tower",
    "Ghost Academy",
    "Fusion Core",
    "Planetary Fortress",
)
PARENTS = ("Barracks", "Starport", "Factory")
ADDONS = ("Tech Lab", "Reactor")
BYUN = "https://lotv.spawningtool.com/23543/"


def stamp(t):
    m, s = divmod(int(t), 60)
    return f"{m}:{s:02d}"


def loop_tenths(loops: int) -> int:
    """Keep the 22.4 Hz rate exact at half-tenth boundaries, such as 140 loops."""
    loops_per_ten_seconds = round(10 * LOOPS)
    return round(loops * 100 / loops_per_ten_seconds)


def precise(t):
    if t == int(t):
        return stamp(t)
    cs = round(t * 100)
    return f"{stamp(cs // 100)}.{cs % 100:02d}"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class Cue(Model):
    at: float = Field(ge=0, lt=36000)
    order: int | None = Field(default=None, ge=0)
    structure: str = Field(min_length=1, max_length=60)
    parent: str = ""
    parent_id: str = Field(default="", max_length=40)
    supply: int | None = Field(default=None, ge=0, le=999)
    enabled: bool = True
    warning: str = Field(default="", max_length=120)

    @property
    def label(self):
        return " ".join(filter(None, [self.parent, self.parent_id, self.structure]))

    @property
    def resolved(self):
        if self.structure in MOVES:
            return self.parent in PARENTS
        return (self.structure in STRUCTURES or self.structure in RESEARCH) and (
            self.parent in PARENTS if self.structure in ADDONS else not self.parent
        )

    @model_validator(mode="after")
    def check(self):
        if not self.resolved and (self.enabled or not self.warning):
            raise ValueError("Unknown action or missing add-on parent")
        return self


class Producer(Model):
    """One physical structure. A lift or upgrade never creates another row."""

    kind: Literal["Command Center", "Barracks", "Factory", "Starport"]
    start: int
    ready: int | None = None
    lost: int | None = None
    # Frame, attachment or upgrade, completion frame. An empty name detaches it.
    attachments: list[tuple[int, str, int | None]] = Field(default_factory=list)
    flights: list[tuple[int, bool]] = Field(default_factory=list)
    births: list[tuple[int, str]] = Field(default_factory=list)
    # Birth index -> death frame, linked by the replay unit tag.
    deaths: dict[int, int] = Field(default_factory=dict)
    complete_history: bool = True

    @model_validator(mode="after")
    def ordered_history(self):
        from .planning.producers import PRODUCTION_UNITS

        # The preview bisects the saved birth frames. Sorting an inconsistent
        # track here would silently attach death indexes to the wrong unit.
        if self.ready is not None and self.ready < self.start:
            raise ValueError("Producer completion precedes construction")
        previous = self.ready
        for frame, unit in self.births:
            if previous is None or frame < previous or unit not in PRODUCTION_UNITS[self.kind]:
                raise ValueError("Invalid production sequence")
            previous = frame
        for index, death in self.deaths.items():
            if not 0 <= index < len(self.births) or death < self.births[index][0]:
                raise ValueError("Invalid production loss")
        return self


class ReplayTrack(Model):
    """Observed counts bound to one player's unchanged opening. Times are game loops."""

    signature: str
    pid: int
    end: int
    units: dict[str, tuple[list[int], list[int]]]
    buildings: dict[str, tuple[list[int], list[int], list[int], list[int]]]
    producers: list[Producer] = Field(default_factory=list)
    target: str
    ready: int | None
    tag: str
    opponent: str
    played: str
    disruption: str = ""
    contact: int | None = None

    @model_validator(mode="after")
    def valid_track(self):
        from .planning.extract import BUILDINGS, TROOPS

        if self.ready is None:
            if self.target or not self.producers:
                raise ValueError("Missing milestone timing")
        elif not 0 < self.ready <= self.end:
            raise ValueError("Invalid replay timing")
        if "Command Center" not in self.buildings:
            raise ValueError("Invalid replay timing or starting base")
        if self.units.keys() - set(TROOPS.values()) or self.buildings.keys() - (
            set(BUILDINGS.values()) | set(ADDONS)
        ):
            raise ValueError("Unexpected replay unit or structure")
        return self


class Build(Model):
    name: str = Field(min_length=1, max_length=140)
    matchup: Literal["TvX", "TvP", "TvZ", "TvT"] = "TvX"
    player: str = Field(default="", max_length=100)
    creator: str = Field(default="", max_length=100)
    team: int | None = None
    map_name: str = Field(default="", max_length=160)
    version: str = Field(default="", max_length=50)
    source: Literal["Spawning Tool", "Replay", "Clipboard", "Planner"] = "Clipboard"
    plan: Plan | None = None
    track: ReplayTrack | None = None
    origin: str = Field(default="", max_length=500)
    imported: datetime = Field(default_factory=lambda: datetime.now(UTC))
    cutoff: int = Field(default=300, ge=1, le=35999)
    ignored: int = Field(default=0, ge=0)
    favorite: bool = False
    cues: list[Cue] = Field(min_length=1, max_length=3000)

    @model_validator(mode="after")
    def ordered(self):
        for ordinal, cue in enumerate(self.cues):
            if cue.order is None:
                cue.order = ordinal
        self.cues.sort(key=lambda c: (c.at, c.order))
        return self

    @property
    def visible(self):
        return [c for c in self.cues if c.enabled and c.at < self.cutoff]


class OverlayLayout(Model):
    scale: float = Field(default=1, ge=0.5, le=2)
    opacity: float = Field(default=1, ge=0.2, le=1)
    right: int = Field(default=24, ge=0, le=1900)
    bottom: int = Field(default=270, ge=0, le=1060)
    screen: str = ""


class Settings(OverlayLayout):
    macro_layout: OverlayLayout = Field(default_factory=OverlayLayout)
    loading_enabled: bool = True
    detect_loading_map: bool = Field(default=False, strict=True)
    strip_enabled: bool = True
    macro_enabled: bool = False
    macro_interval: int = Field(default=30, ge=10, le=120)
    macro_duration: int = Field(default=6, ge=4, le=8)
    macro_sound: bool = False
    macro_pulse: bool = True
    icons: str = Field(default="", max_length=1000)
    speed: float = Field(default=6, ge=3, le=16)
    keys: tuple[str, str, str] = ("Ctrl+Alt+F8", "Ctrl+Alt+F9", "Ctrl+Alt+F10")
    companion_key: str = COMPANION_KEY

    @property
    def shortcuts(self):
        return (*self.keys, self.companion_key)


def seed():
    times = [
        17,
        39,
        44,
        86,
        99,
        110,
        119,
        123,
        132,
        144,
        157,
        171,
        195,
        199,
        222,
        228,
        251,
        259,
        263,
        265,
    ]
    supplies = [14, 15, 16, 19, 20, 20, 21, 21, 22, 23, 26, 27, 32, 32, 41, 41, 51, 53, 53, 55]
    kinds = [0, 1, 2, 3, 4, 1, 5, 0, 2, 6, 7, 3, 8, 5, 0, 0, 9, 7, 2, 0]
    parents = {
        119: ("Barracks", "#1"),
        157: ("Barracks", "#2"),
        199: ("Factory", ""),
        259: ("Factory", ""),
    }
    cues = []
    for t, s, k in zip(times, supplies, kinds, strict=True):
        parent, identifier = parents.get(t, ("", ""))
        cues.append(
            Cue(at=t, supply=s, structure=STRUCTURES[k], parent=parent, parent_id=identifier)
        )
    cues.append(Cue(at=178, supply=27, structure="Stimpack"))
    cues.sort(key=lambda c: c.at)
    return Build(
        name="ByuN · 2-1-1 vs Dark",
        player="ByuN",
        matchup="TvZ",
        cutoff=275,
        source="Spawning Tool",
        origin=BYUN,
        map_name="King Sejong Station LE · Game 5 · 2016",
        cues=cues,
    )


class DensityError(ValueError):
    pass


def groups(build):
    """Only collapse consecutive matching starts. Keep the original cues for stepping."""
    clusters = []
    for cue in build.visible:
        if clusters:
            first = clusters[-1][0]
            if (
                cue.at - first.at <= 2
                and cue.structure == first.structure
                and cue.parent == first.parent
                and (cue.structure not in MOVES or cue.parent_id == first.parent_id)
            ):
                clusters[-1].append(cue)
                continue
        clusters.append([cue])
    return clusters


def layout(
    build, speed, *, clusters=None, min_gap=18, icon_size=60, third_row_size=40, row_limit=3
):
    lanes = [None, None]
    result = []
    for cluster in groups(build) if clusters is None else clusters:
        cue = cluster[0]
        x = cue.at * speed
        room = [x - last[0] if last else float("inf") for last in lanes]
        if max(room) < min_gap and len(lanes) < row_limit:
            lanes.append(None)
            room.append(float("inf"))
        if max(room) < min_gap:
            rows = "three" if row_limit == 3 else str(row_limit)
            raise DensityError(
                f"{precise(cue.at)} is too dense for {rows} rows. Uncheck a cue or increase speed."
            )
        lane = next(
            (i for i, gap in enumerate(room) if gap >= icon_size + 2), room.index(max(room))
        )
        if room[lane] < icon_size + 2:
            lanes[lane][2] = room[lane] - min(2, room[lane] / 4)
        item = [x, lane, icon_size, cue]
        lanes[lane] = item
        result.append(item)
    if len(lanes) >= 3:
        for item in result:
            item[2] = min(item[2], third_row_size)
    return result
