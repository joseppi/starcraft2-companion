"""Completions for one opening, independent of surviving army and practice selection."""

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QSizePolicy

from ..model import Producer
from ..planning.history import state_at
from ..planning.producer_records import PRODUCTION
from ..planning.recordings import RECORDINGS
from ..planning.reference import GAME5_HASH
from ..planning.spec import CC, HORIZON, LOOPS
from ..replay_timeline import DRONE_BUILDS
from ..widgets import art_scale
from .opening_axis import clock, paint_icon, time_text
from .openings import label_for

WORKERS = {"Terran": "SCV", "Zerg": "Drone", "Protoss": "Probe"}
DRONE_STRUCTURES = {label_for(raw) for raw in DRONE_BUILDS}
RULE = QColor("#26394f")
MUTED = "#a9bed5"


@dataclass
class Row:
    kind: str
    title: str
    events: list[tuple[int, str]]
    producer: Producer | None = None


def _sources(recording, timeline):
    """Only trust a creator tag or the mapping of this exact historical player."""
    card = recording.card
    if timeline and timeline.producers and all(p.complete_history for p in timeline.producers):
        return timeline.producers, card.end, "Replay assignments"
    key = card.origin, card.pid
    if key in PRODUCTION:
        limit = round(HORIZON * LOOPS) if key == (GAME5_HASH, 1) else RECORDINGS.get(key, (0,))[0]
        if limit:
            return (
                [Producer.model_validate(r) for r in PRODUCTION[key]],
                limit,
                "Reviewed assignments",
            )
    return (), 0, ""


def production_rows(recording, timeline):
    """Keep simultaneous products distinct, including any beyond reviewed coverage."""
    producers, through, evidence = _sources(recording, timeline)
    worker = WORKERS[recording.card.race]
    births = defaultdict(list)
    starters = 0
    if timeline and timeline.workers:
        starters = bisect_right(timeline.workers, 0)
        births[worker] = [
            (t, worker) for t in timeline.workers[starters:] if t <= recording.card.end
        ]
    for step in recording.steps:
        if step.action in {"Unit", "Overlord"}:
            when = step.ready or step.frame
            if when <= recording.card.end:
                births[step.name].extend([(when, step.name)] * step.count)
    rows = []
    linked = Counter()
    totals = Counter(p.kind for p in producers)
    serial = Counter()
    for p in sorted(producers, key=lambda p: (p.kind != CC, p.start)):
        if p.start > recording.card.end:
            continue
        serial[p.kind] += 1
        title = "Base" if p.kind == CC else p.kind
        if totals[p.kind] > 1 or p.kind == CC:
            title += f" #{serial[p.kind]}"
        events = [(t, name) for t, name in p.births if t <= min(through, recording.card.end)]
        rows.append(Row(p.kind, title, events, p))
        linked.update(events)
    # A reviewed assignment can stop before the 7:30 display ends. Never drop
    # the remaining births or attach them to a guessed production building.
    for name in sorted(births, key=lambda n: {"Queen": 0, "Zergling": 1, "Overlord": 2}.get(n, 3)):
        extra = []
        for event in sorted(births[name]):
            if linked[event]:
                linked[event] -= 1
            else:
                extra.append(event)
        if not producers or extra:
            rows.append(Row(name, name, extra))
    if not producers:
        rows.sort(key=lambda r: r.kind != worker)
    return rows, starters, through, evidence


def _text(p, rect, text, color=MUTED, align=Qt.AlignmentFlag.AlignLeft):
    p.setPen(QColor(color))
    visible = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, rect.width()))
    p.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, visible)


def _square(area, side):
    rect = QRect(0, 0, side, side)
    rect.moveCenter(area.center())
    return rect


class ScrollCanvas(QAbstractScrollArea):
    def __init__(self):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.viewport().setStyleSheet("background:#101a28;")
        self.hits = []
        self.hot = None

    def hit(self, point):
        return next((h for h in self.hits if h[0].contains(point)), None)

    def mouseMoveEvent(self, event):
        item = self.hit(event.position().toPoint())
        self.hot = item[0] if item else None
        self.viewport().setToolTip(item[1] if item else "")
        self.viewport().setCursor(
            Qt.CursorShape.PointingHandCursor
            if item and len(item) > 2
            else Qt.CursorShape.ArrowCursor
        )
        self.viewport().update()

    def leaveEvent(self, event):
        self.hot = None
        self.viewport().update()
        super().leaveEvent(event)

    def scrollContentsBy(self, dx, dy):
        self.hot = None
        self.viewport().update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def wheelEvent(self, event):
        xbar = self.horizontalScrollBar()
        delta = event.angleDelta()
        if xbar.maximum() and (
            delta.x()
            or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            or not self.verticalScrollBar().maximum()
        ):
            xbar.setValue(xbar.value() - round((delta.x() or delta.y()) / 120 * 60))
            event.accept()
        else:
            super().wheelEvent(event)


class Roster(ScrollCanvas):
    """Small live strip; when the replay is absent the caller labels it Produced."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(44, 38)
        self.units = ()
        self.horizontalScrollBar().setAccessibleName("Scroll units")

    def show_units(self, art, units):
        if self.units == units and getattr(self, "art", None) is art:
            return
        self.art, self.units = art, units
        for name, _, _ in units:
            art.prepare(name)
        self.setAccessibleDescription(", ".join(f"{n} {name}" for name, n, _ in units))
        self.reflow()
        self.viewport().update()

    def reflow(self):
        w = self.viewport().width()
        self.slot = max(31, w // max(1, len(self.units)))
        bar = self.horizontalScrollBar()
        bar.setPageStep(w)
        bar.setRange(0, max(0, self.slot * len(self.units) - w))

    def paintEvent(self, event):
        self.hits.clear()
        with QPainter(self.viewport()) as p:
            if not self.units:
                _text(p, self.viewport().rect(), "None yet", align=Qt.AlignmentFlag.AlignCenter)
            for i, (name, count, lost) in enumerate(self.units):
                x = i * self.slot - self.horizontalScrollBar().value()
                area = QRect(x, 0, self.slot, self.viewport().height())
                p.fillRect(x, 6, 1, max(0, area.height() - 12), RULE)
                rect = _square(area, min(area.width() - 3, area.height() - 2))
                paint_icon(p, self.art, rect, name, count, lost)
                tip = f"{name}  ·  {count}"
                if lost:
                    tip += f"\n{lost} lost to the opponent in the past 10 seconds"
                self.hits.append((area, tip))


class OpeningHistory(ScrollCanvas):
    picked = Signal(int)
    bases_changed = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Production history")
        self.setAccessibleDescription("Click a completion to jump to it. Space expands bases.")
        self.setMinimumSize(125, 68)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.horizontalScrollBar().setAccessibleName("Scroll unit completions")
        self.verticalScrollBar().setAccessibleName("Scroll production rows")
        self.rows = []
        self.counts = []
        self.bases = 0
        self.expanded = False
        self.frame = 0

    def load(self, recording, art, timeline):
        self.art = art
        self.worker = WORKERS[recording.card.race]
        self.drone_builds = [
            s.frame
            for s in recording.steps
            if self.worker == "Drone"
            and s.action == "Build"
            and s.ready
            and s.name in DRONE_STRUCTURES
            for _ in range(s.count)
        ]
        self.source, self.starters, self.through, self.evidence = production_rows(
            recording, timeline
        )
        for row in self.source:
            art.prepare(row.kind)
            for _, name in row.events:
                art.prepare(name)
        self.rows = []
        self.hits.clear()
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)

    def seek(self, frame, units):
        self.hot = None
        self.frame = frame
        self.alive = next((n for name, n, _ in units if name == self.worker), 0)
        self.rows = [
            row
            for row in self.source
            if (row.producer and row.producer.start <= frame)
            or (not row.producer and (not self.evidence or row.events[0][0] <= frame))
        ]
        self.bases = sum(r.kind == CC for r in self.rows)
        self.counts = [bisect_right(r.events, frame, key=lambda e: e[0]) for r in self.rows]
        bar = self.horizontalScrollBar()
        follow = bar.value() == bar.maximum()
        self.reflow()
        if follow:
            bar.setValue(bar.maximum())
        self.viewport().update()

    def explanation(self):
        if self.evidence:
            if self.frame > self.through:
                return f"By building through {clock(self.through)}  ·  Later units grouped by type"
            return f"By building   ·   {self.evidence}"
        return "Grouped by unit type   ·   Producer IDs unavailable"

    def reflow(self):
        if not self.rows:
            self.verticalScrollBar().setRange(0, 0)
            self.horizontalScrollBar().setRange(0, 0)
            return
        w, h = self.viewport().width(), self.viewport().height()
        scale = self.scale = max(1, min(art_scale(self), w / 980))
        self.columns = 1 if self.expanded else max(1, min(self.bases, w // round(210 * scale)))
        self.base_lines = (self.bases + self.columns - 1) // self.columns
        lines = self.base_lines + len(self.rows) - self.bases
        self.line = min(round(82 * scale), max(43, h // lines))
        # Keep the building number visible when the horizontal scrollbar appears.
        label = self.fontMetrics().horizontalAdvance("Barracks #1") + 59
        self.lead = min(round(192 * scale), w // 2, max(label, round(w * 0.30)))
        self.tail = (
            min(140, self.fontMetrics().horizontalAdvance("100 completed") + 12) if w >= 625 else 0
        )
        self.room = max(1, w - self.lead - self.tail - 12)
        self.min_slot = 22 if w < 485 else 26 if w < 625 else 30
        longest = max(
            (
                n
                for row, n in zip(self.rows, self.counts, strict=True)
                if (row.kind != CC or self.expanded) and not self.worker_summary(row)
            ),
            default=0,
        )
        xbar, ybar = self.horizontalScrollBar(), self.verticalScrollBar()
        xbar.setPageStep(self.room)
        xbar.setSingleStep(self.min_slot)
        xbar.setRange(0, max(0, longest * self.min_slot - self.room))
        ybar.setPageStep(h)
        ybar.setSingleStep(self.line)
        ybar.setRange(0, max(0, lines * self.line - h))

    def worker_summary(self, row):
        return not self.evidence and row.kind == self.worker

    def toggle_bases(self):
        self.expanded = not self.expanded
        self.bases_changed.emit(self.expanded)
        self.hot = None
        self.reflow()
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.bases:
            self.toggle_bases()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (
            hit := self.hit(event.position().toPoint())
        ):
            if len(hit) > 2:
                if hit[2] is None:
                    self.toggle_bases()
                else:
                    self.picked.emit(hit[2])
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        self.hits.clear()
        with QPainter(self.viewport()) as p:
            if not self.rows:
                _text(
                    p,
                    self.viewport().rect(),
                    "No recorded production",
                    align=Qt.AlignmentFlag.AlignCenter,
                )
                return
            w, h = self.viewport().width(), self.viewport().height()
            offset = self.verticalScrollBar().value()
            for i, row in enumerate(self.rows):
                base = i < self.bases
                line = i // self.columns if base else self.base_lines + i - self.bases
                y = line * self.line - offset
                if y + self.line <= 0 or y >= h:
                    continue
                p.fillRect(0, y, w, 1, RULE)
                if base and not self.expanded:
                    cell = w // self.columns
                    x = (i % self.columns) * cell
                    self.base(p, QRect(x, y, cell, self.line), row, self.counts[i])
                else:
                    self.sequence(p, QRect(0, y, w, self.line), row, self.counts[i])
            if self.hot:
                p.setPen(QPen(QColor("#69e3cb"), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(self.hot.adjusted(1, 1, -1, -1), 5, 5)

    def building(self, p, area, row):
        rect = _square(area, min(round(60 * self.scale), area.height() - 5, area.width() - 2))
        paint_icon(p, self.art, rect, row.kind)
        if row.producer:
            for start, module, ready in reversed(row.producer.attachments):
                if start <= self.frame:
                    if module:
                        size = rect.width() // 2
                        paint_icon(
                            p,
                            self.art,
                            QRect(rect.right() - size // 2, rect.top(), size, size),
                            module,
                        )
                    if module and ready and self.frame < ready:
                        return f"{module} in progress"
                    break
        return ""

    def base(self, p, area, row, count):
        if area.x():
            p.fillRect(area.x(), area.y() + 4, 1, self.line - 8, RULE)
        _text(p, area.adjusted(9, 0, 0, 0), "›", "#6ae3ce")
        size = round(54 * self.scale)
        self.building(p, QRect(area.x() + 25, area.y(), size, self.line), row)
        x = area.x() + min(round(200 * self.scale), area.width() - size)
        name = area.x() + size + 40
        _text(p, QRect(name, area.y(), x - name, self.line), row.title, "#e5eef7")
        icon = _square(QRect(x, area.y(), size, self.line), min(size - 2, self.line - 4))
        paint_icon(p, self.art, icon, "SCV", count)
        if area.right() - x > size + 87:
            _text(
                p,
                QRect(x + size + 7, area.y(), area.right() - x - size - 10, self.line),
                "SCVs trained",
            )
        tip = f"{row.title}  ·  {count} SCVs trained\nExpand to see each completion"
        self.hits.append((area, tip, None))

    def sequence(self, p, area, row, count):
        y = area.y()
        left = QRect(0, y, self.lead, self.line)
        side = min(self.lead - 12, round(63 * self.scale) if self.tail else 42)
        note = self.building(p, QRect(2, y, side, self.line), row)
        p.fillRect(self.lead, y, 1, self.line, RULE)
        text = f"{count} completed"
        if row.producer:
            producer = row.producer
            state = state_at(producer, self.frame)
            text = f"{count} trained"
            if self.frame <= self.through and state != "Complete":
                text = state
            tip = f"{row.title}  ·  Started {time_text(producer.start)}"
            if producer.ready is not None:
                tip += f"  ·  Ready {time_text(producer.ready)}"
            self.hits.append((left, tip, producer.start))
        else:
            self.hits.append((left, f"{row.kind}  ·  {count} completed"))
        sequence = QRect(self.lead + 8, y, self.room, self.line)
        if self.worker_summary(row):
            summary = f"{self.starters} starting    ·    {count} trained"
            # Only include actual Drone foundations, never infer them from losses.
            summary_tip = summary
            used = bisect_right(self.drone_builds, self.frame)
            if used and used <= self.starters + count - self.alive:
                summary_tip += f"    ·    {used} used for buildings"
                if p.fontMetrics().horizontalAdvance(summary_tip) + 10 <= sequence.width():
                    summary = summary_tip
            _text(p, sequence.adjusted(5, 0, 0, 0), summary)
            self.hits.append((sequence, f"{summary_tip}    ·    {self.alive} alive"))
            text = f"{self.alive} alive"
        elif not count:
            _text(p, sequence.adjusted(5, 0, 0, 0), note or "No units completed")
        else:
            slot = max(
                self.min_slot, min(self.line - 6, round(62 * self.scale), self.room // count)
            )
            offset = min(self.horizontalScrollBar().value(), max(0, count * slot - self.room))
            p.save()
            p.setClipRect(sequence)
            for j in range(offset // slot, count):
                x = sequence.left() + j * slot - offset
                if x > sequence.right():
                    break
                t, kind = row.events[j]
                rect = _square(QRect(x, y, slot, self.line), slot - 2)
                paint_icon(p, self.art, rect, kind)
                tip = f"{kind}  ·  Completed {time_text(t)}"
                if row.producer:
                    tip += f"  ·  {row.title}"
                    death = row.producer.deaths.get(j)
                    if death is not None and death <= self.frame:
                        tip += f"\nLost at {time_text(death)}"
                self.hits.append((rect.intersected(sequence), tip, t))
            p.restore()
        if self.lead > 96:
            side_label = left.adjusted(side + 12, 0, -3, 0)
            if not self.tail:
                caption = f"{count} trained" if row.producer else f"×{count}"
                if self.worker_summary(row):
                    caption = f"{self.alive} alive"
                _text(p, side_label.adjusted(0, self.line // 2, 0, 0), caption)
                side_label.setHeight(self.line // 2)
            _text(p, side_label, row.title, "#e5eef7")
        if self.tail:
            tail = QRect(area.width() - self.tail, y, self.tail - 5, self.line)
            _text(p, tail, text, align=Qt.AlignmentFlag.AlignRight)
