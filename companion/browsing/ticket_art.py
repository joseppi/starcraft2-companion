"""Race cards for the paired match list, opening list and comparison canvas."""

from math import ceil

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QPainter
from PySide6.QtWidgets import QPushButton, QSizePolicy, QStyle, QStyledItemDelegate

from ..artwork import GOLD
from ..model import stamp
from ..opponents.tracker import FPS
from ..planning.readiness import ESTIMATED, PRODUCED
from ..play.ticket_art import COLORS, INK, badge, font, line, map_name, panel
from ..vod_ui import video_icon
from . import opening_ticket
from .benchmarks import benchmark, explain, match_label, short_title
from .engagements.presentation import ROLES, STYLES
from .opening_axis import paint_icon

MUTED = "#afc3d9"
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
    return point.compact.replace(point.time, point.clock)


def time_label(p, point, width, size, race=""):
    p.setFont(font(size, True))
    short = compact_time(point)
    if race:
        full = race + "   ·   " + short
        if p.fontMetrics().horizontalAdvance(full) <= width:
            return full
    for label in (f"{point.label} {point.clock}", short):
        if p.fontMetrics().horizontalAdvance(label) <= width:
            return label
    return ("≈ " if point.label == ESTIMATED else "") + point.clock


def replay_label(card):
    """Call out home defenses in the paired view, including inferred macro builds."""
    if card.defending or card.interrupted or card.badge == "Unclear":
        role = card.engagement.encounter
        return role, ROLES[role][0]
    return card.badge, STYLES[card.badge][0]


def draw_dense_group(p, rect, card, art, scale):
    """Use the full row for a wide selection instead of losing units in a narrow pair."""
    e = card.engagement
    tint = COLORS[card.race][2]
    h = rect.height() // 3
    first = QRect(rect.x(), rect.y(), rect.width(), h)
    if early := e.opener:
        n = len(early.counts)
        name = round(11 * scale)
        label = opening_ticket.measure("Opener", name) + 4
        span = min((min(h, round(27 * scale)) + 1) * n, rect.width() - label - round(74 * scale))
        if span < 17 * n:
            span = min(rect.width() - 65, span + label)
            label = 0
        small = QRect(rect.right() - span + 1, rect.y(), span, h)
        if label:
            line(
                p,
                QRect(small.x() - label, rect.y(), label, h),
                "Opener",
                name,
                tint,
                True,
            )
        opening_ticket.group(p, art, small, early.counts, round(27 * scale), 1)
        first.adjust(0, 0, -span - label - 4, 0)
    player = f"{card.player} · {card.race}"
    if opening_ticket.measure(player, round(13 * scale)) > first.width():
        player = card.player
    line(p, first, player, round(13 * scale), INK, True)
    when = benchmark(card).clock
    time_size = round(14 * scale)
    time_width = opening_ticket.measure(when, time_size) + 8
    center = QRect(0, 0, time_width, min(h, round(19 * scale)))
    center.moveCenter(rect.center())
    center.moveTop(first.bottom() + 1)
    left = QRect(rect.x(), center.y(), center.left() - rect.left() - 2, center.height())
    right = left.translated(center.width() + left.width() + 4, 0)
    line(p, left, short_title(card), round(11 * scale), tint)
    line(p, center, when, time_size, GOLD, True, Qt.AlignCenter)
    label, color = replay_label(card)
    role = f"{label} · {e.order.total} selected"
    if opening_ticket.measure(role, round(11 * scale)) > right.width():
        role = label
    role_size = opening_ticket.fit(role, round(11 * scale), right.width())
    line(p, right, role, role_size, color, True, Qt.AlignRight)
    area = rect.adjusted(0, center.bottom() + 1 - rect.top(), 0, 0)
    opening_ticket.group(p, art, area, e.order.counts, round(48 * scale), 2)


def draw_group(p, rect, card, art, scale, *, button=False):
    """A compact side of a paired replay. Keep the player and force together."""
    e = card.engagement
    caption, color = replay_label(card)
    counts = e.order.counts
    tint = COLORS[card.race][2]
    h = rect.height() // 3
    width = min(round(rect.width() * 0.60), round(max(110, 44 * len(counts)) * scale))
    if e.opener:
        label = opening_ticket.measure("Opener", round(11 * scale)) + 4
        role = opening_ticket.measure(caption, round(12 * scale)) + round(14 * scale)
        required = label + role + 21 * len(e.opener.counts)
        width = min(width, rect.width() - required)
    if width < max(round(72 * scale), len(counts) * 23):
        draw_dense_group(p, rect, card, art, scale)
        return
    labels = QRect(rect.x(), rect.top(), rect.width() - width - 4, h)
    p.setFont(font(round(14 * scale), True))
    player = f"{card.player} · {card.race}"
    if p.fontMetrics().horizontalAdvance(player) > labels.width():
        player = card.player
    spare = max(0, labels.width() - p.fontMetrics().horizontalAdvance(player))
    line(p, labels, player, round(14 * scale), INK, True)
    title = short_title(card)
    if (
        not card.renamed
        and " → " in title
        and opening_ticket.measure(title, round(12 * scale), False) > labels.width()
    ):
        title = title.split(" · ", 1)[-1]
    line(p, labels.translated(0, h), title, round(12 * scale), tint)
    third = labels.translated(0, h * 2)
    line(p, third, caption, round(12 * scale), color, True)
    if e.opener:
        start = p.fontMetrics().horizontalAdvance(caption) + round(10 * scale)
        small = third.adjusted(start, 0, 0, 0)
        n = len(e.opener.counts)
        size = min(h, round(28 * scale))
        label_size = round(11 * scale)
        line(p, small, "Opener", label_size, tint, True)
        small.adjust(label, 0, 0, 0)
        small.setWidth(min(small.width(), (size + 1) * n))
        opening_ticket.group(p, art, small, e.opener.counts, size, 1)
    right = QRect(rect.right() - width + 1, rect.y(), width, rect.height())
    when = benchmark(card).clock
    text = f"{e.order.total} selected  ·  {when}"
    size = round(13 * scale)
    p.setFont(font(size, True))
    top = QRect(right.x(), right.y(), width, min(h, round(25 * scale)))
    # Qt elides at fractional widths. Round up and borrow only unused space beside the player.
    needed = ceil(QFontMetricsF(p.fontMetrics()).horizontalAdvance(text))
    if needed > width + spare:
        text = when
    elif needed > width:
        top.adjust(width - needed, 0, 0, 0)
    line(p, top, text, size, GOLD, True, Qt.AlignCenter)
    area = right.adjusted(0, top.height(), 0, 0)
    if button and not card.practice_match and rect.height() > 99:
        area.adjust(0, 0, 0, -round(19 * scale))
        line(
            p,
            QRect(right.x(), area.bottom() + 1, width, right.bottom() - area.bottom()),
            "View opening  ›",
            round(12 * scale),
            INK,
            True,
            Qt.AlignCenter,
        )
    opening_ticket.group(p, art, area, counts, round(65 * scale), 2)


def draw_side(p, rect, side, art, scale):
    color = COLORS[side.race][2]
    point = benchmark(side, replay=True)
    p.setBrush(QColor(DARK[side.race]))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(rect, 6, 6)
    p.fillRect(rect.x(), rect.y() + 4, 3, rect.height() - 8, QColor(color))
    if side.engagement:
        draw_group(p, rect.adjusted(10, 3, -5, -3), side, art, scale)
        return
    army_width = min(
        max(0, rect.width() - round(114 * scale)),
        round(rect.width() * 0.53),
        round(71 * scale) * len(point.counts),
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
        color if point.label in (ESTIMATED, PRODUCED) else GOLD,
        True,
    )
    icons(
        p,
        art,
        QRect(rect.right() - army_width - 1, rect.y() + 4, army_width, rect.height() - 8),
        point.counts,
        round(69 * scale),
    )


def video_boxes(rect, item, scale):
    """Use exactly the painted locations when a link is clicked."""
    if not item.replay:
        yield from opening_ticket.link_boxes(rect, item, scale)
        return
    body = rect.adjusted(12, 8, -12, -9)
    h = round(24 * scale)
    size, step = round(18 * scale), round(23 * scale)
    y = body.top() + h + (h - 1) // 2 - size // 2
    x = body.right() - len(item.links) * step
    for link in item.links:
        yield link, QRect(x, y, size, size)
        x += step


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
    links_width = len(item.links) * round(23 * scale)
    if item.replay:
        duration = stamp(c.frames / FPS) if c.frames else ""
        line(p, top, duration, round(14 * scale), MUTED, True, Qt.AlignRight)
        line(
            p,
            top.adjusted(0, 0, -round(59 * scale), 0),
            map_name(c.map_name),
            round(17 * scale),
            INK,
            True,
        )
        line(
            p,
            top.translated(0, h).adjusted(0, 0, -links_width - 3, 0),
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
        opening_ticket.draw(p, rect, c, art[c.race], scale, links=len(item.links))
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

    def sizeHint(self, option, index, card=None):
        scale = self.view.scale
        h = 232
        if not self.view.replays:
            if card is None:
                card = index.data(Qt.UserRole).card
            width = option.widget.viewport().width() - 4 if option.widget else option.rect.width()
            h = opening_ticket.layout(card, width, scale).height
        return QSize(1, round(h * scale) + 9)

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
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.recording = None

    def sizeHint(self):
        return QSize(0, 134)

    def load(self, recording, art):
        self.recording = recording
        self.art = art
        side = recording.card
        point = benchmark(side)
        self.setEnabled(not side.practice_match)
        self.setCursor(Qt.ArrowCursor if side.practice_match else Qt.PointingHandCursor)
        self.setAccessibleName(
            f"{side.player} · {short_title(side)} · {point.caption}"
            if side.practice_match
            else f"View {side.player} opening · {short_title(side)} · {point.caption}"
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
        point = benchmark(c)
        compact = self.width() < 370 or self.height() < 114
        scale = max(1, min(2, self.height() / 134, self.width() / 470))
        color = COLORS[c.race][2]
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            panel(p, self.rect(), c.race, self.hasFocus(), self.isEnabled() and self.underMouse())
            if c.engagement:
                draw_group(p, self.rect().adjusted(12, 6, -12, -6), c, self.art, scale, button=True)
                return
            body = self.rect().adjusted(11 if compact else 16, 5 if compact else 9, -10, -6)
            h = body.height() // 4
            top = QRect(body.x(), body.y(), body.width(), h)
            line(p, top, c.race, 13 if compact else round(14 * scale), color, True)
            if self.width() > 284:
                badge(
                    p,
                    top.adjusted(0, 0, round(133 * scale) - top.width(), 0),
                    c.badge,
                    scale,
                    styles=STYLES,
                )
            line(
                p,
                top,
                "" if c.practice_match else "Open  ›" if compact else "View opening   ›",
                13 if compact else round(15 * scale),
                INK,
                True,
                Qt.AlignRight,
            )
            width = min(
                round(body.width() * (0.44 if not compact else 0.41)),
                round(95 * scale) * len(point.counts),
            )
            labels = top.adjusted(0, 0, -width - 2, 0)
            line(
                p,
                labels.translated(0, h),
                c.player,
                17 if compact else min(round(24 * scale), h - 3),
                INK,
                True,
            )
            subtitle = top.translated(0, h * 2).adjusted(0, 0, -width - 2, 0)
            line(p, subtitle, short_title(c), 12 if compact else round(16 * scale), color, True)
            line(
                p,
                labels.translated(0, h * 3),
                compact_time(point) if compact else f"{point.label} {point.clock}",
                13 if compact else round(15 * scale),
                GOLD if point.label == "Ready" else color,
                True,
            )
            icons(
                p,
                self.art,
                QRect(body.right() - width, body.y() + h, width, 3 * h),
                point.counts,
                round(90 * scale),
            )
