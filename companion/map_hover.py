"""Clickable map images and the single hover preview per browse pane."""

from threading import Thread
from time import monotonic

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication

from . import map_depot, map_preview


class MapButton(QAbstractButton):
    """Keep normal button activation, limited to the painted map target."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.clicked.connect(self.open_map)

    def hitButton(self, pos):
        return self.map_rect().contains(pos)

    def mouseMoveEvent(self, event):
        active = self.hitButton(event.position().toPoint())
        self.setCursor(Qt.PointingHandCursor if active else Qt.ArrowCursor)
        super().mouseMoveEvent(event)


class MapHover(MapButton):
    loaded = Signal(object, object, bool)

    def __init__(self, parent, folder):
        super().__init__(parent)
        self.setWindowFlags(Qt.ToolTip | Qt.WindowDoesNotAcceptFocus | Qt.FramelessWindowHint)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAccessibleName("Map preview")
        self.folder = folder
        self.card = None
        self.busy = False
        self.last = None
        self.loaded.connect(self.finish, Qt.QueuedConnection)
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.present)
        self.expire = QTimer(self, singleShot=True, interval=220)
        self.expire.timeout.connect(self.finish_crossing)

    def finish_crossing(self):
        # A jump from the card straight into the popup can skip its Enter event.
        if self.geometry().contains(QCursor.pos()):
            self.expire.start()
        else:
            self.dismiss()

    def map_rect(self):
        return self.picture if self.card and self.result else QRect()

    def open_map(self):
        if self.card and self.result:
            from .map_board import open_board

            title, image = self.card.title, self.result.image
            self.dismiss()
            open_board(self.parentWidget(), title, image)

    def enterEvent(self, event):
        self.expire.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.dismiss()
        super().leaveEvent(event)

    def dismiss(self, *, crossing=False):
        # Allow a diagonal path across another row and the gap beside the scrollbar.
        if crossing and self.isVisible() and self.result:
            self.expire.start()
            return
        self.expire.stop()
        self.card = None
        self.delay.stop()
        self.hide()

    def request(self, card, rect, cursor):
        self.dismiss()
        self.card = card
        self.anchor = rect
        self.anchor_cursor = cursor
        self.result = None
        self.hint = "Loading map…"
        if self.last and self.last[0] == card and self.last[3] > monotonic():
            self.display(*self.last[1:3])
        else:
            self.delay.start(130)
            if not self.busy:
                self.load(card)

    def load(self, card):
        # One request at a time. Moving quickly through a list never queues
        # downloads for every intermediate card.
        self.busy = True
        folder = self.folder

        def run():
            reference = False
            try:
                key, reference = map_depot.resolve(folder, card)
                result = map_preview.preview(folder, key) if key else None
            except Exception:  # noqa: BLE001 - offline or third-party parser failure at the Qt boundary
                result = None
            try:
                self.loaded.emit(card, result, reference)
            except RuntimeError:
                pass  # The window closed while reading this map.

        Thread(target=run, daemon=True).start()

    def finish(self, card, result, reference):
        self.busy = False
        self.last = (card, result, reference, monotonic() + (300 if result else 30))
        if self.card == card:
            self.display(result, reference)
        elif self.card is not None and self.result is None:
            self.load(self.card)

    def display(self, result, reference):
        self.delay.stop()
        self.result = result
        self.hint = "Ladder reference" if reference else ""
        if result is None:
            self.hint = "Map preview unavailable"
        self.present()

    def present(self):
        if not self.card or not self.parentWidget().isVisible():
            return
        screen = QApplication.screenAt(self.anchor_cursor) or self.parentWidget().screen()
        bounds = screen.availableGeometry().adjusted(8, 8, -8, -8)
        width = min(max(348, bounds.width() // 6), 454, bounds.width())
        self.picture = QRect()
        height = 87
        if self.result:
            edge = max(1, min(width - 28, bounds.height() - 138))
            size = self.result.image.size().scaled(edge, edge, Qt.KeepAspectRatio)
            self.picture = QRect(QPoint((width - size.width()) // 2, 65), size)
            height = self.picture.bottom() + 73
        x = self.anchor.right() + 10
        if x + width > bounds.right():
            x = self.anchor.left() - width - 10
        if x < bounds.left():
            x = self.anchor_cursor.x() + 18
            if x + width > bounds.right():
                x = self.anchor_cursor.x() - width - 18
        x = max(bounds.left(), min(x, bounds.right() - width + 1))
        y = max(bounds.top(), min(self.anchor.top(), bounds.bottom() - height + 1))
        self.setGeometry(x, y, width, height)
        self.show()
        self.update()

    def paintEvent(self, event):
        if not self.card:
            return
        data = self.result
        w = self.width()
        with QPainter(self) as p:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            p.setPen(QPen(QColor("#40576e")))
            p.setBrush(QColor("#101c2a"))
            p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 11, 11)
            font = QFont(self.font())

            def text(rect, value, size=12, color="#b4cbe0", *, bold=False, center=False):
                font.setPixelSize(size)
                font.setWeight(QFont.DemiBold if bold else QFont.Normal)
                p.setFont(font)
                p.setPen(QColor(color))
                value = p.fontMetrics().elidedText(value, Qt.ElideRight, rect.width())
                p.drawText(
                    rect, Qt.AlignCenter if center else Qt.AlignLeft | Qt.AlignVCenter, value
                )

            name = self.card.title
            text(QRect(15, 11, w - 134, 24), name, 17, "#f2f7ff", bold=True)
            active = self.card.in_pool
            pill = QRect(w - 111, 12, 96, 23)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#17443f" if active else "#29384c"))
            p.drawRoundedRect(pill, 6, 6)
            text(
                pill,
                "1v1 Ladder" if active else "Off ladder",
                12,
                "#81f1da" if active else "#c1d1e4",
                bold=True,
                center=True,
            )
            detail = self.card.detail
            if self.hint and data:
                detail = "Ladder edition   ·   " + detail
            text(QRect(15, 36, w - 123, 21), detail, 12)
            text(QRect(w - 111, 36, 96, 21), "Pool 5.0.17", 11, "#8da6bf", center=True)
            if not data:
                text(QRect(15, 57, w - 30, 20), self.hint, color="#7ab8d9")
                return

            p.drawImage(self.picture, data.image)
            y = self.picture.bottom() + 10
            cells = [
                (f"{data.width} × {data.height}", data.size, "#ecf4ff"),
                (f"{data.air} tiles", "Air distance", "#ecf4ff"),
                (str(data.spawns), "Starts", "#62ffdf"),
                (str(data.towers), "Towers", "#ffa76b"),
            ]
            x = 7
            for share, (value, label, color) in zip((30, 30, 20, 20), cells, strict=True):
                width = (w - 14) * share // 100
                text(QRect(x, y, width, 23), value, 14, color, bold=True, center=True)
                text(QRect(x, y + 23, width, 18), label, center=True)
                x += width
