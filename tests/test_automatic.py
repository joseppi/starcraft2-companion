"""Automatic-mode edge cases. All times are seconds on independent simulated clocks."""

from threading import Event

import pytest

from companion.session import Clock, Poller
from companion.window import Window


def sample(clock, t, now, screens=(), **kwargs):
    clock.update(
        {"displayTime": t, "players": [{"result": "Undecided"}], "isReplay": False},
        {"activeScreens": list(screens)},
        now,
        **kwargs,
    )


def test_late_ui_does_not_repeat_crossing():
    clock = Clock()
    sample(clock, 17.88, 0)
    shown = clock.elapsed(0.3)
    sample(clock, 17.88, 0.32, ["Pause"], sampled=0.08)
    sample(clock, 17.88, 0.6)
    assert clock.status == "Game paused" and clock.elapsed(2) == shown
    sample(clock, 17.95, 2.1, sampled=2)
    assert clock.elapsed(2.1) == shown
    sample(clock, 18.2, 2.5, sampled=2.25)
    assert clock.elapsed(2.5) == pytest.approx(18.45)


@pytest.mark.parametrize("fractional", [False, True])
def test_three_hour_clock_with_poll_jitter(fractional):
    clock = Clock()
    last = 0
    # Attach mid-second. The phase changes slightly across successive responses.
    for index in range(43200):
        now = 53.809 + index * 0.25 + (index % 7) * 0.001
        sample(clock, now if fractional else int(now), now + 0.009, sampled=now)
        shown = clock.elapsed(now + 0.011)
        assert last <= shown <= now + 0.011 + 1e-8
        if index >= 1:
            assert now + 0.011 - shown <= (0.001 if fractional else 0.26)
        last = shown


def test_repeated_timestamps_and_pause():
    c = Clock()
    for now in (1, 1, 1.25, 1.5, 1.75, 2):
        sample(c, 1, now)
        assert c.elapsed(now) == min(now, 1.999)
    sample(c, 1, 2.25)
    assert c.status == "Game paused" and c.elapsed(100) == 1.999
    sample(c, 2, 100)
    assert c.elapsed(100) == 2
    sample(c, 2.125, 100.125)
    sample(c, 2.125, 100.75)
    assert c.elapsed(200) == pytest.approx(2.425)


def test_confirm_restarts_and_discard_single_stale_sample():
    c = Clock()
    for n in range(100):
        start = n * 400
        sample(c, 0, start)
        sample(c, 1, start + 1)
        sample(c, 119, start + 119)
        sample(c, 118, start + 119.25)
        assert c.elapsed(start + 119.3) >= 119
        sample(c, 119, start + 119.5)
        assert c.elapsed(start + 119.5) == 119.5
        sample(c, 275, start + 275)
        sample(c, 1, start + 276)
        assert c.elapsed(start + 276) >= 275
        sample(c, 1, start + 276.25)
        assert c.elapsed(start + 276.25) == 1
        sample(c, 3, start + 278)
        sample(c, 3, start + 279, ["ScreenScore/ScreenScore"])
        assert c.sample == -1 and c.elapsed(start + 280) == 0


def test_auto_cutoff_needs_confirmed_time(service, monkeypatch):
    now = 0
    monkeypatch.setattr("companion.service.monotonic", lambda: now)
    c = service.clock
    sample(c, 274.95, now)
    now = 1
    sample(c, 274.95, now)
    assert service.snapshot()["visible"] and service.snapshot()["elapsed"] < 275
    sample(c, 275, 2)
    assert service.snapshot()["status"] == "Complete"
    sample(c, 274.95, 2.25)
    assert service.snapshot()["status"] == "Complete"


def test_new_clock_ignores_outstanding_response(monkeypatch, service):
    entered, release, returned = Event(), Event(), Event()

    class Response:
        def __init__(self, path):
            self.path = path

        def raise_for_status(self):
            return self

        def json(self):
            if self.path == "/game":
                return {"displayTime": 99, "isReplay": False, "players": [{}]}
            entered.set()
            release.wait(2)
            returned.set()
            return {"activeScreens": []}

    monkeypatch.setattr("httpx.Client.get", lambda self, path: Response(path))
    poll = Poller(service)
    old = service.clock
    poll.start()
    try:
        assert entered.wait(2)
        service.control("start")
        release.set()
        assert returned.wait(2)
    finally:
        release.set()
        poll.stop_event.set()
        poll.join(2)
    assert old.sample == -1 and service.snapshot()["manual"]


def test_hidden_library_and_no_game_window(app, service, monkeypatch):
    now = 1
    monkeypatch.setattr("companion.service.monotonic", lambda: now)
    w = Window(service, False)
    assert "Waiting for SC2" in w.status.text()
    assert w.activate.text() == "Using as default" and not hasattr(w, "start")
    assert w.help.text() == "Start SC2 to practice."
    sample(service.clock, 0, now, ["ScreenBackgroundSC2/Home", "ScreenBackgroundSC2/Menu"])
    w.tick()
    assert "Waiting for match" in w.status.text() and not w.overlay.isVisible()
    sample(service.clock, 10, now)
    w.tick()
    assert w.overlay.isVisible() and not w.isVisible()
    w.native = True
    monkeypatch.setattr("companion.window.find_game", lambda: None)
    w.next_bounds = 0
    w.tick()
    assert not w.overlay.isVisible()
    service.clock.fail(2)
    w.tick()
    assert "disconnected" in w.status.text() and "Reconnecting" in w.help.text()
    w.control("start")
    assert w.overlay.isVisible() and service.snapshot()["manual"]
    w.shutdown()


def test_replay_picker_cancel_keeps_private_clipboard_and_selection(app, service, replay_picker):
    assert app.platformName() == "offscreen"
    app.clipboard().setText("existing clipboard")
    window = Window(service, False)

    picker, replay = replay_picker
    try:
        window.import_build()
        picker.assert_called_once_with(
            window, "Open replay", str(replay.parent), "SC2 replay (*.SC2Replay)"
        )
        assert app.clipboard().text() == "existing clipboard"
        assert (
            not window.collections[True].history
            and not window.collections[True].replays
            and service.active == service.selected == 1
        )
    finally:
        window.shutdown()


def test_integer_phase_sweep():
    """Do not paint an integer cue before a sample confirms it, even after a stall."""
    for millisecond in range(250):
        delay = millisecond / 1000
        c = Clock()
        sample(c, 16, 16 + delay)
        for offset in (0.25, 0.5, 0.75):
            sample(c, 16, 16 + delay + offset)
        assert c.elapsed(17 + delay) < 17
        sample(c, 17, 17 + delay)
        assert c.elapsed(17 + delay) == 17
        assert c.elapsed(30) < 18


def test_live_toggle_and_manual_override(app, service, monkeypatch):
    now = 30.125
    monkeypatch.setattr("companion.service.monotonic", lambda: now)
    w = Window(service, False)
    sample(service.clock, 30.125, now)
    w.tick()
    assert w.overlay.t == 30.125 and w.overlay.isVisible()
    w.control("visibility")
    now = 50.25
    sample(service.clock, 50.25, now)
    w.tick()
    assert not w.overlay.isVisible() and "Hidden" in w.status.text()
    w.control("visibility")
    assert w.overlay.t == 50.25
    w.control("toggle")
    sample(service.clock, 100, now)
    now += 1
    w.tick()
    assert w.overlay.t == 1
    w.control("auto")
    assert not w.overlay.isVisible() and "Waiting for SC2" in w.status.text()
    sample(service.clock, 51.25, now)
    w.tick()
    assert w.overlay.isVisible() and w.overlay.t == 51.25
    w.shutdown()
