"""Presets change a match's practice target without changing the saved library."""

import json
import sqlite3
from contextlib import closing

import pytest
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QImage, QMouseEvent
from PySide6.QtTest import QTest

from companion.app import unsaved
from companion.maps import ALL_MAPS, DEFAULT, GROUPS, LADDER_MAPS, Presets, identify_map, matchup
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


@pytest.fixture
def configured(service):
    s = service
    for name in ("Fallback", "Global", "Local", "Alternative"):
        s.save(s.get(1).model_copy(update={"name": name}), select_saved=False)
    cfg = Presets()
    cfg.replace(ALL_MAPS, DEFAULT, [2])
    cfg.replace(ALL_MAPS, "TvZ", [3, 5])
    cfg.replace(MAP, "TvZ", [4, 5])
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


def test_title_must_match_one_whole_map():
    for name in LADDER_MAPS:
        assert identify_map(name) == name
        assert identify_map(name.upper().removesuffix(" LE")) == name
    assert identify_map("At Eternity’s Edge LE") == LADDER_MAPS[0]
    assert identify_map("Loading\nWASHOUT   le\nOther") == "Washout LE"
    for text in (
        "Old Sun",
        "XBlackrock LE",
        "Rainfall LE\nLockdown LE",
        "Team",
        "Blackrock Gaming",
        "",
    ):
        assert not identify_map(text)


def test_options_survive_restart_rename_and_delete(configured):
    s = configured
    cfg = s.presets.model_copy(deep=True)
    cfg.replace(MAP, "TvP", [4, 4, 99])
    cfg.read_title = True
    s.set_presets(cfg)
    s.patch(4, {"name": "My opening"})
    db = s.folder / "library.sqlite"
    other = Service(db)
    try:
        assert other.presets.entries(MAP, "TvP") == [4] and other.presets.read_title
        assert other.get(4).name == "My opening"
        assert other.active == other.selected == 1
        other.delete(4)
    finally:
        other.engine.dispose()
    again = Service(db)
    try:
        assert not again.presets.entries(MAP, "TvP")
        assert again.presets.entries(MAP, "TvZ") == [5]
        assert again.presets.entries(ALL_MAPS, "TvZ") == [3, 5]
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


def test_loading_auto_fallback_and_mismatched_map(configured):
    s = configured
    assert report(s, 0, (), LOADING)["id"] == 2
    assert report(s, 0, screens=LOADING)["id"] == 3
    assert report(s, 0, screens=LOADING, arena=MAP)["id"] == 4
    assert report(s, 1)["id"] == 4
    # Editing during a match never rewrites the selected default in the current game.
    cfg = s.presets.model_copy(deep=True)
    cfg.replace(MAP, "TvZ", [5, 4])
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
    assert s.active == s.selected == 1 and s.presets.entries(ALL_MAPS, DEFAULT) == [2]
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
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.visualItemRect(item).center())


def drag(source, index, target, at=None, control=False):
    key = source.item(index).data(Qt.UserRole)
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
            pt, Qt.CopyAction, mime, Qt.LeftButton, Qt.ControlModifier if control else Qt.NoModifier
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
    assert page.backlog.count() == 5 and len(page.lists) == 5
    assert all(isinstance(v, OpeningList) for v in page.lists.values())
    page.tag.setCurrentText("Harass")
    assert page.backlog.count() == 0
    page.tag.setCurrentText("Timing")
    page.matchup.setCurrentText("TvP")
    assert page.backlog.count() == 0
    page.matchup.setCurrentText("TvZ")
    page.search.setText("ByuN")
    page.search.setText("Alternative")
    assert page.backlog.count() == 1
    lane = page.lists["TvP"]
    drag(page.backlog, 0, lane)
    drag(page.backlog, 0, lane)
    assert s.presets.entries(ALL_MAPS, "TvP") == [5]
    assert lane.count() == 1 and not lane.item(0).icon().isNull()
    assert lane.item(0).data(OpeningCard.details)[2] == "Timing"
    assert lane.item(0).data(OpeningCard.details)[3] == (16, 2)
    assert "Third CC" in lane.item(0).toolTip() and lane.hover.interval() == 650
    assert page.backlog.count() == 1
    tvt = page.lists["TvT"]
    drag(lane, 0, tvt, control=True)
    assert lane.count() == tvt.count() == 1
    drag(tvt, 0, page.backlog)
    assert tvt.count() == 0 and len(s.builds) == 5
    z = page.lists["TvZ"]
    drag(z, 1, z, 0)
    assert s.presets.entries(ALL_MAPS, "TvZ") == [5, 3]
    assert s.active == s.selected == 1
    click(lane)
    app.processEvents()
    assert s.selected == 5 and s.active == 1
    assert w.library_tab.isChecked() and w.library.isVisible()
    assert w.list.currentItem().data(Qt.UserRole) == 5
    assert w.preview.slider.benchmark == 273527
    w.maps_tab.click()
    assert page.search.text() == "Alternative"
    assert not w.match_overlay.picker
    page.arena.setCurrentText(MAP)
    assert z.item(0).data(Qt.UserRole) == 4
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
    for group in ("", *GROUPS):
        view = page.lists[group]
        assert view.isVisible() and view.width() > 200
        assert page.rect().contains(QRect(view.mapTo(page, QPoint()), view.size()))
    page.arena.setCurrentText(MAP)
    page.test.click()
    app.processEvents()
    picker = w.match_overlay.preview
    scene = w.match_overlay.scene
    assert scene.isFullScreen() and scene.isVisible() and not unsaved(scene)
    assert scene.rect().contains(picker.geometry()) and picker.parentWidget() is scene
    assert not scene.portraits.isNull()
    picker.buttons["TvZ"].click()
    assert scene.scene == (MAP, "TvZ")
    assert picker.isVisible() and picker.list.item(0).data(Qt.UserRole) == 4
    click(picker.list, 1)
    assert not picker.isVisible() and not scene.isVisible()
    assert scene.cached is None
    assert "Alternative" in page.hint.text()
    assert w.service.snapshot() == before
    assert not w.service.clock.match


def drag_picker(app, picker, delta):
    grip = picker.title
    here = grip.rect().center()
    QTest.mousePress(grip, Qt.LeftButton, pos=here)
    move = QMouseEvent(
        QEvent.MouseMove,
        QPointF(here + delta),
        QPointF(grip.mapToGlobal(here) + delta),
        Qt.NoButton,
        Qt.LeftButton,
        Qt.NoModifier,
    )
    app.sendEvent(grip, move)
    QTest.mouseRelease(grip, Qt.LeftButton, pos=here)
    app.processEvents()


def test_picker_remembers_position_and_maps_it_to_game_client(host, configured, app, monkeypatch):
    s, w = configured, host
    before = s.snapshot()
    settings = s.settings.model_copy(deep=True)
    w.maps_tab.click()
    w.maps.test.click()
    app.processEvents()
    ctrl = w.match_overlay
    picker = ctrl.preview
    original = picker.pos()
    target = QPoint(32, 26)
    drag_picker(app, picker, target - original)
    assert picker.pos() == target
    QTest.keyClick(picker.title, Qt.Key_Down, Qt.ShiftModifier)
    QTest.keyClick(picker.title, Qt.Key_Left)
    target += QPoint(-1, 10)
    assert picker.pos() == target
    QTest.keyClick(picker.title, Qt.Key_Escape)
    app.processEvents()
    assert not ctrl.testing and s.snapshot() == before
    assert s.settings == settings
    saved = QSettings(str(s.folder / "windows.ini"), QSettings.IniFormat).value(POSITION)
    assert isinstance(saved, QPointF)
    w.maps.test.click()
    app.processEvents()
    assert picker.pos() == target
    picker.dismiss.click()
    area = QRect(-1200, 120, 1100, 650)
    monkeypatch.setattr(ctrl, "game_area", lambda: (None, area))
    report(s, 0, (), LOADING)
    w.tick()
    app.processEvents()
    live = ctrl.picker
    assert live.isVisible() and not ctrl.testing and live.isWindow()
    assert live.pos() == area.topLeft() + QPoint(
        round((area.width() - live.width()) * saved.x()),
        round((area.height() - live.height()) * saved.y()),
    )
    assert live.windowFlags() & Qt.WindowDoesNotAcceptFocus
    drag_picker(app, live, QPoint(5000, 5000))
    assert live.geometry().bottomRight() == area.bottomRight()
    live.location.click()
    assert area.contains(live.geometry()) and live.geometry().bottomRight() == area.bottomRight()
    live.close_panel()
    w.maps.test.click()
    app.processEvents()
    assert picker.geometry().bottomRight() == ctrl.scene.rect().bottomRight()
    picker.reset.click()
    assert picker.pos() == original and not picker.memory.contains(POSITION)
    picker.dismiss.click()
    assert s.settings == settings and before["active"] == s.active


def test_loading_picture_override_only_in_test_picker(host, configured, app):
    s, w = configured, host
    custom = QImage(160, 90, QImage.Format_RGB32)
    custom.fill(QColor("#316871"))
    assert custom.save(str(s.folder / "loading-preview.png"))
    w.maps_tab.click()
    w.maps.test.click()
    app.processEvents()
    scene = w.match_overlay.scene
    assert scene.grab().toImage().pixelColor(1, 1) == QColor("#316871")
    scene.reject()
    assert scene.personal.isNull() and not scene.isVisible()
    (s.folder / "loading-preview.png").write_bytes(b"invalid")
    w.maps.test.click()
    app.processEvents()
    assert scene.personal.isNull() and not scene.portraits.isNull()
    w.library_tab.click()
    assert not scene.isVisible()


def test_loading_picker_default_and_override(host, configured, app):
    w, s = host, configured
    report(s, 0, (), LOADING)
    w.tick()
    app.processEvents()
    picker = w.match_overlay.picker
    assert picker.isVisible() and picker.buttons[DEFAULT].isChecked()
    assert not w.overlay.isVisible() and s.snapshot()["id"] == 2
    picker.location.click()
    picker.map_buttons[MAP].click()
    report(s, 0, screens=LOADING)
    w.tick()
    assert picker.list.item(0).data(Qt.UserRole) == 4
    assert picker.buttons["TvZ"].isChecked()
    click(picker.list, 1)
    assert not picker.isVisible() and s.snapshot()["id"] == 5
    report(s, 1)
    w.tick()
    assert w.overlay.isVisible() and not picker.isVisible()
    assert w.current_plan[1] == 5 and s.active == 1
    w.control("companion")
    details = w.match_overlay.details
    assert details.isVisible()
    assert details.windowFlags() & Qt.WindowTransparentForInput
    assert not details.geometry().intersects(w.overlay.geometry())
    assert details.name.text() == "Alternative"
    w.tick()
    assert "Reference open" in w.status.text()
    w.control("companion")
    assert not details.isVisible()
    w.tick()
    assert "Reference open" not in w.status.text()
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
    p.buttons["TvZ"].click()
    p.choose(5)
    w.control("companion")
    assert p.isVisible() and "Alternative" in p.auto.text()
    assert p.list.currentItem().data(Qt.UserRole) == 5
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
    monkeypatch.setattr(w.match_overlay, "game_area", lambda: (None, None))
    w.tick()
    assert not p.isVisible()
