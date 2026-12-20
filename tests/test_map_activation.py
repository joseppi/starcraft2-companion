"""Only visible map targets open the drawing board."""

import pytest
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QCursor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from companion.map_board import MapBoard
from companion.map_depot import MapCard
from companion.map_hover import MapHover
from companion.map_preview import Preview
from companion.play.setup import LaunchPanel
from companion.sidebar import OpeningList


@pytest.fixture
def preview():
    image = QImage(160, 80, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    return Preview(image, 160, 80, 2, 0, "120")


def dispose(app, widget):
    widget.close()
    widget.deleteLater()
    app.sendPostedEvents(widget, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize("replay", [False, True])
def test_play_uses_the_fitted_map_and_preserves_route_guide(app, preview, replay, monkeypatch):
    panel = LaunchPanel(replay=replay)
    terrain = panel.terrain
    terrain.setAccessibleName("Rainfall LE")
    terrain.setFixedSize(300, 240)
    panel.show()
    try:
        center = terrain.rect().center()
        margin = QPoint(center.x(), 5)
        QTest.mouseClick(terrain, Qt.MouseButton.LeftButton, pos=center)
        terrain.image = preview.image
        QTest.mouseClick(terrain, Qt.MouseButton.LeftButton, pos=margin)
        QTest.mousePress(terrain, Qt.MouseButton.LeftButton, pos=center)
        QTest.mouseRelease(terrain, Qt.MouseButton.LeftButton, pos=margin)
        assert not panel.findChild(MapBoard)
        if terrain.guide:
            monkeypatch.setattr(
                terrain.guide,
                "paint_routes",
                lambda p, r: p.fillRect(0, 0, 4, 4, Qt.GlobalColor.red),
            )
        QTest.mouseClick(terrain, Qt.MouseButton.LeftButton, pos=center)
        board = panel.findChild(MapBoard)
        assert board.isVisible() and board.drawing.draw.isChecked()
        assert board.camera.tile.pixelColor(0, 0) == QColor(
            Qt.GlobalColor.black if replay else Qt.GlobalColor.red
        )
        assert preview.image.pixelColor(0, 0) == QColor(Qt.GlobalColor.black)
        board.done.click()
        app.sendPostedEvents(board, QEvent.Type.DeferredDelete)
        terrain.feedback.addWidget(QLabel("Missing map"))
        QTest.mouseClick(terrain, Qt.MouseButton.LeftButton, pos=center)
        assert not panel.findChild(MapBoard)
    finally:
        dispose(app, panel)


@pytest.mark.parametrize("left", [False, True])
@pytest.mark.parametrize("cross_gap", [False, True])
def test_hover_opens_only_the_picture_by_direct_or_diagonal_moves(
    app, tmp_path, monkeypatch, preview, left, cross_gap
):
    monkeypatch.setattr(MapHover, "load", lambda self, card: self.finish(card, preview, False))
    cards = OpeningList(tmp_path)
    cards.resize(250, 320)
    screen = cards.screen().availableGeometry()
    cards.move(screen.right() - 280 if left else screen.left() + 20, screen.top() + 80)
    for i in range(6):
        cards.add_opening(None, "Game", "", "TvZ", "", (), map_card=MapCard(f"Map {i}", ""))
    cards.show()
    cards.activateWindow()
    try:
        app.processEvents()
        cards.setCurrentRow(1)
        vp = cards.viewport()
        QTest.mouseMove(vp, QPoint(120, 25))
        cards.show_summary()
        popup = cards.map_hover
        assert popup and popup.isVisible()
        if cross_gap:
            QTest.mouseMove(vp, QPoint(120, 115))
            edge = popup.anchor.topLeft() if left else popup.anchor.topRight()
            QCursor.setPos(edge + QPoint(-5 if left else 5, 65))
            app.processEvents()
        center = popup.picture.center()
        QTest.mouseMove(popup, center)
        QTest.qWait(260)
        assert popup.isVisible()
        QTest.mouseClick(popup, Qt.MouseButton.LeftButton, pos=QPoint(20, 15))
        assert not cards.findChild(MapBoard)
        QTest.mouseClick(popup, Qt.MouseButton.LeftButton, pos=center)
        board = cards.findChild(MapBoard)
        assert board.window() is cards and board.camera.tile == preview.image
        assert board.accessibleName() == "Map 0 drawing board"
        assert not popup.isVisible()
        app.processEvents()
        camera = board.camera
        QTest.mouseClick(camera, Qt.MouseButton.LeftButton, pos=camera.rect().center())
        assert board.drawing.undo.isEnabled()
        QTest.keyClick(camera, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        assert not board.drawing.undo.isEnabled()
        board.done.click()
        assert cards.currentRow() == 1 and cards.verticalScrollBar().value() == 0
    finally:
        dispose(app, cards)
