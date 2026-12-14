from bisect import bisect_right
from math import ceil
from time import perf_counter as monotonic

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .markers import MarkerBar
from .model import groups, precise, stamp
from .planning.buildings import Buildings
from .planning.catalog import TAGS
from .planning.counts import counts_for
from .planning.production import Production
from .planning.tiles import Tile, Tiles
from .sidebar import PreviewSplit
from .timeline import CC_ACCENT, Timeline

STYLE = """
QWidget {background:#0d141e;color:#e6edf7;font:14px 'Segoe UI';}
QLabel, QCheckBox {background:transparent;}
QLabel#brand {font:600 19px 'Segoe UI';}
QLabel#title {font:600 24px 'Segoe UI';}
QLabel#head {font:600 17px 'Segoe UI';}
QLabel#hint {color:#9eafc6;font-size:13px;}
QLabel#small {color:#98abc5;font:600 11px 'Segoe UI';letter-spacing:1.4px;}
QLabel#good {color:#69e3cb;font-weight:600;}
QLabel#warn {color:#ffc47d;font-size:13px;}
QLabel#clock {font:600 18px 'Consolas';}
QFrame#card,QWidget#card {background:#141f2e;border:1px solid #253448;border-radius:12px;}
QFrame#line {background:#243244;max-height:1px;}
QFrame#previewSection {background:#101a28;border:1px solid #293d51;border-radius:8px;}
QPushButton, QComboBox, QLineEdit,QKeySequenceEdit,QSpinBox,QDoubleSpinBox,QPlainTextEdit {
 background:#192536;border:1px solid #314156;padding:7px 12px;border-radius:7px;min-height:18px;}
QAbstractSpinBox QLineEdit {border:0;padding:0 6px;background:transparent;}
QComboBox QAbstractItemView {selection-background-color:#255060;selection-color:#e9fff9;}
QPushButton {font-weight:600;}
QPushButton#flat {border:1px solid transparent;background:transparent;color:#afc0d7;}
QPushButton:hover,QPushButton#flat:hover,QComboBox:hover {background:#24374c;border-color:#536881;}
QPushButton#primary {background:#66e3c9;color:#09201e;border-color:#66e3c9;}
QPushButton#primary:hover {background:#94f3dc;}
QPushButton:checked {background:#1b403f;color:#83efd7;}
QPushButton:disabled {background:#1b2532;color:#70839a;border-color:#263447;}
QPushButton:focus,QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus,QKeySequenceEdit:focus {border:1px solid #7dbbff;}
QListWidget,QTableWidget {border:0;background:transparent;outline:0;selection-background-color:#22384d;}
QListWidget::item {border-radius:8px;padding:8px 10px;margin-bottom:5px;border:1px solid transparent;}
QListWidget::item:hover {background:#182536;}
QListWidget::item:selected {background:#193335;border-color:#38746e;color:#82ecd6;}
QTableWidget::item {padding:2px 6px;border-bottom:1px solid #202f41;}
QHeaderView::section {background:#182434;color:#9eb3cc;padding:6px;border:0;text-align:left;}
QSlider::groove:horizontal {height:5px;background:#33475d;border-radius:2px;}
QSlider::sub-page:horizontal {background:#60ddc6;border-radius:2px;}
QSlider::handle:horizontal {background:#e8fffa;width:14px;margin:-5px 0;border-radius:7px;}
QScrollBar:vertical {background:#121c29;width:10px;}
QScrollBar::handle:vertical {background:#435872;min-height:25px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QTabWidget::pane {border:1px solid #314156;border-radius:6px;}
QTabBar::tab {padding:10px 18px;background:#182434;color:#b1c2d8;}
QTabBar::tab:selected {background:#244045;color:#8ef0d8;}
QMenu {background:#15202e;border:1px solid #37465b;padding:5px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#253d53;}
QToolTip {color:#ffffff;background:#213249;padding:4px;}
"""


def label(text="", style="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.PlainText)
    w.setText(text)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def set_badge(widget, tag):
    if not tag:
        widget.hide()
        widget.clear()
        return
    color, bg, tip = TAGS[tag]
    widget.setText(tag)
    widget.setToolTip(tip)
    widget.setAlignment(Qt.AlignCenter)
    widget.setFixedHeight(21)
    widget.setStyleSheet(
        f"color:{color}; background:{bg}; border-radius:5px; padding:0 6px; font:600 12px 'Segoe UI';"
    )
    # New labels become visible with their layout. Showing a parentless label
    # would briefly create a separate desktop window for each library entry.
    if widget.parentWidget() is not None:
        widget.show()


def button(text, slot=None, style="", tip=""):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.PointingHandCursor)
    w.setAutoDefault(False)
    if slot:
        w.clicked.connect(lambda checked=False: slot())
    if tip:
        w.setToolTip(tip)
        w.setAccessibleName(tip)
    return w


def box(parent=None, pad=0, gap=10, h=False):
    layout = (QHBoxLayout if h else QVBoxLayout)(parent)
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(gap)
    return layout


def row(*items, gap=10):
    layout = box(gap=gap, h=True)
    for w in items:
        if w is None:
            layout.addStretch()
        elif isinstance(w, int):
            layout.addSpacing(w)
        elif isinstance(w, QWidget):
            layout.addWidget(w)
        else:
            layout.addLayout(w)
    return layout


def card(pad=18, gap=12):
    f = QFrame()
    f.setObjectName("card")
    return f, box(f, pad, gap)


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


class Scrub(QSlider):
    expansion_marks = ()
    marks = ()
    interval = None
    benchmark = None
    goals = ()

    def goal_x(self, ms=None):
        ms = self.benchmark if ms is None else ms
        return round(7 + (self.width() - 14) * ms / max(1, self.maximum()))

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.maximum():
            return
        p = QPainter(self)
        unit = (self.width() - 14) / self.maximum()
        if self.interval:
            a, b = self.interval
            p.fillRect(round(7 + unit * a), 0, max(1, round(unit * (b - a))), 3, QColor("#67e6cb"))
        for ms in self.marks:
            p.fillRect(round(7 + unit * ms), self.height() - 4, 2, 4, QColor("#8db9dc"))
        for ms, color in self.goals:
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.translate(self.goal_x(ms), 0)
            p.drawRect(-2, 5, 4, self.height() - 6)
            p.translate(0, 6)
            p.rotate(45)
            p.drawRect(-4, -4, 8, 8)
            p.restore()
        for ms in self.expansion_marks:
            p.fillRect(self.goal_x(ms) - 2, self.height() - 9, 5, 9, QColor(CC_ACCENT))
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            targets = [(ms, 6) for ms, _ in self.goals]
            if event.position().y() >= self.height() - 10:
                targets = [(ms, 4) for ms in self.expansion_marks] + targets
            hits = (
                (abs(event.position().x() - self.goal_x(ms)), index, ms)
                for index, (ms, radius) in enumerate(targets)
                if abs(event.position().x() - self.goal_x(ms)) <= radius
            )
            if nearest := min(hits, default=None):
                self.sliderPressed.emit()
                self.setValue(nearest[2])
                event.accept()
                return
            self.setValue(
                round(self.maximum() * max(0, event.position().x() - 7) / max(1, self.width() - 14))
            )
        super().mousePressEvent(event)


def preview_section(title, content, hint):
    panel = QFrame()
    panel.setObjectName("previewSection")
    panel.setAccessibleName(title)
    layout = box(panel, 4, 2)
    rule = QFrame()
    rule.setObjectName("line")
    rule.setFixedHeight(1)
    panel.hint = label(hint, "hint")
    heading = row(4, label(title.upper(), "small"), rule, panel.hint, 4)
    heading.setStretch(2, 1)
    layout.addLayout(heading)
    layout.addWidget(content, 1)
    panel.hide()
    return panel


class Preview(QWidget):
    changed = Signal(float)

    def __init__(self, compact=False, *, overview=None, folder=None, view="library"):
        super().__init__()
        self.setStyleSheet("Preview { background:transparent; }")
        outer = box(self, gap=6)
        self.overview = None
        self.production = Production()
        self.times = []
        if overview is not None:
            self.overview = Tiles(overview, "Opening actions", priority=True)
            self.overview.picked.connect(lambda i: self.jump(self.cues[i]))
            self.overview.hide()
            self.order_section = preview_section(
                "Build order", self.overview, "Click an icon to jump"
            )
            outer.addWidget(self.order_section, 1)
        self.units_section = preview_section("Units", self.production, "Alive at the playhead")
        self.buildings = Buildings()
        self.buildings_section = preview_section(
            "Buildings", self.buildings, "Complete   ·   + under construction"
        )
        self.canvas = Timeline(fit=True)
        self.canvas_limits = self.canvas.minimumHeight(), self.canvas.maximumHeight()
        self.markers = MarkerBar(self.canvas)
        self.markers.picked.connect(self.jump_time)
        self.canvas.axis_changed.connect(self.markers.arrange)
        track = QWidget()
        timeline = box(track, gap=0)
        timeline.setSizeConstraint(QLayout.SetMinAndMaxSize)
        timeline.addWidget(self.markers)
        timeline.addWidget(self.canvas)
        self.splitter = PreviewSplit(folder, view)
        self.splitter.addWidget(track)
        self.splitter.addWidget(self.buildings_section)
        self.splitter.addWidget(self.units_section)
        outer.addWidget(self.splitter, 2)
        self.slider = Scrub(Qt.Horizontal)
        self.slider.setMinimumHeight(28)
        self.slider.setAccessibleName("Preview time")
        self.slider.setSingleStep(100)
        self.slider.setPageStep(1000)
        self.slider.valueChanged.connect(self.render_time)
        self.slider.sliderPressed.connect(self.stop)
        self.loop = button(
            "Loop 30 s",
            self.repeat,
            tip="Repeat 30 seconds with a lead-in for the selected cue. Click again to stop looping.",
        )
        self.loop.setCheckable(True)
        if compact:
            self.loop.hide()
        self.play = button("Play", self.toggle, tip="Play or pause preview")
        self.play.setFixedWidth(74)
        self.now = label("0:00", "clock")
        self.end = label("", "hint")
        self.prev = button("‹", lambda: self.step(-1), "flat", "Previous cue")
        self.next = button("›", lambda: self.step(1), "flat", "Next cue")
        outer.addLayout(
            row(self.play, self.prev, self.now, self.slider, self.end, self.next, self.loop, gap=6)
        )
        self.info = label("", "good")
        self.info.setAlignment(Qt.AlignCenter)
        outer.addWidget(self.info)
        self.focus_cue = None
        self.canvas.inspected.connect(self.describe)
        self.canvas.picked.connect(self.jump)
        self.canvas.scrubbed.connect(self.jump_time)
        for key, control in [
            ("Alt+Left", self.prev),
            ("Alt+Right", self.next),
            ("Ctrl+Space", self.play),
        ]:
            control.setToolTip(f"{control.toolTip()} ({key})")
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(control.click)
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.advance)
        self.cues = []

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.overview is not None:
            self.arrange()

    def arrange(self):
        self.layout().setSpacing(6 if self.height() >= 450 else 2)
        self.info.setVisible(self.height() >= 425 or len(self.canvas.goals) < 2)
        expanded = self.height() >= 490
        # A compact panel has room for the timeline but not a full row of action tiles.
        show_order = self.height() >= 450 and not self.production.enabled
        self.overview.setVisible(show_order)
        self.order_section.setVisible(show_order)
        self.canvas.set_ruler(expanded)
        if not self.production.enabled:
            self.canvas.setFixedHeight(174 if expanded else 150)

    def load(self, b, pack, settings, t=0, *, phases=(), inspect_only=False):
        self.stop()
        self.end_repeat()
        self.focus_cue = None
        self.cues = b.visible
        self.times = [c.at for c in self.cues]
        track = counts_for(b)
        sheet = track and track.sheet
        self.units_section.hint.setText(
            "Sheet · listed orders only" if sheet else "Alive at the playhead"
        )
        hint = "Sheet · starts + initial base" if sheet else "Complete   ·   + under construction"
        if track and track.third_start is not None:
            hint = f"CC 3 starts {precise(track.third_start)}    ·    {hint}"
        self.buildings_section.hint.setText(hint)
        self.production.load(pack, track)
        self.production.setVisible(self.production.enabled)
        self.units_section.setVisible(self.production.enabled)
        if self.production.enabled:
            self.canvas.setMinimumHeight(self.canvas_limits[0])
            self.canvas.setMaximumHeight(self.canvas_limits[1])
        self.buildings.load(pack, track)
        self.buildings_section.setVisible(track is not None)
        if track is not None:
            self.splitter.fit()
        if self.overview is not None:
            self.overview.pack = pack
        self.slider.marks = [round(c.at * 1000) for c in self.cues]
        self.end.setText(stamp(b.cutoff))
        self.slider.blockSignals(True)
        self.slider.setRange(0, b.cutoff * 1000)
        self.slider.setValue(round(t * 1000))
        self.slider.blockSignals(False)
        self.markers.clear()
        if inspect_only:
            # A dense tournament game can still be inspected before choosing
            # a practice cutoff. Never change the configured overlay speed.
            times = [g[0].at for g in groups(b)]
            span = min((z - a for a, z in zip(times, times[3:])), default=float("inf"))
            if span > 0 and settings.speed * span < 18:
                settings = settings.model_copy(update={"speed": 18.01 / span})
        self.canvas.load(b, pack, settings)
        expansions = self.canvas.expansions
        self.slider.expansion_marks = tuple(
            ceil(c.at * 1000 - 1e-8) for c in self.cues if id(c) in expansions
        )
        if self.overview is not None:
            self.overview.display(
                [Tile.for_cue(c, str(expansions.get(id(c), ""))) for c in self.cues]
            )
        self.markers.load(phases)
        if self.overview is not None:
            self.arrange()
        goal = self.canvas.benchmark
        self.slider.goals = tuple((ceil(mark.at * 1000), mark.color) for mark in self.canvas.goals)
        self.slider.benchmark = ceil(goal * 1000) if goal is not None else None
        self.slider.setToolTip(
            "\n".join(
                f"{precise(mark.at)} · {mark.title} · {mark.evidence}" for mark in self.canvas.goals
            )
        )
        self.slider.update()
        self.render_time(self.slider.value())

    def render_time(self, ms):
        if self.slider.interval:
            a, b = self.slider.interval
            if not a <= ms < b:
                self.end_repeat()
        t = ms / 1000
        if self.focus_cue is not None and round(self.focus_cue.at * 1000) != ms:
            self.focus_cue = None
        self.canvas.seek(self.focus_cue.at if self.focus_cue else t)
        self.markers.arrange()
        if not self.buildings.isHidden():
            self.buildings.highlight(self.canvas.t)
        if not self.production.isHidden():
            self.production.highlight(self.canvas.t)
        if self.overview is not None:
            index = bisect_right(self.times, self.canvas.t) - 1
            if self.focus_cue is not None:
                index = next(i for i, c in enumerate(self.cues) if c is self.focus_cue)
            self.overview.highlight(index)
        self.now.setText(stamp(t + 0.0005))
        self.describe(self.canvas.hovered)
        if self.timer.isActive():
            self.anchor = monotonic() - t
        self.changed.emit(t)

    def describe(self, hovered=None):
        ms = self.slider.value()
        cue = (
            hovered
            or self.focus_cue
            or next((c for c in self.cues if round(c.at * 1000) >= ms), None)
        )
        if not cue:
            self.info.setToolTip("")
            self.info.setText(
                "End of opening" if ms == self.slider.maximum() else "No more actions before cutoff"
            )
            return
        text = f"{precise(cue.at)}    {cue.label}"
        if number := self.canvas.expansions.get(id(cue)):
            text += f" #{number} starts"
        if members := self.canvas.clusters.get(id(cue)):
            text += f"  ×{len(members)}"
        self.info.setToolTip(self.canvas.group_description(cue))
        if cue.supply is not None:
            text += f"    ·    {cue.supply} supply"
        self.info.setText(text)
        self.canvas.setAccessibleDescription(text)

    def jump_time(self, t):
        self.stop()
        self.canvas.clear_hover()
        self.focus_cue = None
        ms = ceil(t * 1000 - 1e-8)
        if self.slider.value() == ms:
            self.render_time(ms)
        else:
            self.slider.setValue(ms)

    def jump(self, cue):
        self.stop()
        self.canvas.clear_hover()
        self.focus_cue = cue
        self.slider.setValue(round(cue.at * 1000))
        self.render_time(self.slider.value())

    def step(self, d):
        self.stop()
        ms = self.slider.value()
        same = [c for c in self.cues if round(c.at * 1000) == ms]
        if same:
            current = self.focus_cue or same[0]
            idx = next((i for i, c in enumerate(same) if c is current), 0) + d
            if 0 <= idx < len(same):
                self.jump(same[idx])
                return
        candidates = self.cues if d > 0 else reversed(self.cues)
        for c in candidates:
            if (round(c.at * 1000) - ms) * d > 0:
                self.jump(c)
                return
        self.slider.setValue(self.slider.maximum() if d > 0 else 0)

    def end_repeat(self):
        self.loop.setChecked(False)
        self.loop.setText("Loop 30 s")
        self.loop.setToolTip("Repeat 30 seconds with a lead-in for the selected cue.")
        self.slider.interval = None
        self.slider.update()

    def repeat(self):
        if not self.loop.isChecked():
            self.end_repeat()
            return
        if self.slider.value() >= self.slider.maximum():
            self.slider.setValue(0)
        a = self.slider.value()
        if a in self.slider.marks:
            a = max(0, a - 5000)
        a = min(a, max(0, self.slider.maximum() - 30000))
        b = min(a + 30000, self.slider.maximum())
        self.slider.setValue(a)
        self.slider.interval = (a, b)
        self.slider.update()
        self.loop.setText("End loop")
        self.loop.setToolTip(f"{stamp(a / 1000)} to {stamp(b / 1000)} · Click to stop looping")
        if not self.timer.isActive():
            self.toggle()

    def toggle(self):
        if self.timer.isActive():
            self.stop()
        else:
            if self.slider.value() == self.slider.maximum():
                self.slider.setValue(0)
            self.anchor = monotonic() - self.slider.value() / 1000
            self.play.setText("Pause")
            self.timer.start(16)

    def advance(self):
        anchor = self.anchor
        now = monotonic()
        ms = round((now - anchor) * 1000)
        if self.slider.interval:
            a, b = self.slider.interval
            if ms >= b:
                ms = a + (ms - a) % (b - a)
                anchor = now - ms / 1000
        self.slider.setValue(ms)
        self.anchor = anchor
        if self.slider.value() >= self.slider.maximum():
            self.stop()

    def stop(self):
        self.timer.stop()
        self.play.setText("Play")
