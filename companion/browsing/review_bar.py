"""Jump to supplied practice checkpoints on the shared overview and map clock."""

from PySide6.QtWidgets import QSizePolicy, QWidget

from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..sidebar import OpeningTitle
from ..widgets import box, button

LABELS = {
    "opening": "Opening",
    "economy": "Economy",
    "wall": "Wall",
    "formation": "Army ready",
    "contact": "First contact",
    "reinforcement": "Follow-up",
    "outcome": "Outcome",
}


class ReviewBar(QWidget):
    def __init__(self, axis, scrub):
        super().__init__()
        self.axis = axis
        self.scrub = scrub
        self.points = ()
        self.buttons = {}
        self.note = OpeningTitle("hint")
        self.controls = box(gap=5, h=True)
        layout = box(self, gap=4)
        layout.addLayout(self.controls)
        layout.addWidget(self.note)
        self.setStyleSheet("""
            QPushButton {background:#162433; border:1px solid #30445a; border-radius:6px;
                color:#c3d7ec; font:600 13px 'Segoe UI'; padding:4px 2px;}
            QPushButton:hover, QPushButton:focus {border-color:#64d6c6; color:#e7fffb;}
            QPushButton:checked {background:#1b403f; border-color:#397e76; color:#83efd7;}
        """)
        self.axis.valueChanged.connect(self.seek)
        self.hide()

    def bind(self, review):
        for control in self.buttons.values():
            self.controls.removeWidget(control)
            control.hide()
            control.deleteLater()
        self.buttons.clear()
        self.points = review.checkpoints if review else ()
        self.note.clear()
        self.note.setToolTip("")
        self.setVisible(bool(self.points))
        for point in self.points:
            tip = f"{precise(point.frame / FPS)} · {LABELS[point.kind]}\n{point.note}"
            control = button("", lambda p=point: self.jump(p), tip=tip)
            control.setCheckable(True)
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.controls.addWidget(control, 1)
            self.buttons[point.kind] = control
        self.fit()
        self.seek(self.axis.value())

    def jump(self, point):
        self.scrub(point.frame)
        self.seek(point.frame, point)

    def seek(self, frame, selected=None):
        if not self.points:
            return
        current = selected or next(
            (point for point in reversed(self.points) if point.frame <= frame), None
        )
        for point in self.points:
            self.buttons[point.kind].setChecked(point is current and point.frame == frame)
        note = (
            f"{precise(current.frame / FPS)}   ·   {current.note}"
            if current
            else "Select a checkpoint to pause the replay at that moment."
        )
        if self.note.text() != note:
            self.note.setText(note)
            self.note.setToolTip(note)

    def fit(self):
        gap = "   " if self.width() >= 145 * len(self.points) else "\n"
        for point in self.points:
            self.buttons[point.kind].setText(f"{stamp(point.frame / FPS)}{gap}{LABELS[point.kind]}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()
