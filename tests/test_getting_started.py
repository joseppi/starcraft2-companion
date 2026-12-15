"""Getting Started uses actual desktop actions with a disposable profile."""

from time import monotonic

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QProxyStyle, QScrollArea, QStyle

from companion.app import open_profile, unsaved
from companion.dialogs import Preferences
from companion.getting_started import (
    CLOSE_BELOW,
    DEFAULT_WIDTH,
    MIN_WIDTH,
    GuideCue,
    is_tank_drop,
)
from companion.maps import ALL_MAPS, DEFAULT, GROUPS, LADDER_MAPS
from companion.service import Service
from companion.widgets import STYLE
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
    w.guide.shortcuts["find"].click()
    finish_route(w, w.discover_tab)
    d = w.discover
    assert d.list.count() == 1 and d.current is None
    d.list.setCurrentRow(0)
    assert is_tank_drop(d.current)
    d.add.click()
    assert w.library.isVisible() and is_tank_drop(w.service.get(w.service.selected))
    return w.service.selected


def drag(guide, width, *, back=None):
    handle = guide.handle
    start = handle.rect().center()
    anchor = handle.mapToGlobal(start)
    before = guide.panel.width()
    QTest.mousePress(handle, Qt.LeftButton, pos=start)
    for target in [width] if back is None else [width, back]:
        dest = anchor + QPoint(before - target, 0)
        QTest.mouseMove(handle, handle.mapFromGlobal(dest))
        assert guide.enabled
        if target < CLOSE_BELOW:
            assert guide.release.isVisible() and "Release" in guide.release.text()
    QTest.mouseRelease(handle, Qt.LeftButton, pos=handle.mapFromGlobal(dest))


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
    assert w.library.width() == g.width()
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
    QTest.mouseDClick(g.handle, Qt.LeftButton)
    assert g.panel.width() == DEFAULT_WIDTH
    QTest.keyClick(g.handle, Qt.Key_Left)
    assert g.panel.width() == DEFAULT_WIDTH + 16
    QTest.keyClick(g.handle, Qt.Key_Home)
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
    assert w.discover.list.count() == 1 and not g.panel.isVisible()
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
    scroll.ensureWidgetVisible(g.rows["drill"][0])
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


def test_discover_add_use_and_reopen_from_a_clean_profile(desktop, app):
    w = desktop()
    g, s = w.guide, w.service
    assert w.list.count() == 1 and not g.shortcuts["default"].isEnabled()
    assert s.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
    w.maps_tab.click()
    assert w.maps.lists[DEFAULT].count() == 1
    QTest.mouseClick(g.shortcuts["find"], Qt.LeftButton)
    finish_route(w, w.discover_tab)
    app.processEvents()
    d = w.discover
    assert w.discover_tab.isChecked() and d.sidebar.isVisible()
    assert d.search.text() == "One-Base Tank Drop"
    assert d.list.count() == 1 and d.current is None
    assert not d.compatible.isChecked()
    assert s.selected == s.active == 1 and not g.done
    cue = GuideCue.current(w)
    assert cue.target is d.list and cue.testAttribute(Qt.WA_TransparentForMouseEvents)
    assert cue.source is w.discover_tab
    pos = check_landing(w, d.list)
    QTest.mouseClick(d.list.viewport(), Qt.LeftButton, pos=pos)
    app.processEvents()
    assert is_tank_drop(d.current) and d.add.text() == "Add to Library"
    assert d.warning.isVisible() and "4.12.0" in d.warning.text()
    assert GuideCue.current(w).source is d.list and not g.done
    pos = check_landing(w, d.add)
    assert len(s.builds) == 1 and not g.shortcuts["default"].isEnabled()
    QTest.mouseClick(d.add, Qt.LeftButton, pos=pos)
    app.processEvents()
    assert w.library.isVisible() and s.selected == 2 and is_tank_drop(s.get(2))
    assert g.done == {"find"} and s.active == 1 and g.shortcuts["default"].isEnabled()
    assert s.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
    assert not d.search.text() and d.compatible.isChecked()
    assert g.rows["default"][2].text() == "Use One-Base Tank Drop"
    check_landing(w, w.activate)
    QTest.mouseClick(g.shortcuts["default"], Qt.LeftButton)
    app.processEvents()
    cue = GuideCue.current(w)
    assert cue.target is w.activate and w.activate.text() == "Use this Build Order"
    assert w.focusWidget() is w.activate
    assert g.done == {"find"} and s.active == 1
    QTest.mouseClick(w.activate, Qt.LeftButton, pos=check_landing(w, w.activate))
    assert g.done == {"find", "default"} and s.selected == s.active == 2
    assert w.maps.isVisible() and GuideCue.current(w) is None
    assert s.presets.lists == {ALL_MAPS: {DEFAULT: [2, 1]}}
    select_tank(w)
    assert len(s.builds) == 2 and s.active == 2
    w.hide()
    restored = desktop()
    assert restored.service.presets == s.presets and restored.service.active == 2
    assert restored.guide.done == {"find", "default"}


@pytest.mark.parametrize(
    "width,height,motion",
    [(1640, 960, True), (900, 680, True), (3072, 1680, True), (1640, 960, False)],
)
def test_use_cue_lands_on_button_without_changing_default(desktop, app, width, height, motion):
    class MotionStyle(QProxyStyle):
        def styleHint(self, hint, option=None, widget=None, returnData=None):
            if hint == QStyle.SH_Widget_Animate:
                return int(motion)
            return super().styleHint(hint, option, widget, returnData)

    w = desktop(width, height)
    select_tank(w)
    compact = w.guide.compact
    if compact:
        w.maps_tab.click()
        w.guide.toggle.click()
    style = MotionStyle("Fusion")
    style.setParent(w.activate)
    w.activate.setStyle(style)
    app.processEvents()
    shortcut = w.guide.shortcuts["default"]
    start = shortcut.mapTo(w, shortcut.rect().center())
    QTest.mouseClick(shortcut, Qt.LeftButton)
    app.processEvents()
    cue = GuideCue.current(w)
    assert cue.source is shortcut and cue.target is w.activate
    assert w.library.isVisible() and w.guide.panel.isHidden() == compact
    end = w.activate.mapTo(w, w.activate.rect().center())
    assert w.childAt(end) is w.activate
    cue.animation.pause()
    # The widget uses logical coordinates. A captured image uses device pixels.
    start = start * cue.devicePixelRatioF()
    end = end * cue.devicePixelRatioF()

    def frame(ms):
        cue.animation.setCurrentTime(ms)
        return cue.grab().toImage()

    if motion:
        assert cue.travel > 0
        assert frame(0).pixelColor(start).name() == "#ffcf66"
        halfway = frame(cue.travel // 2)
        assert halfway.pixelColor(start).alpha() > 112
        assert halfway.pixelColor(end).alpha() == 0
        if width == 3072:
            assert cue.travel >= 1000
    else:
        assert not cue.travel and frame(0).pixelColor(end).alpha() == 0
    held = frame(cue.travel + 400)
    assert held.pixelColor(start).alpha() > 112
    assert held.pixelColor(end).alpha() == 0
    check_landing(w, w.activate)
    cue.animation.setCurrentTime(cue.animation.duration())
    assert GuideCue.current(w) is None
    assert w.service.active == 1 and w.guide.done == {"find"}


def test_guided_search_clears_conflicts_and_reveals_collapsed_list(desktop, app):
    w = desktop()
    g = w.guide
    w.discover_tab.click()
    d = w.discover
    d.search.setText("unrelated")
    d.matchup.setCurrentText("TvZ")
    d.with_vod.click()
    d.strategy.setCurrentIndex(1)
    d.event_picker.setCurrentIndex(d.event_picker.findData("hsc28"))
    d.splitter.toggle.click()
    w.resize(900, 680)
    app.processEvents()
    g.toggle.click()
    g.shortcuts["find"].click()
    app.processEvents()
    assert g.enabled and not g.panel.isVisible() and g.toggle.isVisible()
    assert d.search.text() == "One-Base Tank Drop" and d.sidebar.isVisible()
    assert d.list.count() == 1 and not d.current and not d.with_vod.isChecked()
    assert not d.event_picker.currentIndex() and not d.strategy.currentIndex()
    assert not d.matchup.currentIndex() and not d.compatible.isChecked()
    assert GuideCue.current(w).target is d.list
    assert GuideCue.current(w).source is g.shortcuts["find"]
    check_landing(w, d.list)
    d.search.clear()
    assert GuideCue.current(w) is None and "find" not in g.done


def test_cue_tracks_controls_when_resizing_during_travel(desktop, app):
    w = desktop(1920, 1080)
    select_tank(w)
    shortcut = w.guide.shortcuts["default"]
    shortcut.click()
    cue = GuideCue.current(w)
    cue.animation.pause()
    w.resize(1350, 780)
    app.processEvents()
    assert cue.geometry() == w.rect()
    if cue.motion:
        cue.animation.setCurrentTime(0)
        start = shortcut.mapTo(w, shortcut.rect().center()) * cue.devicePixelRatioF()
        assert cue.grab().toImage().pixelColor(start).name() == "#ffcf66"
    w.resize(900, 680)
    app.processEvents()
    assert not w.guide.panel.isVisible() and GuideCue.current(w) is cue
    check_landing(w, w.activate)


def test_hiding_getting_started_stops_follow_up_cues(desktop, app):
    w = desktop()
    w.guide.shortcuts["find"].click()
    finish_route(w, w.discover_tab)
    w.guide.dismiss.click()
    w.discover.list.setCurrentRow(0)
    app.processEvents()
    assert GuideCue.current(w) is None
    w.discover.add.click()
    assert GuideCue.current(w) is None and w.service.active == 1


def test_use_finds_renamed_saved_build_and_never_targets_an_impostor(desktop, app):
    w = desktop()
    g, s = w.guide, w.service
    tank = select_tank(w)
    s.patch(tank, {"name": "My TvT build"})
    s.patch(1, {"name": "One-Base Tank Drop"})
    s.choose(1)
    w.tick()
    w.filter.setCurrentText("TvZ")
    w.star.click()
    w.tag_filters["Eco"].click()
    w.search.setText("unrelated")
    w.library.toggle.click()
    w.maps_tab.click()
    g.shortcuts["default"].click()
    finish_route(w, w.library_tab)
    app.processEvents()
    cue = GuideCue.current(w)
    assert w.sidebar.isVisible() and w.search.text() == "My TvT build"
    assert cue.target is w.list and cue.index.data(Qt.UserRole) == tank
    pos = check_landing(w, w.list)
    assert s.selected == 1 and s.active == 1 and g.done == {"find"}
    QTest.mouseClick(w.list.viewport(), Qt.LeftButton, pos=pos)
    app.processEvents()
    assert s.selected == tank and s.active == 1
    check_landing(w, w.activate)
    s.delete(tank)
    w.tick()
    assert not g.shortcuts["default"].isEnabled() and GuideCue.current(w) is None


def test_new_input_or_selection_cancels_a_cue_without_consuming_the_action(desktop, app):
    w = desktop()
    g = w.guide
    g.shortcuts["find"].click()
    finish_route(w, w.discover_tab)
    d = w.discover
    QTest.keyClick(d.search, Qt.Key_Escape)
    assert GuideCue.current(w) is None and not g.done
    g.shortcuts["find"].click()
    QTest.keyClicks(d.search, "TvZ")
    assert GuideCue.current(w) is None and "TvZ" in d.search.text()
    select_tank(w)
    g.shortcuts["default"].click()
    w.service.choose(1)
    w.tick()
    assert GuideCue.current(w) is None and g.done == {"find"}
    g.shortcuts["find"].click()
    QTest.mouseClick(w.maps_tab, Qt.LeftButton)
    assert GuideCue.current(w) is None
    assert w.maps.isVisible() and not d.isVisible()


def test_use_shortcut_preserves_an_unfinished_drill(desktop, app):
    w = desktop()
    select_tank(w)
    w.preview.recall.click()
    app.processEvents()
    drill = w.preview.drill
    w.guide.shortcuts["default"].click()
    assert GuideCue.current(w).target is drill.exit
    check_landing(w, drill.exit)
    assert w.preview.drill is drill and not drill.session.finished
    drill.exit.click()
    w.guide.shortcuts["default"].click()
    assert GuideCue.current(w).target is w.activate
    assert w.guide.done == {"find"} and w.service.active == 1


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
        assert cue.testAttribute(Qt.WA_TransparentForMouseEvents)
        assert dialog.focusWidget() is target
        assert not w.trial and not w.match_overlay.testing and not guide.done
        opened.append(key)
        if len(opened) > 1:
            QTest.mouseClick(target, Qt.LeftButton, pos=pos)
            assert guide.done == {key}
        dialog.reject()
        return 0

    monkeypatch.setattr(Preferences, "exec", inspect)
    for attempt in range(2):
        QTest.mouseClick(guide.shortcuts[key], Qt.LeftButton)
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
            w.setStyleSheet(STYLE.replace("font:14px", f"font:{round(14 * scale / 100)}px"))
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
            QTest.mouseClick(tab, Qt.LeftButton, pos=tab.tabRect(tab.count() - 1).center())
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
    assert page.total.text() == "1 of 11" and page.next_goal.text().startswith("Use ")
    page.reset.click()
    assert page.total.text() == "0 of 11" and page.next_goal.text().startswith("Find ")
    assert w.guide.done == {"find"}
    page.reset.click()
    assert page.total.text() == "1 of 11" and not unsaved(p)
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
    w.activate.click()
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
    w.activate.click()
    assert not g.done
    w.show_library()
    tank = select_tank(w)
    assert not is_tank_drop(w.service.get(tank).model_copy(update={"team": 2}))
    w.service.patch(tank, {"name": "My renamed build"})
    w.activate.click()
    app.processEvents()
    page = w.maps
    page.finish_transfer()
    assert g.panel.isVisible() and g.done == {"find", "default"}
    assert w.service.presets.entries(ALL_MAPS, DEFAULT) == [tank, 1]
    page.arena.setCurrentText(LADDER_MAPS[0])
    for race in GROUPS[1:]:
        page.transfer(tank, "", race)
    assert "matchups" not in g.done
    page.arena.setCurrentText(ALL_MAPS)
    page.transfer(1, "", "TvT")
    for race in GROUPS[1:]:
        page.transfer(tank, "", race)
    assert "matchups" not in g.done
    page.transfer(tank, "TvT", "TvT", 0)
    assert g.done == {"find", "default", "matchups"}
    page.transfer(tank, "TvT", "")
    assert "matchups" in g.done


def test_preview_application_and_manual_reset_do_not_count_as_live(desktop, app):
    w = desktop()
    g = w.guide
    select_tank(w)
    w.activate.click()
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
            "players": [{"race": "Terr"}, {"race": "Zerg"}],
        }
        s.clock.update(data, {"activeScreens": []}, monotonic())
        w.next_bounds = w.next_search = 0
        w.tick()

    game()
    assert w.overlay.isVisible() and "match" not in g.done
    w.control("auto")
    select_tank(w)
    w.activate.click()
    game(replay=True)
    assert "match" not in g.done
    monkeypatch.setattr("companion.window.bounds", lambda *_: None)
    game()
    assert not w.overlay.isVisible() and "match" not in g.done
    monkeypatch.setattr("companion.window.bounds", lambda *_: QRect(0, 0, 1920, 1080))
    game()
    assert w.overlay.isVisible() and "match" in g.done


def test_drill_requires_finishing_and_survives_restart(desktop, app):
    w = desktop()
    g = w.guide
    assert w.preview.recall.text() == "Recall"
    w.preview.recall.click()
    w.preview.drill.exit.click()
    assert "drill" not in g.done
    w.preview.recall.click()
    drill = w.preview.drill
    drill.reveal.click()
    while not drill.session.finished:
        drill.choices.buttons[drill.session.order[drill.session.index].label].click()
    assert "drill" in g.done
    w.hide()
    app.processEvents()
    restored = desktop().guide
    assert restored.enabled and restored.done == {"drill"}
