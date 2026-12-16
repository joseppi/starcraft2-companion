"""Full-game production and losses for two participants on a single game-loop clock."""

from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QSizePolicy, QSlider, QWidget

from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..play.ticket_art import ACCENT, COLORS, INK, line
from ..sidebar import OpeningTitle
from ..widgets import box, button, card, label, row
from .benchmarks import benchmark
from .opening_axis import _spread, paint_icon
from .ticket_art import DARK, MUTED, OpeningButton

RED = "#ff797d"


@dataclass(frozen=True)
class Position:
    cursor: int
    minutes: int = 0
    start: int = 0


def placements(markers, rect, x_at):
    """Preserve every cumulative group with a leader back to the exact start."""
    count = len(markers)
    if not count:
        return
    rows = 2 if rect.width() < 30 * count and rect.height() >= 48 else 1
    step = max(1, min(52, rect.height() // rows, rect.width() // ((count + rows - 1) // rows)))
    for i in range(rows):
        subset = markers[i::rows]
        target = [x_at(m.frame) - rect.x() for m in subset]
        for x, marker in zip(_spread(target, step, rect.width()), subset, strict=True):
            left = rect.left() + x - step // 2
            y = rect.top() + i * step + (rect.height() - step * rows) // 2
            yield QRect(left, y, max(1, step - 2), max(1, step - 2)), marker


def ruler(p, rect, start, end):
    duration = end - start
    if not duration:
        return
    target = max(2, rect.width() // 85)
    interval = next(
        (
            v
            for v in (10, 15, 20, 30, 60, 120, 180, 300, 600, 900, 1800)
            if duration / FPS <= target * v
        ),
        3600,
    )
    stride = round(interval * FPS)
    marks = [start, *range((start // stride + 1) * stride, end, stride), end]
    for f in marks:
        pos = round(rect.width() * (f - start) / duration)
        if f not in (start, end) and min(pos, rect.width() - pos) < 70:
            continue
        x = rect.x() + min(max(0, pos - 34), rect.width() - 68)
        bounds = QRect(x, rect.y(), 68, rect.height())
        align = Qt.AlignLeft if f == start else Qt.AlignRight if f == end else Qt.AlignCenter
        line(p, bounds, stamp(f / FPS), 12, MUTED, False, align)


class MatchAxis(QSlider):
    """Seek the two lanes together. The overview keeps the same scale while zoomed."""

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.match = None
        self.start = 0
        self.minutes = 0
        self.hits = []
        self.drag = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(144)
        self.setSingleStep(round(FPS))
        self.setPageStep(round(30 * FPS))
        self.setAccessibleName(
            "Shared replay time. Arrow keys move one second, Page Up and Page Down move 30 seconds."
        )
        self.valueChanged.connect(self.follow)

    def bind(self, match, art, pos):
        self.match, self.art = match, art
        self.hits.clear()
        self.setRange(0, match.end)
        self.minutes = pos.minutes
        self.start = max(0, min(self.maximum() - self.span, pos.start))
        self.setValue(pos.cursor)
        self.follow()
        self.update()

    @property
    def span(self):
        return (
            min(self.maximum(), round(self.minutes * 60 * FPS)) if self.minutes else self.maximum()
        )

    def position(self):
        return Position(self.value(), self.minutes, self.start)

    def zoom(self, minutes):
        self.minutes = minutes
        self.center(self.value())

    def center(self, frame):
        self.start = min(self.maximum() - self.span, max(0, frame - self.span // 2))
        self.update()

    def pan(self, direction):
        frame = self.start + self.span // 2 + direction * self.span // 2
        self.center(frame)
        self.setValue(max(self.start, min(self.start + self.span, self.value())))

    def follow(self):
        if not self.start <= self.value() <= self.start + self.span:
            self.center(self.value())
        self.update()

    def tracks(self):
        h = self.height()
        names = max(52, min(95, self.width() // 8))
        overview = min(45, max(22, h // 6))
        body = QRect(names, 3, max(1, self.width() - names - 12), h - overview - 47)
        whole = QRect(names, body.bottom() + 24, body.width(), overview)
        return body, whole

    def seek(self, pos):
        body, _ = self.tracks()
        fraction = min(1, max(0, (pos.x() - body.left()) / max(1, body.width() - 1)))
        if self.drag == "whole":
            frame = round(fraction * self.maximum())
            self.center(frame)
        else:
            frame = self.start + round(fraction * self.span)
        self.setValue(frame)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.match:
            self.drag = "whole" if e.position().y() >= self.tracks()[1].y() else "lane"
            self.seek(e.position())
            e.accept()

    def mouseMoveEvent(self, e):
        if not self.match:
            return
        if self.drag:
            self.seek(e.position())
        else:
            hit = next(
                (tip for rect, tip in self.hits if rect.contains(e.position().toPoint())), ""
            )
            self.setToolTip(
                hit
                or "Drag either lane to compare both players. Drag the overview to seek across the entire game."
            )

    def mouseReleaseEvent(self, e):
        if self.drag:
            self.seek(e.position())
            self.drag = None

    def paintEvent(self, e):
        if not self.match:
            return
        self.hits.clear()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            body, whole = self.tracks()
            for rect, start, end, overview in (
                (body, self.start, self.start + self.span, False),
                (whole, 0, self.maximum(), True),
            ):
                duration = max(1, end - start)

                def x_at(f, r=rect, first=start, span=duration):
                    return r.x() + round((r.width() - 1) * (f - first) / span)

                p.fillRect(rect, QColor("#0c1725"))
                for i, rec in enumerate(self.match.pair):
                    lane = QRect(
                        rect.left(),
                        rect.top() + i * rect.height() // 2,
                        rect.width(),
                        rect.height() // 2 - 1,
                    )
                    self.draw_lane(p, lane, i, rec.card, start, end, x_at, overview)
                if overview:
                    line(
                        p,
                        QRect(0, rect.y(), rect.x(), rect.height()),
                        "Full game",
                        12,
                        INK,
                        True,
                        Qt.AlignCenter,
                    )
                    if self.minutes:
                        a, b = x_at(self.start), x_at(self.start + self.span)
                        p.setPen(QPen(QColor(ACCENT), 1))
                        p.setBrush(QColor(102, 227, 201, 32))
                        p.drawRect(a, rect.y(), max(1, b - a), rect.height() - 1)
                ruler(p, QRect(rect.x(), rect.bottom() + 1, rect.width(), 20), start, end)
                cursor = x_at(self.value())
                p.setPen(QPen(QColor(ACCENT), 2))
                p.drawLine(cursor, rect.y(), cursor, rect.bottom())
                p.setBrush(QColor(ACCENT))
                p.setPen(Qt.NoPen)
                for y in (rect.top(), rect.bottom()):
                    p.drawEllipse(cursor - 3, y - 3, 7, 7)

    def draw_lane(self, p, lane, i, c, start, end, x_at, overview):
        track = self.match.timelines[i]
        color = COLORS[c.race][2]
        edge = lane.bottom() if not overview or i == 0 else lane.top()
        sign = -1 if not overview or i == 0 else 1
        limit = benchmark(c, replay=True).frame
        if not overview:
            name = QRect(0, lane.y(), lane.x(), lane.height())
            p.fillRect(name, QColor(DARK[c.race]))
            p.fillRect(lane, QColor(DARK[c.race]).darker(125))
            line(
                p,
                name.adjusted(3, 0, -3, 0),
                c.player,
                15 if name.width() > 70 else 12,
                color,
                True,
                Qt.AlignCenter,
            )
            self.hits.append((name, f"{c.player} · {c.race} · Player {c.pid}"))
        if limit >= start:
            p.setPen(QPen(QColor(color), 1.6))
            y = edge + sign * (3 if overview else 14)
            p.drawLine(lane.x(), y, x_at(min(limit, end)), y)
            for m in track.buildings:
                if start <= m.frame <= min(end, limit):
                    x = x_at(m.frame)
                    p.drawLine(x, y, x, y + sign * (min(11, lane.height() - 4) if overview else 5))
            if limit <= end:
                x = x_at(limit)
                p.drawLine(x, edge, x, edge + sign * min(23, lane.height() - 1))
                self.hits.append(
                    (QRect(x - 4, lane.y(), 9, lane.height()), benchmark(c, replay=True).caption)
                )
        if not overview:
            markers = track.markers(start, end, width=lane.width(), spacing=52)
            icons = lane.adjusted(0, 2, 0, -23 if lane.height() > 63 else -15)
            for bounds, m in placements(markers, icons, x_at):
                x = x_at(m.frame)
                p.setPen(QPen(QColor(color).darker(135), 1))
                p.drawLine(bounds.center().x(), bounds.bottom(), x, edge - 11)
                p.drawLine(x, edge - 11, x, edge - 7)
                paint_icon(p, self.art[c.race], bounds, m.kind, m.total if m.total > 1 else None)
                details = [f"{c.player}   ·   {m.kind}   ·   {m.total} total"]
                details.extend(
                    f"Started {precise(s.frame / FPS)}   →   Ready {precise(s.ready / FPS)}"
                    for s in m.starts
                )
                self.hits.append((bounds, "\n".join(details)))
        p.setPen(QPen(QColor(RED), 1.7))
        for frame in track.losses:
            if start <= frame <= end:
                x = x_at(frame)
                p.drawLine(
                    x, edge, x, edge + sign * min(lane.height() - 2, 8 if not overview else 9)
                )


class LivePanel(QWidget):
    """Army losses fade after ten seconds. Destroyed facilities wait for replacement."""

    def __init__(self):
        super().__init__()
        self.side = None
        self.setMouseTracking(True)
        self.hits = []
        self.setMinimumSize(0, 128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def bind(self, side, track, art):
        self.side, self.track, self.art = side, track, art
        self.seek(0)

    def seek(self, frame):
        if self.side:
            self.frame = frame
            self.snapshot = self.track.at(frame)
            self.update()

    def mouseMoveEvent(self, e):
        point = e.position().toPoint()
        self.setToolTip(next((text for rect, text in self.hits if rect.contains(point)), ""))

    def paintEvent(self, e):
        if not self.side:
            return
        self.hits.clear()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(QColor("#101a28"))
            p.setPen(QColor("#293d51"))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)
            r = self.rect().adjusted(12, 5, -12, -6)
            h = r.height() // 2
            top = QRect(r.x(), r.y(), r.width(), min(28, h // 3))
            line(
                p, top.adjusted(0, 0, -94, 0), self.side.player, 16, COLORS[self.side.race][2], True
            )
            line(p, top, "Units alive", 14, INK, True, Qt.AlignRight)
            p.setPen(QColor("#293d51"))
            p.drawLine(r.left(), r.y() + h, r.right(), r.y() + h)
            second = top.translated(0, h + 2)
            line(p, second.adjusted(0, 0, -47, 0), "Production facilities", 14, MUTED, True)
            line(p, second, "Ready", 13, MUTED, True, Qt.AlignRight)
            for i, (rect, entries) in enumerate(
                ((top, self.snapshot.units), (second, self.snapshot.facilities))
            ):
                bounds = QRect(r.x(), rect.bottom() + 2, r.width(), h - rect.height() - 4)
                self.paint_row(p, bounds, entries, i == 0)

    def paint_row(self, p, r, entries, units):
        if not entries:
            line(p, r, "None", 13, MUTED, False, Qt.AlignCenter)
            return
        n = len(entries)
        rows = 2 if n * 39 > r.width() and r.height() >= 58 else 1
        columns = (n + rows - 1) // rows
        width = r.width() // columns
        height = r.height() // rows
        size = max(1, min(79 if units else 70, width - 3, height - 1))
        for index, entry in enumerate(entries):
            column = index % columns
            x = r.x() + column * width
            y = r.y() + index // columns * height
            cell = QRect(x, y, width, height)
            if column:
                p.setPen(QColor("#263749"))
                p.drawLine(x, y + 5, x, y + height - 5)
            icon = QRect(0, 0, size, size)
            icon.moveCenter(cell.center())
            paint_icon(p, self.art, icon, entry.kind, entry.count, entry.lost)
            tip = f"{entry.kind}  ·  {entry.count} {'alive' if units else 'ready'}"
            if entry.lost:
                reason = (
                    "lost to the opponent in the last 10 seconds"
                    if units
                    else "awaiting replacement"
                )
                tip += f"\n{entry.lost} {reason}"
            self.hits.append((cell, tip))


class Comparison(QWidget):
    opening = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.match = None
        self.cards = [OpeningButton(), OpeningButton()]
        self.live = [LivePanel(), LivePanel()]
        for control in self.cards:
            control.clicked.connect(
                lambda checked=False, b=control: self.opening.emit(b.recording.card.id)
            )
        self.axis = MatchAxis()
        self.axis.valueChanged.connect(self.seek)
        self.cursor = label("", "clock")
        self.cursor.setStyleSheet("color:#84f1de;")
        self.total = OpeningTitle("hint")
        self.legend = label("┃  Opening", "hint")
        self.red = label("●   Unit losses  ·  10s", "hint")
        self.red.setStyleSheet("color:#ff9799;")
        self.legend.setToolTip(
            "Race-colored ticks stop at each player's opening benchmark. Red ticks show deaths. Red unit counts cover the previous ten seconds."
        )
        self.title = label("Production", "head")
        self.backward = button("‹", lambda: self.pan(-1), tip="Pan earlier")
        self.forward = button("›", lambda: self.pan(1), tip="Pan later")
        self.zoom = QButtonGroup(self)
        for minutes in (2, 4, 0):
            control = button(f"{minutes} min" if minutes else "Full game")
            control.setCheckable(True)
            self.zoom.addButton(control, minutes)
        self.zoom.idClicked.connect(self.set_zoom)
        self.zoom.button(0).setChecked(True)
        for control in (self.backward, self.forward, *self.zoom.buttons()):
            control.setStyleSheet("padding:4px 8px;")
        self.timeline, inside = card(8, 3)
        header = row(
            self.title,
            self.cursor,
            self.total,
            self.legend,
            self.red,
            self.backward,
            self.forward,
            *self.zoom.buttons(),
            gap=8,
        )
        header.setStretch(2, 1)
        inside.addLayout(header)
        inside.addWidget(self.axis, 1)
        self.layout_ = box(self, gap=10)
        self.layout_.addLayout(row(*self.cards), 21)
        self.layout_.addWidget(self.timeline, 48)
        self.layout_.addLayout(row(*self.live), 31)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.legend.setVisible(self.width() >= 855)
        self.red.setVisible(self.width() >= 760)
        self.title.setVisible(self.width() >= 565)
        self.total.setVisible(self.width() >= 480)
        self.layout_.setSpacing(6 if self.height() < 570 else 10)

    def pan(self, direction):
        self.axis.pan(direction)
        self.navigation()

    def set_zoom(self, minutes):
        self.axis.zoom(minutes)
        self.zoom.button(minutes).setChecked(True)
        self.navigation()

    def navigation(self):
        for control in self.forward, self.backward:
            control.setVisible(bool(self.axis.minutes))
        self.forward.setEnabled(self.axis.start + self.axis.span < self.axis.maximum())
        self.backward.setEnabled(self.axis.start > 0)

    def load(self, match, art, position=None):
        self.match = match
        for i, rec in enumerate(match.pair):
            c = rec.card
            self.cards[i].load(rec, art[c.race])
            self.live[i].bind(c, match.timelines[i], art[c.race])
        if position is None:
            position = Position(
                min(match.end, max(benchmark(r, replay=True).frame for r in match.pair))
            )
        self.zoom.button(position.minutes).setChecked(True)
        self.axis.bind(match, art, position)
        self.total.setText("/  " + stamp(match.end / FPS))
        self.seek(self.axis.value())

    def seek(self, frame):
        if not self.match:
            return
        for panel in self.live:
            panel.seek(frame)
        value = precise(frame / FPS)
        self.cursor.setText(value if "." in value else value + ".00")
        self.navigation()
