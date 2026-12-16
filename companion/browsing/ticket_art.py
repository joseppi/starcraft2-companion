"""Race cards for the paired match list, opening list and comparison canvas."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QPushButton, QStyle, QStyledItemDelegate

from ..model import stamp
from ..opponents.tracker import FPS
from ..play.ticket_art import COLORS, INK, badge, font, line, map_name, panel
from ..vod_ui import video_icon
from .benchmarks import benchmark, explain, match_label, short_title
from .opening_axis import paint_icon

MUTED = "#afc3d9"
GOLD = "#ffca70"
DARK = {"Terran": "#163047", "Protoss": "#362e1c", "Zerg": "#342230"}


def icons(p, art, rect, counts, maximum=84):
    if not counts:
        return
    step = rect.width() // len(counts)
    size = min(step - 2, rect.height(), maximum)
    for i, (name, count) in enumerate(counts):
        bounds = QRect(0, 0, size, size)
        bounds.moveCenter(rect.center())
        bounds.moveLeft(rect.x() + i * step + (step - size) // 2)
        paint_icon(p, art, bounds, name, count)


def compact_time(point):
    first = {"Group orders": "Orders", "Medivacs depart": "Depart", "Produced by": "By"}
    return f"{first.get(point.label, point.label)}  {point.time}"


def time_label(p, point, width, size, race=""):
    p.setFont(font(size, True))
    short = compact_time(point)
    if race:
        full = race + "   ·   " + short
        if p.fontMetrics().horizontalAdvance(full) <= width:
            return full
    return short if p.fontMetrics().horizontalAdvance(short) <= width else point.time


def draw_side(p, rect, side, art, scale):
    color = COLORS[side.race][2]
    point = benchmark(side, replay=True)
    p.setBrush(QColor(DARK[side.race]))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(rect, 6, 6)
    p.fillRect(rect.x(), rect.y() + 4, 3, rect.height() - 8, QColor(color))
    army_width = min(
        max(0, rect.width() - round(114 * scale)),
        round(rect.width() * 0.53),
        71 * len(point.counts),
    )
    labels = rect.adjusted(11, 3, -army_width - 4, -3)
    h = labels.height() // 3
    first = QRect(labels.x(), labels.y(), labels.width(), h)
    line(p, first, side.player, round(15 * scale), INK, True)
    line(p, first.translated(0, h), short_title(side), round(13 * scale), color)
    caption = time_label(p, point, first.width(), round(13 * scale), side.race)
    line(
        p,
        first.translated(0, h * 2),
        caption,
        round(13 * scale),
        GOLD if point.label != "Produced by" else color,
        True,
    )
    icons(
        p,
        art,
        QRect(rect.right() - army_width - 1, rect.y() + 4, army_width, rect.height() - 8),
        point.counts,
        69,
    )


def video_boxes(rect, item, scale):
    """Use exactly the painted locations when a link is clicked."""
    body = rect.adjusted(12, 8, -12, -9)
    h = round(24 * scale)
    y = body.top() + h + (0 if item.replay else 3) + (h - 1) // 2 - 9
    x = body.right() - len(item.links) * 23
    for link in item.links:
        yield link, QRect(x, y, 18, 18)
        x += 23


def draw_ticket(p, rect, item, art, selected=False, hover=False, scale=1):
    p.save()
    p.setClipRect(rect)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    c = item.card
    panel(p, rect, "" if item.replay else c.race, selected, hover)
    body = rect.adjusted(12, 8, -12, -9)
    h = round(24 * scale)
    top = QRect(body.x(), body.y(), body.width(), h)
    if item.replay:
        duration = stamp(c.frames / FPS) if c.frames else ""
        line(p, top, duration, round(14 * scale), MUTED, True, Qt.AlignRight)
        line(p, top.adjusted(0, 0, -59, 0), map_name(c.map_name), round(17 * scale), INK, True)
        line(
            p,
            top.translated(0, h).adjusted(0, 0, -len(item.links) * 23 - 3, 0),
            match_label(c) or c.played or c.matchup,
            round(13 * scale),
            MUTED,
        )
        y = body.y() + 2 * h + 3
        height = (body.bottom() - y - 4) // 2
        for index, side in enumerate(item.sides):
            bounds = QRect(body.x() - 4, y + index * (height + 5), body.width() + 8, height)
            draw_side(p, bounds, side, art[side.race], scale)
    else:
        point = benchmark(c)
        color = COLORS[c.race][2]
        tag = badge(p, top, c.tag, scale)
        name = ("★  " if c.favorite else "") + short_title(c)
        line(p, top.adjusted(0, 0, -tag, 0), name, round(16 * scale), INK, True)
        x = top.right() - len(item.links) * 23
        versus = top.translated(0, h + 3).adjusted(0, 0, x - top.right() - 3, 0)
        line(p, versus, f"{c.player} vs {c.opponent}", round(15 * scale), INK, True)
        army_width = min(round(body.width() * 0.55), len(point.counts) * 79)
        labels = QRect(body.x(), body.y() + 2 * h + 6, body.width() - army_width - 3, h)
        line(p, labels, map_name(c.map_name), round(13 * scale), color)
        line(
            p,
            labels.translated(0, h),
            "  ·  ".join(filter(None, (c.matchup, c.played))),
            round(13 * scale),
            color,
        )
        caption = time_label(p, point, labels.width(), round(14 * scale))
        line(
            p,
            labels.translated(0, 2 * h + 4),
            caption,
            round(14 * scale),
            GOLD if point.label != "Produced by" else color,
            True,
        )
        icons(
            p,
            art[c.race],
            QRect(body.right() - army_width, labels.y(), army_width, body.bottom() - labels.y()),
            point.counts,
            78,
        )
    for link, bounds in video_boxes(rect, item, scale):
        video_icon(link.platform).paint(p, bounds)
    p.restore()


class TicketDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.hovered = None

    def link_at(self, index, rect, pos):
        item = index.data(Qt.UserRole)
        if item:
            for link, box in video_boxes(rect.adjusted(0, 0, -4, -9), item, self.view.scale):
                if box.adjusted(-2, -2, 2, 2).contains(pos):
                    return link, box

    def sizeHint(self, option, index):
        h = 232 if self.view.replays else 155
        return QSize(1, round(h * self.view.scale) + 9)

    def paint(self, painter, option, index):
        item = index.data(Qt.UserRole)
        if item:
            draw_ticket(
                painter,
                option.rect.adjusted(0, 0, -4, -9),
                item,
                self.view.art,
                bool(option.state & QStyle.State_Selected),
                bool(option.state & QStyle.State_MouseOver),
                self.view.scale,
            )


class OpeningButton(QPushButton):
    """The entire card is keyboard-focusable and opens the corresponding player ID."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(0, 88)
        self.setCursor(Qt.PointingHandCursor)
        self.recording = None

    def sizeHint(self):
        return QSize(0, 134)

    def load(self, recording, art):
        self.recording = recording
        self.art = art
        side = recording.card
        point = benchmark(side, replay=True)
        self.setAccessibleName(
            f"View {side.player} opening · {short_title(side)} · {point.caption}"
        )
        counts = ", ".join(f"{n} {name}" for name, n in point.counts)
        self.setToolTip(
            f"{side.player} · {side.race}\n{short_title(side)}\n{counts}\n{explain(recording)}"
        )
        self.update()

    def paintEvent(self, event):
        if not self.recording:
            return
        c = self.recording.card
        point = benchmark(c, replay=True)
        compact = self.width() < 370 or self.height() < 114
        color = COLORS[c.race][2]
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            panel(p, self.rect(), c.race, self.hasFocus(), self.underMouse())
            body = self.rect().adjusted(11 if compact else 16, 5 if compact else 9, -10, -6)
            h = body.height() // 4
            top = QRect(body.x(), body.y(), body.width(), h)
            line(p, top, c.race, 13 if compact else 14, color, True)
            if self.width() > 284:
                badge(p, top.adjusted(0, 0, 133 - top.width(), 0), c.tag, 1)
            line(
                p,
                top,
                "Open  ›" if compact else "View opening   ›",
                13 if compact else 15,
                INK,
                True,
                Qt.AlignRight,
            )
            width = min(
                round(body.width() * (0.44 if not compact else 0.41)), 95 * len(point.counts)
            )
            labels = top.adjusted(0, 0, -width - 2, 0)
            line(p, labels.translated(0, h), c.player, 17 if compact else min(24, h - 3), INK, True)
            subtitle = top.translated(0, h * 2).adjusted(0, 0, -width - 2, 0)
            line(p, subtitle, short_title(c), 12 if compact else 16, color, True)
            line(
                p,
                labels.translated(0, h * 3),
                compact_time(point) if compact else point.caption,
                13 if compact else 15,
                GOLD if c.race != "Zerg" else "#ffb2b1",
                True,
            )
            icons(
                p,
                self.art,
                QRect(body.right() - width, body.y() + h, width, 3 * h),
                point.counts,
                90,
            )
