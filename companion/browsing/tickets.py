"""Directional opening searches and symmetric replay searches share player identities."""

import json
from collections import defaultdict
from dataclasses import asdict, dataclass

from ..replay_store import PAGE_SIZE, patch_key
from ..vods import card_links
from .benchmarks import benchmark, short_title
from .openings import RACES, Card, matches_players, search_terms, versus


@dataclass(frozen=True)
class Ticket:
    sides: tuple[Card, ...]
    text: str
    links: tuple = ()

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
            return f"{c.player} · {c.race} · {short_title(c)}\n{point.caption}   {counts}"

        return "\n".join((self.card.map_name, *(side(c) for c in self.sides)))


def ticket(sides, links, search=""):
    text = " ".join((search, *(c.search for c in sides), *(short_title(c) for c in sides)))
    return Ticket(tuple(sides), text.casefold(), links)


@dataclass
class Filters:
    query: str = ""
    matchup: str = ""
    race: str = ""
    opponent: str = ""
    strategy: str = ""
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
            return settings
        except (ValueError, TypeError):
            return cls()


@dataclass(frozen=True)
class Results:
    rows: list[Ticket]
    matches: int
    total: int
    offset: int


@dataclass(frozen=True)
class Deck:
    replays: list[Ticket]
    openings: list[Ticket]

    @classmethod
    def read(cls, store, archive, custom, *, saved):
        def links(card):
            return card_links(card.origin, custom.get(card.origin))

        if saved:
            games = [ticket(pair, links(pair[0])) for pair in archive.cards()]
            sides = (
                [ticket((c,), links(c)) for race in RACES for c in store.library(race)]
                if store
                else []
            )
            return cls(games, sides)
        grouped = defaultdict(list)
        for card, text in store.summaries():
            grouped[card.origin].append((card, text))
        games, sides = [], []
        for pair in grouped.values():
            if len(pair) != 2:
                continue
            (a, first), (b, second) = pair
            if a.pid == b.pid or a.team == b.team or a.matchup != b.matchup[::-1]:
                continue
            providers = links(a)
            games.append(ticket((a, b), providers, first + " " + second))
            sides.extend((ticket((a,), providers, first), ticket((b,), providers, second)))
        return cls(games, sides)

    def items(self, replays):
        return self.replays if replays else self.openings

    def search(self, filters, *, replays, focus=""):
        rows = self.items(replays)
        f = filters
        terms = search_terms(f.query)
        names = versus(f.query)

        def keep(t):
            c = t.card
            if not matches_players(c, names):
                return False
            if replays:
                if f.matchup and f.matchup not in (c.matchup, c.matchup[::-1]):
                    return False
            elif (
                (f.race and c.race != f.race)
                or (f.opponent and c.matchup[2] != f.opponent[0])
                or (f.strategy and c.tag != f.strategy)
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
            "Strategy": lambda t: t.card.tag,
        }
        matches = sorted(filter(keep, rows), key=keys[f.sort], reverse=f.descending)
        offset = min(max(f.offset, 0), max(0, (len(matches) - 1) // PAGE_SIZE * PAGE_SIZE))
        if focus:
            position = next((i for i, t in enumerate(matches) if t.key == focus), None)
            if position is not None:
                offset = position // PAGE_SIZE * PAGE_SIZE
        return Results(matches[offset : offset + PAGE_SIZE], len(matches), len(rows), offset)
