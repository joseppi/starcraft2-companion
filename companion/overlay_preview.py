"""A local gameplay still for desktop placement tests, underneath the live overlay."""

from ctypes import wintypes as wt

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .timeline import strip_factor
from .transforms import Gizmo, PictureLayer, gameplay_image
from .windows import user


def pin_settings(dialog, enabled):
    """Raise Settings above the native topmost strip only during a desktop preview."""
    if QGuiApplication.platformName() != "windows":
        return
    # Do not recreate the modal window or interrupt an edit to a spin box.
    user.SetWindowPos(
        wt.HWND(int(dialog.winId())), wt.HWND(-1 if enabled else -2), 0, 0, 0, 0, 0x0013 | 0x0200
    )  # no move/size/activation/owner ordering
    if enabled:
        # Pinning the dialog may also raise its owner (Library). Put the
        # backdrop first in the regular windows, below both topmost windows.
        user.SetWindowPos(
            wt.HWND(int(dialog.backdrop.winId())), wt.HWND(0), 0, 0, 0, 0, 0x0013 | 0x0200
        )


class GameplayBackdrop(QWidget):
    """Desktop-only editor below the click-through overlay and the Settings dialog."""

    def __init__(self, dialog):
        # Independent tool so Settings stays above it. A window-modal Settings
        # dialog blocks the Library, while this surface still receives the mouse.
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.dialog = dialog
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("SC2 Companion · Placement preview")
        self.image = gameplay_image(dialog.host.service.folder)
        self.picture = PictureLayer(self, dialog.game_image)
        self.picture.changed.connect(self.image_changed)
        macro = dialog.preview_macro
        visual = dialog.host.macro if macro else dialog.host.overlay
        self.base_width = visual.SIZE[0] if macro else 408
        self.strip = Gizmo(self, "Macro cycle" if macro else "Timing strip", visual=visual)
        self.strip.edited.connect(dialog.change_placement)
        self.strip.reset.connect(dialog.reset_placement)
        self.layers = (self.picture, self.strip)
        self.current = self.strip
        for layer in self.layers:
            layer.selected.connect(lambda layer=layer: self.select(layer))

    def nativeEvent(self, event_type, message):
        if wt.MSG.from_address(int(message)).message == 0x0021:  # WM_MOUSEACTIVATE
            return True, 3  # MA_NOACTIVATE
        return super().nativeEvent(event_type, message)

    def select(self, layer):
        self.current = layer
        for item in self.layers:
            item.select(item is layer)
        self.dialog.editing(layer.accessibleName())

    def image_changed(self):
        self.dialog.game_image = self.picture.view
        self.dialog.editing("Preview image")

    def arrange(self, strip):
        local = strip.translated(-self.geometry().topLeft())
        width = self.base_width * strip_factor(self.rect())
        self.strip.sync(local, width * 0.5, width * 2)

    def showEvent(self, event):
        super().showEvent(event)
        self.current.select(True)

    def hideEvent(self, event):
        self.strip.outline.hide()
        super().hideEvent(event)

    def dispose(self):
        self.hide()
        # This outline lives on the native transparent window during a test.
        self.strip.outline.hide()
        self.strip.outline.deleteLater()
        self.deleteLater()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.picture.arrange()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picture.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#040c16"))
            frame = self.picture.geometry()
            p.translate(frame.topLeft())
            if not self.image.isNull():
                p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                p.drawImage(self.picture.rect(), self.image)
                return
            p.setClipRect(self.picture.rect())
            p.fillRect(self.picture.rect(), QColor("#172934"))
            p.scale(frame.width() / 1920, frame.height() / 1080)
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
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
