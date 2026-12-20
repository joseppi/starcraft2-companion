"""Presets change a match's practice target without changing the saved library."""

import json
import sqlite3
from concurrent.futures import Future
from contextlib import closing

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage, QMouseEvent
from PySide6.QtTest import QTest

from companion import map_title
from companion.app import unsaved
from companion.dialogs import Preferences
from companion.ladder import LADDER
from companion.maps import ALL_MAPS, DEFAULT, Presets, matchup
from companion.maps_ui import MIME
from companion.match_ui import POSITION
from companion.service import Service
from companion.sidebar import OpeningCard, OpeningList
from companion.window import Window

MAP = "Blackrock LE"
LOADING = ["ScreenLoading/ScreenLoading"]


def report(s, t, races=("Terr", "Zerg"), screens=(), arena=None, *, replay=False, now=1):
    game = {"players": [{"race": race} for race in races], "isReplay": replay, "displayTime": t}
    if arena is not None:
        game["mapName"] = arena
    s.clock.update(game, {"activeScreens": list(screens)}, now)
    return s.snapshot()


def test_use_build_goes_to_game_plan_and_promotes_only_default(host, configured, app):
    w, s = host, configured
    w.maps_tab.click()
    page = w.maps
    page.assign(MAP, "TvP", 5)
    page.search.setText("unrelated filter")
    w.show_library()
    s.control("disarm")
    s.choose(5)
    w.tick()
    w.activate.click()
    app.processEvents()
    assert page.isVisible() and page.strategy.selected == (DEFAULT, "TvZ", 5)
    assert s.active == 5 and s.presets.enabled
    assert s.presets.entries(DEFAULT, "TvZ") == [5]
    assert s.presets.entries(DEFAULT, "TvP") == [2]
    assert s.presets.entries(MAP, "TvP") == [5]
    assert s.presets.choices(MAP, "TvZ") == [4, 5]
    w.show_library()
    assert w.activate.text() == "Using as default"
    assert w.activate.toolTip() == "View in Game Plan"
    w.activate.click()
    app.processEvents()
    assert s.presets.entries(DEFAULT, "TvZ") == [5]
    w.show_library()
    s.choose(1)
    w.tick()
    assert w.activate.text() == "Use this Build Order"
    assert w.help.text() == "Active · Alternative"
    assert "Alternative" not in w.status.text()
    reopened = Service(s.folder / "library.sqlite")
    try:
        assert reopened.active == 5 and reopened.presets == s.presets
    finally:
        reopened.engine.dispose()


def test_assigned_default_matches_library_status_without_replacing_active_match(host, configured):
    s = configured
    s.choose(1)
    host.tick()
    assert host.help.text() == "Active · Fallback"
    host.maps_tab.click()
    host.maps.assign(DEFAULT, "TvZ", 5)
    host.show_library()
    host.tick()
    assert host.help.text() == "Active · Fallback"
    assert report(s, 1, arena=MAP)["id"] == 5
    host.tick()
    assert host.help.text() == "Active · Alternative"


def test_use_default_respects_choice_match_and_manual_session(configured):
    s = configured
    report(s, 0, screens=LOADING, arena=MAP)
    assert s.pick(s.clock.match, 4)
    s.use_default(5)
    assert s.snapshot()["id"] == 4
    assert report(s, 1, now=2)["id"] == 4
    s.use_default(2)
    assert s.snapshot()["id"] == 4 and s.active == 2
    s.control("start", 3)
    s.use_default(5)
    assert s.snapshot()["id"] == 3 and s.snapshot()["manual"]
    s.control("auto")
    assert report(s, 0, screens=LOADING, arena=MAP)["id"] == 5
    assert s.pick(s.clock.match, 1) and s.snapshot()["id"] == 1


@pytest.fixture
def configured(service):
    s = service
    for name in ("Fallback", "Global", "Local", "Alternative"):
        s.save(s.get(1).model_copy(update={"name": name}), select_saved=False)
    cfg = Presets()
    cfg.replace(DEFAULT, "TvP", [2])
    cfg.replace(DEFAULT, "TvZ", [3])
    cfg.replace(DEFAULT, "TvT", [5])
    cfg.replace(MAP, "TvZ", [4])
    s.set_presets(cfg)
    return s


@pytest.fixture
def host(app, configured):
    w = Window(configured, False)
    w.timer.stop()
    w.resize(1720, 940)
    w.show()
    app.processEvents()
    yield w
    w.shutdown()
    w.close()
    w.deleteLater()
    app.processEvents()


@pytest.mark.parametrize(
    ("races", "expected"),
    [
        (("Terr", "Prot"), "TvP"),
        (("Protoss", "Terran"), "TvP"),
        (("TErr", "Terran"), "TvT"),
        (("Zerg", "Terran"), "TvZ"),
        (("Random", "Terr"), DEFAULT),
        (("Prot", "Zerg"), DEFAULT),
        (("Terr", "Zerg", "Terr"), DEFAULT),
        (("Terr",), DEFAULT),
        ((), DEFAULT),
    ],
)
def test_matchup_is_independent_of_player_order(races, expected):
    assert matchup([{"race": r} for r in races]) == expected
    assert matchup([{"race": "Terran", "isObserver": True}, {"race": "Protoss"}]) == DEFAULT


def test_old_screen_reader_setting_is_retired_without_losing_presets(configured):
    s = configured
    path = s.folder / "library.sqlite"
    legacy = {**s.presets.model_dump(), "read_title": True}
    s.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=3")
        db.execute("UPDATE prefs SET value=? WHERE name='map_presets'", (json.dumps(legacy),))

    def saved_presets(source):
        with closing(sqlite3.connect(source)) as db:
            return json.loads(
                db.execute("SELECT value FROM prefs WHERE name='map_presets'").fetchone()[0]
            )

    for _ in range(2):
        reopened = Service(path)
        try:
            assert reopened.presets == s.presets
            assert reopened.active == s.active and reopened.selected == s.selected
            assert saved_presets(path) == s.presets.model_dump()
            assert "read_title" not in reopened.presets.model_dump()
            assert not reopened.settings.detect_loading_map
            assert report(reopened, 0, screens=LOADING, arena=MAP)["id"] == 3
        finally:
            reopened.engine.dispose()
    (backup,) = (s.folder / "backups").glob("library-v3-*.sqlite")
    assert saved_presets(backup) == legacy


def test_loading_map_option_requires_opt_in_and_apply(host, configured, app):
    settings = Preferences(host)
    settings.show()
    settings.sections.setCurrentRow(2)
    app.processEvents()
    field = settings.options["detect_loading_map"]
    assert field.isVisible() and not field.isChecked()
    field.click()
    assert settings.read_settings().detect_loading_map
    assert not configured.settings.detect_loading_map
    settings.defaults()
    assert not field.isChecked()
    field.click()
    settings.apply()
    assert configured.settings.detect_loading_map
    reopened = Service(configured.folder / "library.sqlite")
    try:
        assert reopened.settings.detect_loading_map and reopened.presets == configured.presets
    finally:
        reopened.engine.dispose()


@pytest.mark.parametrize("show_picker", [True, False])
def test_picker_and_auto_follow_recognition_even_without_revision(
    host, configured, app, monkeypatch, show_picker
):
    s = configured
    s.configure(
        s.settings.model_copy(
            update={
                "detect_loading_map": True,
                "loading_enabled": show_picker,
            }
        )
    )
    overlay = host.match_overlay
    job = Future()
    monkeypatch.setattr(host, "native", True)
    monkeypatch.setattr(overlay, "game_area", lambda: QRect(0, 0, 1920, 1080))
    monkeypatch.setattr(map_title, "game_window", lambda: 5)
    monkeypatch.setattr(map_title, "capture_title", lambda _: object())
    monkeypatch.setattr(overlay.title_reader.worker, "submit", lambda *_: job)
    before = s.revision
    state = report(s, 0, screens=LOADING)
    overlay.update_picker(state, 1)
    assert state["id"] == 3 and not s.clock.match.arena
    if show_picker:
        assert not overlay.picker.context.isVisible()
    job.set_result(MAP)
    overlay.update_picker(state, 1.1)
    app.processEvents()
    assert s.clock.match.arena == MAP and s.snapshot()["id"] == 4 and s.revision == before
    picker = overlay.picker
    if show_picker:
        assert picker.context.isVisible() and "Blackrock" in picker.context.text()
        assert "Strategy" in picker.context.text() and "Local" in picker.auto.text()
        assert [
            picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
        ] == [
            4,
            3,
        ]
        picker.buttons["TvP"].click()
        assert "Default" in picker.context.text() and s.snapshot()["id"] == 2
        picker.buttons["TvZ"].click()
        assert (
            picker.list.visualItemRect(picker.list.item(1)).bottom()
            < picker.list.viewport().height()
        )
        click(picker.list, 1)
    else:
        assert picker is None
    assert report(s, 1, now=2)["id"] == (3 if show_picker else 4)


def test_options_survive_restart_rename_and_delete(configured):
    s = configured
    cfg = s.presets.model_copy(deep=True)
    cfg.replace(MAP, "TvP", [4, 4])
    cfg.replace(DEFAULT, "TvP", [4, 4])
    s.set_presets(cfg)
    s.patch(4, {"name": "My opening"})
    db = s.folder / "library.sqlite"
    other = Service(db)
    try:
        assert other.presets.entries(MAP, "TvP") == [4]
        assert other.presets.entries(DEFAULT, "TvP") == [4]
        assert other.get(4).name == "My opening"
        assert other.active == other.selected == 1
        other.delete(4)
    finally:
        other.engine.dispose()
    again = Service(db)
    try:
        assert not again.presets.entries(MAP, "TvP")
        assert not again.presets.entries(MAP, "TvZ")
        assert again.presets.choices(MAP, "TvZ") == [3]
        assert again.presets.entries(DEFAULT, "TvZ") == [3]
    finally:
        again.engine.dispose()


def test_v1_profile_upgrade_preserves_choices_and_old_shortcuts(service):
    path = service.folder / "library.sqlite"
    service.control("disarm")
    service.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=1")
        db.execute("DELETE FROM prefs WHERE name='map_presets'")
        old = service.settings.model_dump(exclude={"companion_key"})
        old["keys"] = ["F2", "F3", "F7"]
        db.execute("UPDATE prefs SET value=? WHERE name='settings'", (json.dumps(old),))
    for _ in range(2):
        new = Service(path)
        try:
            assert new.presets == Presets()
            assert new.settings.shortcuts == ("F2", "F3", "F7", "Ctrl+Alt+Shift+C")
            assert new.selected == 1 and new.active == 0
        finally:
            new.engine.dispose()
    (backup,) = (service.folder / "backups").glob("library-v1-*.sqlite")
    with closing(sqlite3.connect(backup)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (1,)
        assert not db.execute("SELECT value FROM prefs WHERE name='map_presets'").fetchall()


def test_strategy_ignores_unrecognized_map_and_manual_choice_survives_late_reports(
    host, configured, app
):
    s = configured
    host.maps_tab.click()
    host.maps.strategy.select(MAP, "TvZ", 4)
    assert not hasattr(host.maps, "read_title")
    assert report(s, 0, (), LOADING, arena=MAP)["id"] == 2
    host.tick()
    app.processEvents()
    picker = host.match_overlay.picker
    assert picker.isVisible() and not hasattr(picker, "location")
    assert picker.buttons[DEFAULT].isChecked()
    assert report(s, 0, screens=LOADING, arena=MAP)["id"] == 3
    host.tick()
    assert picker.buttons["TvZ"].isChecked()
    assert [
        picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
    ] == [3]
    picker.buttons["TvT"].click()
    click(picker.list, 0)
    assert report(s, 0, (), now=2)["id"] == 5
    assert report(s, 0, screens=LOADING, arena="Rainfall LE", now=3)["id"] == 5
    assert report(s, 1, now=4)["id"] == 5
    assert report(s, 0, screens=LOADING, arena=MAP, now=5)["id"] == 3
    assert s.clock.match.override is None


def test_loading_auto_fallback_and_strategy_selection(host, configured):
    s = configured
    assert report(s, 0, (), LOADING)["id"] == 2
    assert report(s, 0, screens=LOADING)["id"] == 3
    host.tick()
    s.use_next_game(4, MAP, "TvZ")
    assert report(s, 0, screens=LOADING, arena=MAP)["id"] == 4
    assert report(s, 1)["id"] == 4
    # Editing during a match never rewrites the selected default in the current game.
    cfg = s.presets.model_copy(deep=True)
    cfg.replace(MAP, "TvZ", [5])
    s.set_presets(cfg)
    assert report(s, 9)["id"] == 4
    assert report(s, 10, screens=["Options"])["id"] == 4
    assert report(s, 11)["id"] == 4
    assert report(s, 11, screens=["ScreenScore/ScreenScore"])["id"] == 1
    assert not s.clock.match
    assert report(s, 0, arena="Unlisted map")["id"] == 3
    assert report(s, 1)["id"] == 3
    assert report(s, 0, ("Terr", "Random"), LOADING)["id"] == 2
    assert report(s, 1, ("Terr", "Random"))["id"] == 2
    assert report(s, 12)["id"] == 2
    assert s.selected == s.active == 1


def test_missing_player_data_is_allowed_to_arrive_late(configured):
    s = configured
    assert report(s, 0, (), LOADING)["id"] == 2
    assert report(s, 1, ("Terr",))["id"] == 2
    assert report(s, 2, ("Zerg", "Terr"))["id"] == 3
    assert report(s, 7, ("Terr", "Prot"))["id"] == 3
    assert report(s, 0, (), LOADING)["id"] == 2
    assert report(s, 1, ("Terr", "Random"))["id"] == 2
    assert report(s, 3)["id"] == 2


def test_random_reported_only_during_loading_stays_default(configured):
    s = configured
    assert report(s, 0, ("Terr", "Rand"), LOADING)["id"] == 2
    assert report(s, 0, ("Terr", "Zerg"), LOADING)["id"] == 2
    assert report(s, 1, ("Terr", "Zerg"))["id"] == 2
    assert report(s, 0, ("Terr", "Zerg"), LOADING)["id"] == 3


def test_manual_selection_stays_for_one_match_only(configured):
    s = configured
    report(s, 0, (), LOADING)
    match = s.clock.match
    assert s.pick(match, 5)
    assert report(s, 0, (), now=1.5)["id"] == 5
    assert report(s, 0, arena=MAP, now=2)["id"] == 5
    assert report(s, 1, now=3)["id"] == 5
    assert not s.pick(match, 4)
    assert report(s, 0, (), LOADING)["id"] == 2
    assert not s.pick(match, 5)
    assert report(s, 1)["id"] == 3
    assert s.active == s.selected == 1 and s.presets.entries(DEFAULT, "TvP") == [2]
    assert report(s, 0, replay=True)["id"] == 1 and not s.clock.match
    assert report(s, 0, (), LOADING)["id"] == 2
    s.clock.fail(10)
    assert s.clock.match is None


def test_preset_does_not_override_disarm_manual_or_replay(configured):
    s = configured
    assert not report(s, 10, replay=True)["visible"]
    s.control("disarm")
    assert report(s, 0, arena=MAP)["id"] == 0
    assert not report(s, 1)["visible"]
    s.control("start", 5)
    assert report(s, 0, arena=MAP)["id"] == 5
    s.control("auto")
    s.choose(1, True)
    s.set_presets(s.presets.model_copy(update={"enabled": False}))
    assert report(s, 1, arena=MAP)["id"] == 1


def click(view, index=0):
    item = view.item(index)
    view.scrollToItem(item)
    QTest.mouseClick(
        view.viewport(), Qt.MouseButton.LeftButton, pos=view.visualItemRect(item).center()
    )


def drag(source, index, target, at=None, control=False):
    key = source.item(index).data(Qt.ItemDataRole.UserRole)
    mime = QMimeData()
    mime.setData(MIME, str(key).encode())
    pt = (
        QPoint(15, target.viewport().height() - 4)
        if at is None
        else target.visualItemRect(target.item(at)).topLeft() + QPoint(12, 5)
    )
    for cls in (QDragEnterEvent, QDragMoveEvent, QDropEvent):

        class Drop(cls):
            def source(self):
                return source

        event = Drop(
            pt,
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.ControlModifier if control else Qt.KeyboardModifier.NoModifier,
        )
        if cls is QDragEnterEvent:
            target.dragEnterEvent(event)
        elif cls is QDragMoveEvent:
            target.dragMoveEvent(event)
        else:
            target.dropEvent(event)
        assert event.isAccepted()


def test_maps_filters_drop_order_and_details(host, configured, app):
    w, s = host, configured
    w.search.setText("does-not-exist")
    assert w.maps_tab.text() == "Game Plan"
    w.maps_tab.click()
    app.processEvents()
    page = w.maps
    assert page.isVisible() and not w.library.isVisible()
    assert page.backlog.count() == 5
    assert isinstance(page.backlog, OpeningList)
    page.tag.setCurrentText("Harass")
    assert page.backlog.count() == 0
    page.tag.setCurrentText("Timing")
    page.matchup.setCurrentText("TvP")
    assert page.backlog.count() == 0
    page.matchup.setCurrentText("TvZ")
    page.search.setText("ByuN")
    page.search.setText("Alternative")
    assert page.backlog.count() == 1
    assert page.backlog.item(0).data(OpeningCard.details)[2] == "Timing"
    assert page.backlog.item(0).data(OpeningCard.details)[3] == (16, 2)
    assert "Third CC" in page.backlog.item(0).toolTip() and page.backlog.hover.interval() == 650
    slot = page.strategy.slots[DEFAULT, 0]
    mime = QMimeData()
    mime.setData(MIME, b"5")
    for cls in (QDragEnterEvent, QDropEvent):

        class Drop(cls):
            def source(self):
                return page.backlog

        event = Drop(
            QPoint(9, 9),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        if cls is QDragEnterEvent:
            slot.dragEnterEvent(event)
        else:
            slot.dropEvent(event)
        assert event.isAccepted()
    assert s.presets.entries(DEFAULT, "TvP") == [5]
    assert s.active == s.selected == 1
    click(page.backlog)
    app.processEvents()
    assert s.selected == 5 and s.active == 1
    assert w.library_tab.isChecked() and w.collections[True].isVisible()
    w.maps_tab.click()
    assert page.search.text() == "Alternative"
    assert not w.match_overlay.picker
    assert page.strategy.slots[MAP, 1].primary == 4
    assert page.strategy.slots[MAP, 1].backup == 3
    assert s.clock.match is None


@pytest.mark.parametrize("size", [(900, 680), (1300, 760), (1720, 950), (3000, 1600)])
def test_responsive_map_board_and_test_picker(host, app, size):
    w = host
    before = w.service.snapshot()
    w.resize(*size)
    w.maps_tab.click()
    app.processEvents()
    page = w.maps
    assert w.size().toTuple() == size
    assert page.backlog.isVisible() and page.backlog.width() > 200
    assert page.rect().contains(QRect(page.backlog.mapTo(page, QPoint()), page.backlog.size()))
    app.processEvents()
    assert page.strategy.isVisible() and page.strategy.table.rowCount() == 9
    assert page.strategy.table.horizontalScrollBar().maximum() == 0
    settings = Preferences(w)
    settings.show()
    settings.test_loading.click()
    app.processEvents()
    picker = w.match_overlay.preview
    scene = w.match_overlay.scene
    assert scene.isFullScreen() and scene.isVisible() and not unsaved(scene)
    assert scene.rect().contains(picker.geometry()) and picker.parentWidget() is scene
    assert not scene.portraits.isNull()
    assert scene.scene == (ALL_MAPS, "TvZ")
    picker.select_group("TvT")
    assert scene.scene == (ALL_MAPS, "TvT")
    assert picker.isVisible() and picker.list.item(0).data(Qt.ItemDataRole.UserRole) == 0
    assert picker.list.count() == 1 and settings.sample.name in picker.auto.text()
    click(picker.list, 0)
    assert not picker.isVisible() and not scene.isVisible()
    assert scene.cached is None
    settings.reject()
    assert w.service.snapshot() == before
    assert not w.service.clock.match


def drag_picker(app, picker, delta):
    grip = picker.title
    here = grip.rect().center()
    QTest.mousePress(grip, Qt.MouseButton.LeftButton, pos=here)
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(here + delta),
        QPointF(grip.mapToGlobal(here) + delta),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    app.sendEvent(grip, move)
    QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=here)
    app.processEvents()


def test_picker_remembers_position_and_maps_it_to_game_client(host, configured, app, monkeypatch):
    s, w = configured, host
    before = s.snapshot()
    settings = s.settings.model_copy(deep=True)
    dialog = Preferences(w)
    dialog.show()
    dialog.test_loading.click()
    app.processEvents()
    ctrl = w.match_overlay
    picker = ctrl.preview
    original = picker.pos()
    target = QPoint(32, 26)
    drag_picker(app, picker, target - original)
    assert picker.pos() == target
    QTest.keyClick(picker.title, Qt.Key.Key_Down, Qt.KeyboardModifier.ShiftModifier)
    QTest.keyClick(picker.title, Qt.Key.Key_Left)
    target += QPoint(-1, 10)
    assert picker.pos() == target
    QTest.keyClick(picker.title, Qt.Key.Key_Escape)
    app.processEvents()
    assert not ctrl.testing and s.snapshot() == before
    assert s.settings == settings
    saved = QSettings(str(s.folder / "windows.ini"), QSettings.Format.IniFormat).value(POSITION)
    assert isinstance(saved, QPointF)
    dialog.test_loading.click()
    app.processEvents()
    assert picker.pos() == target
    picker.dismiss.click()
    dialog.reject()
    area = QRect(-1200, 120, 1100, 650)
    monkeypatch.setattr(ctrl, "game_area", lambda: area)
    report(s, 0, (), LOADING)
    w.tick()
    app.processEvents()
    live = ctrl.picker
    assert live.isVisible() and not ctrl.testing and live.isWindow()
    assert live.pos() == area.topLeft() + QPoint(
        round((area.width() - live.width()) * saved.x()),
        round((area.height() - live.height()) * saved.y()),
    )
    assert live.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    drag_picker(app, live, QPoint(5000, 5000))
    assert live.geometry().bottomRight() == area.bottomRight()
    live.buttons["TvP"].click()
    assert area.contains(live.geometry()) and live.geometry().bottomRight() == area.bottomRight()
    live.close_panel()
    dialog.show()
    dialog.test_loading.click()
    app.processEvents()
    picker = ctrl.preview
    assert picker.geometry().bottomRight() == ctrl.scene.rect().bottomRight()
    picker.reset.click()
    assert picker.pos() == original and not picker.memory.contains(POSITION)
    picker.dismiss.click()
    dialog.reject()
    assert s.settings == settings and before["active"] == s.active


def test_loading_picture_override_only_in_test_picker(host, configured, app):
    s, w = configured, host
    custom = QImage(160, 90, QImage.Format.Format_RGB32)
    custom.fill(QColor("#316871"))
    assert custom.save(str(s.folder / "loading-preview.png"))
    dialog = Preferences(w)
    dialog.show()
    dialog.test_loading.click()
    app.processEvents()
    scene = w.match_overlay.scene
    assert scene.grab().toImage().pixelColor(1, 1) == QColor("#316871")
    scene.reject()
    assert scene.personal.isNull() and not scene.isVisible()
    (s.folder / "loading-preview.png").write_bytes(b"invalid")
    dialog.test_loading.click()
    app.processEvents()
    assert scene.personal.isNull() and not scene.portraits.isNull()
    dialog.reject()
    assert not w.match_overlay.testing


def test_loading_picker_default_and_override(host, configured, app):
    w, s = host, configured
    report(s, 0, (), LOADING)
    w.tick()
    app.processEvents()
    picker = w.match_overlay.picker
    assert picker.isVisible() and picker.buttons[DEFAULT].isChecked()
    assert not w.overlay.isVisible() and s.snapshot()["id"] == 2
    s.use_next_game(4, MAP, "TvZ")
    report(s, 0, screens=LOADING)
    w.tick()
    assert [
        picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
    ] == [4, 3]
    assert picker.context.isVisible() and "Blackrock" in picker.context.text()
    assert not any(b.isVisible() for b in picker.buttons.values())
    click(picker.list, 1)
    assert not picker.isVisible() and s.snapshot()["id"] == 3
    report(s, 1)
    w.tick()
    assert w.overlay.isVisible() and not picker.isVisible()
    assert w.current_plan[1] == 3 and s.active == 1
    w.control("companion")
    assert w.overlay.isVisible() and not picker.isVisible()
    assert w.match_overlay.pending is None
    report(s, 0, screens=LOADING)
    w.tick()
    assert picker.isVisible()
    report(s, 1)
    w.tick()
    assert not picker.isVisible() and w.current_plan[1] == 3
    assert not s.clock.match.chosen


def test_manual_picker_timeout_and_focus_loss(host, configured, app, monkeypatch):
    w, s = host, configured
    now = [100]
    monkeypatch.setattr("companion.match_ui.monotonic", lambda: now[0])
    monkeypatch.setattr("companion.window.monotonic", lambda: now[0])
    w.control("companion")
    p = w.match_overlay.picker
    assert p.isVisible()
    p.buttons["TvT"].click()
    p.choose(5)
    w.control("companion")
    assert p.isVisible() and "Alternative" in p.auto.text()
    assert p.list.currentItem().data(Qt.ItemDataRole.UserRole) == 5
    p.close_panel()
    report(s, 0, (), LOADING)
    w.tick()
    assert s.snapshot()["id"] == 5 and not p.isVisible()
    report(s, 0, (), ["ScreenScore/ScreenScore"])
    w.tick()
    w.control("companion")
    assert p.isVisible()
    now[0] += 31
    w.tick()
    assert not p.isVisible() and not w.match_overlay.pending
    report(s, 0, (), LOADING)
    w.tick()
    assert p.isVisible()
    monkeypatch.setattr(w.match_overlay, "game_area", lambda: None)
    w.tick()
    assert not p.isVisible()


def test_picker_displays_detected_map_texture_and_falls_back_to_default_openings(
    host, configured, app, monkeypatch
):
    w, s = host, configured
    preview_path = s.folder / "map-previews" / f"v1-{LADDER[MAP]}.png"
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    img = QImage(160, 160, QImage.Format.Format_RGB32)
    img.fill(QColor("#2c5e8a"))
    img.setText(
        "melee",
        json.dumps({"width": 152, "height": 152, "spawns": 2, "towers": 2, "air": "148"}),
    )
    assert img.save(str(preview_path), "PNG")

    s.configure(s.settings.model_copy(update={"detect_loading_map": True}))
    monkeypatch.setattr(w.match_overlay, "game_area", lambda: QRect(0, 0, 1920, 1080))

    # No map detected yet -> map texture hidden, Default TvZ build order (Global, id 3) shown.
    report(s, 0, ("Terr", "Zerg"), LOADING)
    w.tick()
    app.processEvents()
    picker = w.match_overlay.picker
    assert picker.isVisible()
    assert not picker.map_preview.isVisible()
    assert [
        picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
    ] == [3]

    # Map detected with Strategy TvZ build order -> map texture visible, Local (id 4) on top.
    s.clock.match.arena = MAP
    w.tick()
    app.processEvents()
    assert picker.map_preview.isVisible()
    assert picker.map_preview.image is not None
    assert "Blackrock" in picker.context.text()
    assert "Strategy" in picker.context.text()
    assert [
        picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
    ] == [4, 3]

    # Switch to TvP (no Strategy override on Blackrock LE) -> map texture stays, Default TvP (id 2) shown.
    picker.buttons["TvP"].click()
    app.processEvents()
    assert picker.map_preview.isVisible()
    assert "Default" in picker.context.text()
    assert [
        picker.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(picker.list.count())
    ] == [2]
