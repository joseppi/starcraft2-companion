"""VOD-style left data area (2-row comparison header + P1 | P2 | Battles) and full-height map."""

from PySide6.QtCore import QEvent, QPointF, QRect, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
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
from ..replay_stats import battle_cost, format_res, income_arrows, units_supply
from ..sidebar import Divider
from ..widgets import box
from .opening_axis import paint_icon


class UnitIcon(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, painter, option, index):
        grid = self.parent()
        name, n = index.data(Qt.ItemDataRole.UserRole)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(2, 2, -2, -2)
        s = grid.scale
        cap = round(84 * s)
        size = min(cap, r.width(), r.height())
        tile = QRect(0, 0, size, size)
        tile.moveCenter(r.center())
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#74e4d1"), 2))
            painter.drawRoundedRect(tile, 7, 7)
        paint_icon(painter, grid.art, tile.adjusted(2, 4, -2, -1), name)
        text = str(n)
        font_size = min(round(18 * s), max(round(11 * s), size // 5))
        width = min(size, round(font_size * (0.65 * len(text) + 0.9)))
        badge = QRect(tile.right() - width + 1, tile.top(), width, font_size + round(6 * s))
        if grid.lost:
            painter.setPen(QColor("#7a3540"))
            painter.setBrush(QColor("#f22a1118"))
            fg = "#ffb4bd"
        else:
            painter.setPen(QColor("#496077"))
            painter.setBrush(QColor("#f20a141f"))
            fg = "#f3f9ff"
        painter.drawRoundedRect(badge, 5, 5)
        line(painter, badge, text, font_size, fg, True, Qt.AlignmentFlag.AlignCenter)
        painter.restore()


class IconGrid(QListWidget):
    """Native item navigation, tooltips, scroll and accessible text behind icon-only cells."""

    def __init__(self, parent, *, lost=False):
        super().__init__(parent)
        self.lost = lost
        self.scale = 1.0
        self.setItemDelegate(UnitIcon(self))
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QListWidget {background:transparent;border:0;outline:0;}")
        self.setGridSize(QSize(64, 64))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def reflow(self):
        # Reserve scrollbar space to keep the column count stable.
        w = self.width() - self.verticalScrollBar().sizeHint().width()
        h = max(1, self.viewport().height())
        s = self.scale
        target = round(68 * s)
        columns = max(1, w // target, 2 if w >= round(96 * s) else 1)
        rows = max(1, (self.count() + columns - 1) // columns)
        # QListView wraps an item whose right edge lands on its viewport boundary.
        cell = max(1, (w - 1) // columns)
        step = max(min(round(72 * s), cell), min(h // rows, round(cell * 1.25)))
        if self.gridSize() != QSize(cell, step):
            self.setGridSize(QSize(cell, step))

    def display(self, entries):
        count = 0
        noun = "lost" if self.lost else "alive"
        for entry in entries:
            if isinstance(entry, tuple):
                kind, n = entry
            else:
                kind, n = entry.kind, entry.count
            if not n:
                continue
            item = self.item(count)
            if item is None:
                item = QListWidgetItem(self)
            if item.data(Qt.ItemDataRole.UserRole) != (kind, n):
                description = f"{kind} · {n} {noun}"
                item.setData(Qt.ItemDataRole.UserRole, (kind, n))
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
        if event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason):
            self.describe()

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        self.describe()


def _draw_supply_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.36
    poly = QPolygonF(
        [
            QPointF(cx, cy - r),
            QPointF(cx + r * 0.86, cy - r * 0.5),
            QPointF(cx + r * 0.86, cy + r * 0.5),
            QPointF(cx, cy + r),
            QPointF(cx - r * 0.86, cy + r * 0.5),
            QPointF(cx - r * 0.86, cy - r * 0.5),
        ]
    )
    p.setPen(QPen(QColor("#74e4d1"), 1.3))
    p.setBrush(QColor("#14383b"))
    p.drawPolygon(poly)


def _draw_worker_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.28
    p.setPen(QPen(QColor("#f3c969"), 1.4))
    p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
    p.drawEllipse(QPointF(cx + r * 0.5, cy - r * 0.5), r * 0.45, r * 0.45)


def _draw_swords_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.30
    p.setPen(QPen(QColor("#ff9a6c"), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
    p.drawLine(QPointF(cx + r, cy + r), QPointF(cx - r, cy - r))
    # Hilts
    p.drawLine(QPointF(cx - r * 0.8, cy + r * 0.25), QPointF(cx - r * 0.25, cy + r * 0.8))
    p.drawLine(QPointF(cx + r * 0.8, cy + r * 0.25), QPointF(cx + r * 0.25, cy + r * 0.8))


def _draw_mineral_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.35
    poly = QPolygonF(
        [QPointF(cx, cy - r), QPointF(cx + r, cy), QPointF(cx, cy + r), QPointF(cx - r, cy)]
    )
    p.setPen(QPen(QColor("#7fd1ff"), 1.2))
    p.setBrush(QColor("#163954"))
    p.drawPolygon(poly)


def _draw_gas_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.30
    p.setPen(QPen(QColor("#6ee7a8"), 1.3))
    p.setBrush(QColor("#133e2c"))
    p.drawEllipse(QPointF(cx, cy), r, r)


def _draw_skull_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.32
    p.setPen(QPen(QColor("#ff8e9c"), 1.3))
    p.setBrush(QColor("#2c131b"))
    p.drawEllipse(QPointF(cx, cy - r * 0.15), r * 0.85, r * 0.78)
    p.drawRect(
        round(cx - r * 0.42), round(cy + r * 0.35), max(3, round(r * 0.84)), max(2, round(r * 0.45))
    )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#ff8e9c"))
    eye = max(1.2, r * 0.22)
    p.drawEllipse(QPointF(cx - r * 0.32, cy - r * 0.18), eye, eye)
    p.drawEllipse(QPointF(cx + r * 0.32, cy - r * 0.18), eye, eye)


def _draw_upgrade_icon(p, rect):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.30
    arrow = QPolygonF(
        [
            QPointF(cx, cy - r),
            QPointF(cx + r, cy + r * 0.05),
            QPointF(cx + r * 0.4, cy + r * 0.05),
            QPointF(cx + r * 0.4, cy + r * 0.65),
            QPointF(cx - r * 0.4, cy + r * 0.65),
            QPointF(cx - r * 0.4, cy + r * 0.05),
            QPointF(cx - r, cy + r * 0.05),
        ]
    )
    p.setPen(QPen(QColor("#74e4d1"), 1.1))
    p.setBrush(QColor("#1c4a4c"))
    p.drawPolygon(arrow)
    p.fillRect(
        round(cx - r * 0.55),
        round(cy + r * 0.78),
        max(3, round(r * 1.1)),
        max(2, round(r * 0.25)),
        QColor("#74e4d1"),
    )


def _draw_race_emblem(p, rect, race, color):
    cx, cy = rect.center().x(), rect.center().y()
    r = min(rect.width(), rect.height()) * 0.42
    p.save()
    p.setPen(QPen(QColor(color), 1.1))
    p.setBrush(QColor(color))
    if race == "Terran":
        # Eagle/wing crest
        poly = QPolygonF(
            [
                QPointF(cx - r, cy - r * 0.3),
                QPointF(cx - r * 0.3, cy - r * 0.8),
                QPointF(cx, cy - r * 0.25),
                QPointF(cx + r * 0.3, cy - r * 0.8),
                QPointF(cx + r, cy - r * 0.3),
                QPointF(cx + r * 0.45, cy + r * 0.7),
                QPointF(cx, cy + r * 0.35),
                QPointF(cx - r * 0.45, cy + r * 0.7),
            ]
        )
        p.drawPolygon(poly)
    elif race == "Protoss":
        # Tall Psi-blade chevron crest
        poly = QPolygonF(
            [
                QPointF(cx, cy - r),
                QPointF(cx + r * 0.75, cy + r * 0.2),
                QPointF(cx + r * 0.25, cy + r * 0.85),
                QPointF(cx, cy + r * 0.35),
                QPointF(cx - r * 0.25, cy + r * 0.85),
                QPointF(cx - r * 0.75, cy + r * 0.2),
            ]
        )
        p.drawPolygon(poly)
    else:
        # Zerg claw spiral
        poly = QPolygonF(
            [
                QPointF(cx - r * 0.75, cy - r * 0.55),
                QPointF(cx + r * 0.2, cy - r * 0.9),
                QPointF(cx + r * 0.85, cy - r * 0.15),
                QPointF(cx + r * 0.35, cy + r * 0.85),
                QPointF(cx - r * 0.55, cy + r * 0.55),
                QPointF(cx - r * 0.15, cy + r * 0.1),
                QPointF(cx + r * 0.25, cy - r * 0.1),
                QPointF(cx - r * 0.1, cy - r * 0.4),
            ]
        )
        p.drawPolygon(poly)
    p.restore()


def _draw_medallion_art(p, art_pair, rect, name, fallback_fn, *, lost_ring=False):
    art = None
    if art_pair is not None:
        for candidate in art_pair:
            if candidate is not None:
                candidate.prepare(name)
                if name not in candidate.fallbacks:
                    art = candidate
                    break
    if art is not None:
        p.save()
        clip = QPainterPath()
        inner = rect.adjusted(1, 1, -1, -1)
        clip.addEllipse(inner)
        p.setClipPath(clip)
        paint_icon(p, art, inner, name)
        p.restore()
    else:
        fallback_fn(p, rect)
    if lost_ring:
        p.save()
        p.setPen(QPen(QColor("#e05d76"), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(rect)
        sz = max(7, round(rect.width() * 0.42))
        badge = QRect(rect.right() - sz + 2, rect.bottom() - sz + 2, sz, sz)
        p.setPen(QColor("#e05d76"))
        p.setBrush(QColor("#240b12"))
        p.drawEllipse(badge)
        p.setPen(QPen(QColor("#ff9fb0"), 1.3))
        p.drawLine(badge.left() + 2, badge.top() + 2, badge.right() - 2, badge.bottom() - 2)
        p.drawLine(badge.right() - 2, badge.top() + 2, badge.left() + 2, badge.bottom() - 2)
        p.restore()


def _draw_arrow(p, cx, cy, size, up, color):
    h = size * 0.5
    poly = (
        QPolygonF(
            [
                QPointF(cx, cy - h),
                QPointF(cx + size * 0.55, cy + h),
                QPointF(cx - size * 0.55, cy + h),
            ]
        )
        if up
        else QPolygonF(
            [
                QPointF(cx, cy + h),
                QPointF(cx + size * 0.55, cy - h),
                QPointF(cx - size * 0.55, cy - h),
            ]
        )
    )
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawPolygon(poly)


class ComparisonHeader(QWidget):
    """GameHeart-style 2-row comparison header spanning the left data columns."""

    WEIGHTS = (0.88, 0.85, 0.52, 0.52, 0.78, 0.78, 0.68, 0.68, 1.95)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.scale = 1.0
        self.sides = None
        self.colors = ("#74e4d1", "#ff9a6c")
        self.art = None
        self.supplies = (None, None)
        self.economies = (None, None)
        self.upgrades = (None, None)
        self._hits: list[tuple[QRect, str]] = []
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(69)

    def bind(self, sides, colors, art):
        self.sides = sides
        self.colors = colors
        self.art = art
        self.supplies = (None, None)
        self.economies = (None, None)
        self.upgrades = (None, None)
        self._refresh_height()
        self.update()

    def seek(self, supplies, economies, upgrades):
        if self.supplies == supplies and self.economies == economies and self.upgrades == upgrades:
            return
        self.supplies = supplies
        self.economies = economies
        self.upgrades = upgrades
        self._refresh_height()
        self.update()

    def set_scale(self, scale):
        if abs(self.scale - scale) > 0.02:
            self.scale = scale
            self._refresh_height()
            self.update()

    def _row_height(self, idx):
        s = self.scale
        base = round(30 * s)
        state = self.upgrades[idx]
        if state is None:
            return base
        total = len(state.done) + len(state.active)
        if not total:
            return base
        upg_w = max(
            40, round(self.width() * (self.WEIGHTS[-1] / sum(self.WEIGHTS))) - round(10 * s)
        )
        pitch = round(31 * s)
        cols = max(1, upg_w // pitch)
        rows = (total + cols - 1) // cols
        return max(base, rows * pitch + round(4 * s))

    def _refresh_height(self):
        band_h = round(8 * self.scale)
        h = self._row_height(0) + self._row_height(1) + band_h + 2
        if self.height() != h:
            self.setFixedHeight(h)

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            pos = event.pos()
            for rect, tip in self._hits:
                if rect.contains(pos):
                    QToolTip.showText(event.globalPos(), tip, self)
                    return True
            QToolTip.hideText()
        return super().event(event)

    def paintEvent(self, event):
        self._hits = []
        if not self.sides:
            return
        s = self.scale
        w = self.width()
        h0 = self._row_height(0)
        h1 = self._row_height(1)
        band_h = round(8 * s)
        total_w = sum(self.WEIGHTS)
        xs = []
        cur = round(6 * s)
        usable = max(120, w - round(12 * s))
        for weight in self.WEIGHTS:
            cw = round(usable * weight / total_w)
            xs.append((cur, cw))
            cur += cw
        # Snap last column to right edge.
        xs[-1] = (xs[-1][0], max(30, w - round(6 * s) - xs[-1][0]))

        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            outer = self.rect().adjusted(1, 1, -1, -1)
            clip = QPainterPath()
            clip.addRoundedRect(outer, 9, 9)
            p.save()
            p.setClipPath(clip)
            p.fillRect(outer, QColor("#111c2a"))

            # Alternating column backgrounds (subtle crimson tint on Lost columns 6-7)
            for col_idx, (cx, cw) in enumerate(xs):
                if col_idx in (6, 7):
                    bg = "#1c1722" if col_idx == 6 else "#221b28"
                elif col_idx % 2 == 1:
                    bg = "#162334"
                else:
                    continue
                p.fillRect(QRect(cx, 1, cw, outer.height()), QColor(bg))

            # Vertical column divider lines
            for col_idx in range(1, len(xs)):
                vx = xs[col_idx][0]
                p.setPen(QColor("#394d63" if col_idx == 6 else "#223548"))
                p.drawLine(vx, 2, vx, outer.bottom() - 1)

            row_ys = (1, h0 + band_h + 1)
            row_hs = (h0, h1)
            for idx in (0, 1):
                ry, rh = row_ys[idx], row_hs[idx]
                color = self.colors[idx]
                side = self.sides[idx]
                sup = self.supplies[idx]
                eco = self.economies[idx]
                upg = self.upgrades[idx]

                # Colored left accent bar
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(color))
                bar_w = max(3, round(4 * s))
                p.drawRoundedRect(3, ry + 4, bar_w, rh - 8, 2, 2)

                # Col 0: Race emblem + Player name
                cx, cw = xs[0]
                crest_sz = round(15 * s)
                _draw_race_emblem(
                    p,
                    QRect(cx + round(5 * s), ry + (rh - crest_sz) // 2, crest_sz, crest_sz),
                    side.race,
                    color,
                )
                name_x = cx + crest_sz + round(8 * s)
                line(
                    p,
                    QRect(name_x, ry, max(20, cx + cw - name_x - round(4 * s)), rh),
                    side.player,
                    round(15 * s),
                    color,
                    True,
                )
                self._hits.append((QRect(cx, ry, cw, rh), f"{side.player} ({side.race})"))

                # Col 1: Total supply (centered directly above/below Supply Depot medallion)
                cx, cw = xs[1]
                sup_txt = (
                    f"{sup.total}/{sup.cap}" if sup and sup.cap else str(sup.total if sup else 0)
                )
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    sup_txt,
                    round(16 * s),
                    "#eef6ff",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                self._hits.append(
                    (QRect(cx, ry, cw, rh), f"{side.player} · Total supply {sup_txt}")
                )

                # Col 2: Workers
                cx, cw = xs[2]
                w_txt = str(sup.workers if sup else 0)
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    w_txt,
                    round(16 * s),
                    "#f3c969",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                self._hits.append((QRect(cx, ry, cw, rh), f"{side.player} · Workers: {w_txt}"))

                # Col 3: Army supply
                cx, cw = xs[3]
                a_txt = str(sup.army if sup else 0)
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    a_txt,
                    round(16 * s),
                    "#ff9a6c",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                self._hits.append((QRect(cx, ry, cw, rh), f"{side.player} · Army supply: {a_txt}"))

                # Col 4: Minerals
                cx, cw = xs[4]
                m_val = eco.minerals if eco else 0
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    str(m_val),
                    round(16 * s),
                    "#7fd1ff",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                m_rate = eco.min_rate if eco else 0
                self._hits.append(
                    (QRect(cx, ry, cw, rh), f"{side.player} · Minerals: {m_val} ({m_rate}/min)")
                )

                # Col 5: Gas
                cx, cw = xs[5]
                g_val = eco.gas if eco else 0
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    str(g_val),
                    round(16 * s),
                    "#6ee7a8",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                g_rate = eco.gas_rate if eco else 0
                self._hits.append(
                    (QRect(cx, ry, cw, rh), f"{side.player} · Gas: {g_val} ({g_rate}/min)")
                )

                # Col 6: Minerals lost
                cx, cw = xs[6]
                ml = eco.min_lost if eco else 0
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    f"-{format_res(ml)}" if ml else "0",
                    round(15 * s),
                    "#7fd1ff",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                self._hits.append((QRect(cx, ry, cw, rh), f"{side.player} · Minerals lost: -{ml}"))

                # Col 7: Gas lost
                cx, cw = xs[7]
                gl = eco.gas_lost if eco else 0
                line(
                    p,
                    QRect(cx, ry, cw, rh),
                    f"-{format_res(gl)}" if gl else "0",
                    round(15 * s),
                    "#6ee7a8",
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                self._hits.append((QRect(cx, ry, cw, rh), f"{side.player} · Gas lost: -{gl}"))

                # Col 8: Upgrades (icons with corner tier dots & progress bar)
                cx, cw = xs[8]
                if upg is not None and self.art is not None:
                    self._paint_upgrades(p, QRect(cx, ry, cw, rh), upg, self.art[idx], s)

            # Dark center divider band between Row 0 and Row 1
            band_y = h0 + 1
            p.fillRect(QRect(1, band_y, w - 2, band_h), QColor("#0a121c"))
            p.setPen(QColor("#26384b"))
            p.drawLine(2, band_y, w - 2, band_y)
            p.drawLine(2, band_y + band_h, w - 2, band_y + band_h)
            div_y = band_y + band_h // 2

            # Bigger circular medallions centered in each metric column + income advantage arrows
            med = round(25 * s)
            medallions = (
                (1, "Supply Depot", _draw_supply_icon, False, "Total supply"),
                (2, "SCV", _draw_worker_icon, False, "Workers"),
                (3, "Marine", _draw_swords_icon, False, "Army supply"),
                (4, "Minerals", _draw_mineral_icon, False, "Minerals & income advantage"),
                (5, "Gas", _draw_gas_icon, False, "Vespene gas & income advantage"),
                (6, "Minerals", _draw_mineral_icon, True, "Minerals lost"),
                (7, "Gas", _draw_gas_icon, True, "Vespene gas lost"),
                (8, None, _draw_upgrade_icon, False, "Upgrades"),
            )
            e0, e1 = self.economies
            min_lead = income_arrows(e0.min_rate if e0 else 0, e1.min_rate if e1 else 0, gas=False)
            gas_lead = income_arrows(e0.gas_rate if e0 else 0, e1.gas_rate if e1 else 0, gas=True)

            for col_idx, art_name, fallback_fn, lost_ring, tip in medallions:
                cx, cw = xs[col_idx]
                mcx = cx + med // 2 + round(3 * s)
                mrect = QRect(mcx - med // 2, div_y - med // 2, med, med)
                p.setPen(QColor("#334b63"))
                p.setBrush(QColor("#0c1622"))
                p.drawEllipse(mrect)
                if art_name is not None:
                    _draw_medallion_art(
                        p, self.art, mrect, art_name, fallback_fn, lost_ring=lost_ring
                    )
                else:
                    fallback_fn(p, mrect)
                self._hits.append((mrect, tip))

                if col_idx == 4 and min_lead[1] > 0:
                    leader, cnt = min_lead
                    ax0 = mrect.right() + round(4 * s)
                    for k in range(cnt):
                        _draw_arrow(
                            p,
                            ax0 + k * round(6 * s),
                            div_y,
                            round(6 * s),
                            leader == 0,
                            "#7fd1ff",
                        )
                elif col_idx == 5 and gas_lead[1] > 0:
                    leader, cnt = gas_lead
                    ax0 = mrect.right() + round(4 * s)
                    for k in range(cnt):
                        _draw_arrow(
                            p,
                            ax0 + k * round(6 * s),
                            div_y,
                            round(6 * s),
                            leader == 0,
                            "#6ee7a8",
                        )
            p.restore()
            p.setPen(QColor("#26384b"))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(outer, 9, 9)

    def _paint_upgrades(self, p, rect, upg, art, s):
        tile_sz = round(28 * s)
        pitch = round(31 * s)
        cols = max(1, (rect.width() - round(6 * s)) // pitch)
        items = [(k, lvl, None) for k, lvl in upg.done] + list(upg.active)
        if not items:
            return
        rows = (len(items) + cols - 1) // cols
        top_y = rect.y() + max(2, (rect.height() - rows * pitch + round(3 * s)) // 2)
        dot_sz = max(3, round(4 * s))
        bar_h = max(2, round(3 * s))
        for idx, (kind, level, progress) in enumerate(items):
            dy, dx = divmod(idx, cols)
            x0 = rect.x() + round(4 * s)
            tile = QRect(x0 + dx * pitch, top_y + dy * pitch, tile_sz, tile_sz)
            paint_icon(p, art, tile.adjusted(1, 1, -1, -1), kind)
            if progress is not None:
                done_w = round(tile.width() * progress)
                if done_w < tile.width():
                    p.fillRect(
                        QRect(tile.x() + done_w, tile.y(), tile.width() - done_w, tile.height()),
                        QColor(8, 16, 26, 150),
                    )
                p.setPen(QColor("#ffcf74"))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(tile, 4, 4)
                p.fillRect(
                    QRect(tile.x() + 1, tile.bottom() - bar_h, max(2, done_w - 2), bar_h),
                    QColor("#ffcf74"),
                )
                tip = f"{kind} · Researching {round(progress * 100)}%"
            else:
                p.setPen(QColor("#39776f"))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(tile, 4, 4)
                tip = f"{kind} · Completed"
            if level is not None:
                dot_color = "#ffcf74" if progress is not None else "#82e8d6"
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(dot_color))
                for d in range(level):
                    p.drawEllipse(tile.x() + 2 + d * (dot_sz + 1), tile.y() + 2, dot_sz, dot_sz)
            self._hits.append((tile, tip))


class _AliveCard(QWidget):
    """Top resizable card inside a player column: Player header + Troops alive."""

    def __init__(self, roster):
        super().__init__(roster)
        self.roster = roster
        self.setMinimumHeight(60)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        s = self.roster.scale
        pad = round(7 * s)
        head = round(26 * s)
        self.roster.alive.setGeometry(
            pad, head, max(20, self.width() - 2 * pad), max(16, self.height() - head - round(4 * s))
        )

    def paintEvent(self, event):
        r = self.roster
        if not r.side:
            return
        s = r.scale
        pad = round(7 * s)
        head = round(26 * s)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor("#111c2a"))
            p.setPen(QColor("#26384b"))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 9, 9)
            x, w = pad, self.width() - 2 * pad
            p.drawLine(x, head, x + w, head)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(r.color))
            bar_h = round(14 * s)
            p.drawRoundedRect(x, head // 2 - bar_h // 2, max(3, round(3 * s)), bar_h, 2, 2)
            line(
                p,
                QRect(x + round(7 * s), 0, max(20, w - round(10 * s)), head),
                r.side.player,
                round(13 * s),
                r.color,
                True,
            )
            if not r.alive.count():
                line(
                    p,
                    r.alive.geometry(),
                    "0",
                    round(12 * s),
                    "#9eb1c5",
                    False,
                    Qt.AlignmentFlag.AlignCenter,
                )


class _LostCard(QWidget):
    """Bottom resizable card inside a player column: Skull + lost stats + Troops lost."""

    def __init__(self, roster):
        super().__init__(roster)
        self.roster = roster
        self._tip_rects: list[tuple[QRect, str]] = []
        self.setMouseTracking(True)
        self.setMinimumHeight(72)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def resizeEvent(self, event):
        self.arrange()

    def arrange(self):
        s = self.roster.scale
        pad = round(7 * s)
        sec_h = round(28 * s)
        self.roster.lost_grid.setGeometry(
            pad,
            sec_h,
            max(20, self.width() - 2 * pad),
            max(16, self.height() - sec_h - round(4 * s)),
        )

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            pos = event.pos()
            for rect, tip in self._tip_rects:
                if rect.contains(pos):
                    QToolTip.showText(event.globalPos(), tip, self)
                    return True
            QToolTip.hideText()
        return super().event(event)

    def paintEvent(self, event):
        r = self.roster
        if not r.side:
            return
        self._tip_rects = []
        s = r.scale
        pad = round(7 * s)
        sec_h = round(28 * s)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setBrush(QColor("#111c2a"))
            p.setPen(QColor("#26384b"))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 9, 9)
            x, w = pad, self.width() - 2 * pad
            p.drawLine(x, sec_h, x + w, sec_h)

            x_sz = round(22 * s)
            _draw_skull_icon(p, QRect(x, (sec_h - x_sz) // 2, x_sz, x_sz))
            ico = round(14 * s)
            stats_x = x + x_sz + round(5 * s)
            stats_w = max(30, w - (x_sz + round(5 * s)))
            col_w = stats_w // 3
            lost_items = (
                ("Supply Depot", _draw_supply_icon, r.lost_supply, "Supply lost"),
                ("Minerals", _draw_mineral_icon, r.lost_minerals, "Minerals lost"),
                ("Gas", _draw_gas_icon, r.lost_gas, "Gas lost"),
            )
            for idx, (art_name, fb, val, tip_lbl) in enumerate(lost_items):
                ix = stats_x + idx * col_w
                iw = col_w if idx < 2 else max(16, stats_x + stats_w - ix)
                irect = QRect(ix, (sec_h - ico) // 2, ico, ico)
                _draw_medallion_art(p, r.art_pair, irect, art_name, fb)
                txt = f"-{format_res(val)}" if val else "0"
                line(
                    p,
                    QRect(ix + ico + round(2 * s), 0, max(12, iw - ico - round(3 * s)), sec_h),
                    txt,
                    round(11 * s),
                    "#ff8e9c",
                    True,
                )
                self._tip_rects.append(
                    (QRect(ix, 0, iw, sec_h), f"{r.side.player} · {tip_lbl}: {txt}")
                )
            self._tip_rects.append(
                (
                    QRect(x, 0, x_sz, sec_h),
                    f"{r.side.player} · Cumulative troops lost: {r.total_lost}",
                )
            )
            if not r.lost_grid.count():
                line(
                    p,
                    r.lost_grid.geometry(),
                    "0",
                    round(12 * s),
                    "#9eb1c5",
                    False,
                    Qt.AlignmentFlag.AlignCenter,
                )


class Roster(QWidget):
    """Single player column: vertically resizable Alive (top) and Lost (bottom) cards."""

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(82)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.scale = 1.0
        self.side = self.snapshot = self.art = self.art_pair = None
        self.total_alive = 0
        self.total_lost = 0
        self.lost_supply = 0
        self.lost_minerals = 0
        self.lost_gas = 0

        self.alive_card = _AliveCard(self)
        self.lost_card = _LostCard(self)
        self.alive = IconGrid(self.alive_card)
        self.lost_grid = IconGrid(self.lost_card, lost=True)

        self.vsplit = QSplitter(Qt.Orientation.Vertical)
        self.vsplit.setChildrenCollapsible(False)
        self.vsplit.setHandleWidth(7)
        self.vsplit.addWidget(self.alive_card)
        self.vsplit.addWidget(self.lost_card)
        self.vsplit.handle(1).setToolTip("Drag to resize Alive / Lost height")
        box(self, gap=0).addWidget(self.vsplit)

    def apply_split(self, ratio=0.44):
        avail = self.vsplit.height() - self.vsplit.handleWidth()
        if avail <= 0:
            return
        top = max(
            self.alive_card.minimumHeight(),
            min(avail - self.lost_card.minimumHeight(), round(avail * ratio)),
        )
        self.vsplit.setSizes([top, avail - top])

    def bind(self, side, color, art, art_pair=None):
        self.side, self.color, self.art = side, color, art
        self.art_pair = art_pair or (art,)
        self.snapshot = None
        self.total_alive = 0
        self.total_lost = 0
        self.lost_supply = 0
        self.lost_minerals = 0
        self.lost_gas = 0
        self.alive.art = art
        self.lost_grid.art = art
        self.alive.setAccessibleName(f"{side.player} · Troops alive")
        self.lost_grid.setAccessibleName(f"{side.player} · Troops lost")
        self.alive.clear()
        self.lost_grid.clear()
        self.alive_card.update()
        self.lost_card.update()

    def seek(self, snapshot, *, lost=()):
        self.snapshot = snapshot
        self.total_alive = sum(c.count for c in snapshot.units)
        self.total_lost = sum(n for _, n in lost)
        self.lost_supply = units_supply(lost)
        self.lost_minerals, self.lost_gas = battle_cost(lost)
        self.alive.display(snapshot.units)
        self.lost_grid.display(lost)
        self.alive_card.update()
        self.lost_card.update()

    def arrange(self):
        self.alive_card.arrange()
        self.lost_card.arrange()


class ReplaySplit(QSplitter):
    """Left data area (ComparisonHeader + P1 | P2 | Battles) and full-height Map on the right."""

    key = "replayMap/dataSplit"
    inner_key = "replayMap/innerSplit"
    roster_key = "replayMap/rosterSplit"
    full_key = "replayMap/fullDataSplit"
    full_inner_key = "replayMap/fullInnerSplit"
    full_roster_key = "replayMap/fullRosterSplit"
    footer = 88

    def __init__(self, folder, camera, reports=None):
        super().__init__(Qt.Orientation.Horizontal)
        self.settings = QSettings(str(folder / "windows.ini"), QSettings.Format.IniFormat)
        self.preferred = None
        self.full_preferred = None
        self.inner_preferred = None
        self.full_inner_preferred = None
        self.roster_ratio = 0.44
        self.full_roster_ratio = 0.44
        self.is_fullscreen = False
        self.camera = camera
        self.reports = reports

        # Left data area
        self.data_pane = QWidget()
        self.data_pane.setMinimumWidth(280)
        data_layout = box(self.data_pane, gap=6)
        data_layout.setContentsMargins(6, 4, 2, self.footer)
        self.header = ComparisonHeader(self.data_pane)
        data_layout.addWidget(self.header)

        self.rosters = Roster(), Roster()
        self.inner = QSplitter(Qt.Orientation.Horizontal)
        self.inner.setChildrenCollapsible(False)
        self.inner.setHandleWidth(8)
        self.inner.addWidget(self.rosters[0])
        self.inner.addWidget(self.rosters[1])
        if reports is not None:
            reports.setParent(self.inner)
            reports.setMinimumWidth(140)
            self.inner.addWidget(reports)
        data_layout.addWidget(self.inner, 1)

        # Right map area (full height)
        self.map_slot = QWidget()
        self.map_slot.setMinimumSize(camera.minimumSize())
        self.map_layout = box(self.map_slot, gap=0)
        self.map_layout.addWidget(camera)

        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)
        self.addWidget(self.data_pane)
        self.addWidget(self.map_slot)

        self.handle(1).setAccessibleName("Resize data and map")
        self.handle(1).setToolTip(
            "Drag to resize · Double-click or Home to restore automatic sizing"
        )
        for idx in range(1, self.inner.count()):
            h = self.inner.handle(idx)
            h.setAccessibleName("Resize data column")
            h.setToolTip("Drag to resize column")

        self.splitterMoved.connect(self.remember)
        self.inner.splitterMoved.connect(self.remember_inner)
        for idx, roster in enumerate(self.rosters):
            roster.vsplit.splitterMoved.connect(lambda _pos, _i, src=idx: self.remember_roster(src))

    def createHandle(self):
        return Divider(self)

    @staticmethod
    def _load_sizes(saved, expected):
        if isinstance(saved, list) and len(saved) == expected:
            try:
                vals = tuple(int(v) for v in saved)
                if all(0 < v < 100000 for v in vals):
                    return vals
            except (ValueError, TypeError):
                pass
        return None

    def showEvent(self, event):
        super().showEvent(event)
        self.preferred = self._load_sizes(self.settings.value(self.key), 2)
        self.full_preferred = self._load_sizes(self.settings.value(self.full_key), 2)
        n_cols = self.inner.count()
        self.inner_preferred = self._load_sizes(self.settings.value(self.inner_key), n_cols)
        self.full_inner_preferred = self._load_sizes(
            self.settings.value(self.full_inner_key), n_cols
        )
        self.roster_ratio = self._load_ratio(self.settings.value(self.roster_key))
        self.full_roster_ratio = self._load_ratio(self.settings.value(self.full_roster_key))
        self.fit()

    @staticmethod
    def _load_ratio(saved):
        try:
            v = float(saved)
            if 0.15 <= v <= 0.85:
                return v
        except (TypeError, ValueError):
            pass
        return 0.44

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def reset_sizes(self):
        if self.is_fullscreen:
            self.full_preferred = None
            self.full_inner_preferred = None
            self.full_roster_ratio = 0.44
            self.settings.remove(self.full_key)
            self.settings.remove(self.full_inner_key)
            self.settings.remove(self.full_roster_key)
        else:
            self.preferred = None
            self.inner_preferred = None
            self.roster_ratio = 0.44
            self.settings.remove(self.key)
            self.settings.remove(self.inner_key)
            self.settings.remove(self.roster_key)
        self.fit()

    def remember_roster(self, source_idx):
        sizes = self.rosters[source_idx].vsplit.sizes()
        total = sum(sizes)
        if total <= 0:
            return
        ratio = max(0.15, min(0.85, sizes[0] / total))
        if self.is_fullscreen:
            self.full_roster_ratio = ratio
            self.settings.setValue(self.full_roster_key, ratio)
        else:
            self.roster_ratio = ratio
            self.settings.setValue(self.roster_key, ratio)
        other = self.rosters[1 - source_idx]
        other.vsplit.blockSignals(True)
        other.apply_split(ratio)
        other.vsplit.blockSignals(False)

    def set_fullscreen(self, enabled):
        self.is_fullscreen = enabled
        self.fit()

    def remember(self, pos, index):
        left, right = self.sizes()
        if self.is_fullscreen:
            self.full_preferred = (left, right)
            self.settings.setValue(self.full_key, [left, right])
        else:
            self.preferred = (left, right)
            self.settings.setValue(self.key, [left, right])
        self.fit()

    def remember_inner(self, pos, index):
        sizes = tuple(self.inner.sizes())
        if self.is_fullscreen:
            self.full_inner_preferred = sizes
            self.settings.setValue(self.full_inner_key, list(sizes))
        else:
            self.inner_preferred = sizes
            self.settings.setValue(self.inner_key, list(sizes))

    def _split_scale(self):
        return (
            max(1.0, self.height() / 1080.0)
            if (self.is_fullscreen or self.height() >= 1200)
            else 1.0
        )

    def fit(self):
        total = self.width() - self.handleWidth()
        min_left = self.data_pane.minimumWidth()
        min_right = self.camera.minimumWidth()
        if total < min_left + min_right:
            return
        scale = self._split_scale()
        self.header.set_scale(scale)
        for roster in self.rosters:
            if roster.scale != scale:
                roster.scale = roster.alive.scale = roster.lost_grid.scale = scale
                roster.arrange()
                roster.alive.reflow()
                roster.lost_grid.reflow()
                roster.update()

        pref = self.full_preferred if self.is_fullscreen else self.preferred
        if pref:
            left, right = pref
            s_sum = left + right
            if s_sum > 0 and s_sum != total:
                left = round(total * left / s_sum)
            left = max(min_left, min(total - min_right, left))
            right = total - left
        else:
            ratio = 1.0
            if self.camera.bounds:
                x, y, x1, y1 = self.camera.bounds
                ratio = (x1 - x) / (y1 - y)
            map_ideal = round(self.height() * ratio)
            min_data = round(680 * scale) if self.width() >= 1500 else round(540 * scale)
            left = max(min_left, min(total - min_right, max(min_data, total - map_ideal)))
            right = total - left
        self.setSizes([left, right])
        self._fit_inner()
        ratio = self.full_roster_ratio if self.is_fullscreen else self.roster_ratio
        for roster in self.rosters:
            roster.vsplit.blockSignals(True)
            roster.apply_split(ratio)
            roster.vsplit.blockSignals(False)

    def _fit_inner(self):
        n_cols = self.inner.count()
        avail = self.inner.width() - (n_cols - 1) * self.inner.handleWidth()
        if avail <= 0:
            return
        pref = self.full_inner_preferred if self.is_fullscreen else self.inner_preferred
        if pref and len(pref) == n_cols and sum(pref) > 0:
            ratio_sum = sum(pref)
            sizes = [max(80, round(avail * v / ratio_sum)) for v in pref[:-1]]
            sizes.append(max(80, avail - sum(sizes)))
        elif n_cols == 3:
            p1 = round(avail * 0.27)
            p2 = round(avail * 0.27)
            sizes = [p1, p2, max(120, avail - p1 - p2)]
        else:
            half = avail // 2
            sizes = [half, avail - half]
        self.inner.setSizes(sizes)

    def place_reports(self):
        """Reports now live inside self.inner; keep method for signal compatibility."""
        self._fit_inner()
