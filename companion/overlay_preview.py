"""A local gameplay still for desktop placement tests, underneath the real strip."""

from ctypes import wintypes as wt

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .match_ui import Details, reference_rect
from .timeline import strip_factor
from .transforms import Gizmo, PictureLayer, anchor, fit, gameplay_image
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
    """Desktop-only editor below the click-through strip and the Settings dialog."""

    def __init__(self, dialog):
        # Independent tool so Settings stays above it. A window-modal Settings
        # dialog blocks the Library, while this surface still receives the mouse.
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.dialog = dialog
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setWindowTitle("SC2 Companion · Placement preview")
        self.image = gameplay_image(dialog.host.service.folder)
        self.picture = PictureLayer(self, dialog.game_image)
        self.picture.changed.connect(self.image_changed)
        self.reference = Details(self)
        self.reference_box = Gizmo(self, "Reference panel")
        self.reference_box.edited.connect(self.change_reference)
        self.reference_box.reset.connect(self.reset_reference)
        self.strip = Gizmo(self, "Timing strip", visual=dialog.host.overlay)
        self.strip.edited.connect(dialog.change_strip)
        self.strip.reset.connect(dialog.reset_strip)
        self.layers = (self.picture, self.reference_box, self.strip)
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

    def change_reference(self, rect, _):
        rect = fit(self.rect(), rect)
        point = anchor(self.rect(), rect)
        proposed = QRectF(point.x(), point.y(), rect.width(), rect.height())
        target = reference_rect(self.rect(), self.strip.geometry(), proposed)
        if target is not None:
            # Remember the visible snap point, not a cursor position inside the strip.
            point = anchor(self.rect(), target)
            self.dialog.reference_view = QRectF(
                point.x(), point.y(), target.width(), target.height()
            )
            self.update_reference()

    def reset_reference(self):
        self.dialog.reference_view = None
        self.update_reference()

    def update_reference(self):
        d = self.dialog
        if d.show_reference.isChecked():
            self.reference.display(
                self.rect(),
                self.strip.geometry(),
                d.host.overlay.t,
                d.sample,
                d.test_pack,
                d.reference_view,
            )
        else:
            self.reference.hide()
        self.reference_box.setVisible(not self.reference.isHidden())
        if self.reference.isHidden():
            if self.current is self.reference_box:
                self.current = self.strip
                self.reference_box.select(False)
                self.strip.select(True)
            return
        r = self.reference.geometry()
        width = r.width() * 266 / r.height()
        self.reference_box.sync(r, 0.8 * width, min(self.width(), width * 2.5))

    def arrange(self, strip):
        local = strip.translated(-self.geometry().topLeft())
        width = 408 * strip_factor(self.rect())
        self.strip.sync(local, width * 0.5, width * 2)
        self.update_reference()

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
        if event.button() == Qt.LeftButton:
            self.picture.restore()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#040c16"))
            frame = self.picture.geometry()
            p.translate(frame.topLeft())
            if not self.image.isNull():
                p.setRenderHint(QPainter.SmoothPixmapTransform)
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
                p.drawText(rect, Qt.AlignCenter, text)
