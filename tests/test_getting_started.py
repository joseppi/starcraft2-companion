"""Getting Started uses actual desktop actions with a disposable profile."""

from time import monotonic

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QScrollArea

from companion.app import open_profile, unsaved
from companion.dialogs import Preferences
from companion.getting_started import (
    CLOSE_BELOW,
    DEFAULT_WIDTH,
    MIN_WIDTH,
    GuideCue,
    is_tank_drop,
)
from companion.maps import DEFAULT, GROUPS, LADDER_MAPS
from companion.service import Service
from companion.window import Window


@pytest.fixture
def desktop(tmp_path, app):
    windows = []

    def launch(width=1640, height=960):
        service = open_profile(tmp_path)
        w = Window(service, False)
        windows.append(w)
        w.timer.stop()
        w.resize(width, height)
        w.show()
        app.processEvents()
        return w

    yield launch
    for w in windows:
        w.shutdown()
        w.close()
        w.service.engine.dispose()
        w.deleteLater()
    app.processEvents()


def select_tank(w):
    w.show_discover(find_tank=True)
    d = w.discover
    assert d.list.count() == 1 and d.current is None
    d.list.setCurrentRow(0)
    assert is_tank_drop(d.current)
    d.add.click()
    assert w.collections[True].isVisible() and is_tank_drop(w.service.get(w.service.selected))
    return w.service.selected


def drag(guide, width, *, back=None):
    handle = guide.handle
    start = handle.rect().center()
    anchor = handle.mapToGlobal(start)
    before = guide.panel.width()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
    for target in [width] if back is None else [width, back]:
        dest = anchor + QPoint(before - target, 0)
        QTest.mouseMove(handle, handle.mapFromGlobal(dest))
        assert guide.enabled
        if target < CLOSE_BELOW:
            assert guide.release.isVisible() and "Release" in guide.release.text()
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=handle.mapFromGlobal(dest))


def test_drag_preview_cancel_threshold_and_restart(desktop, app):
    w = desktop()
    g = w.guide
    assert g.enabled and g.panel.width() == DEFAULT_WIDTH and g.panel.isVisible()
    assert w.service.active == w.service.selected == 1 and not g.done
    select_tank(w)
    assert g.done == {"find"}
    drag(g, 396)
    assert g.preferred == g.panel.width() == 396
    drag(g, CLOSE_BELOW - 1, back=310)
    assert g.enabled and not g.release.isVisible() and g.panel.width() == 310
    drag(g, CLOSE_BELOW)
    assert g.enabled and g.panel.width() == MIN_WIDTH
    drag(g, 348)
    drag(g, CLOSE_BELOW - 1)
    app.processEvents()
    assert not g.enabled and not g.panel.isVisible() and not g.handle.isVisible()
    assert w.collections[True].width() == g.width()
    w.hide()
    w = desktop()
    g = w.guide
    assert not g.enabled and g.done == {"find"}
    p = Preferences(w)
    p.show_guide.click()
    assert unsaved(p)
    p.reject()
    assert not g.enabled
    p = Preferences(w)
    p.show_guide.click()
    p.apply()
    assert g.panel.width() == 348 and g.panel.isVisible()
    QTest.mouseDClick(g.handle, Qt.MouseButton.LeftButton)
    assert g.panel.width() == DEFAULT_WIDTH
    QTest.keyClick(g.handle, Qt.Key.Key_Left)
    assert g.panel.width() == DEFAULT_WIDTH + 16
    QTest.keyClick(g.handle, Qt.Key.Key_Home)
    assert g.panel.width() == DEFAULT_WIDTH
    g.dismiss.click()
    assert not g.enabled and g.done == {"find"}
    w.hide()
    assert not desktop().guide.enabled


def test_first_launch_opens_compact_guide_once_and_reveals_discover(desktop, app):
    w = desktop(900, 680)
    g = w.guide
    assert g.compact and g.toggle.isChecked() and g.panel.isVisible()
    g.shortcuts["find"].click()
    finish_route(w, w.discover_tab)
    app.processEvents()
    assert w.collections[False].isVisible() and not g.panel.isVisible()
    w.hide()
    w.show()
    app.processEvents()
    assert not g.panel.isVisible() and g.enabled
    g.toggle.click()
    assert g.panel.isVisible()


def test_compact_drawer_never_disables_or_overwrites_width(desktop, app):
    w = desktop()
    g = w.guide
    drag(g, 386)
    for width in (1140, 900):
        w.resize(width, 680)
        app.processEvents()
        assert g.enabled and g.preferred == 386
    assert g.toggle.isVisible() and not g.panel.isVisible()
    g.toggle.click()
    assert g.panel.isVisible() and g.panel.width() == 386
    g.toggle.click()
    assert g.enabled and not g.panel.isVisible()
    for width, height in ((1920, 1080), (2560, 1440), (3840, 2160)):
        w.resize(width, height)
        app.processEvents()
        assert g.panel.width() == 386 and g.panel.isVisible()
        assert g.content.geometry().right() < g.handle.x() < g.panel.x()
        assert g.panel.geometry().right() == g.width() - 1
        assert g.panel.geometry().contains(g.dismiss.mapTo(g, g.dismiss.rect().center()))


def test_minimum_width_leaves_room_for_both_sections(desktop, app):
    w = desktop()
    w.resize(1140, 680)
    g = w.guide
    g.resize_panel(MIN_WIDTH)
    g.sections[1][2].click()
    app.processEvents()
    scroll = g.panel.findChild(QScrollArea)
    assert g.panel.isVisible() and scroll.verticalScrollBar().isVisible()
    assert scroll.horizontalScrollBar().maximum() == 0
    for _, _, header in g.sections:
        assert header.fontMetrics().horizontalAdvance(header.text()) < header.width()
    scroll.ensureWidgetVisible(g.rows["practice"][0])
    assert scroll.verticalScrollBar().value() > 0
    for key in g.shortcuts:
        name = g.rows[key][2]
        assert name.height() >= name.heightForWidth(name.width())


def finish_route(w, target):
    cue = GuideCue.current(w)
    if cue and not cue.spotlight:
        assert cue.target is target
        cue.animation.setCurrentTime(cue.animation.duration())


def check_landing(host, target):
    """The ball stays on the highlighted edge, leaving the label and hit area clear."""
    cue = GuideCue.current(host)
    assert cue.target is target and cue.spotlight
    if cue.motion:
        assert cue.travel > 0
    if cue.index is not None:
        area = target.visualRect(cue.index).adjusted(0, 1, -5, -6)
        target = target.viewport()
    else:
        area = target.rect()
    center = target.mapTo(host, area.center())
    assert host.childAt(center) is target
    cue.animation.setCurrentTime(cue.travel + 600)
    frame = cue.grab().toImage()
    scale = cue.devicePixelRatioF()
    assert frame.pixelColor(center * scale).alpha() == 0
    for x in (area.left() + 4, area.right() - 4):
        point = QPoint(x, area.center().y())
        location = target.mapTo(host, point)
        if frame.pixelColor(location * scale).name() == "#ffcf66":
            assert host.childAt(location) is target
            return point
    pytest.fail("No gold ball inside the highlighted control")


def test_existing_profile_can_find_and_readd_a_deleted_opening(desktop):
    w = desktop()
    s = w.service
    tank = select_tank(w)
    s.delete(tank)
    w.tick()
    w.guide.reset()
    assert not w.guide.shortcuts["default"].isEnabled()
    assert select_tank(w) != tank
    assert w.guide.done == {"find"} and s.active == 1 and len(s.builds) == 2


@pytest.mark.parametrize("key", ["overlay", "picker"])
def test_shortcuts_highlight_without_starting_preview(desktop, app, monkeypatch, key):
    w = desktop()
    guide = w.guide
    opened = []

    def inspect(dialog):
        dialog.show()
        app.processEvents()
        target = dialog.test if key == "overlay" else dialog.test_loading
        cue = GuideCue.current(dialog)
        assert cue.isVisible() and cue.target is target and target.isVisible()
        assert cue.source is dialog.sections
        pos = check_landing(dialog, target)
        assert cue.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert dialog.focusWidget() is target
        assert not w.trial and not w.match_overlay.testing and not guide.done
        opened.append(key)
        if len(opened) > 1:
            QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=pos)
            assert guide.done == {key}
        dialog.reject()
        return 0

    monkeypatch.setattr(Preferences, "exec", inspect)
    for attempt in range(2):
        QTest.mouseClick(guide.shortcuts[key], Qt.MouseButton.LeftButton)
        cue = GuideCue.current(w)
        if cue:
            assert cue.source is guide.shortcuts[key] and cue.target is w.settings
            cue.animation.setCurrentTime(cue.animation.duration())
        assert len(opened) == attempt + 1 and GuideCue.current(w) is None
    assert guide.done == {key} and not w.trial and not w.match_overlay.testing


def test_closing_guide_cancels_pending_navigation(desktop, monkeypatch):
    w = desktop()
    calls = []
    monkeypatch.setattr(w, "preferences", calls.append)
    w.guide.shortcuts["overlay"].click()
    cue = GuideCue.current(w)
    w.guide.dismiss.click()
    assert cue.isHidden() and not calls and not w.guide.done


def test_getting_started_stays_accessible_at_every_text_size(app, service):
    w = Window(service, False)
    w.timer.stop()
    try:
        w.show()
        w.guide.dismiss.click()
        for scale in (90, 100, 110, 120):
            w.set_text_size(scale)
            for width in (900, 980, 1010, 1100, 1230):
                w.resize(width, 820)
                app.processEvents()
                for control in (w.guide.toggle, w.settings, w.import_button, *w.nav.buttons()):
                    assert control.isVisible() and control.width() >= control.sizeHint().width()
            dialog = Preferences(w)
            dialog.show()
            app.processEvents()
            tab = dialog.tabs.tabBar()
            assert tab.sizeHint().width() <= tab.width()
            QTest.mouseClick(
                tab, Qt.MouseButton.LeftButton, pos=tab.tabRect(tab.count() - 1).center()
            )
            assert dialog.show_guide.isVisible() and dialog.guide_page.status.text() == "Off"
            dialog.reject()
        w.guide.toggle.click()
        assert w.guide.panel.isVisible() and w.guide.enabled
        w.guide.complete("find")
        w.guide.toggle.click()
        assert not w.guide.enabled and w.guide.toggle.isVisible()
        w.guide.toggle.click()
        assert w.guide.panel.isVisible() and w.guide.done == {"find"}
    finally:
        w.shutdown()
        w.close()


def test_guide_settings_preview_and_undo_before_apply(desktop, app):
    w = desktop()
    select_tank(w)
    p = Preferences(w)
    page = p.guide_page
    p.tabs.setCurrentWidget(page)
    p.show()
    app.processEvents()
    assert page.total.text() == "1 of 10" and page.next_goal.text().startswith("Use ")
    page.reset.click()
    assert page.total.text() == "0 of 10" and page.next_goal.text().startswith("Add ")
    assert w.guide.done == {"find"}
    page.reset.click()
    assert page.total.text() == "1 of 10" and not unsaved(p)
    page.switch.click()
    assert page.status.text() == "Off" and unsaved(p)
    p.apply_button.click()
    assert not w.guide.enabled and w.guide.done == {"find"}
    w.guide.toggle.click()
    assert w.guide.panel.isVisible() and w.guide.done == {"find"}


def test_guide_suspends_only_while_private_play_is_busy(desktop, monkeypatch):
    w = desktop()
    monkeypatch.setattr("companion.play.screen.documents", lambda: w.service.folder)
    w.show_play()
    guide = w.guide
    assert guide.panel.isVisible()
    w.play.lock(True)
    try:
        assert not guide.panel.isVisible() and not guide.toggle.isEnabled()
        assert guide.enabled and not guide.done
    finally:
        w.play.lock(False)
    assert guide.panel.isVisible() and guide.toggle.isEnabled()
    assert not guide.done


def test_existing_profile_is_opt_in_and_reset_is_transactional(tmp_path, desktop, app):
    s = Service(tmp_path / "library.sqlite")
    s.engine.dispose()
    w = desktop()
    g = w.guide
    assert not g.enabled and len(w.service.builds) == 1
    w.use_opening()
    assert not g.done
    p = Preferences(w)
    p.show_guide.click()
    p.apply()
    w.show_library()
    w.tick()
    app.processEvents()
    select_tank(w)
    assert g.done == {"find"}
    p = Preferences(w)
    p.reset_guide.click()
    assert unsaved(p)
    p.reject()
    assert g.done == {"find"}
    p = Preferences(w)
    p.reset_guide.click()
    p.apply()
    assert g.enabled and not g.done
    select_tank(w)
    assert g.done == {"find"}


def test_promote_and_assign_only_global_first_positions(desktop, app):
    w = desktop()
    g = w.guide
    w.use_opening()
    assert not g.done
    w.show_library()
    tank = select_tank(w)
    assert not is_tank_drop(w.service.get(tank).model_copy(update={"team": 2}))
    w.service.patch(tank, {"name": "My renamed build"})
    w.use_opening()
    app.processEvents()
    page = w.maps
    assert g.panel.isVisible() and g.done == {"find", "default"}
    assert w.service.presets.entries(DEFAULT, "TvT") == [tank]
    for race in GROUPS[1:]:
        page.assign(LADDER_MAPS[0], race, tank)
    assert "matchups" not in g.done
    page.assign(DEFAULT, "TvT", 1)
    assert "matchups" not in g.done
    for race in GROUPS[1:]:
        page.assign(DEFAULT, race, tank)
    assert g.done == {"find", "default", "matchups"}
    page.assign(DEFAULT, "TvT", None)
    assert "matchups" in g.done


def test_preview_application_and_manual_reset_do_not_count_as_live(desktop, app):
    w = desktop()
    g = w.guide
    select_tank(w)
    w.use_opening()
    p = Preferences(w)
    p.show()
    p.test.click()
    app.processEvents()
    assert "overlay" in g.done
    p.fields["scale"].setValue(1.25)
    p.reject()
    assert "placement" not in g.done
    p = Preferences(w)
    p.show()
    p.test_loading.click()
    app.processEvents()
    assert "picker" in g.done and w.match_overlay.testing
    w.match_overlay.preview.dismiss.click()
    p.fields["bottom"].stepUp()
    p.apply()
    assert "placement" in g.done
    w.control("reset")
    assert "practice" not in g.done
    w.control("toggle")
    w.control("reset")
    assert "practice" in g.done and "match" not in g.done


def test_only_foreground_game_with_tank_drop_counts(desktop, monkeypatch):
    w = desktop()
    s = w.service
    g = w.guide
    w.native = True
    monkeypatch.setattr("companion.window.find_game", lambda: 25)
    monkeypatch.setattr("companion.window.bounds", lambda *_: QRect(0, 0, 1920, 1080))

    def game(replay=False):
        data = {
            "displayTime": 15,
            "isReplay": replay,
            "players": [{"race": "Terr"}, {"race": "Terr"}],
        }
        s.clock.update(data, {"activeScreens": []}, monotonic())
        w.next_bounds = w.next_search = 0
        w.tick()

    game()
    assert w.overlay.isVisible() and "match" not in g.done
    w.control("auto")
    select_tank(w)
    w.use_opening()
    game(replay=True)
    assert "match" not in g.done
    monkeypatch.setattr("companion.window.bounds", lambda *_: None)
    game()
    assert not w.overlay.isVisible() and "match" not in g.done
    monkeypatch.setattr("companion.window.bounds", lambda *_: QRect(0, 0, 1920, 1080))
    game()
    assert w.overlay.isVisible() and "match" in g.done
