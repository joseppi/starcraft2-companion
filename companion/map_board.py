"""Enlarge a static map inside the window being shared."""

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QFrame, QSizePolicy

from .map_camera import MapCamera
from .map_drawing import DrawingTools
from .widgets import box, button, label, row


class MapBoard(QFrame):
    closed = Signal()

    def __init__(self, owner, title, image, guide):
        window = owner.window()
        super().__init__(window)
        self.closed.connect(owner.setFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("mapBoard")
        self.setStyleSheet("QFrame#mapBoard {background:#0d141e;}")
        self.setAccessibleName(title + " drawing board")
        self.camera = MapCamera()
        self.camera.setAccessibleName("Map. Draw or pan by dragging. Scroll to zoom. Home to fit.")
        self.camera.bounds = (0, 0, image.width(), image.height())
        self.camera.tile = image
        if guide:
            self.camera.tile = image.copy()
            with QPainter(self.camera.tile) as painter:
                guide.paint_routes(painter, image.rect())
        self.drawing = DrawingTools(self.camera, self)
        self.drawing.draw.setChecked(True)
        heading = label(title, "head")
        heading.setTextFormat(Qt.TextFormat.PlainText)
        heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.done = button("Done", self.close, "primary", tip="Close map (Esc)")
        less = button("−", lambda: self.camera.magnify(1 / 1.4), tip="Zoom out")
        more = button("+", lambda: self.camera.magnify(1.4), tip="Zoom in")
        fit = button("Fit", self.camera.reset, tip="Fit map")
        controls = row(heading, self.drawing, 10, less, fit, more, 12, self.done, gap=5)
        controls.setStretch(0, 1)
        controls.setContentsMargins(17, 0, 17, 11)
        root = box(self, gap=10)
        root.addWidget(self.camera, 1)
        root.addLayout(controls)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        escape.activated.connect(self.close)
        self.setGeometry(window.rect())
        window.installEventFilter(self)

    def eventFilter(self, window, event):
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(window.rect())
        return False

    def focusNextPrevChild(self, forward):
        # This is an in-window board. Don't tab into the controls behind it.
        if forward and self.done.hasFocus():
            self.camera.setFocus(Qt.FocusReason.TabFocusReason)
            return True
        if not forward and self.camera.hasFocus():
            self.done.setFocus(Qt.FocusReason.BacktabFocusReason)
            return True
        return super().focusNextPrevChild(forward)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


def open_board(owner, title, image, *, guide=None):
    board = MapBoard(owner, title, image, guide)
    board.show()
    board.raise_()
    board.camera.setFocus()
    return board
