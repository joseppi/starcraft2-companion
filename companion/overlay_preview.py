"""A local gameplay still for desktop placement tests, underneath the real strip."""

from ctypes import wintypes as wt

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QImageReader, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .windows import user


def gameplay_image(folder, stem="overlay-preview"):
    for suffix in ("png", "jpg", "jpeg"):
        path = folder / (stem + "." + suffix)
        if not path.is_file():
            continue
        reader = QImageReader(str(path))
        size = reader.size()
        if (
            reader.format() not in (b"png", b"jpeg")
            or not size.isValid()
            or size.width() * size.height() > 36_000_000
        ):
            continue
        image = reader.read()
        if not image.isNull():
            return image
    return QImage()


def pin_settings(dialog, enabled):
    """Raise Settings above the native topmost strip only during a desktop preview."""
    if QGuiApplication.platformName() != "windows":
        return
    # Do not recreate the modal window or interrupt an edit to a spin box.
    user.SetWindowPos(
        wt.HWND(int(dialog.winId())), wt.HWND(-1 if enabled else -2), 0, 0, 0, 0, 0x0013 | 0x0200
    )  # no move/size/activation/owner ordering


class GameplayBackdrop(QWidget):
    def __init__(self, host):
        super().__init__(host, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowTitle("SC2 Companion · Placement preview")
        self.image = gameplay_image(host.service.folder)

    def paintEvent(self, event):
        with QPainter(self) as p:
            if not self.image.isNull():
                # Keep the original HUD anchored to the edges at the selected resolution.
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(self.rect(), self.image)
                return
            # Portable copies may have no personal screenshot. Keep the HUD reference
            # useful and clearly schematic in that case.
            p.fillRect(self.rect(), QColor("#172934"))
            p.scale(self.width() / 1920, self.height() / 1080)
            p.setPen(QPen(QColor("#213541"), 1))
            for x in range(-1080, 1920, 72):
                p.drawLine(x, 0, x + 1080, 1080)
                p.drawLine(x, 1080, x + 1080, 0)
            font = p.font()
            font.setPixelSize(21)
            font.setWeight(font.Weight.DemiBold)
            p.setFont(font)
            for x, y, w, h, text in (
                (0, 767, 359, 313, "MINIMAP"),
                (369, 842, 880, 238, "SELECTION"),
                (1258, 832, 217, 248, "PORTRAIT"),
                (1486, 792, 434, 288, "COMMANDS"),
                (1500, 0, 420, 48, "RESOURCES   ·   SUPPLY"),
                (0, 0, 380, 48, "HUD PLACEMENT GUIDE"),
            ):
                p.setBrush(QColor("#0c1a28"))
                p.setPen(QPen(QColor("#5b849a"), 2))
                rect = QRect(x, y, w, h)
                p.drawRoundedRect(rect, 8, 8)
                p.setPen(QColor("#9ebdcf"))
                p.drawText(rect, Qt.AlignCenter, text)
