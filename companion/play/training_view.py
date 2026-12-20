"""Session controls and the fresh-attempt summary in the existing Play layout."""

from PySide6.QtCore import Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QMenu, QPushButton, QSizePolicy, QWidget

from companion.sidebar import OpeningTitle
from companion.widgets import box, button, label, row

from .trainer import MILESTONES, Mode, title


class CoachingOptions(QPushButton):
    """Session-only controls shared by both Play setup pages."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Coaching and game clock")
        menu = QMenu(self)
        self.setMenu(menu)
        self.modes = QActionGroup(self)
        self.clocks = QActionGroup(self)
        for mode, caption in (
            (Mode.ASSISTED, "Assisted  ·  adapt to my pace"),
            (Mode.GUIDED, "Guided  ·  pause when supported"),
            (Mode.CHALLENGE, "Challenge  ·  original timing"),
        ):
            action = menu.addAction(caption)
            action.setCheckable(True)
            action.setData(mode.value)
            self.modes.addAction(action)
        self.modes.actions()[0].setChecked(True)
        self.divider = menu.addSeparator()
        for caption in ("Real time", "Stepped 1×  ·  input test"):
            action = menu.addAction(caption)
            action.setCheckable(True)
            self.clocks.addAction(action)
        self.clocks.actions()[0].setChecked(True)
        self.supported = self.can_step = False
        self.modes.triggered.connect(self.refresh)
        self.clocks.triggered.connect(self.refresh)
        self.hide()

    @property
    def mode(self):
        return Mode(self.modes.checkedAction().data())

    @property
    def paced(self):
        return self.can_step and self.clocks.actions()[1].isChecked()

    def configure(self, supported, can_step, *, busy=False, watching=False):
        self.supported = supported
        self.can_step = can_step
        self.modes.setVisible(supported)
        self.divider.setVisible(supported and can_step)
        self.clocks.setVisible(can_step)
        self.clocks.setEnabled(not busy)
        self.setVisible(not watching and (supported or can_step))
        self.setEnabled(supported or not busy)
        self.refresh()

    def refresh(self):
        text = self.mode.value if self.supported else "Real time"
        if self.paced:
            text = f"{text} · Stepped" if self.supported else "Stepped 1×"
        self.setText(text)
        tip = "Real time uses SC2’s clock. Stepped play is experimental and may affect input."
        if self.supported:
            tip += (
                "\nAssisted holds key steps. Challenge hides live feedback."
                "\nGuided shows delays until a key order is detected during a manual pause."
            )
        self.setToolTip(tip)
        self.changed.emit()


class TrainingPanel(QWidget):
    """Compact progress during practice and one evidence-based tip after it."""

    def __init__(self):
        super().__init__()
        layout = box(self, gap=5)
        self.heading = label("", "good")
        self.production = label("", "", True)
        self.marines = OpeningTitle("hint")
        self.medivacs = OpeningTitle("hint")
        self.summary = label("", "hint", True)
        self.note = label("", "", True)
        for field in (
            self.heading,
            self.production,
            self.marines,
            self.medivacs,
            self.summary,
            self.note,
        ):
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            field.setMinimumWidth(0)
            layout.addWidget(field)
        self.hide()

    def show_attempt(self, attempt, *, review, guided=False):
        if not attempt or not attempt.data or (not review and not attempt.adaptive):
            self.hide()
            return
        self.heading.setText(f"{attempt.count}/{len(MILESTONES)} milestones")
        self.production.setText(attempt.production_text)
        for field, name, army in (
            (self.marines, "Marines", attempt.data.marines),
            (self.medivacs, "Medivacs", attempt.data.medivacs),
        ):
            if army:
                detail = f"{army.alive} alive  ·  {army.lost} lost"
                if not review and army.queued:
                    detail += f"  ·  {army.queued} queued"
                field.setText(f"{name}   {detail}")
                field.setToolTip(f"{army.produced} produced  ·  {detail}")
            else:
                field.setText(f"{name} unavailable")
        skipped = [title(k) for k in MILESTONES if k in attempt.skipped]
        summary = f"{len(skipped)} skipped  ·  {len(attempt.pauses)} guided pauses"
        self.summary.setToolTip(", ".join(skipped))
        self.summary.setText(summary)
        if review:
            self.note.setText(attempt.advice())
        elif attempt.mode == Mode.GUIDED and not guided:
            self.note.setText("Showing delays only. Paused input is unverified.")
        else:
            self.note.setText(attempt.hint())
        self.show()


class MatchControls(QWidget):
    def __init__(self, page):
        super().__init__()
        self.skip = button("Skip step", page.skip_step)
        self.pause = button("Pause", page.toggle_pause)
        box(self, gap=0).addLayout(row(self.skip, self.pause, gap=5))
        self.hide()

    def display(self, attempt, guidance, keys):
        can_skip = bool(attempt and attempt.adaptive and attempt.next_step)
        can_pause = bool(guidance.simulation and guidance.simulation.enabled)
        self.skip.setVisible(can_skip)
        self.pause.setVisible(can_pause)
        self.setVisible(can_skip or can_pause)
        if can_skip:
            self.skip.setToolTip(f"Skip {title(attempt.next_step)}  ·  {keys[1]}")
        if can_pause:
            self.pause.setText("Resume" if guidance.paused else "Pause")
            self.pause.setToolTip(f"Pause or resume the simulation  ·  {keys[0]}")
