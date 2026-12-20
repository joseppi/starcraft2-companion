"""Desktop timeline labels. Keep names close to their markers, including on narrow grids."""

from bisect import bisect_right

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from .model import precise


class MarkerBar(QWidget):
    picked = Signal(float)

    def __init__(self, canvas):
        super().__init__()
        self.canvas = canvas
        self.title = QLabel("TIMELINE", self)
        self.title.setObjectName("small")
        self.title.setToolTip(
            "Start when the icon’s left edge touches the white line. "
            "Click an icon to jump, drag the grid to scrub, or use Alt+← / → to step."
        )
        self.setAccessibleName("Timeline benchmarks")
        self.phases = []
        self.leaders = []
        self.primary = None
        self.setFixedHeight(24)

    def clear(self):
        for _, control in self.phases:
            control.hide()
            control.deleteLater()
        self.phases = []
        self.primary = None
        self.arrange()

    def load(self, extra=()):
        for i, mark in enumerate((*self.canvas.goals, *extra)):
            target = i < len(self.canvas.goals)
            gold = target and mark.practice_target
            color = mark.color if target else "#b1c6de"
            bg = "#352c1e" if gold else "#142b43" if target else "#162334"
            edge = "#ac7933" if gold else "#476e9a" if target else "#354960"
            prefix = "" if mark.recorded else "Sheet · "
            control = QPushButton(f"{prefix}{mark.title}   {precise(mark.at)}", self)
            control.setAutoDefault(False)
            control.setCheckable(True)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.setToolTip(mark.evidence)
            control.setAccessibleDescription(mark.evidence)
            control.setStyleSheet(f"""
                QPushButton {{background:{bg}; color:{color}; border:1px solid {edge};
                    border-radius:6px; padding:3px 9px; font:600 13px 'Segoe UI';}}
                QPushButton:checked {{background:{color}; color:#081322; border-color:{color};}}
                QPushButton:hover {{border-color:#f3f8ff;}}
            """)
            control.setProperty("markerColor", color if target else None)
            control.clicked.connect(lambda checked=False, t=mark.at: self.picked.emit(t))
            control.resize(control.sizeHint())
            control.show()
            self.phases.append((mark.at, control))
            if i == 0:
                self.primary = control
        self.phases.sort(key=lambda pair: pair[0])
        self.arrange()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        self.title.adjustSize()
        self.title.move(4, 4)
        self.leaders = []
        if not self.phases:
            self.setFixedHeight(24)
            self.update()
            return
        head, speed = self.canvas.axis()
        active = bisect_right(self.phases, self.canvas.t, key=lambda pair: pair[0]) - 1
        left = self.title.width() + 20
        gap = 6
        right = self.width() - 2
        y = 1
        x = left
        rows = [[]]
        for i, (t, control) in enumerate(self.phases):
            control.setChecked(i == active)
            marker = round(head + (t - self.canvas.t) * speed)
            width = control.width()
            if x + width > right:
                y += 31 if rows[-1] else 22
                rows.append([])
                x = 2
            rows[-1].append((control, marker, y))
            x += width + gap
        # Reserve space for later buttons before clamping each ideal center.
        for index, row in enumerate(rows):
            x = left if index == 0 else 2
            limit = right - sum(c.width() + gap for c, _, _ in row) + gap
            for control, marker, top in row:
                start = max(x, min(marker - control.width() // 2, limit))
                control.move(start, top)
                x = start + control.width() + gap
                limit += control.width() + gap
                color = control.property("markerColor")
                if color and 0 <= marker < self.width() and top == y:
                    anchor = max(start + 8, min(x - gap - 8, marker))
                    self.leaders.append((anchor, marker, color))
        self.setFixedHeight(y + 39)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#293d51"))
        p.drawLine(self.title.width() + 16, 13, self.width(), 13)
        for anchor, marker, color in self.leaders:
            p.setPen(QPen(QColor(color), 1.5))
            p.drawLine(anchor, self.height() - 12, marker, self.height() - 1)
        p.end()
