"""Private original files, independent match membership and profile upgrades."""

import os
import sqlite3
import zlib
from contextlib import closing, contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_attack_stream import order
from test_browsing import event, game

from companion import discovery, migrations
from companion import service as practice
from companion.browsing import extract, index, match_data
from companion.browsing.openings import LOCAL
from companion.browsing.store import TIMINGS, BrowseStore, schema
from companion.imports import decode_replay
from companion.plan_library import PlanLibrary
from companion.planning.reference import GAME5_HASH
from companion.play.roster import ReadOnlyTickets
from companion.replay_timeline import PlayerTimeline, build_timelines

RAW = b"MPQ synthetic mirror"
ORIGIN = sha256(RAW).hexdigest()


def snapshot(replay, pair):
    tracks = build_timelines(
        replay.tracker_events,
        origin=pair[0].card.origin,
        players=[r.card.pid for r in pair],
        end=replay.frames,
    )
    return {"version": 1, "timelines": [t.to_dict() for t in tracks]}


@pytest.fixture
def mirror(monkeypatch):
    replay = game("Zerg", "Zerg", events=[event("UnitBornEvent", 125, 1, 2, "Queen")])
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    pair = extract.extract(replay, ORIGIN)
    return pair, snapshot(replay, pair)


@pytest.mark.parametrize("mask", range(8))
def test_three_independent_saves_and_removals_in_a_mirror(service, mirror, mask):
    pair, data = mirror
    store = BrowseStore(service.folder)
    store.publish([(ORIGIN, LOCAL, "", pair)], index.REVISION)
    selected, active = service.selected, service.active
    for bit, side in enumerate(pair):
        if mask & (1 << bit):
            store.save(side.card.id)
            store.edit(side.card.id, favorite=True, name="Personal title")
    if mask & 4:
        service.replays.save(pair, RAW, data)
        service.replays.save(pair, RAW, data | {"version": 2})

    reopened = practice.Service(service.folder / "library.sqlite")
    try:
        archive = reopened.replays
        assert (reopened.selected, reopened.active) == (selected, active)
        assert reopened.presets == service.presets and reopened.builds == service.builds
        assert archive.contains(ORIGIN) == bool(mask & 4)
        assert archive.original(ORIGIN) == (RAW if mask & 4 else None)
        if mask & 4:
            assert archive.cards() == [(pair[0].card, pair[1].card)]
            assert archive.load(ORIGIN) == pair
            assert archive.snapshot(ORIGIN) == data
        archive.remove(ORIGIN)
        assert not archive.cards() and archive.original(ORIGIN) is None
        with pytest.raises(ValueError, match="no longer saved"):
            archive.load(ORIGIN)
        saved = BrowseStore(service.folder).library("Zerg")
        assert {c.pid for c in saved} == {s.card.pid for i, s in enumerate(pair) if mask & (1 << i)}
        assert all(c.favorite and c.name == "Personal title" for c in saved)
        if mask & 4:
            archive.save(pair, RAW, data)
            for c in saved:
                store.remove(c.id)
            assert archive.load(ORIGIN) == pair
    finally:
        reopened.engine.dispose()


@pytest.mark.parametrize("workers", [(8, 12), (12, 8), (12, 11), (13, 12), (0, 12)])
def test_archive_rechecks_both_starting_economies(service, mirror, monkeypatch, workers):
    pair, data = mirror
    invalid = game("Zerg", "Zerg", workers=workers)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: invalid)
    with pytest.raises(extract.Ineligible):
        service.replays.save(pair, RAW, data)
    assert not service.replays.contains(ORIGIN)


def test_wrong_original_player_or_partial_timeline_cannot_be_saved(service, mirror):
    pair, data = mirror
    first, second = data["timelines"]
    archive = service.replays
    with pytest.raises(ValueError, match="checksum"):
        archive.save(pair, RAW + b"changed", data)
    with pytest.raises(ValueError, match="opposite"):
        archive.save((pair[0], pair[0]), RAW, data)
    for invalid in ([first], [second, first], [first, second | {"end": 10}], [{}, {}]):
        with pytest.raises(ValueError):
            archive.save(pair, RAW, {"version": 1, "timelines": invalid})
    assert not archive.cards()


def test_stored_hash_verification_and_rollback_preserve_the_old_profile(service, mirror):
    pair, data = mirror
    archive = service.replays
    with archive.connect() as db:
        db.execute("""CREATE TRIGGER damage AFTER INSERT ON saved_replays
                   BEGIN UPDATE saved_replays SET original=x'11'; END""")
    with pytest.raises(ValueError, match="checksum"):
        archive.save(pair, RAW, data)
    assert not archive.cards()
    with archive.connect() as db:
        db.execute("DROP TRIGGER damage")
    archive.save(pair, RAW, data)
    with archive.connect() as db:
        db.execute("UPDATE saved_replays SET original=x'01', snapshot=x'02'")
    assert archive.cards() == [(pair[0].card, pair[1].card)]  # summaries are independently readable
    with pytest.raises(ValueError, match="checksum"):
        archive.original(ORIGIN)
    with pytest.raises(ValueError, match="Unreadable"):
        archive.snapshot(ORIGIN)
    assert archive.load(ORIGIN) == pair


@pytest.mark.parametrize("pending", [False, True])
def test_deeply_nested_positions_rebuild_from_verified_practice_replay(
    service, monkeypatch, pending
):
    replay = game(events=[event("UnitBornEvent", 125, 1, 2, "Marine")])
    for reader in (extract, match_data):
        monkeypatch.setattr(reader, "decode_replay", lambda *args, **kwargs: replay)
    match = match_data.decode(RAW, practice=True)
    archive = service.practice_history
    archive.save(match.pair, RAW, match.snapshot())
    with archive.connect() as db:
        (blob,) = db.execute("SELECT snapshot FROM practice_history").fetchone()
        nested = b"[" * 10_000 + b"]" * 10_000
        damaged = zlib.decompress(blob)[:-1] + b',"positions":' + nested + b"}"
        db.execute("UPDATE practice_history SET snapshot=?", (zlib.compress(damaged),))
        if pending:
            db.execute("INSERT INTO pending_orders VALUES ('practice_history', ?)", (ORIGIN,))
    with pytest.raises(ValueError, match="Unreadable saved timeline"):
        archive.snapshot(ORIGIN)
    rebuilt = match_data.load_match(None, archive, match.pair[0].card)
    assert rebuilt.practice and rebuilt.positions is None
    assert rebuilt.origin == ORIGIN and rebuilt.timelines == match.timelines
    assert archive.original(ORIGIN) == RAW


def test_sqlite_full_leaves_no_match_or_blob_and_retry_works(service, mirror, monkeypatch):
    pair, data = mirror
    archive = service.replays
    connect = archive.connect

    @contextmanager
    def no_growth():
        with connect() as db:
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={pages}")
            yield db

    # Limit only this synthetic database connection. Never fill the actual disk.
    with monkeypatch.context() as scoped:
        scoped.setattr(archive, "connect", no_growth)
        with pytest.raises(sqlite3.OperationalError) as failure:
            archive.save(pair, RAW, data | {"extra": os.urandom(65536).hex()})
        assert failure.value.sqlite_errorcode == sqlite3.SQLITE_FULL
    assert archive.original(ORIGIN) is None and not archive.cards()
    archive.save(pair, RAW, data)
    assert archive.original(ORIGIN) == RAW


def test_v7_upgrade_backs_up_edits_and_rejects_an_unavailable_backup(tmp_path, monkeypatch):
    path = tmp_path / "library.sqlite"
    with monkeypatch.context() as old:
        old.setattr(practice, "LIBRARY_MIGRATIONS", practice.LIBRARY_MIGRATIONS[:7])
        legacy = practice.Service(path)
        legacy.patch(1, {"name": "My edited build", "favorite": True})
        legacy.engine.dispose()

    def fail(*args):
        raise OSError("Backup interrupted")

    with monkeypatch.context() as blocked:
        blocked.setattr(migrations, "backup", fail)
        with pytest.raises(OSError, match="interrupted"):
            practice.Service(path)
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (7,)
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='saved_replays'").fetchall()
    upgraded = practice.Service(path)
    try:
        assert not upgraded.replays.cards()
        assert upgraded.builds == legacy.builds
        assert upgraded.presets == legacy.presets
        (backup,) = (tmp_path / "backups").glob("library-v7-*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (7,)
            assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            assert db.execute(
                "SELECT json_extract(data,'$.name') FROM library WHERE id=1"
            ).fetchone() == ("My edited build",)
    finally:
        upgraded.engine.dispose()


def test_v8_history_upgrade_keeps_original_replays_and_backs_up_library(
    tmp_path, mirror, monkeypatch
):
    pair, data = mirror
    path = tmp_path / "library.sqlite"
    with monkeypatch.context() as old:
        old.setattr(practice, "LIBRARY_MIGRATIONS", practice.LIBRARY_MIGRATIONS[:8])
        legacy = practice.Service(path)
        legacy.replays.save(pair, RAW, data)
        legacy.patch(1, {"name": "My edited build", "favorite": True})
        legacy.engine.dispose()
    now = practice.Service(path)
    try:
        assert now.replays.load(ORIGIN) == pair
        assert now.replays.original(ORIGIN) == RAW
        assert not now.practice_history.cards()
        assert now.builds == legacy.builds
        assert now.presets == legacy.presets
        assert (now.selected, now.active) == (legacy.selected, legacy.active)
        (backup,) = (tmp_path / "backups").glob("library-v8-*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (8,)
            assert db.execute("SELECT original FROM saved_replays").fetchone() == (RAW,)
            assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    finally:
        now.engine.dispose()


@pytest.mark.parametrize("history", [False, True])
def test_v16_research_backfill_is_lazy_and_preserves_saved_data(tmp_path, monkeypatch, history):
    replay = game(
        events=[
            event("UpgradeCompleteEvent", 4000, pid=2, upgrade_type_name="Stimpack"),
            event("UpgradeCompleteEvent", 11500, pid=5, upgrade_type_name="ZergMeleeWeaponsLevel3"),
        ]
    )
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    replay.game_events = [order(1200, "ResearchStimpack", name="BasicCommandEvent")]
    pair = extract.extract(replay, ORIGIN)
    if history:
        pair = tuple(
            r.model_copy(update={"card": r.card.model_copy(update={"practice_match": True})})
            for r in pair
        )
    expected = snapshot(replay, pair)
    data = snapshot(replay, pair)
    for track in data["timelines"]:
        track.pop("upgrades")
    path = tmp_path / "library.sqlite"
    with monkeypatch.context() as old:
        old.setattr(practice, "LIBRARY_MIGRATIONS", practice.LIBRARY_MIGRATIONS[:16])
        legacy = practice.Service(path)
        archive = legacy.practice_history if history else legacy.replays
        archive.save(pair, RAW, data)
        with archive.connect() as db:
            table = "practice_history" if history else "saved_replays"
            db.execute(f"""UPDATE {table} SET
                cards=json_remove(cards,'$[0].research','$[1].research'),
                recordings=json_remove(recordings,'$[0].card.research','$[1].card.research')""")
        legacy.engine.dispose()

    calls = []

    def decode(raw, **kwargs):
        calls.append(raw)
        return replay

    monkeypatch.setattr(extract, "decode_replay", decode)
    now = practice.Service(path)
    try:
        archive = now.practice_history if history else now.replays
        assert not calls
        assert archive.cards()[0][0].research[0].frame == 1200
        assert archive.snapshot(ORIGIN) == expected
        assert archive.snapshot(ORIGIN) == expected and calls == [RAW]
        assert archive.original(ORIGIN) == RAW and archive.load(ORIGIN) == pair
        (backup,) = (tmp_path / "backups").glob("library-v16-*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute("PRAGMA user_version").fetchone() == (16,)
            assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            assert db.execute(f"SELECT original FROM {table}").fetchone() == (RAW,)
    finally:
        now.engine.dispose()


@pytest.mark.parametrize("available", [True, False])
def test_v9_saved_opening_recovers_verified_orders_without_changing_steps(
    tmp_path, monkeypatch, available
):
    replay = game(
        events=[
            event("UnitInitEvent", 125, 50, 2, "Barracks"),
            event("UnitDoneEvent", 500, 50),
            event("UpgradeCompleteEvent", 7200, pid=2, upgrade_type_name="Stimpack"),
        ]
    )
    replay.game_events = [order(4500, "ResearchStimpack", name="BasicCommandEvent")]
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    pair = extract.extract(replay, ORIGIN)
    key = pair[0].card.id
    store = BrowseStore(tmp_path)
    path = tmp_path / "source.SC2Replay"
    path.write_bytes(RAW)
    store.publish([(ORIGIN, LOCAL, "", pair)], 9, sources=[index.source_hint(ORIGIN, path)])
    store.save(key)
    store.edit(key, name="My opening", favorite=True)
    with store.connect() as db:
        db.execute("UPDATE sides SET card=json_remove(card,'$.research')")
        db.execute("UPDATE saved SET card=json_remove(card,'$.research')")
        db.execute("PRAGMA user_version=9")
    if not available:
        path.write_bytes(b"Different replay")
    store = BrowseStore(tmp_path)
    assert ORIGIN not in store.indexed(index.REVISION)[1]
    assert [side.id for side in store.pending_saved()] == [key]
    tickets = ReadOnlyTickets(store)
    selected = tickets.detail(tickets.read().saved[key])
    assert selected.recording.card.research == (pair[0].card.research if available else None)
    assert store.load(key, saved=True).card.research is None
    index.refresh_saved(store, [])
    assert not store.pending_saved()
    saved = store.load(key, saved=True)
    assert saved.card.name == "My opening" and saved.card.favorite
    assert saved.steps == pair[0].steps
    assert saved.card.research == (pair[0].card.research if available else None)
    plans = PlanLibrary(tmp_path)
    assert plans.refresh(6)
    assert [c.structure for c in plans.timings[key].visible] == (
        ["Barracks", "Stimpack"] if available else ["Barracks"]
    )
    (backup,) = (tmp_path / "backups").glob("races-v9-*.sqlite")
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (9,)
        assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]


def test_index_v1_upgrade_keeps_saved_opening_and_refills_hints_without_decode(
    tmp_path, mirror, monkeypatch
):
    pair, _ = mirror
    folder = tmp_path / "discover"
    folder.mkdir()
    path = folder / "races.sqlite"
    migrations.migrate(path, (schema,), tmp_path / "backups")
    saved = pair[1].card.model_copy(update={"name": "My opening", "favorite": True})
    source = tmp_path / "replays" / "game.SC2Replay"
    source.parent.mkdir()
    source.write_bytes(RAW)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO inputs VALUES (?)", (index.file_stamp(source, source.stat()),))
        db.execute("INSERT INTO games VALUES (?, 'local', '', ?)", (ORIGIN, index.REVISION))
        db.execute(
            "INSERT INTO saved VALUES(?,?,?,?)",
            (saved.id, saved.race, saved.model_dump_json(), TIMINGS.dump_json(pair[1].steps)),
        )
    store = BrowseStore(tmp_path)
    monkeypatch.setattr(
        index, "read_openings", lambda *a, **k: pytest.fail("unnecessary re-decode")
    )
    assert index.scan(store, tmp_path).duplicates == 1
    assert index.original(store, ORIGIN) == RAW
    assert store.load(saved.id, saved=True).card == saved
    assert len(list((tmp_path / "backups").glob("races-v1-*.sqlite"))) == 1


def test_direct_import_replaced_between_read_and_publish_leaves_no_pair(
    tmp_path, mirror, monkeypatch
):
    pair, data = mirror
    source = tmp_path / "game.SC2Replay"
    source.write_bytes(RAW)
    store = BrowseStore(tmp_path)

    def changed(raw, **kwargs):
        assert raw == RAW
        source.write_bytes(RAW + b"changed")
        return match_data.Match.restore(pair, data)

    monkeypatch.setattr(match_data, "decode", changed)
    with pytest.raises(ValueError, match="checksum"):
        match_data.import_file(store, source)
    assert not store.counts()
    with store.connect() as db:
        assert not db.execute("SELECT origin FROM replay_sources").fetchall()


def test_exact_pack_member_loose_copy_and_explicit_relink(service, mirror, monkeypatch):
    pack = BytesIO()
    with ZipFile(pack, "w") as archive:
        archive.writestr("ignore.txt", b"non replay")
        archive.writestr("../first.SC2Replay", b"MPQ another game")
        archive.writestr("../second.SC2Replay", RAW)
    payload = pack.getvalue()
    checksum = sha256(payload).hexdigest()
    monkeypatch.setitem(
        discovery.EVENTS, "cup", discovery.Event("Cup", {}, {"id": checksum}, "1 MB", True)
    )
    folder = service.folder / "replays"
    folder.mkdir()
    a, b, loose = folder / "a.zip", folder / "b.zip", folder / "copy.SC2Replay"
    a.write_bytes(payload)
    b.write_bytes(payload)
    loose.write_bytes(RAW)
    store = BrowseStore(service.folder)
    index.scan(store, service.folder)
    assert index.original(store, ORIGIN) == RAW
    loose.write_bytes(b"wrong replay")
    with pytest.raises(ValueError, match="checksum"):
        index.original(store, ORIGIN, path=loose)
    a.write_bytes(payload + b"tampered")
    # Only the second, verified copy can resolve this member now.
    raw = index.original(store, ORIGIN)
    assert raw == RAW and not (service.folder / "second.SC2Replay").exists()
    pair = store.pair(ORIGIN)
    service.replays.save(pair, raw, mirror[1])
    b.write_bytes(payload + b"tampered")
    with pytest.raises(ValueError, match="Locate"):
        index.original(store, ORIGIN)
    assert service.replays.original(ORIGIN) == RAW
    linked = service.folder / "manually chosen.SC2Replay"
    linked.write_bytes(RAW)
    index.remember(store, ORIGIN, linked)
    assert index.original(BrowseStore(service.folder), ORIGIN) == RAW
    service.replays.remove(ORIGIN)
    assert linked.read_bytes() == RAW


@pytest.mark.skipif(not os.environ.get("SC2_TEST_REPLAY"), reason="requires local Game 5")
def test_game_five_reopens_and_rebuilds_after_move_with_broken_optional_index(tmp_path):
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    assert sha256(raw).hexdigest() == GAME5_HASH
    source = tmp_path / "replays" / "game.SC2Replay"
    source.parent.mkdir()
    source.write_bytes(raw)
    store = BrowseStore(tmp_path)
    assert index.scan(store, tmp_path).added == 2
    pair = store.pair(GAME5_HASH)
    data = snapshot(decode_replay(raw), pair)
    profile = tmp_path / "library.sqlite"
    current = practice.Service(profile)
    current.replays.save(pair, index.original(store, GAME5_HASH), data)
    current.engine.dispose()
    source.rename(tmp_path / "moved.SC2Replay")
    with pytest.raises(ValueError, match="Locate"):
        index.original(store, GAME5_HASH)
    store.path.write_bytes(b"broken optional SQLite file")
    with pytest.raises(sqlite3.DatabaseError):
        BrowseStore(tmp_path)
    reopened = practice.Service(profile)
    try:
        archive = reopened.replays
        assert archive.load(GAME5_HASH) == pair
        original = archive.original(GAME5_HASH)
        assert original == raw
        restored = archive.snapshot(GAME5_HASH)
        assert restored == data == snapshot(decode_replay(original), pair)
        with archive.connect() as db:
            db.execute("UPDATE saved_replays SET snapshot=?", (b"damaged history",))
        with pytest.raises(ValueError, match="Unreadable saved timeline"):
            archive.snapshot(GAME5_HASH)
        rebuilt = match_data.load_match(store, archive, pair[0].card)
        assert rebuilt.origin == GAME5_HASH
        assert rebuilt.snapshot()["timelines"] == data["timelines"]
        assert archive.original(GAME5_HASH) == raw
        assert all(
            PlayerTimeline.from_dict(t).end > pair[0].card.end for t in restored["timelines"]
        )
    finally:
        reopened.engine.dispose()
