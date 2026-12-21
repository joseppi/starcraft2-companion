"""Private saved matches. Neither participant's Library membership is implied."""

import json
import sqlite3
import zlib
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter

from ..imports import MAX_REPLAY
from ..replay_timeline import PlayerTimeline
from ..research import completions
from .estimates import from_history, needs_estimate, wave_card
from .extract import decode_openings, read_openings
from .openings import Card, Recording

CARDS = TypeAdapter(tuple[Card, Card])
PAIR = TypeAdapter(tuple[Recording, Recording])


def replay_schema(db):
    # The original and both views commit together. There are deliberately no
    # foreign keys to the disposable index or to the editable practice builds.
    db.execute("""CREATE TABLE IF NOT EXISTS saved_replays(
        origin TEXT PRIMARY KEY NOT NULL, cards BLOB NOT NULL,
        recordings BLOB NOT NULL, snapshot BLOB NOT NULL, original BLOB NOT NULL)""")


def practice_schema(db):
    """Keep attempts independent even if the same original is saved for study."""
    db.execute("""CREATE TABLE IF NOT EXISTS practice_history(
        origin TEXT PRIMARY KEY NOT NULL, cards BLOB NOT NULL,
        recordings BLOB NOT NULL, snapshot BLOB NOT NULL, original BLOB NOT NULL)""")


def archived_waves(db):
    """Recheck only affected Zerg archives, keeping the original replay intact."""
    archived_estimates(db, waves=True)


def archive_order_queue(db):
    """Queue legacy originals for the reader worker instead of decoding at startup."""
    db.execute("""CREATE TABLE IF NOT EXISTS pending_orders(
        source TEXT, origin TEXT, PRIMARY KEY(source,origin))""")
    for table in ("saved_replays", "practice_history"):
        db.execute(f"INSERT OR IGNORE INTO pending_orders SELECT ?,origin FROM {table}", (table,))


def verified_recordings(pair, raw, *, practice):
    """Bind derived evidence by verified participant, independent of display order."""
    cards = check_cards(tuple(r.card for r in pair), pair[0].card.origin)
    if cards[0].practice_match != practice:
        raise ValueError("Keep practice games in Practice history and study games in Replays.")
    origin = cards[0].origin
    game, observed = decode_openings(checked_original(raw, origin), origin, cards[0].event)
    actual = {r.card.pid: r.card for r in observed}
    updated = []
    for recording in pair:
        card = recording.card
        source = actual.get(card.pid)
        if (
            not source
            or source.origin != origin
            or source.team != card.team
            or source.matchup != card.matchup
            or source.frames != card.frames
            or source.map_name != card.map_name
            or (source.practice_match and not practice)
        ):
            raise ValueError("The selected openings do not match the original replay.")
        values = {"engagement": source.engagement, "research": source.research}
        if (not card.estimate or wave_card(card)) and source.estimate:
            values["estimate"] = source.estimate
        updated.append(recording.model_copy(update={"card": card.model_copy(update=values)}))
    return tuple(updated), game


def _recorded_waves(db, origin, pair):
    # Saved replays retain the original. Prefer its actual selection and death
    # events over reconstructed counts when upgrading an existing benchmark.
    (raw,) = db.execute("SELECT original FROM saved_replays WHERE origin=?", (origin,)).fetchone()
    try:
        observed = read_openings(checked_original(raw, origin), origin, pair[0].card.event)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError):
        return {}
    return {r.card.id: r.card.estimate for r in observed if wave_card(r.card)}


def archived_estimates(db, *, waves=False):
    """Add derived card data to both views. Keep the original and snapshot byte-for-byte."""
    for origin, records, snapshot in db.execute(
        "SELECT origin,recordings,snapshot FROM saved_replays"
    ):
        try:
            pair = PAIR.validate_json(records)
            check_cards(tuple(r.card for r in pair), origin)
            if not any(needs_estimate(r.card, waves=waves) for r in pair):
                continue
            tracks = json.loads(zlib.decompress(snapshot))["timelines"]
            points = _recorded_waves(db, origin, pair) if waves else {}
            cards = tuple(
                r.card.model_copy(update={"estimate": points[r.card.id]})
                if r.card.id in points and wave_card(r.card)
                else from_history(r.card, r.steps, t, waves=waves)
                for r, t in zip(pair, tracks, strict=True)
            )
        except (ValueError, KeyError, TypeError, zlib.error):
            # Recovery of an unreadable saved game stays local to that game.
            continue
        if any(c is not r.card for c, r in zip(cards, pair)):
            updated = tuple(r.model_copy(update={"card": c}) for c, r in zip(cards, pair))
            db.execute(
                "UPDATE saved_replays SET cards=?,recordings=? WHERE origin=?",
                (CARDS.dump_json(cards), PAIR.dump_json(updated, exclude_defaults=True), origin),
            )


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
        or a.practice_match != b.practice_match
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
    for timeline, card in zip(snapshot["timelines"], cards):
        track = PlayerTimeline.from_dict(timeline)
        if track.id != card.id or track.end != card.frames:
            raise ValueError("Timeline does not match the selected player or game duration.")
    return snapshot


def with_research(history, cards, game):
    """Add missing markers without replacing archived counts, losses or producer history."""
    snapshot = check_snapshot(json.loads(zlib.decompress(history)), cards)
    tracks = {track["pid"]: track for track in snapshot["timelines"] if "upgrades" not in track}
    if not tracks:
        return history
    for track in tracks.values():
        track["upgrades"] = []
    for pid, name, frame in completions(game.tracker_events, tracks, game.frames):
        tracks[pid]["upgrades"].append({"kind": name, "frame": frame})
    return compress_snapshot(snapshot)


class ReplayArchive:
    """Open short-lived connections on the caller's thread, after Service migrates the DB."""

    def __init__(self, path, *, practice=False):
        self.uri = Path(path).resolve().as_uri() + "?mode=rw"
        self.practice = practice
        self._table = "practice_history" if practice else "saved_replays"

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.uri, uri=True, timeout=1)) as db, db:
            yield db

    def _upgrade_orders(self, selected=None):
        with self.connect() as db:
            pending = db.execute(
                "SELECT origin FROM pending_orders WHERE source=? AND (? IS NULL OR origin=?)",
                (self._table, selected, selected),
            ).fetchall()
        for (origin,) in pending:
            with self.connect() as db:
                row = db.execute(
                    f"SELECT recordings,original,snapshot FROM {self._table} WHERE origin=?",
                    (origin,),
                ).fetchone()
            updated = None
            if row:
                try:
                    old = PAIR.validate_json(row[0])
                    cards = check_cards(tuple(r.card for r in old), origin)
                    pair, game = verified_recordings(old, row[1], practice=self.practice)
                    history = with_research(row[2], cards, game)
                    updated = pair
                except (
                    zlib.error,
                    RecursionError,
                    ValueError,
                    KeyError,
                    TypeError,
                    IndexError,
                    AttributeError,
                    OverflowError,
                ):
                    # Preserve the last readable snapshot even when its original is unusable.
                    pass
            with self.connect() as db:
                if updated and (updated != old or history != row[2]):
                    db.execute(
                        f"""UPDATE {self._table} SET cards=?,recordings=?,snapshot=?
                            WHERE origin=? AND recordings=? AND snapshot=?""",
                        (
                            CARDS.dump_json(tuple(r.card for r in updated)),
                            PAIR.dump_json(updated, exclude_defaults=True),
                            history,
                            origin,
                            row[0],
                            row[2],
                        ),
                    )
                db.execute(
                    "DELETE FROM pending_orders WHERE source=? AND origin=?", (self._table, origin)
                )

    def cards(self) -> list[tuple[Card, Card]]:
        self._upgrade_orders()
        with self.connect() as db:
            return [
                check_cards(CARDS.validate_json(data), origin)
                for origin, data in db.execute(
                    f"SELECT origin,cards FROM {self._table} ORDER BY rowid DESC"
                )
            ]

    def contains(self, origin) -> bool:
        with self.connect() as db:
            return (
                db.execute(f"SELECT 1 FROM {self._table} WHERE origin=?", (origin,)).fetchone()
                is not None
            )

    def load(self, origin) -> tuple[Recording, Recording]:
        self._upgrade_orders(origin)
        with self.connect() as db:
            row = db.execute(
                f"SELECT recordings FROM {self._table} WHERE origin=?", (origin,)
            ).fetchone()
        if not row:
            raise ValueError("This replay is no longer saved.")
        pair = PAIR.validate_json(row[0])
        check_cards((pair[0].card, pair[1].card), origin)
        return pair

    def snapshot(self, origin) -> dict:
        self._upgrade_orders(origin)
        with self.connect() as db:
            row = db.execute(
                f"SELECT cards,snapshot FROM {self._table} WHERE origin=?", (origin,)
            ).fetchone()
        if not row:
            raise ValueError("This replay is no longer saved.")
        cards = check_cards(CARDS.validate_json(row[0]), origin)
        try:
            snapshot = json.loads(zlib.decompress(row[1]))
        except (zlib.error, ValueError, TypeError, RecursionError) as exc:
            raise ValueError("Unreadable saved timeline. Rebuild from the saved replay.") from exc
        return check_snapshot(snapshot, cards)

    def original(self, origin) -> bytes | None:
        with self.connect() as db:
            row = db.execute(
                f"SELECT original FROM {self._table} WHERE origin=?", (origin,)
            ).fetchone()
        return checked_original(row[0], origin) if row else None

    def save(self, pair, raw, snapshot):
        """Recheck the original's two starting economies before reserving a write lock."""
        pair = PAIR.validate_python(pair)
        pair, _ = verified_recordings(pair, raw, practice=self.practice)
        origin = pair[0].card.origin
        cards = tuple(r.card for r in pair)
        check_snapshot(snapshot, cards)
        # Repeated counts across successive frames compress well. Keep the
        # original MPQ unchanged and load neither blob for the sidebar.
        history = compress_snapshot(snapshot)
        records = PAIR.dump_json(pair, exclude_none=True, exclude_defaults=True)
        with self.connect() as db:
            db.execute(
                f"""INSERT INTO {self._table}(origin,cards,recordings,snapshot,original)
                   VALUES(?,?,?,?,?) ON CONFLICT(origin) DO NOTHING""",
                (origin, CARDS.dump_json(cards), records, history, raw),
            )
            row = db.execute(
                f"SELECT original FROM {self._table} WHERE origin=?", (origin,)
            ).fetchone()
            checked_original(row[0] if row else None, origin)

    def remove(self, origin):
        with self.connect() as db:
            db.execute(f"DELETE FROM {self._table} WHERE origin=?", (origin,))


def compress_snapshot(snapshot):
    return zlib.compress(json.dumps(snapshot, allow_nan=False, separators=(",", ":")).encode())
