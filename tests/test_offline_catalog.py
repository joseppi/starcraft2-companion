"""First-use defaults, packaged opening evidence and additive catalogue installation."""

import gzip
import sqlite3
from contextlib import closing, contextmanager

import httpx
import pytest

from companion import app as desktop
from companion import discovery, replay_store
from companion.maps import ALL_MAPS, DEFAULT
from companion.model import Build, Settings, seed
from companion.planning.benchmarks import fingerprint, milestones
from companion.planning.catalog import CATALOG
from companion.planning.profiles import PROFILES, TANK_DROP, TANK_DROP_SHEET
from companion.replay_store import BUNDLED, REVIEWED, ReplayStore, patch_warning
from companion.service import Service
from tools.bundle import APP, REQUIRED, audit_names


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def unexpected(*args, **kwargs):
        raise AssertionError("Opening the local catalog must not fetch replays")

    monkeypatch.setattr(desktop, "icon_folder", lambda: "")
    monkeypatch.setattr(discovery, "sync", unexpected)
    monkeypatch.setattr(httpx, "Client", unexpected)


@contextmanager
def profile(folder):
    service = desktop.open_profile(folder)
    try:
        yield service
    finally:
        service.engine.dispose()


def test_new_profile_saves_only_byun_and_discovers_the_historical_tank_drop(tmp_path):
    with profile(tmp_path) as service:
        assert service.new_profile and list(service.builds) == [1]
        assert service.active == service.selected == 1
        assert service.get(1).origin == seed().origin
        assert service.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
        assert len(service.missing_starters()) == 5
        with closing(sqlite3.connect(tmp_path / "library.sqlite")) as db:
            prefs = dict(db.execute("SELECT name, value FROM prefs"))
        assert Settings.model_validate_json(prefs["settings"]) == Settings()
        assert service.presets.model_validate_json(prefs["map_presets"]) == service.presets

        store = ReplayStore(tmp_path / "discover")
        assert not (tmp_path / "discover" / "files").exists()
        assert store.events() == set(discovery.EVENTS) | {REVIEWED}
        assert store.page(clean=False, compatible=False).matches == 1169
        with closing(store.connect()) as db:
            latest = dict(db.execute("SELECT event, max(played) FROM openings GROUP BY event"))
            dates = [latest[key] for key in discovery.EVENTS]
            assert dates == sorted(dates, reverse=True)
            assert db.execute("SELECT count(DISTINCT origin) FROM openings").fetchone() == (1005,)
            assert db.execute(
                "SELECT count(*) FROM timelines WHERE json_array_length(payload,'$.track.producers')>0"
            ).fetchone() == (1169,)
        name = "One-Base Tank Drop"
        assert store.page(query=name).matches == 0
        (row,) = store.page(query=name, compatible=False).rows
        assert row.event == REVIEWED and row.name == name and row.tag == "Pressure"
        drop = store.load(row.id)
        assert fingerprint(drop) == TANK_DROP
        assert PROFILES[TANK_DROP] == PROFILES[TANK_DROP_SHEET]
        assert CATALOG[TANK_DROP] == CATALOG[TANK_DROP_SHEET]
        assert (drop.origin, drop.team) == PROFILES[TANK_DROP][:2]
        assert drop.version == "4.12.0.80188" and drop.cutoff == 268
        assert "4.12.0" in patch_warning(drop) and "5.0.17" in patch_warning(drop)
        assert milestones(drop)[0].title == "4 Marines + Tank + Medivac"

        key = service.save(drop)
        assert service.selected == key and service.active == 1
        assert service.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
        service.use_default(key)
    with profile(tmp_path) as reopened:
        assert not reopened.new_profile and reopened.active == key
        assert reopened.presets.lists == {ALL_MAPS: {DEFAULT: [key, 1]}}


def test_existing_empty_library_without_discover_stays_empty_until_explicit_install(tmp_path):
    existing = Service(tmp_path / "library.sqlite")
    try:
        existing.configure(Settings(scale=1.19, right=158, bottom=337))
        existing.delete(1)
    finally:
        existing.engine.dispose()
    with profile(tmp_path) as service:
        assert not service.new_profile and not service.builds and not service.presets.lists
        assert service.settings == existing.settings and service.active == service.selected == 0
        assert not (tmp_path / "discover").exists()
        store = ReplayStore(tmp_path / "discover")
        store.install_bundled()
        assert store.page(REVIEWED).total == 3 and not service.builds


def test_preexisting_catalog_and_legacy_events_survive_new_library(tmp_path):
    folder = tmp_path / "discover"
    store = ReplayStore(folder)
    with gzip.open(BUNDLED, "rb") as rows:
        local = Build.model_validate_json(next(rows))
    local.player = "Local edit"
    local.creator = discovery.EVENTS["hsc29"].name
    store.replace("hsc29", local.creator, [local])
    store.set_vod(local.origin, "https://twitch.tv/videos/123?t=55s")
    original = store.page("hsc29", clean=False, compatible=False)
    legacy = local.model_copy(update={"creator": discovery.EVENTS["hsc28"].name})
    path = folder / "hsc28.json"
    path.write_text("[" + legacy.model_dump_json() + "]", encoding="utf-8")
    with profile(tmp_path) as service:
        assert service.new_profile and list(service.builds) == [1]
        assert "hsc28" not in store.events()
        assert store.migrate(discovery.EVENTS) == []
        assert path.is_file() and store.page("hsc28").total == 1
        store.install_bundled()
        assert store.page("hsc29", clean=False, compatible=False) == original
        assert store.load(original.rows[0].id) == local
        assert store.custom_vods()[local.origin].start == 55
        assert store.events() == set(discovery.EVENTS) | {REVIEWED}


def test_interrupted_install_rolls_back_both_indexes_and_retries(tmp_path):
    store = ReplayStore(tmp_path / "discover")
    with closing(store.connect()) as db, db:
        db.execute(
            """CREATE TRIGGER interrupted BEFORE INSERT ON openings WHEN NEW.event='reviewed'
               BEGIN SELECT RAISE(FAIL, 'interrupted'); END"""
        )
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        desktop.open_profile(tmp_path)
    assert not store.events()
    with closing(sqlite3.connect(tmp_path / "library.sqlite")) as db:
        assert db.execute("SELECT * FROM library").fetchall() == []
        assert db.execute("SELECT * FROM prefs").fetchall() == []
    with closing(store.connect()) as db, db:
        assert db.execute("SELECT * FROM timelines").fetchall() == []
        db.execute("DROP TRIGGER interrupted")
    with profile(tmp_path) as service:
        assert service.new_profile and service.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
        assert store.page().total == 1169


def test_packaging_requires_the_reviewed_offline_payload(tmp_path, monkeypatch):
    asset = "_internal/companion/openings.jsonl.gz"
    assert asset in REQUIRED
    with pytest.raises(ValueError, match="Missing"):
        audit_names([f"{APP}/{name}" for name in REQUIRED if name != asset])
    incomplete = tmp_path / BUNDLED.name
    incomplete.write_bytes(BUNDLED.read_bytes()[:-1])
    monkeypatch.setattr(replay_store, "BUNDLED", incomplete)
    store = ReplayStore(tmp_path / "discover")
    with pytest.raises(ValueError, match="Incomplete Discover"):
        store.install_bundled()
    assert not store.events()
