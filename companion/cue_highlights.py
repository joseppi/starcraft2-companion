"""Shared in-game strip. Ordinary matches supply a clock, Play adds observed starts."""

from dataclasses import dataclass, field
from math import ceil

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF

from .model import loop_tenths
from .planning.spec import LOOPS
from .research import RESEARCH_NAMES

READY = "#63ee99"
NEXT = "#79c6ff"
LATER = "#91afc8"
DONE = "#80b9e6"
LATE = "#ffca77"
UPGRADE = "#ffcf70"
LEAD = 5
PRACTICE_LEAD = 3
NOW_SECONDS = 1.0
ACTIVE_COLORS = {"next": NEXT, "ready": READY, "now": LATE}


@dataclass
class CueHighlights:
    # Keyed by cue identity. Only Play supplies target and observed game loops.
    tracked: dict[int, int] = field(default_factory=dict)
    observed: dict[int, int | None] = field(default_factory=dict)
    sample_loop: int = 0
    # None means clock-only play. An empty set means no cue can be funded.
    affordable: set[int] | None = None
    missing_minerals: dict[int, int] = field(default_factory=dict)
    # Practice may hold or rebase the strip. The raw clock still scores starts.
    adjusted: int | None = None
    offset: int = 0
    focus: object | None = None
    challenge: bool = False
    pending: set[int] = field(default_factory=set)
    skipped: set[int] = field(default_factory=set)
    blocked: dict[int, str] = field(default_factory=dict)

    @property
    def coached(self):
        return self.adjusted is not None or self.challenge

    @property
    def presentation_loop(self):
        return self.adjusted if self.adjusted is not None else self.sample_loop

    def remaining(self, cue, now):
        # Play's icons may still be moving between two observations. Only the
        # confirmed loop can start a countdown, release a cue or signal NOW.
        if self.affordable is None:
            return cue.at - now
        return (round(cue.at * LOOPS) - self.presentation_loop) / LOOPS

    def done(self, cue, now):
        # A first sighting of an already complete structure resolves the cue
        # but provides no start time from which to calculate a delay.
        key = id(cue)
        if self.coached:
            return not self.challenge and key in self.observed
        if key in self.observed:
            return True
        return key not in self.tracked and self.remaining(cue, now) <= 0

    def state(self, cue, now, focus):
        if self.challenge or id(cue) in self.skipped:
            return "later"
        if id(cue) in self.pending:
            return "ordered"
        funded = self.affordable is None or id(cue) in self.affordable
        remaining = self.remaining(cue, now)
        if self.done(cue, now):
            # The next step can be highlighted immediately in clock-only matches.
            # Leave a brief start signal on the scheduled icon as it passes.
            if (
                funded
                and id(cue) not in self.tracked
                and id(cue) not in self.observed
                and -NOW_SECONDS < remaining <= 0
            ):
                return "now"
            return "done"
        # A missed building can still be in focus when research reaches the cursor.
        # Keep the one-second signal without overriding a trainer pause or challenge.
        if (
            cue is not focus
            and not self.coached
            and -NOW_SECONDS < remaining <= 0
            and cue.structure in RESEARCH_NAMES
        ):
            return "now" if funded else "next"
        lead = PRACTICE_LEAD if self.affordable is not None else LEAD
        if cue is not focus or remaining > lead:
            return "later"
        if not funded:
            return "next"
        return "now" if remaining <= 0 else "ready"

    def badge(self, cue, state, now):
        if state == "ordered":
            return "ORDERED"
        if state not in ACTIVE_COLORS:
            return ""
        if self.affordable is None or state == "now":
            return state.upper()
        remaining = self.remaining(cue, now)
        countdown = f"IN {ceil(remaining)}s" if remaining > 0 else ""
        missing = self.missing_minerals.get(id(cue))
        if missing:
            return f"{countdown} · NEED {missing} M" if countdown else f"NEED {missing} M"
        if id(cue) in self.blocked:
            return countdown or self.blocked[id(cue)]
        return countdown or "NEXT"

    def delay(self, cue, focus):
        key = id(cue)
        if self.challenge or key not in self.tracked:
            return None
        when = self.observed.get(key, self.sample_loop - self.offset if cue is focus else None)
        if when is not None:
            # Use a confirmed sample, never the interpolated rendering clock.
            tenths = loop_tenths(when - self.tracked[key])
            if tenths > 0:
                return f"+{tenths / 10:.1f}s"
        return None


def draw_cursor(painter, x, height):
    painter.fillRect(QRectF(x - 3, 0, 6, height), QColor(75, 235, 137, 40))
    painter.fillRect(QRectF(x - 1, 0, 2, height), QColor(READY))


def draw_upgrade(p, rect, name, *, overlay=False):
    """Keep research levels distinct from stock counts and the strip's completion check."""
    side = min(rect.width(), rect.height())
    gold = QColor(UPGRADE)
    if side < 6:
        p.fillRect(rect, gold)
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    radius = max(3, side // 7)
    p.setPen(QPen(gold, 1.5 if side >= 30 else 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
    level = name.rpartition(" Level ")[2]
    if level.isdecimal() and side >= 16:
        font = QFont("Segoe UI", -1, QFont.Weight.Bold)
        font.setPixelSize(max(9, round(side * 0.31)))
        p.setFont(font)
        text = "+" + level
        pad = max(1, round(side / 14))
        ink = p.fontMetrics().tightBoundingRect(text)
        badge = QRect(0, 0, min(side, ink.width() + 2 * pad), ink.height() + 2 * pad)
        if overlay:
            badge.moveBottomLeft(rect.bottomLeft())
        else:
            badge.moveBottomRight(rect.bottomRight())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gold)
        p.drawRoundedRect(badge, 4, 4)
        p.setPen(QColor("#211709"))
        p.drawText(badge.center() - ink.center(), text)
    p.restore()


def draw_icon(painter, rect, image, state, focused, upgrade=None):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    active = state in ACTIVE_COLORS
    if focused or active:
        edge = QRectF(rect).adjusted(-2, -2, 2, 2)
        color = QColor(ACTIVE_COLORS.get(state, LATER))
        if active:
            glow = QColor(color)
            glow.setAlpha(50)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(glow, 5))
            painter.drawRoundedRect(edge, 8, 8)
        shade = {"ready": "#0b3325", "now": "#452b0f", "next": "#0b2b48"}.get(state, "#112232")
        background = QColor(shade)
        background.setAlpha(220 if active else 176)
        painter.setBrush(background)
        painter.setPen(QPen(color, 2 if active else 1))
        painter.drawRoundedRect(edge, 7, 7)
    opacity = {"later": 0.80 if focused else 0.60, "done": 0.48, "ordered": 0.75}
    painter.setOpacity(1.0 if active else opacity[state])
    painter.drawImage(rect, image)
    if upgrade:
        if state == "later":
            painter.setOpacity(1)
        draw_upgrade(painter, rect.toRect(), upgrade, overlay=True)
    if state == "done":
        painter.setOpacity(1)
        r = min(7.5, rect.width() * 0.30)
        center = rect.bottomRight() - QPointF(r - 1, r - 1)
        painter.setPen(QPen(QColor("#0c1b2b"), 1.2))
        painter.setBrush(QColor(DONE))
        painter.drawEllipse(center, r, r)
        painter.setPen(
            QPen(
                QColor("#0c1b2b"),
                1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawPolyline(
            QPolygonF(
                [
                    center + QPointF(x * r, y * r)
                    for x, y in ((-0.44, 0), (-0.12, 0.32), (0.46, -0.34))
                ]
            )
        )
    painter.restore()


def cue_badges(sprites, highlights, focus, now, width, lane_height, measure):
    """Align the label with the icon even when only its last pixels remain."""
    labels = []
    for cue, rect, _ in sprites:
        state = highlights.state(cue, now, focus)
        delay = highlights.delay(cue, focus)
        text = highlights.badge(cue, state, now)
        if delay:
            text = f"{text}  {delay}" if text else delay
        if not text:
            continue
        size = measure(text) + 10
        x, y = rect.center().x(), rect.center().y()
        left = max(1, min(x - size / 2, width - size - 1))
        badge = QRectF(left, y - lane_height / 2 + 1, size, 18)
        if any(badge.intersects(other) for other in labels):
            badge.moveLeft(max(other.right() + 1 for other in labels if badge.intersects(other)))
        labels.append(badge.adjusted(-1, -1, 1, 1))
        yield badge, text, state


def draw_badges(painter, sprites, highlights, focus, now, width, lane_height):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    font = painter.font()
    font.setPixelSize(12 if lane_height >= 60 else 11)
    font.setBold(True)
    painter.setFont(font)
    measure = painter.fontMetrics().horizontalAdvance
    for badge, text, state in cue_badges(
        sprites, highlights, focus, now, width, lane_height, measure
    ):
        ink = QColor("#08131f")
        color = QColor(NEXT if state == "ordered" else ACTIVE_COLORS.get(state, LATE))
        filled = state != "done"
        painter.setPen(QPen(color, 0.8))
        painter.setBrush(color if filled else ink)
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(ink if filled else color)
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
