"""Two compact, independently resizable player rosters around a full-height camera."""

from PySide6.QtCore import QRect, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListView,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QSplitter,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QWidget,
)

from ..play.ticket_art import line
from ..sidebar import Divider
from .opening_axis import paint_icon


class UnitIcon(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, painter, option, index):
        grid = self.parent()
        name, n = index.data(Qt.UserRole)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r = option.rect.adjusted(3, 2, -3, -2)
        size = min(112, r.width(), r.height())
        tile = QRect(0, 0, size, size)
        tile.moveCenter(r.center())
        if option.state & QStyle.State_HasFocus:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#74e4d1"), 2))
            painter.drawRoundedRect(tile, 7, 7)
        paint_icon(painter, grid.art, tile.adjusted(2, 5, -2, -1), name)
        text = f"−{n}" if grid.losses else str(n)
        font_size = min(20, max(12, size // 5))
        width = min(size, round(font_size * (0.65 * len(text) + 0.9)))
        badge = QRect(tile.right() - width + 1, tile.top(), width, font_size + 8)
        painter.setPen(QColor("#964e56" if grid.losses else "#496077"))
        painter.setBrush(QColor("#f5311c27" if grid.losses else "#f20a141f"))
        painter.drawRoundedRect(badge, 6, 6)
        color = "#ffa39a" if grid.losses else "#f3f9ff"
        line(painter, badge, text, font_size, color, True, Qt.AlignCenter)
        painter.restore()


class IconGrid(QListWidget):
    """Native item navigation, tooltips, scroll and accessible text behind icon-only cells."""

    def __init__(self, parent, losses):
        super().__init__(parent)
        self.losses = losses
        self.setItemDelegate(UnitIcon(self))
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet("QListWidget {background:transparent;border:0;outline:0;}")
        self.setGridSize(QSize(64, 64))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def reflow(self):
        # Reserve the scrollbar even when hidden so appearing and disappearing
        # losses cannot alternate between two different numbers of columns.
        w = self.width() - self.verticalScrollBar().sizeHint().width()
        h = self.viewport().height()
        columns = max(1, w // 80, 2 if w >= 96 else 1)
        rows = max(1, (self.count() + columns - 1) // columns)
        # QListView wraps an item whose right edge lands on its viewport boundary.
        cell = max(1, (w - 1) // columns)
        step = max(min(68, cell), min(h // rows, round(cell * 1.48)))
        if self.gridSize() != QSize(cell, step):
            self.setGridSize(QSize(cell, step))

    def display(self, entries):
        values = [(u.kind, u.lost if self.losses else u.count) for u in entries]
        count = 0
        for kind, n in values:
            if not n:
                continue
            item = self.item(count)
            if item is None:
                item = QListWidgetItem(self)
            if item.data(Qt.UserRole) != (kind, n):
                description = f"{kind} · {n} " + (
                    "lost in the last 10 seconds" if self.losses else "alive"
                )
                item.setData(Qt.UserRole, (kind, n))
                item.setText(description)
                item.setToolTip(description)
            count += 1
        while self.count() > count:
            self.takeItem(self.count() - 1)
        self.reflow()

    def describe(self):
        if item := self.currentItem():
            point = self.viewport().mapToGlobal(self.visualItemRect(item).bottomLeft())
            QToolTip.showText(point, item.toolTip(), self)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason):
            self.describe()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        self.describe()


class Roster(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumWidth(82)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.alive = IconGrid(self, False)
        self.lost = IconGrid(self, True)
        self.side = self.snapshot = None
        self.footer = 88

    def bind(self, side, color, art):
        self.side, self.color = side, color
        self.snapshot = None
        for grid, title in (
            (self.alive, "Units alive"),
            (self.lost, "Losses in the last 10 seconds"),
        ):
            grid.art = art
            grid.setAccessibleName(f"{side.player} · {title}")
            grid.clear()
        self.update()

    def seek(self, snapshot):
        if self.snapshot is snapshot:
            return
        self.snapshot = snapshot
        self.alive.display(snapshot.units)
        self.lost.display(snapshot.units)
        self.update()

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        w = self.width()
        end = max(144, self.height() - self.footer)
        compact = end < 445 or w < 140
        self.pad = 7 if compact else 14
        self.head = 40 if compact else 68
        self.start = self.head + (25 if compact else 44)
        self.divider = end - min(195, max(61, round(end * 0.27)))
        gridw = w - 2 * self.pad
        self.alive.setGeometry(self.pad, self.start, gridw, max(12, self.divider - self.start - 3))
        y = self.divider + (24 if compact else 42)
        self.lost.setGeometry(self.pad, y, gridw, max(12, end - y))

    def paintEvent(self, event):
        if not self.side:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor("#111c2a"))
            p.setPen(QColor("#26384b"))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 11, 11)
            x, w = self.pad, self.width() - 2 * self.pad
            for y in (self.head, self.divider):
                p.drawLine(x, y, x + w, y)
            title = QRect(x, 0, w, self.head)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(self.color))
            p.drawRoundedRect(x, self.head // 2 - 13, 4, 26, 2, 2)
            line(
                p,
                title.adjusted(10, 0, -66 if w >= 165 else 0, 0),
                self.side.player,
                23 if w >= 160 else 16,
                self.color,
                True,
            )
            if w >= 165:
                line(p, title, self.side.race, 14, "#b1c4d9", False, Qt.AlignRight)
            size = 16 if w >= 145 else 13
            line(
                p,
                QRect(x, self.head, w, self.start - self.head),
                "Units alive" if w >= 90 else "Alive",
                size,
                "#edf3fc",
                True,
            )
            losses = QRect(x, self.divider, w, self.lost.y() - self.divider)
            line(p, losses, "Losses", size, "#edf3fc", True)
            if w >= 143:
                line(p, losses, "Last 10 s", 13, "#afc3d9", False, Qt.AlignRight)
            for grid in self.alive, self.lost:
                if not grid.count():
                    line(p, grid.geometry(), "None", 13, "#9eb1c5", False, Qt.AlignCenter)


class ReplaySplit(QSplitter):
    """Remember side widths, reserving any additional usable space for the map."""

    key = "replayMap/sideWidths"

    def __init__(self, folder, camera):
        super().__init__(Qt.Horizontal)
        self.settings = QSettings(str(folder / "windows.ini"), QSettings.IniFormat)
        self.preferred = None
        self.edges = None
        self.camera = camera
        self.rosters = Roster(), Roster()
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)
        for widget in self.rosters[0], camera, self.rosters[1]:
            self.addWidget(widget)
        for index, name in ((1, "left player and map"), (2, "map and right player")):
            handle = self.handle(index)
            handle.setAccessibleName(f"Resize {name}")
            handle.setToolTip("Drag to resize · Double-click or Home to restore automatic sizing")
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        return Divider(self)

    def showEvent(self, event):
        super().showEvent(event)
        saved = self.settings.value(self.key)
        self.preferred = None
        if isinstance(saved, list) and len(saved) == 2:
            try:
                pair = tuple(int(v) for v in saved)
                if all(0 < v < 100000 for v in pair):
                    self.preferred = pair
            except (ValueError, TypeError):
                pass
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def reset_sizes(self):
        self.preferred = None
        self.settings.remove(self.key)
        self.fit()

    def remember(self, pos, index):
        left, _, right = self.sizes()
        # QSplitter normally pushes the far divider when the middle hits its
        # minimum. Keep the opposite player's width unchanged even at the limit.
        if self.edges:
            if index == 1:
                right = self.edges[1]
                left = min(left, self.room() - right)
            else:
                left = self.edges[0]
                right = min(right, self.room() - left)
        self.preferred = self.edges = left, right
        self.settings.setValue(self.key, [left, right])
        self.fit()

    def room(self):
        return self.width() - 2 * self.handleWidth() - self.camera.minimumWidth()

    def fit(self):
        total = self.width() - 2 * self.handleWidth()
        minimum = self.rosters[0].minimumWidth()
        room = self.room()
        if room < 2 * minimum:
            return
        if self.preferred:
            left, right = self.preferred
        else:
            ratio = 1.0
            if self.camera.bounds:
                x, y, x1, y1 = self.camera.bounds
                ratio = (x1 - x) / (y1 - y)
            # Retain a readable icon column when the full map is width-limited.
            left = right = min(230, max(124, round((total - self.height() * ratio) / 2)))
        if left + right > room:
            left = max(minimum, min(room - minimum, round(room * left / (left + right))))
            right = room - left
        self.setSizes([left, total - left - right, right])
        self.edges = left, right
