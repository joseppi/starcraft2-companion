"""SQLite cache and saved references, separate from the practice library and its IDs."""

import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from dataclasses import dataclass

from pydantic import TypeAdapter

from ..migrations import migrate
from ..replay_store import PAGE_SIZE, patch_key
from .engagements.evidence import DRONE_WINDOW
from .engagements.presentation import PRACTICE_FILTERS
from .estimates import from_history, needs_estimate, wave_card
from .openings import LOCAL, Card, Recording, Step, search_terms

TIMINGS = TypeAdapter(tuple[Step, ...])
LISTED = (
    "coalesce(json_extract(card,'$.engagement.role'),'') != 'Interrupted'"
    " AND coalesce(json_extract(card,'$.frames'),1) > 0"
    " AND (json_type(card,'$.engagement.investment.home_fight') IS NOT 'object'"
    " OR opening_listed(card))"
)
SORTS = {
    "Date": "played",
    "Tag": "tag_rank(opening_style(card))",
    "Patch": "patch_key(json_extract(card, '$.version'))",
    "Duration": "coalesce(json_extract(card, '$.frames'),json_extract(card, '$.end'))",
    "Player": "json_extract(card, '$.player') COLLATE NOCASE",
    "Map": "json_extract(card, '$.map_name') COLLATE NOCASE",
    "Matchup": "json_extract(card, '$.matchup')",
    "Build name": "json_extract(card, '$.name') COLLATE NOCASE",
}


def search_text(card, steps):
    """The indexed card is followed by the names of all recorded steps."""
    return " ".join((card.search, *dict.fromkeys(step.name.casefold() for step in steps)))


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


def saved_estimates(db, selected=None, *, waves=False):
    """Keep edits and the original production snapshot when upgrading older saves."""
    for key, raw, steps, history in db.execute(
        """SELECT id,card,steps,history FROM saved JOIN opening_evidence USING(id)
           WHERE ? IS NULL OR id=?""",
        (selected, selected),
    ):
        try:
            card = Card.model_validate_json(raw)
            if not needs_estimate(card, waves=waves):
                continue
            updated = from_history(
                card,
                TIMINGS.validate_json(steps),
                json.loads(zlib.decompress(history)),
                waves=waves,
            )
        except (ValueError, KeyError, TypeError, zlib.error):
            # Missing or corrupt optional history must not block a Library upgrade.
            continue
        if card.id == key and updated is not card:
            db.execute("UPDATE saved SET card=? WHERE id=?", (updated.model_dump_json(), key))
            db.execute(
                """UPDATE sides SET card=json_set(card,'$.estimate',json(?))
                   WHERE id=? AND (json_extract(card,'$.estimate') IS NULL OR ?)""",
                (updated.estimate.model_dump_json(), key, waves),
            )


def defensive_estimates(db):
    """Revision 4 only adds rules for openings with no previous estimate."""
    # Keep both sides of a game together. The next scan still checks file stamps
    # and sources, but can skip decoding pairs that already qualified in v3.
    db.execute("""UPDATE games SET revision=4
        WHERE revision=3 AND reason='' AND origin IN (
            SELECT origin FROM sides WHERE json_valid(card) GROUP BY origin
            HAVING count(*)=2 AND count(json_extract(card,'$.estimate.frame'))=2
        )""")
    saved_estimates(db)


def wave_estimates(db):
    """Keep complete v4 pairs cached unless one side can have a new Zerg wave."""
    keep = {
        origin
        for (origin,) in db.execute(
            """SELECT origin FROM games JOIN sides USING(origin)
               WHERE revision=4 AND reason='' GROUP BY origin HAVING count(*)=2"""
        )
    }
    for origin, raw in db.execute("SELECT origin,card FROM sides WHERE race='Zerg'"):
        try:
            if not wave_card(Card.model_validate_json(raw)):
                continue
        except ValueError:
            pass  # Leave a damaged derived pair for the next scan to rebuild.
        keep.discard(origin)
    db.executemany("UPDATE games SET revision=5 WHERE origin=?", ((key,) for key in keep))
    saved_estimates(db, waves=True)


def order_evidence(db):
    """Recheck older estimates on the scan worker, keeping saved steps and edits."""
    db.execute("DELETE FROM inputs")
    # Older saves kept the text without recording whether it was edited. Compare
    # against the original indexed name before a rescan can replace that name.
    db.execute("""UPDATE saved SET card=json_set(card,'$.renamed',json('true'))
        WHERE json_valid(card) AND json_type(card,'$.renamed') IS NULL
          AND EXISTS (SELECT 1 FROM sides WHERE sides.id=saved.id AND json_valid(sides.card)
              AND json_extract(sides.card,'$.name') != json_extract(saved.card,'$.name'))""")
    db.execute("""CREATE TABLE IF NOT EXISTS pending_saved_orders(
        id TEXT PRIMARY KEY REFERENCES saved ON DELETE CASCADE)""")
    db.execute("INSERT OR IGNORE INTO pending_saved_orders SELECT id FROM saved")
    # Only pairs already serialized with an explicit order result (including
    # an unavailable result) can be reused after a previous schema upgrade.
    db.execute("""UPDATE games SET revision=6
        WHERE revision=5 AND reason='' AND origin IN (
            SELECT origin FROM sides WHERE json_valid(card) GROUP BY origin
            HAVING count(*)=2 AND count(json_type(card,'$.engagement'))=2
        )""")


def investment_evidence(db):
    """Revisit orders in the background. Keep existing rows available while scanning."""
    db.execute("DELETE FROM inputs")
    db.execute("""INSERT OR IGNORE INTO pending_saved_orders SELECT id FROM saved
        WHERE json_valid(card) AND json_type(card,'$.engagement')='object'
        AND json_extract(card,'$.engagement.investment') IS NULL""")
    # No new command extraction is needed if neither side has an order or
    # both summaries already carry the additional tracker observations.
    db.execute("""UPDATE games SET revision=7 WHERE revision=6 AND reason=''
        AND origin IN (SELECT origin FROM sides WHERE json_valid(card) GROUP BY origin
        HAVING count(*)=2 AND sum(CASE
            WHEN json_type(card,'$.engagement')='null'
              OR json_type(card,'$.engagement.investment')='object'
            THEN 1 ELSE 0 END)=2)""")


def counterattack_evidence(db):
    """Revisit v7 pairs needing raid or Drone history."""
    db.execute("DELETE FROM inputs")
    db.execute(
        """INSERT OR IGNORE INTO pending_saved_orders SELECT id FROM saved
        WHERE json_valid(card) AND (
            (json_type(card,'$.engagement.investment.home_fight') IS NULL
                AND (json_extract(card,'$.engagement.investment.workers_lost_before') >= 4
                     OR json_extract(card,'$.engagement.investment.following_workers') = 0))
            OR (race='Zerg' AND json_extract(card,'$.engagement.order.frame') <= ?
                AND json_type(card,'$.engagement.investment.drone_pause') IS NULL))""",
        (DRONE_WINDOW,),
    )
    keep = {}
    for origin, raw in db.execute(
        """SELECT origin, card FROM sides JOIN games USING(origin)
           WHERE revision=7 AND reason=''"""
    ):
        try:
            card = Card.model_validate_json(raw)
        except ValueError:
            continue
        v = card.engagement and card.engagement.investment
        if card.engagement and not v:
            continue
        # A raid can precede the last minute when worker production stops
        # well before the order. Revisit these cuts even with no recent losses.
        if (
            v
            and "home_fight" not in v.model_fields_set
            and (v.workers_lost_before >= 4 or not v.following_workers)
        ):
            continue
        if (
            v
            and card.race == "Zerg"
            and card.engagement.order.frame <= DRONE_WINDOW
            and "drone_pause" not in v.model_fields_set
        ):
            continue
        keep[origin] = keep.get(origin, 0) + 1
    db.executemany(
        "UPDATE games SET revision=8 WHERE origin=?",
        ((origin,) for origin, count in keep.items() if count == 2),
    )


def opening_context(db):
    """Rebuild local strategy terms and recheck possible split drops and final fights."""
    db.execute("DELETE FROM inputs")
    keep = {}
    refresh = []
    for origin, raw, search, revision in db.execute(
        """SELECT origin, card, search, revision FROM sides JOIN games USING(origin)
           WHERE revision<=8 AND reason=''"""
    ):
        try:
            card = Card.model_validate_json(raw)
        except ValueError:
            continue
        if revision == 8 and not card.needs_order_check:
            keep[origin] = keep.get(origin, 0) + 1
        # The old search includes the inferred badge. Rebuild changed rows
        # before a background scan, even if the source is currently missing.
        if card.race != "Terran" and search.startswith(card.search):
            continue
        row = db.execute("SELECT steps FROM timings WHERE id=?", (card.id,)).fetchone()
        try:
            steps = TIMINGS.validate_json(row[0]) if row else ()
        except ValueError:
            steps = ()
        updated = card.with_terran_production(steps)
        if updated is not card or not search.startswith(updated.search):
            refresh.append((updated.model_dump_json(), search_text(updated, steps), updated.id))
    db.executemany("UPDATE sides SET card=?, search=? WHERE id=?", refresh)
    db.executemany(
        "UPDATE games SET revision=9 WHERE origin=?",
        ((origin,) for origin, count in keep.items() if count == 2),
    )
    for key, raw, data in db.execute("SELECT id,card,steps FROM saved").fetchall():
        try:
            card = Card.model_validate_json(raw)
            if card.needs_order_check:
                db.execute("INSERT OR IGNORE INTO pending_saved_orders VALUES(?)", (key,))
            if card.race == "Terran":
                updated = card.with_terran_production(TIMINGS.validate_json(data))
                if updated is not card:
                    db.execute(
                        "UPDATE saved SET card=? WHERE id=?", (updated.model_dump_json(), key)
                    )
        except ValueError:
            continue


def research_evidence(db):
    """Keep saved steps and user edits while the reader checks original orders."""
    db.execute("DELETE FROM inputs")
    db.execute("""INSERT OR IGNORE INTO pending_saved_orders SELECT id FROM saved
        WHERE json_valid(card) AND json_type(card,'$.research') IS NOT 'array'""")
    db.execute("""UPDATE games SET revision=10 WHERE revision=9 AND reason=''
        AND origin IN (SELECT origin FROM sides WHERE json_valid(card) GROUP BY origin
        HAVING count(*)=2 AND sum(json_type(card,'$.research')='array')=2)""")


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
        steps = (
            schema,
            library_evidence,
            saved_estimates,
            defensive_estimates,
            wave_estimates,
            order_evidence,
            investment_evidence,
            counterattack_evidence,
            opening_context,
            research_evidence,
        )
        migrate(self.path, steps, home / "backups")
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.create_function(
                "opening_listed",
                1,
                lambda raw: not Card.model_validate_json(raw).replay_only,
                deterministic=True,
            )
            yield db

    def indexed(self, revision):
        with self.connect() as db:
            files = {r[0] for r in db.execute("SELECT stamp FROM inputs")}
            games = dict(
                db.execute(
                    "SELECT origin,event FROM games WHERE revision=? AND reason!='Practice game'",
                    (revision,),
                )
            )
        return files, games

    def outdated_sources(self, revision):
        with self.connect() as db:
            return db.execute(
                """SELECT DISTINCT g.origin,g.event FROM games g JOIN replay_sources r USING(origin)
                   WHERE g.reason='' AND g.revision<? AND r.pack=''""",
                (revision,),
            ).fetchall()

    def unchecked_local_sources(self):
        """Only revisit cached loose games from before the participant check."""
        with self.connect() as db:
            return db.execute(
                """SELECT DISTINCT s.origin, r.path FROM sides s
                   LEFT JOIN replay_sources r USING(origin)
                   WHERE s.event=? AND json_type(s.card,'$.practice_match') IS NULL""",
                (LOCAL,),
            ).fetchall()

    def exclude_practice(self, origin):
        """Retire an old derived pair. Leave user snapshots and original files intact."""
        with self.connect() as db:
            db.execute("UPDATE games SET reason='Practice game' WHERE origin=?", (origin,))
            db.execute("DELETE FROM sides WHERE origin=?", (origin,))
            db.execute("DELETE FROM replay_sources WHERE origin=?", (origin,))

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
                if any(r.card.practice_match for r in pair):
                    raise ValueError("Practice games belong only in practice history.")
                db.execute(
                    "INSERT OR REPLACE INTO games VALUES(?,?,?,?)",
                    (origin, event, reason, revision),
                )
                for recording in pair:
                    card = recording.card
                    if origin != card.origin or event != card.event:
                        raise ValueError("Replay identity changed while indexing.")
                    search = search_text(card, recording.steps)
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
                    self._update_saved_order(db, card)
                    if card.estimate:
                        # A verified rescan can supply missing survivor history and attack
                        # selections. Only replace a previous estimate for a Zerg wave.
                        db.execute(
                            """UPDATE saved SET card=json_set(card,'$.estimate',json(?))
                               WHERE id=? AND (json_extract(card,'$.estimate') IS NULL OR ?)""",
                            (card.estimate.model_dump_json(), card.id, wave_card(card)),
                        )
            db.executemany("INSERT OR REPLACE INTO replay_sources VALUES(?,?,?,?)", sources)
            if stamp:
                db.execute("INSERT OR IGNORE INTO inputs VALUES(?)", (stamp,))
            db.executemany("INSERT OR IGNORE INTO inputs VALUES(?)", ((s,) for s in completed))

    @staticmethod
    def _update_saved_order(db, card):
        changes = {}
        if card.engagement:
            changes["$.engagement"] = card.engagement.model_dump_json()
        if card.research is not None:
            changes["$.research"] = json.dumps([order.model_dump() for order in card.research])
        for path, data in changes.items():
            db.execute(
                """UPDATE saved SET card=json_set(card,?,json(?),'$.frames',?)
                   WHERE id=? AND race=? AND coalesce(json_extract(card,'$.frames'),?)=?
                   AND json_extract(card,'$.matchup')=? AND json_extract(card,'$.team')=?""",
                (
                    path,
                    data,
                    card.frames,
                    card.id,
                    card.race,
                    card.frames,
                    card.frames,
                    card.matchup,
                    card.team,
                ),
            )
        db.execute("DELETE FROM pending_saved_orders WHERE id=?", (card.id,))

    def pending_saved(self):
        with self.connect() as db:
            return [
                Card.model_validate_json(raw)
                for (raw,) in db.execute(
                    "SELECT card FROM saved JOIN pending_saved_orders USING(id)"
                )
            ]

    def refresh_saved(self, cards):
        with self.connect() as db:
            for card in cards:
                self._update_saved_order(db, card)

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
            return dict(
                db.execute(f"SELECT race, count(*) FROM sides WHERE {LISTED} GROUP BY race")
            )

    def events(self, race):
        with self.connect() as db:
            return dict(
                db.execute(
                    f"SELECT event, count(*) FROM sides WHERE race=? AND {LISTED} GROUP BY event",
                    (race,),
                )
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
        include_defenses=False,
    ):
        column = SORTS[sort]
        if descending is None:
            descending = sort in ("Date", "Patch")
        order = column + (" DESC" if descending else " ASC") + " NULLS LAST, played DESC, id"
        where = f" WHERE race=? AND {LISTED}"
        args = [race]
        if event:
            where += " AND event=?"
            args.append(event)
        with self.connect() as db:
            if sort == "Patch":
                db.create_function("patch_key", 1, patch_key, deterministic=True)
            if tag or sort == "Tag":
                db.create_function(
                    "opening_style",
                    1,
                    lambda raw: Card.model_validate_json(raw).badge,
                    deterministic=True,
                )
            if sort == "Tag":
                db.create_function(
                    "tag_rank",
                    1,
                    {t: i for i, t in enumerate(PRACTICE_FILTERS)}.get,
                    deterministic=True,
                )
            db.execute("BEGIN")
            total = db.execute("SELECT COUNT(*) FROM sides" + where, args).fetchone()[0]
            if vod_origins is not None:
                where += " AND origin IN (SELECT value FROM json_each(?))"
                args.append(json.dumps(list(vod_origins)))
            if matchup:
                where += " AND json_extract(card,'$.matchup')=?"
                args.append(matchup)
            if not include_defenses:
                where += " AND coalesce(json_extract(card,'$.engagement.role'),'') != 'Defense'"
            if tag:
                where += " AND opening_style(card)=?"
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
                if card.practice_match:
                    raise ValueError("Practice games cannot be saved as openings.")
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
                # The selected row may still come from a pre-estimate index.
                saved_estimates(db, key)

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
                card = card.model_copy(update={"name": name.strip()[:140], "renamed": True})
            if favorite is not None:
                card = card.model_copy(update={"favorite": bool(favorite)})
            db.execute("UPDATE saved SET card=? WHERE id=?", (card.model_dump_json(), key))

    def remove(self, key):
        with self.connect() as db:
            db.execute("DELETE FROM saved WHERE id=?", (key,))
