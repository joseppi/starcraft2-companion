"""Interaction regressions for the two desktop-only placement tests."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from companion.app import unsaved
from companion.dialogs import Preferences
from companion.maps import Match
from companion.match_ui import POSITION, Picker, reference_rect
from companion.transforms import (
    GAME_IMAGE,
    LOADING_IMAGE,
    PICKER_SCALE,
    REFERENCE,
    image_rect,
    read_view,
)
from companion.window import Window


@pytest.fixture
def host(app, service):
    w = Window(service, False)
    w.timer.stop()
    w.show()
    app.processEvents()
    yield w
    w.shutdown()
    w.close()
    w.deleteLater()
    app.processEvents()


def drag(box, delta, corner=None):
    local = corner if corner is not None else box.rect().center()
    start = box.mapToGlobal(local)
    QTest.mousePress(box, Qt.LeftButton, pos=local)
    for offset in (delta * 0.5, delta):
        end = start + offset
        event = QMouseEvent(
            QEvent.MouseMove,
            QPointF(box.mapFromGlobal(end)),
            QPointF(end),
            Qt.NoButton,
            Qt.LeftButton,
            Qt.NoModifier,
        )
        QApplication.sendEvent(box, event)
    QTest.mouseRelease(box, Qt.LeftButton, pos=box.mapFromGlobal(start + delta))


@pytest.mark.parametrize(("x", "y"), [(-1, -1), (-1, 1), (1, -1), (1, 1)])
def test_picker_corners_scale_contents_and_survive_reopen(host, app, x, y):
    w = host
    before = w.service.snapshot()
    dialog = Preferences(w)
    dialog.show()
    dialog.test_loading.click()
    app.processEvents()
    ctrl = w.match_overlay
    q = ctrl.preview
    original = q.geometry()
    drag(q.title, q.area.center() - q.geometry().center())
    old = q.geometry()
    initial_font = q.title.font().pixelSize()
    row = q.list.visualItemRect(q.list.item(0)).height()
    hit = QPoint(6 if x < 0 else q.width() - 6, 6 if y < 0 else q.height() - 6)
    drag(q.gizmo, QPoint(88 * x, 56 * y), hit)
    app.processEvents()
    new = q.geometry()
    assert new.width() > old.width() and new.height() > old.height()
    assert (
        q.title.font().pixelSize() > initial_font
        and q.list.visualItemRect(q.list.item(0)).height() > row
    )
    assert q.area.contains(new)
    assert abs((old.left() - new.left()) if x > 0 else (old.right() - new.right())) <= 1
    assert abs((old.top() - new.top()) if y > 0 else (old.bottom() - new.bottom())) <= 1
    assert q.memory.contains(PICKER_SCALE)
    q.dismiss.click()
    dialog.test_loading.click()
    app.processEvents()
    assert q.geometry() == new
    q.reset.click()
    assert q.geometry() == original and not q.memory.contains(PICKER_SCALE)
    assert not q.memory.contains(POSITION)
    drag(q.note, QPoint(-92, 67))
    assert q.pos() != original.topLeft()
    QTest.mouseDClick(q.title, Qt.LeftButton)
    assert q.geometry() == original and not q.memory.contains(POSITION)
    q.dismiss.click()
    dialog.reject()
    assert w.service.snapshot() == before


def test_picker_legacy_anchor_and_small_game_window(host, app):
    w = host
    memory = w.geometry_memory.settings
    memory.setValue(POSITION, QPointF(1, 1))
    live = Picker(w, lambda *_: None)
    try:
        area = QRect(0, 0, 3072, 1728)
        live.display(Match(), area)
        app.processEvents()
        assert live.width() > 436 and live.geometry().bottomRight() == area.bottomRight()
        assert not hasattr(live, "gizmo") and not memory.contains(PICKER_SCALE)
        # A new process reads numeric INI values as strings.
        memory.setValue(PICKER_SCALE, "2.4")
        small = QRect(-450, 60, 420, 400)
        live.display(Match(), small)
        for _ in range(2):
            live.location.click()
            app.processEvents()
            assert small.contains(live.geometry())
        assert float(memory.value(PICKER_SCALE)) == 2.4
        live.display(Match(), area)
        assert live.width() == round(436 * 2.4)
        live.hide()
        memory.remove(PICKER_SCALE)
        live.display(Match(), area)
        assert live.width() == round(436 * 1.5)
    finally:
        live.close()
        live.deleteLater()


def test_loading_image_has_its_own_saved_transform(host, app):
    w = host
    dialog = Preferences(w)
    dialog.show()
    dialog.test_loading.click()
    app.processEvents()
    scene = w.match_overlay.scene
    picture = scene.picture
    old = scene.panel.geometry()
    drag(picture, QPoint(-110, -80), picture.rect().bottomRight() - QPoint(4, 4))
    drag(picture, QPoint(32, 23))
    r = picture.geometry()
    assert r.width() < scene.width() and r.x() > 0
    assert scene.panel.geometry() == old and picture.outline.isVisible()
    assert not scene.panel.gizmo.outline.isVisible()
    assert read_view(scene.memory, GAME_IMAGE) is None
    assert image_rect(scene.rect(), read_view(scene.memory, LOADING_IMAGE)) == r
    scene.reject()
    dialog.test_loading.click()
    assert picture.geometry() == r
    QTest.mouseDClick(picture, Qt.LeftButton)
    assert scene.rect() == picture.geometry() and not scene.memory.contains(LOADING_IMAGE)
    scene.reject()
    dialog.reject()


def test_placement_apply_cancel_and_real_reference(host, app, monkeypatch):
    w = host
    area = QRect(0, 0, 1920, 1080)
    monkeypatch.setattr("companion.window.bounds", lambda *_: area)
    original = w.service.settings.model_copy()

    def preview():
        d = Preferences(w)
        d.show()
        d.test.click()
        app.processEvents()
        return d

    d = preview()
    bg = d.backdrop
    drag(bg.strip, QPoint(-245, -20))
    drag(bg.reference_box, QPoint(-450, 0))
    assert d.arranging and d.update_countdown(d.started + 60) and unsaved(d)
    d.reject()
    assert original == w.service.settings and not w.trial
    assert not d.memory.contains(REFERENCE)
    d = preview()
    bg = d.backdrop
    drag(bg.strip, QPoint(-150, -45))
    drag(bg.strip, QPoint(-103, 38), bg.strip.rect().bottomLeft() + QPoint(3, -3))
    assert d.fields["scale"].value() > 1 and d.fields["right"].value() > 24
    assert (
        w.overlay.geometry() == bg.strip.geometry()
        and w.overlay.windowFlags() & Qt.WindowTransparentForInput
    )
    drag(bg.reference_box, QPoint(-680, -80))
    drag(bg.reference_box, QPoint(100, 60), bg.reference_box.rect().bottomRight() - QPoint(5, 5))
    drag(bg.picture, QPoint(-200, -125), bg.picture.rect().bottomRight() - QPoint(6, 6))
    layout = (bg.strip.geometry(), bg.reference.geometry(), bg.picture.geometry())
    assert not layout[0].intersects(layout[1]) and layout[1].height() > 266
    assert layout[2].width() < area.width()
    assert original == w.service.settings and not d.memory.contains(GAME_IMAGE)
    d.apply()
    app.processEvents()
    d = preview()
    bg = d.backdrop
    assert not unsaved(d) and not d.memory.contains(LOADING_IMAGE)
    assert layout == (bg.strip.geometry(), bg.reference.geometry(), bg.picture.geometry())
    d.show_reference.click()
    assert not bg.reference.isVisible() and not bg.reference_box.isVisible()
    d.reject()
    w.control("start")
    w.control("companion")
    w.tick()
    ref = w.match_overlay.details
    assert ref.geometry() == layout[1] and w.overlay.geometry() == layout[0]
    assert ref.windowFlags() & Qt.WindowTransparentForInput
    assert not w.trial and all(not child.isVisible() for child in w.overlay.findChildren(QWidget))


def test_large_reference_stays_clear_of_strip_on_smaller_clients():
    area = QRect(-1280, 0, 1280, 720)
    strip = QRect(-338, 440, 272, 100)
    r = reference_rect(area, strip, QRectF(1, 1, 1180, 560))
    assert r and area.contains(r) and not r.intersects(strip)


@pytest.mark.parametrize("area", [QRect(-3440, 0, 3440, 1440), QRect(0, -800, 800, 800)])
def test_strip_drag_reaches_all_edges(host, app, area, monkeypatch):
    monkeypatch.setattr("companion.window.bounds", lambda *_: area)
    dialog = Preferences(host)
    dialog.show()
    dialog.test.click()
    app.processEvents()
    strip = dialog.backdrop.strip
    for scale in (0.5, 1.2, 2):
        dialog.fields["scale"].setValue(scale)
        drag(strip, QPoint(-5000, -5000))
        assert (host.overlay.pos() - area.topLeft()).manhattanLength() <= 2
        drag(strip, QPoint(5000, 5000))
        assert host.overlay.geometry().bottomRight() == area.bottomRight()
    dialog.reject()
