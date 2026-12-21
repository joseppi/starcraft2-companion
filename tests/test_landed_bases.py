"""A recovered landing site belongs to one uninterrupted grounded interval."""

from types import SimpleNamespace

import pytest
from test_browsing import event

from companion.browsing import replay_landings
from companion.opponents.compiler import LandingOrder
from companion.replay_field import FieldRecorder
from companion.replay_timeline import build_timelines

TAG = 7 << 18


def landed(monkeypatch, *changes, known=True):
    events = [
        event("UnitBornEvent", 0, TAG, 2, "CommandCenter", location=(10, 10)),
        event("UnitTypeChangeEvent", 10, TAG, 2, "CommandCenterFlying"),
        event("UnitTypeChangeEvent", 20, TAG, 2, "CommandCenter"),
        *changes,
    ]
    recorder = FieldRecorder()
    options = {"origin": "d" * 64, "players": (2, 5), "end": 800}
    assert build_timelines(events, recorder=recorder, **options) == build_timelines(
        events, **options
    )
    order = LandingOrder(15, "LANDCOMMANDCENTER", (40.5, 50.5), frozenset({TAG}))
    commands = {"LANDCOMMANDCENTER": [order]} if known else {}
    monkeypatch.setattr(replay_landings, "player_commands", lambda *_: commands)
    game = SimpleNamespace(players=[SimpleNamespace(pid=2)], frames=800)
    return replay_landings.restore(recorder.finish(), game)


@pytest.mark.parametrize("name", ["Orbital Command", "Planetary Fortress"])
def test_landed_upgrade_keeps_site_until_death(monkeypatch, name):
    upgrade = event("UnitTypeChangeEvent", 30, TAG, 2, name.replace(" ", ""))
    field = landed(monkeypatch, upgrade, event("UnitDiedEvent", 40, TAG))
    for frame, expected in [
        (40, None),
        (39, name),
        (30, name),
        (29, "Command Center"),
        (20, "Command Center"),
        (19, None),
        (30, name),
    ]:
        sites = field.at(frame).structures
        if expected is None:
            assert not sites
        else:
            (site,) = sites
            assert (site.tag, site.owner, site.name, site.x, site.y) == (
                TAG,
                2,
                expected,
                40.5,
                50.5,
            )
    unknown = landed(monkeypatch, upgrade, known=False)
    assert not unknown.at(20).structures and not unknown.at(30).structures


@pytest.mark.parametrize(
    "boundary",
    [
        event("UnitTypeChangeEvent", 35, TAG, 2, "OrbitalCommandFlying"),
        event("UnitOwnerChangeEvent", 35, TAG, 5),
    ],
)
def test_upgraded_landing_stops_at_boundary(monkeypatch, boundary):
    field = landed(
        monkeypatch, event("UnitTypeChangeEvent", 30, TAG, 2, "OrbitalCommand"), boundary
    )
    assert field.at(34).structures
    assert not field.at(35).structures


@pytest.mark.parametrize("frame", [30, 35])
def test_upgrade_defers_to_recorded_position(monkeypatch, frame):
    upgrade = event("UnitTypeChangeEvent", 30, TAG, 2, "OrbitalCommand")
    changes = [upgrade]
    if frame == 30:
        upgrade.location = (70, 80)
    else:
        changes.append(event("UnitPositionsEvent", frame, positions=[(7, (70, 80))]))
    field = landed(monkeypatch, *changes)
    (previous,) = field.at(frame - 1).structures
    assert (previous.x, previous.y) == (40.5, 50.5)
    (site,) = field.at(frame).structures
    assert (site.name, site.x, site.y) == ("Orbital Command", 70.5, 80.5)
