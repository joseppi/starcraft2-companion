"""All game I/O lives in one worker. The UI sends control requests without accessing SC2."""

from threading import Event
from time import perf_counter as now

from PySide6.QtCore import QThread, Signal
from websockets.exceptions import ConnectionClosed

from . import queenbot, replay_match
from .client import configuration, sc, session
from .simulation import Simulation
from .telemetry import Tracker, unit_names


class Worker(QThread):
    stage = Signal(str)
    bindings = Signal(str)
    frame = Signal(int, int, float, object)
    failed = Signal(str)

    def __init__(self, spec, folder, parent=None, *, targets=(), prepare=None):
        super().__init__(parent)
        self.spec = spec
        self.folder = folder
        self.targets = frozenset(targets)
        self.stop_requested = Event()
        self.retry_requested = Event()
        self.opening_result = None
        self.prepare = prepare
        self.simulation = Simulation(getattr(spec, "paced", False))

    def collect(self, result):
        # Practice reads this only from the QThread.finished handler.
        self.opening_result = result

    def run(self):
        before = None
        self.playing = False
        try:
            if self.prepare and not self.stop_requested.is_set():
                self.spec = self.prepare(self.spec)
            if self.stop_requested.is_set():
                return
            before = configuration()
            args = self.spec, self.folder, self.stage.emit, self.stop_requested.is_set
            attempt = 1
            if isinstance(self.spec, (queenbot.QueenMatch, replay_match.ReplayMatch)):
                replay = isinstance(self.spec, replay_match.ReplayMatch)
                session_for_opponent = replay_match.session if replay else queenbot.session
                if replay:
                    args = (*args, self.collect)
                while not self.stop_requested.is_set():
                    self.opening_result = None
                    # Multiplayer and Ares both need fresh state on a restart.
                    self.stage.emit("Starting opponent")
                    with session_for_opponent(*args) as (game, monitor):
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
            self.failed.emit(
                "Companion Bot disconnected. Check its local installation and try again."
            )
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
        tracker = Tracker(game.player, unit_names(game, targets=self.targets, race=self.spec.human))
        self.simulation.reset()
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
                if isinstance(self.spec, replay_match.ReplayMatch):
                    monitor(sample.loop if sample else 0)
                else:
                    monitor()
            if self.simulation.enabled:
                if self.simulation.wait(self.stop_requested, self.retry_requested):
                    game.advance_one()
            else:
                self.stop_requested.wait(max(0, 0.10 - (now() - start)))
        return False

    @staticmethod
    def key_labels(game):
        labels = {
            "SupplyDepot": "Depot",
            "Barracks": "Rax",
            "Refinery": "Gas",
            "Pylon": "Pylon",
            "Gateway": "Gate",
            "Assimilator": "Gas",
            "Hatchery": "Hatch",
            "SpawningPool": "Pool",
            "Extractor": "Gas",
        }
        return "  ·  ".join(
            f"{labels[key]} {code}" for key, code in game.expected_keys.items() if key in labels
        )
