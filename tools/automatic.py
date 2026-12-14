"""Exercise the actual poller and Qt paint loop against a timed, local retail stand-in."""

import argparse
import json
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from threading import Thread
from time import monotonic, perf_counter

from tools.benchmark import Meter, Poller, QApplication, QRect, Service, icon_folder, window


def main(fractional):
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    app.setStyle("Fusion")
    foreground = True
    window.bounds = lambda *_: QRect(0, 0, 3840, 2160) if foreground else None
    samples = []
    phase = "loading"
    origin = 0

    class Retail(BaseHTTPRequestHandler):
        def do_GET(self):
            now = perf_counter()
            elapsed = max(0, now - origin)
            screens = {
                "loading": ["ScreenBackgroundSC2/Menu"],
                "score": ["ScreenScore/ScreenScore"],
            }
            if self.path == "/game":
                t = elapsed if fractional else int(elapsed)
                if phase == "restart":
                    t = 1
                elif phase != "match":
                    t = 0
                else:
                    samples.append((elapsed, t))
                payload = {
                    "displayTime": t,
                    "players": [{"result": "Undecided"}],
                    "isReplay": False,
                }
            else:
                payload = {"activeScreens": screens.get(phase, [])}
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

        def log_message(self, *args):
            pass

    with (
        tempfile.TemporaryDirectory() as temp,
        ThreadingHTTPServer(("127.0.0.1", 0), Retail) as server,
    ):
        Thread(target=server.serve_forever, daemon=True).start()
        service = Service(Path(temp) / "test.sqlite", icon_folder())
        ui = window.Window(service, False)
        strip = ui.overlay = Meter()
        ui.show()
        app.processEvents()
        ui.hide()
        poll = Poller(service, f"http://127.0.0.1:{server.server_port}")
        begin = perf_counter()
        last = -1
        regressions = 0
        interruptions = 0
        first = None
        hidden_at = None
        ref = 0
        passed = False

        def observe():
            nonlocal phase, origin, ref, last, regressions, interruptions
            nonlocal first, hidden_at, passed, foreground
            wall = perf_counter()
            state = service.snapshot()
            if wall - begin > 295 or state["manual"] or ui.isVisible():
                app.exit(1)
                return
            if phase == "loading" and state["status"] == "Menu / loading" and not strip.isVisible():
                phase = "match"
                origin = wall + 1.28
                ref = monotonic() + 1.28
                strip.start = origin
                print(
                    "fractional" if fractional else "integer",
                    ui.pack.warning(service.get(1)) or "pack complete",
                    flush=True,
                )
            elif phase == "match":
                if strip.isVisible():
                    if first is None:
                        first = wall - origin
                        print("first visible at", round(first, 4), flush=True)
                    if strip.t < last:
                        regressions += 1
                    last = strip.t
                elif state["status"] == "Complete":
                    hidden_at = wall - origin
                    print("cutoff", hidden_at, "independent ticks", monotonic() - ref, flush=True)
                    strip.start = None
                    phase = "score"
                elif first is not None:
                    interruptions += 1
            elif phase == "score" and state["status"] == "Menu / loading" and not strip.isVisible():
                phase = "restart"
            elif phase == "restart" and strip.isVisible() and 1 <= strip.t < 2:
                foreground = False
                phase = "away"
            elif phase == "away" and not strip.isVisible():
                foreground = True
                phase = "return"
            elif phase == "return" and strip.isVisible():
                passed = True
                app.quit()

        ui.timer.timeout.connect(observe)
        poll.start()
        try:
            app.exec()
        finally:
            ui.shutdown()
            poll.stop_event.set()
            poll.join(2)
            server.shutdown()
            service.engine.dispose()
        errors = list(strip.crossings.values())
        print(
            "samples",
            len(samples),
            "painted frames",
            len(strip.frames),
            "regressions",
            regressions,
            "hidden ticks in match",
            interruptions,
        )
        print("score / restart / foreground simulation", passed)
        if errors:
            print("min / median / max delay ms", min(errors), median(errors), max(errors))
            print("first / last delay ms", errors[0], errors[-1])
            if not fractional:
                # Integer edges cannot be confirmed until the server reports them.
                waits = [
                    1000 * (next(w for w, t in samples if t >= cue) - cue)
                    for cue in strip.crossings
                ]
                residuals = [e - w for e, w in zip(errors, waits, strict=True)]
                print("median poll wait ms", median(waits))
                print("median / max post-sample ms", median(residuals), max(residuals))
        return int(
            not (
                passed
                and not poll.is_alive()
                and not regressions
                and not interruptions
                and hidden_at >= 275
                and list(strip.crossings) == [c.at for c in service.get(1).visible]
            )
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fractional", action="store_true")
    raise SystemExit(main(parser.parse_args().fractional))
