"""Read the shared index and original replay sources without changing Library state."""

from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from companion.browsing.estimates import estimate
from companion.browsing.extract import extract, read_openings
from companion.browsing.library import ERRORS as BROWSE_ERRORS
from companion.browsing.openings import RACES
from companion.opponents import sources, starts
from companion.opponents.compiler import UnsupportedOpening
from companion.opponents.tickets import UNIT_LABELS, MapUnavailable, Ticket
from companion.opponents.tickets import Catalog as Opponents
from companion.opponents.tracker import ARMY
from companion.opponents.transfer import retain
from companion.opponents.zerg import MORPH_FROM
from companion.planning.readiness import ESTIMATED, PRODUCED, PRODUCTION_LIMIT, REVIEWED, Benchmark

from . import queenbot, shared
from .session import Opening, Replay, dark_preset, opening_seconds


def prepared_point(plan):
    """Prepared variants can outlive their replay. Only count completed goals."""
    end = plan["cutoff"]
    # A shorter rehearsal still belongs to the same reviewed replay participant.
    if reviewed := REVIEWED.get((plan["replay_sha256"], plan["pid"])):
        return reviewed
    units = defaultdict(lambda: ([], []))
    upgrades = {}
    produced = Counter()
    frame = min(PRODUCTION_LIMIT, end)
    for goal in sorted(plan["goals"], key=lambda g: g["end"]):
        kind, at, n = goal["kind"], goal["end"], goal["count"]
        if kind == "BLINKTECH" and at <= end:
            upgrades["Blink"] = at
        if kind not in ARMY or not 1 <= n <= 200:
            continue
        if (parent := MORPH_FROM.get(kind)) in ARMY:
            units[parent.title()][1].extend([goal["start"]] * n)
        if at <= end:
            name = UNIT_LABELS.get(kind, kind.title())
            units[name][0].extend([at] * n)
            if at <= frame:
                produced[name] += n
    for _, exits in units.values():
        exits.sort()
    if point := estimate(plan["race"], plan["style"], units, upgrades, losses={}):
        return Benchmark(
            point.frame,
            ESTIMATED,
            point.counts,
            "Estimated from prepared completion times. Unit losses are unavailable.",
        )
    return Benchmark(frame, PRODUCED, tuple(produced.most_common(4)))


class Catalog(Opponents):
    """Retain the participant ID when the existing catalogue validates a plan."""

    def __init__(self, *args):
        super().__init__(*args)
        self.identities = {}
        self.points = {}

    def map_data(self, arena):
        try:
            return super().map_data(arena)
        except MapUnavailable:
            if arena != queenbot.MAP_HASH or not queenbot.installed():
                raise
            try:
                return queenbot.map_bytes()
            except (OSError, RuntimeError) as exc:
                raise MapUnavailable(
                    "King Sejong Station LE is missing or changed. "
                    "Select the original .SC2Map or .s2ma file."
                ) from exc

    def read(self, root, key, *, current=None):
        ticket, plan = super().read(root, key, current=current)
        if not plan.get("custom"):
            # list() supplies a shared controller lookup. A freshly compiled ticket
            # receives its start record immediately after the compiler reads it.
            if current is not None:
                starts.require(self, plan)
            self.identities[key] = (plan["replay_sha256"], plan["pid"])
            self.points[key] = prepared_point(plan)
        return ticket, plan

    def resolve(self, ticket):
        plan, data = super().resolve(ticket)
        if not plan.get("custom"):
            starts.require(self, plan)
        return plan, data


@dataclass
class Roster:
    saved: dict = field(default_factory=dict)
    openings: dict = field(default_factory=dict)
    games: dict = field(default_factory=dict)
    saved_games: dict = field(default_factory=dict)
    issue: str = ""

    def merged(self, builds, tickets, identities, direct, preset, *, points=None):
        """One choice per replay participant, independent of prepared durations."""
        saved = dict(self.saved)
        all_sides = dict(self.openings)
        games = dict(self.games)
        for replay in direct.values():
            games[replay.origin] = replay
            for side in replay.sides:
                all_sides[side.identity] = side
        verified = {(s.origin, s.pid) for s in all_sides.values() if s.race == "Terran"}
        verified.update(
            identities[t.key]
            for t in tickets.values()
            if t.race == "Terran" and t.key in identities
        )
        for key, build in builds.items():
            # The legacy Build format only records Terran practice. Require the
            # same participant in a verified pair and a consistent starting economy.
            if build.source == "Replay" and (
                not build.track
                or (build.origin, build.track.pid) not in verified
                or build.track.units.get("SCV", ((), ()))[0].count(0) != 12
            ):
                continue
            side = Opening.library(key, build)
            if build.source == "Replay" and side.identity in saved:
                continue
            saved[key] = side
            all_sides.setdefault(side.identity, side)
        prepared = {}
        pairs = defaultdict(dict)
        for ticket in tickets.values():
            side = Opening.prepared(
                ticket, identities.get(ticket.key), (points or {}).get(ticket.key)
            )
            previous = prepared.get(side.identity)
            if previous and abs(previous.duration - 300) <= abs(side.duration - 300):
                continue
            prepared[side.identity] = side
            if side.origin:
                pairs[side.origin][side.pid] = side
        for origin, pair in pairs.items():
            if len(pair) == 2 and origin not in games:
                a, b = sorted(pair.values(), key=lambda s: s.pid)
                if a.ticket.map_id == b.ticket.map_id:
                    games[origin] = Replay((a, b), a.ticket.map_id)
        for identity, side in prepared.items():
            all_sides.setdefault(identity, side)
        # Keep the replay pair intact. A forced response cannot supply an
        # independent plan unless the player deliberately kept that side.
        disrupted = {
            s.identity
            for game in games.values()
            for s in game.sides
            if s.card and s.card.replay_only
        }
        for identity in disrupted:
            if identity in self.saved:
                all_sides[identity] = self.saved[identity]
            else:
                all_sides.pop(identity, None)
        humans = {s.key: s for s in all_sides.values() if s.can_play}
        bots = {s.key: s for s in all_sides.values() if s.can_control}
        if preset:
            special = dark_preset()
            bots[special.key] = special
        return saved, humans, bots, games

    def include_archive(self, cards):
        if any(not opening_seconds(card) for card in cards):
            return
        sides = []
        for card in cards:
            indexed = self.openings.get(card.id)
            terms = indexed.search if indexed else ""
            sides.append(Opening.shared(card, archived=True, search=terms))
        game = Replay(tuple(sides))
        self.games[game.origin] = self.saved_games[game.origin] = game
        for side in sides:
            self.openings[side.identity] = side


class ReadOnlyTickets:
    """Keep reading the Library and Discover index independent of controller preparation."""

    unavailable = "Could not read Library replay data. You can still open a local .SC2Replay."

    def __init__(self, store=None, *, archive=None, issue=""):
        self.store = store
        self.issue = issue
        self.archive = archive
        self._pair = {}
        self._research = {}

    @classmethod
    def from_browser(cls, browser):
        archive = browser.window.service.replays
        # Do not initialize a new index on a profile that has never used Discover.
        if not (browser.folder / "discover/races.sqlite").is_file():
            return cls(archive=archive)
        try:
            return cls(browser.store, archive=archive)
        except BROWSE_ERRORS:
            return cls(archive=archive, issue=cls.unavailable)

    def read(self):
        result = Roster(issue=self.issue)
        if self.store is not None:
            try:
                self.openings(result)
            except BROWSE_ERRORS:
                # The disposable index and saved replays are independent.
                result = Roster(issue=self.unavailable)
        if self.archive is not None:
            try:
                for cards in self.archive.cards():
                    result.include_archive(cards)
            except BROWSE_ERRORS:
                result.issue = self.unavailable
        return result

    def openings(self, result):
        pairs = defaultdict(dict)
        for race in RACES:
            for card in self.store.library(race):
                if not opening_seconds(card):
                    continue
                side = Opening.shared(card, saved=True)
                result.saved[side.identity] = side
                result.openings[side.identity] = side
        for card, text in shared.indexed(self.store):
            if not opening_seconds(card):
                continue
            side = Opening.shared(card, search=text)
            pairs[card.origin][card.pid] = side
        for pair in pairs.values():
            # A partial scan must not qualify a lone participant for either role.
            if len(pair) == 2:
                game = Replay(tuple(pair[k] for k in sorted(pair)))
                result.games[game.origin] = game
                for side in game.sides:
                    result.openings[side.identity] = side

    def detail(self, side):
        if not side.card or side.recording:
            return side
        if side.archived and self.archive is not None:
            # Fetch the two recordings together, on selection, never while listing.
            if side.identity not in self._pair:
                self._pair = {r.card.id: r for r in self.archive.load(side.origin)}
            if side.identity not in self._pair:
                raise ValueError("This saved replay does not contain the selected participant.")
            return side.recorded(self._pair[side.identity])
        if self.store is None:
            return side
        recording = self.store.load(side.identity, saved=side.saved)
        if recording.card.research is None:
            # Play can be opened before the Library worker refreshes an older save.
            # Only read this selection and keep the result local to this session.
            try:
                recording = self._with_research(recording)
            except BROWSE_ERRORS:
                pass  # The recorded building starts are still usable without the source.
        return side.recorded(recording)

    def _with_research(self, recording):
        card = recording.card
        if card.id not in self._research:
            if not (raw := self.original(card.origin)):
                return recording
            pair = read_openings(raw, card.origin, card.event)
            self._research = {r.card.id: r.card for r in pair}
        source = self._research.get(card.id)
        if (
            not source
            or source.practice_match
            or (source.team, source.matchup) != (card.team, card.matchup)
            or card.frames not in (None, source.frames)
        ):
            return recording
        updated = card.model_copy(update={"research": source.research, "frames": source.frames})
        return recording.model_copy(update={"card": updated})

    def original(self, origin):
        if self.archive is not None:
            raw = self.archive.original(origin)
            if raw is not None:
                return raw
        return shared.original(self.store, origin)


def recorded_game(loaded, event):
    """The shared extractor validates both frame-zero economies before returning either."""
    records = extract(loaded.game, loaded.digest, event)
    sides = tuple(Opening.shared(r.card).recorded(r) for r in records)
    return Replay(sides, loaded.game.map_hash)


@dataclass(frozen=True)
class LocalGame:
    game: Replay
    loaded: sources.Replay


@dataclass(frozen=True)
class Preparation:
    human: Opening | None
    bot: Opening | None
    ticket: Ticket | None = None
    error: str = ""
    missing: Opening | None = None
    shorter: int | None = None
    retry_map: bool = False
    unsupported: bool = False


class MissingReplay(ValueError):
    def __init__(self, side, error):
        super().__init__(str(error))
        self.side = side


class Originals:
    """A bounded session cache of verified sources shared by both setup screens."""

    def __init__(self, catalog):
        self.catalog = catalog
        self.files = {}
        self.cache = OrderedDict()
        self.available = None

    def remember(self, origin, source):
        if isinstance(source, Path):
            self.files[origin] = source

    def locate(self, origin, event, tickets):
        if (path := self.files.get(origin)) and path.is_file():
            return path
        raw = tickets.original(origin)
        if raw is not None:
            return raw
        if self.available is None:
            self.available = {s.origin: s for s in sources.sources(self.catalog)}
        if origin in self.available:
            return self.available[origin]
        if event:
            return sources.Source(event, origin, "", "", "", "", False)
        raise ValueError("Locate the original .SC2Replay for this opening.")

    def open(self, source, expected="", event=""):
        loaded = (
            sources.inspect(source)
            if isinstance(source, bytes)
            else sources.open_replay(self.catalog, source)
        )
        if expected and loaded.digest != expected:
            raise sources.ReplayUnavailable(
                "This file is a different replay. Locate the original .SC2Replay."
            )
        event = event or getattr(source, "event", "local")
        game = recorded_game(loaded, event)
        local = LocalGame(game, loaded)
        self.remember(game.origin, source)
        self.cache.pop(game.origin, None)
        return retain(self.cache, game.origin, lambda: local, 2)

    def for_side(self, side, tickets):
        if not side.origin or not side.pid:
            raise ValueError("Select an opening with a recorded replay participant.")
        local = self.cache.get(side.origin)
        if not local:
            try:
                source = self.locate(side.origin, side.event, tickets)
            except BROWSE_ERRORS as exc:
                self.available = None
                raise MissingReplay(side, exc) from exc
            try:
                local = self.open(source, side.origin, side.event)
            except (OSError, sources.ReplayUnavailable) as exc:
                self.available = None
                raise MissingReplay(side, exc) from exc
        if not any(
            other.identity == side.identity and other.race == side.race
            for other in local.game.sides
        ):
            raise ValueError("The original replay does not contain this participant.")
        return local

    def preview(self, side, tickets):
        # Study uses the full replay reader even for patches outside the bot's
        # controller support. Only retain a dropped path for an explicit later save.
        from companion.browsing import index, match_data

        source = self.files.get(side.origin)
        if source and source.is_file():
            raw = index.original(None, side.origin, path=source)
            return replace(
                match_data.decode(raw, expected=side.origin, event=side.event), source=source
            )
        if raw := tickets.original(side.origin):
            return match_data.decode(raw, expected=side.origin, event=side.event)
        local = self.cache.get(side.origin)
        if not local:
            # A preview can overlap a new selection. Only preparation owns the LRU.
            reader = Originals(self.catalog)
            reader.files = self.files.copy()
            local = reader.for_side(side, tickets)
        return shared.preview(local)

    def detail(self, side, tickets):
        if not side or side.build or side.recording:
            return side
        if side.card:
            try:
                detail = tickets.detail(side)
            except BROWSE_ERRORS:
                detail = None
            if detail and detail.recording:
                return detail
        local = self.for_side(side, tickets)
        recorded = next(s for s in local.game.sides if s.identity == side.identity)
        if side.card:
            return side.recorded(recorded.recording)
        return replace(recorded, key=side.key, endpoint=side.endpoint, ticket=side.ticket)

    def opponent(self, side, seconds, map_file, tickets):
        if side.ticket and seconds == side.ticket.duration and not map_file:
            return side.ticket
        local = self.for_side(side, tickets)
        return sources.prepare(self.catalog, local.loaded, side.pid, seconds, map_file)

    def strategy(self, side, tickets, spec):
        """Resolve the actual recording on the game worker, once per match setup."""
        from companion.opponents.strategy import compile_strategy

        if not side.origin or not side.pid or spec.plan.get("custom"):
            return spec
        if side.opening_only:
            spec = replace(spec, opening_only=True)
        try:
            local = self.for_side(side, tickets)
        except MissingReplay:
            # A previously prepared opening still works without the source pack.
            return spec
        if not side.card and not side.recording:
            recorded = next(s for s in local.game.sides if s.identity == side.identity)
            spec = replace(spec, opening_only=recorded.opening_only)
        data = compile_strategy(local.loaded, spec.plan)
        return replace(spec, continuation=data) if data else spec

    def prepare(self, human, bot, seconds, provider, map_file, *, paired):
        """Resolve the selected sides on one worker. Retain details on recoverable errors."""
        try:
            human = self.detail(human, provider)
            if not bot or bot.preset:
                return Preparation(human, bot)
            if bot.card or paired:
                bot = self.detail(bot, provider)
            ticket = self.opponent(bot, seconds, map_file, provider)
            return Preparation(human, bot, ticket)
        except MissingReplay as exc:
            return Preparation(human, bot, error=str(exc), missing=exc.side)
        except sources.ShorterOpening as exc:
            return Preparation(human, bot, error=str(exc), shorter=exc.seconds)
        except UnsupportedOpening as exc:
            return Preparation(human, bot, error=str(exc), unsupported=True)
        except MapUnavailable as exc:
            return Preparation(human, bot, error=str(exc), retry_map=True)
        except (OSError, ValueError) as exc:
            return Preparation(human, bot, error=str(exc) or "The opening could not be prepared.")
