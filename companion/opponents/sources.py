"""Resolve available tournament games and local files without touching the Library."""

import json
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from functools import cache
from math import ceil
from pathlib import Path
from zipfile import BadZipFile

from companion import discovery
from companion.imports import MAX_REPLAY, decode_replay, require_opening_source
from companion.map_depot import DIGEST, MAX_MAP

from . import starts
from .compiler import EmptyOpening, compile_player, require_support
from .tickets import (
    UNIT_LABELS,
    MapUnavailable,
    atomic,
    bounded,
    checked,
    digest,
    identity,
    save,
    validate,
)
from .tracker import FPS, participants, products


@dataclass(frozen=True)
class Source:
    event: str
    origin: str
    matchup: str
    player: str
    opponent: str
    arena: str
    available: bool

    @property
    def title(self):
        return f"{self.player} vs {self.opponent}  ·  {self.matchup}  ·  {self.arena}"

    @property
    def tournament(self):
        entry = discovery.EVENTS.get(self.event)
        return entry.name if entry else "Discover"


def paths(catalog, event, origin):
    """Only public manifest files can serve a Discover game."""
    if details := discovery.EVENTS.get(event):
        for checksum in details.files.values():
            if not details.archive and checksum != origin:
                continue
            for root in (catalog.home / "discover", catalog.library):
                file = root / "files" / checksum
                if file.is_file():
                    yield file, details.archive


def profile_rows(folder):
    # Opening Play shouldn't create or migrate a Discover database.
    path = folder / "discover" / "catalog.sqlite"
    if not path.is_file():
        return
    try:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)
        ) as db:
            yield from db.execute(
                "SELECT event,origin,matchup,player,opponent,map_name FROM openings "
                "ORDER BY played DESC LIMIT 20000"
            )
    except sqlite3.Error:
        return


def sources(catalog):
    """Include a local, privately indexed tournament collection if installed."""

    # Hundreds of games can share one pack. Check its presence once per
    # refresh. Opening a side still verifies the actual replay bytes.
    @cache
    def available(event, origin):
        return next(paths(catalog, event, origin), None) is not None

    known = {}
    path = catalog.library / "sources.json"
    try:
        extra = json.loads(bounded(path, 8 * 1024 * 1024))
        if not isinstance(extra, list):
            extra = []
    except (OSError, ValueError):
        extra = []
    for row in (*profile_rows(catalog.home), *extra):
        if (
            not isinstance(row, (tuple, list))
            or len(row) != 6
            or not all(isinstance(s, str) and len(s) <= 200 for s in row)
        ):
            continue
        event, origin, *_ = row
        if not DIGEST.fullmatch(origin):
            continue
        details = discovery.EVENTS.get(event)
        found = available(event, None if details and details.archive else origin)
        if origin not in known or (found and not known[origin].available):
            known[origin] = Source(*row, found)
    return sorted(known.values(), key=lambda s: not s.available)


@dataclass(frozen=True)
class Replay:
    game: object
    digest: str
    players: tuple[tuple[int, str, str], ...]
    maximum: int
    army: tuple[tuple[int, int, str], ...] = ()

    @property
    def arena(self):
        return self.game.map_name

    def army_at(self, pid, seconds):
        """Only actual products from this side. Round forward to the first usable cutoff."""
        tally = Counter()
        upcoming = None
        for at, player, kind in self.army:
            if player != pid:
                continue
            name = UNIT_LABELS.get(kind, kind.title())
            if at <= seconds:
                tally[name] += 1
            elif name not in tally:
                upcoming = (name, at)
                break
        return tuple(tally.items()), upcoming


def inspect(data):
    game = decode_replay(data)
    players = participants(game)
    require_opening_source(game)
    # Studying a replay or using its human overlay does not run a controller.
    # Check bot support only when preparing the selected opponent.
    if not DIGEST.fullmatch(game.map_hash or ""):
        raise ValueError("The exact replay map could not be identified.")
    maximum = min(450, int(game.frames / FPS))
    if maximum < 1:
        raise ValueError("No opening in this replay.")
    army = tuple(
        (ceil((at - 0.5) / FPS), pid, kind)
        for at, pid, kind, _ in products(game, round(maximum * FPS))
    )
    return Replay(
        game,
        digest(data),
        tuple((p.pid, p.name, p.play_race) for p in players.values()),
        maximum,
        army,
    )


class ReplayUnavailable(ValueError):
    """The original bytes could not be located or verified."""


def open_replay(catalog, source):
    if isinstance(source, Path):
        try:
            data = bounded(source, MAX_REPLAY)
        except FileNotFoundError as exc:
            raise ReplayUnavailable(
                "The replay moved or was removed. Select the file again."
            ) from exc
        except OSError as exc:
            raise ReplayUnavailable(
                "Cannot read the replay. Check file access and try again."
            ) from exc
        return inspect(data)
    for path, archive in paths(catalog, source.event, source.origin):
        try:
            data = discovery.verified_replay(path, archive, source.origin)
        except (OSError, BadZipFile):
            continue
        if data and digest(data) == source.origin:
            return inspect(data)
    raise ReplayUnavailable(
        "Original game unavailable. Get its tournament pack in Discover or open the .SC2Replay file."
    )


class ShorterOpening(ValueError):
    """The selected duration failed. A shorter one passed the compiler's checks."""

    def __init__(self, reason, seconds):
        super().__init__(reason)
        self.seconds = seconds


def shorter_cutoff(loaded, pid, seconds, data):
    """Find a usable earlier cutoff without saving a partial ticket.

    Unsupported late actions usually remain in longer prefixes. Even for
    exceptions like incomplete landing evidence, only suggest a checked result.
    """
    lo, hi = 1, seconds - 1
    suggested = None
    while lo <= hi:
        mid = (lo + hi) // 2
        try:
            plan = compile_player(loaded.game, loaded.digest, pid, mid, data)
            validate(plan)
        except EmptyOpening:
            lo = mid + 1
        except ValueError:
            hi = mid - 1
        else:
            suggested = mid
            lo = mid + 1
    return suggested


def prepare(catalog, loaded, pid, seconds, map_file=None):
    """Compile on a worker thread. Never use an imported verification claim."""
    if pid not in {p[0] for p in loaded.players} or not 1 <= seconds <= loaded.maximum:
        raise ValueError("Choose a player and a time in this opening.")
    require_support(loaded.game, loaded.digest)
    arena = loaded.game.map_hash
    if map_file:
        try:
            data = bounded(map_file, MAX_MAP)
        except (OSError, ValueError) as exc:
            raise MapUnavailable(
                "Cannot read this map. Select the original map file again."
            ) from exc
        if digest(data) != arena:
            raise MapUnavailable("That file isn't the map edition in this replay.")
        path = catalog.cache / "maps" / f"{arena}.s2ma"
        if not checked(path, arena, MAX_MAP):
            atomic(path, data)
    else:
        data = catalog.map_data(arena)
    key = identity(loaded.digest, pid, arena, round(FPS * seconds))

    def prepared(ticket):
        # Only accepted imports can create start records. A suggestion for a
        # shorter opening must leave the profile untouched.
        try:
            starts.remember(catalog.cache, loaded.game, loaded.digest)
        except OSError:
            pass  # A read-only profile can still use the Accurate ticket.
        return ticket

    for root in (catalog.library, catalog.cache):
        try:
            ticket, _ = catalog.read(root, key)
            if ticket.status != "Custom":
                return prepared(ticket)
        except (OSError, KeyError, ValueError, TypeError):
            continue
    try:
        plan = compile_player(loaded.game, loaded.digest, pid, seconds, data)
        # A late step can also fail the ticket's placement or movement checks.
        # Saving validates the full plan before it can create a ticket.
        saved = save(catalog.cache, plan, data)
    except EmptyOpening:
        raise
    except ValueError as exc:
        if earlier := shorter_cutoff(loaded, pid, seconds, data):
            raise ShorterOpening(str(exc), earlier) from exc
        raise
    if saved != key:
        raise ValueError("Opening time didn't match the selected duration.")
    return prepared(catalog.read(catalog.cache, key)[0])
