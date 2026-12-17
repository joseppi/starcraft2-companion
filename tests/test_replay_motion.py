import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion.browsing import match_data
from companion.opponents.tracker import FPS
from companion.replay_field import Battlefield, Mark
from companion.replay_motion import Motion, Order, legs


def test_queued_route_can_be_interrupted_and_stopped():
    unit = Mark(0, 1, "Marine", 10, 10, "army", tag=1)
    commands = [
        Order(0, (13, 10)),
        Order(1, (13, 20), queued=True),
        Order(30, (30, 12)),
        Order(40, None),
    ]
    path = list(legs(unit, commands, 100, None))

    def at(frame):
        return next(leg.at(frame) for leg in path if leg.start <= frame < leg.stop)

    assert at(10).x > 10 and at(10).y == 10
    assert at(25).x == 13 and at(25).y > 10
    assert at(40).x > 13 and at(40).x == at(80).x
    assert not at(0).estimated and at(1).estimated


def test_next_recorded_position_overrides_prediction():
    unit = Mark(10, 1, "Marine", 10, 10, "army", tag=1)
    path = list(legs(unit, [Order(15, (80, 10))], 400, (25, 30)))
    assert path[0].a == (10, 10)
    assert path[-1].stop == 400
    assert path[-1].b == pytest.approx((25, 30))


def test_idle_unit_stays_visible_between_orders_sightings_and_death(monkeypatch):
    born = Mark(10, 1, "Marine", 10, 10, "army", tag=1, until=1000)
    seen = Mark(1000, 1, "Marine", 15, 11, "army", tag=1, until=1500)
    field = Battlefield((), (seen,), (), (born,))
    game = SimpleNamespace(frames=1600, tracker_events=[])
    monkeypatch.setattr("companion.replay_motion.orders", lambda *_: {1: [Order(400, (13, 10))]})
    motion = Motion(field, game)

    assert not motion.at(9)
    assert motion.at(399) == (born,)
    (arrived,) = motion.at(800)
    assert (arrived.x, arrived.y) == (13, 10) and arrived.estimated
    assert motion.at(1000) == (seen,)
    assert motion.at(1499) == (seen,)
    assert not motion.at(1500)
    assert motion.at(800) == (arrived,)


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional ByuN vs Dark game 5")
def test_game_five_motion_and_backwards_seek():
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    match = match_data.decode(raw)
    archive = SimpleNamespace(original=lambda origin: raw)
    prepared = match_data.with_battlefield(match, archive)
    motion = prepared.motion
    frame = round(1150 * FPS)
    first = motion.at(frame)
    later = {m.tag: m for m in motion.at(frame + 12)}
    scene = match.battlefield.at(frame)
    expected = {m.tag for m in (*scene.births, *scene.sightings)}
    assert len(first) == len(expected)
    assert {m.tag for m in first} == expected
    assert {m.owner for m in first if m.estimated and m.tag in later and later[m.tag].x != m.x} == {
        1,
        2,
    }
    assert motion.at(frame) == first
    sample = next(m for m in match.battlefield.sightings if m.frame > frame and m.visible(m.frame))
    assert sample in motion.at(sample.frame)
    assert all(m.visible(frame) for m in first)
