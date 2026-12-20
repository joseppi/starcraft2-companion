"""Interaction shared by the two desktop count rows."""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QWidget


def loss_tint(image):
    """Make a separate tinted sprite, preserving the original art and its alpha."""
    red = image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    with QPainter(red) as painter:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        painter.fillRect(red.rect(), QColor(247, 47, 56, 134))
    return red


class CountCards(QWidget):
    inspected = Signal(str)
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.hovered = self.pinned = ""
        self.names = ()
        self.increased = set()
        self.flash = QTimer(self, singleShot=True, interval=500)
        self.flash.timeout.connect(self.clear_flash)

    def set_names(self, names):
        self.names = tuple(names)
        self.setMouseTracking(bool(self.names))
        self.pinned = self.hovered = ""
        self.unsetCursor()
        self.last_time = None
        self.clear_flash()

    def changes(self, t, increases):
        if not self.names:
            return
        if self.last_time is not None and t > self.last_time:
            if increases:
                self.increased = increases
                self.flash.start()
        elif self.last_time != t:
            self.clear_flash()
        self.last_time = t

    def clear_flash(self):
        self.flash.stop()
        self.increased.clear()
        self.update()

    def background(self, p, rect, name, radius, border=Qt.PenStyle.NoPen):
        if name == self.pinned or name == self.hovered:
            border = QPen(QColor("#69e3cb" if name == self.pinned else "#82a9c5"), 2)
        p.setPen(border)
        p.setBrush(QColor("#21514e" if name in self.increased else "#101b29"))
        p.drawRoundedRect(rect, radius, radius)

    def name_at(self, pos):
        if self.names:
            for name, rect in self.cards():
                if rect.contains(pos):
                    return name
        return ""

    def inspect(self, name):
        if name != self.hovered:
            self.hovered = name
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if name else Qt.CursorShape.ArrowCursor
            )
            self.inspected.emit(name)
            self.update()

    def mouseMoveEvent(self, event):
        self.inspect(self.name_at(event.position().toPoint()))

    def leaveEvent(self, event):
        self.inspect("")
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (
            name := self.name_at(event.position().toPoint())
        ):
            self.picked.emit(name)
            event.accept()
        else:
            super().mousePressEvent(event)
