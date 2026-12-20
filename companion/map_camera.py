"""Aspect-preserving map projection for static terrain and battlefields."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget


class MapCamera(QWidget):
    """The full map rectangle can extend outside the widget while zoomed."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(200, 165)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.drag = None
        self.bounds = self.tile = self.landmarks = None
        self.reset()

    def reset(self):
        self.zoom = 1.0
        self.center = QPointF(0.5, 0.5)
        self.update()

    def viewport(self):
        if not self.bounds:
            return QRectF()
        x0, y0, x1, y1 = self.bounds
        factor = min(self.width() / (x1 - x0), self.height() / (y1 - y0)) * self.zoom
        w, h = (x1 - x0) * factor, (y1 - y0) * factor
        return QRectF(
            self.width() / 2 - self.center.x() * w, self.height() / 2 - self.center.y() * h, w, h
        )

    def limit(self):
        r = self.viewport()
        if not r.isValid():
            return
        dx, dy = (
            min(0.5, self.width() / (2 * r.width())),
            min(0.5, self.height() / (2 * r.height())),
        )
        self.center = QPointF(
            max(dx, min(1 - dx, self.center.x())), max(dy, min(1 - dy, self.center.y()))
        )
        self.update()

    def resizeEvent(self, event):
        self.limit()

    def magnify(self, factor, cursor=None):
        area = self.viewport()
        if not area.isValid():
            return
        old = self.zoom
        self.zoom = min(12, max(1, self.zoom * factor))
        if cursor is not None:
            delta = cursor - QPointF(self.width() / 2, self.height() / 2)
            self.center += QPointF(delta.x() / area.width(), delta.y() / area.height()) * (
                1 - old / self.zoom
            )
        self.limit()

    def pan(self, delta):
        area = self.viewport()
        if area.isValid():
            self.center -= QPointF(delta.x() / area.width(), delta.y() / area.height())
            self.limit()

    def wheelEvent(self, event):
        self.magnify(1.25 ** (event.angleDelta().y() / 120), event.position())
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.pan(event.position() - self.drag)
            self.drag = event.position()

    def mouseDoubleClickEvent(self, event):
        self.magnify(2, event.position())

    def keyPressEvent(self, event):
        direction = {
            Qt.Key.Key_Left: (80, 0),
            Qt.Key.Key_Right: (-80, 0),
            Qt.Key.Key_Up: (0, 80),
            Qt.Key.Key_Down: (0, -80),
        }
        if event.key() in direction:
            self.pan(QPointF(*direction[event.key()]))
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self.magnify(0.8 if event.key() == Qt.Key.Key_Minus else 1.25)
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Home):
            self.reset()
        else:
            super().keyPressEvent(event)

    def paint_terrain(self, painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor("#0a121f"))
        area = self.viewport()
        if area.isValid():
            if self.tile is not None:
                painter.drawImage(area, self.tile)
                if self.landmarks is not None:
                    self.landmarks.paint(painter, area)
                painter.fillRect(area, QColor(3, 14, 32, 115))
            else:
                painter.fillRect(area, QColor("#162639"))
        return area

    def paintEvent(self, event):
        with QPainter(self) as painter:
            self.paint_terrain(painter)
