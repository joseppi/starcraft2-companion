"""Prepare one locally available replay side without blocking Play or starting SC2."""

from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QObject,
    QRunnable,
    QSignalBlocker,
    Qt,
    QThreadPool,
    QTime,
    Signal,
)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QSizePolicy,
    QTableView,
    QTimeEdit,
    QWidget,
)

from companion.model import stamp
from companion.opponents.sources import ShorterOpening, open_replay, prepare, sources
from companion.sidebar import OpeningTitle
from companion.widgets import Scrub, box, button, choose_replay, combo, label, row


class Result(QObject):
    done = Signal(object, str)


class Job(QRunnable):
    """The signal belongs to the job. Closing its dialog detaches the receiver."""

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.result = Result()
        self.discard = False

    def run(self):
        if self.discard:
            return
        try:
            value = self.fn()
        except ShorterOpening as exc:
            value, error = exc.seconds, str(exc)[:230]
        except Exception as exc:  # noqa: BLE001 - malformed files must never escape into Qt
            value, error = None, str(exc)[:230] or type(exc).__name__
        else:
            error = ""
        if not self.discard:
            self.result.done.emit(value, error)


class ReplayRows(QAbstractTableModel):
    """Render only visible games while typing, even with multiple local packs."""

    headings = ("Players", "Map", "Match", "Tournament")

    def __init__(self, parent):
        super().__init__(parent)
        self.source = None
        self.rows = []

    def search(self, source, query):
        if source is not self.source:
            self.source = source
            self.indexed = [(r, f"{r.title} {r.tournament}".casefold()) for r in source]
        words = query.casefold().split()
        self.beginResetModel()
        self.rows = (
            [r for r, text in self.indexed if all(word in text for word in words)]
            if words
            else source
        )
        self.endResetModel()
        return self.rows

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.rows)

    def columnCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.headings)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self.headings)
        ):
            return self.headings[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        game = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return (f"{game.player} vs {game.opponent}", game.arena, game.matchup, game.tournament)[
                index.column()
            ]
        if role == Qt.ItemDataRole.ToolTipRole:
            return f"{game.title}  ·  {game.tournament}  ·  {game.origin[:8]}"
        if role == Qt.ItemDataRole.ForegroundRole and not game.available:
            return QColor(Qt.GlobalColor.gray)
        return None


class ImportOpponent(QDialog):
    prepared = Signal(object)
    located = Signal(str, object)

    def __init__(self, catalog, parent):
        super().__init__(parent)
        self.catalog = catalog
        self.setWindowTitle("Opponent from replay")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(820, 610)
        self.setMinimumSize(620, 450)
        self.rows = []
        self.filtered = []
        self.loaded = None
        self.source = None
        self.map_file = None
        self.pending = ""
        self.failed_compile = False
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search by player, map, matchup or tournament")
        self.search.setAccessibleName("Search available Discover games")
        self.search.textChanged.connect(self.filter)
        self.pick_file = button("Open .SC2Replay…", self.browse)
        self.message = label("", "hint", True)
        self.count = label("", "hint")
        self.preview = QTableView()
        self.games = ReplayRows(self.preview)
        self.preview.setModel(self.games)
        self.preview.setAccessibleName("Discover replays")
        self.preview.setStyleSheet(
            "QTableView {border:0;background:transparent;outline:0;selection-background-color:#22384d;}"
            "QTableView::item {padding:2px 6px;border-bottom:1px solid #202f41;}"
        )
        self.preview.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.preview.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.ResizeToContents
        )
        self.preview.horizontalHeader().setResizeContentsPrecision(24)
        self.preview.verticalHeader().hide()
        self.preview.verticalHeader().setDefaultSectionSize(34)
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.preview.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setShowGrid(False)
        self.preview.selectionModel().selectionChanged.connect(self.selected)
        self.preview.activated.connect(lambda *_: self.open_current())
        self.inputs = QWidget()
        form = box(self.inputs, gap=8)
        self.arena = OpeningTitle("head")
        self.participant = combo([])
        self.participant.setAccessibleName("Opponent to reproduce")
        self.participant.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.participant.setMinimumWidth(150)
        self.participant.currentTextChanged.connect(self.participant.setToolTip)
        self.scrub = Scrub(Qt.Orientation.Horizontal)
        self.scrub.setMinimumWidth(88)
        self.scrub.setMinimumHeight(30)
        self.scrub.setAccessibleName("Opening duration in seconds")
        self.scrub.setToolTip("Drag to adjust the cutoff. Marks show when new unit types appear.")
        self.scrub.setPageStep(15)
        self.end = QTimeEdit()
        self.end.setDisplayFormat("m:ss")
        self.end.setAccessibleName("Replay opening end time")
        self.end.setMinimumTime(QTime(0, 0, 1))
        self.end.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.end.setMinimumWidth(64)
        self.scrub.valueChanged.connect(lambda t: self.end.setTime(QTime(0, 0).addSecs(t)))
        # Qt can collapse the styled editor to one pixel with NoButtons.
        self.end.setStyleSheet(
            "QTimeEdit {border:1px solid #314156;padding:7px;border-radius:7px;background:#192536}"
            "QTimeEdit::up-button,QTimeEdit::down-button {width:0;border:none;margin:0}"
        )
        self.choose_map = button("Choose map file…", self.browse_map)
        self.map_ready = label("Exact map available", "good")
        edition = row(self.arena, self.map_ready, self.choose_map)
        edition.setStretch(0, 1)
        form.addLayout(edition)
        controls = row(
            label("Play against", "hint"),
            self.participant,
            label("Through", "hint"),
            self.scrub,
            self.end,
        )
        controls.setStretch(1, 5)
        controls.setStretch(3, 3)
        form.addLayout(controls)
        self.army = OpeningTitle("hint")
        self.next_unit = button("", self.extend, "flat")
        self.next_unit.setAutoDefault(False)
        self.next_time = None
        lineup = row(self.army, self.next_unit)
        lineup.setStretch(0, 1)
        form.addLayout(lineup)
        self.end.timeChanged.connect(self.lineup)
        self.participant.currentIndexChanged.connect(self.lineup)
        self.inputs.hide()
        self.open_btn = button("Select game", self.open_current, "primary")
        self.make = button("Prepare opponent", self.compile, "primary")
        self.make.hide()
        cancel = button("Cancel", self.reject, "flat")
        for control in (cancel, self.pick_file, self.choose_map):
            control.setAutoDefault(False)
        content = box(self, 20, 12)
        content.addLayout(row(label("Opponent from replay", "title"), None, self.pick_file))
        content.addWidget(
            label(
                "Choose either participant for Companion Bot. Your opening sets your race.",
                "hint",
                True,
            )
        )
        content.addLayout(row(self.search, self.count))
        content.addWidget(self.preview, 1)
        content.addWidget(self.inputs)
        actions = row(self.message, cancel, self.open_btn, self.make)
        actions.setStretch(0, 1)
        content.addLayout(actions)
        self.open_btn.setDefault(True)
        self.start("list", lambda: sources(catalog), "Reading local Discover sources…")

    def start(self, task, fn, text):
        if self.pending:
            return
        self.pending = task
        self.message.setText(text)
        self.message.setToolTip("")
        self.message.setStyleSheet("")
        for w in (self.preview, self.search, self.pick_file, self.inputs, self.open_btn, self.make):
            w.setEnabled(False)
        self.job = Job(fn)
        self.job.result.done.connect(self.completed, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(self.job)

    def completed(self, value, error):
        task, self.pending = self.pending, ""
        self.failed_compile = task == "compile" and bool(error)
        self.job = None
        for w in (self.preview, self.search, self.pick_file, self.inputs, self.open_btn, self.make):
            w.setEnabled(True)
        self.open_btn.setEnabled(self.preview.currentIndex().isValid())
        if error:
            self.message.setStyleSheet("color:#ffc47d")
            self.message.setText(
                error if error.startswith("Unsupported ") else "Unsupported · " + error
            )
            self.message.setToolTip(error)
            if task == "compile" and type(value) is int:
                self.next_time = value
                self.make.setEnabled(False)
                self.next_unit.setText(f"Shorten to {stamp(value)}")
                self.next_unit.setToolTip(
                    "This shorter opening compiled. Review it before preparing."
                )
                self.next_unit.show()
            elif task == "compile" and "map" in error.casefold():
                self.choose_map.show()
                self.map_ready.hide()
            return
        if task == "list":
            self.rows = value
            self.filter()
            self.message.setText(
                "Double-click a game to choose a player."
                if self.rows
                else "No local games found. Open a replay file."
            )
        elif task == "open":
            value, local = value
            self.loaded = value
            self.map_file = None
            self.choose_map.setVisible(not local)
            self.map_ready.setVisible(local)
            self.choose_map.setText("Choose map file…")
            self.choose_map.setToolTip(
                "Optional. If the replay map is missing, choose its exact edition."
            )
            self.arena.setText(f"{value.arena}   ·   {value.game.release_string}")
            self.arena.setToolTip(self.arena.text())
            with QSignalBlocker(self.scrub):
                self.scrub.setRange(1, value.maximum)
            self.participant.clear()
            for pid, name, race in value.players:
                self.participant.addItem(f"P{pid}  ·  {name}  ·  {race}", pid)
            zero = QTime(0, 0)
            self.end.setMaximumTime(zero.addSecs(value.maximum))
            self.end.setTime(zero.addSecs(min(300, value.maximum)))
            self.lineup()
            self.message.setText(
                f"Both players started with 12 workers. Limit {stamp(value.maximum)}."
            )
            self.inputs.show()
            self.open_btn.hide()
            self.make.show()
            self.make.setDefault(True)
        elif task == "compile":
            if isinstance(self.source, Path):
                self.located.emit(self.loaded.digest, self.source)
            self.prepared.emit(value)
            self.accept()

    def lineup(self, *_):
        if not self.loaded or self.participant.currentIndex() < 0:
            return
        if self.failed_compile:
            self.failed_compile = False
            self.make.setEnabled(True)
            self.message.setText("Review the selected player and time before preparing.")
            self.message.setStyleSheet("")
            self.message.setToolTip("")
        seconds = QTime(0, 0).secsTo(self.end.time())
        pid = self.participant.currentData()
        with QSignalBlocker(self.scrub):
            self.scrub.setValue(seconds)
        first = {}
        for at, player, kind in self.loaded.army:
            if player == pid:
                first.setdefault(kind, at)
        self.scrub.marks = tuple(first.values())
        self.scrub.update()
        units, upcoming = self.loaded.army_at(pid, seconds)
        text = "  ·  ".join(f"{n} × {kind}" for kind, n in units)
        self.army.setText(text or "No army units yet")
        self.army.setToolTip(f"Completed by {stamp(seconds)} in this replay\n{self.army.text()}")
        self.next_unit.setVisible(bool(upcoming))
        self.next_time = None
        if upcoming:
            kind, self.next_time = upcoming
            self.next_unit.setText(f"Include {kind}  ·  {stamp(self.next_time)}")
            self.next_unit.setToolTip(f"Extend the opening through the first {kind}.")

    def extend(self):
        if self.next_time is not None:
            shortening = self.failed_compile
            self.end.setTime(QTime(0, 0).addSecs(self.next_time))
            if shortening:
                # The next product can be the one the compiler just rejected.
                self.next_unit.hide()

    def reset_choice(self):
        self.loaded = None
        self.map_file = None
        self.inputs.hide()
        self.make.hide()
        self.open_btn.show()
        self.open_btn.setDefault(True)

    def filter(self, *_):
        self.filtered = self.games.search(self.rows, self.search.text())
        count = len(self.filtered)
        self.count.setText("1 game" if count == 1 else f"{count:,} games")
        self.selected()

    def selected(self):
        if self.pending:
            return
        self.reset_choice()
        idx = self.preview.currentIndex().row()
        self.open_btn.setEnabled(idx >= 0)
        if idx >= 0 and idx < len(self.filtered) and not self.filtered[idx].available:
            self.message.setText(
                "This game has no local source. Get the pack in Discover or open the original replay."
            )
            self.open_btn.setEnabled(False)
        else:
            self.message.setText("Double-click a game to choose a player.")
        self.message.setStyleSheet("")

    def open_current(self):
        if self.pending:
            return
        row_index = self.preview.currentIndex().row()
        if 0 <= row_index < len(self.filtered) and self.filtered[row_index].available:
            self.read(self.filtered[row_index])

    def browse(self):
        path = choose_replay(self, "Open local replay")
        if path:
            self.read(Path(path))

    def browse_map(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Original map edition", "", "StarCraft II maps (*.SC2Map *.s2ma)"
        )
        if path:
            self.map_file = Path(path)
            self.choose_map.setText("Map selected")
            self.choose_map.setToolTip(self.map_file.name)
            self.message.setText("The selected map hash will be checked against this replay.")

    def read(self, source):
        self.reset_choice()
        self.source = source
        catalog = self.catalog

        def inspect():
            replay = open_replay(catalog, source)
            try:
                available = bool(catalog.map_data(replay.game.map_hash))
            except (OSError, ValueError):
                available = False
            return replay, available

        self.start(
            "open",
            inspect,
            "Checking the replay and both starting economies…",
        )

    def compile(self):
        if self.pending or not self.loaded:
            return
        seconds = QTime(0, 0).secsTo(self.end.time())
        args = self.catalog, self.loaded, self.participant.currentData(), seconds, self.map_file
        self.start(
            "compile", lambda: prepare(*args), "Checking production, map edition and both spawns…"
        )
