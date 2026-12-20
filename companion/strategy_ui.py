"""Game Plan's pinned matchup defaults and fixed live melee map pool."""

from functools import partial

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QFrame,
    QMenu,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QWidget,
)

from . import map_depot, map_preview
from .browsing.jobs import Jobs
from .browsing.plan_card import benchmark_columns, draw_opening, draw_plan_panel
from .browsing.ticket_art import GOLD, icons
from .ladder import LADDER, LADDER_MAPS, characteristics
from .map_hover import MapButton
from .maps import DEFAULT
from .play.ticket_art import ACCENT, COLORS, INK, font, line
from .sidebar import Divider, OpeningTitle
from .widgets import art_scale, box, button, label

DISTANCES = ("Ground distance", "Air distance", "Main → natural", "Natural → third")
COLORS_BY_LENGTH = {
    "Short": "#96dafa",
    "Typical": "#dee6f1",
    "Long": "#ffcc82",
    "Varies": "#c6b5f6",
}
OPPONENTS = ("Protoss", "Zerg", "Terran")
TRAIT_SPACING = 22


def traits_height(board):
    rows = len(DISTANCES) // board.metric_cols
    return round((12 + TRAIT_SPACING * rows) * board.scale)


def outlined_text(p, x, baseline, text, face, color, stroke):
    path = QPainterPath()
    path.addText(x, baseline, face, text)
    outline = QPen(
        QColor("#060d18"),
        stroke,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    p.strokePath(path, outline)
    p.fillPath(path, QColor(color))


class PlanSplit(QSplitter):
    """Keep the preferred proportions for each number of visible panels."""

    changed = Signal()

    def __init__(self, page, name, orientation=Qt.Orientation.Horizontal):
        super().__init__(orientation)
        self.settings = page.memory
        self.name = name
        self.setChildrenCollapsible(False)
        self.setHandleWidth(12)
        self.splitterMoved.connect(self.remember)

    def createHandle(self):
        handle = Divider(self)
        handle.setAccessibleName("Resize Game Plan panels")
        handle.setToolTip("Drag to resize · Double-click to reset")
        return handle

    @property
    def key(self):
        count = sum(not self.widget(i).isHidden() for i in range(self.count()))
        return f"gamePlan/{self.name}/{count}"

    def remember(self):
        sizes = [size for size in self.sizes() if size]
        if len(sizes) > 1:
            self.settings.setValue(self.key, sizes)
        self.changed.emit()

    def reset_sizes(self):
        self.settings.remove(self.key)
        self.fit()

    def fit(self):
        indices = [i for i in range(self.count()) if not self.widget(i).isHidden()]
        if not indices:
            return
        sizes = self.settings.value(self.key)
        try:
            sizes = [int(x) for x in sizes] if isinstance(sizes, list) else []
        except (ValueError, TypeError):
            sizes = []
        if len(sizes) != len(indices) or any(v <= 0 or v > 100000 for v in sizes):
            sizes = [100] * len(indices)
            if self.name == "strategy" and len(indices) > 1:
                # Leave room for two columns of traits whenever all three
                # matchups can still fit. Never override a user-set split.
                free = max(1, self.width() - self.handleWidth() * (len(indices) - 1))
                scale = art_scale(self) * getattr(self.window(), "text_percent", 100) / 100
                target = round(328 * scale)
                share = 0.30 if len(indices) == 4 else 0.54
                peers = len(indices) - 1
                if free - target < round(186 * scale) * peers:
                    target = 0
                first = max(target, round(share * free))
                sizes = [max(1, first)] + [(free - first) / peers] * peers
        widths = [0] * self.count()
        for i, size in zip(indices, sizes, strict=True):
            widths[i] = round(10000 * size / sum(sizes))
        self.setSizes(widths)
        self.changed.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class MapCell(MapButton):
    def __init__(self, board, name):
        super().__init__()
        self.board = board
        self.name = name
        self.image = None
        self.banner_hint = "Loading terrain…"
        self.values = characteristics(name)
        summary = " · ".join(
            f"{label} {value}" for label, value in zip(DISTANCES, self.values, strict=True)
        )
        self.setAccessibleName(f"{name} · {summary}")
        self.setToolTip(
            f"{name}\n{summary}\nCompared with the live 1v1 melee pool."
            + ("\nVaries with starting positions." if "Varies" in self.values else "")
        )

    def loaded(self, preview):
        if preview and not preview.image.isNull():
            self.image = preview.image
        else:
            self.banner_hint = "Terrain unavailable"
        self.update()

    def banner_rect(self):
        # Leave the comparison labels outside the map button's click target.
        return self.rect().adjusted(0, 0, 0, -traits_height(self.board))

    def map_rect(self):
        if self.image is None or self.image.isNull():
            return QRect()
        return self.banner_rect()

    def open_map(self):
        if not self.map_rect().isEmpty():
            from .map_board import open_board

            open_board(self, self.name, self.image)

    def paint_terrain(self, p, banner, pad):
        area = self.rect()
        if area.isEmpty():
            return
        scale = self.board.scale
        if not self.map_rect().isEmpty():
            # One continuous, aspect-preserving crop behind the title and all four traits.
            ratio = min(self.image.width() / area.width(), self.image.height() / area.height())
            source = QRectF(0, 0, area.width() * ratio, area.height() * ratio)
            source.moveCenter(QRectF(self.image.rect()).center())
            p.drawImage(QRectF(area), self.image, source)
        else:
            p.fillRect(area, QColor("#21364c"))
            hint = banner.adjusted(pad, 0, -pad, 0)
            hint.setHeight(banner.height() // 2)
            line(p, hint, self.banner_hint, round(13 * scale), "#b8cce1")
        shade = QLinearGradient(0, banner.height() * 0.4, 0, area.height())
        shade.setColorAt(0, QColor(5, 12, 22, 0))
        shade.setColorAt(0.55, QColor(5, 12, 22, 108))
        shade.setColorAt(1, QColor(5, 12, 22, 170))
        p.fillRect(area, shade)

    def paintEvent(self, event):
        scale = self.board.scale
        s = lambda x: round(x * scale)
        selected = self.board.selected[0] == self.name
        with QPainter(self) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            pad = s(11)
            banner = self.banner_rect()
            self.paint_terrain(p, banner, pad)
            if selected:
                p.fillRect(0, 0, s(3), self.height() - 1, QColor("#5fbfe8"))
            title = self.name.removesuffix(" LE")
            title_font = font(s(20), True)
            if QFontMetrics(title_font).horizontalAdvance(title) > self.width() - 2 * pad:
                title_font = font(s(16), True)
            outlined_text(p, pad, banner.height() - s(7), title, title_font, "#f8fbff", 4 * scale)

            cols = self.board.metric_cols
            width = self.width() // cols
            face = font(self.board.label_size, True)
            metrics = QFontMetrics(face)
            stroke = 3 * scale
            if cols == 2:
                p.setPen(QColor(220, 235, 255, 90))
                p.drawLine(width, banner.height() + s(6), width, self.height() - s(8))
            rows = len(DISTANCES) // cols
            for n, (key, value) in enumerate(zip(DISTANCES, self.values, strict=True)):
                col, row = divmod(n, rows)
                y = banner.height() + s(21 + TRAIT_SPACING * row)
                right = (col + 1) * width - pad - metrics.horizontalAdvance(value)
                outlined_text(p, col * width + pad, y, key, face, "#dce9f8", stroke)
                outlined_text(p, right, y, value, face, COLORS_BY_LENGTH[value], stroke)
            p.fillRect(0, self.height() - 1, self.width(), 1, QColor("#2c4157"))


class Slot(QWidget):
    """Two independent click targets, one editable reference."""

    def __init__(self, board, name, column):
        super().__init__()
        self.board = board
        self.page = board.page
        self.name = name
        self.column = column
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hover = False
        self.primary = self.backup = None
        self._hover_key = None
        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(450)
        self.hover_timer.timeout.connect(self._show_hover)

    @property
    def group(self):
        return self.page.groups[self.column + 1]

    def refresh(self):
        cfg = self.page.service.presets
        self.primary = next(
            (k for k in cfg.entries(self.name, self.group) if k in self.page.records), None
        )
        self.backup = next(
            (
                k
                for k in cfg.choices(self.name, self.group)
                if k != self.primary and k in self.page.records
            ),
            None,
        )
        title = f"{self.name} · {self.group}"
        for key, prefix in ((self.primary, ""), (self.backup, "Default · ")):
            if key:
                record = self.page.records[key]
                title += f"\n{prefix}{record.title}\n{record.point.details}"
        self.setAccessibleName(title)
        self.setToolTip(title + "\nDrop an opening here or use the menu to change it.")
        self.update()

    def accepts(self, event):
        return (
            event.source() is self.page.backlog and self.page.drag_key(event) in self.page.records
        )

    def dragEnterEvent(self, event):
        self._cancel_hover()
        if self.accepts(event):
            self.hover = True
            self.update()
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.hover = False
        self.update()
        event.accept()

    def dropEvent(self, event):
        self.hover = False
        if self.accepts(event):
            self.assign(self.page.drag_key(event))
            event.acceptProposedAction()
        self.update()

    def assign(self, key):
        self.page.assign(self.name, self.group, key)

    def choose(self, key):
        if key:
            self.board.select(self.name, self.group, key)
        else:
            self.menu()

    def _hovered_key(self, pos):
        if not (self.primary or self.backup) or self.menu_rect().contains(pos):
            return None
        _, bottom = self.choice_rects()
        if not bottom.isEmpty() and pos.y() >= bottom.top():
            return self.backup
        return self.primary or self.backup

    def _cancel_hover(self):
        self.hover_timer.stop()
        self._hover_key = None
        self.page.hide_timeline_hover()

    def _show_hover(self):
        if not self.isVisible() or self._hover_key is None:
            return
        rect = self.rect()
        rect.moveTopLeft(self.mapToGlobal(rect.topLeft()))
        self.page.show_timeline_hover(self._hover_key, rect, QCursor.pos())

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip and (self.primary or self.backup):
            return True
        return super().event(event)

    def mouseMoveEvent(self, event):
        if not event.buttons():
            key = self._hovered_key(event.position().toPoint())
            if key != self._hover_key:
                self._cancel_hover()
                if key is not None:
                    self._hover_key = key
                    self.hover_timer.start()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._cancel_hover()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self._cancel_hover()
        super().hideEvent(event)

    def mousePressEvent(self, event):
        self._cancel_hover()
        if event.button() != Qt.MouseButton.LeftButton:
            return super().mousePressEvent(event)
        pt = event.position().toPoint()
        if self.menu_rect().contains(pt):
            self.menu()
        else:
            _, bottom = self.choice_rects()
            if not bottom.isEmpty() and pt.y() >= bottom.top():
                self.choose(self.backup)
            else:
                self.choose(self.primary or self.backup)

    def contextMenuEvent(self, event):
        self.menu()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Menu, Qt.Key.Key_Space):
            self.menu()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.choose(self.primary or self.backup)
        elif event.key() == Qt.Key.Key_Delete and self.primary:
            self.assign(None)
        else:
            super().keyPressEvent(event)

    def menu(self):
        menu = QMenu(self)
        if self.primary:
            menu.addAction(
                "Use for next game", lambda: self.page.queue(self.primary, self.name, self.group)
            )
            menu.addAction("Open in Library", lambda: self.page.open_details(self.primary))
            menu.addAction("Clear slot", lambda: self.assign(None))
        if self.backup:
            menu.addAction(
                "Use default for next game",
                lambda: self.page.queue(self.backup, self.name, self.group),
            )
        choices = menu.addMenu("Replace opening") if self.primary else menu
        self.page.opening_menu(choices, self.assign, self.group)
        menu.exec(self.mapToGlobal(self.rect().topRight()))
        menu.deleteLater()

    def choice_rects(self):
        """Share the exact card boundary between drawing and picking an opening."""
        scale = self.board.scale
        gap = round(6 * scale)
        top = self.rect().adjusted(gap, gap, -gap, -gap)
        if self.primary and self.backup:
            bottom = QRect(top)
            bottom.setTop(bottom.bottom() + 1 - round(64 * scale))
            top.setBottom(bottom.top() - gap - 1)
            return top, bottom
        if self.name != DEFAULT:
            top.setHeight(min(top.height(), round(176 * scale)))
            top.moveCenter(self.rect().center())
        return top, QRect()

    def card_scale(self, rect):
        return min(self.board.scale, max(1, rect.width() / 204))

    def menu_rect(self):
        top, _ = self.choice_rects()
        scale = self.card_scale(top)
        # The last unit can reach the right edge. Only the header opens the menu.
        width = round(36 * scale)
        height = 7 + round(23 * scale)
        return QRect(top.right() - width + 1, top.y(), width, height)

    def draw_default(self, p, rect, record, selected):
        """Keep the pinned row and secondary choice compact, including their counts."""
        pinned = self.name == DEFAULT
        scale = self.card_scale(rect)
        s = lambda x: round(x * scale)
        color = COLORS[self.page.race][2]
        draw_plan_panel(p, rect, self.page.race, selected, pinned and self.hover, not pinned)
        inside = rect.adjusted(s(10), s(4), -s(9), -s(5))
        title = QRect(inside)
        title.setHeight(s(22))
        if pinned:
            line(p, title, "···", s(18), color, True, Qt.AlignmentFlag.AlignRight)
            title.adjust(0, 0, -s(24), 0)
        line(p, title, record.title, s(15 if pinned else 14), ACCENT if selected else INK, True)
        body = inside.adjusted(0, title.height(), 0, 0)
        if pinned:
            label = f"vs {record.opponent}" if record.opponent else self.page.info[record.key].tag
        else:
            label = "Default"
        text, army, summary = benchmark_columns(
            body, record, label, s(12), body.height() + 2, bold=not pinned
        )
        text.setHeight(text.height() // 2)
        line(p, text, label, s(12), color, not pinned)
        line(
            p,
            text.translated(0, text.height()),
            summary,
            s(12),
            GOLD if record.point.label == "Ready" else "#c4d5e8",
        )
        icons(p, self.page.art, army, record.counts)

    def paintEvent(self, event):
        current_map, current_group, key = self.board.selected
        selected = self.name == current_map and self.group == current_group
        pinned = self.name == DEFAULT
        with QPainter(self) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            bg = "#1c3046" if pinned else "#132e45" if current_map == self.name else "#141f2e"
            p.fillRect(self.rect(), QColor(bg))
            p.fillRect(0, self.height() - 1, self.width(), 1, QColor("#2c4157"))
            p.fillRect(0, 3, 1, self.height() - 7, QColor("#2c4157"))
            top, bottom = self.choice_rects()
            main = self.primary or self.backup
            scale = self.card_scale(top)
            focus = self.hover or self.hasFocus() and not selected
            if not main:
                p.setPen(QPen(QColor(ACCENT if focus else "#425974"), 1, Qt.PenStyle.DashLine))
                p.drawRoundedRect(top, 8, 8)
                line(
                    p,
                    top,
                    "+  Add opening",
                    round(14 * scale),
                    "#b0c9df",
                    align=Qt.AlignmentFlag.AlignCenter,
                )
                return
            record = self.page.records[main]
            chosen = selected and key == main
            if pinned:
                draw_plan_panel(p, top, self.page.race, chosen or focus, self.hover, False)
                draw_opening(
                    p,
                    top,
                    self.page,
                    record,
                    scale,
                    scale,
                    action="···",
                )
                return
            inherited = not self.primary
            draw_plan_panel(p, top, self.page.race, chosen or focus, self.hover, inherited)
            draw_opening(
                p,
                top,
                self.page,
                record,
                scale,
                scale,
                position="From Default" if inherited else "",
                action="+" if inherited else "···",
            )
            if not bottom.isEmpty():
                self.draw_default(
                    p, bottom, self.page.records[self.backup], selected and key == self.backup
                )


def thumbnail(folder, name, allow_download):
    digest = LADDER[name]
    if not allow_download and not map_depot.cached_archive(digest):
        return None
    return map_preview.preview(folder, digest)


class Strategy(QFrame):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("card")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.jobs = Jobs(self, max_workers=1)
        self.scale = 1
        self.label_size = 13
        self.metric_cols = 2
        self.selected = ("", "", None)
        self.current = 0
        self.compact = None
        self.slots = {}
        root = box(self, 2, 0)
        self.tabs = QWidget()
        buttons = box(self.tabs, 3, 5, True)
        self.matchups = QButtonGroup(self)
        self.matchups.idClicked.connect(self.set_column)
        for column in range(3):
            tab = button("")
            tab.setCheckable(True)
            self.matchups.addButton(tab, column)
            buttons.addWidget(tab, 1)
        self.matchups.button(0).setChecked(True)
        root.addWidget(self.tabs)
        header = QWidget()
        head = box(header, 0, 0, True)
        self.split = PlanSplit(page, "strategy")
        head.addWidget(self.split)
        head.setContentsMargins(0, 0, 10, 0)
        self.headers = []
        self.labels = []
        self.defaults = []
        for n in range(4):
            panel = QWidget()
            panel.setMinimumWidth(186 if n else 210)
            col = box(panel, 0, 0)
            title = QWidget()
            bar = box(title, 8, 8, True)
            text = label("", "head")
            bar.addWidget(text)
            sub = OpeningTitle("hint" if n == 0 else "small")
            sub.setText(
                OPPONENTS[n - 1].upper() if n else f"{len(LADDER)} maps  ·  relative distances"
            )
            bar.addWidget(sub, 1)
            col.addWidget(title)
            self.labels.append(text)
            if n:
                cell = self.slots[DEFAULT, n - 1] = Slot(self, DEFAULT, n - 1)
            else:
                text.setText("Live 1v1 melee")
                self.pool_summary = sub
                cell = QWidget()
                cell.setObjectName("defaults")
                cell.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
                cell.setStyleSheet("#defaults { background: #1c3046; }")
                first = box(cell, 7, 2)
                first.addWidget(label("Default", "head"))
                desc = OpeningTitle("hint")
                desc.setText("One backup per matchup, all maps")
                first.addWidget(desc)
            self.defaults.append(cell)
            col.addWidget(cell)
            self.split.addWidget(panel)
            self.headers.append(panel)
        root.addWidget(header)
        self.table = QTableWidget(len(LADDER_MAPS), 4)
        self.table.setStyleSheet("QTableWidget::item { padding:0; border:none; }")
        self.table.setAccessibleName("Live 1v1 melee strategy")
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().hide()
        self.table.horizontalHeader().setMinimumSectionSize(1)
        self.maps = {}
        for i, name in enumerate(LADDER_MAPS):
            self.maps[name] = map_cell = MapCell(self, name)
            self.table.setCellWidget(i, 0, map_cell)
            for column in range(3):
                slot = self.slots[name, column] = Slot(self, name, column)
                self.table.setCellWidget(i, column + 1, slot)
        root.addWidget(self.table, 1)
        self.split.changed.connect(self.align_columns)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()
        QTimer.singleShot(0, self, self.align_columns)
        # A map can become available after an offline visit. Keep successful
        # previews and let any in-flight requests finish across view changes.
        for name, cell in self.maps.items():
            if cell.image is not None or name in self.jobs.tasks:
                continue
            cell.banner_hint = "Loading terrain…"
            self.jobs.submit(
                name,
                partial(thumbnail, self.page.service.folder, name, self.page.host.native),
                cell.loaded,
                lambda error, target=cell: target.loaded(None),
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def refresh(self):
        for i, group in enumerate(self.page.groups[1:]):
            self.labels[i + 1].setText(group)
            self.matchups.button(i).setText(group)
        for cell in self.slots.values():
            cell.refresh()
        name, group, key = self.selected
        if key and (
            group not in self.page.groups
            or key not in self.page.records
            or key not in self.page.service.presets.choices(name, group)
        ):
            self.select("", "", None)
        self.table.viewport().update()

    def select(self, name, group, key):
        self.selected = name, group, key
        for cell in (*self.slots.values(), *self.maps.values()):
            cell.update()
        if key and self.compact:
            self.set_column(self.page.groups.index(group) - 1)
        self.page.update_selection()

    def set_column(self, column):
        if self.current != column:
            self.current = column
            self.matchups.button(column).setChecked(True)
            if self.selected[1] and self.selected[1] != self.page.groups[column + 1]:
                self.select("", "", None)
            self.arrange()

    def arrange(self):
        self.scale = max(0.9, art_scale(self) * getattr(self.window(), "text_percent", 100) / 100)
        self.compact = self.width() < 925 * self.scale
        if self.compact and self.selected[1]:
            self.current = self.page.groups.index(self.selected[1]) - 1
            self.matchups.button(self.current).setChecked(True)
        self.tabs.setVisible(self.compact)
        self.headers[0].setMinimumWidth(max(210, round(182 * self.scale)))
        for n in range(1, 4):
            hidden = self.compact and n != self.current + 1
            self.headers[n].setHidden(hidden)
            self.table.setColumnHidden(n, hidden)
        for section in self.defaults:
            section.setFixedHeight(round(176 * self.scale))
        self.split.setFixedHeight(round(220 * self.scale))
        self.split.fit()
        # Qt can resize the visible splitter children once more after a
        # tab or font change. Align against the settled header geometry.
        QTimer.singleShot(0, self, self.align_columns)

    def reveal_selection(self):
        name, group, _ = self.selected
        if name in LADDER_MAPS and group in self.page.groups:
            row = LADDER_MAPS.index(name)
            self.table.scrollTo(self.table.model().index(row, self.page.groups.index(group)))

    def align_columns(self):
        if not self.isVisible():
            return
        widths = self.split.sizes()
        if not widths or not widths[0]:
            return
        rest = self.table.viewport().width()
        visible = [n for n in range(4) if not self.table.isColumnHidden(n)]
        for n in visible:
            if n == visible[-1]:
                width = rest
            else:
                width = widths[n] + self.split.handleWidth() // (2 if n == 0 else 1)
                rest -= width
            self.table.setColumnWidth(n, max(1, width))
        left = self.table.columnWidth(0)
        summary = f"{len(LADDER)} maps"
        if left >= 310 * self.scale:
            summary += "  ·  relative distances"
        if self.pool_summary.text() != summary:
            self.pool_summary.setText(summary)
        # Measure the actual outlined type, including a gap between the two strokes.
        self.metric_cols = 1
        for size in (14, 13):
            self.label_size = round(size * self.scale)
            metrics = QFontMetrics(font(self.label_size, True))
            need = (
                max(metrics.horizontalAdvance(t) for t in DISTANCES)
                + max(metrics.horizontalAdvance(t) for t in COLORS_BY_LENGTH)
                + 2 * round(11 * self.scale)
                + round(7 * self.scale)
            )
            if left >= need * 2:
                self.metric_cols = 2
                break
        banner = round(max(108 * self.scale, min(left * 0.42, 160 * self.scale)))
        height = max(round(248 * self.scale), banner + traits_height(self))
        self.table.verticalHeader().setDefaultSectionSize(height)
        shape = (self.compact, height, self.table.viewport().height())
        if shape != getattr(self, "_shape", None):
            self._shape = shape
            if self.selected[0] in LADDER_MAPS:
                QTimer.singleShot(0, self, self.reveal_selection)
        self.table.verticalScrollBar().setSingleStep(round(34 * self.scale))
        for cell in (*self.slots.values(), *self.maps.values()):
            cell.update()
