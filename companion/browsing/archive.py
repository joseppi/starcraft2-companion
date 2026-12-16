"""Private saved matches. Neither participant's Library membership is implied."""

import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter

from ..imports import MAX_REPLAY
from .extract import read_openings
from .openings import Card, Recording

CARDS = TypeAdapter(tuple[Card, Card])
PAIR = TypeAdapter(tuple[Recording, Recording])


def replay_schema(db):
    # The original and both views commit together. There are deliberately no
    # foreign keys to the disposable index or to the editable practice builds.
    db.execute("""CREATE TABLE IF NOT EXISTS saved_replays(
        origin TEXT PRIMARY KEY NOT NULL, cards BLOB NOT NULL,
        recordings BLOB NOT NULL, snapshot BLOB NOT NULL, original BLOB NOT NULL)""")


def checked_original(data, origin):
    if not isinstance(data, bytes) or not 0 < len(data) <= MAX_REPLAY:
        raise ValueError("Invalid replay or larger than 16 MB.")
    if sha256(data).hexdigest() != origin:
        raise ValueError("Replay checksum mismatch. Locate the original .SC2Replay.")
    return data


def check_cards(cards, origin):
    a, b = cards
    if (
        a.origin != origin
        or b.origin != origin
        or a.pid == b.pid
        or a.team == b.team
        or a.matchup != b.matchup[::-1]
        or a.event != b.event
    ):
        raise ValueError("The two openings must belong to opposite players in this replay.")
    return cards


def check_snapshot(snapshot, cards):
    if (
        not isinstance(snapshot, dict)
        or type(snapshot.get("version")) is not int
        or snapshot["version"] < 1
        or not isinstance(snapshot.get("timelines"), (list, tuple))
        or len(snapshot["timelines"]) != 2
    ):
        raise ValueError("A full replay with both player timelines is required.")
    from ..replay_timeline import PlayerTimeline

    for timeline, card in zip(snapshot["timelines"], cards):
        track = PlayerTimeline.from_dict(timeline)
        if track.id != card.id or track.end != card.frames:
            raise ValueError("Timeline does not match the selected player or game duration.")
    return snapshot


class ReplayArchive:
    """Open short-lived connections on the caller's thread, after Service migrates the DB."""

    def __init__(self, path):
        self.uri = Path(path).resolve().as_uri() + "?mode=rw"

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as db, db:
            yield db

    def cards(self) -> list[tuple[Card, Card]]:
        with self.connect() as db:
            return [
                check_cards(CARDS.validate_json(data), origin)
                for origin, data in db.execute(
                    "SELECT origin,cards FROM saved_replays ORDER BY rowid DESC"
                )
            ]

    def contains(self, origin) -> bool:
        with self.connect() as db:
            return (
                db.execute("SELECT 1 FROM saved_replays WHERE origin=?", (origin,)).fetchone()
                is not None
            )

    def load(self, origin) -> tuple[Recording, Recording]:
        with self.connect() as db:
            row = db.execute(
                "SELECT recordings FROM saved_replays WHERE origin=?", (origin,)
            ).fetchone()
        if not row:
            raise ValueError("This replay is no longer saved.")
        pair = PAIR.validate_json(row[0])
        check_cards((pair[0].card, pair[1].card), origin)
        return pair

    def snapshot(self, origin) -> dict:
        with self.connect() as db:
            row = db.execute(
                "SELECT cards,snapshot FROM saved_replays WHERE origin=?", (origin,)
            ).fetchone()
        if not row:
            raise ValueError("This replay is no longer saved.")
        cards = check_cards(CARDS.validate_json(row[0]), origin)
        try:
            snapshot = json.loads(zlib.decompress(row[1]))
        except (zlib.error, ValueError, TypeError) as exc:
            raise ValueError("Unreadable saved timeline. Rebuild from the saved replay.") from exc
        return check_snapshot(snapshot, cards)

    def original(self, origin) -> bytes | None:
        with self.connect() as db:
            row = db.execute(
                "SELECT original FROM saved_replays WHERE origin=?", (origin,)
            ).fetchone()
        return checked_original(row[0], origin) if row else None

    def save(self, pair, raw, snapshot):
        """Recheck the original's two starting economies before reserving a write lock."""
        pair = PAIR.validate_python(pair)
        origin = pair[0].card.origin
        cards = check_cards((pair[0].card, pair[1].card), origin)
        checked_original(raw, origin)
        observed = read_openings(raw, origin, cards[0].event)
        actual = {r.card.pid: r.card for r in observed}
        for card in cards:
            source = actual.get(card.pid)
            if (
                not source
                or source.team != card.team
                or source.matchup != card.matchup
                or source.frames != card.frames
                or source.map_name != card.map_name
            ):
                raise ValueError("The selected openings do not match the original replay.")
        check_snapshot(snapshot, cards)
        # Repeated counts across successive frames compress well. Keep the
        # original MPQ unchanged and load neither blob for the sidebar.
        history = zlib.compress(
            json.dumps(snapshot, allow_nan=False, separators=(",", ":")).encode()
        )
        records = PAIR.dump_json(pair, exclude_none=True, exclude_defaults=True)
        with self.connect() as db:
            db.execute(
                """INSERT INTO saved_replays(origin,cards,recordings,snapshot,original)
                   VALUES(?,?,?,?,?) ON CONFLICT(origin) DO NOTHING""",
                (origin, CARDS.dump_json(cards), records, history, raw),
            )
            row = db.execute(
                "SELECT original FROM saved_replays WHERE origin=?", (origin,)
            ).fetchone()
            checked_original(row[0] if row else None, origin)

    def remove(self, origin):
        with self.connect() as db:
            db.execute("DELETE FROM saved_replays WHERE origin=?", (origin,))
