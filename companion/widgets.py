import re
from bisect import bisect_left, bisect_right
from math import ceil
from threading import Event, Thread
from zipfile import BadZipFile

from PySide6.QtCore import QEventLoop, QRect, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .discovery import local_producers, local_source
from .markers import MarkerBar
from .model import groups, precise, stamp
from .planning.catalog import TAGS
from .planning.counts import counts_for
from .planning.history import ProductionHistory
from .planning.production import MIN_CARD_SIZE, Production
from .planning.tiles import Tile, Tiles
from .recall import RecallDrill, is_recall_step
from .sc2_paths import replay_directory
from .sidebar import OpeningTitle, PreviewSplit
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
QPushButton:disabled, QPushButton#primary:disabled {background:#1b2532;color:#70839a;border-color:#263447;}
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
QScrollBar:horizontal {background:#121c29;height:11px;}
QScrollBar::handle:horizontal {background:#435872;min-width:28px;border-radius:4px;}
QScrollBar::handle:horizontal:hover {background:#69e3cb;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QTabWidget::pane {border:1px solid #314156;border-radius:6px;}
QTabBar::tab {padding:10px 18px;background:#182434;color:#b1c2d8;}
QTabBar::tab:selected {background:#244045;color:#8ef0d8;}
QMenu {background:#15202e;border:1px solid #37465b;padding:5px;}
QMenu::item {padding:7px 20px;}
QMenu::item:selected {background:#253d53;}
QToolTip {color:#ffffff;background:#213249;padding:4px;}
"""


def art_scale(widget):
    """Scale artwork in roomy windows. Qt already handles monitor DPI."""
    window = widget.window()
    return max(1.0, min(2.0, round(min(window.width() / 1600, window.height() / 960) * 20) / 20))


def fit_ticket_page(page):
    """Keep control labels readable alongside larger tickets, respecting desktop text settings."""
    growth = round(6 * (art_scale(page) - 1))
    percent = getattr(page.window(), "text_percent", 100)
    target = round(percent * (1 + growth / 10)) if growth else 0
    if target != getattr(page, "_ticket_percent", 0):
        page._ticket_percent = target
        page.setStyleSheet(desktop_style(target) if target else "")


def desktop_style(percent):
    if percent == 100:
        return STYLE
    return re.sub(
        r"(font(?:-size)?:\s*(?:\d+\s+)?)(\d+)px",
        lambda m: f"{m[1]}{round(int(m[2]) * percent / 100)}px",
        STYLE,
    )


class _ReplaySearch(Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.stop = Event()
        self.directory = ""

    def found(self, directory):
        self.directory = directory

    def run(self):
        self.directory = replay_directory(self.stop.is_set, self.found)


def choose_replay(parent, title="Open replay"):
    # Keep Qt painting while the disk is busy. Only show progress on a slow search.
    search = _ReplaySearch()
    grace = QEventLoop()
    progress = None

    def check_done():
        if not search.is_alive():
            if progress is None:
                grace.quit()
            else:
                progress.accept()

    timer = QTimer(grace, singleShot=True, interval=600)
    timer.timeout.connect(grace.quit)
    poll = QTimer(interval=16)
    poll.timeout.connect(check_done)
    search.start()
    timer.start()
    poll.start()
    grace.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    timer.stop()
    if search.is_alive():
        progress = QProgressDialog(
            "Finding your latest multiplayer game…", "Browse now", 0, 0, parent
        )
        progress.setWindowTitle(title)
        progress.exec()
        # A pending disk read can finish after the player starts browsing.
        search.stop.set()
        progress.deleteLater()
    poll.stop()
    path, _ = QFileDialog.getOpenFileName(
        parent, title, search.directory, "SC2 replay (*.SC2Replay)"
    )
    return path


def label(text="", style="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(text)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def set_badge(widget, tag, *, styles=TAGS):
    if not tag:
        widget.hide()
        widget.clear()
        return
    color, bg, tip = styles[tag]
    widget.setText(tag)
    widget.setToolTip(tip)
    widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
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
    w.setCursor(Qt.CursorShape.PointingHandCursor)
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
    related = ()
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
        for ms in self.marks:
            p.fillRect(round(7 + unit * ms), self.height() - 4, 2, 4, QColor("#8db9dc"))
        for ms in self.related:
            p.fillRect(self.goal_x(ms) - 1, 0, 3, 10, QColor("#69e3cb"))
        for ms, color in self.goals:
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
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
        if event.button() == Qt.MouseButton.LeftButton:
            targets = [(ms, 6) for ms, _ in self.goals]
            if event.position().y() <= 12:
                targets = [(ms, 5) for ms in self.related] + targets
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


def preview_section(title, content, hint, *, fold=False):
    panel = QFrame()
    panel.setObjectName("previewSection")
    panel.setAccessibleName(title)
    layout = box(panel, 4, 2)
    rule = QFrame()
    rule.setObjectName("line")
    rule.setFixedHeight(1)
    panel.hint = OpeningTitle("hint")
    panel.hint.setText(hint)
    panel.hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
    panel.hint.setMinimumWidth(0)
    if fold:
        panel.toggle = button("▾  " + title.upper(), tip="Collapse " + title)
        panel.toggle.setCheckable(True)
        panel.toggle.setStyleSheet("""
            QPushButton {background:transparent; color:#aabed6; padding:0 3px;
                font:600 11px 'Segoe UI'; letter-spacing:1px; border:0;}
            QPushButton:hover, QPushButton:focus {color:#69e3cb;background:#203347;}
        """)
        caption = panel.toggle
    else:
        caption = label(title.upper(), "small")
    panel.caption = caption
    heading = row(4, caption, rule, panel.hint, 4)
    panel.heading = heading
    heading.setStretch(2, 1)
    layout.addLayout(heading)
    layout.addWidget(content, 1)
    panel.hide()
    return panel


class Toggle(QCheckBox):
    """Keep the native check box semantics. Provide a visible off state on dark backgrounds."""

    def __init__(self, text):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(43 + metrics.horizontalAdvance(self.text()), max(24, metrics.height() + 4))

    def hitButton(self, point):
        return self.rect().contains(point)

    def paintEvent(self, event):
        checked = self.isChecked()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.64)
            y = (self.height() - 16) // 2
            p.setPen(
                QColor("#a8e3ff") if self.hasFocus() or self.underMouse() else Qt.PenStyle.NoPen
            )
            p.setBrush(QColor("#66e3c9" if checked else "#45576d"))
            p.drawRoundedRect(1, y, 30, 16, 8, 8)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#09201e" if checked else "#dae4f1"))
            p.drawEllipse(17 if checked else 3, y + 2, 12, 12)
            p.setPen(QColor("#e6edf7"))
            p.drawText(
                QRect(39, 0, self.width() - 39, self.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )


class Preview(QWidget):
    drill_finished = Signal()
    changed = Signal(float)
    history_ready = Signal(object, object)

    def __init__(self, compact=False, *, overview=None, folder=None, view="library", practice=None):
        super().__init__()
        self.setStyleSheet("Preview { background:transparent; }")
        outer = box(self, gap=6)
        self.overview = None
        self.production = Production()
        self.times = []
        self.drill = None
        self.pinned = self.related = ""
        self.practice = practice
        self.folder = folder
        self.source = None
        self.history_busy = False
        self.history_delay = QTimer(self, singleShot=True, interval=160)
        self.history_delay.timeout.connect(self.read_history)
        self.history_ready.connect(self.restore_history)
        self.unit_scroll = QScrollArea()
        self.unit_scroll.setMinimumSize(125, MIN_CARD_SIZE)
        self.unit_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.unit_scroll.setWidgetResizable(True)
        self.unit_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.unit_scroll.setWidget(self.production)
        self.units_section = preview_section(
            "Units alive", self.unit_scroll, "", fold=practice is not None
        )
        self.history = ProductionHistory()
        self.history_section = preview_section("Production history", self.history, "")
        # Size this pane from the producer rows. Letting the optional third-base
        # hint set its minimum makes the entire timeline jump as the hint hides.
        self.history_section.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.history_section.setMinimumWidth(self.history.minimumWidth() + 10)
        self.bases = button("Expand bases", self.history.toggle_bases, "flat")
        self.bases.setStyleSheet("padding:0 4px; min-height:17px; font-size:12px;")
        self.bases.setMinimumWidth(0)
        self.history_section.caption.setMinimumWidth(0)
        self.history_section.heading.setSpacing(4)
        self.history_section.heading.addWidget(self.bases)
        self.history.bases_changed.connect(self.history_header)
        self.history.width_changed.connect(self.history_header)
        self.history.inspected.connect(self.inspect_producer)
        self.history.picked.connect(self.jump_time)
        self.canvas = Timeline(fit=True)
        self.markers = MarkerBar(self.canvas)
        self.markers.picked.connect(self.jump_time)
        self.pan = QScrollBar(Qt.Orientation.Horizontal)
        self.pan.setAccessibleName("Scroll timeline")
        self.pan.valueChanged.connect(self.canvas.pan_to)
        self.pan.hide()
        self.canvas.axis_changed.connect(self.update_axis)
        track = QWidget()
        timeline = box(track, gap=0)
        timeline.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        timeline.addWidget(self.markers)
        timeline.addWidget(self.canvas, 1)
        timeline.addWidget(self.pan)
        self.splitter = PreviewSplit(folder, view)
        self.splitter.addWidget(track)
        self.lower = PreviewSplit(folder, view + "Columns", (36, 64), Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.lower)
        self.splitter.handle(1).setToolTip(
            "Drag down to enlarge the timeline · Double-click to reset"
        )
        self.fit_key = "fitTimeline/" + view
        self.splitter.proportions_changed.connect(self.zoom_to_height)
        if self.splitter.settings and self.splitter.settings.value(self.fit_key, False, type=bool):
            self.canvas.set_zoom(1, True)
        else:
            self.zoom_to_height()
        if practice is not None:
            self.left = PreviewSplit(folder, view + "Practice", (69, 31))
            self.left.addWidget(self.units_section)
            self.left.addWidget(practice)
            self.left.foldable(0, self.units_section, self.unit_scroll)
            self.units_section.toggle.toggled.connect(self.clear_pin)
            self.lower.addWidget(self.left)
        else:
            self.left = self.units_section
            self.lower.addWidget(self.units_section)
        self.right = QWidget()
        right = box(self.right)
        right.addWidget(self.history_section)
        if overview is not None:
            self.overview = Tiles(overview, "Opening actions", priority=True)
            self.overview.picked.connect(lambda i: self.jump(self.cues[i]))
            self.order_section = preview_section(
                "Build order", self.overview, "Click an icon to jump"
            )
            right.addWidget(self.order_section)
        self.lower.addWidget(self.right)
        self.production.inspected.connect(self.inspect_type)
        self.production.picked.connect(self.pin_type)
        outer.addWidget(self.splitter, 2)
        self.slider = Scrub(Qt.Orientation.Horizontal)
        self.slider.setMinimumHeight(28)
        self.slider.setAccessibleName("Preview time")
        self.slider.setSingleStep(100)
        self.slider.setPageStep(1000)
        self.slider.valueChanged.connect(self.render_time)
        self.recall = button(
            "Recall", self.begin_recall, tip="Recall the order without add-ons or Orbital Commands"
        )
        self.now = label("0:00", "clock")
        self.end = label("", "hint")
        self.prev = button("‹", lambda: self.step(-1), "flat", "Previous cue")
        self.next = button("›", lambda: self.step(1), "flat", "Next cue")
        self.fit_build = button(
            "Fit build", self.fit_timeline, "flat", "Fit the entire build in the timeline"
        )
        self.fit_build.setStyleSheet("padding:4px 6px;")
        controls = row(
            self.prev,
            self.now,
            self.slider,
            self.end,
            self.next,
            self.fit_build,
            self.recall,
            gap=6,
        )
        controls.setStretch(2, 1)
        timeline.addLayout(controls)
        # Review already has the complete answer list beside the timeline.
        self.recall.setHidden(compact)
        self.info = label("", "good")
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.info.setAlignment(Qt.AlignmentFlag.AlignCenter)
        timeline.addWidget(self.info)
        self.focus_cue = None
        self.canvas.inspected.connect(self.describe)
        self.canvas.picked.connect(self.jump)
        self.canvas.scrubbed.connect(self.jump_time)
        for key, control in [("Alt+Left", self.prev), ("Alt+Right", self.next)]:
            control.setToolTip(f"{control.toolTip()} ({key})")
            shortcut = QShortcut(QKeySequence(key), control)
            shortcut.activated.connect(control.click)
        self.escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self.slider)
        self.escape.activated.connect(self.clear_pin)
        self.escape.setEnabled(False)
        self.cues = []

    def zoom_to_height(self):
        sizes = self.splitter.preferred
        defaults = self.splitter.defaults
        factor = (sizes[0] / sum(sizes)) / (defaults[0] / sum(defaults))
        self.canvas.set_zoom(factor**1.65)
        if self.splitter.settings and self.splitter.settings.contains(self.fit_key):
            self.splitter.settings.remove(self.fit_key)

    def fit_timeline(self):
        self.canvas.set_zoom(1, True)
        if self.splitter.settings:
            self.splitter.settings.setValue(self.fit_key, True)
            self.splitter.settings.sync()

    def update_axis(self):
        self.markers.arrange()
        limit = self.canvas.pan_limit
        with QSignalBlocker(self.pan):
            self.pan.setRange(0, limit)
            self.pan.setPageStep(self.canvas.width())
            self.pan.setSingleStep(max(12, self.canvas.width() // 10))
            if limit:
                self.pan.setValue(round(self.canvas.pan_offset()))
        self.pan.setVisible(bool(limit))
        self.fit_build.setEnabled(bool(limit))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.overview is not None:
            self.arrange()

    def arrange(self):
        self.layout().setSpacing(6 if self.height() >= 450 else 2)
        self.info.setVisible(self.height() >= 425 or len(self.canvas.goals) < 2)
        expanded = self.height() >= 490
        self.canvas.set_ruler(expanded)

    def read_history(self):
        # A player can step through the catalog faster than an archive can
        # be read. Keep at most one worker and skip superseded selections.
        source = self.source
        if self.history_busy or source is None:
            return
        self.history_busy = True

        def read():
            try:
                rows = local_producers(*source)
            except (BadZipFile, OSError, ValueError, KeyError, AttributeError, IndexError):
                rows = []
            try:
                self.history_ready.emit(source, rows)
            except RuntimeError:
                # The user closed Review or the application while the file was being read.
                pass

        Thread(target=read, daemon=True).start()

    def restore_history(self, source, rows):
        self.history_busy = False
        if source != self.source:
            if self.source and not self.history_delay.isActive():
                self.read_history()
            return
        self.history_delay.stop()
        build = self.canvas.build
        self.history.load(build, self.canvas.pack, rows)
        self.history.highlight(self.canvas.t, self.production.losses)
        self.show_history(self.production.track)

    def history_header(self):
        panel = self.history_section
        width = panel.width()
        extra = max(0, panel.caption.font().pixelSize() - 11)
        caption = "PRODUCTION" if width < 263 + 16 * extra else "PRODUCTION HISTORY"
        panel.caption.setText(caption)
        label = "Group bases" if self.history.expanded else "Expand bases"
        self.bases.setAccessibleName(label)
        self.bases.setToolTip(label)
        self.bases.setText(
            label if width >= 225 else ("Group" if self.history.expanded else "Expand")
        )
        room = width - panel.caption.sizeHint().width() - self.bases.sizeHint().width() - 50
        panel.hint.setVisible(bool(panel.hint.text()) and room >= panel.hint.sizeHint().width())

    def show_history(self, track):
        detail = bool(self.history.rows)
        hint = ""
        if any(not r.complete_history for r in self.history.rows):
            hint = "Partial replay data"
        elif track and track.third_start is not None:
            hint = f"CC 3 starts {precise(track.third_start)}"
        self.history_section.hint.setText(hint)
        self.bases.setVisible(bool(self.history.bases))
        self.history_header()
        self.history_section.setVisible(detail)
        self.right.setVisible(detail or self.overview is not None)
        if self.overview is not None:
            self.order_section.setVisible(not detail)
            self.order_section.hint.setText(
                "Production unavailable" if track and not track.sheet else "Click an icon to jump"
            )

    def load(self, b, pack, settings, t=0, *, phases=(), inspect_only=False, at_target=False):
        self.history_delay.stop()
        self.source = None
        self.end_recall()
        self.clear_pin()
        self.focus_cue = None
        self.cues = b.visible
        self.recall.setEnabled(any(is_recall_step(cue) for cue in self.cues))
        self.times = [c.at for c in self.cues]
        track = counts_for(b)
        sheet = track and track.sheet
        self.units_section.hint.setText("Listed orders only" if sheet else "")
        self.units_section.setAccessibleName("Unit orders" if sheet else "Units alive")
        if self.practice is None:
            self.units_section.caption.setText("UNIT ORDERS" if sheet else "UNITS ALIVE")
        else:
            self.units_section.toggle.setText(
                ("▸  " if self.units_section.toggle.isChecked() else "▾  ")
                + self.units_section.accessibleName().upper()
            )
        self.unit_times = track.card_events(b.cutoff)[0] if track else {}
        self.production.load(pack, track, self.unit_times)
        self.production.setVisible(self.production.enabled)
        self.unit_scroll.verticalScrollBar().setValue(0)
        self.unit_scroll.setVisible(
            self.production.enabled
            and (self.practice is None or not self.units_section.toggle.isChecked())
        )
        self.units_section.setVisible(self.production.enabled)
        self.history.load(b, pack)
        self.show_history(track)
        if (
            track
            and b.track
            and not self.history.rows
            and self.folder
            and (source := local_source(self.folder, b))
        ):
            self.source = (*source, b.origin, b.track.pid, b.track.end)
            self.right.show()
            self.history_section.show()
            self.history_section.hint.setText("Reading production…")
            if self.overview is not None:
                self.order_section.hide()
            self.history_delay.start()
        self.lower.setVisible(bool(track or self.practice or self.overview))
        self.lower.fit()
        self.splitter.fit()
        if self.overview is not None:
            self.overview.pack = pack
        self.slider.marks = [round(c.at * 1000) for c in self.cues]
        self.end.setText(stamp(b.cutoff))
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
        ms = self.slider.benchmark if at_target and goal is not None else round(t * 1000)
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, b.cutoff * 1000)
            self.slider.setValue(ms)
        self.slider.update()
        self.render_time(self.slider.value())

    def render_time(self, ms):
        t = ms / 1000
        if self.focus_cue is not None and round(self.focus_cue.at * 1000) != ms:
            self.focus_cue = None
        self.canvas.seek(self.focus_cue.at if self.focus_cue else t)
        self.update_axis()
        if self.production.enabled:
            self.production.highlight(self.canvas.t)
            self.history.highlight(self.canvas.t, self.production.losses)
        if self.overview is not None:
            index = bisect_right(self.times, self.canvas.t) - 1
            if self.focus_cue is not None:
                index = next(i for i, c in enumerate(self.cues) if c is self.focus_cue)
            self.overview.highlight(index)
        self.now.setText(stamp(t + 0.0005))
        self.describe(self.canvas.hovered)
        self.changed.emit(t)

    def describe(self, hovered=None):
        ms = self.slider.value()
        if self.related and not hovered:
            self.describe_type(ms)
            return
        cue = (
            hovered
            or self.focus_cue
            or next((c for c in self.cues if round(c.at * 1000) >= ms), None)
        )
        if not cue:
            self.info.setToolTip("")
            text = (
                "End of opening" if ms == self.slider.maximum() else "No more actions before cutoff"
            )
            if self.production.enabled and ms != self.slider.maximum():
                text = "Hover a card to see timings   ·   Click to pin"
            self.info.setText(text)
            self.canvas.setAccessibleDescription(text)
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
        self.canvas.clear_hover()
        self.focus_cue = None
        ms = ceil(t * 1000 - 1e-8)
        if self.slider.value() == ms:
            self.render_time(ms)
        else:
            self.slider.setValue(ms)

    def jump(self, cue):
        self.canvas.clear_hover()
        self.focus_cue = cue
        ms = round(cue.at * 1000)
        if self.slider.value() == ms:
            self.render_time(ms)
        else:
            self.slider.setValue(ms)

    def step(self, d):
        ms = self.slider.value()
        if self.pinned and self.slider.related:
            marks = self.slider.related
            i = bisect_right(marks, ms) if d > 0 else bisect_left(marks, ms) - 1
            if 0 <= i < len(marks):
                self.jump_time(self.unit_times[self.pinned][i])
            return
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

    def inspect_producer(self, cue):
        self.canvas.related_cue = cue
        self.canvas.update()
        if not self.pinned:
            self.slider.related = (round(cue.at * 1000),) if cue else ()
            self.slider.update()
            self.describe(cue)

    def inspect_type(self, name):
        name = self.pinned or name
        if self.related == name:
            return
        if name:
            self.history.clear_hover()
        self.canvas.clear_hover()
        self.related = name
        self.canvas.unit_times = self.unit_times.get(name, ())
        self.slider.related = tuple(ceil(t * 1000 - 1e-8) for t in self.canvas.unit_times)
        self.canvas.update()
        self.slider.update()
        self.describe()

    def pin_type(self, name):
        self.pinned = "" if name == self.pinned else name
        self.escape.setEnabled(bool(self.pinned))
        self.production.pinned = self.pinned
        self.production.update()
        self.inspect_type(self.pinned)
        self.describe()

    def clear_pin(self):
        if self.related:
            self.pin_type("")

    def describe_type(self, ms):
        name = self.related
        marks = self.slider.related
        if self.production.track.sheet:
            kind = "order"
        elif name in ("Hellion", "Hellbat", "MULE"):
            kind = "appearance"
        else:
            kind = "completion"
        if not marks:
            text = f"{name}   ·   No recorded {kind}s in this opening"
        else:
            inspecting = self.canvas.hovered_time is not None
            if inspecting:
                ms = ceil(self.canvas.hovered_time * 1000 - 1e-8)
            i = bisect_left(marks, ms)
            if inspecting:
                when = "At"
            elif i == len(marks):
                when = "Last"
            else:
                when = "Now" if marks[i] == ms else "Next"
            i = min(i, len(marks) - 1)
            n = bisect_right(marks, marks[i]) - bisect_left(marks, marks[i])
            t = self.unit_times[name][i]
            text = f"{name}   ·   {len(marks)} {kind}{'s' if len(marks) != 1 else ''}   ·   {when} {precise(t)}"
            if n > 1:
                text += f"  ×{n}"
            if self.info.width() > 495:
                text += (
                    "   ·   ‹ › to step   ·   Esc to clear"
                    if self.pinned
                    else "   ·   Click to pin"
                )
        self.info.setText(text)
        self.info.setToolTip(text)
        self.canvas.setAccessibleDescription(text)

    def begin_recall(self):
        if self.drill or not self.cues or not self.recall.isEnabled():
            return
        self.clear_pin()
        self.drill = RecallDrill(self.cues, self.canvas.pack)
        self.drill.closed.connect(self.end_recall)
        self.drill.finished.connect(self.drill_finished)
        self.layout().addWidget(self.drill, 1, Qt.AlignmentFlag.AlignHCenter)
        self.splitter.hide()
        self.drill.show()
        self.drill.choices.setFocus()

    def end_recall(self, cue=None):
        if self.drill is None:
            return
        self.drill.hide()
        self.drill.deleteLater()
        self.drill = None
        self.splitter.show()
        if self.overview is not None:
            self.arrange()
        if cue is not None:
            self.jump(cue)
        self.recall.setFocus()
