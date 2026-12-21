"""Play selections are local to the window. No Library or Game Plan writes."""

from dataclasses import dataclass, field, replace

from companion.browsing.openings import Card, Recording, reviewed_side
from companion.model import Build
from companion.opponents.tickets import Ticket
from companion.opponents.tracker import FPS, LIMIT
from companion.planning.catalog import opening
from companion.planning.readiness import REVIEWED, Benchmark, build_benchmark

from . import queenbot, shared
from .client import MatchSpec

PRESET = "dark-preset"
MAX_SECONDS = round(LIMIT / FPS)


def opening_seconds(card):
    """Whole seconds that the user can actually select on the Play duration control."""
    if card.practice_match:
        # Practice history is for reviewing previous attempts, never new targets.
        return 0
    horizon = card.frames if card.frames is not None else card.end
    return min(MAX_SECONDS, int(horizon / FPS))


@dataclass(frozen=True)
class Opening:
    """A ticket is one participant. Compiled variants are only launch artifacts."""

    key: str | int
    player: str
    race: str
    title: str
    arena: str
    tag: str = ""
    army: tuple = ()
    counted_at: int = 0
    endpoint: int | None = None
    maximum: int = MAX_SECONDS
    origin: str = ""
    pid: int = 0
    event: str = ""
    card: Card | None = None
    recording: Recording | None = None
    build: Build | None = None
    ticket: Ticket | None = None
    saved: bool = False
    archived: bool = False
    search: str = ""
    point: Benchmark | None = None

    @property
    def duration(self):
        return min(self.maximum, self.endpoint or 300)

    @property
    def identity(self):
        return f"{self.origin}:{self.pid}" if self.origin and self.pid else self.key

    @property
    def preset(self):
        return self.key == PRESET

    @property
    def opening_only(self):
        """A ticket's build style is not the selected participant's replay strategy."""
        card = self.card or (self.recording.card if self.recording else None)
        return card is not None and card.badge == "Pressure"

    @property
    def can_play(self):
        return not self.preset and bool(self.build or self.recording or self.origin)

    @property
    def can_control(self):
        return bool(self.preset or self.ticket or (self.origin and self.pid))

    @property
    def adjustable(self):
        return bool(
            self.origin and self.pid and not (self.ticket and self.ticket.status == "Custom")
        )

    @classmethod
    def shared(cls, card, *, saved=False, archived=False, endpoint=None, search=""):
        # Card.end describes how far extraction went. It isn't an opening marker.
        maximum = opening_seconds(card)
        if maximum < 1:
            raise ValueError("This replay has no opening to practice.")
        name = shared.benchmarks.short_title(card)
        point = shared.benchmarks.benchmark(card)
        return cls(
            card.id,
            card.player,
            card.race,
            name,
            card.map_name,
            card.badge,
            point.counts,
            point.frame,
            endpoint,
            maximum,
            card.origin,
            card.pid,
            card.event,
            card=card,
            saved=saved,
            archived=archived,
            search=search,
            point=point,
        )

    @classmethod
    def library(cls, key, build):
        info = opening(build)
        point = build_benchmark(build, info)
        side = reviewed_side(build)
        if build.source == "Replay" and build.track:
            side = build.origin, build.track.pid
        origin, pid = side or ("", 0)
        return cls(
            key,
            build.player or "You",
            "Terran",
            point.title_for(info) if point else info.title,
            build.map_name,
            info.tag,
            point.counts if point else info.army,
            point.frame if point else 0,
            build.cutoff,
            origin=origin,
            pid=pid,
            build=build,
            saved=True,
            point=point,
        )

    @classmethod
    def prepared(cls, t, side=None, point=None):
        origin, pid = side or ("", 0)
        if not point and side and t.status != "Custom":
            point = REVIEWED.get(side)
        return cls(
            f"{origin}:{pid}" if origin and pid else t.key,
            t.player,
            t.race,
            t.title,
            t.arena,
            t.style,
            point.counts if point else t.army,
            point.frame if point else round(t.duration * FPS),
            t.duration,
            origin=origin,
            pid=pid,
            ticket=t,
            point=point,
        )

    def recorded(self, recording):
        if recording.card.id != self.identity or recording.card.race != self.race:
            raise ValueError("This opening does not match the selected participant.")
        return replace(self, recording=recording)


def dark_preset():
    return Opening(PRESET, "Dark", "Zerg", "Original QueenBot preset", queenbot.ARENA)


@dataclass(frozen=True)
class Replay:
    sides: tuple[Opening, Opening]
    map_id: str = ""

    def __post_init__(self):
        a, b = self.sides
        if not a.origin or a.origin != b.origin or not a.pid or not b.pid or a.pid == b.pid:
            raise ValueError("A replay needs two distinct participants from the same game.")
        if a.arena != b.arena:
            raise ValueError("The opening maps disagree.")
        if (
            a.card
            and b.card
            and (
                a.card.team == b.card.team
                or a.card.matchup != self.matchup
                or b.card.matchup != f"{b.race[0]}v{a.race[0]}"
            )
        ):
            raise ValueError("The recorded players do not form the selected matchup.")

    @property
    def origin(self):
        return self.sides[0].origin

    @property
    def title(self):
        a, b = self.sides
        return f"{a.player} vs {b.player}"

    @property
    def matchup(self):
        a, b = self.sides
        return f"{a.race[0]}v{b.race[0]}"


@dataclass
class Match:
    human: Opening | None = None
    bot: Opening | None = None
    map_id: str = ""
    seconds: int = 0

    def choose_bot(self, bot):
        self.bot = bot
        self.seconds = bot.duration if bot else 0

    def duration(self, seconds):
        if not self.bot or not 1 <= seconds <= self.bot.maximum:
            raise ValueError("Choose a time within the selected opening.")
        self.seconds = seconds

    @property
    def swappable(self):
        return bool(self.human and self.bot and self.human.can_control and self.bot.can_play)

    def swap(self):
        if not self.swappable:
            raise ValueError("Choose two replay openings to swap sides.")
        other = self.human
        self.human = self.bot
        self.choose_bot(other)


@dataclass
class PlaySession:
    custom: Match = field(default_factory=Match)
    replay: Match = field(default_factory=Match)
    game: Replay | None = None
    from_replay: bool = False
    builtin: bool = True
    ai: MatchSpec = field(default_factory=MatchSpec)

    @property
    def match(self):
        return self.replay if self.from_replay else self.custom

    @property
    def against_ai(self):
        return self.builtin and not self.from_replay

    def select(self, game, human=0):
        self.game = game
        self.replay = Match(map_id=game.map_id)
        self.play_as(human)

    def play_as(self, index):
        if not self.game or index not in (0, 1):
            raise ValueError("Choose one of the two replay players.")
        self.replay.human = self.game.sides[index]
        self.replay.choose_bot(self.game.sides[1 - index])

    def customize(self):
        if not self.game:
            raise ValueError("Choose a replay first.")
        self.custom = replace(self.replay)
        self.from_replay = self.builtin = False
