"""Directional opening searches and symmetric replay searches share player identities."""

import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from ..replay_store import PAGE_SIZE, patch_key
from ..vods import card_links
from .benchmarks import benchmark, short_title
from .index import refresh_saved
from .openings import RACES, Card, matches_players, search_terms, versus
from .practice_review import PracticeReview, load_reviews


@dataclass(frozen=True)
class Ticket:
    sides: tuple[Card, ...]
    text: str
    links: tuple = ()
    step_terms: str = field(default="", repr=False)
    review: PracticeReview | None = None

    @property
    def card(self):
        return self.sides[0]

    @property
    def replay(self):
        return len(self.sides) == 2

    @property
    def key(self):
        return self.card.origin if self.replay else self.card.id

    @property
    def description(self):
        def side(c):
            point = benchmark(c, replay=self.replay)
            counts = ", ".join(f"{n} {name}" for name, n in point.counts)
            heading = f"{c.player} · {c.race} · {short_title(c)}"
            if c.engagement:
                return f"{heading}\n{point.hint}"
            return f"{heading}\n{point.caption}   {counts}"

        title = self.review.title if self.review else self.card.map_name
        return "\n".join((title, *(side(c) for c in self.sides)))


def ticket(sides, links, search="", *, review=None):
    text = " ".join((search, *(c.search for c in sides), *(short_title(c) for c in sides)))
    if review:
        title = review.title
        text += f" practice history trial {title} {title.replace('–', '-')}"
    return Ticket(tuple(sides), text.casefold(), links, search, review)


@dataclass
class Filters:
    query: str = ""
    matchup: str = ""
    race: str = ""
    opponent: str = ""
    strategy: str = ""
    opener: str = ""
    include_defenses: bool = False
    event: str = ""
    videos: bool = False
    favorites: bool = False
    sort: str = "Date"
    descending: bool = True
    offset: int = 0
    selected: str = ""
    scroll: int = 0

    def dump(self):
        return json.dumps(asdict(self))

    @classmethod
    def read(cls, raw):
        try:
            data = json.loads(raw)
            settings = cls(**data)
            for key, default in asdict(cls()).items():
                value = getattr(settings, key)
                if type(value) is not type(default):
                    return cls()
                if isinstance(value, str) and len(value) > 400:
                    return cls()
            if settings.sort not in ("Date", "Duration", "Map", "Player", "Patch", "Strategy"):
                return cls()
            if not (0 <= settings.offset <= 2**31 - 1 and 0 <= settings.scroll <= 2**31 - 1):
                return cls()
            if settings.strategy == "Defense":
                settings.include_defenses = True
                settings.strategy = ""
            return settings
        except (ValueError, TypeError):
            return cls()


@dataclass(frozen=True)
class Results:
    rows: list[Ticket]
    matches: int
    total: int
    offset: int


def _trial_ids(rows, terms):
    """Keep trial searches distinct from dates and player names."""
    numbers = {term for term in terms if term.isdecimal()}
    requested = " ".join(terms[terms.index("trial") + 1 :]) if "trial" in terms else ""
    if not requested and not numbers:
        return None
    ids = {t.review.trial for t in rows if t.review}
    if requested and ids:
        # An empty set is an explicit search for an unrecorded trial.
        return {key for key in ids if (requested + " ").startswith(key.casefold() + " ")}
    return numbers.intersection(ids) or None


@dataclass(frozen=True)
class Deck:
    replays: list[Ticket]
    openings: list[Ticket]
    # Search visibility is view state. Deck equality compares ticket contents.
    saved: bool = field(default=False, compare=False, repr=False)

    @classmethod
    def read(
        cls, store, archive, custom, *, saved, history=False, include_interrupted=False, folder=None
    ):
        def links(card):
            return card_links(card.origin, custom.get(card.origin))

        if saved:
            if history:
                pairs = archive.cards()
                reviews = load_reviews(folder, pairs) if folder else {}
                games = [ticket(pair, (), review=reviews.get(pair[0].origin)) for pair in pairs]
                return cls(games, [], saved=True)
            archived = archive.cards()
            if store and hasattr(store, "pending_saved"):
                refresh_saved(store, archived)
            games = [ticket(pair, links(pair[0])) for pair in archived]
            sides = (
                [ticket((c,), links(c)) for race in RACES for c in store.library(race)]
                if store
                else []
            )
            return cls(games, sides, saved=True)
        grouped = defaultdict(list)
        for card, text in store.summaries():
            # The live card supplies the strategy, names and units. Only step
            # terms from the index should survive a change in evidence.
            grouped[card.origin].append((card, text.removeprefix(card.search).strip()))
        games, sides = [], []
        for pair in grouped.values():
            if len(pair) != 2:
                continue
            (a, first), (b, second) = pair
            if a.pid == b.pid or a.team == b.team or a.matchup != b.matchup[::-1]:
                continue
            providers = links(a)
            games.append(ticket((a, b), providers, first + " " + second))
            for card, text in pair:
                if card.frames != 0 and (include_interrupted or not card.replay_only):
                    sides.append(ticket((card,), providers, text))
        return cls(games, sides)

    def items(self, replays):
        return self.replays if replays else self.openings

    def apply_orders(self, cards):
        """Upgrade existing Discover rows in place while their sources are reindexed."""
        incoming = {c.id: c for c in cards if c.engagement}
        changed = {}
        if not incoming:
            return changed

        def upgrade(c):
            candidate = incoming.get(c.id)
            if (
                not candidate
                or (c.team, c.matchup) != (candidate.team, candidate.matchup)
                or c.frames not in (None, candidate.frames)
            ):
                return c
            if c.engagement:
                old, new = c.engagement, candidate.engagement
                before, after = old.investment, new.investment
                if not after:
                    return c
                if old.order != new.order:
                    # Only a final fight can supersede an earlier raid on a
                    # live ticket. Never exchange two established orders.
                    if not (
                        old.role == "Harass"
                        and new.final_fight
                        and old.order.frame < new.first
                        and old.order.total < new.order.total
                    ):
                        return c
                elif before and not (
                    (after.home_fight and not before.home_fight)
                    or (after.drone_pause and not before.drone_pause)
                    or (after.terran and not before.terran)
                    # A new reader can resolve more upgrade names for
                    # the same tracker completions and the same order.
                    or (
                        after.upgrades != before.upgrades
                        and [f for _, f in after.upgrades] == [f for _, f in before.upgrades]
                    )
                    or (new.opener and new.opener.second and not (old.opener and old.opener.second))
                ):
                    return c
            return c.model_copy(
                update={"frames": candidate.frames, "engagement": candidate.engagement}
            )

        origins = {c.origin for c in incoming.values()}
        for rows in (self.replays, self.openings):
            for i, item in enumerate(rows):
                if item.card.origin not in origins:
                    continue
                sides = tuple(upgrade(c) for c in item.sides)
                if sides == item.sides:
                    continue
                rows[i] = changed[item.key] = ticket(
                    sides, item.links, item.step_terms, review=item.review
                )
        if any(not t.replay and t.card.replay_only for t in changed.values()):
            self.openings[:] = [t for t in self.openings if not t.card.replay_only]
        return changed

    def search(self, filters, *, replays, focus=""):
        rows = self.items(replays)
        f = filters
        terms = search_terms(f.query)
        names = versus(f.query)
        trials = _trial_ids(rows, terms)

        def keep(t):
            c = t.card
            if trials is not None and (not t.review or t.review.trial not in trials):
                return False
            if not matches_players(c, names) and not (
                t.review and t.review.matches_players(names, f.query)
            ):
                return False
            if replays:
                if f.matchup and f.matchup not in (c.matchup, c.matchup[::-1]):
                    return False
            elif (
                (f.race and c.race != f.race)
                or (f.opponent and c.matchup[2] != f.opponent[0])
                or (c.defending and not self.saved and not f.include_defenses)
                or (f.strategy and f.strategy != c.badge)
                or (f.opener and f.opener != c.opener)
                or (f.favorites and not c.favorite)
            ):
                return False
            return (
                (not f.videos or t.links)
                and (not f.event or c.event == f.event)
                and all(term in t.text for term in terms)
            )

        keys = {
            "Date": lambda t: t.card.played,
            "Duration": lambda t: t.card.frames or 0,
            "Map": lambda t: t.card.map_name.casefold(),
            "Player": lambda t: t.card.player.casefold(),
            "Patch": lambda t: patch_key(t.card.version) or "",
            "Strategy": lambda t: t.card.badge,
        }
        matches = sorted(filter(keep, rows), key=keys[f.sort], reverse=f.descending)
        offset = min(max(f.offset, 0), max(0, (len(matches) - 1) // PAGE_SIZE * PAGE_SIZE))
        if focus:
            position = next((i for i, t in enumerate(matches) if t.key == focus), None)
            if position is not None:
                offset = position // PAGE_SIZE * PAGE_SIZE
        return Results(matches[offset : offset + PAGE_SIZE], len(matches), len(rows), offset)
