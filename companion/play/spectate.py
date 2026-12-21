"""Prepare both selected players and keep fresh bot games in Practice history."""

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp
from threading import Event

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QSizePolicy

from companion import map_depot
from companion.browsing import match_data
from companion.imports import MAX_REPLAY
from companion.model import stamp
from companion.opponents import controller, sources
from companion.opponents.tickets import bounded
from companion.opponents.transfer import Edition, Transfers
from companion.widgets import box, button, label

from . import field, replay_match, watch
from .hud import show_game


def watch_sides(state):
    """From Replay keeps its cards in place when the practice role changes."""
    return state.game.sides if state.from_replay else (state.match.human, state.match.bot)


def reason(match):
    for side in (match.human, match.bot):
        if not side or side.preset or not side.origin or not side.pid:
            return "Choose two replay openings to watch both bots."
        if side.ticket and side.ticket.status == "Custom":
            return "Choose an original replay opening on each side."
    return ""


def prepare_pair(originals, tickets, match, second, *, replay):
    """Both selected sides must be controllable on precisely the same map."""
    if message := reason(match):
        raise ValueError(message)
    first, opponent = match.human, match.bot
    if not isinstance(second, replay_match.ReplayMatch) or (
        second.plan["replay_sha256"],
        second.plan["pid"],
        second.plan["race"],
    ) != (opponent.origin, opponent.pid, opponent.race):
        raise ValueError("Check the selected opponent before watching.")
    if replay and (
        {first.identity, opponent.identity} != {s.identity for s in replay.sides}
        or second.adaptation
    ):
        raise ValueError("Choose both players from the same replay and use their original map.")
    catalog = originals.catalog
    try:
        ticket = originals.opponent(first, first.duration, None, tickets)
        plan, _ = catalog.resolve(ticket)
        if plan.get("custom") or (plan["replay_sha256"], plan["pid"], plan["race"]) != (
            first.origin,
            first.pid,
            first.race,
        ):
            raise ValueError("The opening belongs to a different replay participant.")
        arena = second.adaptation.target if second.adaptation else second.plan["map_sha256"]
        if match.map_id and arena != match.map_id:
            raise ValueError("The selected map changed. Choose it again.")
        adaptation = None
        if plan["map_sha256"] != arena:
            if replay:
                raise ValueError("Both players must use the same original map.")
            revision = controller.current()
            if not revision:
                raise ValueError("Check the local bot installation before changing maps.")
            adaptation = Transfers().prepare(
                catalog, ticket, Edition(second.arena, arena, second.arena, False), revision
            )
        spec = replay_match.ReplayMatch(plan, second.data, False, adaptation, opponent.race)
        spec = originals.strategy(first, tickets, spec)
    except sources.ShorterOpening as exc:
        raise ValueError(
            f"{first.player} needs a shorter opening ({stamp(exc.seconds)}). "
            "Choose a different opening to watch or start practice yourself."
        ) from exc
    except (OSError, ValueError, RuntimeError) as exc:
        raise ValueError(f"{first.player} cannot run as a bot. {exc}") from exc
    second = originals.strategy(opponent, tickets, replace(second, use_hotkeys=False))
    if replay and replay.sides[0].identity == opponent.identity:
        return second, spec
    return spec, second


def keep_match(history, path, *, positions=None):
    """Keep the original MPQ unchanged. Do not index it as a new study source."""
    if not history.practice:
        raise ValueError("Bot recordings belong in Practice history.")
    raw = bounded(path, MAX_REPLAY)
    match = match_data.decode(raw, practice=True, positions=positions)
    history.save(match.pair, raw, match.snapshot())
    return match.origin


class WatchWorker(QThread):
    stage = Signal(str)
    clock = Signal(int, float)

    def __init__(self, prepare, service, *, sides, record_only=False, parent=None):
        super().__init__(parent)
        self.prepare = prepare
        self.sides = sides
        self.home = Path(service.folder)
        self.history = service.practice_history
        self.record_only = record_only
        self.feed = None if record_only else field.Feed()
        self.arena = ""
        self.stop_requested = Event()
        self.result = None
        self.error = ""
        self.issue = ""
        self.recording = ""
        self.offer_recording = False

    def run(self):
        try:
            self.stage.emit("Checking both openings")
            first, second = self.prepare()
            self.arena = second.arena
            if self.stop_requested.is_set():
                return
            root = self.home / "practice" / "bot-matches"
            root.mkdir(parents=True, exist_ok=True)
            folder = Path(mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=root))
            try:
                self.result = watch.run(
                    first,
                    second,
                    folder,
                    self.stage.emit,
                    self.stop_requested.is_set,
                    record_only=self.record_only,
                    feed=self.feed,
                    on_clock=self.clock.emit,
                )
            except watch.ObserverUnavailable as exc:
                self.offer_recording = not self.record_only and not self.stop_requested.is_set()
                self.error = str(exc)
                self.result = exc.result
            if self.result:
                self.stage.emit("Saving to Practice history")
                try:
                    self.recording = keep_match(
                        self.history, self.result.replay, positions=self.result.positions
                    )
                    map_depot.remember_map(self.home, self.recording, self.arena)
                except Exception as exc:  # noqa: BLE001 - keep raw bytes even for incomplete games
                    self.issue = str(exc)[:230] or type(exc).__name__
        except InterruptedError:
            self.error = "Match stopped before SC2 could save a replay."
        except Exception as exc:  # noqa: BLE001 - no exception should escape the Qt thread
            self.error = str(exc)[:300] or type(exc).__name__


class WatchStatus(QFrame):
    """Show match controls without presenting a human HUD or an empty coaching table."""

    def __init__(self, play):
        super().__init__()
        self.play = play
        self.setObjectName("card")
        self.title = label("", "good")
        self.note = label("", "hint", True)
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.live = button("Watch live in SC2", play.launch_watch, "primary")
        self.focus = button("Return to SC2", self.focus_game, "primary")
        self.dismiss = button("Cancel", self.reset)
        self.stop = button("Stop match", play.stop)
        self.record = button("Record only", lambda: play.launch_watch(record_only=True))
        self.record.setToolTip("Hide both SC2 windows and advance as fast as both bots can play.")
        self.review = button("Review replay", self.open_recording, "primary")
        self.files = button("Show file", self.show_folder)
        strip = box(self, 10, 12, h=True)
        for widget in (
            self.title,
            self.note,
            self.focus,
            self.stop,
            self.live,
            self.record,
            self.dismiss,
            self.files,
            self.review,
        ):
            strip.addWidget(widget, int(widget is self.note))
        self.reset()

    def reset(self):
        self.hide()
        self.path = None
        self.origin = ""
        self.stop.setEnabled(True)
        self.title.setStyleSheet("")
        self.focus.hide()
        for widget in (self.stop, self.live, self.record, self.dismiss, self.files, self.review):
            widget.hide()

    def choose(self):
        if self.play.busy or not self.play.ready:
            return
        self.reset()
        self.title.setText("Watch bots")
        player = watch_sides(self.play.state)[0].player
        self.live.setToolTip(
            f"Watch {player} with normal fog of war. Use the camera only. "
            "Orders in this window can affect the match."
        )
        text = f"Watch {player}’s view with normal fog of war, or record at full speed in the background."
        self.note.setText(text)
        self.note.setToolTip(text)
        self.live.show()
        self.record.show()
        self.dismiss.show()
        self.show()
        self.live.setFocus()

    def change(self, stage):
        worker = self.play.worker
        if not isinstance(worker, WatchWorker) or worker.stop_requested.is_set():
            return
        self.play.stage = stage
        self.title.setText("Recording only" if worker.record_only else "Watch bots")
        if stage == "Watching match":
            play = self.play
            for w in (play.custom, play.replay, play.tabs, play.overlay, play.keys):
                w.hide()
            play.battlefield.begin(
                worker.feed, worker.sides, play.panel.terrain.image, worker.arena, play.art
            )
            self.focus.setVisible(bool(worker.feed.pid))
            text = f"SC2 shows {worker.sides[0].player}’s view. Use the camera only to avoid issuing orders."
            if worker.feed.pid and play.host.isActiveWindow() and not show_game(worker.feed.pid):
                text = "Use Return to SC2 or Alt+Tab to watch the left bot."
        elif stage == "Recording match":
            text = "Recording in the background as fast as the bots can play."
        else:
            text = stage + "…"
        if stage.startswith("Saving"):
            self.stop.setEnabled(False)
            self.focus.hide()
        self.stop.show()
        self.note.setText(text)
        self.note.setToolTip(text)
        self.show()

    def focus_game(self):
        worker = self.play.worker
        if (
            isinstance(worker, WatchWorker)
            and worker.feed
            and self.play.stage == "Watching match"
            and not show_game(worker.feed.pid)
        ):
            self.note.setText("Use Alt+Tab to switch to SC2.")

    def recording_clock(self, seconds, rate):
        if self.play.stage == "Recording match":
            self.note.setText(
                f"{stamp(seconds)} in game   ·   {rate:.1f}× real time   ·   Both SC2 windows hidden"
            )

    def stopping(self):
        self.focus.hide()
        self.stop.setEnabled(False)
        self.note.setText("Stopping the match and asking SC2 to save the replay…")

    def finish(self, worker):
        self.reset()
        self.record.setVisible(worker.offer_recording)
        note = worker.error
        if worker.result:
            result = worker.result
            self.origin = worker.recording
            self.path = result.replay
            self.review.setVisible(bool(self.origin))
            self.files.show()
            self.files.setToolTip(str(self.path))
            self.title.setText("Match stopped" if result.stopped else "Match recorded")
            if not note:
                parts = []
                if result.winner:
                    side = worker.sides[result.winner - 1]
                    parts.append(f"{side.player} won")
                if result.seconds is not None:
                    parts.append(stamp(result.seconds))
                parts.append("Saved in Practice history" if self.origin else "Replay file saved")
                note = "  ·  ".join(parts)
            if worker.issue:
                note += "  Companion couldn't read the full recording. Open the saved file in SC2."
        else:
            self.title.setText("Watch unavailable" if worker.error else "Match stopped")
            if worker.record_only:
                self.title.setText("Recording unavailable" if worker.error else "Recording stopped")
        if worker.error or worker.issue:
            self.title.setStyleSheet("color:#ffc47d")
        self.note.setText(note)
        self.note.setToolTip(note + ("  " + worker.issue if worker.issue else ""))
        self.show()

    def open_recording(self):
        if self.origin and not self.play.busy:
            self.play.host.show_tickets(True, replays=True, key=self.origin, history=True)

    def show_folder(self):
        if self.path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.parent)))
