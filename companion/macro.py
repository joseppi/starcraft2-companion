"""A compact, non-interactive Terran practice reminder."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from .timeline import placement

ACTIONS = ("SCV", "MULE", "Barracks", "Supply Depot")


class MacroPanel(QWidget):
    SIZE = (280, 68)

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pack = None
        self.pulse_until = 0
        self.brightness = 0
        self.progress = 0

    def display(self, area, settings, pack, now, notify, age):
        layout = settings.macro_layout
        rect = placement(area, layout, self.SIZE)
        if self.geometry() != rect:
            self.setGeometry(rect)
        if notify:
            if settings.macro_sound:
                QApplication.beep()
            self.pulse_until = now + 0.4 if settings.macro_pulse else 0
        brightness = max(0, round(100 * (self.pulse_until - now)))
        progress = max(0, min(1, age / settings.macro_duration))
        if self.pack is not pack or self.brightness != brightness or self.progress != progress:
            self.progress = progress
            self.pack = pack
            self.brightness = brightness
            self.update()
        if abs(self.windowOpacity() - layout.opacity) > 0.004:
            self.setWindowOpacity(layout.opacity)
        if not self.isVisible():
            self.show()

    def paintEvent(self, event):
        if not self.pack:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(self.width() / 280, self.height() / 68)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(4, 16 + self.brightness, 29 + self.brightness, 210))
            p.drawRoundedRect(QRectF(0, 0, 280, 68), 7, 7)
            for index, name in enumerate(ACTIONS):
                x = 35 + 70 * index
                image = self.pack.images[name]
                size = image.size().scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio)
                target = QRectF(0, 0, size.width(), size.height())
                target.moveCenter(QPointF(x, 34))
                p.drawImage(target, image)
            x = 1 + 278 * self.progress
            p.fillRect(QRectF(x - 1.75, 4, 3.5, 60), QColor(0, 10, 18, 130))
            p.fillRect(QRectF(x - 0.75, 4, 1.5, 60), QColor("#85ffe6"))
