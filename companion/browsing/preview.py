"""Shared opening detail for Discover, Library and the read-only Play preview."""

from bisect import bisect_right

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..planning.reference import GAME5_DROP, GAME5_HASH
from ..sidebar import OpeningTitle, PreviewSplit
from ..widgets import art_scale, box, button, label, row
from .benchmarks import benchmark
from .engagements.presentation import clock as order_clock
from .opening_axis import Track, clock, opening_steps, time_text, upgrade_timing
from .opening_history import OpeningHistory, Roster

LANES = (("Build", "#82c3ff"), ("Tech", "#d8adff"), ("Units", "#6ce0c7"))


def lane(step):
    if step.action == "Unit":
        return 2
    if step.action in {"Morph", "Upgrade"}:
        return 1
    return 0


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


def context(recording):
    card = recording.card
    if e := card.engagement:
        items = []
        if early := e.opener:
            first = order_clock(early.order.frame)
            if early.second:
                items.append(f"Drops {first} and {order_clock(early.second.order.frame)}")
            else:
                items.append(f"Opener {first}")
        if e.first != e.order.frame:
            items.append(f"First order {order_clock(e.first)}")
        items.append(f"Ready {order_clock(e.order.ready)}")
        if e.first_loss:
            items.append(f"First loss {order_clock(e.first_loss)}")
        return "  ·  ".join(items)
    if card.origin == GAME5_HASH and card.pid == 1:
        return (
            f"Depart  {time_text(GAME5_DROP.depart)}   ·   Unload  {time_text(GAME5_DROP.unload)}"
        )
    if card.origin == GAME5_HASH and card.pid == 2:
        hatches = [s for s in recording.steps if s.name == "Hatchery" and s.action == "Build"]
        if len(hatches) >= 2 and hatches[1].ready:
            return f"Third Hatchery ready  {time_text(hatches[1].ready)}"
    return ""


def goal_text(goal):
    if goal.label in {"Ready", "Group orders"}:
        force = " + ".join(f"{n} {name}{'s' if n != 1 else ''}" for name, n in goal.counts)
        return f"{force}   ·   {goal.caption}"
    force = "   ".join(f"{name} ×{n}" for name, n in goal.counts)
    return f"{force}   ·   {goal.caption}" if force else goal.caption


class Table(QTableWidget):
    def __init__(self, caption, columns, stretch):
        super().__init__(0, len(columns))
        self.setAccessibleName(caption)
        self.setHorizontalHeaderLabels(columns)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(38)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setMinimumSectionSize(25)
        self.horizontalHeader().setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.horizontalHeader().setHighlightSections(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setIconSize(QSize(29, 29))
        self.setShowGrid(False)
        self.setAlternatingRowColors(True)
        self.setMinimumSize(125, 80)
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
    def __init__(self, folder, view, *, later_order=None):
        super().__init__()
        self.later_order = later_order
        self.recording = None
        self.timeline = None
        self.art = None
        self.steps = []
        self.show_precision = False
        self.completions = {}
        self.track = Track()
        self.cursor = label("0:00", "clock")
        self.position = label("", "hint")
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
            "Confirmed completion or landing. Done means only the completion was recorded."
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
        self.production.setColumnHidden(3, True)
        self.split = PreviewSplit(folder, "race-" + view, (62, 38), Qt.Orientation.Horizontal)
        self.split.addWidget(self.order)
        self.split.addWidget(self.production)
        self.production.hide()

        self.axis_title = label("Opening timeline", "head")
        self.axis_title.setMinimumWidth(1)
        self.cursor.setStyleSheet("color:#84eed8;")
        self.context = OpeningTitle("hint")
        self.target = button("", self.jump)
        self.target.setMinimumWidth(65)
        self.target.setEnabled(False)
        head = row(self.axis_title, self.cursor, self.position, self.context, self.target)
        head.setStretch(3, 1)
        top = QFrame()
        top.setObjectName("card")
        inside = box(top, pad=9, gap=5)
        inside.addLayout(head)
        inside.addWidget(self.track, 1)
        self.axis_panel = top

        self.stack = QStackedWidget()
        self.tabs = QFrame()
        self.tabs.setObjectName("card")
        self.production_tab = button("Production", lambda: self.stack.setCurrentIndex(0))
        self.order_tab = button("Build order", lambda: self.stack.setCurrentIndex(1))
        choices = box(self.tabs, pad=6, gap=2, h=True)
        for tab in (self.production_tab, self.order_tab):
            tab.setAutoExclusive(True)
            tab.setCheckable(True)
            tab.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            tab.setStyleSheet("""
                QPushButton {padding:4px 3px; background:transparent; color:#b5cbe0; border-color:transparent;}
                QPushButton:checked {color:#8bf1dc; background:#1b403f; border-color:#356262;}
                QPushButton:hover, QPushButton:focus {border-color:#72b6ba;}
            """)
            tab.setMaximumHeight(44)
            choices.addWidget(tab, 1)
        self.production_tab.setChecked(True)

        self.roster = Roster()
        self.stock_label = label("Units alive")
        self.stock_label.setStyleSheet("font-weight:600;")
        self.stock_time = label("", "good")
        self.stock_time.setStyleSheet("font-family:'Consolas';")
        self.stock = QFrame()
        self.stock.setObjectName("previewSection")
        inside = box(self.stock, pad=4, gap=8, h=True)
        names = box(gap=1)
        names.addStretch()
        names.addWidget(self.stock_label)
        names.addWidget(self.stock_time)
        names.addStretch()
        inside.addSpacing(3)
        inside.addLayout(names)
        inside.addWidget(self.roster, 1)
        self.middle = row(self.tabs, self.stock)
        self.middle.setStretch(0, 3)
        self.middle.setStretch(1, 1)

        self.history = OpeningHistory()
        self.expand = button("Expand bases", self.history.toggle_bases, "flat")
        self.expand.setStyleSheet("color:#68e4ce; padding:3px 5px;")
        self.history.bases_changed.connect(
            lambda expanded: self.expand.setText("Collapse bases" if expanded else "Expand bases")
        )
        self.history.picked.connect(self.track.setValue)
        self.reason = OpeningTitle("hint")
        panel = QFrame()
        panel.setObjectName("previewSection")
        inside = box(panel, pad=8, gap=6)
        heading = row(label("Production history", "head"), self.reason, self.expand)
        heading.setStretch(1, 1)
        inside.addLayout(heading)
        inside.addWidget(self.history, 1)
        self.stack.addWidget(panel)

        self.foot = OpeningTitle("hint")
        self.totals = button(
            "Unit totals", tip="Show totals with first and latest completion times"
        )
        self.totals.setCheckable(True)
        self.totals.setStyleSheet("padding:4px 9px;")
        self.totals.toggled.connect(self.production.setVisible)
        self.totals.toggled.connect(self.split.fit)
        details = QFrame()
        details.setObjectName("previewSection")
        inside = box(details, pad=7, gap=5)
        inside.addWidget(self.split, 1)
        bottom = row(self.foot, self.units, self.totals)
        bottom.setStretch(0, 1)
        inside.addLayout(bottom)
        self.stack.addWidget(details)
        layout = box(self, gap=10)
        layout.addWidget(top, 1)
        layout.addLayout(self.middle)
        layout.addWidget(self.stack, 1)
        self.track.valueChanged.connect(self.seek)
        self.order.currentCellChanged.connect(self.choose_step)
        self.production.cellClicked.connect(self.choose_unit)
        self.production.cellActivated.connect(self.choose_unit)

    def jump(self):
        if self.goal.frame <= self.track.maximum():
            self.track.setValue(self.goal.frame)
        elif self.later_order:
            self.later_order(self.goal.frame)

    def load(self, recording, art, timeline=None):
        card = recording.card
        same = (
            self.recording
            and self.recording.card.id == card.id
            and self.recording.card.end == card.end
            and self.recording.card.engagement == card.engagement
            and self.recording.card.estimate == card.estimate
            and self.recording.steps == recording.steps
        )
        if timeline and (timeline.id != card.id or timeline.end < card.end):
            timeline = None
        if same and timeline is None:
            timeline = self.timeline
        self.recording = recording
        if same and self.art is art and self.timeline is timeline:
            return
        position = self.order.verticalScrollBar().value() if same else 0
        self.art, self.timeline = art, timeline
        self.goal = benchmark(recording)
        self.late = self.goal.frame > card.end
        self.target.setEnabled(bool(card.end and (not self.late or self.later_order)))
        self.cursor.setMinimumWidth(self.cursor.fontMetrics().horizontalAdvance("0:00.00"))
        self.position.setText("/ " + clock(card.end))
        self.full_context = context(recording)
        self.context.setToolTip(self.full_context)
        self.context.setStyleSheet("color:#ffa99e;" if card.race == "Zerg" else "color:#89cbff;")
        self.target.setStyleSheet(
            "padding:4px 9px; color:#ffc0ba; background:#422630; border-color:#823945;"
            if card.race == "Zerg"
            else "padding:4px 9px; color:#ffd377; background:#392e1e; border-color:#6a5632;"
        )
        self.stock_label.setText("Units alive" if timeline else "Produced")
        self.stock_label.setToolTip(
            "Living units at the cursor. Red marks recent losses to the opponent."
            if timeline
            else "Only completed units are available. Survivor counts require replay history."
        )
        self.roster.setAccessibleName(self.stock_label.text())
        self.completions = {}
        self.last_counts = None
        for step in recording.steps:
            if step.action in {"Unit", "Overlord"}:
                self.completions.setdefault(step.name, []).extend(
                    [step.ready or step.frame] * step.count
                )
        for times in self.completions.values():
            times.sort()
        self.events = opening_steps(recording)
        if not same:
            self.production_tab.click()
            if self.history.expanded:
                self.history.toggle_bases()
        self.history.load(recording, art, timeline)
        with QSignalBlocker(self.track):
            self.track.setRange(0, card.end)
            self.track.setEnabled(bool(card.end))
            if not same:
                self.track.setValue(min(card.end, self.goal.frame))
            self.track.load(
                self.events,
                art,
                self.goal.frame,
                timeline.losses if timeline else (),
                reviewed_orders=(card.origin, card.pid) == (GAME5_HASH, 2),
                research=card.research,
            )
        self.fill(scroll=bool(same))
        self.order.verticalScrollBar().setValue(position)

    def fill(self, *, scroll=True):
        if not self.recording:
            return
        table = self.order
        self.steps = [
            s
            for s in self.events
            if self.units.isChecked() or s.action != "Unit" or s.name == "Queen"
        ]
        seconds = {(clock(s.frame), s.name) for s in self.steps}
        self.show_precision = self.units.isChecked() or len(seconds) < len(self.steps)
        with QSignalBlocker(table):
            table.clearContents()
            table.setRowCount(len(self.steps))
            for i, s in enumerate(self.steps):
                detail = f"{time_text(s.frame)}  {description(s)}"
                if s.action == "Upgrade" and not s.ready:
                    detail = f"{description(s)}\n{upgrade_timing(s.name, s.frame, self.recording.card.research)}"
                elif s.ready:
                    detail += f"\n{'Lands' if s.action == 'Relocate' else 'Ready'} at {time_text(s.ready)}"
                else:
                    detail += (
                        "\nRecorded completion"
                        if s.action != "Attach"
                        else "\nExisting add-on connected"
                    )
                supply = ""
                if s.supply is not None:
                    supply = ("≈" if s.sample != s.frame else "") + f"{s.supply:g}"
                    detail += f"\nSupply {s.supply:g} sampled at {time_text(s.sample)}"
                # Completions a few loops apart can otherwise look like duplicates.
                time = time_text(s.frame) if self.show_precision else clock(s.frame)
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
        value = time_text(frame)
        self.cursor.setText(value if "." in value else value + ".00")
        self.stock_time.setText(self.cursor.text())
        self.cursor.setToolTip(f"{time_text(frame)}  ·  loop {frame}")
        counts = {
            name: n for name, times in self.completions.items() if (n := bisect_right(times, frame))
        }
        if self.timeline:
            units = tuple((u.kind, u.count, u.lost) for u in self.timeline.at(frame).units)
        else:
            units = tuple((name, n, 0) for name, n in counts.items())
        self.roster.show_units(self.art, units)
        self.history.seek(frame, units)
        self.expand.setVisible(self.history.bases > 0)
        self.history_caption()
        current = bisect_right(self.steps, frame, key=lambda s: s.frame) - 1
        selected = self.order.currentRow()
        if 0 <= selected < len(self.steps) and self.steps[selected].frame == frame:
            current = selected
        with QSignalBlocker(self.order):
            if current >= 0 and scroll:
                self.order.setCurrentCell(current, 0)
                self.order.scrollToItem(
                    self.order.item(current, 0), QAbstractItemView.ScrollHint.PositionAtCenter
                )
            else:
                self.order.clearSelection()
                self.order.setCurrentCell(-1, -1)
                self.order.scrollToTop()
        if self.last_counts == counts:
            return
        self.last_counts = counts
        self.production.setRowCount(len(counts))
        for i, (name, n) in enumerate(counts.items()):
            times = self.completions[name]
            marks = sorted({1, 2, 4, 8, 12, 16, 24, 32, n})
            milestones = "\n".join(f"{k}  ·  {time_text(times[k - 1])}" for k in marks if k <= n)
            tip = f"{n} {name} completed\n{milestones}"
            self.production.cell(i, 0, name, icon=self.art.icon(name), tip=tip)
            self.production.cell(i, 1, str(n), color="#69e3cb", tip=tip)
            self.production.cell(i, 2, clock(times[0]), color="#b2c4db", tip=tip)
            self.production.cell(
                i, 3, clock(times[n - 1]) if n > 1 else "—", color="#b2c4db", tip=tip
            )

    def history_caption(self):
        full = self.history.explanation()
        text = full
        if self.width() < 660:
            if not self.history.evidence:
                text = "Grouped by unit · No producer IDs"
            elif self.history.frame > self.history.through:
                text = f"Grouped after {clock(self.history.through)}"
            else:
                text = self.history.evidence
        self.reason.setText(text)
        self.reason.setToolTip(full)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def fit(self):
        compact = self.width() < 660
        # Leave most of the opening for production, including when a tall
        # screen has room for a fourth or fifth timeline lane.
        scale = max(1, min(art_scale(self), self.height() / 760, self.width() / 980))
        self.axis_panel.setMaximumHeight(round(254 + 350 * (scale - 1)))
        for table in (self.order, self.production):
            icon = round(29 * scale)
            table.setIconSize(QSize(icon, icon))
            table.verticalHeader().setDefaultSectionSize(round(38 * scale))
        self.axis_title.setText("Timeline" if compact else "Opening timeline")
        self.axis_title.setVisible(self.width() >= 405)
        self.position.setVisible(self.width() >= 475)
        tab_size = max(self.production_tab.sizeHint().width(), self.order_tab.sizeHint().width())
        self.tabs.setMaximumWidth(
            min(round(303 * scale), max(tab_size * 2 + 20, 188, round(self.width() * 0.34)))
        )
        for tab in (self.production_tab, self.order_tab):
            tab.setMaximumHeight(round(44 * scale))
        height = 62 if self.height() < 560 else round(72 * scale)
        self.stock.setFixedHeight(height)
        self.tabs.setFixedHeight(height)
        if self.recording:
            suffix = " in replay  ›" if self.late and self.later_order else ""
            self.target.setText(self.goal.caption + suffix)
            full = goal_text(self.goal) + suffix
            available = (
                self.width()
                - 70
                - sum(
                    w.sizeHint().width()
                    for w in (self.axis_title, self.cursor, self.position)
                    if not w.isHidden()
                )
            )
            if self.target.fontMetrics().horizontalAdvance(full) + 35 < available:
                self.target.setText(full)
            action = "Click to jump to this time."
            if self.late:
                action = "This order is beyond the opening timeline."
                if self.later_order:
                    action += " Click to view it in the full replay."
            self.target.setToolTip(f"{full}\n{self.goal.hint}\n{action}")
            # Fit whole observations in the space beside the army order.
            # Keep both times of a split drop together at every width.
            room = available - self.target.sizeHint().width()
            caption = self.full_context
            while caption and self.context.fontMetrics().horizontalAdvance(caption) >= room:
                caption = caption.rpartition("  ·  ")[0]
            self.context.setText(caption)
            self.context.setVisible(bool(caption))
            self.history_caption()
            note = "≈ Sampled supply    ·    Done marks a recorded completion."
            if not self.recording.steps:
                note = "No opening events were recorded in this game."
            self.foot.setText(note.split("    ·")[0] if compact else note)
            self.foot.setToolTip(note)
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
