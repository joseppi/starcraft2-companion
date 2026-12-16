"""SQLite cache and saved references, separate from the practice library and its IDs."""

import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from dataclasses import dataclass

from pydantic import TypeAdapter

from ..migrations import migrate
from ..planning.catalog import TAGS
from ..replay_store import PAGE_SIZE, patch_key
from .openings import Card, Recording, Step, search_terms

TIMINGS = TypeAdapter(tuple[Step, ...])
SORTS = {
    "Date": "played",
    "Tag": "tag_rank(json_extract(card, '$.tag'))",
    "Patch": "patch_key(json_extract(card, '$.version'))",
    "Duration": "coalesce(json_extract(card, '$.frames'),json_extract(card, '$.end'))",
    "Player": "json_extract(card, '$.player') COLLATE NOCASE",
    "Map": "json_extract(card, '$.map_name') COLLATE NOCASE",
    "Matchup": "json_extract(card, '$.matchup')",
    "Build name": "json_extract(card, '$.name') COLLATE NOCASE",
}


def schema(db):
    db.execute("CREATE TABLE inputs(stamp TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE games(origin TEXT PRIMARY KEY, event TEXT, reason TEXT, revision INTEGER)"
    )
    db.execute("""CREATE TABLE sides(
        id TEXT PRIMARY KEY, origin TEXT REFERENCES games ON DELETE CASCADE,
        race TEXT NOT NULL, event TEXT NOT NULL, played TEXT NOT NULL,
        card TEXT NOT NULL, search TEXT NOT NULL)""")
    db.execute("CREATE INDEX by_race ON sides(race, played DESC, id)")
    db.execute("""CREATE TABLE timings(
        id TEXT PRIMARY KEY REFERENCES sides ON DELETE CASCADE, steps BLOB NOT NULL)""")
    # Take a snapshot at save time. Reindexing or losing the source cannot
    # undo a rename, change a favorite, or delete a saved timeline.
    db.execute("""CREATE TABLE saved(
        id TEXT PRIMARY KEY, race TEXT NOT NULL, card TEXT NOT NULL, steps BLOB NOT NULL)""")


def library_evidence(db):
    """Revisit locations once, retaining the indexed pairs and all saved edits."""
    db.execute("""CREATE TABLE replay_sources(
        origin TEXT NOT NULL, path TEXT NOT NULL, pack TEXT NOT NULL,
        slot INTEGER NOT NULL, PRIMARY KEY(origin,path))""")
    db.execute("DELETE FROM inputs")
    db.execute("""CREATE TABLE opening_evidence(
        id TEXT PRIMARY KEY REFERENCES saved ON DELETE CASCADE,
        history BLOB NOT NULL)""")


@dataclass(frozen=True)
class Page:
    rows: list[Card]
    matches: int
    total: int
    offset: int = 0


class BrowseStore:
    def __init__(self, home):
        folder = home / "discover"
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "races.sqlite"
        migrate(self.path, (schema, library_evidence), home / "backups")
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def indexed(self, revision):
        with self.connect() as db:
            files = {r[0] for r in db.execute("SELECT stamp FROM inputs")}
            games = dict(db.execute("SELECT origin,event FROM games WHERE revision=?", (revision,)))
        return files, games

    def publish(self, records, revision, stamp=None, *, sources=(), completed=()):
        """One short transaction, outside file I/O and decoding. Never expose half a mirror."""
        with self.connect() as db:
            for origin, event, reason, pair in records:
                if reason and pair:
                    raise ValueError("An excluded game cannot have openings.")
                if not reason and (len(pair) != 2 or len({r.card.pid for r in pair}) != 2):
                    raise ValueError("Both replay participants are required.")
                if not reason and pair[0].card.matchup[::-1] != pair[1].card.matchup:
                    raise ValueError("Inconsistent matchups for this replay.")
                if not reason and pair[0].card.team == pair[1].card.team:
                    raise ValueError("Both players must be opponents.")
                db.execute(
                    "INSERT OR REPLACE INTO games VALUES(?,?,?,?)",
                    (origin, event, reason, revision),
                )
                for recording in pair:
                    card = recording.card
                    if origin != card.origin or event != card.event:
                        raise ValueError("Replay identity changed while indexing.")
                    terms = dict.fromkeys(s.name.casefold() for s in recording.steps)
                    search = " ".join((card.search, *terms))
                    db.execute(
                        "INSERT INTO sides VALUES(?,?,?,?,?,?,?)",
                        (
                            card.id,
                            origin,
                            card.race,
                            event,
                            card.played,
                            card.model_dump_json(),
                            search,
                        ),
                    )
                    db.execute(
                        "INSERT INTO timings VALUES(?,?)",
                        (
                            card.id,
                            TIMINGS.dump_json(
                                recording.steps, exclude_none=True, exclude_defaults=True
                            ),
                        ),
                    )
            db.executemany("INSERT OR REPLACE INTO replay_sources VALUES(?,?,?,?)", sources)
            if stamp:
                db.execute("INSERT OR IGNORE INTO inputs VALUES(?)", (stamp,))
            db.executemany("INSERT OR IGNORE INTO inputs VALUES(?)", ((s,) for s in completed))

    def verified_origins(self):
        """Only complete games can qualify independently stored practice recordings."""
        with self.connect() as db:
            return {
                row[0]
                for row in db.execute(
                    """SELECT origin FROM sides JOIN games USING(origin)
                   WHERE reason='' GROUP BY origin HAVING count(*)=2"""
                )
            }

    def counts(self):
        with self.connect() as db:
            return dict(db.execute("SELECT race, count(*) FROM sides GROUP BY race"))

    def events(self, race):
        with self.connect() as db:
            return dict(
                db.execute("SELECT event, count(*) FROM sides WHERE race=? GROUP BY event", (race,))
            )

    def page(
        self,
        race,
        event=None,
        query="",
        matchup="",
        tag="",
        offset=0,
        *,
        sort="Date",
        descending=None,
        vod_origins=None,
        focus=None,
        counts_only=False,
    ):
        column = SORTS[sort]
        if descending is None:
            descending = sort in ("Date", "Patch")
        order = column + (" DESC" if descending else " ASC") + " NULLS LAST, played DESC, id"
        where = " WHERE race=?"
        args = [race]
        if event:
            where += " AND event=?"
            args.append(event)
        with self.connect() as db:
            if sort == "Patch":
                db.create_function("patch_key", 1, patch_key, deterministic=True)
            if sort == "Tag":
                db.create_function(
                    "tag_rank", 1, {t: i for i, t in enumerate(TAGS)}.get, deterministic=True
                )
            db.execute("BEGIN")
            total = db.execute("SELECT COUNT(*) FROM sides" + where, args).fetchone()[0]
            if vod_origins is not None:
                where += " AND origin IN (SELECT value FROM json_each(?))"
                args.append(json.dumps(list(vod_origins)))
            if matchup:
                where += " AND json_extract(card,'$.matchup')=?"
                args.append(matchup)
            if tag:
                where += " AND json_extract(card,'$.tag')=?"
                args.append(tag)
            terms = search_terms(query)
            if len(terms) > 64:
                where += " AND NOT EXISTS (SELECT 1 FROM json_each(?) WHERE instr(search,value)=0)"
                args.append(json.dumps(terms))
            else:
                where += " AND instr(search,?)>0" * len(terms)
                args.extend(terms)
            matches = db.execute("SELECT COUNT(*) FROM sides" + where, args).fetchone()[0]
            if counts_only:
                return Page([], matches, total, offset)
            if focus and matches > PAGE_SIZE:
                # The worker may have inserted newer games ahead of the selected
                # card. Only recompute its page on restore or index completion.
                hit = db.execute(
                    "SELECT pos FROM (SELECT id, row_number() OVER (ORDER BY "
                    + order
                    + ") - 1 AS pos FROM sides"
                    + where
                    + ") WHERE id=?",
                    (*args, focus),
                ).fetchone()
                if hit:
                    offset = hit[0] // PAGE_SIZE * PAGE_SIZE
            offset = min(max(0, offset), max(0, (matches - 1) // PAGE_SIZE * PAGE_SIZE))
            results = db.execute(
                "SELECT card FROM sides" + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                (*args, PAGE_SIZE, offset),
            )
            return Page(
                [Card.model_validate_json(row[0]) for row in results], matches, total, offset
            )

    def load(self, key, *, saved=False):
        sql = (
            "SELECT card,steps FROM saved WHERE id=?"
            if saved
            else ("SELECT card,steps FROM sides JOIN timings USING(id) WHERE id=?")
        )
        with self.connect() as db:
            row = db.execute(sql, (key,)).fetchone()
        if not row:
            raise ValueError("This opening is no longer available.")
        card = Card.model_validate_json(row[0])
        if card.id != key:
            raise ValueError("The opening does not match the selected player.")
        return Recording(card=card, steps=TIMINGS.validate_json(row[1]))

    def library(self, race):
        # Keep the user's snapshot even if a future verification explicitly
        # rejects the game. It must not be included in that race's results.
        with self.connect() as db:
            return [
                Card.model_validate_json(r[0])
                for r in db.execute(
                    """SELECT saved.card FROM saved
                    LEFT JOIN games ON games.origin=json_extract(saved.card,'$.origin')
                    WHERE saved.race=? AND coalesce(games.reason, '')=''""",
                    (race,),
                )
            ]

    def summaries(self):
        """One small row per side, without steps, sources or full-match data."""
        with self.connect() as db:
            rows = db.execute(
                """SELECT card,search FROM sides JOIN games USING(origin)
                   WHERE coalesce(reason,'')='' ORDER BY origin, json_extract(card,'$.pid')"""
            )
            return [(Card.model_validate_json(card), search) for card, search in rows]

    def pair(self, origin):
        with self.connect() as db:
            rows = db.execute(
                """SELECT card,steps FROM sides JOIN timings USING(id) JOIN games USING(origin)
                   WHERE origin=? AND coalesce(reason,'')='' ORDER BY json_extract(card,'$.pid')""",
                (origin,),
            )
            pair = tuple(
                Recording(card=Card.model_validate_json(card), steps=TIMINGS.validate_json(steps))
                for card, steps in rows
            )
        if len(pair) != 2 or any(r.card.origin != origin for r in pair):
            raise ValueError("The original pair of openings isn't available.")
        return pair

    def evidence(self, key):
        with self.connect() as db:
            row = db.execute("SELECT history FROM opening_evidence WHERE id=?", (key,)).fetchone()
        if row:
            from ..replay_timeline import PlayerTimeline

            try:
                timeline = PlayerTimeline.from_dict(json.loads(zlib.decompress(row[0])))
            except (TypeError, KeyError, IndexError, zlib.error, ValueError) as exc:
                raise ValueError("This saved opening's unit history is unreadable.") from exc
            if timeline.id != key:
                raise ValueError("Unit history belongs to another opening.")
            return timeline

    def save(self, key, *, timeline=None, recording=None):
        """Save exactly one side, preserving any previous rename and favorite."""
        if timeline is not None:
            if timeline.id != key:
                raise ValueError("Unit history belongs to another opening.")
            history = zlib.compress(json.dumps(timeline.to_dict(), separators=(",", ":")).encode())
        with self.connect() as db:
            if recording is not None:
                # The archived original may outlive its independent Discovery index.
                card = recording.card
                if card.id != key:
                    raise ValueError("The player does not match the selected opening.")
                db.execute(
                    "INSERT OR IGNORE INTO saved VALUES(?,?,?,?)",
                    (key, card.race, card.model_dump_json(), TIMINGS.dump_json(recording.steps)),
                )
            db.execute(
                """INSERT OR IGNORE INTO saved
                SELECT id,race,card,steps FROM sides JOIN timings USING(id) WHERE id=?""",
                (key,),
            )
            if not db.execute("SELECT 1 FROM saved WHERE id=?", (key,)).fetchone():
                raise ValueError("This opening is no longer available.")
            if timeline is not None:
                db.execute("INSERT OR REPLACE INTO opening_evidence VALUES(?,?)", (key, history))

    def edit(self, key, *, name=None, favorite=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT card FROM saved WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("This opening has been removed.")
            card = Card.model_validate_json(row[0])
            if name is not None:
                if not name.strip():
                    raise ValueError("Enter a name for the opening.")
                card = card.model_copy(update={"name": name.strip()[:140]})
            if favorite is not None:
                card = card.model_copy(update={"favorite": bool(favorite)})
            db.execute("UPDATE saved SET card=? WHERE id=?", (card.model_dump_json(), key))

    def remove(self, key):
        with self.connect() as db:
            db.execute("DELETE FROM saved WHERE id=?", (key,))
