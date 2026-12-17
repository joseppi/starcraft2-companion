"""Play paints only between observations, even if the UI runs faster than SC2."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QWidget

from companion.model import Settings, seed
from companion.planning.spec import LOOPS
from companion.play import hud
from companion.play.telemetry import Event, Sample
from companion.timeline import Pack, Timeline


@pytest.fixture
def display(app, monkeypatch):
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    host = SimpleNamespace(
        service=SimpleNamespace(settings=Settings()),
        overlay=Timeline(overlay=True),
        macro=QWidget(),
        pack=Pack(""),
    )
    practice = hud.PracticeHud(host, seed())
    practice.begin(1)
    yield practice
    practice.reset()


def observation(loop, minerals=500, events=(), **kwargs):
    return Sample(loop, minerals, 0, 14, 15, 14, events, **kwargs)


@pytest.mark.parametrize("speed", [3, 6, 16])
def test_stalls_never_cross_a_byun_target_early(display, speed):
    display.host.service.settings.speed = speed
    display.begin(1)
    strip = display.host.overlay
    highlights = strip.highlights
    tracked = frozenset(name for name, _ in display.targets)
    events = ()
    last = 0
    for (name, number), (cue, target) in display.targets.items():
        for offset in (-2, -1, 0):
            loop = target + offset
            sample = observation(loop, events=events, tracked=tracked)
            display.update(sample, loop)
            events = ()
            for delay in (0, 0.096, 0.6):
                assert display.paint(loop + delay)
                assert last <= strip.t <= sample.seconds
                assert strip.next_cue() is cue
                state = highlights.state(cue, strip.t, cue)
                assert state == ("ready" if offset else "now")
                assert highlights.badge(cue, state, strip.t) == ("IN 1s" if offset else "NOW")
                assert highlights.delay(cue, cue) is None
                icon = next(rect for c, rect, _ in strip.sprites(cue) if c is cue)
                assert icon.left() - strip.axis()[0] == pytest.approx(-offset * speed / LOOPS)
                last = strip.t
        events = (Event(target, name, number, "started"),)


def test_animation_is_bounded_by_real_samples_and_freezes_on_repeat(display):
    strip = display.host.overlay
    display.update(observation(200), 2)
    display.update(observation(202), 2.1)
    assert display.paint(2.15)
    assert strip.t == pytest.approx(201 / LOOPS)
    display.update(observation(202), 2.2)
    for now in (2.2, 2.4, 3.1):
        assert display.paint(now)
        assert strip.t == 202 / LOOPS
    assert display.anchor == 2.1
    assert not display.paint(3.21)
    display.update(observation(225), 4.1)
    assert display.paint(4.1) and strip.t == 225 / LOOPS
    display.begin(2)
    display.update(observation(0), 5)
    assert display.paint(5.1) and strip.t == 0


def test_observation_crossing_target_releases_immediately_and_delay_is_confirmed(display):
    strip = display.host.overlay
    cue, target = display.targets["Supply Depot", 1]
    states = strip.highlights
    display.update(observation(target - 1), 1)
    assert states.state(cue, cue.at + 1, cue) == "ready"
    display.update(observation(target + 1), 1.1)
    assert display.paint(1.1)
    assert strip.t == (target + 1) / LOOPS
    assert states.state(cue, strip.t, cue) == "now"
    assert states.delay(cue, cue) is None
    display.update(observation(target + 3), 1.2)
    assert display.paint(1.2) and strip.t < (target + 3) / LOOPS
    assert states.delay(cue, cue) == "+0.1s"


def test_countdown_uses_the_current_match_price(display):
    cue, target = display.targets["Supply Depot", 1]
    states = display.host.overlay.highlights
    for loop, minerals, badge in [
        (target - 68, 0, ""),
        (target - 67, 25, "IN 3s · NEED 65 M"),
        (target - 44, 90, "IN 2s"),
        (target - 1, 89, "IN 1s · NEED 1 M"),
        (target, 89, "NEED 1 M"),
        (target, 90, "NOW"),
    ]:
        display.update(observation(loop, minerals, mineral_costs=(("Supply Depot", 90),)), loop)
        assert states.badge(cue, states.state(cue, 0, cue), 0) == badge


def test_cutoff_and_result_require_an_observation(display):
    cutoff = round(display.build.cutoff * LOOPS)
    display.update(observation(cutoff - 1), 1)
    assert display.paint(1.99)
    assert display.host.overlay.t == (cutoff - 1) / LOOPS
    display.update(observation(cutoff), 2)
    assert not display.paint(2)
    display.begin(2)
    display.update(observation(100, result="Defeat"), 3)
    assert not display.paint(3)
