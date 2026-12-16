"""Game Plan shows produced counts, independently of a practice readiness target."""

from collections import Counter
from dataclasses import dataclass

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QStyle

from ..model import precise, stamp
from ..planning.counts import counts_for
from ..planning.spec import LOOPS
from ..play.ticket_art import ACCENT, COLORS, INK, badge, line, panel
from ..sidebar import OpeningCard, build_subtitle
from .openings import reviewed_side
from .ticket_art import icons


@dataclass(frozen=True)
class PlanItem:
    key: int
    title: str
    opponent: str
    summary: str
    counts: tuple
    origin: str
    target: str

    @classmethod
    def from_build(cls, key, build, info, saved):
        identity = reviewed_side(build)
        if build.track and build.source == "Replay" and not build.plan:
            identity = build.origin, build.track.pid
        reference = saved.get(f"{identity[0]}:{identity[1]}") if identity else None
        name = build.name
        opponent = ""
        if " vs " in name:
            name, opponent = name.rsplit(" vs ", 1)
        if reference:
            opponent = reference.opponent
        elif build.track and build.track.opponent:
            opponent = build.track.opponent
        text = f"Cutoff {stamp(build.cutoff)}"
        counts = info.army
        evidence = counts_for(build)
        if reference:
            text = f"Produced by {stamp(min(300, reference.end / LOOPS))}"
            counts = reference.army
        elif evidence and not evidence.sheet:
            through = min(300, build.track.end / LOOPS) if build.track else 300
            births, _ = evidence.card_events(through)
            totals = Counter(
                {u: len(times) for u, times in births.items() if u not in {"SCV", "MULE"} and times}
            )
            counts = tuple(totals.most_common(4))
            text = f"Produced by {stamp(through)}"
        target = (
            f"{info.primary} at {precise(info.ready / LOOPS)}"
            if info.primary and info.ready is not None
            else build_subtitle(build, info)
        )
        return cls(key, name, opponent, text, counts, reference.id if reference else "", target)


class PlanCard(OpeningCard):
    def sizeHint(self, option, index):
        size = 123 if self.parent().page.height() >= 730 else 102
        return QSize(1, round(size * max(1, self.text_percent() / 110)) + 7)

    def paint(self, p, option, index):
        if index.data(self.arriving):
            return
        view = self.parent()
        page = view.page
        key = index.data(Qt.UserRole)
        record = page.records.get(key)
        if not record:
            super().paint(p, option, index)
            return
        b = page.builds[key]
        info = page.info[key]
        rect = option.rect.adjusted(0, 0, -4, -7)
        scale = self.text_percent() / 100
        p.save()
        p.setClipRect(rect)
        p.setRenderHint(QPainter.Antialiasing)
        highlight = (
            bool(option.state & QStyle.State_Selected)
            or key == page.focus_key
            and view.group == page.focus_group
        )
        panel(p, rect, "Terran", highlight, bool(option.state & QStyle.State_MouseOver))
        color = COLORS["Terran"][2]
        bounds = rect.adjusted(11, 7, -10, -6)
        top = QRect(bounds.left(), bounds.top(), bounds.width(), 23)
        position = ""
        if view.group:
            position = (
                ("First choice", "Second choice")[index.row()]
                if index.row() < 2
                else f"Choice {index.row() + 1}"
            )
        label = b.matchup if bounds.width() < 345 else "TERRAN   ·   " + b.matchup
        left = 113 if bounds.width() >= 345 else 45
        line(p, top.adjusted(0, 0, -max(0, top.width() - left), 0), label, 12, color, True)
        tag_box = QRect(top.x() + left, top.y(), 80, 22)
        badge(p, tag_box, info.tag, 1)
        line(
            p,
            top.adjusted(left + 84, 0, 0, 0),
            position,
            12,
            ACCENT if index.row() == 0 else INK,
            True,
            Qt.AlignRight,
        )
        room = rect.height() - 35
        label_width = bounds.width()
        width = min(round(label_width * 0.49), len(record.counts) * 70)
        content = QRect(bounds.left(), top.bottom() + 4, label_width, room)
        text = content.adjusted(0, 0, -width - 2, 0)
        h = room // 3
        name = QRect(text.left(), text.top(), text.width(), h)
        if width and text.width() < 205:
            name.setWidth(label_width)
            images = QRect(content.right() - width, content.top() + h, width, 2 * h - 3)
        else:
            images = QRect(content.right() - width, content.top(), width, room - 3)
        line(p, name, record.title, round(16 * scale), INK, True)
        below = QRect(text.x(), text.y() + h, text.width(), h)
        subtitle = f"vs {record.opponent}" if record.opponent else b.map_name
        line(p, below, subtitle, round(13 * scale), INK)
        line(p, below.translated(0, h), record.summary, round(13 * scale), color)
        icons(p, page.art, images, record.counts, 72)
        p.restore()
