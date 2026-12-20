"""Rehearse opening priorities without editing the replay or running a clock."""

from math import ceil, sqrt

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFrame,
    QListWidget,
    QListWidgetItem,
    QProgressBar,
    QScrollArea,
    QToolButton,
    QWidget,
)

from .model import ADDONS, precise
from .planning.tiles import Tile, Tiles


def is_recall_step(cue):
    """Skip routine upgrades in the drill only, regardless of the parent building."""
    return cue.structure not in ADDONS and cue.structure != "Orbital Command"


class Recall:
    def __init__(self, cues):
        # Keep individual actions, including each member of a grouped timeline icon.
        self.order = [cue for cue in cues if is_recall_step(cue)]
        self.index = 0
        self.misses = {}

    @property
    def finished(self):
        return self.index == len(self.order)

    def answer(self, choice):
        """Return the accepted cue, or stay on the same step after a wrong guess."""
        i = self.index
        expected = self.order[i]
        if choice is None:
            self.misses.setdefault(i, "Revealed")
        elif choice != expected.label:
            # At the same timestamp either ordering is valid. Only permute this attempt.
            for j in range(i + 1, len(self.order)):
                cue = self.order[j]
                if cue.at != expected.at:
                    break
                if cue.label == choice:
                    self.order[i], self.order[j] = cue, expected
                    break
            if self.order[i].label != choice:
                self.misses.setdefault(i, f"Chose {choice}")
                return None
        self.index += 1
        return self.order[i]


class Choices(QScrollArea):
    """Keep the same icon palette for every question, regardless of the right answer."""

    picked = Signal(str)

    def __init__(self, cues, pack):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidget(QWidget())
        self.setAccessibleName("Choose the next action")
        self.setStyleSheet("""
            QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;}
            QToolButton {background:#101b29; border:1px solid #31465c; border-radius:8px;
                color:#e6edf7; font:600 13px 'Segoe UI';}
            QToolButton:hover {background:#1b3345; border-color:#6adac6;}
            QToolButton:focus {border-color:#85baff;}
            QToolButton:pressed {background:#205453;}
        """)
        self.buttons = {}
        self.mistake = None
        for name, cue in sorted({c.label: c for c in cues}.items()):
            item = QToolButton(self.widget())
            item.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            item.setIcon(pack.icon(cue))
            item.setAccessibleName(name)
            item.setToolTip(name)
            item.setCursor(Qt.CursorShape.PointingHandCursor)
            item.clicked.connect(lambda checked=False, s=name: self.picked.emit(s))
            self.buttons[name] = item

    def mark_mistake(self, name=None):
        if self.mistake is not None:
            self.mistake.setStyleSheet("")
        self.mistake = self.buttons.get(name)
        if self.mistake is not None:
            self.mistake.setStyleSheet(
                "QToolButton {background:#3a2b23; border-color:#ffc47d; color:#ffc47d;}"
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        n = len(self.buttons)
        if not n:
            return
        w, h = self.viewport().width(), self.viewport().height()
        columns = max(1, min(n, w // 92, ceil(sqrt(n * w / max(h, 1)))))
        rows = ceil(n / columns)
        columns = ceil(n / rows)
        cell = min(320, w // columns)
        height = max(70, min(300, h // rows))
        self.widget().setMinimumHeight(rows * height)
        y = max(0, (h - rows * height) // 2)
        side = max(18, min(cell - 24, height - 48, round(height * 0.57)))
        # Text-under-icon buttons anchor their icon at the top even on very tall cards.
        pad = (height - side - 34) // 2 if height >= 112 else 0
        font = 16 if cell >= 216 and height >= 196 else 14 if cell >= 154 and height >= 120 else 13
        style = f"QToolButton {{padding-top:{pad}px; font-size:{font}px;}}"
        if self.widget().styleSheet() != style:
            self.widget().setStyleSheet(style)
        for i, (name, item) in enumerate(self.buttons.items()):
            r, c = divmod(i, columns)
            x = (w - cell * min(n - r * columns, columns)) // 2
            item.setGeometry(x + c * cell + 3, y + r * height + 3, cell - 6, height - 6)
            item.setIconSize(QSize(side, side))
            metrics = item.fontMetrics()
            width = cell - 16
            text = name
            if metrics.horizontalAdvance(name) > width:
                splits = [index for index, char in enumerate(name) if char == " "]
                if splits:
                    at = min(
                        splits,
                        key=lambda j: max(
                            metrics.horizontalAdvance(name[:j]),
                            metrics.horizontalAdvance(name[j + 1 :]),
                        ),
                    )
                    text = "\n".join(
                        metrics.elidedText(s, Qt.TextElideMode.ElideMiddle, width)
                        for s in (name[:at], name[at + 1 :])
                    )
                else:
                    text = metrics.elidedText(name, Qt.TextElideMode.ElideMiddle, width)
            item.setText(text.replace("&", "&&"))


class RecallDrill(QWidget):
    closed = Signal(object)
    finished = Signal()

    def __init__(self, cues, pack):
        from .widgets import box, button, label, row

        super().__init__()
        self.pack = pack
        self.setMaximumSize(1600, 1100)
        self.cues = cues
        self.session = Recall(cues)
        self.title = label("", "head")
        self.score = label("", "good")
        self.exit = button("Exit drill", lambda: self.closed.emit(None))
        self.progress = QProgressBar()
        self.progress.setAccessibleName("Actions completed")
        self.progress.setRange(0, len(self.session.order))
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setStyleSheet(
            "QProgressBar {background:#33475d; border:0;} QProgressBar::chunk {background:#67e2c9;}"
        )
        self.history = Tiles(pack, "Actions recalled")
        self.choices = Choices(self.session.order, pack)
        self.choices.picked.connect(self.submit)
        self.results = QListWidget()
        self.results.setAccessibleName("Review missed steps")
        self.results.setIconSize(QSize(32, 32))
        self.results.itemClicked.connect(self.review)
        self.results.itemActivated.connect(self.review)
        self.feedback = label("", "hint", True)
        self.reveal = button("Reveal", lambda: self.submit(None))
        self.retry = button("Try again", self.restart, "primary")
        layout = box(self, gap=7)
        layout.addLayout(row(self.title, None, self.score, self.exit))
        layout.addWidget(self.progress)
        layout.addWidget(self.history)
        layout.addWidget(self.choices, 1)
        layout.addWidget(self.results, 1)
        lower = row(self.feedback, self.reveal, self.retry)
        lower.setStretch(0, 1)
        layout.addLayout(lower)
        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.activated.connect(self.exit.click)
        self.show_choices()

    def sizeHint(self):
        # Keep the palette centered and within reach on a maximized 4K desktop.
        return self.maximumSize()

    def restart(self):
        self.session = Recall(self.cues)
        self.show_choices()

    def show_choices(self):
        self.results.clear()
        self.results.hide()
        self.retry.hide()
        self.choices.show()
        self.reveal.show()
        self.history.display([], empty="Your answers will appear here")
        self.feedback.setStyleSheet("")
        self.feedback.setText("Pick in order. Skip add-ons and Orbital Commands.")
        self.choices.verticalScrollBar().setValue(0)
        self.refresh()

    def submit(self, choice):
        session = self.session
        if session.finished:
            return
        cue = session.answer(choice)
        self.choices.mark_mistake(choice if cue is None else None)
        if cue is None:
            self.feedback.setStyleSheet("color:#ffc47d")
            self.feedback.setText(f"{choice} isn't next. Try again or reveal the answer.")
        else:
            self.feedback.setStyleSheet("color:#78e7d2" if choice else "color:#ffc47d")
            self.feedback.setText(
                f"{'Correct' if choice else 'Revealed'}   ·   {precise(cue.at)}   {cue.label}"
            )
            self.history.display(
                [Tile.for_cue(c) for c in session.order[: session.index]], session.index - 1
            )
            self.history.reveal(session.index - 1)
        self.refresh()
        if session.finished:
            self.finished.emit()

    def refresh(self):
        session = self.session
        n = len(session.order)
        self.progress.setValue(session.index)
        self.score.setStyleSheet("color:#ffc47d" if session.misses else "")
        if not session.finished:
            question = "What comes next?" if session.index else "What comes first?"
            self.title.setText(f"{question}   ·   {session.index + 1} / {n}")
            self.score.setText(f"{len(session.misses)} missed")
            return
        self.title.setText("Order complete")
        self.score.setText(f"{n - len(session.misses)} / {n} first try")
        self.choices.hide()
        self.reveal.hide()
        self.retry.show()
        self.results.show()
        self.results.setWordWrap(True)
        for i, cue in enumerate(session.order):
            text = f"{i + 1}.    {precise(cue.at)}    {cue.label}"
            if i in session.misses:
                text += f"    ·    {session.misses[i]}"
            item = QListWidgetItem(self.pack.icon(cue), text)
            if i in session.misses:
                item.setForeground(QColor("#ffc47d"))
            item.setToolTip("Jump to this action on the timeline")
            self.results.addItem(item)
        if session.misses:
            self.results.setCurrentRow(next(iter(session.misses)))
        self.feedback.setStyleSheet("")
        self.feedback.setText("Select a step to review it on the timeline.")

    def review(self, item):
        self.closed.emit(self.session.order[self.results.row(item)])
