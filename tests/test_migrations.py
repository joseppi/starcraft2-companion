import json
import sqlite3
from contextlib import closing

import pytest

from companion import app as desktop
from companion.migrations import migrate
from companion.model import Settings
from companion.replay_store import CATALOG_MIGRATIONS, ReplayStore
from companion.service import LIBRARY_MIGRATIONS, Service
from companion.starters import starter_openings
from companion.window import Window


def read(path, query):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(query).fetchall()


def legacy(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=0")


def test_first_launch_and_library_upgrade_are_independent(tmp_path):
    path = tmp_path / "library.sqlite"
    service = Service(path, starters=starter_openings())
    try:
        assert service.active == service.selected == 1
        assert len(service.builds) == 6
        assert not (tmp_path / "backups").exists()
        service.patch(1, {"name": "My edited starter", "favorite": True})
        service.delete(3)
        extra = service.save(service.get(2).model_copy(update={"name": "My custom opening"}))
        assert extra == service.selected and service.active == 1
        service.configure(Settings(scale=1.1, opacity=0.8, icons="existing custom art"))
    finally:
        service.engine.dispose()
    legacy(path)
    before = read(path, "SELECT * FROM library")
    prefs = read(path, "SELECT * FROM prefs")

    def unexpected():
        raise AssertionError("An existing profile must never be reseeded.")
        yield

    for _ in range(2):
        reopened = Service(path, starters=unexpected())
        try:
            assert reopened.settings == service.settings
            assert (reopened.selected, reopened.active) == (extra, 1)
            assert reopened.builds == service.builds
        finally:
            reopened.engine.dispose()
        (backup,) = (tmp_path / "backups").glob("library-v0-*.sqlite")
        assert read(backup, "PRAGMA user_version") == [(0,)]
        assert read(path, "PRAGMA user_version") == [(len(LIBRARY_MIGRATIONS),)]
        for source in (path, backup):
            assert read(source, "SELECT * FROM library") == before
            assert read(source, "SELECT * FROM prefs") == prefs


def test_empty_personal_library_stays_empty(tmp_path):
    path = tmp_path / "library.sqlite"
    original = Service(path)
    original.delete(1)
    original.engine.dispose()
    legacy(path)
    reopened = Service(path, starters=starter_openings())
    try:
        assert reopened.builds == {}
        assert reopened.selected == reopened.active == 0
    finally:
        reopened.engine.dispose()


def test_v18_title_recognition_stays_off_and_preserves_existing_settings(service):
    path = service.folder / "library.sqlite"
    old = service.settings.model_dump(mode="json", exclude={"detect_loading_map"})
    old.update(loading_enabled=False, macro_interval=45)
    service.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=18")
        db.execute("UPDATE prefs SET value=? WHERE name='settings'", (json.dumps(old),))
    reopened = Service(path)
    try:
        assert reopened.settings.model_dump(mode="json") == {**old, "detect_loading_map": False}
        assert reopened.presets == service.presets
    finally:
        reopened.engine.dispose()
    (backup,) = (service.folder / "backups").glob("library-v18-*.sqlite")
    query = "SELECT value FROM prefs WHERE name='settings'"
    assert json.loads(read(backup, query)[0][0]) == old
    assert json.loads(read(path, query)[0][0]) == {**old, "detect_loading_map": False}


def test_catalog_backup_includes_committed_wal_content(tmp_path):
    folder = tmp_path / "discover"
    store = ReplayStore(folder)
    with closing(store.connect()) as writer:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA user_version=0")
        writer.execute("CREATE TABLE legacy_data(value TEXT)")
        writer.execute("INSERT INTO legacy_data VALUES ('from WAL')")
        writer.commit()
        assert (folder / "catalog.sqlite-wal").stat().st_size
        ReplayStore(folder)
        ReplayStore(folder)
        (backup,) = (tmp_path / "backups").glob("catalog-v0-*.sqlite")
        assert read(backup, "PRAGMA user_version") == [(0,)]
        assert read(store.path, "PRAGMA user_version") == [(len(CATALOG_MIGRATIONS),)]
        for source in (store.path, backup):
            assert read(source, "SELECT value FROM legacy_data") == [("from WAL",)]


def test_multi_step_failure_restores_schema_records_and_version(tmp_path):
    path = tmp_path / "library.sqlite"
    folder = tmp_path / "backups"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE saved(name TEXT)")
        db.execute("INSERT INTO saved VALUES ('keep')")

    def upgrade(db):
        db.execute("ALTER TABLE saved ADD COLUMN count INTEGER DEFAULT 1")

    def fail(db):
        db.execute("DELETE FROM saved")
        raise RuntimeError("interrupted")

    with pytest.raises(RuntimeError, match="interrupted"):
        migrate(path, (upgrade, fail), folder)
    (backup,) = folder.glob("*.sqlite")
    for source in (path, backup):
        assert read(source, "SELECT * FROM saved") == [("keep",)]
        assert read(source, "PRAGMA user_version") == [(0,)]
    migrate(path, (upgrade,), folder)
    assert read(path, "SELECT * FROM saved") == [("keep", 1)]
    assert read(path, "PRAGMA user_version") == [(1,)]


def test_failed_backup_aborts_before_modifying_data(tmp_path):
    path = tmp_path / "library.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE keep(name TEXT)")
    folder = tmp_path / "backups"
    folder.write_text("not a directory")
    with pytest.raises(OSError):
        migrate(path, (lambda db: db.execute("DROP TABLE keep"),), folder)
    assert read(path, "SELECT * FROM keep") == []
    assert read(path, "PRAGMA user_version") == [(0,)]


def test_malformed_old_library_is_not_marked_as_upgraded(tmp_path):
    path = tmp_path / "library.sqlite"
    service = Service(path)
    service.engine.dispose()
    legacy(path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE prefs SET value='10000' WHERE name='selected'")
    with pytest.raises(ValueError, match="missing opening"):
        Service(path)
    assert read(path, "PRAGMA user_version") == [(0,)]
    assert read(path, "SELECT value FROM prefs WHERE name='selected'") == [("10000",)]


def test_failed_catalog_upgrade_keeps_library_usable(app, service, monkeypatch):
    store = ReplayStore(service.folder / "discover")
    with closing(sqlite3.connect(store.path)) as db, db:
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO timelines VALUES (1, 'invalid')")
    messages = []
    monkeypatch.setattr("companion.window.QMessageBox.warning", lambda *args: messages.append(args))
    window = Window(service, False)
    try:
        window.show()
        window.show_discover()
        app.processEvents()
        assert messages and window.library_tab.isChecked() and window.collections[True].isVisible()
        assert read(store.path, "PRAGMA user_version") == [(1,)]
        assert read(store.path, "SELECT * FROM timelines") == [(1, "invalid")]
        window.control("start")
        assert service.snapshot()["manual"]
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("newer", ["library.sqlite", "discover/catalog.sqlite"])
def test_newer_schema_blocks_entire_profile_before_any_migration(tmp_path, newer):
    library = tmp_path / "library.sqlite"
    Service(library).engine.dispose()
    legacy(library)
    catalog = ReplayStore(tmp_path / "discover").path
    legacy(catalog)
    with closing(sqlite3.connect(tmp_path / newer)) as db:
        db.execute("PRAGMA user_version=999")
    before = [p.read_bytes() for p in (library, catalog)]
    with pytest.raises(ValueError, match="schema 999"):
        desktop.run(None, tmp_path)
    assert [p.read_bytes() for p in (library, catalog)] == before
    assert not (tmp_path / "backups").exists()
    assert not (tmp_path / "api.token").exists()
