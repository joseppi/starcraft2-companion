"""Play a private match without changing the saved Game Plan."""

from time import perf_counter as now

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QMessageBox, QSizePolicy, QWidget

from companion.map_depot import LADDER, cache_file
from companion.map_preview import render
from companion.model import seed, stamp
from companion.planning.spec import LOOPS
from companion.timeline import Timeline
from companion.widgets import Toggle, box, button, card, combo, label, row

from . import profiles, queenbot
from .client import (
    LEVELS,
    RACES,
    MatchSpec,
    documents,
    ensure_idle,
    locate,
    map_bytes,
)
from .hud import PracticeHud, show_game
from .runner import Worker

LOADING = ("Loading map", "Starting SC2", "Starting QueenBot", "Joined", "Restarting")


class Terrain(QWidget):
    def __init__(self):
        super().__init__()
        self.image = None
        self.setMinimumSize(125, 115)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setStyleSheet("background:transparent;")

    def paintEvent(self, event):
        if self.image:
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.SmoothPixmapTransform)
                size = self.image.size().scaled(self.size(), Qt.KeepAspectRatio)
                rect = self.rect()
                rect.setSize(size)
                rect.moveCenter(self.rect().center())
                painter.drawImage(rect, self.image)


class Practice(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.build = seed()
        self.icons = []
        self.worker = None
        self.paused_clock = None
        self.hud = PracticeHud(host, self.build)
        self.attempt = 0
        self.close_after = False
        self.error = ""
        self.stage = ""
        self.started = 0
        self.starts = {}
        self.latest = None
        self.ready = False
        self.setAccessibleName("Offline practice")

        root = box(self, gap=0)
        content = QWidget()
        content.setMaximumSize(1300, 855)
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        root.addWidget(content)
        root.setAlignment(Qt.AlignCenter)
        inside = box(content, gap=14)

        self.status = label("", "good")
        self.elapsed = label("", "clock")
        self.builtin = button("Built-in AI")
        self.queen = button("QueenBot")
        self.queen.setToolTip(
            "Face QueenBot’s Zerg on King Sejong Station LE. The second SC2 window stays minimized."
        )
        self.opponents = QButtonGroup(self)
        available = queenbot.installed()
        for choice in (self.builtin, self.queen):
            choice.setCheckable(True)
            choice.setVisible(available)
            self.opponents.addButton(choice)
        self.builtin.setChecked(True)
        inside.addLayout(
            row(
                label("Practice against AI", "title"),
                8,
                self.builtin,
                self.queen,
                None,
                self.status,
                self.elapsed,
            )
        )
        panels = row(gap=16)
        inside.addLayout(panels, 1)
        map_card, left = card(18, 10)
        right_card, right = card(18, 10)
        panels.addWidget(map_card, 9)
        panels.addWidget(right_card, 11)
        self.arena = combo(list(LADDER))
        self.arena.setAccessibleName("Practice map")
        self.arena.setCurrentText(MatchSpec.arena)
        self.source = label("", "hint")
        self.map_title = label("LADDER MAP", "small")
        left.addLayout(row(self.map_title, None, self.source))
        left.addWidget(self.arena)
        self.queen_map = label(queenbot.ARENA, "head")
        self.queen_map.hide()
        left.addWidget(self.queen_map)
        self.terrain = Terrain()
        left.addWidget(self.terrain, 1)
        empty = box(self.terrain, 12, 14)
        empty.addStretch()
        self.problem = label("", "hint", True)
        self.problem.setAlignment(Qt.AlignCenter)
        empty.addWidget(self.problem)
        self.check_button = button("Check again", self.refresh)
        empty.addLayout(row(None, self.check_button, None))
        empty.addStretch()
        self.map_info = label("", "hint", True)
        self.map_info.setAlignment(Qt.AlignCenter)
        left.addWidget(self.map_info)
        self.keys = Toggle("Use my hotkeys")
        self.prefer_hotkeys = MatchSpec.use_hotkeys
        self.profile_name = ""
        self.keys.setToolTip(
            "Temporarily copy the active SC2 hotkey profile to the offline user folder. "
            "The original stays unchanged. Turn this off to use SC2's offline controls."
        )
        self.key_note = label("", "hint", True)
        self.key_note.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.key_note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.keys.toggled.connect(self.choose_hotkeys)
        line = row(self.keys, self.key_note, gap=8)
        line.setStretch(1, 1)
        left.addLayout(line)

        self.level = combo(list(LEVELS))
        self.level.setAccessibleName("AI difficulty")
        self.race = combo(list(RACES))
        self.race.setAccessibleName("AI race")
        opening = box(gap=2)
        opening.addWidget(label("ByuN  ·  2-1-1", "title"))
        self.subtitle = label("", "hint")
        opening.addWidget(self.subtitle)
        right.addLayout(row(self.icon("Medivac", 52), opening, None))
        self.options = QWidget()
        self.opening = QWidget()
        for panel, fields in (
            (self.options, (("AI RACE", self.race), ("DIFFICULTY", self.level))),
            (
                self.opening,
                (
                    ("OPPONENT", label("QueenBot  ·  Zerg", "head")),
                    ("OPENING", label("Dark  ·  Game 5", "head")),
                ),
            ),
        ):
            panel.setObjectName("opponentOptions")
            panel.setStyleSheet("QWidget#opponentOptions {background:transparent;}")
            choices = box(panel, gap=14, h=True)
            for title, control in fields:
                field = box(gap=6)
                field.addWidget(label(title, "small"))
                field.addWidget(control)
                choices.addLayout(field, 1)
            right.addWidget(panel)
        self.opening.hide()
        self.race.currentTextChanged.connect(self.matchup)
        self.matchup()
        self.timeline = Timeline(fit=True)
        self.timeline.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timeline.setAccessibleName("ByuN 2-1-1 timing overview")
        self.timeline.ruler = True
        self.timeline.setMaximumHeight(160)
        self.timeline.hide()
        right.addWidget(self.timeline, 4)
        right.addStretch(1)

        self.values = []
        stats = row(gap=4)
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
        right.addLayout(stats)
        right.addStretch(1)
        line = label()
        line.setObjectName("line")
        line.setFixedHeight(1)
        line.setStyleSheet("background:#293b51;")
        right.addWidget(line)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(13)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(0, 1)
        for col, text in enumerate(("STRUCTURE", "SUPPLY", "TARGET", "FIRST START")):
            grid.addWidget(
                label(text, "small"), 0, col, Qt.AlignLeft if not col else Qt.AlignCenter
            )
        self.recorded = {}
        for i, cue in enumerate(self.build.visible[:3], 1):
            grid.addLayout(row(self.icon(cue.label, 34), label(cue.label), None, gap=9), i, 0)
            grid.addWidget(label(str(cue.supply), "hint"), i, 1, Qt.AlignCenter)
            grid.addWidget(label(stamp(cue.at)), i, 2, Qt.AlignCenter)
            value = label("—", "good")
            value.setAccessibleName(f"First {cue.label} start")
            self.recorded[cue.label] = value
            grid.addWidget(value, i, 3, Qt.AlignCenter)
        right.addLayout(grid)
        self.recent = label("", "hint")
        self.recent.setWordWrap(True)
        right.addWidget(self.recent)
        right.addStretch(1)
        self.overlay = Toggle("Show build overlay")
        self.overlay.setChecked(True)
        self.overlay.toggled.connect(self.overlay_toggled)
        self.message = label("", "hint", True)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.start_button = button("Start match", self.launch, "primary")
        self.start_button.setStyleSheet(
            "QPushButton:disabled {background:#1b2532;color:#70839a;border-color:#263447;}"
        )
        self.start_button.setMinimumSize(158, 43)
        self.restart_button = button("Restart match", self.retry)
        self.return_button = button("Return to game", self.focus_game, "primary")
        self.return_button.hide()
        self.end_button = button("End practice", self.stop)
        self.restart_button.setMinimumHeight(43)
        footer = row(
            self.overlay,
            6,
            self.message,
            self.end_button,
            self.restart_button,
            self.return_button,
            self.start_button,
        )
        footer.setStretch(2, 1)
        inside.addLayout(footer)
        self.end_button.hide()
        self.restart_button.hide()
        self.load_icons()
        self.clear()
        self.arena.currentTextChanged.connect(self.refresh_map)
        self.level.currentTextChanged.connect(self.opponent_changed)
        self.race.currentTextChanged.connect(self.opponent_changed)
        self.queen.toggled.connect(self.choose_opponent)
        self.refresh()

    def icon(self, name, size):
        image = label()
        image.setFixedSize(size, size)
        image.setAlignment(Qt.AlignCenter)
        self.icons.append((name, image))
        return image

    def load_icons(self):
        pack = self.host.pack
        for name, image in self.icons:
            image.setPixmap(
                QPixmap.fromImage(pack.images[name]).scaled(
                    image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
                )
            )
        self.timeline.load(self.build, pack, self.host.service.settings)
        self.timeline.set_zoom(1, force_fit=True)

    def refresh(self):
        if self.busy:
            return
        self.refresh_keys()
        if self.attempt and not self.error:
            return
        if self.queen.isChecked():
            self.source.setText("Local")
            self.refresh_map()
            return
        cached = [name for name, key in LADDER.items() if (p := cache_file(key)) and p.is_file()]
        self.has_cache = bool(cached)
        self.source.setText(f"{len(cached)} cached")
        if cached and self.arena.currentText() not in cached:
            self.arena.setCurrentText(cached[0])
        else:
            self.refresh_map()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.timeline.setVisible(
            self.height() >= 650 + max(0, getattr(self.host, "text_percent", 100) - 100) * 3
        )
        self.timeline.setMinimumHeight(98 if self.height() < 720 else 134)

    @property
    def busy(self):
        return self.worker is not None

    def matchup(self):
        race = "Zerg" if self.queen.isChecked() else self.race.currentText()
        self.subtitle.setText(
            f"Terran vs {race}   ·   {len(self.build.visible)} cues   ·   {stamp(self.build.cutoff)}"
        )

    def choose_opponent(self, queen):
        self.options.setVisible(not queen)
        self.opening.setVisible(queen)
        self.arena.setVisible(not queen)
        self.queen_map.setVisible(queen)
        self.map_title.setText("PRACTICE MAP" if queen else "LADDER MAP")
        self.start_button.setText("Play QueenBot" if queen else "Start match")
        self.clear()
        self.attempt = 0
        self.matchup()
        self.refresh()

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

    def opponent_changed(self):
        if not self.busy and self.attempt:
            self.refresh_map()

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

    def refresh_map(self):
        if self.busy:
            return
        if self.attempt:
            self.clear()
            self.attempt = 0
            self.start_button.setText("Play QueenBot" if self.queen.isChecked() else "Start match")
        self.message.setStyleSheet("")
        self.status.setStyleSheet("")
        self.ready = False
        self.terrain.image = None
        self.problem.hide()
        self.check_button.hide()
        self.map_info.clear()
        self.error = ""
        queen = self.queen.isChecked()
        try:
            locate()
            data = queenbot.map_bytes() if queen else map_bytes(self.arena.currentText())
            self.ready = True
            self.status.setText("Ready   ·   Offline")
            self.message.setText(
                "Real time   ·   SC2 display settings   ·   Bot minimized"
                if queen
                else "Faster   ·   Normal fog   ·   Display changes won’t be saved."
            )
            try:
                preview = render(data)
                self.terrain.image = preview.image
                self.map_info.setText(
                    f"{preview.width} × {preview.height}   ·   {preview.spawns} starting positions"
                )
            except Exception:  # noqa: BLE001 - a missing preview need not prevent starting a verified map
                self.map_info.setText("Preview unavailable")
        except (OSError, ValueError, RuntimeError) as exc:
            self.failure(str(exc))
            self.problem.setText(
                "No supported ladder maps found in the local SC2 cache."
                if not queen and isinstance(exc, ValueError) and not self.has_cache
                else str(exc)
            )
            self.problem.show()
            self.check_button.show()
            if queen:
                self.message.setText("Check the local QueenBot setup or choose Built-in AI.")
            elif isinstance(exc, ValueError):
                self.message.setText(
                    "Open the map in SC2 once, then close the game and check again."
                )
            else:
                self.message.setText("Play requires a supported local StarCraft II installation.")
        self.terrain.update()
        self.start_button.setEnabled(self.ready)

    def clear(self):
        self.return_button.hide()
        self.starts = {}
        self.latest = None
        self.elapsed.clear()
        self.timeline.seek(0)
        self.recent.setText("Start times appear when construction begins.")
        for item in (*self.recorded.values(), *self.values):
            item.setText("—")
        if self.busy:
            self.hud.reset()

    def lock(self, on):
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
            self.builtin,
            self.queen,
            self.level,
            self.arena,
            self.race,
        ):
            w.setEnabled(not on)
        self.host.setAcceptDrops(not on)
        self.keys.setEnabled(not on and bool(self.profile_name))
        self.start_button.setVisible(not on)
        self.end_button.setVisible(on)
        self.end_button.setEnabled(on)
        self.restart_button.hide()
        self.return_button.hide()

    def launch(self):
        if self.busy or not self.ready:
            return
        # Refuse before hiding an existing game's overlay. The worker checks again at launch.
        try:
            ensure_idle()
        except (RuntimeError, OSError) as exc:
            self.failure(str(exc))
            return
        self.message.setStyleSheet("")
        self.status.setStyleSheet("")
        self.refresh_keys()
        spec = (
            queenbot.QueenMatch(self.keys.isChecked())
            if self.queen.isChecked()
            else MatchSpec(
                self.arena.currentText(),
                self.race.currentText(),
                self.level.currentText(),
                self.keys.isChecked(),
            )
        )
        self.worker = Worker(spec, self.host.service.folder, self)
        self.worker.stage.connect(self.changed)
        self.worker.bindings.connect(self.checked_keys)
        self.worker.frame.connect(self.accept)
        self.worker.failed.connect(self.failure)
        self.worker.finished.connect(self.finished)
        self.error = ""
        self.attempt = 0
        self.started = now()
        self.clear()
        self.lock(True)
        self.changed("Starting QueenBot" if self.queen.isChecked() else "Starting SC2")
        self.worker.start()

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
            self.hud.begin(pid)
            self.restart_button.show()
            self.restart_button.setEnabled(True)
            self.return_button.show()
            self.message.setText("Alt+Tab switches between SC2 and Play.")
            self.stage = "Playing"
            if self.host.isActiveWindow() and pid:
                self.focus_game()
        self.elapsed.setText(stamp(sample.seconds))
        self.timeline.seek(min(sample.seconds, self.build.cutoff))
        for value, text in zip(
            self.values,
            [sample.minerals, sample.gas, f"{sample.used}/{sample.cap}", sample.workers],
            strict=True,
        ):
            value.setText(str(text))
        if not self.latest:
            self.recent.setText("Waiting for construction.")
        for event in sample.events:
            t = stamp(event.loop / LOOPS)
            if event.state == "started":
                self.latest = event
                if event.name not in self.starts:
                    self.starts[event.name] = event.loop
                    self.recorded[event.name].setText(t)
            self.recent.setText(
                f"{t}   ·   {event.name} #{event.number}   ·   {event.state.capitalize()}"
            )
        self.hud.update(sample, received, self.latest)

    def focus_game(self):
        if self.busy and self.stage == "Playing" and not show_game(self.hud.pid):
            self.message.setText("Use Alt+Tab to switch to SC2.")

    def overlay_toggled(self, enabled):
        if self.busy and not enabled:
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
        if (
            self.stage == "Stopping"
            or QMessageBox.question(
                self,
                "End practice?",
                "Close this practice match and exit Companion?",
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            == QMessageBox.Yes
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
        if self.busy:
            self.hud.reset()

    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.lock(False)
        if self.host.closing:
            return
        self.refresh_keys()
        self.hud.reset()
        self.start_button.setText(
            "Play QueenBot"
            if self.queen.isChecked()
            else ("Play again" if self.attempt else "Start match")
        )
        if not self.error:
            self.status.setText(
                self.stage
                if self.stage in ("Victory", "Defeat", "Tie", "Game closed")
                else "Practice ended"
            )
            self.message.setText("Start a fresh match or change the opponent.")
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
                note = "Waiting for SC2"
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
        self.hud.reset()
        if self.worker:
            self.worker.stop_requested.set()
            self.worker.wait()
            with self.host.service.lock:
                self.host.service.playing_offline = False
