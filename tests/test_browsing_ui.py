"""Offscreen interaction tests. The practice library is intentionally a separate fixture."""

import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from threading import Event, get_ident
from time import monotonic

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox, QPushButton

from companion.browsing import discover, installed_icons, library
from companion.browsing.extract import read_openings
from companion.browsing.icons import BrowseArt
from companion.browsing.index import Report
from companion.browsing.openings import FOCUS, Card, Recording, Step
from companion.browsing.store import BrowseStore
from companion.geometry import desktop_settings
from companion.getting_started import TANK_NAME
from companion.imports import paste, replay
from companion.maps import ALL_MAPS
from companion.planning.reference import GAME5_HASH
from companion.service import Service
from companion.sidebar import OpeningCard
from companion.timeline import Pack
from companion.window import Window
from tools.replay_references import path_for


def pair(i, matchup="PvZ"):
    origin = f"{i:064x}"
    items = []
    for pid, match in enumerate((matchup, matchup[::-1]), 1):
        unit, structure, tag = {
            "P": ("Adept", "Pylon", "Harass"),
            "Z": ("Queen", "Hatchery", "Eco"),
            "T": ("Marine", "Barracks", "Pressure"),
        }[match[0]]
        card = Card(
            origin=origin,
            event="ewc25",
            pid=pid,
            team=3 - pid,
            name=f"{structure} {i} • {pid}",
            matchup=match,
            player="Moon" if pid == 1 else "River",
            opponent="River" if pid == 1 else "Moon",
            tag=tag,
            reviewed=False,
            version="5.0.14.94137",
            map_name="Island",
            played="2025-01-01",
            end=9000,
            army=((unit, 2),),
        )
        events = (
            Step(frame=305, name=structure, action="Build", ready=890, supply=15, sample=315),
            Step(frame=980, name=unit, count=2, action="Unit"),
            Step(frame=6800, name=unit, action="Unit"),
        )
        items.append(Recording(card=card, steps=events))
    return origin, "ewc25", "", tuple(items)


@pytest.fixture
def store(service):
    db = BrowseStore(service.folder)
    db.publish([pair(1), pair(2), pair(3, "TvT"), pair(4, "PvP")], 1)
    return db


@contextmanager
def opened(app, service):
    w = Window(service, False)
    w.show()
    app.processEvents()
    try:
        yield w
    finally:
        w.shutdown()
        w.close()
        w.deleteLater()
        app.processEvents()


def wait_until(predicate):
    timeout = monotonic() + 4
    while not predicate() and monotonic() < timeout:
        QTest.qWait(8)
    assert predicate()


def click_race(sidebar, race):
    (button,) = (b for b in sidebar.findChildren(QPushButton) if b.text() == race)
    button.click()
    assert button.isChecked()


def practice_state(service):
    """Compare the actual persisted payloads as well as both gameplay-facing properties."""
    with service.engine.connect() as conn:
        return (
            conn.exec_driver_sql("SELECT id,data FROM library ORDER BY id").all(),
            conn.exec_driver_sql("SELECT name,value FROM prefs ORDER BY name").all(),
            {key: item.model_dump_json() for key, item in service.builds.items()},
            service.selected,
            service.active,
            service.presets.model_dump_json(),
        )


def test_discovery_and_library_restore_independent_race_state(app, service, store, monkeypatch):
    legacy = paste("0:33 Depot")[0]
    legacy.matchup = "TvT"
    legacy.name = "My edited Terran opening"
    legacy.favorite = True
    legacy.source = "Replay"
    legacy.origin = "c" * 64
    legacy.team = 2
    selected = service.save(legacy)
    assert selected != service.active
    before = practice_state(service)
    monkeypatch.setattr(service, "choose", lambda *_: pytest.fail("Changed practice selection"))
    with opened(app, service) as w:
        assert w.browsing.terran and w.list.currentItem().data(Qt.UserRole) == selected
        w.filter.setCurrentText("TvT")
        w.search.setText("edited Terran")
        w.star.click()
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        d.search.setText("River")
        d.matchup.setCurrentText("TvT")
        d.list.setCurrentRow(1)
        terran = d.current.id
        assert d.current.pid == 2
        click_race(d.sidebar, "Protoss")
        assert not d.clean.isVisible() and not d.compatible.isVisible()
        assert not d.edit_video.isVisible() and not d.preview.isVisible()
        assert d.search.text() == "" and d.browse.active
        d.search.setText("River Island Esports")
        d.matchup.setCurrentText("PvZ")
        d.strategy.setCurrentText("Harass")
        d.event_picker.setCurrentIndex(d.event_picker.findData("ewc25"))
        d.sort.setCurrentText("Player")
        assert len(d.rows) == 2
        d.add.click()
        w.discover_tab.click()
        d.list.setCurrentRow(1)
        protoss = d.current.id
        assert d.summary.text() == "PvZ   ·   Moon vs River   ·   Island"
        tip = d.list.currentItem().data(OpeningCard.map_card)
        assert not tip.title and "Island" in tip.detail and "Esports" in tip.detail
        d.add.click()
        assert w.library_tab.isChecked() and w.browsing.reference == protoss
        assert w.list.count() == 2 and not w.import_button.isVisible()
        assert not w.detail.isVisible() and w.browsing.panel.isVisible()
        w.browsing.panel.favorite.click()
        w.search.setText("Island Esports")
        w.filter.setCurrentText("PvZ")
        w.star.click()
        w.tag_filters["Harass"].click()
        w.tag_filters["Proxy"].click()
        assert w.list.count() == 1
        click_race(w.sidebar, "Zerg")
        assert not w.star.isChecked() and not w.search.text()
        assert w.browsing.empty.isVisible() and not w.detail.isVisible()
        assert not any(b.isChecked() for b in w.tag_filters.values())
        w.discover_tab.click()
        assert d.browse.active and d.matchup.itemText(1) == "ZvZ"
        d.strategy.setCurrentText("Eco")
        d.search.setText("Moon")
        d.matchup.setCurrentText("ZvP")
        zerg = d.current.id
        d.add.click()
        w.search.setText("Hatchery")
        w.tag_filters["Eco"].click()
        assert w.browsing.reference == zerg
        assert practice_state(service) == before

    again = Service(service.folder / "library.sqlite")
    try:
        with opened(app, again) as w:
            assert w.browsing.race == "Zerg"
            assert w.browsing.reference == zerg and w.search.text() == "Hatchery"
            assert not w.star.isChecked() and w.tag_filters["Eco"].isChecked()
            w.discover_tab.click()
            d = w.discover
            wait_until(lambda: not d.browse.cancel)
            assert d.current.id == zerg and d.strategy.currentText() == "Eco"
            assert d.search.text() == "Moon" and d.matchup.currentText() == "ZvP"
            click_race(d.sidebar, "Protoss")
            assert d.current.id == protoss and d.add.text() == "Open in Library"
            assert d.event_picker.currentData() == "ewc25" and d.sort.currentText() == "Player"
            assert d.matchup.currentText() == "PvZ" and d.strategy.currentText() == "Harass"
            assert d.search.text() == "River Island Esports"
            d.add.click()
            assert w.filter.currentText() == "PvZ" and w.search.text() == "Island Esports"
            assert w.browsing.selected == protoss
            assert w.browsing.panel.favorite.text() == "★" and w.star.isChecked()
            assert {k for k, v in w.tag_filters.items() if v.isChecked()} == {"Harass", "Proxy"}
            click_race(w.sidebar, "Terran")
            assert w.detail.isVisible() and w.import_button.isVisible()
            assert w.search.text() == "edited Terran" and w.filter.currentText() == "TvT"
            assert w.star.isChecked() and w.list.currentItem().data(Qt.UserRole) == selected
            w.discover_tab.click()
            assert d.current.id == terran and d.search.text() == "River"
            assert d.matchup.currentText() == "TvT" and d.strategy.currentIndex() == 0
            assert practice_state(again) == before
    finally:
        again.engine.dispose()


def test_reference_edit_duplicate_remove_and_timeline(app, service, store, monkeypatch):
    before = practice_state(service)
    with opened(app, service) as w:
        click_race(w.sidebar, "Protoss")
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        d.matchup.setCurrentText("PvP")
        d.browse.video.click()
        assert d.with_vod.isChecked() and not d.rows
        d.browse.video.click()
        assert len(d.rows) == 2 and d.rows[0].origin == d.rows[1].origin
        d.list.setCurrentRow(1)
        chosen = d.current.id
        d.add.click()
        panel = w.browsing.panel
        view = panel.preview
        assert view.track.value() == FOCUS
        # The card counts stop at 5:00 even when the timeline continues.
        details = w.list.currentItem().data(OpeningCard.details)
        assert details[1] == "PvP  ·  by 5:00" and tuple(details[3]) == (2,)
        app.processEvents()
        assert view.order.verticalScrollBar().value() == 0
        view.split.setSizes([650, 170])
        app.processEvents()
        assert view.production.isColumnHidden(3)
        QTest.mouseClick(view.track, Qt.LeftButton, pos=QPoint(view.track.x_at(0), 11))
        assert not view.track.value() and not view.production.rowCount()
        QTest.keyClick(view.track, Qt.Key_Right)
        assert view.track.value() == view.track.singleStep()
        view.track.setValue(FOCUS)
        assert view.order.rowCount() == 1 and view.order.item(0, 1).text() == "≈15"
        assert view.production.item(0, 1).text() == "2"
        view.units.click()
        assert view.order.rowCount() == 3
        view.order.setCurrentCell(2, 0)
        assert view.track.value() == 6800 and view.production.item(0, 1).text() == "3"
        assert "3  ·  5:03" in view.production.item(0, 1).toolTip()
        view.track.setValue(7900)
        view.choose_unit(0, 3)
        assert view.track.value() == 6800
        view.choose_unit(0, 0)
        assert view.track.value() == 980
        view.track.setValue(1100)
        w.browsing.update_icons({"Adept": QImage(24, 24, QImage.Format_ARGB32)})
        assert view.track.value() == 1100
        panel.favorite.click()
        assert view.track.value() == 1100

        class Options(QMenu):
            choice = 0

            def exec(self, *_):
                return self.actions()[self.choice]

        monkeypatch.setattr(library, "QMenu", Options)
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("My mirror", True))
        panel.options.click()
        assert panel.title.text() == "My mirror" and view.track.value() == 1100
        assert w.list.currentItem().data(OpeningCard.details)[0] == "River vs Moon · Island"
        w.discover_tab.click()
        d.add.click()
        assert w.list.count() == 1 and w.list.currentItem().data(Qt.UserRole) == chosen
        assert store.load(chosen, saved=True).card.name == "My mirror"
        assert panel.favorite.text() == "★"
        w.discover_tab.click()
        d.list.setCurrentRow(0)
        d.add.click()
        assert w.list.count() == 2 and w.browsing.selected != chosen
        w.list.setCurrentRow(0)
        assert w.browsing.selected == chosen
        Options.choice = 1
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.No)
        panel.options.click()
        assert w.list.count() == 2
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.Yes)
        panel.options.click()
        assert w.list.count() == 1 and store.load(chosen).card.name != "My mirror"
        panel.options.click()
        assert w.browsing.empty.isVisible() and not store.library("Protoss")
        assert practice_state(service) == before


def test_terran_mirror_reference_is_separate_from_existing_opposite_team(app, service, store):
    replay = paste("0:30 Depot")[0]
    replay.source = "Replay"
    replay.origin = f"{3:064x}"
    replay.matchup = "TvT"
    replay.team = 2
    key = service.save(replay)
    before = practice_state(service)
    with opened(app, service) as w:
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        assert d.current.team == 2 and w.browsing.existing(d.current) == key
        d.list.setCurrentRow(1)
        assert d.current.team == 1 and not w.browsing.existing(d.current)
        other = d.current.id
        d.add.click()
        assert w.browsing.reference == other and len(service.builds) == 2
        assert w.list.count() == 3
        assert practice_state(service) == before
        click_race(w.sidebar, "Protoss")
        click_race(w.sidebar, "Terran")
        assert w.browsing.reference == other and w.list.currentItem().data(Qt.UserRole) == other
        assert practice_state(service) == before
        w.list.setCurrentRow(next(i for i in range(3) if w.list.item(i).data(Qt.UserRole) == key))
        w.tick()
        assert not w.browsing.reference and w.detail.isVisible()
        assert service.active == before[-2]


def test_real_terran_replay_reference_takes_priority_over_seed_when_available(app, service, store):
    path = path_for(GAME5_HASH)
    if not path.is_file():
        pytest.skip("Optional local ByuN vs Dark replay")
    data = path.read_bytes()
    assert sha256(data).hexdigest() == GAME5_HASH
    byun, dark = read_openings(data, GAME5_HASH)
    store.publish([(GAME5_HASH, byun.card.event, "", (byun, dark))], 1)
    (loaded,) = replay(data)
    assert loaded.track.pid == byun.card.pid and loaded.team == byun.card.team
    loaded.name = "My custom replay label"
    loaded.favorite = True
    saved = service.save(loaded)
    presets = service.presets.model_copy(deep=True)
    presets.replace(ALL_MAPS, "TvZ", [saved, 1])
    service.set_presets(presets)
    assert service.selected == saved != service.active
    before = practice_state(service)
    with opened(app, service) as w:
        w.search.setText("ByuN vs Dark · WCS 2016")
        assert w.list.count() == 2
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        d.search.setText("WCS ByuN Dark")
        assert d.current.id == byun.card.id and w.browsing.existing(d.current) == saved
        d.add.click()
        assert w.list.currentItem().data(Qt.UserRole) == saved and w.favorite.text() == "★"
        assert not store.library("Terran")
        w.discover_tab.click()
        click_race(d.sidebar, "Zerg")
        d.search.setText("WCS ByuN Dark")
        assert d.current.id == dark.card.id and w.browsing.existing(d.current) is None
        d.add.click()
        assert w.browsing.reference == dark.card.id and not w.detail.isVisible()
        w.browsing.panel.favorite.click()
        click_race(w.sidebar, "Terran")
        assert service.get(saved).track.opponent == "Dark"
        assert practice_state(service) == before


def test_reset_video_filter_and_late_art_in_terran_discovery(app, service, store, tmp_path):
    with opened(app, service) as w:
        w.pack = Pack(str(tmp_path))
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        d.browse.video.click()
        assert d.with_vod.isChecked() and not d.rows
        d.reset()
        assert d.rows and not d.browse.video.isChecked()
        assert w.browsing.terran and not w.browsing.reference
        view = d.browse.preview
        view.track.setValue(1290)
        old = view.art
        image = QImage(32, 32, QImage.Format_ARGB32)
        w.browsing.update_icons({"Marine": image})
        assert view.art is not old and view.art.installed["Marine"] is image
        assert view.track.value() == 1290


def test_index_is_lazy_off_thread_cancellable_and_reusable(app, service, monkeypatch):
    started, release = Event(), Event()
    calls = []
    main = get_ident()

    def scan(store, home, *, project, progress, cancelled):
        calls.append(get_ident())
        started.set()
        if len(calls) == 1:
            release.wait(5)
            return Report(cancelled=cancelled())
        store.publish([pair(1)], 1)
        progress(2)
        return Report(added=2)

    monkeypatch.setattr(discover, "scan", scan)
    (service.folder / "replays").mkdir()
    with opened(app, service) as w:
        assert not started.is_set()
        w.discover_tab.click()
        d = w.discover
        wait_until(started.is_set)
        assert calls[0] != main
        click_race(d.sidebar, "Protoss")
        d.search.setText("moon")
        d.browse.rescan.click()
        release.set()
        wait_until(lambda: not d.browse.cancel)
        assert d.browse.report.cancelled and "paused" in d.status.text()
        d.browse.rescan.click()
        wait_until(lambda: d.current and not d.browse.cancel)
        assert d.current.matchup == "PvZ" and d.search.text() == "moon"
        click_race(d.sidebar, "Zerg")
        assert d.current.matchup == "ZvP"
        w.library_tab.click()
        w.discover_tab.click()
        assert len(calls) == 2 and main not in calls


def test_search_player_pairs_as_displayed_in_both_views(app, service, store):
    with opened(app, service) as w:
        click_race(w.sidebar, "Protoss")
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        d.search.setText("PvZ · Moon vs River · Island")
        assert len(d.rows) == 2 and d.current.player == "Moon"
        d.add.click()
        w.search.setText("Moon VS. River Esports")
        assert w.list.currentItem().data(Qt.UserRole) == d.current.id
        w.search.setText("Moon vs Someone")
        assert w.list.currentRow() == -1
        click_race(w.sidebar, "Zerg")
        w.discover_tab.click()
        d.search.setText("River vs Moon")
        assert len(d.rows) == 2 and d.current.player == "River"
        assert not store.page("Protoss", query="vs").matches


def test_index_growth_keeps_current_page_and_unlocks_more_pages(app, service, store):
    store.publish([pair(i) for i in range(5, 102)], 1)
    with opened(app, service) as w:
        click_race(w.sidebar, "Protoss")
        w.discover_tab.click()
        d = w.discover
        wait_until(lambda: not d.browse.cancel)
        assert d.total.text() == "101 / 101" and d.next_page.isEnabled()
        d.list.setCurrentRow(30)
        current = d.list.currentItem()
        d.browse.preview.track.setValue(1100)
        store.publish([pair(102)], 1)
        d.browse.last_update = 0
        d.browse.update_progress(2)
        assert d.total.text() == "102 / 102"
        assert d.list.currentItem() is current and d.browse.preview.track.value() == 1100
        d.next_page.click()
        assert len(d.rows) == 2 and not d.next_page.isEnabled()
        visible = d.current.id
        store.publish([pair(i) for i in range(103, 202)], 1)
        d.browse.last_update = 0
        d.browse.update_progress(200)
        assert d.current.id == visible and d.total.text() == "201 / 201"
        assert len(d.rows) == 100 and d.next_page.isEnabled()
        d.next_page.click()
        assert d.offset == 200 and len(d.rows) == 1


def test_save_and_edit_while_new_results_are_arriving(app, service, monkeypatch):
    release = Event()

    def scan(store, home, *, project, progress, cancelled):
        store.publish([pair(1)], 2)
        progress(2)
        release.wait(5)
        store.publish([pair(2)], 2)
        return Report(files=1, added=4)

    monkeypatch.setattr(discover, "scan", scan)
    before = practice_state(service)
    with opened(app, service) as w:
        click_race(w.sidebar, "Protoss")
        w.discover_tab.click()
        d = w.discover
        try:
            wait_until(lambda: d.current)
            assert len(d.rows) == 1 and d.browse.cancel
            key = d.current.id
            d.browse.idle_after = 0
            d.add.click()
            assert d.browse.idle_after > 0
            panel = w.browsing.panel
            d.browse.idle_after = 0
            panel.favorite.click()
            assert d.browse.idle_after > 0
            w.browsing.edit(key, name="Saved during indexing")
            panel.preview.track.setValue(1100)
        finally:
            release.set()
        wait_until(lambda: not d.browse.cancel)
        assert panel.preview.track.value() == 1100 and len(d.rows) == 2
        assert panel.title.text() == "Saved during indexing" and panel.favorite.text() == "★"
        assert w.browsing.reference == key and practice_state(service) == before


def test_scan_yields_to_practice_and_can_resume_or_stop(app, service, store, monkeypatch):
    entered, release, checking, finished = (Event() for _ in range(4))
    outcomes = []

    def scan(store, home, *, project, progress, cancelled):
        entered.set()
        release.wait(5)
        checking.set()
        outcomes.append(cancelled())
        finished.set()
        return Report(cancelled=outcomes[-1])

    monkeypatch.setattr(discover, "scan", scan)
    with opened(app, service) as w:
        w.discover_tab.click()
        worker = w.discover.browse
        for stop in (False, True):
            if stop:
                for event in (entered, release, checking, finished):
                    event.clear()
                worker.index()
            wait_until(entered.is_set)
            # Only change the navigation button. Do not construct or launch Play.
            w.play_tab.setChecked(True)
            release.set()
            wait_until(checking.is_set)
            assert not finished.wait(0.18)
            if stop:
                worker.stop()
            else:
                w.discover_tab.setChecked(True)
            wait_until(lambda: finished.is_set() and not worker.cancel)
            assert outcomes[-1] is stop and w.play is None


def test_legacy_profile_first_browse_preserves_practice_data_and_sort(app, service, tmp_path):
    service.patch(1, {"name": "Custom 2-1-1", "favorite": True})
    extra = service.save(paste("0:33 Depot")[0])
    assert service.selected == extra and service.active == 1
    before = practice_state(service)
    service.engine.dispose()
    path = tmp_path / "library.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=0")
    prefs = desktop_settings(tmp_path)
    prefs.setValue("discover/sort", "Patch")
    prefs.setValue("discover/descending", False)
    prefs.sync()

    reopened = Service(path)
    try:
        with opened(app, reopened) as w:
            assert w.browsing.terran and not (tmp_path / "discover/races.sqlite").exists()
            w.discover_tab.click()
            d = w.discover
            assert not d.browse.active and d.sort.currentText() == "Patch" and not d.descending
            d.browse.store.publish([pair(8)], 1)
            click_race(d.sidebar, "Zerg")
            wait_until(lambda: not d.browse.cancel)
            assert d.current.matchup == "ZvP"
            d.sort.setCurrentText("Player")
            d.add.click()
            assert w.browsing.reference and practice_state(reopened) == before
            assert prefs.value("discover/sort") == "Patch"
            assert not prefs.value("discover/descending", type=bool)
    finally:
        reopened.engine.dispose()
    (backup,) = (tmp_path / "backups").glob("library-v0-*.sqlite")
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute("SELECT id,data FROM library ORDER BY id").fetchall() == before[0]
        assert db.execute("SELECT name,value FROM prefs ORDER BY name").fetchall() == before[1]


def test_corrupt_browse_cache_preserves_practice_library(app, service):
    folder = service.folder / "discover"
    folder.mkdir(exist_ok=True)
    file = folder / "races.sqlite"
    file.write_bytes(b"Invalid")
    settings = desktop_settings(service.folder)
    settings.setValue("browse/race", "Zerg")
    before = practice_state(service)
    with opened(app, service) as w:
        assert w.browsing.empty.isVisible() and "Could not read" in w.browsing.message.text()
        w.discover_tab.click()
        assert w.discover.blank.isVisible() and "Cannot read" in w.discover.blank.text()
        w.library_tab.click()
        click_race(w.sidebar, "Terran")
        assert w.detail.isVisible() and w.list.count() == 1
        assert practice_state(service) == before and file.read_bytes() == b"Invalid"


def test_empty_profile_restart_and_guide_keep_their_own_scope(app, service):
    with opened(app, service) as w:
        w.discover_tab.click()
        assert w.discover.event_picker.currentData() == "hsc28"
        assert not w.discover.browse.active
    with opened(app, service) as w:
        w.discover_tab.click()
        d = w.discover
        assert d.fetch.isVisible() and not d.rows
        click_race(d.sidebar, "Zerg")
        wait_until(lambda: not d.browse.cancel)
        assert d.browse.active and d.blank.isVisible() and not d.fetch.isVisible()
        d.search.setText("My Zerg filter")
        d.find_tank_drop()
        assert w.browsing.terran and not d.browse.active and d.search.text() == TANK_NAME
        assert d.guided_id is not None
        click_race(d.sidebar, "Zerg")
        assert d.search.text() == "My Zerg filter" and not d.rows and not d.fetch.isVisible()
        assert service.active == service.selected == 1


def test_local_pngs_are_preferred_without_modifying_gameplay_pack(app, tmp_path):
    image = QImage(32, 32, QImage.Format_ARGB32)
    image.fill(QColor("#bb4855"))
    assert image.save(str(tmp_path / "btn-unit-protoss-adept.png"))
    base = Pack(str(tmp_path))
    art = BrowseArt(base, "Protoss")
    assert not art.icon("Adept").isNull() and not art.fallbacks
    assert not art.icon("Oracle").isNull() and art.fallbacks == {"Oracle"}
    assert "Adept" not in base.images and "Oracle" not in base.images


def test_installed_icons_require_both_index_and_record_checksum(tmp_path, app, monkeypatch):
    art = installed_icons
    content = b"example compressed icon"
    prefix = b"x" * 9
    header = bytearray(40)
    header[8] = 7
    header[12:16] = bytes((4, 5, 9, 30))
    header[32:36] = art.ENTRY.size.to_bytes(4, "little")
    address = ((3 << 30) + 100).to_bytes(5, "big")
    record = art.ENTRY.pack(prefix, address, 30 + len(content))
    file = tmp_path / "test.idx"
    file.write_bytes(header + record)
    monkeypatch.setattr(art, "PINS", {"Adept": f"{prefix.hex()} {sha256(content).hexdigest()}"})
    received = []

    def decode(data):
        received.append(data)
        icon = QImage(32, 32, QImage.Format_ARGB32)
        icon.fill(QColor("#4890bb"))
        return icon

    monkeypatch.setattr(art, "decode", decode)
    assert not art.read_icons(None, lambda: False)
    assert not art.read_icons(tmp_path, lambda: False)
    archive = tmp_path / "data.003"
    archive.write_bytes(bytes(130) + content[::-1])
    assert not art.read_icons(tmp_path, lambda: False)
    archive.write_bytes(bytes(130) + content)
    assert not art.read_icons(tmp_path, lambda: True)
    assert not received
    recovered = art.read_icons(tmp_path, lambda: False)
    assert received == [content]
    assert recovered["Adept"].pixelColor(0, 0).name() == "#4890bb"
    file.write_bytes(header + record[:-1])
    assert not art.read_icons(tmp_path, lambda: False)
    user = QImage(24, 24, QImage.Format_ARGB32)
    user.fill(QColor("#12ccdd"))
    assert user.save(str(tmp_path / "adept.png"))
    selection = BrowseArt(Pack(str(tmp_path)), "Protoss", recovered)
    selection.prepare("Adept")
    assert selection.pack.images["Adept"].pixelColor(0, 0).name() == "#12ccdd"
