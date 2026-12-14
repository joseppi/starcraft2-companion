"""Run with python -m tools.benchmark on Windows. No game, global keys or real profile."""

import ctypes as ct
import os
import socket
import tempfile
from pathlib import Path
from statistics import median, quantiles
from time import monotonic, perf_counter, process_time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")

from PySide6.QtCore import QRect, QTimer
from PySide6.QtWidgets import QApplication

from companion import window
from companion.api import Server, install_token
from companion.app import icon_folder
from companion.service import Service
from companion.session import Poller
from companion.timeline import Timeline


class Meter(Timeline):
    start = None

    def __init__(self):
        super().__init__(True)
        self.frames = []
        self.crossings = {}
        self.previous = set()
        self.pending = []
        self.max_error = 0

    def sprites(self):
        for cue, rect, image in super().sprites():
            if self.start is not None:
                if rect.left() > 204:
                    self.previous.add(cue.at)
                elif cue.at in self.previous:
                    self.previous.remove(cue.at)
                    self.pending.append(cue)
            yield cue, rect, image

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.start is not None:
            wall = perf_counter() - self.start
            self.frames.append(wall)
            self.max_error = max(self.max_error, abs(wall - self.t))
            for cue in self.pending:
                self.crossings[cue.at] = (wall - cue.at) * 1000
                print(cue.at, cue.label, round(self.crossings[cue.at], 2), "ms", flush=True)
            self.pending.clear()


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    window.bounds = lambda *_: QRect(0, 0, 3840, 2160)
    with tempfile.TemporaryDirectory() as temp, socket.socket() as empty:
        empty.bind(("127.0.0.1", 0))
        folder = Path(temp)
        service = Service(folder / "test.sqlite", icon_folder())
        api = Server(service, install_token(folder))
        poller = Poller(service, f"http://127.0.0.1:{empty.getsockname()[1]}")
        poller.start()
        ui = window.Window(service, False)
        strip = ui.overlay = Meter()
        ui.show()
        app.processEvents()
        ui.hide()
        print("pid", os.getpid(), ui.pack.warning(service.get(1)) or "pack complete", flush=True)
        begin, cpu = perf_counter(), process_time()
        counts = []

        def resources():
            count = ct.c_ulong()
            ct.windll.kernel32.GetProcessHandleCount(ct.c_void_p(-1), ct.byref(count))
            counts.append(count.value)

        sampler = QTimer()
        sampler.timeout.connect(resources)
        sampler.start(5000)

        def probe():
            print(
                "idle CPU % core",
                (process_time() - cpu) * 100 / (perf_counter() - begin),
                flush=True,
            )
            ui.control("start")
            QTimer.singleShot(800, pause)

        def pause():
            ui.control("toggle")
            frozen = strip.t

            def restart():
                if strip.t != frozen or frozen <= 0:
                    app.exit(1)
                    return
                ui.control("toggle")
                QTimer.singleShot(400, begin_run)

            QTimer.singleShot(700, restart)

        def begin_run():
            nonlocal cpu
            if strip.t < 1:
                app.exit(1)
                return
            cpu = process_time()
            strip.reference = monotonic()
            strip.start = perf_counter()
            ui.control("start")
            print("running", strip.size(), flush=True)

        def finish():
            if strip.start is None or strip.isVisible():
                return
            duration = perf_counter() - strip.start
            print("independent GetTickCount64 seconds", monotonic() - strip.reference)
            strip.start = None
            gaps = [(b - a) * 1000 for a, b in zip(strip.frames, strip.frames[1:])]
            errors = list(strip.crossings.values())
            print("duration", duration, "CPU % core", (process_time() - cpu) * 100 / duration)
            print(
                "frames", len(strip.frames), "p99/max gap ms", quantiles(gaps, n=100)[98], max(gaps)
            )
            print("max paint age ms", strip.max_error * 1000, "handles", min(counts), max(counts))
            print("median/max crossing ms", median(errors), max(errors))
            passed = (
                list(strip.crossings) == [c.at for c in service.get(1).visible]
                and service.snapshot()["status"] == "Complete"
                and duration >= 275
            )
            ui.control("toggle")
            passed = passed and strip.isVisible() and strip.t < 0.1
            app.exit(0 if passed else 1)

        ui.timer.timeout.connect(finish)
        QTimer.singleShot(10000, probe)
        QTimer.singleShot(310000, lambda: app.exit(1))
        try:
            return app.exec()
        finally:
            ui.shutdown()
            poller.stop_event.set()
            poller.join(2)
            api.close()
            service.engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
