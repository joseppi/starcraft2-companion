"""Producer rows for the desktop playhead. The in-game roster is a separate widget."""

from bisect import bisect_right
from collections import Counter

from PySide6.QtCore import QEasingCurve, QRect, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QFrame

from ..model import precise
from .cards import loss_tint
from .counts import OTHER_MODE, producers_for
from .spec import CC, LOOPS


def monochrome(image):
    """Qt's grayscale format discards alpha. Restore it from the source sprite."""
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8).convertToFormat(
        QImage.Format.Format_ARGB32_Premultiplied
    )
    with QPainter(gray) as painter:
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, image)
    return gray


def state_at(row, frame):
    if row.lost is not None and frame >= row.lost:
        return "Destroyed" if row.ready is not None else "Canceled"
    if frame < row.start:
        return "Planned"
    if row.ready is None or frame < row.ready:
        return "Under construction"
    if next((up for when, up in reversed(row.flights) if when <= frame), False):
        return "Flying"
    return "Complete"


class ProductionHistory(QAbstractScrollArea):
    inspected = Signal(object)
    picked = Signal(float)
    bases_changed = Signal(bool)
    width_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Production history")
        self.setAccessibleDescription(
            "Expand bases to see individual workers. Click an icon to jump."
        )
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setMinimumSize(178, 78)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport().setObjectName("producerRows")
        self.viewport().setStyleSheet("#producerRows {background: #101a28;}")
        self.expanded = False
        self.rows = []
        self.bases = 0
        self.hits = []
        self.hot = None
        self.highlight_from = None
        self.flash = QVariantAnimation(self)
        self.flash.setDuration(540)
        self.flash.setStartValue(1.0)
        self.flash.setEndValue(0.0)
        self.flash.setEasingCurve(QEasingCurve.Type.InQuad)
        self.flash.valueChanged.connect(self.viewport().update)
        self.flash.finished.connect(self.fade)
        self.frame = None
        self.horizontalScrollBar().setAccessibleName("Scroll completed units")
        self.verticalScrollBar().setAccessibleName("Scroll production buildings")

    def load(self, build, pack, rows=None):
        self.fade()
        self.clear_hover()
        self.pack = pack
        self.cutoff = build.cutoff * LOOPS
        self.gray = {}
        self.tinted = {}
        self.losses = {}
        self.frame = None
        self.hits.clear()
        if rows is None:
            rows = producers_for(build)
        self.rows = sorted(
            (r for r in rows if r.start < build.cutoff * LOOPS), key=lambda r: r.kind != CC
        )
        self.bases = sum(r.kind == CC for r in self.rows)
        self.numbers = []
        self.events = []
        self.counts = [0] * len(self.rows)
        self.capacity = [
            bisect_right(r.births, build.cutoff * LOOPS, key=lambda x: x[0]) for r in self.rows
        ]
        self.total = Counter(r.kind for r in self.rows)
        serial = Counter()
        cues = build.visible
        for row in self.rows:
            serial[row.kind] += 1
            self.numbers.append(serial[row.kind])
            # A starting CC has no build cue. Match rounded sheet times only
            # within the same structure and never bind to a different instance.
            matches = [
                c for c in cues if c.structure == row.kind and abs(c.at - row.start / LOOPS) <= 2
            ]
            cue = (
                min(matches, key=lambda c: abs(c.at - row.start / LOOPS), default=None)
                if row.start
                else None
            )
            self.events.append(cue)
            if cue is not None:
                cues = [c for c in cues if c is not cue]
        self.horizontalScrollBar().setValue(0)
        self.verticalScrollBar().setValue(0)
        self.reflow()

    def highlight(self, t, losses):
        frame = round(t * LOOPS, 6)
        self.losses = losses
        previous = self.frame
        self.frame = frame
        counts = [bisect_right(r.births, frame, key=lambda item: item[0]) for r in self.rows]
        if previous is not None and frame < previous:
            self.fade()
        if counts != self.counts:
            scroll = self.horizontalScrollBar()
            following = scroll.value() == scroll.maximum()
            if previous is not None and frame > previous:
                self.flash.stop()
                self.highlight_from = max(previous, frame - 3 * LOOPS)
                self.flash.start()
            self.counts = counts
            self.reflow()
            if following and previous is not None:
                scroll.setValue(scroll.maximum())
        self.viewport().update()

    def fade(self):
        self.flash.stop()
        self.highlight_from = None
        self.viewport().update()

    def reflow(self):
        if not self.rows:
            return
        w, h = self.viewport().width(), self.viewport().height()
        self.columns = max(1, min(self.bases, (w - 22) // 115))
        self.base_lines = (self.bases + self.columns - 1) // self.columns
        if self.expanded:
            self.base_lines = self.bases
        lines = self.base_lines + len(self.rows) - self.bases
        # Base the row height on the unscrolled viewport so horizontal
        # overflow cannot repeatedly show and hide its own scrollbar.
        self.line = min(202, max(48, self.maximumViewportSize().height() // max(1, lines)))
        self.leading = min(w // 2, max(82, round(self.line * 1.35)))
        capacity = max(self.capacity[0 if self.expanded else self.bases :], default=0)
        desired = min(106, max(30, round(self.line * 0.64)))
        self.slot = min(desired, max(30, (w - self.leading - 8) // max(1, capacity)))
        self.top = self.base_lines * self.line
        xbar, ybar = self.horizontalScrollBar(), self.verticalScrollBar()
        content = max(self.counts[0 if self.expanded else self.bases :], default=0)
        xbar.setPageStep(max(1, w - self.leading))
        xbar.setSingleStep(self.slot)
        xbar.setRange(0, max(0, content * self.slot + 8 - xbar.pageStep()))
        ybar.setPageStep(h)
        ybar.setSingleStep(self.line)
        ybar.setRange(0, max(0, lines * self.line - h))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()
        if event.size().width() != event.oldSize().width():
            self.width_changed.emit()

    def scrollContentsBy(self, dx, dy):
        self.clear_hover()
        self.viewport().update()

    def toggle_bases(self):
        self.clear_hover()
        self.expanded = not self.expanded
        self.bases_changed.emit(self.expanded)
        self.reflow()
        self.verticalScrollBar().setValue(0)
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.bases:
            self.toggle_bases()
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta()
        if self.horizontalScrollBar().maximum() and (
            delta.x()
            or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            or not self.verticalScrollBar().maximum()
        ):
            bar = self.horizontalScrollBar()
            bar.setValue(bar.value() - round((delta.x() or delta.y()) / 120 * self.slot * 2))
            event.accept()
        else:
            super().wheelEvent(event)

    def clear_hover(self):
        if self.hot is not None:
            self.hot = None
            self.inspected.emit(None)
            self.viewport().unsetCursor()
            self.viewport().setToolTip("")
            self.viewport().update()

    def leaveEvent(self, event):
        self.clear_hover()
        super().leaveEvent(event)

    def hit(self, point):
        return next((h for h in reversed(self.hits) if h[0].contains(point)), None)

    def mouseMoveEvent(self, event):
        item = self.hit(event.position().toPoint())
        if item is None:
            self.clear_hover()
            return
        box, i, _, tip = item
        if self.hot != box:
            self.hot = box
            self.viewport().setToolTip(tip)
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            self.inspected.emit(self.events[i] if i >= 0 else None)
            self.viewport().update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and (
            item := self.hit(event.position().toPoint())
        ):
            if item[2] is None:
                self.toggle_bases()
            else:
                self.picked.emit(item[2])
            event.accept()
            return
        super().mousePressEvent(event)

    def icon(self, p, area, name, state="Complete"):
        image = self.pack.images.get(name)
        if image is None:
            return
        if state in ("Planned", "Destroyed", "Canceled"):
            if name not in self.gray:
                self.gray[name] = monochrome(image)
            image = self.gray[name]
        elif state == "Lost":
            if name not in self.tinted:
                self.tinted[name] = loss_tint(image)
            image = self.tinted[name]
        r = QRect(
            image.rect().topLeft(),
            image.size().scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio),
        )
        r.moveCenter(area.center())
        p.setOpacity(0.45 if state == "Under construction" else 0.55 if state == "Planned" else 1)
        p.drawImage(r, image)
        p.setOpacity(1)
        if state in ("Destroyed", "Canceled"):
            p.setPen(QPen(QColor("#fd8076"), 2))
            p.drawLine(r.bottomLeft(), r.topRight())

    def text(self, p, box, text, size, color="#dfebfa"):
        f = p.font()
        f.setPixelSize(size)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def building(self, p, i, box):
        row = self.rows[i]
        state = state_at(row, self.frame)
        name = f"{row.kind} #{self.numbers[i]}"
        side = min(box.height() - 8, round(box.width() * 0.75))
        x = box.left() + max(2, (box.width() - round(side * 1.25)) // 2)
        r = QRect(x, box.center().y() - side // 2, side, side)
        self.icon(p, r, row.kind, state)
        at = row.start / LOOPS
        tip = f"{name} · {state} · {precise(at)}"
        if row.start and self.events[i] is None:
            tip += "\nRecorded start outside the enabled build order"
        changes = next((a for a in reversed(row.attachments) if a[0] <= self.frame), None)
        if changes is None and row.attachments and row.attachments[0][0] < self.cutoff:
            changes = row.attachments[0]
        if changes and changes[1]:
            start, module, done = changes
            attached = (
                "Planned"
                if self.frame < start
                else "Complete"
                if done is not None and done <= self.frame
                else "Under construction"
            )
            size = max(18, round(side * 0.49))
            mod = QRect(min(box.right() - size, r.right() - size // 3), r.top(), size, size)
            self.icon(p, mod, module, attached)
            tip += f"\n{module} · {attached} · {precise(start / LOOPS)}"
        if self.total[row.kind] > 1 or state == "Flying":
            size = min(16, max(10, side // 5))
            badge = QRect(box.right() - size * 2 - 3, r.bottom() - size - 4, size * 2 + 2, size + 5)
            p.setPen(QPen(QColor("#527685"), 1))
            p.setBrush(QColor("#0c1e30"))
            p.drawRoundedRect(badge, 4, 4)
            self.text(p, badge, "↑" if state == "Flying" else f"#{self.numbers[i]}", size)
        self.hits.append((box, i, at, tip))

    def paintEvent(self, event):
        self.hits = []
        if not self.rows or self.frame is None:
            return
        with QPainter(self.viewport()) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            w, h = self.viewport().width(), self.viewport().height()
            yoff = self.verticalScrollBar().value()
            xoff = self.horizontalScrollBar().value()
            line = self.line
            divider = QColor("#253b52")
            for i, row in enumerate(self.rows):
                base = i < self.bases
                grouped = base and not self.expanded
                if grouped:
                    y = i // self.columns * line - yoff
                elif base:
                    y = i * line - yoff
                else:
                    y = self.top + (i - self.bases) * line - yoff
                if y + line <= 0 or y >= h:
                    continue
                p.fillRect(0, y + line - 1, w, 1, divider)
                if base and (not grouped or i % self.columns == 0):
                    arrow = QRect(0, y, 22, line)
                    self.text(p, arrow, "⌄" if self.expanded else "›", 20, "#6ae3ce")
                    self.hits.append(
                        (
                            arrow,
                            -1,
                            None,
                            "Collapse workers" if self.expanded else "Show workers by base",
                        )
                    )
                if grouped:
                    width = (w - 22) // self.columns
                    x = 22 + (i % self.columns) * width
                    if i % self.columns:
                        p.fillRect(x, y + 5, 1, line - 10, divider)
                    lead = min(round(width * 0.54), self.leading)
                    block = QRect(x, y, lead, line - 1)
                    self.building(p, i, block)
                    number = str(self.counts[i]) if row.complete_history else "?"
                    if self.frame >= row.start:
                        space = width - lead
                        digit = min(19, max(10, space // 6), line // 3)
                        side = min(space - digit * 3, round(line * 0.54))
                        self.icon(p, QRect(x + lead, y + (line - side) // 2, side, side), "SCV")
                        self.text(
                            p, QRect(x + lead + side, y, digit * 3, line), "×" + number, digit
                        )
                    self.hits.append(
                        (
                            QRect(x + lead, y, width - lead, line),
                            -1,
                            None,
                            "Show individual SCV completions",
                        )
                    )
                    continue
                x = 22 if base else 0
                self.building(p, i, QRect(x, y, self.leading - x, line - 1))
                p.fillRect(self.leading, y, 1, line, divider)
                p.save()
                p.setClipRect(self.leading + 1, y, w - self.leading - 1, line)
                # Shorter histories stay in view when following a long Reactor row.
                offset = min(xoff, max(0, self.counts[i] * self.slot + 8 - (w - self.leading)))
                for j in range(offset // self.slot, self.counts[i]):
                    x = self.leading + 5 + j * self.slot - offset
                    if x >= w:
                        break
                    when, unit = row.births[j]
                    death = row.deaths.get(j)
                    lost = death is not None and death <= self.frame
                    # The history icon shows the trained form even if the
                    # exact unit died in its other mode.
                    since = self.losses.get(unit, self.losses.get(OTHER_MODE.get(unit)))
                    red = lost and since is not None and death > since
                    area = QRect(x, y + (line - self.slot) // 2, self.slot - 2, self.slot - 2)
                    if red:
                        p.setPen(QPen(QColor("#fd8076"), 1.5))
                        p.setBrush(QColor("#431d2b"))
                        p.drawRoundedRect(area, 6, 6)
                    elif self.highlight_from is not None and when > self.highlight_from:
                        p.setOpacity(self.flash.currentValue())
                        p.setPen(QPen(QColor("#68ead0"), 1.5))
                        p.setBrush(QColor("#16413f"))
                        p.drawRoundedRect(area, 6, 6)
                        p.setOpacity(1)
                    self.icon(p, area.adjusted(2, 2, -2, -2), unit, "Lost" if red else "Complete")
                    tip = f"{unit} · {precise(when / LOOPS)} · {row.kind} #{self.numbers[i]}"
                    if lost:
                        tip += f"\nLost at {precise(death / LOOPS)}"
                    self.hits.append(
                        (
                            area.intersected(QRect(self.leading + 1, y, w, line)),
                            -1,
                            when / LOOPS,
                            tip,
                        )
                    )
                if not row.complete_history and not self.counts[i] and self.frame >= row.start:
                    self.text(
                        p,
                        QRect(self.leading + 3, y, w - self.leading - 6, line),
                        "Source unavailable",
                        11,
                        "#97acc3",
                    )
                p.restore()
            if self.hot:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor("#69e3cb"), 1.5))
                p.drawRoundedRect(self.hot.adjusted(2, 2, -2, -2), 6, 6)
