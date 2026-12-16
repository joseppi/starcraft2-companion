"""Shared in-game strip. Ordinary matches supply a clock, Play adds observed starts."""

from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from .model import loop_tenths

READY = "#63ee99"
LATER = "#91afc8"
DONE = "#80b9e6"
LATE = "#ffca77"
LEAD = 5
NOW_SECONDS = 1.0


@dataclass
class CueHighlights:
    # Keyed by cue identity. Only Play supplies target and observed game loops.
    tracked: dict[int, int] = field(default_factory=dict)
    observed: dict[int, int | None] = field(default_factory=dict)
    sample_loop: int = 0

    def done(self, cue, now):
        # A first sighting of an already complete structure resolves the cue
        # but provides no start time from which to calculate a delay.
        key = id(cue)
        if key in self.observed:
            return True
        return key not in self.tracked and now >= cue.at

    def state(self, cue, now, focus):
        if self.done(cue, now):
            # The next step can be highlighted immediately in clock-only matches.
            # Leave a brief start signal on the scheduled icon as it passes.
            if (
                id(cue) not in self.tracked
                and id(cue) not in self.observed
                and 0 <= now - cue.at < NOW_SECONDS
            ):
                return "now"
            return "done"
        if cue is focus and now >= cue.at - LEAD:
            return "now" if now >= cue.at else "ready"
        return "later"

    def delay(self, cue, focus):
        key = id(cue)
        if key not in self.tracked:
            return None
        when = self.observed.get(key, self.sample_loop if cue is focus else None)
        if when is not None:
            # Use a confirmed sample, never the interpolated rendering clock.
            tenths = loop_tenths(when - self.tracked[key])
            if tenths > 0:
                return f"+{tenths / 10:.1f}s"
        return None


def draw_cursor(painter, x, height):
    painter.fillRect(QRectF(x - 3, 0, 6, height), QColor(75, 235, 137, 40))
    painter.fillRect(QRectF(x - 1, 0, 2, height), QColor(READY))


def draw_icon(painter, rect, image, state, focused):
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing)
    active = state in ("ready", "now")
    if focused or active:
        edge = QRectF(rect).adjusted(-2, -2, 2, 2)
        color = QColor({"ready": READY, "now": LATE}.get(state, LATER))
        if active:
            glow = QColor(color)
            glow.setAlpha(50)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(glow, 5))
            painter.drawRoundedRect(edge, 8, 8)
        shade = {"ready": "#0b3325", "now": "#452b0f"}.get(state, "#112232")
        background = QColor(shade)
        background.setAlpha(220 if active else 176)
        painter.setBrush(background)
        painter.setPen(QPen(color, 2 if active else 1))
        painter.drawRoundedRect(edge, 7, 7)
    opacity = {"ready": 1.0, "now": 1.0, "later": 0.80 if focused else 0.60, "done": 0.48}
    painter.setOpacity(opacity[state])
    painter.drawImage(rect, image)
    if state == "done":
        painter.setOpacity(1)
        r = min(7.5, rect.width() * 0.30)
        center = rect.bottomRight() - QPointF(r - 1, r - 1)
        painter.setPen(QPen(QColor("#0c1b2b"), 1.2))
        painter.setBrush(QColor(DONE))
        painter.drawEllipse(center, r, r)
        painter.setPen(QPen(QColor("#0c1b2b"), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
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
        text = delay or {"now": "NOW", "ready": "READY"}.get(state)
        if delay and state == "now":
            text = f"NOW  {delay}"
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
    painter.setRenderHint(QPainter.Antialiasing)
    font = painter.font()
    font.setPixelSize(12 if lane_height >= 60 else 11)
    font.setBold(True)
    painter.setFont(font)
    measure = painter.fontMetrics().horizontalAdvance
    for badge, text, state in cue_badges(
        sprites, highlights, focus, now, width, lane_height, measure
    ):
        ink = QColor("#08131f")
        color = QColor(READY if state == "ready" else LATE)
        filled = state != "done"
        painter.setPen(QPen(color, 0.8))
        painter.setBrush(color if filled else ink)
        painter.drawRoundedRect(badge, 4, 4)
        painter.setPen(ink if filled else color)
        painter.drawText(badge, Qt.AlignCenter, text)
    painter.restore()
