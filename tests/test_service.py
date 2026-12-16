import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic, sleep
from types import SimpleNamespace

import httpx
import pytest

from companion.api import Server, install_token
from companion.model import Settings, seed
from companion.service import Service
from companion.session import Clock, Poller


def test_persistence(service, tmp_path):
    b = seed()
    b.cues[1].enabled = False
    b.cutoff = 185
    key = service.save(b)
    service.patch(key, {"favorite": True, "name": "Copy"})
    service.configure(Settings(scale=1.2))
    other = Service(tmp_path / "library.sqlite")
    assert other.active == 1 and other.selected == key and other.settings.scale == 1.2
    copy = other.get(key)
    assert copy.favorite and not copy.cues[1].enabled and len(copy.cues) == 21
    assert len(copy.visible) == 12
    other.choose(key, True)
    other.delete(key)
    assert other.active == 0 and other.selected == 1
    other.delete(1)
    other.engine.dispose()
    empty = Service(tmp_path / "library.sqlite")
    assert not empty.builds
    empty.engine.dispose()


def test_concurrent(service):
    with ThreadPoolExecutor(5) as pool:
        keys = list(pool.map(lambda i: service.save(seed()), range(15)))
    assert len(set(keys)) == 15
    with pytest.raises(ValueError):
        service.patch(1, {"cutoff": 1})
    assert service.get(1).cutoff == 275


def test_control(service, monkeypatch):
    t = 0
    monkeypatch.setattr("companion.service.monotonic", lambda: t)
    for _ in range(1000):
        service.control("start")
        t += 123.25
        assert service.control("toggle")["elapsed"] == 123.25
        t += 12
        assert service.control("toggle")["elapsed"] == 123.25
        t += 151.75
        assert not service.snapshot()["visible"]
        assert service.control("reset")["elapsed"] == 0
    assert service.control("toggle")["visible"]
    assert not service.control("visibility")["visible"]
    assert not service.control("auto")["manual"]


def test_clock():
    c = Clock()

    def sample(t, wall, screens=None, replay=False):
        c.update(
            {"displayTime": t, "isReplay": replay, "players": [{}]},
            {"activeScreens": screens or []},
            wall,
        )

    sample(0, 0)
    assert c.status == "Menu / loading"
    for n in range(1, 2000):
        for fraction in (0, 0.25, 0.5, 0.75):
            sample(n, n + fraction)
            assert c.elapsed(n + fraction) == n + fraction
    sample(1999, 2001)
    frozen = c.elapsed(2001)
    assert c.elapsed(2010) == frozen
    sample(1999, 2011, ["Menu"])
    sample(1999, 2012)
    assert c.status == "Game paused" and c.elapsed(2012) == frozen
    sample(2000, 2013)
    c.fail(2013.2)
    assert c.elapsed(2020) == pytest.approx(2000.2)
    sample(3.125, 2021)
    sample(3.375, 2021.25)
    assert c.elapsed(2021.35) == pytest.approx(3.475)
    sample(30, 2022, replay=True)
    assert c.status == "Replay"


def practice_mirror():
    from test_browsing import event, game

    replay = game(
        "Terran",
        "Terran",
        events=[
            event("UnitInitEvent", 200, 1002, 2, "SupplyDepot"),
            event("UnitDoneEvent", 300, 1002),
            event("UnitInitEvent", 250, 1005, 5, "SupplyDepot"),
            event("UnitDoneEvent", 350, 1005),
        ],
    )
    for e in replay.tracker_events:
        if e.unit_type_name == "COMMANDCENTER":
            e.unit_type_name = "CommandCenter"
    for player in replay.players:
        player.team = SimpleNamespace(number=player.team_id)
    replay.events = replay.tracker_events
    replay.base_build = 90000
    return replay


def test_loopback(service, tmp_path, monkeypatch):
    token = install_token(tmp_path)
    assert (
        install_token(tmp_path) == token
        and token.encode() not in (tmp_path / "api.token").read_bytes()
    )
    server = Server(service, token)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.port}", trust_env=False) as c:
            assert c.get("/builds").status_code == 401
            c.headers.update({"Authorization": "Bearer " + token})
            assert c.get("/builds", headers={"Origin": "null"}).status_code == 401
            assert c.get("/builds", headers={"Host": "example.org"}).status_code == 401
            assert (
                c.post(
                    "/imports/replay",
                    content=b"bad",
                    headers={"Content-Type": "application/octet-stream"},
                ).status_code
                == 422
            )
            for path, body in (
                ("/imports/spawning-tool", {"url": "https://lotv.spawningtool.com/23543/"}),
                ("/imports/text", {"text": "0:05 Depot"}),
            ):
                assert c.post(path, json=body).status_code == 410
            starter = c.get("/builds/1").json()
            assert c.post("/builds", json=starter).status_code == 422
            assert c.patch("/builds/1", json={"favorite": True}).json()["favorite"]
            assert c.patch("/builds/1", json={"source": "Replay"}).status_code == 422

            monkeypatch.setattr("companion.imports.decode_replay", lambda data: practice_mirror())
            result = c.post(
                "/imports/replay",
                content=b"MPQ mirror",
                headers={"Content-Type": "application/octet-stream"},
            )
            first, second = result.raise_for_status().json()
            assert [b["track"]["pid"] for b in (first, second)] == [2, 5]
            assert len(service.builds) == 1
            for change in (
                {"source": "Clipboard"},
                {"origin": "0" * 64},
                {"track": second["track"]},
                {"cues": second["cues"]},
            ):
                assert c.post("/builds", json=first | change).status_code == 422
            build = first | {"name": "Reviewed", "favorite": True, "cutoff": 90}
            key = c.post("/builds", json=build).raise_for_status().json()["id"]
            assert service.selected == service.active == 1
            assert service.get(key).track.pid == 2 and not service.replays.cards()
            route = f"/builds/{key}"
            assert c.patch(route, json={"track": second["track"]}).status_code == 422
            assert c.patch(route, json={"name": "Test"}).json()["name"] == "Test"
            assert c.get(route).json()["name"] == "Test"
            assert c.post(route + "/activate").json()["active"] == key
            assert c.post("/session/control", json={"action": "start"}).json()["manual"]
            assert c.get("/session").json()["visible"]
            assert c.delete(route).status_code == 200
            assert c.get(route).status_code == 404
    finally:
        server.close()
    assert not server.thread.is_alive()


def test_real_polling(service):
    game = {"displayTime": 45, "isReplay": False, "players": [{}]}
    ui = {"activeScreens": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(game if self.path == "/game" else ui).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    poll = Poller(service, f"http://127.0.0.1:{server.server_port}")
    poll.start()

    def wait(status):
        end = monotonic() + 3
        while service.snapshot()["status"] != status and monotonic() < end:
            sleep(0.025)
        assert service.snapshot()["status"] == status

    try:
        wait("In game")
        wait("Game paused")
        game.update(displayTime=46)
        wait("In game")
        ui.update(activeScreens=["ScoreScreen"])
        wait("Menu / loading")
        assert not service.snapshot()["visible"]
        game.update(isReplay=True)
        wait("Replay")
        game.update(displayTime=1, isReplay=False)
        ui.update(activeScreens=[])
        wait("In game")
        server.shutdown()
        server.server_close()
        wait("SC2 disconnected")
    finally:
        poll.stop_event.set()
        poll.join(3)
        server.shutdown()
        server.server_close()


def test_token_and_busy_port(service, tmp_path):
    import socket

    unrelated = tmp_path / "api.tmp"
    unrelated.write_bytes(b"keep")
    token = install_token(tmp_path)
    assert unrelated.read_bytes() == b"keep"
    assert install_token(tmp_path) == token
    path = tmp_path / "api.token"
    path.write_bytes(b"damaged")
    with pytest.raises(OSError):
        install_token(tmp_path)
    assert path.read_bytes() == b"damaged"
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        with pytest.raises(OSError):
            Server(service, token, busy.getsockname()[1])
        api = Server(service, token)
        assert api.port != busy.getsockname()[1]
        api.close()


def test_disarm_and_rearm_after_restart(service, tmp_path):
    service.configure(Settings(icons=str(tmp_path), opacity=0.65))
    service.control("disarm")
    service.engine.dispose()
    db = tmp_path / "library.sqlite"
    for active in (0, 1):
        fresh = Service(db)
        assert fresh.active == active and fresh.selected == 1
        assert fresh.settings.icons == str(tmp_path) and fresh.settings.opacity == 0.65
        fresh.choose(1, True)
        fresh.engine.dispose()


def test_invalid_draft_cannot_corrupt_library(service):
    b = seed()
    b.cutoff = 36000
    with pytest.raises(ValueError):
        service.save(b, 1)
    assert service.get(1).cutoff == 275
    b.cutoff = 100
    key = service.save(b)
    b.cutoff = 0
    assert service.get(key).cutoff == 100
