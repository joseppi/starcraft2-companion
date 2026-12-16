"""A scrubber for recorded starts, confirmed completions and cumulative production."""

from bisect import bisect_right

from PySide6.QtCore import QRect, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..sidebar import OpeningTitle, PreviewSplit
from ..widgets import box, button, label, row
from .openings import FOCUS

LANES = (("Build", "#82c3ff"), ("Tech", "#d8adff"), ("Units", "#6ce0c7"))


def lane(step):
    if step.action == "Unit":
        return 2
    if step.action in {"Morph", "Upgrade"}:
        return 1
    return 0


def clock(frame):
    return stamp(frame / FPS)


def description(step):
    if step.action == "Relocate":
        return f"Lift {step.name}"
    if step.action == "Attach":
        return f"Attach {step.name}"
    return step.name + (f"  ×{step.count}" if step.count > 1 else "")


def timing(step):
    if step.ready:
        return clock(step.ready)
    return "Linked" if step.action == "Attach" else "Done"


class Track(QSlider):
    """Slider values are game loops, including when several events share a frame."""

    def __init__(self):
        super().__init__(Qt.Horizontal)
        self.setAccessibleName("Opening timeline in game loops")
        self.setMinimumHeight(98)
        self.setMaximumHeight(110)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setSingleStep(round(FPS))
        self.setPageStep(round(15 * FPS))
        self.steps = ()
        self.start = 54
        self.setRange(0, 0)

    def x_at(self, frame):
        return self.start + round((self.width() - self.start - 21) * frame / max(1, self.maximum()))

    def frame(self, x):
        pos = (x - self.start) / max(1, self.width() - self.start - 21)
        return round(max(0, min(1, pos)) * self.maximum())

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus()
            self.setValue(self.frame(event.position().x()))
            event.accept()

    def mouseMoveEvent(self, event):
        frame = self.frame(event.position().x())
        if event.buttons() & Qt.LeftButton:
            self.setValue(frame)
            return
        y = int(event.position().y() / 23)
        nearby = [
            s
            for s in self.steps
            if lane(s) == y and abs(self.x_at(s.frame) - event.position().x()) < 6
        ]
        self.setToolTip(
            "\n".join(f"{precise(s.frame / FPS)}  {description(s)}" for s in nearby) or clock(frame)
        )

    def paintEvent(self, event):
        with QPainter(self) as p:
            font = QFont(self.font())
            font.setPixelSize(12)
            p.setFont(font)
            for i, (name, color) in enumerate(LANES):
                p.setPen(QColor(color))
                p.drawText(QRect(0, i * 23, 50, 23), Qt.AlignVCenter | Qt.AlignLeft, name)
                p.fillRect(
                    self.start,
                    5 + i * 23,
                    self.x_at(self.maximum()) - self.start,
                    15,
                    QColor("#0c1724"),
                )
            if not self.maximum():
                return
            ends = self.x_at(self.maximum())
            every = 60 if ends - self.start > self.maximum() / FPS * 0.9 else 120
            if self.maximum() < 90 * FPS:
                every = 15
            for at in range(0, self.maximum(), round(every * FPS)):
                x = self.x_at(at)
                if ends - x < 43:
                    continue
                p.setPen(QColor("#304256"))
                p.drawLine(x, 2, x, 70)
                p.setPen(QColor("#99aec4"))
                p.drawText(QRect(x - 23, 72, 46, 19), Qt.AlignCenter, clock(at))
            p.setPen(QColor("#99aec4"))
            p.drawText(QRect(ends - 21, 72, 42, 19), Qt.AlignCenter, clock(self.maximum()))
            for step in self.steps:
                i = lane(step)
                x = self.x_at(step.frame)
                y = 23 * i + 5
                color = QColor(LANES[i][1])
                if step.frame > self.value():
                    color.setAlpha(133)
                if step.ready:
                    width = self.x_at(min(step.ready, self.maximum())) - x
                    shade = QColor(color)
                    shade.setAlpha(55)
                    p.fillRect(x, y + 5, width, 5, shade)
                p.fillRect(x - 1, y, 3, 15, color)
            x = self.x_at(self.value())
            p.fillRect(x - 1, 0, 2, 70, QColor("#f8fcff"))
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#f8fcff"))
            p.drawEllipse(x - 4, 0, 8, 8)
            if self.hasFocus():
                p.fillRect(self.start, 94, ends - self.start, 2, QColor("#69e3cb"))


class Table(QTableWidget):
    def __init__(self, caption, columns, stretch):
        super().__init__(0, len(columns))
        self.setAccessibleName(caption)
        self.setHorizontalHeaderLabels(columns)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(38)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.Stretch)
        self.horizontalHeader().setMinimumSectionSize(25)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setIconSize(QSize(29, 29))
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setMinimumSize(125, 110)
        self.setStyleSheet("""
            QTableWidget {background:#121d2b;alternate-background-color:#152334;selection-background-color:#204743;selection-color:#edfff9;}
            QTableWidget::item {border:0;padding:2px 4px;}
            QHeaderView::section {padding:5px 4px;color:#a6bad1;background:#1a293c;border:0;}
        """)

    def cell(self, i, j, text, *, tip="", color=None, icon=None):
        item = QTableWidgetItem(text)
        if icon:
            item.setIcon(icon)
        if color:
            item.setForeground(QColor(color))
        item.setToolTip(tip or text)
        self.setItem(i, j, item)
        return item


class ProductionTable(Table):
    def __init__(self):
        super().__init__("Completed units", ("Produced", "Qty", "First", "Latest"), 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = (
            self.width() < self.fontMetrics().horizontalAdvance("Warp Prism Qty First Latest") + 105
        )
        if self.isColumnHidden(3) != narrow:
            self.setColumnHidden(3, narrow)


class ReplayPreview(QWidget):
    def __init__(self, folder, view):
        super().__init__()
        self.recording = None
        self.art = None
        self.steps = []
        self.show_precision = False
        self.completions = {}
        self.track = Track()
        self.cursor = label("0:00", "clock")
        self.position = OpeningTitle("hint")
        self.units = button(
            "Unit events", self.fill, tip="Include individual army completions in the build order"
        )
        self.units.setCheckable(True)
        self.units.setStyleSheet("padding:4px 9px;")
        self.order = Table("Recorded build order", ("Time", "Supply", "Build order", "Ready"), 2)
        self.production = ProductionTable()
        self.order.horizontalHeaderItem(1).setToolTip(
            "≈ marks a nearby supply sample. Missing values are left blank."
        )
        self.order.horizontalHeaderItem(3).setToolTip(
            "Construction finish or landing. For a morph, research or unit, Time is the completion."
        )
        self.production.horizontalHeaderItem(0).setToolTip(
            "Cumulative production through the cursor, including units later lost or morphed."
        )
        self.production.horizontalHeaderItem(2).setToolTip(
            "Select a unit to go to its first completion."
        )
        self.production.horizontalHeaderItem(3).setToolTip(
            "Select this time to go to the last completion up to the cursor."
        )
        self.split = PreviewSplit(folder, "race-" + view, (62, 38), Qt.Horizontal)
        self.split.addWidget(self.order)
        self.split.addWidget(self.production)
        layout = box(self, gap=5)
        head = row(label("TIMELINE", "small"), self.cursor, self.position, self.units)
        head.setStretch(2, 1)
        layout.addLayout(head)
        layout.addWidget(self.track)
        layout.addWidget(self.split, 1)
        self.foot = OpeningTitle("hint")
        layout.addWidget(self.foot)
        self.track.valueChanged.connect(self.seek)
        self.order.currentCellChanged.connect(self.choose_step)
        self.production.cellClicked.connect(self.choose_unit)
        self.production.cellActivated.connect(self.choose_unit)

    def load(self, recording, art):
        if (
            self.recording
            and recording.card.id == self.recording.card.id
            and recording.steps == self.recording.steps
        ):
            # A rename or favorite changes only the card. Preserve the cursor,
            # selected row and scroll position while updating its metadata.
            self.recording = recording
            if self.art is not art:
                self.art = art
                position = self.order.verticalScrollBar().value()
                self.fill()
                self.order.verticalScrollBar().setValue(position)
            return
        self.recording = recording
        self.art = art
        self.completions = {}
        for s in recording.steps:
            if s.action == "Unit":
                self.completions.setdefault(s.name, []).extend([s.frame] * s.count)
        with QSignalBlocker(self.track):
            self.track.steps = recording.steps
            self.track.setRange(0, recording.card.end)
            self.track.setValue(min(FOCUS, recording.card.end))
            self.track.setEnabled(bool(recording.card.end))
            self.track.update()
        self.fill(scroll=False)

    def fill(self, *, scroll=True):
        if not self.recording:
            return
        table = self.order
        self.steps = [
            s for s in self.recording.steps if self.units.isChecked() or s.action != "Unit"
        ]
        seconds = {(clock(s.frame), s.name) for s in self.steps}
        self.show_precision = self.units.isChecked() or len(seconds) < len(self.steps)
        with QSignalBlocker(table):
            table.clearContents()
            table.setRowCount(len(self.steps))
            for i, s in enumerate(self.steps):
                detail = f"{precise(s.frame / FPS)}  {description(s)}"
                if s.ready:
                    detail += f"\n{'Lands' if s.action == 'Relocate' else 'Ready'} at {precise(s.ready / FPS)}"
                else:
                    detail += (
                        "\nRecorded completion"
                        if s.action != "Attach"
                        else "\nExisting add-on connected"
                    )
                supply = ""
                if s.supply is not None:
                    supply = ("≈" if s.sample != s.frame else "") + f"{s.supply:g}"
                    detail += f"\nSupply {s.supply:g} sampled at {precise(s.sample / FPS)}"
                # Completions a few loops apart can otherwise look like duplicates.
                time = precise(s.frame / FPS) if self.show_precision else clock(s.frame)
                table.cell(i, 0, time, tip=detail, color=LANES[lane(s)][1])
                table.cell(i, 1, supply, tip=detail, color="#a6bad1")
                table.cell(i, 2, description(s), icon=self.art.icon(s.name), tip=detail)
                table.cell(i, 3, timing(s), tip=detail, color="#b2c4db")
        self.fit()
        self.seek(self.track.value(), scroll=scroll)

    def choose_step(self, i, *args):
        if 0 <= i < len(self.steps):
            self.track.setValue(self.steps[i].frame)

    def choose_unit(self, i, j):
        times = self.completions[self.production.item(i, 0).text()]
        index = int(self.production.item(i, 1).text()) - 1 if j == 3 else 0
        self.track.setValue(times[index])

    def seek(self, frame, *, scroll=True):
        if not self.recording:
            return
        self.cursor.setText(clock(frame))
        self.cursor.setToolTip(f"{precise(frame / FPS)}  ·  loop {frame}")
        counts = self.recording.production(frame)
        n = sum(counts.values())
        self.position.setText(
            f"of {clock(self.recording.card.end)}   ·   {n} {'unit' if n == 1 else 'units'} produced"
        )
        self.position.setToolTip(self.position.text())
        current = bisect_right(self.steps, frame, key=lambda s: s.frame) - 1
        selected = self.order.currentRow()
        if 0 <= selected < len(self.steps) and self.steps[selected].frame == frame:
            current = selected
        with QSignalBlocker(self.order):
            if current >= 0 and scroll:
                self.order.setCurrentCell(current, 0)
                self.order.scrollToItem(
                    self.order.item(current, 0), QAbstractItemView.PositionAtCenter
                )
            else:
                self.order.clearSelection()
                self.order.setCurrentCell(-1, -1)
                self.order.scrollToTop()
        self.production.setRowCount(len(counts))
        for i, (name, n) in enumerate(counts.items()):
            times = self.completions[name]
            marks = sorted({1, 2, 4, 8, 12, 16, 24, 32, n})
            milestones = "\n".join(
                f"{k}  ·  {precise(times[k - 1] / FPS)}" for k in marks if k <= n
            )
            tip = f"{n} {name} produced by {clock(frame)}\n{milestones}"
            self.production.cell(i, 0, name, icon=self.art.icon(name), tip=tip)
            self.production.cell(i, 1, str(n), color="#69e3cb", tip=tip)
            self.production.cell(i, 2, clock(times[0]), color="#b2c4db", tip=tip)
            self.production.cell(
                i, 3, clock(times[n - 1]) if n > 1 else "—", color="#b2c4db", tip=tip
            )
        self.foot.setText(
            "≈ Sampled supply    ·    Counts include lost and morphed units."
            if self.recording.steps
            else "No opening events were recorded in this game."
        )
        self.foot.setToolTip(self.foot.text())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        metrics = self.order.fontMetrics()
        for table, column, text in (
            (self.order, 0, "0:00.00" if self.show_precision else "0:00"),
            (self.order, 1, "Supply"),
            (self.order, 3, "Linked"),
            (self.production, 1, "Qty"),
            (self.production, 2, "0:00"),
            (self.production, 3, "Latest"),
        ):
            table.setColumnWidth(column, metrics.horizontalAdvance(text) + 15)
