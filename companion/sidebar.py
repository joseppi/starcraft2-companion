"""Shared desktop opening cards and independently resizable browse panes."""

from html import escape

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .model import precise, stamp
from .planning.catalog import TAGS, timeline_goals
from .planning.counts import counts_for
from .timeline import ARMY_SLOT


class Divider(QSplitterHandle):
    def __init__(self, splitter):
        super().__init__(splitter.orientation(), splitter)
        self.setFocusPolicy(Qt.StrongFocus)
        if self.orientation() == Qt.Vertical:
            self.setAccessibleName("Resize preview sections")
            self.setToolTip("Drag to resize · Double-click to restore 50% / 25% / 25%")
        else:
            self.setAccessibleName("Resize sidebar")
            self.setToolTip("Drag to resize · Double-click to restore automatic width")

    def paintEvent(self, event):
        active = self.underMouse() or self.hasFocus()
        with QPainter(self) as p:
            width, height = self.width(), self.height()
            if self.orientation() == Qt.Vertical:
                p.translate(width, 0)
                p.rotate(90)
                width, height = height, width
            x = width // 2
            p.fillRect(x, 0, 1, height, QColor("#27394d"))
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#69e3cb" if active else "#546e88"))
            p.drawRoundedRect(x - 2, height // 2 - 25, 5, 50, 2.5, 2.5)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.splitter().reset_sizes()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        vertical = self.orientation() == Qt.Vertical
        back, forward = (Qt.Key_Up, Qt.Key_Down) if vertical else (Qt.Key_Left, Qt.Key_Right)
        if event.key() in (back, forward):
            pos = self.y() if vertical else self.x()
            self.moveSplitter(pos + (16 if event.key() == forward else -16))
        elif event.key() == Qt.Key_Home:
            self.splitter().reset_sizes()
        else:
            super().keyPressEvent(event)


class SidebarSplit(QSplitter):
    def __init__(self, folder, key, sidebar, detail, empty):
        super().__init__(Qt.Horizontal)
        self.settings = QSettings(str(folder / "windows.ini"), QSettings.IniFormat)
        self.key = "sidebars/" + key
        self.preferred = self.settings.value(self.key, 0, type=int)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(22)
        self.addWidget(sidebar)
        pane = QWidget()
        content = QVBoxLayout(pane)
        content.setContentsMargins(0, 0, 0, 0)
        content.addWidget(detail)
        content.addWidget(empty)
        self.addWidget(pane)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        return Divider(self)

    def remember(self, pos, index):
        self.preferred = pos
        self.settings.setValue(self.key, pos)

    def reset_sizes(self):
        self.preferred = 0
        self.settings.remove(self.key)
        self.fit()

    def fit(self):
        # Preserve the user's preferred width across temporary window constraints.
        available = self.width() - self.handleWidth()
        sidebar = self.widget(0)
        sidebar.setMaximumWidth(max(sidebar.minimumWidth(), available // 2))
        default = max(326, min(470, available // 4))
        width = min(self.preferred or default, sidebar.maximumWidth())
        self.setSizes([width, available - width])

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class PreviewSplit(QSplitter):
    """Keep the chosen proportions even when a small window constrains a pane."""

    def __init__(self, folder, key):
        super().__init__(Qt.Vertical)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(12)
        self.settings = (
            QSettings(str(folder / "windows.ini"), QSettings.IniFormat) if folder else None
        )
        self.key = "previewSplits/" + key
        self.preferred = [2, 1, 1]
        if self.settings:
            saved = self.settings.value(self.key)
            if isinstance(saved, list) and len(saved) == 3:
                try:
                    sizes = [int(value) for value in saved]
                except (TypeError, ValueError):
                    sizes = []
                if sizes and all(0 < size < 100000 for size in sizes):
                    self.preferred = sizes
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        return Divider(self)

    def remember(self, pos, index):
        sizes = self.sizes()
        if all(sizes):
            self.preferred = sizes
            if self.settings:
                self.settings.setValue(self.key, sizes)
                self.settings.sync()

    def reset_sizes(self):
        self.preferred = [2, 1, 1]
        if self.settings:
            self.settings.remove(self.key)
            self.settings.sync()
        self.fit()

    def fit(self):
        # QSplitter clamps small inputs to the pane minimum before distributing space.
        self.setSizes([round(10000 * size / sum(self.preferred)) for size in self.preferred])


class OpeningCard(QStyledItemDelegate):
    """Paint only visible results, with the entire row acting as one selection target."""

    details = Qt.UserRole + 1
    height = 96

    @staticmethod
    def split_summary(text, metrics, width):
        """Break between groups so a number never gets separated from its unit."""
        choices = []
        for i, char in enumerate(text):
            if not i or char not in "+→·" or not text[i - 1].isspace():
                continue
            left = text[:i].rstrip()
            right = text[i + 1 :].lstrip() if char == "·" else text[i:]
            needed = max(metrics.horizontalAdvance(left), metrics.horizontalAdvance(right))
            if needed <= width:
                choices.append((char != "→", needed, left, right))
        return min(choices)[1:] if choices else None

    @staticmethod
    def icon_rect(bounds, count, footer_width, title, subtitle_width):
        available = bounds.width() - footer_width - 8
        if count == 4 and available < 4 * 46:
            count = 3
        # A long name can use the full first line, with the icons starting below it.
        beside_title = (bounds.width() - title.width() - 8) // count
        beside_subtitle = (bounds.width() - subtitle_width - 8) // count
        side = min(
            ARMY_SLOT,
            bounds.height(),
            available // count,
            max(bounds.height() - title.height() - 2, beside_title),
            max(40, beside_subtitle),
        )
        return QRect(
            bounds.right() + 1 - count * side, bounds.bottom() + 1 - side, count * side, side
        ), count

    def paint(self, painter, option, index):
        data = index.data(self.details)
        if not data:
            super().paint(painter, option, index)
            return
        subtitle, meta, tag, quantities, armed = data
        count = len(quantities)
        selected = option.state & QStyle.State_Selected
        hovered = option.state & QStyle.State_MouseOver
        card = option.rect.adjusted(0, 1, -5, -6)
        bounds = card.adjusted(11, 7, -10, -7)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setPen(QPen(QColor("#418982" if selected else "#344e69" if hovered else "#223247")))
        painter.setBrush(QColor("#193538" if selected else "#19293b" if hovered else "#111c2a"))
        painter.drawRoundedRect(card, 9, 9)
        font = QFont(option.font)

        def style(size, bold=False):
            font.setPixelSize(size)
            font.setWeight(QFont.DemiBold if bold else QFont.Normal)
            painter.setFont(font)
            return painter.fontMetrics()

        def line(text, area, color):
            painter.setPen(QColor(color))
            metrics = painter.fontMetrics()
            text = metrics.elidedText(text, Qt.ElideRight, area.width())
            painter.drawText(area, Qt.AlignVCenter | Qt.AlignLeft, text)

        # This line has reserved space. Eliding a rounded font advance can cut
        # the last digits off TvT timings on fractional Windows display scales.
        footer = QRect(
            bounds.left(), bounds.bottom() - 21, style(12).horizontalAdvance(meta) + 2, 22
        )
        painter.setPen(QColor("#a8bed6"))
        painter.drawText(footer, Qt.AlignVCenter | Qt.AlignLeft, meta)
        if tag:
            fg, bg, _ = TAGS[tag]
            badge = QRect(
                footer.right() + 9, footer.top(), style(12, True).horizontalAdvance(tag) + 14, 22
            )
            painter.setBrush(QColor(bg))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(QColor(fg))
            painter.drawText(badge, Qt.AlignCenter, tag)
            footer.setRight(badge.right())
        if armed:
            label = QRect(
                footer.right() + 9, footer.top(), style(12).horizontalAdvance("Armed") + 2, 22
            )
            if bounds.right() - label.right() >= 8 + min(3, count) * 40:
                line("Armed", label, "#69e3cb")
                footer.setRight(label.right())
            else:
                dot = QRect(label.left(), label.top() + 8, 7, 7)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#69e3cb"))
                painter.drawEllipse(dot)
                footer.setRight(dot.right())

        name = index.data()
        title = QRect(bounds.left(), bounds.top(), bounds.width(), 20)
        color = "#a0fff0" if selected else "#edf4ff"
        metrics = style(14, True)
        if metrics.horizontalAdvance(name) > bounds.width():
            metrics = style(13, True)
        block = title.adjusted(0, 0, 0, 14)
        flags = Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap
        wrapped = metrics.horizontalAdvance(name) > bounds.width() and block.contains(
            metrics.boundingRect(block, flags, name)
        )
        if wrapped:
            title = block
            painter.setPen(QColor(color))
            painter.drawText(title, flags, name)
        else:
            line(name, title, color)
            title.setWidth(min(bounds.width(), metrics.horizontalAdvance(name)))

        if subtitle.startswith(name.removeprefix("★  ") + " → "):
            subtitle = subtitle[subtitle.index("→") :]
        summary = QRect(bounds.left(), title.bottom() + 1, bounds.width(), 18 if wrapped else 20)
        subtitle_width = style(12 if wrapped else 13).horizontalAdvance(subtitle)
        lines = None
        if count:
            target, visible = self.icon_rect(bounds, count, footer.width(), title, subtitle_width)
            space = target.left() - bounds.left() - 8
            if not wrapped and subtitle_width > space:
                small = style(12)
                if small.horizontalAdvance(subtitle) > space:
                    lines = self.split_summary(subtitle, small, space)
                    if lines:
                        target, visible = self.icon_rect(
                            bounds, count, footer.width(), title, lines[0]
                        )
            if lines or target.top() <= summary.bottom():
                summary.setRight(target.left() - 9)
            strip = index.data(Qt.DecorationRole).pixmap(QSize(ARMY_SLOT * count, ARMY_SLOT), 1.0)
            painter.drawPixmap(target, strip, QRect(0, 0, visible * ARMY_SLOT, ARMY_SLOT))
            painter.save()
            side = target.height()
            metrics = style(max(10, min(15, side // 3)), True)
            for i, quantity in enumerate(quantities[:visible]):
                text = str(quantity)
                width = max(metrics.height(), metrics.horizontalAdvance(text) + 6)
                badge = QRect(0, 0, width, metrics.height())
                badge.moveBottomRight(target.bottomRight() - QPoint((visible - 1 - i) * side, 0))
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor("#091522"))
                painter.drawRoundedRect(badge, 5, 5)
                painter.setPen(QColor("#f2f8ff"))
                painter.drawText(badge, Qt.AlignCenter, text)
            painter.restore()
        if lines:
            summary.setHeight((footer.top() - summary.top()) // 2)
            line(lines[1], summary, "#bed1df")
            line(lines[2], summary.translated(0, summary.height()), "#bed1df")
        else:
            if subtitle_width > summary.width():
                style(12)
            line(subtitle, summary, "#bed1df")
        painter.restore()


class OpeningTitle(QLabel):
    """Keep the header height stable as the selected army changes."""

    def __init__(self, style, *, wrap=False):
        super().__init__()
        self.wrap = wrap
        self.setObjectName(style)
        self.setTextFormat(Qt.PlainText)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def fitted(self):
        font, text, width = self.font(), self.text(), self.width()
        metrics = self.fontMetrics()
        if self.wrap and metrics.horizontalAdvance(text) > width:
            for size in (17, 13):
                font.setPixelSize(size)
                metrics = QFontMetrics(font)
                if metrics.horizontalAdvance(text) <= width:
                    return font, text
            lines = OpeningCard.split_summary(text, metrics, width)
            if lines and 2 * metrics.height() <= self.height():
                return font, "\n".join(lines[1:])
        return font, metrics.elidedText(text, Qt.ElideRight, width)

    def paintEvent(self, event):
        font, text = self.fitted()
        with QPainter(self) as painter:
            painter.setFont(font)
            painter.setPen(self.palette().windowText().color())
            painter.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft, text)


class OpeningList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setItemDelegate(OpeningCard(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.setInterval(650)
        self.hover.timeout.connect(self.show_summary)
        self.hover_row = -1
        self.verticalScrollBar().valueChanged.connect(self.cancel_summary)
        self.model().modelAboutToBeReset.connect(self.cancel_summary)

    def cancel_summary(self, *_):
        if self.hover_row >= 0:
            self.hover_row = -1
            self.hover.stop()
            QToolTip.hideText()

    def viewportEvent(self, event):
        kind = event.type()
        if kind == QEvent.ToolTip:
            return True
        if kind in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress, QEvent.DragEnter):
            self.cancel_summary()
        elif kind == QEvent.MouseMove and not event.buttons():
            idx = self.indexAt(event.position().toPoint()).row()
            if idx != self.hover_row:
                self.cancel_summary()
                if idx >= 0:
                    self.hover_row = idx
                    self.hover.start()
        return super().viewportEvent(event)

    def show_summary(self):
        pos = QCursor.pos()
        item = self.itemAt(self.viewport().mapFromGlobal(pos))
        if (
            item
            and self.row(item) == self.hover_row
            and self.isVisible()
            and not QApplication.mouseButtons()
        ):
            summary = escape(item.toolTip()).replace("\n", "<br>")
            QToolTip.showText(pos, summary, self.viewport(), self.visualItemRect(item))

    def resizeEvent(self, event):
        # Keep a visible selection in view, but respect scrolling to a different row.
        current = self.currentItem()
        old_height = event.oldSize().height()
        if current and old_height != event.size().height():
            row = self.visualItemRect(current)
            keep_visible = row.top() >= 0 and row.bottom() < old_height
        else:
            keep_visible = False
        super().resizeEvent(event)
        if keep_visible:
            self.scrollToItem(current)

    def add_opening(self, pack, name, subtitle, meta, tag, army, *, key=None, note="", armed=False):
        item = QListWidgetItem(name)
        item.setData(Qt.UserRole, key)
        units = tuple(kind for kind, _ in army)
        quantities = tuple(n for _, n in army)
        item.setData(OpeningCard.details, (subtitle, meta, tag, quantities, armed))
        text = "\n".join(
            filter(
                None, (name, subtitle, meta, tag, "Armed" if armed else "", ", ".join(units), note)
            )
        )
        item.setToolTip(text)
        item.setData(Qt.AccessibleTextRole, text)
        item.setSizeHint(QSize(190, OpeningCard.height))
        if units:
            item.setIcon(QIcon(pack.army_strip(units)))
        self.addItem(item)
        return item


def build_summary(build, info, *, armed=False):
    """Keep replay targets and recorded third-base starts separate from a practice cutoff."""
    lines = [
        build.name,
        f"{build.matchup}   ·   {info.tag or build.source}   ·   {stamp(build.cutoff)} practice",
    ]
    if info.tag:
        lines.append(TAGS[info.tag][2].split(". ")[0].rstrip(".") + ".")
    if info.units:
        lines.append(", ".join(info.units))
    if armed:
        lines[1] += "   ·   Armed"
    goals = timeline_goals(build)
    if goals:
        for mark in goals[:2]:
            prefix = "" if mark.recorded else "Sheet · "
            lines.append(f"{precise(mark.at)}   {prefix}{mark.title}")
    else:
        lines.extend(f"{stamp(c.at)}   {c.label}" for c in build.visible[:3])
    counts = counts_for(build)
    third = counts.third_start if counts else None
    bases = [cue.at for cue in build.visible if cue.structure == "Command Center"]
    third = third or (bases[1] if len(bases) >= 2 else None)
    if third and not any("third cc" in m.title.casefold() and m.at == third for m in goals[:2]):
        lines.append(f"{precise(third)}   Third CC starts")
    return "\n".join(lines)
