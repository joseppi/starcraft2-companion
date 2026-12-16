import math
import re
from functools import partial
from threading import Thread
from time import perf_counter as monotonic

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QKeySequenceEdit,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QWidget,
)

from . import imports
from .geometry import TEXT_SIZES, WindowGeometry, text_size
from .getting_started import GuideSettings
from .icon_settings import IconSettings
from .model import (
    ADDONS,
    MATCHES,
    PARENTS,
    STRUCTURES,
    Cue,
    OverlayLayout,
    Settings,
    precise,
    seed,
    stamp,
)
from .overlay_preview import GameplayBackdrop, pin_settings
from .planning.spec import CC, MOVES
from .research import RESEARCH
from .timeline import CC_ACCENT, strip_factor
from .transforms import GAME_IMAGE, clamp, fit, read_view, write_view
from .version import VERSION
from .widgets import Preview, box, button, card, combo, desktop_style, label, row


class RowEditor(QPlainTextEdit):
    def canInsertFromMimeData(self, source):
        return source.hasHtml() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        if source.hasHtml():
            try:
                rows = imports.copied_table(source.html())
            except ValueError as exc:
                self.window().error.setText(str(exc))
                return
            if rows:
                self.insertPlainText(rows)
                return
        super().insertFromMimeData(source)


class ImportDialog(QDialog):
    finished_job = Signal(int, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Import opening")
        self.setAcceptDrops(True)
        self.resize(610, 448)
        self.generation = 0
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self.invalidate)
        self.finished_job.connect(self.done_job)
        self.finished.connect(self.invalidate)
        self.error = label("", "warn", True)
        self.submit = button("Review opening", self.start, "primary")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://lotv.spawningtool.com/build/50999/")
        self.file = QLineEdit()
        self.file.setReadOnly(True)
        self.file.setPlaceholderText("Drop a .SC2Replay here")
        self.text = RowEditor()
        self.text.setPlaceholderText(
            "14    0:17    Supply Depot\n15    0:39    Barracks\n19    1:26    Reaper, Orbital Command"
        )
        for index, title in enumerate(["Spawning Tool", "Local replay", "Paste rows"]):
            page = QWidget()
            col = box(page, 20, 14)
            if index == 0:
                col.addWidget(label("Paste a public build or match link", "head"))
                col.addWidget(self.url)
                col.addWidget(
                    label(
                        "Copied the table instead? Use Paste rows. Only timed actions are imported.",
                        "hint",
                        True,
                    )
                )
                col.addStretch()
                self.directory = label("https://lotv.spawningtool.com/build/", "good")
                self.directory.setTextInteractionFlags(
                    Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
                )
                col.addWidget(label("Browse Spawning Tool", "small"))
                self.copy_url = button("Copy URL", self.copy_directory)
                col.addLayout(row(self.directory, None, self.copy_url))
            elif index == 1:
                col.addWidget(label("Drop a replay anywhere in this window", "head"))
                col.addLayout(row(self.file, button("Browse…", self.browse)))
                col.addWidget(
                    label(
                        "Recommended for practice. Use the original tournament replay. "
                        "Gold targets appear only for reviewed openings.\n\n"
                        "Parsed on this computer. No upload. Legacy of the Void · Faster · Terran",
                        "hint",
                        True,
                    )
                )
                col.addStretch()
            else:
                col.addWidget(label("Copy the rows with timestamps from Spawning Tool.", "hint"))
                col.addWidget(self.text)
            self.tabs.addTab(page, title)
        self.tabs.setCurrentIndex(1)
        self.url.returnPressed.connect(lambda: self.start() if self.submit.isEnabled() else None)
        self.url.textChanged.connect(self.invalidate)
        self.file.textChanged.connect(self.invalidate)
        self.text.textChanged.connect(self.invalidate)
        outer = box(self, 22, 14)
        outer.addWidget(label("Import an opening", "title"))
        outer.addWidget(self.tabs)
        outer.addWidget(self.error)
        outer.addLayout(row(None, button("Cancel", self.reject, "flat"), self.submit))

    def copy_directory(self):
        QApplication.clipboard().setText(self.directory.text())
        self.copy_url.setText("Copied")
        QTimer.singleShot(1500, self.copy_url, lambda: self.copy_url.setText("Copy URL"))

    def invalidate(self, *args):
        self.generation += 1
        self.submit.setEnabled(True)
        self.error.clear()
        self.submit.setText("Review opening")

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select a replay", "", "SC2 replay (*.SC2Replay)"
        )
        if path:
            self.file.setText(path)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and e.mimeData().urls()[0].toLocalFile().lower().endswith(
            ".sc2replay"
        ):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.tabs.setCurrentIndex(1)
        self.file.setText(e.mimeData().urls()[0].toLocalFile())
        e.acceptProposedAction()

    def start(self):
        self.invalidate()
        job = self.generation
        fn, arg = [
            (imports.fetch, self.url.text()),
            (partial(imports.replay_path, folder=self.parent().service.folder), self.file.text()),
            (imports.paste, self.text.toPlainText()),
        ][self.tabs.currentIndex()]
        if not arg.strip():
            self.error.setText(
                [
                    "Paste a public Spawning Tool build or match link.",
                    "Drop a replay here or choose Browse.",
                    "Paste rows with timestamps, e.g. 14  0:17  Supply Depot.",
                ][self.tabs.currentIndex()]
            )
            return
        self.submit.setEnabled(False)
        self.submit.setText("Reading…")

        def run():
            result = []
            error = ""
            try:
                result = fn(arg)
            except ValueError as exc:
                error = str(exc).splitlines()[0][:200]
            except Exception:  # noqa: BLE001 - keep failed external parsers isolated from Qt
                error = "Could not read the source. Check the file or try pasting timed rows."
            try:
                self.finished_job.emit(job, result, error)
            except RuntimeError:
                pass

        Thread(target=run, daemon=True).start()

    def done_job(self, job, result, error):
        if job != self.generation:
            return
        self.invalidate()
        if error:
            self.error.setText(error)
            return
        self.choices = result
        self.accept()


class CueEditor(QDialog):
    def __init__(self, parent, cue, at):
        super().__init__(parent)
        self.setWindowTitle("Edit action" if cue else "Add action")
        self.original = cue
        self.initial_time = precise(cue.at if cue else at)
        self.time = QLineEdit(self.initial_time)
        self.supply = QLineEdit(str(cue.supply) if cue and cue.supply is not None else "")
        self.supply.setPlaceholderText("Optional")
        self.action = combo([])
        for name in (*STRUCTURES, *MOVES, *sorted(RESEARCH)):
            for building in PARENTS if name in (*ADDONS, *MOVES) else ("",):
                item = Cue(at=0, structure=name, parent=building)
                self.action.addItem(parent.host.pack.icon(item), item.label, (name, building))
                if cue and (cue.structure, cue.parent) == (name, building):
                    self.action.setCurrentIndex(self.action.count() - 1)
        if cue and not cue.resolved:
            self.action.setCurrentIndex(-1)
        self.identifier = QLineEdit(cue.parent_id if cue else "")
        self.identifier.setMaxLength(40)
        self.identifier.setPlaceholderText("Optional, e.g. #2")
        self.action.currentIndexChanged.connect(self.action_changed)
        self.action_changed()
        form = QFormLayout()
        form.addRow("Time (m:ss.xx)", self.time)
        form.addRow("Action", self.action)
        form.addRow("Parent ID", self.identifier)
        form.addRow("Supply", self.supply)
        outer = box(self, 18)
        outer.addLayout(form)
        self.error = label("", "warn")
        outer.addWidget(self.error)
        outer.addLayout(
            row(None, button("Cancel", self.reject), button("Apply", self.accept, "primary"))
        )

    def action_changed(self):
        data = self.action.currentData()
        self.identifier.setEnabled(bool(data and data[1]))

    def accept(self):
        text = self.time.text().strip()
        match = re.fullmatch(r"([0-9]{1,3}):([0-5][0-9](?:\.[0-9]{1,3})?)", text)
        if not match or int(match[1]) >= 600:
            self.error.setText("Enter a time like 2:58 or 2:57.86.")
            return
        supply = self.supply.text().strip()
        if supply and not re.fullmatch("[0-9]{1,3}", supply):
            self.error.setText("Use a supply from 0 to 999 or leave it blank.")
            return
        if not self.action.currentData():
            self.error.setText("Select an action.")
            return
        old = self.original
        name, parent = self.action.currentData()
        self.cue = Cue(
            at=old.at
            if old and text == self.initial_time
            else int(match[1]) * 60 + float(match[2]),
            structure=name,
            parent=parent,
            parent_id=self.identifier.text() if parent else "",
            supply=int(supply) if supply else None,
            enabled=old.enabled if old and old.resolved else True,
            warning=old.warning if old and old.resolved and name == old.structure else "",
        )
        super().accept()


class Review(QDialog):
    def __init__(self, parent, choices, key=None):
        super().__init__(parent)
        self.host = parent
        self.service = parent.service
        self.setWindowTitle("Review opening")
        self.setMinimumSize(980, 670)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.choices = [b.model_copy(deep=True) for b in choices]
        self.key = key
        self.original = choices[0] if key is not None else None
        self.players = combo(
            [
                f"{idx}  ·  {b.player or 'Terran'}"
                + (f" · Team {b.team}" if b.team is not None else "")
                + f" · {b.matchup}"
                for idx, b in enumerate(choices, 1)
            ]
        )
        for idx, b in enumerate(choices):
            full = self.players.itemText(idx)
            player = self.players.fontMetrics().elidedText(
                b.player or "Terran", Qt.ElideMiddle, 260
            )
            team = f"Team {b.team}   ·   " if b.team is not None else ""
            self.players.setItemText(idx, f"{idx + 1}   ·   {team}{player}   ·   {b.matchup}")
            self.players.setItemData(idx, full, Qt.ToolTipRole)
        if len(choices) <= 1:
            self.players.hide()
        self.players.setMaximumWidth(500)
        self.players.setAccessibleName("Terran player and team")
        self.players.view().setMinimumWidth(min(750, max(260, self.players.sizeHint().width())))
        self.drafts = {}
        self.index = None
        self.name = QLineEdit()
        self.name.setMaxLength(140)
        self.match = combo(MATCHES)
        self.cut = QLineEdit()
        self.cut.setFixedWidth(85)
        self.source = label("", "hint", True)
        self.table = QTableWidget(0, 5)
        self.table.setStyleSheet("QTableWidget::item:selected {color:#ebfffb;background:#234357;}")
        self.table.setHorizontalHeaderLabels(["Use", "Time", "Supply", "Action", "Parent"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        self.table.setIconSize(QSize(26, 26))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        for i, width in enumerate([44, 84, 64, 194, 114]):
            self.table.setColumnWidth(i, width)
        self.table.setFixedWidth(self.table.horizontalHeader().length() + 16)
        self.table.itemChanged.connect(self.update_preview)
        self.table.cellClicked.connect(self.seek)
        self.table.cellDoubleClicked.connect(lambda i, j: self.edit_action(i) if j else None)
        self.preview = Preview(
            True, overview=parent.pack, folder=self.service.folder, view="review"
        )
        self.count = label("", "hint", True)
        self.alert = label("", "warn", True)
        self.use_saved = False
        self.save = button("Save", self.persist, "primary")
        self.activate = button("Save && use as default", lambda: self.persist(True))
        outer = box(self, 22, 14)
        outer.addLayout(row(label("Review opening", "title"), None, self.players))
        outer.addWidget(self.source)
        outer.addLayout(
            row(
                label("Name", "hint"),
                self.name,
                label("Matchup", "hint"),
                self.match,
                label("Cutoff  m:ss", "hint"),
                self.cut,
            )
        )
        right, panel = card(16)
        panel.addWidget(self.preview, 1)
        panel.addWidget(
            label(
                "Click a row to preview its start. Rows at or after cutoff stay saved.",
                "hint",
                True,
            )
        )
        panel.addWidget(self.count)
        panel.addWidget(self.alert)
        right.setMinimumWidth(390)
        left = box()
        left.addWidget(self.table, 1)
        self.edit = button("Edit", lambda: self.edit_action(self.table.currentRow()))
        self.remove = button("Remove", self.remove_action)
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.add = button("+ Add action", self.edit_action)
        left.addLayout(row(self.add, self.edit, self.remove, None))
        content = row(left, right, gap=18)
        content.setStretch(1, 1)
        outer.addLayout(content, 1)
        self.copy = button("Save copy", lambda: self.persist(as_copy=True))
        if key is None:
            self.copy.hide()
        outer.addLayout(
            row(button("Cancel", self.reject, "flat"), None, self.copy, self.save, self.activate)
        )
        self.players.currentIndexChanged.connect(self.load)
        self.cut.textChanged.connect(self.update_preview)
        self.name.textChanged.connect(self.update_preview)
        self.loading = False
        self.load(0)
        self.geometry_memory = WindowGeometry(self, "review", QSize(1060, 670))

    def load(self, index):
        if self.index is not None:
            self.drafts[self.index] = (
                self.name.text(),
                self.cut.text(),
                self.match.currentText(),
                self.preview.slider.value(),
                self.table.verticalScrollBar().value(),
            )
        self.index = index
        self.loading = True
        b = self.build = self.choices[index]
        name, cut, match, ms, scroll = self.drafts.get(
            index,
            (
                b.name,
                stamp(b.cutoff),
                b.matchup,
                round(b.visible[0].at * 1000) if b.visible else 0,
                0,
            ),
        )
        self.players.setToolTip(self.players.currentData(Qt.ToolTipRole))
        self.name.setText(name)
        self.cut.setText(cut)
        self.match.setCurrentText(match)
        self.source.setText(
            "   ·   ".join(
                filter(
                    None,
                    [
                        b.source,
                        b.player
                        or ("Created by " + b.creator if b.creator else "Player unspecified"),
                        b.map_name,
                        b.version,
                        b.origin if b.source == "Spawning Tool" else "",
                    ],
                )
            )
        )
        self.populate()
        self.table.verticalScrollBar().setValue(scroll)
        self.loading = False
        self.update_preview()
        self.preview.slider.setValue(ms)

    def populate(self):
        b = self.build
        self.table.blockSignals(True)
        self.table.setRowCount(len(b.cues))
        for i, c in enumerate(b.cues):
            for j, text in enumerate(
                [
                    "",
                    precise(c.at),
                    str(c.supply) if c.supply is not None else "—",
                    c.structure,
                    f"{c.parent} {c.parent_id}".strip() or "—",
                ]
            ):
                cell = QTableWidgetItem(text)
                if j == 0:
                    cell.setCheckState(Qt.Checked if c.enabled else Qt.Unchecked)
                    if not c.resolved:
                        cell.setFlags(Qt.NoItemFlags)
                if j == 3:
                    cell.setIcon(self.host.pack.icon(c))
                cell.setToolTip(" · ".join(filter(None, [precise(c.at), c.label, c.warning])))
                self.table.setItem(i, j, cell)
        self.table.blockSignals(False)
        self.table.clearSelection()
        self.selection_changed()

    def selection_changed(self):
        selected = bool(self.table.selectedItems())
        self.edit.setEnabled(selected)
        self.remove.setEnabled(selected and self.table.rowCount() > 1)
        self.add.setEnabled(self.table.rowCount() < 3000)

    def edit_action(self, index=None):
        cues = self.build.cues
        editor = CueEditor(
            self, cues[index] if index is not None else None, self.preview.slider.value() / 1000
        )
        if editor.exec():
            if index is None:
                cues.append(editor.cue)
            else:
                cues[index] = editor.cue
            cues.sort(key=lambda c: c.at)
            self.refresh_actions(next(i for i, c in enumerate(cues) if c is editor.cue))
        editor.deleteLater()

    def remove_action(self):
        index = self.table.currentRow()
        if index >= 0 and len(self.build.cues) > 1:
            self.build.cues.pop(index)
            self.refresh_actions(min(index, len(self.build.cues) - 1))

    def refresh_actions(self, index):
        for i, cue in enumerate(self.build.cues):
            cue.order = i
        self.populate()
        self.table.setCurrentCell(index, 1)
        self.table.selectRow(index)
        self.update_preview()
        self.seek(index, 1)

    def seek(self, i, j):
        if j:
            cue = self.build.cues[i]
            if cue.enabled and cue.at < self.build.cutoff:
                self.preview.jump(cue)
            else:
                self.preview.slider.setValue(round(cue.at * 1000))

    def update_preview(self, *args):
        if self.loading:
            return
        b = self.build
        error = ""
        match = re.fullmatch(r"(\d{1,3}):([0-5]\d)", self.cut.text().strip())
        cutoff = int(match[1]) * 60 + int(match[2]) if match else 0
        if not 0 < cutoff < 36000:
            error = "Set cutoff between 0:01 and 599:59."
        else:
            b.cutoff = cutoff
        self.table.blockSignals(True)
        base = 1
        for i, c in enumerate(b.cues):
            c.enabled = self.table.item(i, 0).checkState() == Qt.Checked
            expansion = c.structure == CC and c.enabled and c.at < b.cutoff
            if c.structure == CC:
                base += int(expansion)
                self.table.item(i, 3).setText(f"{CC} #{base}" if expansion else CC)
            color = (
                "#ffbf78"
                if c.warning
                else "#8497b1"
                if not c.enabled or c.at >= b.cutoff
                else CC_ACCENT
                if expansion
                else "#e1eaf5"
            )
            for j in range(1, 5):
                self.table.item(i, j).setForeground(QColor(color))
        self.table.blockSignals(False)
        if not self.name.text().strip():
            error = "Give the opening a name."
        if not b.visible and not error:
            error = "Include an action before cutoff."
        warnings = {c.warning for c in b.cues if c.warning}
        unresolved = sum(not c.resolved for c in b.cues)
        self.count.setText(
            f"{len(b.visible)} enabled before cutoff   ·   {b.ignored} ignored   ·   {unresolved} unresolved\n{sum(not c.enabled for c in b.cues)} unchecked   ·   {sum(c.at >= b.cutoff for c in b.cues)} at or after cutoff"
        )
        try:
            self.preview.load(
                b, self.host.pack, self.service.settings, self.preview.slider.value() / 1000
            )
        except ValueError as exc:
            self.preview.info.setText("Choose fewer starts to preview this opening.")
            self.preview.setEnabled(False)
            error = str(exc)
        else:
            self.preview.setEnabled(True)
        renamed = False
        notice = ""
        if self.key is not None and self.service.named_openings(
            self.name.text(), b.player, exclude=self.key
        ):
            renamed = self.name.text().strip().casefold() != self.original.name.strip().casefold()
            notice = (
                "Another opening uses this name. Choose a different name or save a copy."
                if renamed
                else "This name is shared. Save updates only this opening."
            )
        self.alert.setText(
            error
            or "\n".join(
                filter(None, [notice, " · ".join(sorted(warnings)), self.host.pack.warning(b)])
            )
        )
        self.save.setEnabled(not error and not renamed)
        self.copy.setEnabled(not error)
        self.activate.setEnabled(not error and not renamed)

    def import_matches(self, b):
        with self.service.lock:
            by_name = {
                i: x
                for i, x in self.service.named_openings(b.name, b.player).items()
                if x.plan is None
            }
            by_source = {
                i: x
                for i, x in self.service.builds.items()
                if b.origin
                and x.plan is None
                and (b.origin, b.player, b.team) == (x.origin, x.player, x.team)
            }
        # A re-import can share its source with copies under other names.
        exact = {i: x for i, x in by_name.items() if i in by_source}
        return exact or by_name | by_source

    def persist(self, activate=False, as_copy=False):
        if not (self.copy if as_copy else self.save).isEnabled():
            return
        b = self.build.model_copy(deep=True)
        b.name = self.name.text().strip()
        b.matchup = self.match.currentText()
        key = self.key
        expected = self.original
        if as_copy:
            key = expected = None
        elif key is None and (matches := self.import_matches(b)):
            box_ = QMessageBox(self)
            box_.setWindowTitle("Duplicate opening")
            box_.setTextFormat(Qt.PlainText)
            copy = box_.addButton("Save copy", QMessageBox.AcceptRole)
            box_.setDefaultButton(copy)
            replace = None
            if len(matches) == 1:
                i, old = next(iter(matches.items()))
                box_.setText(f"Replace “{old.name}” or save a separate copy?")
                details = [old.player, old.matchup, old.source, f"Cutoff {stamp(old.cutoff)}"]
                if self.service.active == i:
                    details.append("Active opening")
                box_.setInformativeText("  ·  ".join(filter(None, details)))
                replace = box_.addButton("Replace", QMessageBox.DestructiveRole)
            else:
                box_.setText(f"{len(matches)} saved openings match this import.")
                box_.setInformativeText(
                    "Save a separate copy, or cancel and edit the intended opening in Library."
                )
            box_.addButton(QMessageBox.Cancel)
            box_.exec()
            if replace is not None and box_.clickedButton() == replace:
                key = i
                expected = old
                b.favorite = old.favorite
            elif box_.clickedButton() == copy:
                as_copy = True
            else:
                return
        if as_copy:
            with self.service.lock:
                names = {entry.name.casefold() for entry in self.service.builds.values()}
            if b.name.casefold() in names:
                stem = b.name[:124]
                suffix = " (copy)"
                number = 1
                while (stem + suffix).casefold() in names:
                    number += 1
                    suffix = f" (copy {number})"
                b.name = stem + suffix
        try:
            self.service.save(b, key, expected=expected)
        except (ValueError, KeyError) as exc:
            self.alert.setText(str(exc))
            return
        self.use_saved = activate
        self.accept()
        if activate:
            self.host.use_opening()


class Preferences(QDialog):
    TEST_SECONDS = 20

    def __init__(self, parent):
        super().__init__(parent)
        self.host = parent
        self.setWindowTitle("Settings")
        self.setWindowModality(Qt.WindowModal)
        self.memory = parent.geometry_memory.settings
        self.game_image = read_view(self.memory, GAME_IMAGE)
        self.preview_macro = False
        self.arranging = False
        self.backdrop = None
        self.pinned = False
        self.setMinimumWidth(595)
        s = parent.service.settings
        layout = box(self, 12, 8)
        self.tabs = QTabWidget()
        if parent.text_percent > 100:
            self.tabs.tabBar().setStyleSheet("QTabBar::tab {padding:10px 10px;}")
        if parent.screen().availableGeometry().height() < 810:
            self.tabs.setStyleSheet("""
                QSpinBox, QDoubleSpinBox, QKeySequenceEdit, QComboBox, QPushButton {
                    padding-top:3px; padding-bottom:3px;
                }
                QKeySequenceEdit QLineEdit { padding:0 6px; }
            """)
        layout.addWidget(self.tabs)
        customization = QWidget()
        checkbox_style = """
            QCheckBox::indicator {width:14px; height:14px; border:1px solid #6c8499; border-radius:4px; background:#142335;}
            QCheckBox::indicator:checked {background:#65dec9; border-color:#65dec9;}
            QCheckBox::indicator:hover {border-color:#eaf5ff;}
        """
        customization.setStyleSheet(checkbox_style)
        self.tabs.addTab(customization, "Customization")
        columns = box(customization, 10, 12, h=True)
        self.sections = QListWidget()
        self.sections.setAccessibleName("Customization sections")
        self.sections.addItems(["In-game overlay", "Macro cycles", "Loading screen"])
        self.sections.setFixedWidth(max(155, self.sections.sizeHintForColumn(0) + 18))
        self.sections.setCurrentRow(0)
        columns.addWidget(self.sections)
        self.pages = QStackedWidget()
        columns.addWidget(self.pages, 1)
        overlay, macro, loading = QWidget(), QWidget(), QWidget()
        for page in (overlay, macro, loading):
            self.pages.addWidget(page)
        self.sections.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(lambda _: self.stop_test())
        outer = box(overlay, 6, 8)
        self.options = {}

        def option(layout, key, title):
            field = QCheckBox(title)
            field.setChecked(getattr(s, key))
            layout.addWidget(field)
            self.options[key] = field

        option(outer, "strip_enabled", "Show build order in automatic practice")
        self.test = button(
            "Customize in-game overlay",
            self.toggle_test,
            "primary",
            "Show a 20-second ByuN sample with the current settings",
        )
        outer.addWidget(self.test)
        self.idle_text = "Move or resize the timing strip using ByuN’s opening. Macro cycles have their own layout."
        self.test_status = label(self.idle_text, "hint", True)
        self.test_status.setMaximumWidth(440)
        self.test_status.setMinimumHeight(3 * self.test_status.fontMetrics().lineSpacing())
        outer.addWidget(self.test_status)

        cycles = box(macro, 6, 8)
        option(cycles, "macro_enabled", "Enable Terran macro cycles")
        self.test_macro = button(
            "Customize macro cycle", lambda: self.toggle_test(macro=True), "primary"
        )
        cycles.addWidget(self.test_macro)
        cycles.addWidget(
            label(
                "Drag to move, resize from a corner or double-click to reset. Apply saves the layout.",
                "hint",
                True,
            )
        )
        timing = QFormLayout()
        timing.setSpacing(6)
        cycles.addLayout(timing)

        def seconds(title, minimum, maximum, value):
            field = QSpinBox()
            field.setAccessibleName(title)
            field.setRange(minimum, maximum)
            field.setValue(value)
            field.setSuffix(" s")
            field.setButtonSymbols(QAbstractSpinBox.NoButtons)
            field.lineEdit().setMinimumWidth(128)
            field.lineEdit().setTextMargins(10, 0, 0, 0)
            less = button("−", field.stepDown, tip="Decrease " + title.lower())
            more = button("+", field.stepUp, tip="Increase " + title.lower())
            for control in (less, more):
                control.setFixedWidth(40)
                control.setAutoRepeat(True)
            timing.addRow(title, row(field, less, more, gap=5))
            return field

        self.macro_interval = seconds("Repeat every", 10, 120, s.macro_interval)
        self.macro_duration = seconds("Duration", 4, 8, s.macro_duration)
        self.macro_screen, self.macro_fields = self.layout_controls(timing, s.macro_layout)
        alerts = row()
        option(alerts, "macro_pulse", "Pulse on appearance")
        option(alerts, "macro_sound", "Play sound")
        cycles.addLayout(alerts)
        cycles.addWidget(
            label(
                "Reminders start at the opening cutoff, even when the timing strip is hidden.",
                "hint",
                True,
            )
        )
        cycles.addStretch()

        picker = box(loading, 6, 12)
        option(picker, "loading_enabled", "Show opening picker during loading")
        picker.addWidget(
            label(
                "With the picker off, automatic practice still uses your Game Plan presets.",
                "hint",
                True,
            )
        )
        self.test_loading = button("Customize loading screen", self.open_loading_preview, "primary")
        picker.addWidget(self.test_loading)
        picker.addWidget(
            label(
                "Drag to move, resize from a corner or double-click to reset. Loading screen changes save immediately, even if you cancel Settings.",
                "hint",
                True,
            )
        )
        picker.addStretch()

        self.sections.addItem("Desktop")
        desktop = QWidget()
        self.pages.addWidget(desktop)
        controls = box(desktop, 6, 12)
        self.text_size = combo([])
        self.text_size.setAccessibleName("Desktop text size")
        for size in TEXT_SIZES:
            self.text_size.addItem("100% (default)" if size == 100 else f"{size}%", size)
        self.original_text_size = text_size(self.memory)
        self.text_size.setCurrentIndex(self.text_size.findData(self.original_text_size))
        controls.addLayout(row(label("Text size"), self.text_size, None))
        sample = QWidget()
        preview = box(sample, 0, 6)
        preview.addWidget(label("Opening library", "head"))
        preview.addWidget(label("Choose an opening to practice."))
        preview.addWidget(label("In-game overlays keep their own scale.", "hint"))
        controls.addWidget(sample)
        controls.addStretch()

        def preview_text():
            sample.setStyleSheet(desktop_style(self.text_size.currentData()))

        self.text_size.currentIndexChanged.connect(preview_text)
        preview_text()
        self.sample = seed()
        self.icon_delay = QTimer(self)
        self.icon_delay.setSingleShot(True)
        self.icon_delay.timeout.connect(self.refresh)
        form = QFormLayout()
        form.setSpacing(6)
        self.screen, self.fields = self.layout_controls(form, s, strip=True)
        outer.addLayout(form)
        shortcuts = QWidget()
        self.tabs.addTab(shortcuts, "Shortcuts")
        keys = box(shortcuts, 18, 12)
        form = QFormLayout()
        keys.addLayout(form)
        keys.addStretch()
        self.keys = []
        for title, key in zip(
            ("Start / pause / resume", "Reset manual", "Toggle visibility", "Loading picker"),
            s.shortcuts,
        ):
            w = QKeySequenceEdit()
            w.setMaximumSequenceLength(1)
            w.setKeySequence(key)
            self.keys.append(w)
            form.addRow(title, w)
        outer.addWidget(
            label(
                "Insets and speed use 1920 × 1080 pixels. If the strip is missing in SC2, try Options → Graphics → Windowed (Fullscreen).",
                "hint",
                True,
            )
        )
        self.warning = label("", "warn", True)
        self.warning.setMaximumWidth(550)
        outer.addStretch()
        layout.addWidget(self.warning)
        self.icon_page = IconSettings(parent)
        self.icon_page.setStyleSheet(checkbox_style)
        self.tabs.addTab(self.icon_page, "Icons")
        self.add_application_tab()
        self.guide_page = GuideSettings(parent)
        self.tabs.addTab(self.guide_page, "Getting Started")
        self.show_guide = self.guide_page.switch
        self.reset_guide = self.guide_page.reset
        self.icons = self.icon_page.folder
        self.rejected.connect(self.icon_page.finish)
        self.icons.textChanged.connect(lambda: self.icon_delay.start(250))
        # A repair can replace a damaged PNG without changing the selected folder.
        parent.game_icons.ready.connect(self.refresh)
        self.icon_page.upscale.toggled.connect(self.refresh)
        for field in (*self.fields.values(), *self.macro_fields.values(), self.macro_duration):
            field.valueChanged.connect(self.update_test)
        self.macro_screen.currentIndexChanged.connect(self.update_test)
        self.screen.currentIndexChanged.connect(self.update_test)
        self.refresh()
        self.tabs.currentChanged.connect(lambda _: self.stop_test())
        self.apply_button = button("Apply", self.apply, "primary")
        parent.game_icons.changed.connect(self.update_icon_action)
        self.update_icon_action()
        layout.addLayout(
            row(
                button("Restore defaults", self.defaults, "flat"),
                None,
                button("Cancel", self.reject),
                self.apply_button,
            )
        )

    def update_icon_action(self):
        game = self.host.game_icons
        self.apply_button.setEnabled(not (game.busy and game.manual))

    @staticmethod
    def layout_controls(form, s, *, strip=False):
        screen = combo(
            ["Follow game / primary display"] + [d.name() for d in QApplication.screens()]
        )
        if s.screen:
            screen.setCurrentText(s.screen)
        form.addRow("Display", screen)
        fields = {}
        specs = [
            ("scale", "Strip scale", 0.5, 2, 0.05),
            ("opacity", "Strip opacity", 0.2, 1, 0.05),
            ("right", "Strip right inset · px", 0, 1900, 1),
            ("bottom", "Strip bottom inset · px", 0, 1060, 1),
        ]
        if strip:
            specs.insert(2, ("speed", "Scroll speed · px/s", 3, 16, 0.5))
        for attr, title, lo, hi, step in specs:
            if not strip:
                title = title.replace("Strip ", "").capitalize()
            field = QSpinBox() if step == 1 else QDoubleSpinBox()
            field.setButtonSymbols(QAbstractSpinBox.NoButtons)
            # Some Windows Qt styles collapse the editor to 1 px without native arrows.
            field.lineEdit().setMinimumWidth(128)
            field.lineEdit().setTextMargins(10, 0, 0, 0)
            field.setAccessibleName(title)
            field.setRange(lo, hi)
            field.setSingleStep(step)
            field.setValue(getattr(s, attr))
            fields[attr] = field
            down = button("−", field.stepDown, tip="Decrease " + title)
            up = button("+", field.stepUp, tip="Increase " + title)
            for control in (down, up):
                control.setFixedWidth(40)
                control.setAutoRepeat(True)
            form.addRow(title, row(field, down, up, gap=5))
        return screen, fields

    def add_application_tab(self):
        pane = QWidget()
        self.tabs.addTab(pane, "App && updates")
        updates = self.host.updates
        body = box(pane, 18, 12)
        body.addWidget(label(f"SC2 Companion  ·  {VERSION}", "title"))
        self.auto_updates = QCheckBox("Check for updates at launch, at most once a day")
        self.auto_updates.setChecked(updates.automatic)
        body.addWidget(self.auto_updates)
        body.addWidget(
            label(
                "Checks GitHub for stable releases. Your builds stay on this PC. "
                "You choose when to download and install each version.",
                "hint",
                True,
            )
        )
        self.check_now = button("Check for updates", lambda: updates.check(manual=True))
        self.notes = button("What's new", lambda: updates.show_notes(self), "flat")
        self.download_update = button("Download update", updates.open_release, "primary")
        body.addLayout(row(self.check_now, self.notes, self.download_update, None))
        self.update_status = label("", "good", True)
        body.addWidget(self.update_status)
        updates.changed.connect(self.display_update)
        self.display_update()
        body.addSpacing(12)
        body.addWidget(label("Local data", "head"))
        body.addWidget(
            label(
                "Your library, settings, tournament cache and migration backups stay here "
                "when you replace the application folder.",
                "hint",
                True,
            )
        )
        self.folder_status = label("", "warn", True)
        body.addLayout(row(button("Open data folder", self.open_folder), None))
        body.addWidget(self.folder_status)
        check = self.host.service.menu_check
        self.menu_test = QCheckBox("Check SC2 menu signals for one match")
        self.was_enabled = check.enabled
        self.menu_test.setChecked(self.was_enabled)
        body.addWidget(self.menu_test)
        body.addWidget(
            label(
                "Open F10 and Options for a few seconds. Saves screen names and clock changes "
                "in menu-check.json on this PC. No player names or screenshots.",
                "hint",
                True,
            )
        )
        missing = self.host.service.missing_starters()
        self.add_starters = QCheckBox(
            "Add 1 missing starter opening"
            if len(missing) == 1
            else f"Add {len(missing)} missing starter openings"
        )
        self.add_starters.setVisible(bool(missing))
        self.add_starters.setToolTip("\n".join(b.name for b in missing))
        body.addWidget(self.add_starters)
        body.addStretch()
        body.addWidget(
            label(
                "Closing the main window keeps practice running in the system tray. "
                "Right-click the tray icon and choose Quit SC2 Companion before updating.",
                "hint",
                True,
            )
        )

    def open_folder(self):
        if not QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.host.service.folder.resolve()))
        ):
            self.folder_status.setText(str(self.host.service.folder))

    def display_update(self):
        updates = self.host.updates
        self.check_now.setEnabled(not updates.busy)
        self.download_update.setVisible(bool(updates.available))
        self.notes.setVisible(bool(updates.available))
        self.update_status.setText(updates.message)

    def refresh(self):
        self.icon_delay.stop()
        self.test_pack = self.host.game_icons.pack(
            self.icons.text().strip(), upscale=self.icon_page.upscale.isChecked()
        )
        self.icon_page.preview(self.test_pack)
        self.warning.setText(self.test_pack.warning())
        self.warning.setVisible(bool(self.warning.text()))
        self.update_test()

    def read_settings(self):
        return Settings(
            icons=self.icons.text(),
            macro_layout=OverlayLayout(
                screen=self.macro_screen.currentText() if self.macro_screen.currentIndex() else "",
                **{k: w.value() for k, w in self.macro_fields.items()},
            ),
            macro_interval=self.macro_interval.value(),
            macro_duration=self.macro_duration.value(),
            **{name: field.isChecked() for name, field in self.options.items()},
            screen=self.screen.currentText() if self.screen.currentIndex() else "",
            keys=tuple(w.keySequence().toString() for w in self.keys[:3]),
            companion_key=self.keys[3].keySequence().toString(),
            **{k: w.value() for k, w in self.fields.items()},
        )

    def open_loading_preview(self):
        if self.host.closing:
            return
        self.stop_test(restore=False)
        self.refresh()
        self.host.match_overlay.test(self)
        if self.host.match_overlay.testing:
            self.host.guide.complete("picker")

    def toggle_test(self, *, macro=False):
        if self.host.trial is self:
            self.stop_test()
            return
        if self.host.closing or self.host.trial:
            return
        self.host.match_overlay.stop_test()
        self.refresh()
        self.started = monotonic()
        self.arranging = False
        self.host.trial = self
        self.preview_macro = macro
        self.preview_notify = macro
        if macro:
            self.test_macro.setText("Stop preview")
            self.update_test()
            return
        self.test.setToolTip("Stop the test and return to normal practice")
        self.test_status.setText(
            "Click a layer to edit. Drag to move, pull a corner to resize or double-click to reset. Apply saves your layout."
        )
        self.update_test()
        if self.host.overlay.isVisible():
            self.host.guide.complete("overlay")

    def update_test(self, *args):
        if self.host.trial is not self:
            return
        self.draft = self.read_settings()
        self.host.current_plan = None
        self.host.next_bounds = 0
        if self.preview_macro:
            self.host.tick()
            return
        self.host.overlay.load(self.sample, self.test_pack, self.draft)
        self.host.overlay.setWindowOpacity(self.draft.opacity)
        self.host.tick()

    def placement_changed(self):
        return self.game_image != read_view(self.memory, GAME_IMAGE)

    def editing(self, layer):
        self.arranging = True
        if self.preview_macro:
            return
        self.test.setText("Stop test")
        self.test_status.setText(
            f"{layer}   ·   Drag to move, use the corners to resize or double-click to reset. Apply saves your layout."
        )

    def change_placement(self, rect, resizing):
        area = self.backdrop.rect()
        scale = self.draft.macro_layout.scale if self.preview_macro else self.draft.scale
        if resizing:
            scale = clamp(
                round(rect.width() / (self.backdrop.base_width * strip_factor(area)), 2), 0.5, 2
            )
        rect = fit(area, rect)
        right = round((area.right() - rect.right()) * 1920 / area.width())
        bottom = round((area.bottom() - rect.bottom()) * 1080 / area.height())
        self.set_placement(scale, right, bottom)

    def set_placement(self, scale, right, bottom):
        # Update the three controls as one edit. The current timeline and the
        # user's real practice clock continue without rebuilding the opening.
        for key, value in (("scale", scale), ("right", right), ("bottom", bottom)):
            field = (self.macro_fields if self.preview_macro else self.fields)[key]
            with QSignalBlocker(field):
                field.setValue(value)
        self.draft = self.read_settings()
        self.host.next_bounds = 0
        self.host.tick()

    def reset_placement(self):
        defaults = OverlayLayout()
        self.set_placement(defaults.scale, defaults.right, defaults.bottom)

    def desktop_preview(self):
        return (
            not self.host.native
            or self.isActiveWindow()
            or (self.backdrop is not None and self.backdrop.isActiveWindow())
        )

    def update_countdown(self, now):
        if self.preview_macro:
            return self.desktop_preview() or now - self.started < self.draft.macro_duration
        if self.arranging and self.desktop_preview():
            return True
        remaining = math.ceil(self.TEST_SECONDS - (now - self.started))
        if remaining <= 0:
            return False
        text = f"Stop test  ·  {remaining} s"
        if text != self.test.text():
            self.test.setText(text)
        return True

    def show_backdrop(self, rect):
        if rect is not None:
            if not self.backdrop:
                self.backdrop = GameplayBackdrop(self)
            if self.backdrop.geometry() != rect:
                self.backdrop.setGeometry(rect)
            if not self.backdrop.isVisible():
                self.backdrop.show()
                self.raise_()
        else:
            if self.backdrop:
                self.backdrop.hide()
            if self.pinned:
                pin_settings(self, False)
                self.pinned = False

    def above_strip(self):
        if self.backdrop and self.backdrop.isVisible() and not self.pinned:
            self.raise_()
            pin_settings(self, True)
            self.pinned = True

    def stop_test(self, *, restore=True):
        if self.host.trial is not self:
            return
        self.host.trial = None
        self.preview_macro = False
        self.test_macro.setText("Customize macro cycle")
        self.host.macro.hide()
        self.host.overlay.hide()
        self.show_backdrop(None)
        if self.backdrop:
            self.backdrop.dispose()
            self.backdrop = None
        self.host.current_plan = None
        self.host.next_bounds = 0
        self.arranging = False
        self.test.setText("Customize in-game overlay")
        self.test.setToolTip("Show a 20-second ByuN sample with the current settings")
        self.test_status.setText(self.idle_text)
        if restore:
            self.host.tick()

    def hideEvent(self, event):
        self.icon_delay.stop()
        self.stop_test()
        self.host.match_overlay.release_preview(self)
        super().hideEvent(event)

    def defaults(self):
        self.game_image = None
        if self.backdrop:
            self.backdrop.picture.restore()
        s = Settings()
        for name, field in self.options.items():
            field.setChecked(getattr(s, name))
        self.macro_interval.setValue(s.macro_interval)
        self.macro_duration.setValue(s.macro_duration)
        for attr, w in self.fields.items():
            w.setValue(getattr(s, attr))
        for w, k in zip(self.keys, s.shortcuts):
            w.setKeySequence(k)
        self.screen.setCurrentIndex(0)
        self.macro_screen.setCurrentIndex(0)
        for attr, field in self.macro_fields.items():
            field.setValue(getattr(s.macro_layout, attr))
        self.icons.clear()
        self.icon_page.automatic.setChecked(True)
        self.icon_page.upscale.setChecked(True)
        self.text_size.setCurrentIndex(self.text_size.findData(100))
        self.auto_updates.setChecked(True)
        self.add_starters.setChecked(False)

    def apply(self):
        old = self.host.service.settings
        try:
            self.stop_test()
            s = self.read_settings()
            if self.host.keys:
                self.host.keys.apply(s.shortcuts)
            self.host.service.configure(s, add_starters=self.add_starters.isChecked())
        except ValueError as exc:
            self.tabs.setCurrentIndex(0)
            self.warning.setText(str(exc))
            self.warning.show()
            if self.host.keys:
                try:
                    self.host.keys.restore(old)
                except ValueError:
                    pass
            return
        size = self.text_size.currentData()
        if size != text_size(self.memory):
            self.memory.setValue("desktop/textSize", size)
            self.memory.sync()
            self.host.set_text_size(size)
        write_view(self.memory, GAME_IMAGE, self.game_image)
        self.icon_page.finish(s.icons)
        self.host.updates.set_automatic(self.auto_updates.isChecked())
        if self.was_enabled != self.menu_test.isChecked():
            with self.host.service.lock:
                self.host.service.menu_check.set_enabled(self.menu_test.isChecked())
        self.host.game_icons.set_upscale(self.icon_page.upscale.isChecked())
        self.host.pack = self.host.game_icons.pack(s.icons)
        auto = self.icon_page.automatic.isChecked()
        enabled = auto and not self.host.game_icons.automatic
        self.host.game_icons.set_automatic(auto)
        if enabled:
            self.host.game_icons.check()
        guide = self.host.guide
        if self.reset_guide.isChecked():
            guide.reset()
        elif (old.right, old.bottom, old.scale) != (s.right, s.bottom, s.scale):
            guide.complete("placement")
        guide.enable(self.show_guide.isChecked())
        guide.refresh()
        self.host.issue = ""
        self.accept()
