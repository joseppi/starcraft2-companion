"""Shared desktop opening cards and independently resizable browse panes."""

from html import escape

from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QSplitterHandle,
    QStyle,
    QStyledItemDelegate,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .artwork import GOLD
from .browsing.engagements.presentation import STYLES
from .map_hover import MapHover
from .model import precise, stamp
from .planning.catalog import TAGS, timeline_goals
from .planning.counts import counts_for
from .planning.readiness import build_benchmark
from .planning.spec import LOOPS
from .timeline import ARMY_SLOT
from .vod_ui import activate_link, show_choices, video_icon


class Divider(QSplitterHandle):
    def __init__(self, splitter):
        super().__init__(splitter.orientation(), splitter)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if self.orientation() == Qt.Orientation.Vertical:
            self.setAccessibleName("Resize preview sections")
            self.setToolTip("Drag to resize · Double-click to restore proportions")
        elif isinstance(splitter, PreviewSplit):
            self.setAccessibleName("Resize units and production history")
            self.setToolTip("Drag to resize · Double-click to restore proportions")
        else:
            self.setAccessibleName("Resize sidebar")
            self.setToolTip("Drag to resize · Double-click to restore automatic width")

    def paintEvent(self, event):
        active = self.underMouse() or self.hasFocus()
        with QPainter(self) as p:
            width, height = self.width(), self.height()
            if self.orientation() == Qt.Orientation.Vertical:
                p.translate(width, 0)
                p.rotate(90)
                width, height = height, width
            x = width // 2
            p.fillRect(x, 0, 1, height, QColor("#27394d"))
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#69e3cb" if active else "#546e88"))
            p.drawRoundedRect(x - 2, height // 2 - 25, 5, 50, 2.5, 2.5)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.splitter().reset_sizes()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        vertical = self.orientation() == Qt.Orientation.Vertical
        back, forward = (
            (Qt.Key.Key_Up, Qt.Key.Key_Down) if vertical else (Qt.Key.Key_Left, Qt.Key.Key_Right)
        )
        if event.key() in (back, forward):
            pos = self.y() if vertical else self.x()
            self.moveSplitter(pos + (16 if event.key() == forward else -16))
        elif event.key() == Qt.Key.Key_Home:
            self.splitter().reset_sizes()
        else:
            super().keyPressEvent(event)


class SidebarSplit(QSplitter):
    def __init__(self, folder, key, sidebar, detail, empty, heading):
        super().__init__(Qt.Orientation.Horizontal)
        self.settings = QSettings(str(folder / "windows.ini"), QSettings.Format.IniFormat)
        self.key = "sidebars/" + key
        self.collapsed_key = "sidebarsHidden/" + key
        self.preferred = self.settings.value(self.key, 0, type=int)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(22)
        self.sidebar = sidebar
        self.rail = QWidget()
        self.toggle = QPushButton("‹")
        self.reopen = QPushButton("›")
        for control, title in ((self.toggle, "Hide build list"), (self.reopen, "Show build list")):
            control.setFixedSize(29, 28)
            control.setToolTip(title)
            control.setAccessibleName(title)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.setStyleSheet("padding:0; font:600 19px 'Segoe UI';")
            control.clicked.connect(lambda: self.set_collapsed(not self.sidebar.isHidden()))
        heading.addWidget(self.toggle)
        rail = QVBoxLayout(self.rail)
        rail.setContentsMargins(0, 0, 0, 0)
        rail.addWidget(self.reopen)
        rail.addStretch()
        self.rail.setFixedWidth(30)
        side = QWidget()
        stack = QVBoxLayout(side)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.addWidget(sidebar)
        stack.addWidget(self.rail)
        self.addWidget(side)
        pane = QWidget()
        content = QVBoxLayout(pane)
        content.setContentsMargins(0, 0, 0, 0)
        content.addWidget(detail)
        content.addWidget(empty)
        self.addWidget(pane)
        self.setStretchFactor(0, 0)
        self.setStretchFactor(1, 1)
        self.set_collapsed(self.settings.value(self.collapsed_key, False, type=bool))
        self.splitterMoved.connect(self.remember)

    def set_collapsed(self, collapsed):
        self.sidebar.setVisible(not collapsed)
        self.rail.setVisible(collapsed)
        self.setHandleWidth(7 if collapsed else 18)
        self.handle(1).setEnabled(not collapsed)
        self.settings.setValue(self.collapsed_key, collapsed)
        self.fit()

    def createHandle(self):
        return Divider(self)

    def remember(self, pos, index):
        if self.sidebar.isHidden():
            return
        self.preferred = pos
        self.settings.setValue(self.key, pos)

    def reset_sizes(self):
        self.preferred = 0
        self.settings.remove(self.key)
        self.fit()

    def default_width(self, available):
        return max(326, min(470, available // 4))

    def fit(self):
        # Preserve the user's preferred width across temporary window constraints.
        available = self.width() - self.handleWidth()
        sidebar = self.sidebar
        if sidebar.isHidden():
            self.widget(0).setMaximumWidth(30)
            self.setSizes([30, available - 30])
            return
        self.widget(0).setMaximumWidth(max(sidebar.minimumWidth(), (available - 1) // 2))
        width = min(
            self.preferred or self.default_width(available),
            self.widget(0).maximumWidth(),
            sidebar.maximumWidth(),
        )
        self.setSizes([width, available - width])

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class PreviewSplit(QSplitter):
    """Keep the chosen proportions even when a small window constrains a pane."""

    proportions_changed = Signal()

    def __init__(self, folder, key, defaults=(45, 55), orientation=Qt.Orientation.Vertical):
        super().__init__(orientation)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(12)
        self.settings = (
            QSettings(str(folder / "windows.ini"), QSettings.Format.IniFormat) if folder else None
        )
        self.key = "previewSplits/" + key
        self.collapse_key = "previewCollapsed/" + key
        self.collapsed = set()
        self.defaults = list(defaults)
        self.preferred = self.defaults.copy()
        if self.settings:
            saved = self.settings.value(self.key)
            if isinstance(saved, list) and len(saved) in (2, 3):
                try:
                    sizes = [int(value) for value in saved]
                except (TypeError, ValueError):
                    sizes = []
                if sizes and all(0 < size < 100000 for size in sizes):
                    if len(sizes) == len(self.defaults):
                        self.preferred = sizes
                    elif len(self.defaults) == 2:
                        # Preserve the old timeline share when replacing the three-row view.
                        self.preferred = [sizes[0], sum(sizes[1:])]
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        return Divider(self)

    def remember(self, pos, index):
        sizes = self.sizes()
        if all(sizes) and not self.collapsed:
            self.preferred = sizes
            if self.settings:
                self.settings.setValue(self.key, sizes)
                self.settings.sync()
            self.proportions_changed.emit()

    def foldable(self, index, panel, content):
        key = f"{self.collapse_key}/{panel.accessibleName()}"
        expanded_max = panel.maximumHeight()

        def fold(collapsed):
            if collapsed:
                self.collapsed.add(index)
            else:
                self.collapsed.discard(index)
            content.setVisible(not collapsed)
            panel.layout().activate()
            panel.setMaximumHeight(panel.sizeHint().height() if collapsed else expanded_max)
            name = panel.accessibleName()
            panel.toggle.setText(("▸  " if collapsed else "▾  ") + name.upper())
            tip = ("Expand " if collapsed else "Collapse ") + name
            panel.toggle.setToolTip(tip)
            panel.toggle.setAccessibleName(tip)
            if self.settings:
                self.settings.setValue(key, collapsed)
                self.settings.sync()
            self.fit()

        panel.toggle.toggled.connect(fold)
        if self.settings and self.settings.value(key, False, type=bool):
            panel.toggle.setChecked(True)

    def reset_sizes(self):
        self.preferred = self.defaults.copy()
        for i in tuple(self.collapsed):
            self.widget(i).toggle.setChecked(False)
        if self.settings:
            self.settings.remove(self.key)
            self.settings.sync()
        self.fit()
        self.proportions_changed.emit()

    def fit(self):
        # QSplitter clamps small inputs to the pane minimum before distributing space.
        self.setSizes(
            [
                0 if i in self.collapsed else round(10000 * size / sum(self.preferred))
                for i, size in enumerate(self.preferred)
            ]
        )

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()


class OpeningCard(QStyledItemDelegate):
    """Draw links in the subtitle without creating a child window per card."""

    details = Qt.ItemDataRole.UserRole + 1
    default_choice = Qt.ItemDataRole.UserRole + 2
    arriving = Qt.ItemDataRole.UserRole + 3
    links = Qt.ItemDataRole.UserRole + 4
    map_card = Qt.ItemDataRole.UserRole + 5
    replay_ticket = Qt.ItemDataRole.UserRole + 8
    build_card = Qt.ItemDataRole.UserRole + 9
    height = 96
    link_step = 24

    def __init__(self, view):
        super().__init__(view)
        self.icons = {}
        self.regions = {}
        self.hovered = None
        view.model().modelAboutToBeReset.connect(self.regions.clear)

    def text_percent(self):
        return getattr(self.parent().window(), "text_percent", 100)

    def sizeHint(self, option, index):
        if data := index.data(self.build_card):
            scale = self.text_percent() / 100
            width = self.parent().viewport().width() - 4
            return QSize(1, round(data.height_for(width, scale) * scale) + 9)
        if item := index.data(self.replay_ticket):
            from .browsing.opening_ticket import layout

            scale = self.text_percent() / 100
            width = self.parent().viewport().width() - 4
            return QSize(1, round(layout(item.card, width, scale).height * scale) + 9)
        size = super().sizeHint(option, index)
        size.setHeight(round(size.height() * max(100, self.text_percent()) / 100))
        return size

    def link_at(self, index, rect, pos):
        # Use the exact painted rectangles, including font rounding on fractional displays.
        if not index.isValid() or index.row() not in self.regions:
            return None
        size, boxes = self.regions[index.row()]
        if size == rect.size():
            local = pos - rect.topLeft()
            for link, box in boxes:
                if box.contains(local) and link in (index.data(self.links) or ()):
                    return link, box.translated(rect.topLeft())
        return None

    def paint_links(self, painter, index, rect, area, links, separator):
        x = area.left()
        if separator:
            painter.setPen(QColor("#9eb6ce"))
            painter.drawText(
                QRect(x, area.top(), 14, area.height()), Qt.AlignmentFlag.AlignCenter, "·"
            )
            x += 14
        boxes = []
        step = (area.right() - x + 1) // len(links)
        for link in links:
            box = QRect(x, area.top() + (area.height() - 18) // 2, step - 2, 18)
            boxes.append((link, box.translated(-rect.topLeft())))
            if self.hovered == (link, box):
                painter.setPen(QPen(QColor("#7dbfe0")))
                painter.setBrush(QColor("#28465c"))
                painter.drawRoundedRect(box.adjusted(0, 0, -1, -1), 4, 4)
            if link.platform not in self.icons:
                self.icons[link.platform] = video_icon(link.platform)
            self.icons[link.platform].paint(painter, box.adjusted(2, 1, -2, -1))
            if len(link.choices) > 1:
                painter.setPen(QPen(QColor("#f4f8ff"), 1.5))
                x0, y0 = box.right() - 4, box.bottom() - 3
                painter.drawLine(x0, y0, x0 + 2, y0 + 2)
                painter.drawLine(x0 + 2, y0 + 2, x0 + 4, y0)
            x += step
        self.regions[index.row()] = rect.size(), boxes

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
        if count == 4 and available < 4 * 20:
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
        if index.data(self.arriving):
            return
        if data := index.data(self.build_card):
            from .cards import CardChrome

            scale = self.text_percent() / 100
            rect = option.rect.adjusted(0, 0, -4, -9)
            details = index.data(self.details) or ("", "", "", (), False)
            armed = bool(details[4])
            default = bool(index.data(self.default_choice))
            links = index.data(self.links) or ()
            hovered_link = self.hovered[0] if self.hovered else None
            status = "Auto" if armed else ("Default" if default else "")
            art = getattr(self.parent(), "build_art", None) or getattr(
                self.parent(), "replay_art", None
            )
            data.draw(
                painter,
                rect,
                art,
                scale,
                CardChrome(
                    selected=bool(option.state & QStyle.StateFlag.State_Selected),
                    hovered=bool(option.state & QStyle.StateFlag.State_MouseOver),
                    status_badge=status,
                    status_accent=armed,
                    links=links,
                    hovered_link=hovered_link,
                ),
            )
            boxes = [
                (link, box.translated(-option.rect.topLeft()))
                for link, box in data.link_boxes(rect, links, scale)
            ]
            self.regions[index.row()] = option.rect.size(), boxes
            return
        if item := index.data(self.replay_ticket):
            from .browsing.ticket_art import draw_ticket, video_boxes

            scale = self.text_percent() / 100
            rect = option.rect.adjusted(0, 0, -4, -9)
            draw_ticket(
                painter,
                rect,
                item,
                {item.card.race: self.parent().replay_art},
                bool(option.state & QStyle.StateFlag.State_Selected),
                bool(option.state & QStyle.StateFlag.State_MouseOver),
                scale,
            )
            boxes = [
                (link, box.translated(-rect.topLeft()))
                for link, box in video_boxes(rect, item, scale)
            ]
            self.regions[index.row()] = option.rect.size(), boxes
            return
        data = index.data(self.details)
        if not data:
            super().paint(painter, option, index)
            return
        subtitle, meta, tag, quantities, armed = data
        links = index.data(self.links) or ()
        separator = 14 if links and subtitle else 0
        reserve = self.link_step * len(links) + separator
        count = len(quantities)
        selected = option.state & QStyle.StateFlag.State_Selected
        hovered = option.state & QStyle.StateFlag.State_MouseOver
        card = option.rect.adjusted(0, 1, -5, -6)
        bounds = card.adjusted(11, 7, -10, -7)
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        painter.setPen(QPen(QColor("#418982" if selected else "#344e69" if hovered else "#223247")))
        painter.setBrush(QColor("#193538" if selected else "#19293b" if hovered else "#111c2a"))
        painter.drawRoundedRect(card, 9, 9)
        font = QFont(option.font)
        scale = self.text_percent() / 100
        extra = max(0, round(20 * scale) - 20)

        def style(size, bold=False):
            font.setPixelSize(round(size * scale))
            font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
            painter.setFont(font)
            return painter.fontMetrics()

        def line(text, area, color):
            painter.setPen(QColor(color))
            metrics = painter.fontMetrics()
            text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, area.width())
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

        # This line has reserved space. Eliding a rounded font advance can cut
        # the last digits off TvT timings on fractional Windows display scales.
        clock = meta.partition("  ·  ")[2]
        timed = clock.startswith(("Ready ", "Est. ", "by ", "Cutoff "))
        room = bounds.width() - 8 - count * 32 - (15 if armed else 0)
        if timed and style(12).horizontalAdvance(meta) + 2 > room:
            meta = clock
        footer = QRect(
            bounds.left(), bounds.bottom() - 21, style(12).horizontalAdvance(meta) + 2, 22
        )
        painter.setPen(QColor(GOLD if clock.startswith("Ready ") else "#a8bed6"))
        painter.drawText(footer, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, meta)
        if tag and (
            not timed or footer.width() + style(12, True).horizontalAdvance(tag) + 22 <= room
        ):
            palette = STYLES if isinstance(index.data(Qt.ItemDataRole.UserRole), str) else TAGS
            fg, bg, _ = palette[tag]
            badge = QRect(
                footer.right() + 9, footer.top(), style(12, True).horizontalAdvance(tag) + 14, 22
            )
            painter.setBrush(QColor(bg))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(QColor(fg))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, tag)
            footer.setRight(badge.right())
        if armed:
            label = QRect(
                footer.right() + 9, footer.top(), style(12).horizontalAdvance("Auto") + 2, 22
            )
            if bounds.right() - label.right() >= 8 + min(3, count) * 40:
                line("Auto", label, "#69e3cb")
                footer.setRight(label.right())
            else:
                dot = QRect(label.left(), label.top() + 8, 7, 7)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#69e3cb"))
                painter.drawEllipse(dot)
                footer.setRight(dot.right())

        name = index.data()
        title = QRect(bounds.left(), bounds.top(), bounds.width(), 20 + extra)
        default = index.data(self.default_choice)
        if default:
            width = style(11, True).horizontalAdvance("Default") + 15
            flag = QRect(bounds.right() - width + 1, bounds.top(), width, 19)
            painter.setBrush(QColor("#f4f8ff"))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(flag, 9, 9)
            painter.setPen(QColor("#102032"))
            painter.drawText(flag, Qt.AlignmentFlag.AlignCenter, "Default")
            title.setRight(flag.left() - 6)
        color = "#a0fff0" if selected else "#edf4ff"
        metrics = style(14, True)
        if metrics.horizontalAdvance(name) > title.width():
            metrics = style(13, True)
        block = title.adjusted(0, 0, 0, 14 + extra)
        flags = (
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextWordWrap
        )
        wrapped = metrics.horizontalAdvance(name) > title.width() and block.contains(
            metrics.boundingRect(block, flags, name)
        )
        if wrapped:
            title = block
            painter.setPen(QColor(color))
            painter.drawText(title, flags, name)
        else:
            line(name, title, color)
            if not default:
                title.setWidth(min(bounds.width(), metrics.horizontalAdvance(name)))
        if default:
            title.setWidth(bounds.width())

        if subtitle.startswith(name.removeprefix("★  ") + " → "):
            subtitle = subtitle[subtitle.index("→") :]
        summary = QRect(
            bounds.left(), title.bottom() + 1, bounds.width(), (18 if wrapped else 20) + extra
        )
        subtitle_width = style(12 if wrapped else 13).horizontalAdvance(subtitle)
        lines = None
        # The army always gets the same space, with or without video links.
        # Fit links to the text column and keep the full metadata in the map preview.
        if count:
            target, visible = self.icon_rect(bounds, count, footer.width(), title, subtitle_width)
            if target.top() <= summary.bottom():
                summary.setRight(target.left() - 9)
        space = summary.width()
        if links and subtitle_width + reserve > space:
            small = style(12)
            text_width = small.horizontalAdvance(subtitle)
            step = max(18, min(self.link_step, (space - text_width - separator) // len(links)))
            reserve = step * len(links) + separator
            if text_width + reserve > space:
                if not wrapped:
                    second = target.left() - bounds.left() - 8 if count else space
                    lines = self.split_summary(subtitle, small, min(space - reserve, second))
                if not lines:
                    # Three or four platforms can take the entire row on compact screens.
                    subtitle = ""
                    reserve = min(self.link_step * len(links), space)
        elif count and not wrapped and subtitle_width > space:
            small = style(12)
            if small.horizontalAdvance(subtitle) > space:
                lines = self.split_summary(subtitle, small, space)
                if lines:
                    target, visible = self.icon_rect(bounds, count, footer.width(), title, lines[0])
                    summary.setRight(target.left() - 9)
        if count:
            strip = index.data(Qt.ItemDataRole.DecorationRole).pixmap(
                QSize(ARMY_SLOT * count, ARMY_SLOT), 1.0
            )
            painter.drawPixmap(target, strip, QRect(0, 0, visible * ARMY_SLOT, ARMY_SLOT))
            painter.save()
            side = target.height()
            metrics = style(max(10, min(15, side // 3)), True)
            for i, quantity in enumerate(quantities[:visible]):
                text = str(quantity)
                width = max(metrics.height(), metrics.horizontalAdvance(text) + 6)
                badge = QRect(0, 0, width, metrics.height())
                badge.moveBottomRight(target.bottomRight() - QPoint((visible - 1 - i) * side, 0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#091522"))
                painter.drawRoundedRect(badge, 5, 5)
                painter.setPen(QColor("#f2f8ff"))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
            painter.restore()
        if links:
            summary.setRight(summary.right() - reserve)
            metrics = style(12 if wrapped or subtitle_width > summary.width() else 13)
            first = (
                lines[1]
                if lines
                else metrics.elidedText(subtitle, Qt.TextElideMode.ElideRight, summary.width())
            )
            length = min(summary.width(), metrics.horizontalAdvance(first))
            area = QRect(summary.left() + length, summary.top(), reserve, summary.height())
            self.paint_links(painter, index, option.rect, area, links, bool(subtitle))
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
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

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
        return font, metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)

    def paintEvent(self, event):
        font, text = self.fitted()
        with QPainter(self) as painter:
            painter.setFont(font)
            painter.setPen(self.palette().windowText().color())
            painter.drawText(
                self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text
            )


class OpeningList(QListWidget):
    def __init__(self, folder=None):
        super().__init__()
        self.folder = folder
        self.map_hover = None
        self.setItemDelegate(OpeningCard(self))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.setInterval(650)
        self.hover.timeout.connect(self.show_summary)
        self.hover_row = -1
        self.pressed_link = None
        self.verticalScrollBar().valueChanged.connect(self.cancel_summary)
        self.model().modelAboutToBeReset.connect(self.cancel_summary)

    def cancel_summary(self, *_, crossing=False):
        if self.map_hover:
            self.map_hover.dismiss(crossing=crossing)
        if self.hover_row >= 0:
            self.hover_row = -1
            self.hover.stop()
            QToolTip.hideText()
        delegate = self.itemDelegate()
        if delegate.hovered is not None:
            delegate.hovered = None
            self.viewport().unsetCursor()
            self.viewport().update()

    def link_at(self, pos):
        index = self.indexAt(pos)
        return self.itemDelegate().link_at(index, self.visualRect(index), pos)

    def viewportEvent(self, event):
        kind = event.type()
        if kind == QEvent.Type.ToolTip:
            return True
        if (
            kind
            in (
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonDblClick,
                QEvent.Type.MouseButtonRelease,
            )
            and event.button() == Qt.MouseButton.LeftButton
        ):
            target = self.link_at(event.position().toPoint())
            if kind == QEvent.Type.MouseButtonRelease:
                pressed, self.pressed_link = self.pressed_link, None
                if pressed:
                    if pressed == target:
                        link, box = pressed
                        anchor = self.viewport().mapToGlobal(box.bottomLeft() + QPoint(0, 4))
                        activate_link(self, link, anchor)
                    return True
            elif target:
                self.cancel_summary()
                self.pressed_link = target if kind == QEvent.Type.MouseButtonPress else None
                return True
        if kind in (QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.DragEnter):
            self.pressed_link = None
        if kind in (
            QEvent.Type.Leave,
            QEvent.Type.Hide,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.DragEnter,
            QEvent.Type.WindowDeactivate,
        ):
            self.cancel_summary(crossing=kind == QEvent.Type.Leave)
        elif kind == QEvent.Type.MouseMove and not event.buttons():
            pos = event.position().toPoint()
            idx = self.indexAt(pos).row()
            target = self.link_at(pos)
            if idx != self.hover_row or target != self.itemDelegate().hovered:
                self.cancel_summary(crossing=not target)
                if target:
                    self.itemDelegate().hovered = target
                    self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                    self.viewport().update()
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
            target = self.link_at(self.viewport().mapFromGlobal(pos))
            if not target and self.folder:
                card = item.data(OpeningCard.map_card)
                if card and card.title:
                    if self.map_hover is None:
                        self.map_hover = MapHover(self, self.folder)
                    rect = self.visualItemRect(item)
                    rect.moveTopLeft(self.viewport().mapToGlobal(rect.topLeft()))
                    self.map_hover.request(card, rect, pos)
                elif card:
                    QToolTip.showText(pos, escape(card.detail or item.text()), self.viewport())
                return
            summary = escape(target[0].label if target else item.toolTip()).replace("\n", "<br>")
            QToolTip.showText(pos, summary, self.viewport(), self.visualItemRect(item))

    def contextMenuEvent(self, event):
        keyboard = event.reason() == event.Reason.Keyboard
        item = self.currentItem() if keyboard else self.itemAt(event.pos())
        links = item.data(OpeningCard.links) if item else None
        if not links:
            return super().contextMenuEvent(event)
        pos = (
            self.viewport().mapToGlobal(self.visualItemRect(item).center())
            if keyboard
            else event.globalPos()
        )
        show_choices(self, links, pos)

    def resizeEvent(self, event):
        if self.map_hover:
            self.map_hover.dismiss()
        # Keep a visible selection in view, but respect scrolling to a different row.
        current = self.currentItem()
        old_height = event.oldSize().height()
        if current and old_height != event.size().height():
            row = self.visualItemRect(current)
            keep_visible = row.top() >= 0 and row.bottom() < old_height
        else:
            keep_visible = False
        super().resizeEvent(event)
        if hasattr(self, "replay_art") and event.oldSize().width() != event.size().width():
            self.doItemsLayout()
        if keep_visible:
            self.scrollToItem(current)

    def add_opening(
        self,
        pack,
        name,
        subtitle,
        meta,
        tag,
        army,
        *,
        key=None,
        note="",
        armed=False,
        links=(),
        map_card=None,
        replay_card=None,
    ):
        item = QListWidgetItem(name)
        if replay_card:
            from .browsing.tickets import ticket

            self.replay_art = pack
            self.setUniformItemSizes(False)
            item.setData(OpeningCard.replay_ticket, ticket((replay_card,), links))
        item.setData(Qt.ItemDataRole.UserRole, key)
        units = tuple(kind for kind, _ in army)
        quantities = tuple(n for _, n in army)
        item.setData(OpeningCard.details, (subtitle, meta, tag, quantities, armed))
        if links:
            item.setData(OpeningCard.links, links)
        if map_card:
            item.setData(OpeningCard.map_card, map_card)
        amounts = ", ".join(f"{n} × {kind}" for kind, n in army)
        text = "\n".join(
            filter(None, (name, subtitle, meta, tag, "Auto" if armed else "", amounts, note))
        )
        item.setToolTip(text)
        extra = [map_card.title, map_card.detail] if map_card else []
        item.setData(
            Qt.ItemDataRole.AccessibleTextRole,
            "\n".join([text, *extra, *(link.label for link in links)]),
        )
        item.setSizeHint(QSize(190, OpeningCard.height))
        if units:
            item.setIcon(QIcon(pack.army_strip(units)))
        self.addItem(item)
        return item


def build_subtitle(build, info, *, with_map=True, point=None):
    """Avoid repeating an army target already used as a tournament card's title."""
    if build.name not in (info.title, info.tournament_name(build.player)):
        return point.title_for(info) if point else info.title
    if not with_map:
        return build.track.played[:10] if build.track else build.player
    opponent = build.track.opponent if build.track else ""
    return "   ·   ".join(
        filter(None, [f"vs {opponent}" if opponent else build.player, build.map_name])
    )


def build_summary(build, info, *, armed=False, point=None):
    """Keep replay targets and recorded third-base starts separate from a practice cutoff."""
    lines = [
        build.name,
        f"{build.matchup}   ·   {info.tag or build.source}   ·   {stamp(build.cutoff)} practice",
    ]
    if info.tag:
        lines.append(TAGS[info.tag][2].split(". ")[0].rstrip(".") + ".")
    point = point or build_benchmark(build, info)
    if point:
        lines.append(point.details)
        if point.label != "Cutoff":
            lines.append(point.hint)
    elif info.units:
        lines.append(", ".join(info.units))
    if armed:
        lines[1] += "   ·   Automatic practice"
    goals = timeline_goals(build)
    if goals:
        for mark in goals[:2]:
            if point and point.frame == round(mark.at * LOOPS):
                continue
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
