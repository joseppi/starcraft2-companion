import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from companion.browsing.comparison import Comparison


def drag(handle, delta):
    start = handle.rect().center()
    QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(handle, start + delta)
    QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=start)


def test_overview_drag_restore_and_reset(app, tmp_path):
    def show():
        view = Comparison(tmp_path)
        view.resize(1200, 800)
        view.show()
        app.processEvents()
        return view

    view = show()
    try:
        initial = view.sections.sizes()
        drag(view.sections.handle(1), QPoint(0, 40))
        drag(view.sections.handle(2), QPoint(0, -30))
        rows = view.sections.sizes()
        assert rows[0] > initial[0] and rows[2] > initial[2]
        drag(view.openings.handle(1), QPoint(80, 0))
        columns = view.openings.sizes()
        assert columns[0] > columns[1]
        assert view.units.sizes() == columns
        view.resize(670, 490)
        app.processEvents()
        assert view.units.sizes() == view.openings.sizes()
        assert all(view.sections.sizes())
    finally:
        view.close()

    restored = show()
    try:
        assert restored.sections.sizes() == pytest.approx(rows, abs=1)
        for split in (restored.openings, restored.units):
            assert split.sizes() == pytest.approx(columns, abs=1)
        QTest.mouseDClick(restored.units.handle(1), Qt.MouseButton.LeftButton)
        assert restored.units.sizes() == restored.openings.sizes() == [594, 594]
        QTest.mouseDClick(restored.sections.handle(2), Qt.MouseButton.LeftButton)
        assert restored.sections.sizes() == initial
    finally:
        restored.close()
