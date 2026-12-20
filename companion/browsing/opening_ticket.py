"""Responsive opening ticket shared by Discover, Library, Play and Game Plan."""

from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPen

from ..planning.readiness import ESTIMATED, PRODUCED
from ..play.ticket_art import COLORS, INK, badge, font, line, map_name
from .benchmarks import benchmark, short_title
from .engagements.presentation import STYLES, economy
from .opening_axis import paint_icon

STANDARD = 162
GOLD = "#ffdf95"


@lru_cache(maxsize=4096)
def measure(text, size, bold=True):
    return QFontMetrics(font(size, bold)).horizontalAdvance(text)


def fit(text, size, width, bold=True):
    while size > 11 and measure(text, size, bold) > width:
        size -= 1
    return size


def group_boxes(area, count, maximum, gap=4):
    """Keep the entire selection on a single, centered row, including a lone type."""
    if not count:
        return
    gap = min(gap, max(0, area.width() // count - 23))
    size = min(maximum, area.height(), (area.width() + gap) // count - gap)
    span = count * size + (count - 1) * gap
    x = area.x() + (area.width() - span) // 2
    y = area.y() + (area.height() - size) // 2
    for i in range(count):
        yield QRect(x + i * (size + gap), y, size, size)


def group(p, art, area, counts, maximum, gap=4):
    boxes = group_boxes(area, len(counts), maximum, gap)
    for (name, count), rect in zip(counts, boxes, strict=True):
        paint_icon(p, art, rect, name, count)


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    players: str
    meta: str
    text_width: int
    opener_label: QRect
    opener_icons: QRect


def layout(card, width, scale, *, subtitle=""):
    # Design in logical pixels and apply one uniform scale to text and icons.
    width = max(235, round(width / scale))
    small = width < 325
    sep = " · " if small else "  ·  "
    meta = sep.join(
        filter(None, (card.matchup, map_name(card.map_name).removesuffix(" LE"), card.played))
    )
    players = subtitle or f"{card.player} vs {card.opponent}"
    early = card.engagement and card.engagement.opener
    space = width - 24
    text_width = space
    height = STANDARD
    title, icons = QRect(), QRect()
    if early:
        n = len(early.counts)
        available = space - 5 - max(measure(players, 13), measure(meta, 11, False))
        label = measure("Opener", 12) + 7
        size = 30 if small else 34
        span = label + n * (size + 2)
        stacked = max(measure("Opener", 11) + 2, n * (29 if small else 31))
        if span <= available:
            text_width -= span + 5
            title = QRect(width - span - 12, 33, label, size)
            icons = QRect(title.right() + 1, title.y(), span - label, size)
        elif stacked <= available:
            text_width -= stacked + 5
            title = QRect(width - 12 - stacked, 28, stacked, 14)
            icons = QRect(title.x(), 42, stacked, 27 if small else 29)
        else:
            title = QRect(12, 69, label, 30)
            icons = QRect(title.right() + 1, 69, space - label, 30)
            height += 35
    return Layout(width, height, players, meta, text_width, title, icons)


def _fit_transform(card, rect, scale, *, subtitle=""):
    a = layout(card, rect.width(), scale, subtitle=subtitle)
    s = min(rect.width() / a.width, rect.height() / a.height)
    if rect.height() / a.height < rect.width() / a.width:
        a = layout(card, rect.width(), s, subtitle=subtitle)
        s = min(rect.width() / a.width, rect.height() / a.height)
    dx = (rect.width() - a.width * s) / 2
    dy = (rect.height() - a.height * s) / 2
    return a, s, dx, dy


def link_boxes(rect, item, scale):
    a, s, dx, dy = _fit_transform(item.card, rect, scale)
    right = a.width - 12 - (measure(item.card.badge, 11) + 20 if item.card.badge else 0)
    x = right - 23 * len(item.links)
    for link in item.links:
        yield (
            link,
            QRect(
                rect.x() + round(dx + x * s),
                rect.y() + round(dy + 8 * s),
                round(18 * s),
                round(18 * s),
            ),
        )
        x += 23


def footer(p, art, width, top, card, point):
    tint = COLORS[card.race][2]
    p.setPen(QPen(QColor(210, 230, 245, 48), 1))
    p.drawLine(12, top, width - 12, top)
    middle = QRect((width - 64) // 2, top + 1, 64, 26)
    left = QRect(12, middle.y(), middle.x() - 18, 26)
    end = QRect(middle.right() + 7, middle.y(), width - middle.right() - 19, 26)
    if card.engagement:
        action = "defending" if card.defending or card.interrupted else "selected"
        total = f"{card.engagement.order.total} {action}"
        right = economy(card)
        if measure(right, 11) > end.width():
            right = economy(card, compact=True)
        if measure(right, 11) > end.width():
            right = right.replace("  ·  ", " · ")
    else:
        total = point.label
        right = "From production" if point.label in (ESTIMATED, PRODUCED) else "Reviewed"
    line(p, left, total, fit(total, 13, left.width()), INK, True)
    line(
        p,
        middle,
        point.clock,
        fit(point.clock, 20, middle.width()),
        GOLD,
        True,
        Qt.AlignmentFlag.AlignCenter,
    )
    if card.engagement and measure(right, 11) > end.width() and " · " in right:
        # A narrow sidebar still needs both facts, including the worker type.
        upper, lower = right.split(" · ", 1)
        half = QRect(end.x(), end.y(), end.width(), end.height() // 2)
        line(p, half, upper, 11, tint, True, Qt.AlignmentFlag.AlignRight)
        line(
            p, half.translated(0, half.height()), lower, 11, tint, True, Qt.AlignmentFlag.AlignRight
        )
    else:
        line(p, end, right, fit(right, 13, end.width()), tint, True, Qt.AlignmentFlag.AlignRight)
    area = QRect(16, top + 29, width - 32, 50)
    if point.counts:
        group(p, art, area, point.counts, 50)
    else:
        line(
            p, area, "No army recorded by this time", 12, tint, False, Qt.AlignmentFlag.AlignCenter
        )


def draw(p, rect, card, art, scale, *, links=0, title="", subtitle="", action=""):
    a, s, dx, dy = _fit_transform(card, rect, scale, subtitle=subtitle)
    tint = COLORS[card.race][2]
    p.save()
    p.translate(rect.left() + dx, rect.top() + dy)
    p.scale(s, s)
    action_width = 25 if action else 0
    top = QRect(12, 7, a.width - 22 - action_width, 21)
    if action:
        line(p, QRect(a.width - 34, 5, 23, 23), action, 18, tint, True, Qt.AlignmentFlag.AlignRight)
    tag = badge(p, top, card.badge, 1, styles=STYLES)
    head = ("★  " if card.favorite else "") + (title or short_title(card))
    title_width = a.width - 24 - tag - links * 23 - action_width - (4 if links else 0)
    if (
        not title
        and not card.renamed
        and " → " in head
        and " · " in head
        and measure(head, 11) > title_width
    ):
        head = ("★  " if card.favorite else "") + head.partition(" · ")[2]
    line(p, QRect(12, 5, title_width, 23), head, fit(head, 16, title_width), INK, True)
    line(p, QRect(12, 30, a.text_width, 21), a.players, fit(a.players, 14, a.text_width), INK, True)
    line(p, QRect(12, 51, a.text_width, 18), a.meta, fit(a.meta, 12, a.text_width, False), tint)
    if card.engagement and (early := card.engagement.opener):
        stacked = a.opener_label.height() < 20
        line(
            p,
            a.opener_label,
            "Opener",
            11 if stacked else 12,
            tint,
            True,
            Qt.AlignmentFlag.AlignCenter if stacked else Qt.AlignmentFlag.AlignLeft,
        )
        area = a.opener_icons
        if a.height > STANDARD:
            area.setWidth(min(area.width(), len(early.counts) * 32))
        group(p, art, area, early.counts, area.height(), gap=2)
    footer(p, art, a.width, a.height - 87, card, benchmark(card))
    p.restore()
