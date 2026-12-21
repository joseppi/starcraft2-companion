"""Play a private match without changing Library, Discover or Game Plan selections."""

from dataclasses import replace
from functools import partial
from pathlib import Path
from random import shuffle
from time import perf_counter as now

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QFileDialog,
    QHeaderView,
    QMessageBox,
    QSizePolicy,
    QTableWidget,
    QWidget,
)

from companion.map_depot import LADDER, cache_file
from companion.map_preview import render
from companion.model import seed, stamp
from companion.opponents.tickets import MapUnavailable, ordered
from companion.sidebar import OpeningTitle
from companion.timeline import Timeline
from companion.widgets import (
    Toggle,
    art_scale,
    box,
    button,
    card,
    choose_replay,
    fit_ticket_page,
    label,
    row,
)

from . import bot_runtime, client, profiles, queenbot, replay_match, shared, spectate
from .arena import Arena
from .choices import CYCLONE_NOTE, adaptive_card, describe, summary, timing_warning
from .client import SUPPORTED_BUILD, MatchSpec, documents, ensure_idle, locate, map_bytes
from .guidance import Guidance
from .hud import PracticeHud, game_area, show_game
from .importer import ImportOpponent
from .jobs import Latest
from .map_routes import MapReader
from .roster import Catalog, Originals, ReadOnlyTickets, Roster
from .runner import Worker
from .session import Opening, PlaySession, Replay
from .setup import CustomPane, ReplayPane, Terrain, divider, participant, segmented
from .ticket_art import PlayArt, symbol
from .timing import clock_text, coaching_build, difference
from .trainer import MILESTONES, Attempt
from .training_view import CoachingOptions, MatchControls, TrainingPanel

LOADING = (
    "Loading map",
    "Starting SC2",
    "Starting QueenBot",
    "Starting opponent",
    "Joined",
    "Restarting",
)


def opening_summary(result):
    """End-of-match production only. Move fidelity needs a private replay test."""
    if not result:
        return "Start a fresh match or change the opponent."
    count = f"{result.completed}/{result.steps} steps"
    if result.handoff is None:
        return f"Opponent · {count} observed by {clock_text(result.loop)}"
    if result.completed < result.steps:
        return f"Opponent switched early at {clock_text(result.handoff)} · {count} complete"
    return f"Opponent · {count} complete · Normal play from {clock_text(result.handoff)}"


class Practice(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.build = seed()
        self.icons = []
        self.worker = None
        self.paused_clock = None
        self.hud = PracticeHud(host, self.build)
        self.training = None
        self.guidance = Guidance(None)
        self.attempt = 0
        self.close_after = False
        self.error = ""
        self.stage = ""
        self.started = 0
        self.starts = {}
        self.latest = None
        self.ready = False
        self.setAccessibleName("Offline practice")

        self.state = PlaySession()
        self.catalog = Catalog(
            host.service.folder, queenbot.PROJECT / "local/replay-opponents", SUPPORTED_BUILD
        )
        self.originals = Originals(self.catalog)
        self.provider = ReadOnlyTickets()
        self.roster = Roster()
        self.tickets = {}
        self.direct = {}
        self.builds = {}
        self.ticket = None
        self.revision = None
        self.index_job = Latest(self)
        self.prepare_job = Latest(self)
        self.library_job = Latest(self)
        self.preview_job = Latest(self)
        self.map_reader = MapReader()
        self.shorter = None
        self.missing = None
        self.art = None
        self._selected = None
        self.recorded = {}
        self.differences = {}
        self._first_read = True
        self._initial_map = True
        self._setup()
        self._coaching()
        self._connect()
        self.refresh()

    def _setup(self):
        self.custom = CustomPane()
        self.replay = ReplayPane()
        self.custom_tab = button("Custom Match")
        self.replay_tab = button("From Replay")
        self.custom_tab.setIcon(symbol("custom"))
        self.replay_tab.setIcon(symbol("replay"))
        for control in (self.custom_tab, self.replay_tab):
            control.setMinimumHeight(33)
            control.setMinimumWidth(140)
        self.tabs = segmented(self.custom_tab, self.replay_tab)
        self.custom_tab.setChecked(True)
        self.library, self.enemies = self.custom.library, self.custom.enemies
        self.you, self.enemy = self.custom.you, self.custom.enemy
        self.builtin, self.replays = self.custom.builtin, self.custom.bot
        self.level, self.race = self.custom.level, self.custom.race
        self.arena = self.custom.panel.arena
        self.map_mode = self.custom.panel.mode
        self.import_button = self.custom.import_button
        self.status = label("", "good")
        self.elapsed = label("", "clock")
        self.results = button("Last match", self.toggle_results)
        self.results.hide()
        self.keys = Toggle("Use my hotkeys")
        self.prefer_hotkeys = MatchSpec.use_hotkeys
        self.profile_name = ""
        self.keys.setToolTip(
            "Use the active SC2 hotkey profile for this offline game. The original stays unchanged."
        )
        self.key_note = OpeningTitle("hint")
        self.overlay = Toggle("Show build overlay")
        self.overlay.setChecked(True)
        self.coaching = CoachingOptions()
        self.message = OpeningTitle("hint")
        self.problem = label("", "warn", True)
        self.problem.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.check_button = button("Check again", self.refresh)
        self.original_button = button("Use original map", self.use_original)
        self.shorten_button = button("", self.accept_shorter)
        self.find_replay = button("Locate replay…", self.locate_replay)
        self.replace_replay = button("Choose another replay…", self.open_file)
        self.find_map = button("Locate map…", self.locate_map)
        self.download_map = button("Download map", self.download_missing_map, "primary")
        self.find_sc2 = button("Locate StarCraft II folder…", self.locate_sc2)
        self.download_runtime = button(
            "Download Experimental Bot Runtime", self.download_bot_runtime, "primary"
        )
        primary_notice_style = (
            "QPushButton {background:#66e3c9; color:#09201e; border:1px solid #66e3c9;"
            " font-weight:600; padding:6px 12px;}"
            "QPushButton:hover {background:#94f3dc;}"
            "QPushButton:disabled {background:#1b2532; color:#70839a; border-color:#263447;}"
        )
        self.download_map.setStyleSheet(primary_notice_style)
        self.download_runtime.setStyleSheet(primary_notice_style)
        self.map_downloader = bot_runtime.MapDownloader(self, self.host.service.folder)
        self.map_downloader.finished.connect(self._map_downloaded)
        self.bot_downloader = bot_runtime.BotRuntimeDownloader(self, self.host.service.folder)
        self.bot_downloader.changed.connect(self._bot_runtime_changed)
        self.bot_downloader.finished.connect(self._bot_runtime_finished)
        self.use_ai = button("Use Built-in AI", self.practice_against_ai)
        self.use_ai.setToolTip("Keep your opening and use a ladder map in Custom Match.")
        self.issue_title = label("", "head", True)
        self.issue_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.issue_title.setStyleSheet("color:#ffcb84;")
        self.notice = QWidget()
        actions = box(self.notice, gap=6, h=True)
        actions.addStretch(0)
        actions.addWidget(self.issue_title)
        actions.addWidget(self.problem, 1)
        for control in (
            self.use_ai,
            self.shorten_button,
            self.find_replay,
            self.replace_replay,
            self.find_map,
            self.download_map,
            self.find_sc2,
            self.download_runtime,
            self.check_button,
            self.original_button,
        ):
            actions.addWidget(control)
        actions.addStretch(0)
        self.notice.hide()
        self.restart_button = button("Restart match", self.retry)
        self.return_button = button("Return to game", self.focus_game, "primary")
        self.end_button = button("End practice", self.stop)
        self.return_button.hide()
        self.end_button.hide()
        self.restart_button.hide()
        content = QWidget()
        content.setMaximumSize(3000, 1960)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        root = box(self, gap=0)
        root.addWidget(content)
        root.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inside = box(content, gap=10)
        inside.addLayout(
            row(
                self.tabs,
                self.results,
                None,
                self.status,
                self.elapsed,
                self.coaching,
                self.overlay,
                self.keys,
                gap=10,
            )
        )
        inside.addWidget(divider())
        self.coach = QWidget()
        self.coach.hide()
        self.battlefield = Arena()
        for view in (self.custom, self.replay, self.coach, self.battlefield):
            inside.addWidget(view, 1)
        self.replay.hide()
        self.footer = box(gap=0)
        self.footer.addWidget(self.notice)
        self.spectator = spectate.WatchStatus(self)
        self.footer.addWidget(self.spectator)
        inside.addLayout(self.footer)
        self._setup_views(False)

    def _coaching(self):
        host = self.host
        inside = box(self.coach, gap=10)
        self.coach_human = OpeningTitle("head")
        self.coach_bot = OpeningTitle("head")
        vs = row(self.coach_human, label("VS", "small"), self.coach_bot)
        vs.setStretch(0, 1)
        vs.setStretch(2, 1)
        inside.addLayout(vs)
        panels = row(gap=14)
        inside.addLayout(panels, 1)
        left, summary_box = card(12, 9)
        self.coach_map = OpeningTitle("head")
        self.coach_terrain = Terrain()
        self.again = button("Start practice", self.launch, "primary")
        summary_box.addWidget(self.coach_map)
        summary_box.addWidget(self.coach_terrain, 1)
        self.progress = TrainingPanel()
        self.controls = MatchControls(self)
        summary_box.addWidget(self.progress)
        summary_box.addWidget(self.controls)
        summary_box.addWidget(self.again)
        panels.addWidget(left, 9)
        self.live, results = card(14, 8)
        panels.addWidget(self.live, 20)
        self.timeline = Timeline(fit=True)
        self.timeline.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.timeline.ruler = True
        self.timeline.setMaximumHeight(160)
        self.timeline.hide()
        results.addWidget(self.timeline, 1)
        stats = row(gap=4)
        self.values = []
        for title, kind in [
            ("Minerals", "Minerals"),
            ("Gas", "Gas"),
            ("Supply", "Supply Depot"),
            ("Workers", "SCV"),
        ]:
            item = box(gap=1)
            item.addWidget(label(title, "hint"))
            value = label("—", "clock")
            value.setAccessibleName(title)
            self.values.append(value)
            item.addLayout(row(self.icon(kind, 21), value, None, gap=5))
            stats.addLayout(item, 1)
        results.addLayout(stats)
        self.fixed_icons = list(self.icons)
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("openingTimes")
        self.table.setHorizontalHeaderLabels(["Action", "Supply", "Target", "Start", "Delta"])
        self.table.setAccessibleName("Opening start times compared with your selected opening")
        self.table.setShowGrid(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setMinimumSize(120, 105)
        header = self.table.horizontalHeader()
        header.setSectionsClickable(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        for column, width in enumerate((68, 93, 93, 85), 1):
            self.table.setColumnWidth(column, round(width * host.text_percent / 100))
        results.addWidget(self.table, 2)
        self.recent = OpeningTitle("hint")
        results.addWidget(self.recent)

        footer = row(
            self.key_note, self.message, self.end_button, self.restart_button, self.return_button
        )
        footer.setStretch(0, 2)
        footer.setStretch(1, 5)
        inside.addLayout(footer)

    def _connect(self):
        self.you.cleared.connect(lambda: self.pick_build(None))
        self.enemy.cleared.connect(lambda: self.pick_ticket(None))
        self.library.list.picked.connect(self.pick_build)
        self.enemies.list.picked.connect(self.pick_ticket)
        self.custom.swap.clicked.connect(self.swap)
        self.replay.list.list.picked.connect(self.pick_game)
        self.replay.players.idClicked.connect(self.play_as)
        self.replay.open_file.clicked.connect(self.open_file)
        self.replay.library.clicked.connect(self.open_in_library)
        self.replay.customize.clicked.connect(self.customize)
        self.replay_tab.toggled.connect(self.tab_changed)
        self.builtin.toggled.connect(self.choose_opponent)
        self.import_button.clicked.connect(self.import_opponent)
        for panel in (self.replay.panel, self.custom.panel):
            panel.duration.changed.connect(self.duration_changed)
            panel.start.clicked.connect(self.launch)
            panel.watch.clicked.connect(self.spectator.choose)
        self.custom.panel.random.clicked.connect(self.random_map)
        self.map_mode.changed.connect(self.change_map)
        self.map_mode.prepared.connect(self.adapted)
        for control in (self.arena, self.level, self.race):
            control.currentTextChanged.connect(self.opponent_changed)
        self.keys.toggled.connect(self.choose_hotkeys)
        self.overlay.toggled.connect(self.overlay_toggled)
        self.coaching.changed.connect(self.mode_changed)
        self.host.browsing.images_ready.connect(self.update_art)

    @property
    def panel(self):
        return self.replay.panel if self.state.from_replay else self.custom.panel

    @property
    def start_button(self):
        return self.panel.start

    @property
    def player_key(self):
        return self.state.match.human.key if self.state.match.human else None

    @property
    def busy(self):
        return self.worker is not None

    @property
    def adaptive(self):
        return bool(
            self.ticket
            and self.state.match.map_id
            and self.state.match.map_id != self.ticket.map_id
        )

    def compare_rows(self):
        """Keep every cue available for review, including repeat structures."""
        self.icons = list(self.fixed_icons)
        self.recorded = {}
        self.differences = {}
        self.row_keys = {}
        self.target_rows = {}
        self.table.setRowCount(0)
        targets = self.hud.review_targets
        self.table.setRowCount(len(targets))
        self.table.setColumnHidden(
            1, not any(cue.supply is not None for cue, _ in targets.values())
        )
        for i, ((name, number), (cue, target)) in enumerate(targets.items()):
            key = name if number == 1 else f"{name} #{number}"
            self.row_keys[name, number] = key
            self.target_rows[key] = i
            cell = QWidget()
            cell.setObjectName("actionCell")
            cell.setStyleSheet("QWidget#actionCell {background:transparent;}")
            text = OpeningTitle(
                "good" if self.hud.supported and (name, number) in MILESTONES else ""
            )
            text.setText(key)
            text.setToolTip(cue.label)
            box(cell, 2, 7, h=True).addLayout(row(self.icon(cue.structure, 28), text, gap=8))
            self.table.setCellWidget(i, 0, cell)
            value = label("—")
            value.setAccessibleName(f"{key} start")
            self.recorded[key] = value
            delta = label("—", "hint")
            delta.setAccessibleName(f"{key} vs selected opening")
            delta.setToolTip("Observed start vs target. Positive is late, negative is early.")
            self.differences[key] = delta
            supply = label(str(cue.supply) if cue.supply is not None else "—", "hint")
            for column, widget in enumerate((supply, label(clock_text(target)), value, delta), 1):
                widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setCellWidget(i, column, widget)

    def _setup_views(self, live):
        from_replay = self.state.from_replay
        self.custom.setVisible(not live and not from_replay)
        self.replay.setVisible(not live and from_replay)
        self.coach.setVisible(live)
        self.tabs.setVisible(not live)
        self.status.setVisible(live)
        self.elapsed.setVisible(live)

    def toggle_results(self):
        self.show_results(self.coach.isHidden())

    def show_results(self, on):
        self._setup_views(on)
        self.results.setText("Choose openings" if on else "Last match")
        self.results.setVisible(not self.busy and bool(self.attempt))
        self.again.setVisible(not self.busy)
        if on:
            match = self.state.match
            self.coach_human.setText(participant(match.human))
            self.coach_bot.setText(
                self.state.ai.opponent + " · " + self.state.ai.difficulty
                if self.state.against_ai
                else participant(match.bot)
            )
            self.coach_terrain.image = self.panel.terrain.image
            self.coach_terrain.update()
            self.coach_map.setText(self.panel.terrain.accessibleName())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        fit_ticket_page(self)
        size = round(16 * art_scale(self))
        for control in (
            self.custom_tab,
            self.replay_tab,
            self.custom.swap,
            self.custom.panel.random,
            self.custom.panel.start,
            self.replay.panel.start,
            self.custom.panel.watch,
            self.replay.panel.watch,
        ):
            control.setIconSize(QSize(size, size))
        self.timeline.setVisible(self.height() >= 640 + max(0, self.host.text_percent - 100) * 3)
        self.timeline.setMinimumHeight(98 if self.height() < 720 else 134)
        self.key_note.setVisible(self.width() >= 930)

    def icon(self, name, size):
        image = label()
        image.setFixedSize(size, size)
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icons.append((name, image))
        return image

    def update_art(self, *_):
        browser = self.host.browsing
        if self.host.pack.folder and self.host.native and browser.installed is None:
            browser.load_icons()
        self.art = PlayArt(self.host.pack, browser.installed, paint_icon=shared.paint_icon)
        guide = self.custom.panel.terrain.guide
        guide.art = self.art
        guide.update()
        if self._selected:
            self.load_icons()
        self.bind_lists()
        self.matchup()

    def load_icons(self):
        if not self.art or self.art.base is not self.host.pack:
            self.update_art()
            return
        race = getattr(self.build, "race", "Terran")
        pack = (
            self.art.coaching(self.hud.review_build, race)
            if hasattr(self.build, "race")
            else self.host.pack
        )
        self.hud.pack = pack
        for name, image in self.icons:
            if name == "Supply Depot" and race != "Terran":
                name = "Pylon" if race == "Protoss" else "Overlord"
                self.art.image(race, name)
            if name == "SCV" and race != "Terran":
                image.hide()
                continue
            image.show()
            source = pack.images.get(name)
            if source:
                image.setPixmap(
                    QPixmap.fromImage(source).scaled(
                        image.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
        if (
            getattr(self.timeline, "build", None) is not self.build
            or self.timeline.pack is not pack
        ):
            self.timeline.load(
                self.build,
                pack,
                self.host.service.settings,
                practice=True,
                schedule=self.hud.review_build,
            )
            self.timeline.set_zoom(1, force_fit=True)
            self.timeline.setAccessibleName(self.build.name + " timing overview")

    def refresh(self):
        if self.busy:
            return
        if not self.attempt or self.error:
            self.map_mode.reset()
        service = self.host.service
        initial = self.revision is None
        with service.lock:
            self.builds = {key: b for key, b in service.builds.items() if b.visible}
            self.revision = service.revision
        if initial:
            self.update_art()
            if self.library.saved:
                self.state.custom.human = next(iter(self.library.saved.values()))
        else:
            self.bind_lists()
            selected = self.state.custom.human
            if selected and selected.build and (not self.attempt or self.error):
                self.state.custom.human = self.library.saved.get(selected.key)
        self.refresh_keys()
        if self._initial_map:
            cached = [
                name for name, key in LADDER.items() if (p := cache_file(key)) and p.is_file()
            ]
            if cached and self.arena.currentText() not in cached:
                with QSignalBlocker(self.arena):
                    self.arena.setCurrentText(cached[0])
            self._initial_map = False
        self.state.ai = replace(self.state.ai, arena=self.arena.currentText())
        self.reload_tickets()
        if not self.attempt or self.error:
            self.configure()

    def reload_tickets(self):
        self.provider = ReadOnlyTickets.from_browser(self.host.browsing)
        provider, catalog = self.provider, self.catalog

        def read():
            tickets, errors = catalog.list()
            return provider.read(), tickets, errors

        self.index_job.start(read, self.indexed)

    def indexed(self, value, error):
        if error:
            self.problem_notice(error)
            return
        self.roster, items, errors = value
        self.tickets = {t.key: t for t in items}
        self.enemies.source.setToolTip(
            "Unavailable tickets\n" + "\n".join(errors[:5]) if errors else ""
        )
        if self._first_read:
            self._first_read = False
            with QSignalBlocker(self.replay.list.source):
                self.replay.list.source.setCurrentIndex(0 if self.roster.saved_games else 1)
        self.bind_lists()
        if self.busy or self.attempt:
            return
        if self.roster.issue and not self.error and not self.prepare_job.active:
            self.problem_notice(self.roster.issue, check=True)
        match = self.state.custom
        if match.bot and match.bot.ticket and not match.bot.recording:
            current = match.bot.ticket
            fresh = self.tickets.get(current.key)
            if fresh != current:
                match.choose_bot(self.prepared_side(fresh) if fresh else None)
                if self.state.match is match and not self.state.against_ai:
                    self.configure()

    def prepared_side(self, ticket):
        return Opening.prepared(
            ticket, self.catalog.identities.get(ticket.key), self.catalog.points.get(ticket.key)
        )

    def bind_lists(self):
        saved, humans, bots, games = self.roster.merged(
            self.builds,
            self.tickets,
            self.catalog.identities,
            self.direct,
            queenbot.installed(),
            points=self.catalog.points,
        )
        self.library.bind(saved, humans, self.art)
        self.enemies.bind({k: v for k, v in saved.items() if v.can_control}, bots, self.art)
        self.replay.list.bind(self.roster.saved_games, games, self.art)

    def pick_build(self, key):
        if self.busy:
            return
        side = self.library.list.entries.get(key)
        if key is not None and not side:
            return
        self.state.custom.human = side
        self.configure()

    def pick_ticket(self, key):
        if self.busy:
            return
        side = self.enemies.list.entries.get(key)
        if key is not None and not side:
            return
        self.state.custom.choose_bot(side)
        if self.builtin.isChecked():
            self.replays.setChecked(True)
        else:
            self.configure()

    def import_opponent(self):
        if self.busy:
            return
        dialog = ImportOpponent(self.catalog, self)
        dialog.located.connect(self.originals.remember)
        dialog.prepared.connect(self.prepared)
        dialog.open()

    def prepared(self, ticket):
        if self.busy:
            return
        known = {**self.tickets, ticket.key: ticket}
        self.tickets = {t.key: t for t in ordered(known.values())}
        self.bind_lists()
        self.state.custom.choose_bot(self.prepared_side(ticket))
        self.state.custom.map_id = ticket.map_id
        if self.builtin.isChecked():
            self.replays.setChecked(True)
        else:
            self.configure()

    def pick_game(self, key):
        if self.busy or key not in self.replay.list.list.entries:
            return
        game = self.replay.list.list.entries[key]
        if not self.state.game or game.origin != self.state.game.origin:
            self.state.select(game)
        elif self.ready:
            return
        self.configure()

    def play_as(self, index):
        if (
            not self.busy
            and self.state.game
            and self.state.game.sides[index] != self.state.replay.human
        ):
            self.state.play_as(index)
            self.configure()

    def saved_replay_link(self):
        game = self.state.game
        return bool(game and game.origin in self.roster.saved_games)

    def open_in_library(self):
        game = self.state.game
        if self.busy or not game or self.library_job.active:
            return
        if self.saved_replay_link():
            # The archive already has everything it needs, even while the bot compiles.
            self.host.show_tickets(True, replays=True, key=game.origin)
        else:
            self.replay.library.setEnabled(False)
            self.library_job.start(
                partial(self.originals.preview, game.sides[0], self.provider),
                self.library_preview,
            )

    def library_preview(self, match, error):
        self.replay.library.setEnabled(True)
        if self.busy or not self.replay.isVisible():
            return
        if error:
            self.problem_notice(error, missing=self.state.game.sides[0])
        elif match.origin == self.state.game.origin:
            self.host.show_tickets(True, replays=True, key=match.origin, preview=match)

    def hideEvent(self, event):
        self.library_job.cancel()
        super().hideEvent(event)

    def customize(self):
        if self.busy or not self.state.game:
            return
        self.state.customize()
        with QSignalBlocker(self.builtin):
            self.replays.setChecked(True)
        self.custom.ai(False)
        self.custom_tab.setChecked(True)

    def tab_changed(self, from_replay):
        if not self.busy:
            self.state.from_replay = from_replay
            self.configure()

    def swap(self):
        if not self.busy and self.state.custom.swappable:
            self.state.custom.swap()
            self.configure()

    def practice_against_ai(self):
        if self.busy or not self.state.match.human:
            return
        if self.state.from_replay:
            self.state.customize()
            self.state.builtin = True
            with QSignalBlocker(self.builtin):
                self.builtin.setChecked(True)
            self.custom.ai(True)
            self.custom_tab.setChecked(True)
        else:
            self.builtin.setChecked(True)

    def choose_opponent(self, builtin):
        if not self.busy:
            self.state.builtin = builtin
            self.configure()

    def opponent_changed(self):
        if not self.busy:
            self.state.ai = MatchSpec(
                self.arena.currentText(), self.race.currentText(), self.level.currentText()
            )
            if self.state.against_ai:
                self.configure()

    def duration_changed(self, seconds):
        if not self.busy:
            self.state.match.duration(seconds)
            self.configure()

    def accept_shorter(self):
        if self.shorter:
            self.duration_changed(self.shorter)

    def open_file(self):
        path = choose_replay(self)
        if path:
            self.read_file(Path(path))

    def locate_replay(self):
        path = choose_replay(self, "Locate the original replay")
        if path and self.missing:
            self.read_file(Path(path), self.missing)

    def read_file(self, path, expected=None):
        if self.busy:
            return
        self.invalidate()
        self.map_mode.setEnabled(False)
        self.custom.panel.random.setEnabled(False)
        self.checking("Checking both starting economies…")
        self.prepare_job.start(
            partial(
                self.originals.open,
                path,
                expected.origin if expected else "",
                expected.event if expected else "",
            ),
            partial(self.file_ready, expected),
        )

    def file_ready(self, expected, local, error):
        if error:
            self.blocked(error, missing=expected, bad_file=expected is None)
            return
        self.replay.empty.setText("Select a replay to practice either opening.")
        self.direct[local.game.origin] = local.game
        self.bind_lists()
        if not expected:
            self.replay.list.source.setCurrentIndex(1)
            self.replay.list.search.clear()
            self.state.select(local.game)
        self.configure()

    def locate_map(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Original map edition", "", "StarCraft II maps (*.SC2Map *.s2ma)"
        )
        if path:
            self.configure(map_file=Path(path))

    def locate_sc2(self):
        folder = QFileDialog.getExistingDirectory(self, "Locate StarCraft II folder")
        if not folder:
            return
        try:
            validated = client.validate_install_root(folder)
        except (OSError, RuntimeError, ValueError) as exc:
            self.blocked(str(exc), title="StarCraft II unavailable")
            return
        client.set_custom_install_root(validated, self.host.service.folder)
        self.refresh()

    def download_bot_runtime(self):
        self.download_runtime.setEnabled(False)
        self.bot_downloader.start()

    def _bot_runtime_changed(self):
        if self.bot_downloader.busy:
            self.problem.setText(self.bot_downloader.message)
            self.notice.setVisible(True)

    def _bot_runtime_finished(self, error):
        self.download_runtime.setEnabled(True)
        if error:
            self.blocked(error, bot_runtime_missing=True, title="Bot runtime download failed")
            return
        self.reload_tickets()
        self.refresh()

    def _missing_map_digest(self):
        match = self.state.match
        if self.ticket and self.ticket.map_id:
            return self.ticket.map_id
        if match.bot and match.bot.preset:
            return queenbot.MAP_HASH
        return match.map_id or ""

    def download_missing_map(self):
        digest = self._missing_map_digest()
        if not digest:
            return
        self.download_map.setEnabled(False)
        self.problem.setText("Downloading map from Blizzard depot…")
        self.notice.setVisible(True)
        self.map_downloader.start(digest)

    def _map_downloaded(self, saved_path, error):
        self.download_map.setEnabled(True)
        if error:
            self.blocked(error, retry_map=True)
            return
        self.configure(map_file=Path(saved_path))

    def change_map(self, digest):
        if not self.busy and not self.state.from_replay:
            self.state.custom.map_id = digest
            if self.prepare_job.active:
                self.configure()
            else:
                self.refresh_map()

    def use_original(self):
        if self.ticket:
            self.change_map(self.ticket.map_id)
        elif self.state.custom.bot and self.state.custom.bot.preset:
            self.change_map(queenbot.MAP_HASH)

    def random_map(self):
        if self.busy or self.prepare_job.active:
            return
        if self.state.against_ai:
            choices = [name for name in LADDER if name != self.arena.currentText()]
            shuffle(choices)
            for name in choices:
                try:
                    map_bytes(name)
                except (OSError, ValueError):
                    continue
                self.arena.setCurrentText(name)
                return
            self.problem_notice("No other compatible ladder map is installed.")
        else:
            self.refresh_map(random=True)

    def select_human(self):
        human = self.state.match.human
        if human is self._selected and self.recorded:
            return
        self._selected = None
        self.build = coaching_build(human) if human else seed()
        self.hud.select(self.build)
        self.compare_rows()
        self.load_icons()
        self._selected = human
        self.show_options()

    def clear_notice(self):
        self.shorter = self.missing = None
        self.notice.hide()
        if self.footer.indexOf(self.notice) < 0:
            self.footer.addWidget(self.notice)
        self.start_button.setAccessibleDescription("")
        self.start_button.setToolTip("")
        self.problem.clear()

    def invalidate(self):
        self.spectator.reset()
        self.panel.watch.setEnabled(False)
        self.library_job.cancel()
        self.prepare_job.cancel()
        self.map_mode.setEnabled(True)
        self.preview_job.cancel()
        self.map_mode.cancel()
        self.clear_notice()
        self.error = ""
        self.ready = False
        self.start_button.setEnabled(False)
        self.again.setEnabled(False)
        self.status.setStyleSheet("")
        self.message.setStyleSheet("")
        self.attempt = 0
        self.clear()
        self.show_results(False)
        self.panel.terrain.image = None
        if self.panel.terrain.guide:
            self.panel.terrain.guide.clear()
        self.panel.terrain.setToolTip("")
        self.panel.terrain.setAccessibleDescription("")
        self.panel.size_note.setToolTip("")
        self.panel.terrain.update()
        self.panel.size_note.clear()
        self.panel.compatibility.clear()

    def configure(self, *, map_file=None):
        if self.busy:
            return
        self.invalidate()
        self.ticket = None
        match = self.state.match
        human = match.human
        bot = None if self.state.against_ai else match.bot
        active = self.state.game if self.state.from_replay else None
        self.matchup()
        if self.state.from_replay and not active:
            return
        need_human = human and not human.build and not human.recording
        need_bot = (
            bot
            and not bot.preset
            and (not bot.ticket or match.seconds != bot.ticket.duration or map_file)
        )
        if not need_human and not need_bot and not (active and not bot.recording):
            self.ticket = bot.ticket if bot else None
            self.apply_match()
            return
        self.checking("Preparing opening…")
        self.map_mode.setEnabled(False)
        self.custom.panel.random.setEnabled(False)
        self.prepare_job.start(
            partial(
                self.originals.prepare,
                human,
                bot,
                match.seconds,
                self.provider,
                map_file,
                paired=bool(active),
            ),
            self.compiled,
        )

    def compiled(self, value, error):
        if error:
            self.blocked(error)
            return
        match = self.state.match
        match.human = value.human
        if value.bot:
            match.bot = value.bot
        self.ticket = value.ticket
        if self.state.from_replay:
            # Loading details must not move either of the two participant cards.
            sides = tuple(
                match.human if s.pid == match.human.pid else match.bot
                for s in self.state.game.sides
            )
            if self.ticket and not match.map_id:
                match.map_id = self.ticket.map_id
            self.state.game = Replay(sides, match.map_id)
            if self.ticket and self.ticket.map_id != match.map_id:
                self.blocked("This opening does not belong to the original replay map.")
                return
        if value.error:
            self.matchup()
            self.blocked(
                value.error,
                shorter=value.shorter,
                missing=value.missing,
                retry_map=value.retry_map,
                unsupported=value.unsupported,
            )
            return
        self.apply_match()

    def apply_match(self):
        try:
            self.select_human()
        except (ValueError, KeyError) as exc:
            self.blocked(str(exc))
            self.map_mode.setEnabled(False)
            self.custom.panel.random.setEnabled(False)
            return
        self.refresh_map()

    def matchup(self):
        human = self.state.match.human
        bot = self.state.match.bot
        ticket = self.ticket
        ai = self.state.against_ai
        self.show_options()
        self.panel.watch.setVisible(not ai)
        self.panel.watch_badge.setVisible(not ai)
        watch_note = spectate.reason(self.state.match)
        if not watch_note:
            watch_note = "Watch the left bot in SC2 or record both bots at full speed."
            for side in (human, bot):
                if side.opening_only:
                    watch_note += f"\n{side.player} · Pressure opening only. No early raid."
        self.panel.watch.setToolTip(watch_note)
        race = self.state.ai.opponent if ai else bot.race if bot else ""
        details = f"{human.race} vs {race}" if human and race else ""
        self.enemies.map_changed(self.state.custom.map_id)
        view = adaptive_card(ticket) if self.adaptive else ticket
        if self.state.from_replay:
            self.replay.bind(self.state, self.art, saved=self.saved_replay_link())
            if self.library_job.active:
                self.replay.library.setEnabled(False)
        else:
            self.custom.bind(
                self.state,
                self.art,
                details,
                summary(view) if view else "",
                describe(view, bot.point if bot else None) if view else "",
            )
            self.custom.panel.fixed.setVisible(bool(not ai and bot and bot.preset))
            self.custom.panel.fixed.setText(queenbot.ARENA)
            self.map_mode.setVisible(not ai and not (bot and bot.preset))
            self.custom.panel.random.setEnabled(ai or not (bot and bot.preset))
            self.custom.panel.random.setVisible(ai or not (bot and bot.preset))
        status = ""
        if ticket:
            status = (
                ticket.status if not self.adaptive or ticket.status == "Custom" else "Experimental"
            )
        elif not ai and bot and bot.preset:
            status = "Custom"
        note = describe(view, bot.point if bot else None) if view else ""
        if ticket and ticket.status != "Custom" and bot and bot.opening_only:
            status += " · Opening only"
            note = (
                "Pressure opening only. The bot follows the build, defends and gathers "
                "for a later army attack. No early raid.\n" + note
            )
        self.panel.set_status(status, note)
        self.overlay_toggled(self.overlay.isChecked())

    def checking(self, note):
        if self.state.from_replay and not self.state.game:
            self.replay.empty.setText(note)
        self.panel.compatibility.setText(note)
        self.start_button.setEnabled(False)
        self.ready = False

    def problem_notice(
        self,
        text,
        *,
        original=False,
        check=False,
        missing=None,
        shorter=None,
        map_file=False,
        sc2_install=False,
        bot_runtime_missing=False,
        title="",
        unsupported=False,
        bad_file=False,
    ):
        # A late catalogue warning must not displace a blocked match's recovery button.
        if self.error and not title:
            return
        # Put a blocking reason and its recovery action in the unused map area.
        # Non-blocking warnings and match results still belong in the footer.
        inline = bool(
            title and self.coach.isHidden() and (not self.state.from_replay or self.state.game)
        )
        target = self.panel.terrain.feedback if inline else self.footer
        if target.indexOf(self.notice) < 0:
            target.addWidget(self.notice)
        actions = self.notice.layout()
        actions.setDirection(
            QBoxLayout.Direction.TopToBottom if inline else QBoxLayout.Direction.LeftToRight
        )
        # Center with spacers so the wrapped text receives its full height for this width.
        actions.setStretch(0, int(inline))
        actions.setStretch(actions.count() - 1, int(inline))
        actions.setStretch(actions.indexOf(self.problem), int(not inline))
        actions.setSpacing(12 if inline else 6)
        self.issue_title.setText(title)
        self.issue_title.setVisible(inline)
        self.problem.setAlignment(
            Qt.AlignmentFlag.AlignCenter
            if inline
            else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.use_ai.setVisible(bool(unsupported and self.state.match.human))
        if title:
            self.start_button.setAccessibleDescription(f"{title}. {text}")
            self.start_button.setToolTip(text)
        self.shorter = shorter
        self.missing = missing
        self.check_button.setVisible(check)
        if original:
            # Custom Match may have two different source maps. Name the one
            # this action will select without disturbing either opening.
            name = self.ticket.arena if self.ticket else ""
            caption = f"Use {name}" if name else "Use original map"
            self.original_button.setToolTip(caption)
            metrics = self.original_button.fontMetrics()
            if metrics.horizontalAdvance(caption) > 226 * art_scale(self):
                caption = "Use opponent’s map"
            self.original_button.setText(caption.replace("&", "&&"))
        self.original_button.setVisible(original)
        self.find_replay.setVisible(missing is not None)
        self.replace_replay.setVisible(bad_file)
        self.find_map.setVisible(map_file)
        self.download_map.setVisible(bool(map_file and self._missing_map_digest()))
        self.find_sc2.setVisible(sc2_install)
        self.download_runtime.setVisible(
            bool(
                bot_runtime_missing
                or (
                    unsupported
                    and not self.state.against_ai
                    and bot_runtime.runtime_root(self.host.service.folder) is None
                )
            )
        )
        self.shorten_button.setVisible(bool(shorter))
        if shorter:
            self.shorten_button.setText(f"Shorten to {stamp(shorter)}")
        self.problem.setText(text)
        self.problem.setToolTip(text)
        self.notice.setVisible(bool(text))

    def blocked(
        self,
        error,
        *,
        original=False,
        shorter=None,
        missing=None,
        retry_map=False,
        unsupported=False,
        bad_file=False,
        bot_runtime_missing=False,
        title="Practice unavailable",
    ):
        error = error.strip() or "Match setup failed. Check both selections and try again."
        self.failure(error)
        self.ready = False
        self.start_button.setEnabled(False)
        self.again.setEnabled(False)
        self.panel.compatibility.clear()
        if self.state.from_replay and not self.state.game:
            self.replay.empty.setText("Open another file or select a replay from the list.")
        if not self.state.against_ai and not self.ticket:
            self.custom.panel.random.setEnabled(False)
        map_file = retry_map and not self.state.against_ai
        if missing:
            title = "Original replay needed"
        elif bad_file:
            title = "Cannot open this replay"
        elif map_file:
            title = "Original map needed"
        elif original:
            title = "Map incompatible"
        elif unsupported:
            title = "Companion Bot unavailable"
        elif shorter:
            title = "A shorter opening is available"
        self.problem_notice(
            error,
            title=title,
            unsupported=unsupported,
            original=original,
            shorter=shorter,
            missing=missing,
            check=not (
                shorter
                or original
                or missing
                or map_file
                or unsupported
                or bad_file
                or bot_runtime_missing
            ),
            map_file=map_file,
            sc2_install=title == "StarCraft II unavailable",
            bot_runtime_missing=bot_runtime_missing,
            bad_file=bad_file,
        )

    def refresh_map(self, *, random=False):
        if self.busy:
            return
        if self.state.match.human is not self._selected:
            self.configure()
            return
        self.invalidate()
        self.matchup()
        match = self.state.match
        bot = None if self.state.against_ai else match.bot
        preset = bot and bot.preset
        if not self.state.against_ai and not preset and not self.state.from_replay:
            self.map_mode.populate(
                self.catalog,
                self.tickets.values(),
                self.ticket,
                match.map_id or (self.ticket.map_id if self.ticket else ""),
            )
            if random or self.adaptive or (match.map_id and not bot):
                self.checking("Checking map…")
                self.map_mode.request(
                    self.catalog, self.tickets.values(), self.ticket, random=random
                )
                return
        if not self.state.against_ai and not self.ticket and not preset:
            self.checking("Choose an opponent")
            return
        if preset and match.map_id and match.map_id != queenbot.MAP_HASH:
            self.blocked("Dark’s original preset requires King Sejong Station LE.", original=True)
            return
        try:
            locate()
        except (OSError, RuntimeError, ValueError) as exc:
            self.blocked(str(exc), title="StarCraft II unavailable")
            return
        try:
            if self.ticket:
                plan, data = self.catalog.resolve(self.ticket)
                replay_match.check(plan, data)
                arena = self.ticket.arena
            elif preset:
                data = queenbot.map_bytes()
                arena = queenbot.ARENA
            else:
                arena = self.state.ai.arena
                try:
                    data = map_bytes(arena)
                except (ValueError, KeyError, OSError) as exc:
                    self.ladder_problem(arena, exc)
                    return
            self.map_ready(data, arena)
        except MapUnavailable as exc:
            self.blocked(str(exc), retry_map=True)
        except RuntimeError as exc:
            # The fixed preset reads a local map. It can be checked again after repair.
            self.blocked(str(exc), unsupported=self.ticket is not None)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.blocked(str(exc))

    def ladder_problem(self, arena, error):
        alternatives = any(
            name != arena and (path := cache_file(key)) and path.is_file()
            for name, key in LADDER.items()
        )
        reason = (
            f"{arena} is missing or changed. Choose another cached ladder map."
            if alternatives
            else f"{arena} is unavailable. No other ladder map was found in the local SC2 cache."
        )
        if isinstance(error, OSError):
            reason = f"Could not read {arena}. Check access to the local SC2 cache."
        action = "Open the map in SC2 once, then close the game and check again."
        self.blocked(f"{reason} {action}", title="Ladder map unavailable")
        self.problem.setToolTip(str(error))

    def adapted(self, layout, error):
        if self.busy or self.state.against_ai or self.state.from_replay:
            return
        if error:
            self.blocked(error, original=bool(self.ticket))
            self.panel.compatibility.setText("Incompatible map")
            return
        try:
            locate()
        except (OSError, RuntimeError, ValueError) as exc:
            self.blocked(str(exc), title="StarCraft II unavailable")
            return
        self.state.custom.map_id = layout.selected.digest
        self.matchup()
        self.map_ready(layout.data, layout.selected.name)

    def map_ready(self, data, arena):
        self.panel.terrain.setAccessibleName(arena)
        self.preview(data)
        match = self.state.match
        self.ready = bool(
            match.human
            and (self.state.against_ai or self.ticket or (match.bot and match.bot.preset))
        )
        self.status.setText("Ready   ·   Offline" if self.ready else "Choose an opening")
        if self.state.against_ai:
            note = "Map compatible"
        elif self.adaptive:
            note = "Adaptive placement"
        elif self.ticket or match.bot:
            note = "Original map"
        else:
            note = "Choose an opponent"
        self.panel.compatibility.setText(
            "✓  " + note if self.ready else "Choose your opening" if not match.human else note
        )
        self.start_button.setEnabled(self.ready)
        self.panel.watch.setEnabled(self.ready and not spectate.reason(match))
        self.again.setEnabled(self.ready)
        self.message.setText(self.clock_note() if self.ready else note)
        if self.adaptive and self.map_mode.adaptation.pattern.shifted:
            self.problem_notice("An isolated supply Pylon moves home. Timing may change.")
        elif self.ticket and not self.adaptive:
            warning = timing_warning(self.ticket)
            if warning or self.ticket.legacy_cyclones:
                self.message.setText(warning or CYCLONE_NOTE)
                self.problem_notice(self.message.text())

    def preview(self, data):
        reader = render if self.state.from_replay else self.map_reader.read
        self.preview_job.start(partial(reader, data), self.preview_ready)

    def preview_ready(self, info, error):
        if error:
            self.panel.size_note.setText("No preview")
            return
        if not self.state.from_replay:
            info, routes = info
        self.panel.terrain.image = info.image
        self.panel.terrain.update()
        size = f"{info.width} × {info.height}"
        detail = f"{size}  ·  {info.spawns} starting positions"
        if self.state.from_replay:
            self.panel.size_note.setText(size)
            self.panel.terrain.setToolTip(detail)
        else:
            towers = "1 watchtower" if info.towers == 1 else f"{info.towers} watchtowers"
            facts = f"{info.size}  ·  {size}  ·  {info.spawns} starts  ·  {towers}"
            self.panel.size_note.setText(facts)
            self.panel.size_note.setToolTip(facts)
            self.panel.terrain.setAccessibleDescription(f"{detail}  ·  {towers}")
            self.panel.terrain.guide.bind(info, routes, self.state.match.human, self.art)
        if self.attempt or self.busy:
            self.coach_terrain.image = info.image
            self.coach_terrain.update()

    def choose_hotkeys(self, enabled):
        if self.profile_name:
            self.prefer_hotkeys = enabled
        self.hotkey_note()

    def hotkey_note(self):
        self.key_note.setText(
            f"SC2 profile · {self.profile_name}" if self.keys.isChecked() else "Offline controls"
        )

    def checked_keys(self, text):
        if self.busy and self.keys.isChecked() and not self.worker.stop_requested.is_set():
            self.key_note.setText(text or "Check bindings in SC2")
            self.key_note.setToolTip(text or "SC2 did not report comparable keyboard shortcuts.")

    def refresh_keys(self):
        try:
            path = profiles.available(documents())
            self.profile_name = path.stem
            self.keys.setAccessibleDescription(self.keys.toolTip())
            self.keys.setEnabled(True)
            self.keys.setChecked(self.prefer_hotkeys)
            self.key_note.setToolTip(path.stem)
            self.hotkey_note()
        except (OSError, ValueError, RuntimeError) as exc:
            self.profile_name = ""
            self.keys.setChecked(False)
            self.keys.setEnabled(False)
            self.key_note.setText("Offline controls")
            self.key_note.setToolTip(str(exc))

    def clear(self):
        self.return_button.hide()
        self.training = None
        self.guidance = Guidance(None)
        self.progress.hide()
        self.controls.hide()
        self.show_comparison(True)
        self.starts = {}
        self.latest = None
        self.elapsed.clear()
        self.timeline.seek(0)
        self.table.scrollToTop()
        self.recent.setText("Start times appear when construction begins.")
        for delta in self.differences.values():
            delta.setText("—")
            delta.setStyleSheet("")
        for item in (*self.recorded.values(), *self.values):
            item.setText("—")
        if self.busy:
            self.hud.reset()

    def lock(self, on, *, watching=False):
        host = self.host
        with host.service.lock:
            host.service.playing_offline = on
            clock = host.service.clock
            if on and clock.manual and clock.status == "Running":
                clock.toggle(now())
                self.paused_clock = clock
            elif not on:
                if self.paused_clock is clock and clock.status == "Paused":
                    clock.toggle(now())
                self.paused_clock = None
        if on:
            host.hide_match_overlays()
        host.guide.suspend(on)
        host.update_notice()
        for w in (
            self.host.maps_tab,
            self.host.library_tab,
            self.host.discover_tab,
            self.host.settings,
            self.custom,
            self.replay,
            self.tabs,
        ):
            w.setEnabled(not on)
        self.host.setAcceptDrops(not on)
        self.show_results(not watching and (on or bool(self.attempt)))
        self.show_options(watching=watching and on)
        self.keys.setEnabled(not on and bool(self.profile_name))
        self.overlay.setEnabled(not watching or not on)
        self.start_button.setVisible(not on)
        self.panel.watch.setVisible(not on and not self.state.against_ai)
        self.panel.watch_badge.setVisible(not on and not self.state.against_ai)
        self.end_button.setVisible(on)
        self.end_button.setEnabled(on)
        self.restart_button.hide()
        self.return_button.hide()

    def match_spec(self):
        match = self.state.match
        if (
            not match.human
            or match.human is not self._selected
            or self.prepare_job.active
            or self.map_mode.work.active
        ):
            raise ValueError("Check both selections before starting.")
        human = match.human.race
        keys = self.keys.isChecked()
        if self.state.against_ai:
            return replace(self.state.ai, use_hotkeys=keys, human=human)
        if not match.bot:
            raise ValueError("Choose an opponent before starting.")
        if match.bot.preset:
            if match.map_id and match.map_id != queenbot.MAP_HASH:
                raise ValueError("Dark’s original preset requires King Sejong Station LE.")
            queenbot.map_bytes()
            return queenbot.QueenMatch(keys, human)
        if (
            not self.ticket
            or self.ticket.race != match.bot.race
            or self.ticket.duration != match.seconds
            or (self.state.from_replay and self.ticket.map_id != match.map_id)
        ):
            raise ValueError("Check the selected opening and map before starting.")
        plan, data = self.catalog.resolve(self.ticket)
        if match.bot.origin and (plan.get("replay_sha256"), plan.get("pid")) != (
            match.bot.origin,
            match.bot.pid,
        ):
            raise ValueError("This plan belongs to another replay participant.")
        adaptation = None
        if self.adaptive:
            adaptation = self.map_mode.adaptation
            if (
                not adaptation
                or adaptation.target != match.map_id
                or self.map_mode.currentData() != match.map_id
            ):
                raise ValueError("Check both starts on the selected map first.")
            data = self.catalog.map_data(adaptation.target)
        return replay_match.ReplayMatch(plan, data, keys, adaptation, human)

    def show_options(self, *, watching=False):
        match = self.state.match
        self.coaching.configure(
            bool(match.human and self.hud.supported),
            bool(match.human and (self.state.against_ai or (match.bot and not match.bot.preset))),
            busy=self.busy,
            watching=watching,
        )

    def launch_watch(self, *, record_only=False):
        if self.busy or not self.ready or self.state.against_ai:
            return
        if record_only and self.spectator.record.isHidden():
            return
        match = replace(self.state.match)
        self.spectator.reset()
        try:
            if reason := spectate.reason(match):
                raise ValueError(reason)
            ensure_idle()
            spec = self.match_spec()
        except (RuntimeError, ValueError, OSError, TypeError, KeyError) as exc:
            self.problem_notice(str(exc) or "Check both replay openings.", check=True)
            return
        prepare = partial(
            spectate.prepare_pair,
            self.originals,
            self.provider,
            match,
            spec,
            replay=self.state.game if self.state.from_replay else None,
        )
        self.worker = spectate.WatchWorker(
            prepare,
            self.host.service,
            sides=spectate.watch_sides(self.state),
            record_only=record_only,
            parent=self,
        )
        self.worker.stage.connect(self.spectator.change)
        self.worker.clock.connect(self.spectator.recording_clock)
        self.worker.finished.connect(self.watch_finished)
        self.error = ""
        self.started = now()
        self.clear_notice()
        self.lock(True, watching=True)
        self.spectator.change("Checking both openings")
        try:
            self.worker.start()
        except (RuntimeError, OSError) as exc:
            self.worker.error = str(exc) or "The match could not start."
            self.watch_finished()

    def watch_finished(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        self.battlefield.finish()
        self.overlay.show()
        self.keys.show()
        self.lock(False, watching=True)
        self.stage = ""
        if self.host.closing:
            return
        self.spectator.finish(worker)
        self.host.next_bounds = self.host.next_search = 0
        self.host.last_status = None
        self.host.tick()
        if self.close_after:
            QTimer.singleShot(0, self.host.close)

    def launch(self):
        if self.busy or not self.ready:
            return
        self.spectator.reset()
        # Refuse before hiding an existing game's overlay. The worker checks again at launch.
        try:
            ensure_idle()
        except (RuntimeError, OSError) as exc:
            self.failure(str(exc))
            self.problem_notice(str(exc), title="Cannot start practice", check=True)
            return
        self.message.setStyleSheet("")
        self.status.setStyleSheet("")
        self.refresh_keys()
        if self.state.against_ai:
            try:
                # The map may have disappeared after the preview loaded.
                map_bytes(self.state.ai.arena)
            except (ValueError, KeyError, OSError) as exc:
                self.ladder_problem(self.state.ai.arena, exc)
                return
        try:
            spec = self.match_spec()
        except MapUnavailable as exc:
            self.blocked(str(exc), original=self.adaptive, retry_map=not self.adaptive)
            return
        except RuntimeError as exc:
            self.blocked(str(exc), unsupported=self.ticket is not None)
            return
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.blocked(str(exc))
            return
        prepare = (
            partial(self.originals.strategy, self.state.match.bot, self.provider)
            if isinstance(spec, replay_match.ReplayMatch)
            else None
        )
        if self.coaching.paced:
            spec = replace(spec, paced=True)
        self.worker = Worker(
            spec,
            self.host.service.folder,
            self,
            targets=(k[0] for k in self.hud.review_targets),
            prepare=prepare,
        )
        self.worker.stage.connect(self.changed)
        self.worker.bindings.connect(self.checked_keys)
        self.worker.frame.connect(self.accept)
        self.worker.failed.connect(self.failure)
        self.worker.finished.connect(self.finished)
        self.error = ""
        self.attempt = 0
        self.started = now()
        self.clear()
        self.clear_notice()
        self.lock(True)
        self.changed("Starting SC2" if self.state.against_ai else "Starting opponent")
        try:
            self.worker.start()
        except (RuntimeError, OSError) as exc:
            self.failure(str(exc) or "The match could not start. Check again.")
            self.finished()

    def changed(self, stage):
        if not self.busy or self.worker.stop_requested.is_set():
            return
        self.stage = stage
        self.status.setText(stage)
        if stage in LOADING:
            self.message.setText("Keep Companion open while StarCraft II loads.")
        else:
            self.hud.reset()
            self.restart_button.hide()
            self.return_button.hide()

    def accept(self, attempt, pid, received, sample):
        if not self.busy or self.worker.stop_requested.is_set() or attempt < self.attempt:
            return
        if self.stage == "Restarting" and attempt == self.attempt:
            return
        if attempt > self.attempt:
            self.attempt = attempt
            self.clear()
            if sample.training and self.hud.supported:
                self.training = Attempt(self.coaching.mode)
            self.guidance = Guidance(getattr(self.worker, "simulation", None))
            self.hud.begin(pid, self.training)
            self.restart_button.show()
            self.restart_button.setEnabled(True)
            self.return_button.show()
            self.message.setText("Alt+Tab switches between SC2 and Play.")
            self.stage = "Playing"
            if self.host.isActiveWindow() and pid:
                self.focus_game()
        self.elapsed.setText(stamp(sample.seconds))
        if self.training:
            self.training.observe(sample)
        self.hud.update(sample, received)
        self.timeline.seek(min(self.hud.end, self.build.cutoff))
        for value, text in zip(
            self.values,
            [sample.minerals, sample.gas, f"{sample.used}/{sample.cap}", sample.workers],
            strict=True,
        ):
            value.setText(str(text))
        if not self.latest:
            self.recent.setText("Waiting for construction.")
        for event in sample.events:
            t = clock_text(event.loop)
            if event.state == "started":
                self.latest = event
                key = self.row_keys.get((event.name, event.number))
                if key and key not in self.starts and not self.training:
                    self.starts[key] = event.loop
                    self.recorded[key].setText(t)
                    self.table.scrollTo(self.table.model().index(self.target_rows[key], 0))
                    _, target = self.hud.targets[event.name, event.number]
                    text, color = difference(event.loop, target)
                    delta = self.differences[key]
                    delta.setText(text)
                    delta.setStyleSheet(f"color:{color};font-weight:600")
            self.recent.setText(
                f"{t}   ·   {event.name} #{event.number}   ·   {event.state.capitalize()}"
            )
        if self.training:
            self.update_comparison()
            visible = (
                self.overlay.isChecked()
                and not sample.result
                and now() - received <= 0.3
                and bool(pid and game_area(pid))
            )
            self.guidance.update(self.training, received, visible)
        self.update_assistance()

    def show_comparison(self, show):
        for column in (3, 4):
            self.table.setColumnHidden(column, not show)
        self.recent.setVisible(show)

    def update_comparison(self):
        attempt = self.training
        for step, (_, target) in self.hud.review_targets.items():
            key = self.row_keys[step]
            started = attempt.actual.get(step)
            if started is not None:
                if self.starts.get(key) == started:
                    continue
                self.starts[key] = started
                text = clock_text(started)
                diff, color = difference(started, target)
                if attempt.adaptive and self.busy:
                    self.table.scrollTo(self.table.model().index(self.target_rows[key], 0))
            else:
                self.starts.pop(key, None)
                text = "—"
                if step in attempt.actual:
                    text = "Present"
                elif step in attempt.pending:
                    text = "Ordered"
                elif step in attempt.skipped:
                    text = "Skipped"
                if self.recorded[key].text() == text:
                    continue
                diff, color = "—", "#9eafc6"
            self.recorded[key].setText(text)
            self.recorded[key].setToolTip(
                "Skipped, then completed"
                if step in attempt.skipped and step in attempt.actual
                else text
            )
            self.differences[key].setText(diff)
            self.differences[key].setStyleSheet(f"color:{color};font-weight:600")

    def update_assistance(self):
        if not self.busy or self.stage != "Playing":
            return
        self.hud.paused = self.guidance.paused
        self.controls.display(self.training, self.guidance, self.host.service.settings.keys)
        if self.training:
            self.show_comparison(self.training.adaptive)
            self.progress.show_attempt(
                self.training, review=False, guided=self.guidance.interactive
            )

    def mode_changed(self):
        attempt = self.training
        if not self.busy and self.ready and not self.attempt and not self.error:
            self.message.setText(self.clock_note())
        if not self.busy or not attempt or self.stage != "Playing" or not self.hud.sample:
            return
        if attempt.mode == self.coaching.mode:
            return
        self.guidance.release()
        attempt.mode = self.coaching.mode
        self.hud.load()
        self.hud.update(self.hud.sample, self.hud.received)
        self.update_assistance()

    def clock_note(self):
        clock = "Stepped 1× (input test)" if self.coaching.paced else "Real time"
        return f"{clock}   ·   Normal fog"

    def skip_step(self):
        if self.busy and self.stage == "Playing" and self.training and self.training.skip():
            self.guidance.release()
            self.hud.update(self.hud.sample, self.hud.received)
            self.update_comparison()
            self.update_assistance()

    def toggle_pause(self):
        if self.busy and self.stage == "Playing" and self.guidance.toggle():
            self.update_assistance()

    def shortcut(self, action):
        # Reuse the existing configurable controls only for our foreground match.
        if not self.hud.pid or self.stage != "Playing" or not game_area(self.hud.pid):
            return
        if action == "toggle":
            self.toggle_pause()
        elif (
            action == "reset"
            and self.overlay.isChecked()
            and self.training
            and self.training.holding
        ):
            self.skip_step()

    def focus_game(self):
        if self.busy and self.stage == "Playing" and not show_game(self.hud.pid):
            self.message.setText("Use Alt+Tab to switch to SC2.")

    def overlay_toggled(self, enabled):
        self.replay.panel.human_title.setText("Your overlay" if enabled else "You")
        self.custom.human_label.setText("Your overlay" if enabled else "You")
        if self.busy and not enabled:
            self.guidance.release()
            self.hud.hide()

    def retry(self):
        if not self.busy or self.stage != "Playing":
            return
        self.restart_button.setEnabled(False)
        if self.keys.isChecked():
            self.hotkey_note()
        self.started = now()
        self.clear()
        self.changed("Restarting")
        self.worker.retry_requested.set()

    def stop(self):
        if not self.busy:
            return
        self.worker.stop_requested.set()
        if isinstance(self.worker, spectate.WatchWorker):
            self.stage = "Stopping"
            self.spectator.stopping()
            return
        if not self.hud.sample:
            self.elapsed.clear()
        self.stage = "Stopping"
        self.status.setText("Closing SC2")
        self.message.setText("Waiting for practice to close.")
        self.end_button.setEnabled(False)
        self.restart_button.hide()
        self.return_button.hide()
        self.hud.reset()

    def request_close(self):
        if self.close_after:
            return
        watching = isinstance(self.worker, spectate.WatchWorker)
        if (
            self.stage == "Stopping"
            or QMessageBox.question(
                self,
                "End bot match?" if watching else "End practice?",
                "Stop the bot match and exit Companion?"
                if watching
                else "Close this practice match and exit Companion?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.close_after = True
            self.stop()

    def failure(self, message):
        self.error = message
        if self.busy and not self.hud.sample:
            self.elapsed.clear()
        self.message.setText(message)
        self.message.setStyleSheet("color:#ffc47d")
        self.status.setText("Practice unavailable")
        self.status.setStyleSheet("color:#ffc47d")
        self.message.setToolTip(message)
        if self.busy:
            self.hud.reset()

    def finished(self):
        result = self.worker.opening_result
        self.worker.deleteLater()
        self.worker = None
        self.lock(False)
        if self.host.closing:
            return
        self.refresh_keys()
        self.hud.reset()
        self.controls.hide()
        self.show_comparison(True)
        self.progress.show_attempt(self.training, review=True)
        if self.error:
            self.problem_notice(
                self.error,
                check=True,
                title="Practice stopped" if self.attempt else "Match failed to start",
            )
            if self.adaptive:
                self.ready = False
                self.start_button.setEnabled(False)
                self.again.setEnabled(False)
        if not self.error:
            if self.attempt and not self.latest:
                self.recent.setText("No construction starts observed in this attempt.")
            self.status.setText(
                self.stage
                if self.stage in ("Victory", "Defeat", "Tie", "Game closed")
                else "Practice ended"
            )
            self.message.setText(opening_summary(result if self.attempt else None))
        self.host.next_bounds = self.host.next_search = 0
        self.host.last_status = None
        self.host.tick()
        if self.close_after:
            QTimer.singleShot(0, self.host.close)

    def tick(self):
        t = now()
        active = False
        if not self.error and self.stage == "Playing" and self.hud.sample:
            note = "In game" if self.hud.sample.loop else "Countdown"
            if t - self.hud.received > 1:
                self.guidance.release()
                note = "Waiting for SC2"
            elif self.guidance.paused:
                note = "Paused"
            elif self.hud.sample.loop and t - self.hud.anchor > 0.6:
                note = "Clock stopped"
            self.status.setText(f"Attempt {self.attempt}   ·   {note}")
            if self.overlay.isChecked():
                active = self.hud.paint(t)
        elif not self.error and self.stage in LOADING:
            self.elapsed.setText(f"{int(t - self.started)}s")
        interval = 16 if active else 100
        if self.host.timer.interval() != interval:
            self.host.timer.setInterval(interval)

    def shutdown(self):
        for job in (self.index_job, self.preview_job, self.prepare_job, self.library_job):
            job.shutdown()
        self.map_mode.work.shutdown()
        self.map_mode.scan.shutdown()
        self.hud.reset()
        if self.worker:
            self.worker.stop_requested.set()
            self.worker.wait()
            with self.host.service.lock:
                self.host.service.playing_offline = False
