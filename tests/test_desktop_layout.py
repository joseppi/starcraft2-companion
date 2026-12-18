import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from companion.dialogs import Review
from companion.planning.catalog import TAGS
from companion.planning.production import unit_cards
from companion.planning.reference import original
from companion.sidebar import OpeningCard, OpeningList
from companion.timeline import CC_ACCENT
from companion.window import Window, WorkflowArrow


@pytest.fixture
def library(app, service):
    w = Window(service, False)
    w.show()
    app.processEvents()
    yield w
    w.shutdown()
    w.close()
    w.deleteLater()
    app.processEvents()


def test_switching_openings_keeps_rows_and_never_shows_standalone_controls(app, service):
    class Watch(QObject):
        def eventFilter(self, obj, event):
            if (
                event.type() == QEvent.Show
                and isinstance(obj, (QLabel, QPushButton, QComboBox))
                and obj.isWindow()
            ):
                flashes.append(type(obj).__name__)
            return False

    flashes = []
    for index in range(12):
        service.save(service.get(1).model_copy(update={"name": f"Opening {index:02}"}))
    watch = Watch()
    app.installEventFilter(watch)
    window = Window(service, False)
    try:
        window.show()
        app.processEvents()
        items = window.list
        items.scrollToBottom()
        app.processEvents()
        scroll = items.verticalScrollBar().value()
        assert scroll > 0
        geometry = window.geometry()
        original = items.item(0)
        target = items.item(items.count() - 2)
        key = target.data(Qt.UserRole)
        QTest.mouseClick(items.viewport(), Qt.LeftButton, pos=items.visualItemRect(target).center())
        window.tick()
        app.processEvents()
        assert service.selected == key
        assert window.geometry() == geometry
        assert items.item(0) is original
        assert items.verticalScrollBar().value() == scroll
        service.choose(1)
        window.tick()
        assert items.currentItem().data(Qt.UserRole) == 1
        window.search.setText("ByuN")
        window.search.clear()
        review = Review(window, [service.get(1), service.get(key)], 1)
        assert not flashes
        assert not window.preview.recall.isHidden()
        assert review.preview.recall.isHidden()
        assert not review.players.isHidden() and not review.copy.isHidden()
        review.reject()
    finally:
        app.removeEventFilter(watch)
        window.shutdown()
        window.close()


def test_saved_names_targets_and_clickable_icons(library, service, app):
    items = library.list
    assert isinstance(items, OpeningList)
    original = items.currentItem()
    assert original.text().endswith(service.get(1).name)
    assert not original.icon().isNull()
    summary, meta, tag, quantities, armed = original.data(OpeningCard.details)
    assert (summary, tag, quantities) == ("16 Marines + 2 Medivacs", "Timing", (16, 2))
    assert armed and meta.endswith("Ready 4:33.53") and "Automatic practice" in original.toolTip()
    assert "4:35 practice" in original.toolTip()
    assert items.visualItemRect(original).height() == OpeningCard.height <= 100
    name = "Another name " * 7
    key = service.save(service.get(1).model_copy(update={"name": name.strip()}), select_saved=False)
    library.tick()
    app.processEvents()
    target = next(items.item(i) for i in range(2) if items.item(i).data(Qt.UserRole) == key)
    assert target.text().endswith(name.strip())
    assert name.strip() in target.toolTip() and "16 × Marine  ·  2 × Medivac" in target.toolTip()
    assert target.data(OpeningCard.details)[0] == summary
    icon = items.visualItemRect(target).bottomRight() - QPoint(44, 44)
    QTest.mouseClick(items.viewport(), Qt.LeftButton, pos=icon)
    library.tick()
    assert service.selected == key and service.active == 1


@pytest.mark.parametrize("width", [254, 326, 401, 470])
@pytest.mark.parametrize("armed", [False, True])
def test_strategy_badge_follows_time_in_same_row(library, app, width, armed):
    items = OpeningList()
    items.setStyleSheet(library.styleSheet())
    items.resize(width, OpeningCard.height)
    meta = "TvP  ·  5:20"
    item = items.add_opening(
        library.pack,
        "TvP Triple Prong - TY (Maxilicious)",
        "Mines + Liberator + Tanks",
        meta,
        "Pressure",
        (("Widow Mine", 2), ("Liberator", 1), ("Siege Tank", 2), ("Medivac", 1)),
        armed=armed,
    )
    try:
        items.show()
        app.processEvents()
        image = items.viewport().grab(items.visualItemRect(item)).toImage()
        scale = image.devicePixelRatio()
        # Sample the badge's left padding just beyond the rendered time.
        font = items.font()
        font.setPixelSize(12)
        x = round((11 + QFontMetrics(font).horizontalAdvance(meta) + 11) * scale)
        y = image.height() - round(24 * scale)
        color = TAGS["Pressure"][1]
        assert image.pixelColor(x, y).name() == color
        assert (
            image.pixelColor(image.width() - round(20 * scale), round(20 * scale)).name() != color
        )
        assert ("Auto" in item.toolTip()) == armed
    finally:
        items.close()


def test_icon_strip_uses_lower_right_without_overlapping_text():
    for width in (218, 290, 365, 434, 620):
        bounds = QRect(11, 8, width, OpeningCard.height - 21)
        for title in (QRect(11, 8, 145, 20), QRect(11, 8, width, 34)):
            for count in range(1, 5):
                for footer in (60, 125, 145):
                    strip, visible = OpeningCard.icon_rect(bounds, count, footer, title, 150)
                    assert strip.bottomRight() == bounds.bottomRight()
                    assert strip.width() == visible * strip.height()
                    assert strip.left() >= bounds.left() + footer + 8
                    assert not strip.intersects(title)
                    assert visible == (3 if count == 4 and width - footer < 88 else count)
                    assert strip.height() >= 20
                    if width >= 365 and title.height() == 20 and count <= 2:
                        assert strip.height() == 72


def test_widening_sidebar_wraps_preview_units_only_if_they_fit():
    for width, height, rows in [(496, 144, 2), (445, 52, 1), (1600, 340, 1)]:
        cells = list(unit_cards(width, height, 7))
        assert len(cells) == 7
        assert len({c.y() for c in cells}) == rows
        for i, cell in enumerate(cells):
            assert QRect(0, 0, width, height).contains(cell)
            assert not any(cell.intersects(other) for other in cells[:i])
            if rows > 1:
                assert cell.width() >= 100


def test_sidebars_resize_independently_and_remember_widths(library, service, app):
    def drag(split, delta):
        handle = split.handle(1)
        start = handle.rect().center()
        width = split.sizes()[0]
        QTest.mousePress(handle, Qt.LeftButton, pos=start)
        QTest.mouseMove(handle, start + QPoint(delta, 0), delay=5)
        QTest.mouseRelease(handle, Qt.LeftButton, pos=handle.rect().center())
        app.processEvents()
        assert split.sizes()[0] == width + delta
        return width + delta

    library.resize(2200, 1150)
    app.processEvents()
    split = library.library
    default = split.sizes()[0]
    saved = drag(split, 160)
    library.resize(900, 680)
    app.processEvents()
    assert split.sizes()[0] < saved
    assert split.sizes()[0] < split.sizes()[1]
    library.resize(2200, 1150)
    app.processEvents()
    assert split.sizes()[0] == saved
    library.show_discover()
    app.processEvents()
    assert isinstance(library.discover.list, OpeningList)
    other = drag(library.discover.splitter, -110)
    library.show_library()
    app.processEvents()
    assert split.sizes()[0] == saved
    library.hide()
    restored = Window(service, False)
    try:
        restored.resize(2200, 1150)
        restored.show()
        app.processEvents()
        assert restored.library.sizes()[0] == saved
        handle = restored.library.handle(1)
        QTest.mouseDClick(handle, Qt.LeftButton, pos=handle.rect().center())
        assert restored.library.sizes()[0] == default
        restored.show_discover()
        app.processEvents()
        d = restored.discover.splitter
        assert d.sizes()[0] == other
        QTest.keyClick(d.handle(1), Qt.Key_Right)
        assert d.sizes()[0] == other + 16
        QTest.keyClick(d.handle(1), Qt.Key_Home)
        assert d.sizes()[0] == default
    finally:
        restored.shutdown()
        restored.close()


def test_preview_dividers_remember_sizes_and_reset(library, service, app):
    library.resize(1600, 1000)
    app.processEvents()

    def panes(view):
        return (view.splitter, view.lower, view.left)

    default = library.preview.splitter.sizes()
    for split, delta in zip(panes(library.preview), (-65, 35, -25), strict=True):
        handle = split.handle(1)
        start = handle.rect().center()
        vertical = split.orientation() == Qt.Vertical
        before = handle.y() if vertical else handle.x()
        QTest.mousePress(handle, Qt.LeftButton, pos=start)
        QTest.mouseMove(
            handle, start + (QPoint(0, delta) if vertical else QPoint(delta, 0)), delay=5
        )
        QTest.mouseRelease(handle, Qt.LeftButton, pos=start)
        app.processEvents()
        assert (handle.y() if vertical else handle.x()) == before + delta
    saved = [split.sizes() for split in panes(library.preview)]
    library.resize(900, 680)
    app.processEvents()
    assert min(split.sizes()) > 0
    library.hide()
    restored = Window(service, False)
    try:
        restored.resize(1600, 1000)
        restored.show()
        app.processEvents()
        split = restored.preview.splitter
        assert [pane.sizes() for pane in panes(restored.preview)] == saved
        QTest.keyClick(split.handle(1), Qt.Key_Down)
        assert split.sizes()[0] == saved[0][0] + 16
        QTest.mouseDClick(split.handle(1), Qt.LeftButton)
        assert split.sizes() == default
        assert not split.settings.contains(split.key)
    finally:
        restored.shutdown()
        restored.close()


def test_workflow_arrows_stay_between_steps_in_a_compact_window(library, app):
    library.resize(900, 680)
    steps = [library.discover_tab, library.library_tab, library.maps_tab, library.play_tab]
    arrows = sorted(library.findChildren(WorkflowArrow), key=lambda arrow: arrow.x())
    assert len(arrows) == 3
    for i, tab in enumerate(steps, 1):
        tab.click()
        app.processEvents()
        assert tab.isChecked() and tab.accessibleDescription().startswith(f"Step {i} of 4")
        for left, arrow, right in zip(steps, arrows, steps[1:]):
            assert arrow.isVisible() and arrow.focusPolicy() == Qt.NoFocus
            assert left.geometry().right() < arrow.x()
            assert arrow.geometry().right() < right.x()
            assert abs(arrow.geometry().center().y() - left.geometry().center().y()) <= 1


def test_fitting_and_collapsing_leave_fixed_navigation_and_playhead(library, service, app):
    library.resize(1430, 980)
    app.processEvents()
    p = library.preview
    p.jump_time(128)
    size = max(box.height() for _, box, *_ in p.canvas.sprites())
    p.splitter.moveSplitter(p.splitter.height() * 2 // 3, 1)
    app.processEvents()
    assert p.pan.isVisible() and p.pan.maximum()
    assert max(box.height() for _, box, *_ in p.canvas.sprites()) > size
    p.pan.setValue(p.pan.maximum())
    assert p.canvas.t == 128
    sizes = p.splitter.sizes()
    p.fit_build.click()
    app.processEvents()
    assert not p.pan.isVisible() and p.splitter.sizes() == sizes
    assert len(list(p.canvas.sprites())) == len(p.cues)
    library.library.toggle.click()
    app.processEvents()
    tabs = [library.discover_tab, library.library_tab, library.maps_tab, library.settings]
    assert all(tab.isVisible() for tab in tabs)
    assert [t.x() for t in tabs] == sorted(t.x() for t in tabs)
    library.hide()
    restored = Window(service, False)
    try:
        restored.resize(1430, 980)
        restored.show()
        app.processEvents()
        assert restored.library.rail.isVisible()
        restored.library.reopen.click()
        app.processEvents()
        assert restored.list.isVisible() and not restored.preview.pan.isVisible()
        assert restored.preview.splitter.sizes() == sizes
    finally:
        restored.shutdown()
        restored.close()


def test_tall_rows_keep_visible_selection_when_window_shrinks(library, service, app):
    for i in range(10):
        service.save(service.get(1).model_copy(update={"name": f"Row {i}"}))
    library.tick()
    items = library.list
    for size in [(2200, 1240), (900, 680)]:
        library.resize(*size)
        app.processEvents()
        assert items.viewport().rect().contains(items.visualItemRect(items.currentItem()))
    items.scrollToTop()
    library.resize(1300, 900)
    app.processEvents()
    assert items.verticalScrollBar().value() == 0


def test_window_resolution_shortcuts(library, app):
    hd, full_hd = QSize(1280, 720), QSize(1920, 1080)
    qhd, uhd = QSize(2560, 1440), QSize(3840, 2160)
    library.resize(1500, 900)
    library.preview.slider.setValue(27600)
    library.search.setFocus()
    QTest.keyClick(library.search, Qt.Key_Down, Qt.ControlModifier | Qt.ShiftModifier)
    assert library.size() == QSize(1500, 900)
    for key, steps in (
        (Qt.Key_Down, [hd, hd]),
        (Qt.Key_Up, [full_hd, qhd, uhd, uhd]),
        (Qt.Key_Down, [qhd, full_hd, hd]),
    ):
        for size in steps:
            QTest.keyClick(library.search, key, Qt.ControlModifier)
            app.processEvents()
            assert library.size() == size
            assert library.preview.slider.value() == 27600


def test_resolution_shortcut_restores_a_maximized_window(library, app):
    library.resize(1920, 1080)
    library.showMaximized()
    app.processEvents()
    # The maximized window on Qt's 800 × 800 test display has less area than 720p.
    QTest.keyClick(library, Qt.Key_Up, Qt.ControlModifier)
    app.processEvents()
    assert not library.isMaximized()
    assert library.size() == QSize(1280, 720)
    assert library.screen().availableGeometry().contains(library.frameGeometry().topLeft())


def test_resolution_shortcut_targets_the_active_window(library, service, app):
    library.resize(1600, 900)
    review = Review(library, [service.get(1)], 1)
    review.resize(1600, 900)
    review.setModal(True)
    review.show()
    app.processEvents()
    try:
        QTest.keyClick(review.table, Qt.Key_Up, Qt.ControlModifier)
        assert review.size() == QSize(1920, 1080)
        assert library.size() == QSize(1600, 900)
    finally:
        review.reject()


def test_windows_remember_separate_geometry(library, service, app):
    library.resize(1000, 715)
    review = Review(library, [service.get(1)], 1)
    review.resize(1090, 730)
    review.show()
    app.processEvents()
    review.reject()
    library.hide()
    other = Window(service, False)
    try:
        # The test screen is only 800 logical pixels wide. Qt clamps widths on restore.
        assert other.height() == 715
        assert Review(other, [service.get(1)], 1).height() == 730
        other.showMaximized()
        app.processEvents()
        other.hide()
        other.restore()
        assert other.isMaximized()
    finally:
        other.shutdown()
        other.close()


@pytest.mark.parametrize("size", [(2176, 1180), (3072, 1660), (3840, 2100)])
def test_expanded_preview_and_production(library, app, size):
    library.resize(*size)
    app.processEvents()
    preview = library.preview
    grid, canvas = preview.overview, preview.canvas
    assert not grid.isVisible()
    assert preview.production.isVisible()
    assert canvas.ruler and not library.overlay.ruler
    assert len(list(canvas.sprites())) == len(canvas.plan)
    rect = next(r for c, r, _ in canvas.sprites() if c is preview.cues[8])
    QTest.mouseClick(canvas, Qt.LeftButton, pos=rect.center().toPoint())
    assert preview.focus_cue is preview.cues[8]
    head, _ = canvas.axis()
    rect = next(r for cue, r, _ in canvas.sprites() if cue is preview.focus_cue)
    assert rect.left() == pytest.approx(head)
    assert canvas.hit(rect.center()) is preview.focus_cue
    library.goal.click()
    assert preview.production.alive["Marine"] == 16
    assert preview.history.counts == [18, 4, 13, 4, 0, 2]
    b = library.service.get(1)
    b.cues[1].at += 1
    preview.load(b, library.pack, library.service.settings)
    app.processEvents()
    assert not preview.production.isVisible() and not preview.production.alive
    assert not preview.history.isVisible() and not preview.history.rows
    assert grid.isVisible() and grid.bar.maximum() == 0
    for i, cue in enumerate(preview.cues):
        assert grid.index_at(grid.rect_for(i).center()) == i
        assert grid.items[i].supply == cue.supply
    library.resize(1050, 740)
    app.processEvents()
    assert grid.isVisible() and canvas.width() == preview.width()


def test_inline_reflow_keeps_replay_time(library, app):
    library.resize(2400, 1340)
    app.processEvents()
    library.goal.click()
    assert library.preview.production.isVisible()
    assert not library.preview.overview.isVisible()
    assert library.preview.production.alive["SCV"] == 34
    library.resize(1100, 745)
    app.processEvents()
    assert library.preview.slider.value() == 273527
    assert "4:33.53" in library.goal.text()


def test_command_center_starts_are_distinct_from_upgrades(library, app):
    build = library.service.get(1)
    library.resize(1900, 1000)
    p = library.preview
    p.load(original(), library.pack, library.service.settings, inspect_only=True)
    app.processEvents()
    c = p.canvas
    bases = [cue for cue in p.cues if cue.structure == "Command Center"]
    assert c.expansions == {id(bases[0]): 2, id(bases[1]): 3}
    assert len(p.slider.expansion_marks) == 2
    for i, cue in enumerate(bases):
        rect = next(r for item, r, _ in c.sprites() if item is cue)
        point = rect.center().toPoint()
        point.setY(round(rect.bottom() + 2))
        QTest.mouseClick(c, Qt.LeftButton, pos=point)
        assert p.focus_cue is cue
        assert f"Command Center #{i + 2} starts" in p.info.text()
        p.jump_time(0)
        tick = p.slider.rect().bottomLeft()
        tick.setX(p.slider.goal_x(p.slider.expansion_marks[i]))
        QTest.mouseClick(p.slider, Qt.LeftButton, pos=tick)
        assert 0 <= c.t - cue.at < 0.001
    library.overlay.load(build, library.pack, library.service.settings)
    assert not library.overlay.expansions
    review = Review(library, [build], 1)
    index = next(i for i, item in enumerate(build.cues) if item.structure == "Command Center")
    cell = review.table.item(index, 3)
    assert cell.text() == "Command Center #2"
    assert cell.foreground().color().name() == CC_ACCENT
    review.table.item(index, 0).setCheckState(Qt.Unchecked)
    assert not review.preview.canvas.expansions
    assert cell.text() == "Command Center"
    review.reject()


def test_shared_sections_and_timeline_targets(library, app):
    library.resize(1600, 1000)
    app.processEvents()
    preview = library.preview
    assert (
        preview.units_section.isVisible()
        and preview.units_section.accessibleName() == "Units alive"
    )
    assert preview.history_section.isVisible()
    assert preview.history_section.accessibleName() == "Production history"
    assert preview.canvas.geometry().bottom() < preview.lower.y()
    assert preview.left.geometry().right() < preview.right.x()
    assert preview.slider.geometry().bottom() < preview.lower.y()
    assert preview.units_section.geometry().bottom() < preview.practice.y()
    assert preview.markers.geometry().bottom() + 1 == preview.canvas.y()
    primary = preview.markers.primary
    assert "16 Marines + 2 Medivacs" in primary.text() and "4:33.53" in primary.text()
    assert primary.property("markerColor") == "#ffc454"
    primary.click()
    assert preview.slider.value() == 273527
    assert preview.production.alive["Marine"] == 16
    assert preview.history.counts[:2] == [18, 4]
    library.resize(900, 680)
    app.processEvents()
    assert preview.canvas.geometry().bottom() < preview.slider.y()
    assert preview.markers.rect().contains(primary.geometry())
