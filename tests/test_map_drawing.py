"""Drawing uses actual Qt mouse input, the displayed terrain and a local undo history."""

from hashlib import sha256

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QSignalBlocker, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget
from test_browsing import event, game
from test_browsing_ui import opened
from test_ticket_browser import selected, until

from companion.browsing import extract, match_data
from companion.map_board import MapBoard
from companion.map_drawing import COLORS
from companion.play.setup import Terrain


def at(camera, x, y):
    area = camera.viewport()
    return QPoint(round(area.left() + x * area.width()), round(area.top() + y * area.height()))


def pixel(camera, pos):
    image = camera.grab().toImage()
    return image.pixelColor(pos * image.devicePixelRatio())


def drag(widget, start, end):
    QTest.mousePress(widget, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(widget, (start + end) / 2)
    QTest.mouseRelease(widget, Qt.MouseButton.LeftButton, pos=end)


@pytest.fixture
def terrain(app):
    window = QWidget()
    window.resize(980, 600)
    layout = QVBoxLayout(window)
    layout.addWidget(QLineEdit())
    preview = Terrain()
    preview.setAccessibleName("Test terrain")
    preview.image = QImage(180, 130, QImage.Format.Format_RGB32)
    preview.image.fill(Qt.GlobalColor.gray)
    layout.addWidget(preview)
    window.show()
    window.activateWindow()
    app.processEvents()
    try:
        yield preview
    finally:
        window.close()
        window.deleteLater()
        app.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def open_map(app, terrain):
    QTest.mouseClick(terrain, Qt.MouseButton.LeftButton, pos=terrain.map_rect().center())
    app.processEvents()
    board = terrain.window().findChild(MapBoard)
    assert board.isVisible() and board.window() is terrain.window()
    assert board.drawing.draw.isChecked() and app.focusWidget() is board.camera
    return board


def test_freehand_dot_color_undo_and_clear(app, terrain):
    before = terrain.image.copy()
    board = open_map(app, terrain)
    c, tools = board.camera, board.drawing
    assert not tools.undo.isEnabled() and not tools.clear.isEnabled()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=QPoint(1, 1))  # Letterbox.
    QTest.mouseClick(c, Qt.MouseButton.RightButton, pos=c.rect().center())
    assert not tools.layer.strokes
    drag(c, at(c, 0.3, 0.3), at(c, 0.7, 0.3))
    assert pixel(c, at(c, 0.5, 0.3)) == QColor(COLORS["Yellow"])
    tools.draw.menu().actions()[-1].trigger()
    dot = at(c, 0.4, 0.55)
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=dot)
    assert pixel(c, dot) == QColor(COLORS["Violet"])
    assert len(tools.layer.strokes) == 2 and tools.undo.isEnabled()
    QTest.mouseClick(tools.undo, Qt.MouseButton.LeftButton)
    assert pixel(c, dot) != QColor(COLORS["Violet"])
    assert pixel(c, at(c, 0.5, 0.3)) == QColor(COLORS["Yellow"])
    tools.draw.click()
    QTest.keyClick(c, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not tools.layer.strokes and not tools.clear.isEnabled()
    tools.draw.menu().actions()[1].trigger()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=dot)
    assert pixel(c, dot) == QColor(COLORS["White"])
    drag(c, dot, dot + QPoint(40, 20))
    tools.clear.click()
    assert not tools.layer.strokes and not tools.undo.isEnabled()
    assert terrain.image == before


def test_anchor_survives_zoom_pan_fit_resize_and_close_resets(app, terrain):
    board = open_map(app, terrain)
    c, tools = board.camera, board.drawing
    mark = at(c, 0.42, 0.46)
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=mark)
    tools.draw.click()
    c.magnify(2.5)
    drag(c, mark, mark + QPoint(48, 40))
    assert c.center != QPointF(0.5, 0.5) and len(tools.layer.strokes) == 1
    assert pixel(c, at(c, 0.42, 0.46)) == QColor(COLORS["Yellow"])
    terrain.window().resize(880, 780)
    app.processEvents()
    assert board.geometry() == terrain.window().rect()
    assert pixel(c, at(c, 0.42, 0.46)) == QColor(COLORS["Yellow"])
    c.reset()
    assert pixel(c, at(c, 0.42, 0.46)) == QColor(COLORS["Yellow"])
    QTest.keyClick(c, Qt.Key.Key_Backtab)
    assert app.focusWidget() is board.done
    QTest.keyClick(board.done, Qt.Key.Key_Tab)
    assert app.focusWidget() is c
    QTest.keyClick(c, Qt.Key.Key_Escape)
    assert not board.isVisible() and app.focusWidget() is terrain
    app.sendPostedEvents(board, QEvent.Type.DeferredDelete)
    assert not open_map(app, terrain).drawing.layer.strokes


def test_drawing_never_seeks_or_pans_and_is_local_to_the_open_replay(
    app, service, monkeypatch, tmp_path
):
    recording = game(
        "Terran",
        "Terran",
        events=[
            event("UnitInitEvent", 125, 1000, 2, "Barracks", location=(40, 35)),
            event("UnitDoneEvent", 700, 1000, 2, "Barracks"),
        ],
    )
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: recording)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: recording)
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.resize(1440, 900)
        path = tmp_path / "one.SC2Replay"
        path.write_bytes(b"first")
        window.import_build(str(path))
        page = selected(app, window, False, sha256(b"first").hexdigest())
        details = page.details
        replay = details.replay_map
        c, controls = replay.camera, replay.controls
        tools = controls.drawing
        assert not tools.draw.isEnabled()
        details.map_button.click()
        until(app, lambda: c.field is not None)
        window.activateWindow()
        app.processEvents()
        controls.track.setValue(400)
        assert c.bounds and c.viewport().isValid() and c.isVisible(), (c.bounds, c.viewport())
        assert tools.draw.isEnabled() and not tools.draw.isChecked()
        tools.draw.click()
        assert tools.layer.active
        drag(c, at(c, 0.3, 0.5), at(c, 0.6, 0.5))
        assert replay.axis.value() == 400 and c.drag is None and not replay.timer.isActive()
        assert len(tools.layer.strokes) == 1
        controls.play.click()
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=at(c, 0.5, 0.42))
        assert replay.timer.isActive() and len(tools.layer.strokes) == 2
        QTest.mouseClick(
            controls.track, Qt.MouseButton.LeftButton, pos=controls.track.rect().center()
        )
        assert not replay.timer.isActive() and len(tools.layer.strokes) == 2
        controls.track.setValue(320)
        QTest.mouseClick(details.overview_button, Qt.MouseButton.LeftButton)
        QTest.mouseClick(details.map_button, Qt.MouseButton.LeftButton)
        assert c.frame == 320 and len(tools.layer.strokes) == 2
        QTest.keyClick(app.focusWidget(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert len(tools.layer.strokes) == 1
        QTest.mouseClick(c, Qt.MouseButton.LeftButton, pos=at(c, 0.5, 0.42))
        controls.more.click()
        QTest.keyClick(replay.split.handle(1), Qt.Key.Key_Right)
        QTest.keyClick(replay.split.handle(2), Qt.Key.Key_Left)
        controls.fit.click()
        assert pixel(c, at(c, 0.45, 0.5)) == QColor(COLORS["Yellow"])
        search = page.side.query
        with QSignalBlocker(search):
            search.setFocus()
            QTest.keyClicks(search, "test")
            QTest.keyClick(search, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            assert not search.text() and len(tools.layer.strokes) == 2
        controls.expand.click()
        until(app, lambda: replay.full and replay.full.isVisible())
        replay.full.activateWindow()
        app.processEvents()
        QTest.keyClick(app.focusWidget(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert len(tools.layer.strokes) == 1
        controls.expand.click()
        until(app, lambda: not replay.full)
        assert len(tools.layer.strokes) == 1
        other = tmp_path / "two.SC2Replay"
        other.write_bytes(b"next")
        window.import_build(str(other))
        selected(app, window, False, sha256(b"next").hexdigest())
        until(app, lambda: c.field is not None)
        assert not tools.layer.strokes and not tools.draw.isChecked()
        assert not tools.undo.isEnabled() and c.cursor().shape() == Qt.CursorShape.OpenHandCursor
