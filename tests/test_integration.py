"""Real loopback HTTP, app lifecycle, and optional source comparison."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest

from companion.api import Server
from companion.app import run
from companion.imports import replay_path
from companion.model import seed
from companion.session import Poller
from companion.window import Window


def test_application(app, tmp_path, monkeypatch):
    monkeypatch.setattr("companion.app.icon_folder", lambda: "")
    folder = tmp_path / "test"
    output = tmp_path / "screens"
    assert run(app, folder, output) == 0
    assert (output / "result.txt").read_text() == "PASS"
    assert not (folder / "api.port").exists()
    assert {p.stem for p in output.glob("*.png")} == {
        "library",
        "import",
        "settings",
        "rehearsal",
        "test-overlay",
        "overlay",
        "overlay-4k",
        "overlay-example",
        "overlay-practice",
        "benchmark",
        "recall",
        "maps",
        "loading-preview",
        "picker",
        "macro-cycle",
    }


def test_failed_smoke_closes_its_window(app, tmp_path, monkeypatch):
    shown = []

    def fail_after_show(_app, window, *_):
        window.show()
        assert window.isVisible()
        shown.append(window)
        raise AssertionError("failed smoke check")

    monkeypatch.setattr("companion.app.icon_folder", lambda: "")
    monkeypatch.setattr("companion.app.smoke", fail_after_show)
    folder = tmp_path / "test"
    with pytest.raises(AssertionError, match="failed smoke check"):
        run(app, folder, tmp_path / "screens")
    (window,) = shown
    assert not window.isVisible()
    assert not (folder / "api.port").exists()


def test_recall_uses_only_enabled_steps_before_cutoff(app, service):
    window = Window(service, False)
    try:
        b = seed()
        b.cues[1].enabled = False
        b.cutoff = 86
        preview = window.preview
        preview.load(b, window.pack, service.settings)
        preview.recall.click()
        drill = preview.drill
        assert set(drill.choices.buttons) == {"Supply Depot", "Refinery"}
        drill.submit("Supply Depot")
        drill.submit("Refinery")
        assert drill.session.finished and not drill.session.misses
        preview.load(seed(), window.pack, service.settings)
        assert preview.drill is None and not preview.splitter.isHidden()
    finally:
        window.shutdown()


def test_desktop_via_http(app, service, monkeypatch):
    game = {"displayTime": 123, "players": [{"result": "Undecided"}], "isReplay": False}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(
                json.dumps(game if self.path == "/game" else {"activeScreens": []}).encode()
            )

        def log_message(self, *args):
            pass

    fake = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=fake.serve_forever, daemon=True).start()
    window = Window(service, False)
    # Use native client coordinates with an isolated foreground handle.
    from types import SimpleNamespace

    from PySide6.QtCore import QRect

    from companion import windows
    from companion.dialogs import Preferences
    from companion.timeline import placement

    active = [10]

    def client_rect(hwnd, ptr):
        ptr._obj.right, ptr._obj.bottom = 1920, 1080
        return True

    def origin(hwnd, ptr):
        ptr._obj.x, ptr._obj.y = 250, 125
        return True

    display = SimpleNamespace(
        name=lambda: "display",
        geometry=lambda: QRect(0, 0, 3072, 1728),
        devicePixelRatio=lambda: 1.25,
    )
    monkeypatch.setattr(
        windows,
        "QGuiApplication",
        SimpleNamespace(screens=lambda: [display], primaryScreen=lambda: display),
    )
    monkeypatch.setattr(
        windows,
        "user",
        SimpleNamespace(
            GetForegroundWindow=lambda: active[0],
            IsWindowVisible=lambda h: True,
            IsIconic=lambda h: False,
            GetClientRect=client_rect,
            ClientToScreen=origin,
        ),
    )
    monkeypatch.setattr("companion.window.find_game", lambda: 10)
    window.native = True
    poller = Poller(service, f"http://127.0.0.1:{fake.server_port}")
    api = Server(service, "test")
    poller.start()
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{api.port}",
            trust_env=False,
            headers={"Authorization": "Bearer test"},
        ) as client:

            def until(status):
                deadline = monotonic() + 3
                while monotonic() < deadline:
                    app.processEvents()
                    if client.get("/session").json()["status"] == status:
                        window.tick()
                        return
                    sleep(0.02)
                pytest.fail(status)

            until("In game")
            assert window.overlay.isVisible() and 123 <= window.overlay.t <= 124
            client_area = QRect(200, 100, 1536, 864)
            assert window.overlay.geometry() == placement(client_area, service.settings)
            active[0] = 20
            window.next_bounds = 0
            window.tick()
            assert not window.overlay.isVisible()
            trial = Preferences(window)
            trial.show()
            monkeypatch.setattr(trial, "isActiveWindow", lambda: active[0] == 20)
            trial.test.click()
            assert window.overlay.geometry() == placement(display.geometry(), service.settings)
            active[0] = 10
            window.next_bounds = 0
            window.tick()
            assert window.overlay.geometry() == placement(client_area, service.settings)
            active[0] = 30
            window.next_bounds = 0
            window.tick()
            assert not window.overlay.isVisible()
            active[0] = 10
            trial.reject()
            assert window.overlay.isVisible() and not window.trial
            game.update(displayTime=275)
            until("Complete")
            assert not window.overlay.isVisible()
            game.update(displayTime=1)
            until("In game")
            assert window.overlay.t < 2
            window.control("start")
            game.update(isReplay=True)
            sleep(0.4)
            assert client.get("/session").json()["manual"]
            window.control("auto")
            until("Replay")
            assert not window.overlay.isVisible()
            game.update(isReplay=False, displayTime=50)
            until("In game")
            game.update(players=[{"result": "Victory"}, {"result": "Defeat"}])
            until("Menu / loading")
            assert not window.overlay.isVisible()
    finally:
        poller.stop_event.set()
        poller.join(2)
        window.shutdown()
        fake.shutdown()
        fake.server_close()
        api.close()


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional user-owned Game 5 fixture")
def test_game_five():
    (result,) = replay_path(Path(os.environ["SC2_TEST_REPLAY"]))
    assert result.player == "ByuN" and result.matchup == "TvZ"
    assert result.cutoff == 275
    assert [c.label for c in result.visible] == [c.label for c in seed().visible]
    assert result.visible[3].at == 1949 / 22.4 and result.visible[14].at == 4478 / 22.4
    assert result.visible[18].at == 5822 / 22.4


def test_api_candidates_expire_on_restart_even_if_json_claims_a_replay(service, monkeypatch):
    from test_service import practice_mirror

    monkeypatch.setattr("companion.imports.decode_replay", lambda data: practice_mirror())

    def request(path, **kwargs):
        server = Server(service, "test")
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{server.port}",
                trust_env=False,
                headers={"Authorization": "Bearer test"},
            ) as client:
                return client.post(path, **kwargs)
        finally:
            server.close()

    preview = (
        request(
            "/imports/replay",
            content=b"MPQ example",
            headers={"Content-Type": "application/octet-stream"},
        )
        .raise_for_status()
        .json()[0]
    )
    assert request("/builds", json=preview).status_code == 422
    assert list(service.builds) == [1]


def test_http_loading_pause_hiccup_restart(app, service):
    """Use a real worker and sockets, including a stalled /ui while Qt still ticks."""
    from threading import Event

    from PySide6.QtTest import QTest

    game = {"players": [{"result": "Undecided"}], "displayTime": 0, "isReplay": False}
    ui = {"activeScreens": ["Loading"]}
    hang = Event()
    entered = Event()
    unavailable = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if unavailable.is_set():
                self.close_connection = True
                return
            if self.path == "/ui" and hang.is_set():
                entered.set()
                sleep(0.72)
            self.send_response(200)
            self.end_headers()
            try:
                self.wfile.write(json.dumps(game if self.path == "/game" else ui).encode())
            except OSError:
                pass

        def log_message(self, *args):
            pass

    fake = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=fake.serve_forever, daemon=True).start()
    poller = Poller(service, f"http://127.0.0.1:{fake.server_port}")
    window = Window(service, False)
    ticks = []
    window.timer.timeout.connect(lambda: ticks.append(monotonic()))

    def wait(status):
        end = monotonic() + 4
        while monotonic() < end:
            QTest.qWait(20)
            if service.snapshot()["status"] == status:
                window.tick()
                return window.overlay.t
        pytest.fail(f"{service.snapshot()['status']} while waiting for {status}")

    poller.start()
    try:
        wait("Menu / loading")
        assert not window.overlay.isVisible()
        ui["activeScreens"] = []
        game["displayTime"] = 123
        assert 123 <= wait("In game") < 124
        paused = wait("Game paused")
        assert 123 <= paused < 124
        ui["activeScreens"] = ["Menu"]
        wait("Menu / loading")
        ui["activeScreens"] = []
        assert wait("Game paused") == paused
        game["displayTime"] = 124.125
        assert 124.125 <= wait("In game") < 124.5
        hang.set()
        assert entered.wait(1)
        ticks.clear()
        wait("SC2 disconnected")
        assert len(ticks) > 5 and not window.overlay.isVisible()
        hang.clear()
        unavailable.set()
        frozen = service.snapshot()["elapsed"]
        QTest.qWait(1150)
        assert service.snapshot()["elapsed"] == frozen
        game["displayTime"] = 140.375
        unavailable.clear()
        assert 140.375 <= wait("In game") < 141
        assert wait("Game paused") < 141
        game["displayTime"] = 275
        wait("Complete")
        assert not window.overlay.isVisible()
        game["displayTime"] = 0
        wait("Menu / loading")
        game["displayTime"] = 1
        assert 1 <= wait("In game") < 2
    finally:
        window.shutdown()
        poller.stop_event.set()
        poller.join(2)
        fake.shutdown()
        fake.server_close()
        assert not poller.is_alive() and not window.timer.isActive()
