"""All game I/O lives in one worker. The UI can request only restart or stop."""

from threading import Event
from time import perf_counter as now

from PySide6.QtCore import QThread, Signal
from websockets.exceptions import ConnectionClosed

from . import queenbot
from .client import configuration, sc, session
from .telemetry import Tracker, unit_names


class Worker(QThread):
    stage = Signal(str)
    bindings = Signal(str)
    frame = Signal(int, int, float, object)
    failed = Signal(str)

    def __init__(self, spec, folder, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.folder = folder
        self.stop_requested = Event()
        self.retry_requested = Event()

    def run(self):
        before = None
        self.playing = False
        try:
            before = configuration()
            args = self.spec, self.folder, self.stage.emit, self.stop_requested.is_set
            attempt = 1
            if isinstance(self.spec, queenbot.QueenMatch):
                while not self.stop_requested.is_set():
                    # Multiplayer and Ares both need fresh state on a restart.
                    self.stage.emit("Starting QueenBot")
                    with queenbot.session(*args) as (game, monitor):
                        if not self.play(game, attempt, monitor):
                            break
                    attempt += 1
            else:
                with session(*args) as game:
                    while self.play(game, attempt):
                        game.restart()
                        attempt += 1
        except InterruptedError:
            self.stage.emit("Game closed")
        except ConnectionClosed:
            if self.playing or self.stop_requested.is_set():
                self.stage.emit("Game closed")
            else:
                self.failed.emit("SC2 closed before the match started. Check the game and retry.")
        except (EOFError, BrokenPipeError):
            self.failed.emit("QueenBot disconnected. Check its local installation and try again.")
        except Exception as exc:  # noqa: BLE001 - never let worker errors escape into Qt
            self.failed.emit(str(exc)[:230] or type(exc).__name__)
        finally:
            if before is not None:
                try:
                    if before != configuration():
                        self.failed.emit(
                            "SC2 settings changed during practice. Check display and hotkeys."
                        )
                except OSError:
                    self.failed.emit("Could not verify SC2 settings after exit.")

    def play(self, game, attempt, monitor=None):
        tracker = Tracker(game.player, unit_names(game))
        self.bindings.emit(self.key_labels(game))
        while not self.stop_requested.is_set():
            if self.retry_requested.is_set():
                self.retry_requested.clear()
                self.playing = False
                self.stage.emit("Restarting")
                return True
            start = now()
            sample = tracker.read(game.observe())
            if sample and not self.stop_requested.is_set():
                self.playing = True
                self.frame.emit(attempt, game.child.pid, now(), sample)
            if game.status == sc.ended or (sample and sample.result):
                self.stage.emit(sample.result if sample and sample.result else "Match ended")
                break
            if game.status != sc.in_game:
                raise RuntimeError("The practice game ended.")
            if monitor:
                monitor()
            self.stop_requested.wait(max(0, 0.10 - (now() - start)))
        return False

    @staticmethod
    def key_labels(game):
        labels = {"SupplyDepot": "Depot", "Barracks": "Rax", "Refinery": "Gas"}
        return "  ·  ".join(
            f"{labels[key]} {code}" for key, code in game.expected_keys.items() if key in labels
        )
