"""One opening benchmark shared by Multiplayer, Strategy and their default choices."""

from dataclasses import dataclass

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QStyle

from ..cards import BUILD_CARD_HEIGHT, BuildCard, CardChrome
from ..planning.benchmarks import observed
from ..planning.catalog import TAGS
from ..planning.readiness import PRODUCED, Benchmark, build_benchmark
from ..planning.spec import LOOPS
from ..play.ticket_art import ACCENT, COLORS, INK, badge, font, line, panel
from ..sidebar import OpeningCard
from ..widgets import art_scale
from . import opening_ticket
from .benchmarks import benchmark, short_title
from .engagements.presentation import STYLES
from .openings import Card, reviewed_side
from .ticket_art import GOLD, icons


@dataclass(frozen=True)
class PlanItem:
    key: int | str
    title: str
    opponent: str
    point: Benchmark
    origin: str
    card: Card | None = None
    build_card: BuildCard | None = None

    @classmethod
    def from_card(cls, card):
        return cls(card.id, short_title(card), card.opponent, benchmark(card), card.id, card)

    @classmethod
    def from_build(cls, key, build, info, saved):
        identity = reviewed_side(build)
        if observed(build):
            identity = build.origin, build.track.pid
        reference = saved.get(f"{identity[0]}:{identity[1]}") if identity else None
        name = build.name
        opponent = ""
        if " vs " in name:
            _, opponent = name.rsplit(" vs ", 1)
        if reference:
            opponent = reference.opponent
        elif build.track and build.track.opponent:
            opponent = build.track.opponent
        point = build_benchmark(build, info)
        if reference and (reference.engagement or not point or point.label == PRODUCED):
            point = benchmark(reference)
        if not point:
            point = Benchmark(round(build.cutoff * LOOPS), "Cutoff", info.army)
        card_data = (
            None
            if (reference and reference.engagement)
            else BuildCard.from_build(build, info, point)
        )
        return cls(
            key,
            name,
            opponent,
            point,
            reference.id if reference else "",
            reference,
            card_data,
        )

    def subtitle(self, position="", queued=False):
        players = f"{self.card.player} vs {self.card.opponent}"
        prefix = "Next game" if queued else position
        return f"{prefix} · {players}" if prefix else players

    @property
    def counts(self):
        return self.point.counts

    @property
    def summary(self):
        return self.point.caption


def benchmark_columns(area, record, subtitle, size, step, *, bold=False):
    """Reserve time and opponent text, then give the remaining space to unit counts."""
    metrics = QFontMetrics(font(size))
    subtitle_width = QFontMetrics(font(size, bold)).horizontalAdvance(subtitle)
    gap = max(4, size // 2)
    count = len(record.counts)
    # Keep the full time label if every icon can still be about three text heights.
    summary = record.summary
    available = area.width() - gap - metrics.horizontalAdvance(summary)
    if available < count * min(step, size * 3):
        summary = record.point.compact
    # Elide long opponents before squeezing a two-digit count into its neighbour.
    limit = min(area.width() // 2, area.width() - gap - count * min(step, 24))
    caption = max(metrics.horizontalAdvance(summary) + 2, min(subtitle_width + 1, limit))
    width = min(max(0, area.width() - caption - gap), count * step)
    text = area.adjusted(0, 0, -width - gap, 0)
    images = area.adjusted(area.width() - width, 0, 0, 0)
    return text, images, summary


def draw_plan_panel(p, rect, race, selected, hover, inherited):
    panel(p, rect, race, selected, hover)
    if inherited:
        p.setBrush(QColor("#99142437"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 8, 8)


def draw_opening(
    p, rect, page, record, room, scale, *, position="", first=False, queued=False, action="···"
):
    """Keep the time and the matching force together at every card width."""
    if record.card and record.card.engagement:
        title = short_title(record.card) if isinstance(record.key, str) else record.title
        opening_ticket.draw(
            p,
            rect,
            record.card,
            page.art,
            scale,
            title=title,
            subtitle=record.subtitle(position, queued),
            action=action,
        )
        return
    if record.build_card is not None and rect.height() >= round(120 * scale):
        record.build_card.draw(
            p,
            rect,
            page.art,
            scale,
            CardChrome(
                status_badge="Next game" if queued else position,
                status_accent=first or queued,
                action_label=action,
                show_panel=False,
            ),
        )
        return
    color = COLORS[page.race][2]
    bounds = rect.adjusted(11, 7, -10, -6)
    top = QRect(bounds.left(), bounds.top(), bounds.width(), round(23 * room))
    label = page.builds[record.key].matchup
    left = round(41 * room)
    line(
        p,
        top.adjusted(0, 0, -max(0, top.width() - left), 0),
        label,
        round(12 * room),
        color,
        True,
    )
    tag_box = QRect(top.x() + left, top.y(), round(72 * room), round(22 * room))
    show_tag = not position or top.width() >= round(215 * room)
    tag = record.card.badge if record.card else page.info[record.key].tag
    if show_tag:
        badge(p, tag_box, tag, room, styles=STYLES if record.card else TAGS)
    line(p, top, action, round(18 * room), color, True, Qt.AlignmentFlag.AlignRight)
    line(
        p,
        top.adjusted(left + round(74 * room) * show_tag, 0, -round(26 * room), 0),
        position,
        round(12 * room),
        ACCENT if first else INK,
        True,
        Qt.AlignmentFlag.AlignRight,
    )
    subtitle = f"vs {record.opponent}" if record.opponent else ""
    if not show_tag and not subtitle:
        subtitle = tag
    if queued:
        subtitle = "Next game only"
    content = bounds.adjusted(0, top.height() + 2, 0, 0)
    h = content.height() // 3
    size = round(13 * scale)
    wide = content.width() >= round(410 * room)
    area = content if wide else content.adjusted(0, h, 0, 0)
    step = min(area.height() + 2, round(70 * room))
    text, images, summary = benchmark_columns(area, record, subtitle, size, step)
    name = QRect(content.left(), content.top(), text.width() if wide else content.width(), h)
    below = QRect(text.left(), name.bottom() + 1, text.width(), h)
    if queued and below.width() < 100 * scale:
        subtitle = "Next game"
    line(p, name, record.title, round(16 * scale), INK, True)
    line(p, below, subtitle, size, ACCENT if queued else INK)
    line(p, below.translated(0, h), summary, size, GOLD if record.point.label == "Ready" else color)
    icons(p, page.art, images, record.counts, round(72 * room))


class PlanCard(OpeningCard):
    inherited = Qt.ItemDataRole.UserRole + 6
    section = Qt.ItemDataRole.UserRole + 7

    def section_height(self):
        return round(32 * self.room() * self.text_percent() / 100)

    def room(self):
        view = self.parent()
        return max(1, min(art_scale(view), view.width() / 360))

    def card_height(self):
        size = 123 if self.parent().page.height() >= 730 else 102
        return round(size * self.room() * max(1, self.text_percent() / 110)) + 7

    def sizeHint(self, option, index):
        extra = self.section_height() if index.data(self.section) else 0
        view = self.parent()
        key = index.data(Qt.ItemDataRole.UserRole)
        record = view.page.records.get(key)
        if record and record.card and record.card.engagement:
            position = ""
            if view.group:
                position = "First choice" if index.row() == 0 else f"Choice {index.row() + 1}"
            queued = view.page.queued and view.page.queued.keys[0] == key and not view.group
            scale = self.room() * self.text_percent() / 100
            spec = opening_ticket.layout(
                record.card,
                view.viewport().width() - 4,
                scale,
                subtitle=record.subtitle(position, queued),
            )
            return QSize(1, round(spec.height * scale) + 7 + extra)
        if record and record.build_card is not None:
            scale = self.room() * self.text_percent() / 100
            return QSize(1, round(BUILD_CARD_HEIGHT * scale) + 7 + extra)
        return QSize(1, self.card_height() + extra)

    def paint(self, p, option, index):
        if index.data(self.arriving):
            return
        view = self.parent()
        page = view.page
        key = index.data(Qt.ItemDataRole.UserRole)
        record = page.records.get(key)
        if not record:
            super().paint(p, option, index)
            return
        rect = option.rect.adjusted(0, 0, -4, -7)
        room = self.room()
        scale = room * self.text_percent() / 100
        p.save()
        p.setClipRect(rect)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if index.data(self.section):
            height = self.section_height()
            header = QRect(rect.left() + 4, rect.top(), rect.width() - 9, height)
            line(p, header, "From Default", round(13 * scale), "#c4d5e8", True)
            line(p, header, "Edit", round(13 * scale), "#96dafa", True, Qt.AlignmentFlag.AlignRight)
            rect.adjust(0, height, 0, 0)
        queued = page.queued and page.queued.keys[0] == key and not view.group
        highlight = (
            bool(option.state & QStyle.StateFlag.State_Selected)
            or queued
            or key == page.focus_key
            and view.group == page.focus_group
        )
        draw_plan_panel(
            p,
            rect,
            page.race,
            highlight,
            bool(option.state & QStyle.StateFlag.State_MouseOver),
            index.data(self.inherited),
        )
        position = ""
        if view.group:
            position = "First choice" if index.row() == 0 else f"Choice {index.row() + 1}"
        draw_opening(
            p,
            rect,
            page,
            record,
            room,
            scale,
            position=position,
            first=index.row() == 0,
            queued=queued,
        )
        p.restore()
