"""Spectator projection. Neither a game installation nor an internet connection is needed."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtTest import QTest
from s2clientprotocol import data_pb2, raw_pb2
from s2clientprotocol import sc2api_pb2 as sc

from companion.play import arena, field


def data():
    report = sc.ResponseData()
    for i, name in enumerate(
        (
            "Drone",
            "Zergling",
            "SpawningPool",
            "Nexus",
            "SiegeTankSieged",
            "OverlordTransport",
            "Larva",
        ),
        1,
    ):
        row = report.units.add(unit_id=i, name=name)
        if name in {"Nexus", "SpawningPool"}:
            row.attributes.append(data_pb2.Structure)
    return field.kinds(report)


def observation(loop=10):
    obs = sc.Observation(
        game_loop=loop,
        player_common={
            "player_id": 2,
            "food_used": 24,
            "food_cap": 32,
            "food_army": 7,
            "food_workers": 17,
        },
    )
    for i in range(1, 8):
        item = obs.raw_data.units.add(
            unit_type=i,
            tag=i,
            owner=2,
            alliance=raw_pb2.Self,
            display_type=raw_pb2.Visible,
            build_progress=0.5 if i == 3 else 1.0,
            health=90,
            health_max=100,
            shield=10,
            shield_max=100,
            pos={"x": 30 + i, "y": 44},
        )
        if i == 6:
            item.passengers.add(unit_type=2, tag=2)
            item.passengers.add(unit_type=2, tag=8)
    return obs


def test_only_the_current_participant_contributes_to_each_projection():
    own = field.Perspective(2)
    obs = observation()
    assert own.sample(obs) is None
    own.names = data()
    for i, values in enumerate(
        (
            {"owner": 1},
            {"alliance": raw_pb2.Enemy},
            {"is_hallucination": True},
            {"display_type": raw_pb2.Snapshot},
            {"pos": {"x": float("inf")}},
            {"unit_type": 17},
        )
    ):
        default = {
            "unit_type": 2,
            "owner": 2,
            "alliance": raw_pb2.Self,
            "display_type": raw_pb2.Visible,
        }
        obs.raw_data.units.add(tag=18 + i, **(default | values))
    sample = own.sample(obs)
    assert sample.supply == 24 and sample.workers == 17 and sample.army_supply == 7
    assert {u.tag for u in sample.units} == set(range(1, 7))
    assert sample.units[2].role == "structure" and sample.units[2].progress == 0.5
    assert sample.units[4].health == 0.5
    assert dict(sample.army) == {"Zergling": 2, "Siege Tank": 1, "Transport Overlord": 1}
    assert sample.buildings == (("Nexus", 1),)
    obs.player_common.player_id = 1
    obs.game_loop = 21
    assert own.sample(obs) is None
    assert own.sample(observation(0xFFFFFFFF)) is None
    assert own.last is sample


def test_rosters_hold_their_places_when_unit_order_and_relative_counts_change():
    own = field.Perspective(2)
    own.names = data() | {3: ("Gateway", "production")}
    obs = observation()
    units = obs.raw_data.units
    units[2].build_progress = 1
    initial = own.sample(obs)
    assert initial.buildings == (("Nexus", 1), ("Gateway", 1))
    for tag in (31, 32):
        units.add().CopyFrom(units[4])
        units[-1].tag = tag
    units.reverse()
    obs.game_loop += 4
    updated = own.sample(obs)
    assert updated.buildings == initial.buildings
    assert dict(updated.army)["Siege Tank"] == 3
    assert list(dict(updated.army)) == list(dict(initial.army))


def test_deaths_are_confirmed_across_skipped_ticks_but_loading_cargo_is_not_a_death():
    own = field.Perspective(2)
    own.names = data()
    own.sample(observation())
    pulse = observation(11)
    pulse.raw_data.event.dead_units.extend([1, 200])
    assert own.sample(pulse) is None
    obs = observation(13)
    del obs.raw_data.units[:2]
    frame = own.sample(obs)
    assert [m.tag for m in frame.deaths] == [1]
    assert dict(frame.army)["Zergling"] == 2
    obs.game_loop = 50
    assert not own.sample(obs).deaths


def test_zoom_identifies_tech_buildings_without_cluttering_the_full_map(app, monkeypatch):
    view = arena.Camera()
    view.art = SimpleNamespace(races={"Zerg": object()})
    view.sides = [SimpleNamespace(race="Zerg")]
    pool = field.Marker(1, "Spawning Pool", "structure", 0, 0, 1.5, 1, 1, False)
    drawn = []
    monkeypatch.setattr(arena.shared, "paint_icon", lambda p, a, r, name: drawn.append(name))
    canvas = QImage(100, 100, QImage.Format.Format_ARGB32)
    with QPainter(canvas) as p:
        for zoom in (1, 4):
            view.zoom = zoom
            view.marker(p, pool, QPointF(50, 50), QColor("red"), 8 * zoom, 0)
            assert drawn == ([] if zoom == 1 else ["Spawning Pool"])


def test_camera_can_pan_zoom_and_reset_without_any_game_handle(app):
    view = arena.Camera()
    view.resize(900, 600)
    view.bounds = (21, 13, 163, 151)
    view.show()
    try:
        app.processEvents()
        r = view.viewport()
        assert r.height() == pytest.approx(600) and r.width() < 900
        pivot = QPointF(405, 270)
        view.magnify(4, pivot)
        moved = view.viewport()
        assert (pivot.x() - r.x()) / r.width() == pytest.approx(
            (pivot.x() - moved.x()) / moved.width()
        )
        QTest.keyClick(view, Qt.Key.Key_Right)
        assert view.viewport().left() < moved.left()
        view.pan(QPointF(5000, 5000))
        assert view.viewport().left() == pytest.approx(0, abs=0.001)
        view.magnify(200)
        assert view.zoom == 12
        QTest.keyClick(view, Qt.Key.Key_Space)
        assert view.viewport() == r
    finally:
        view.close()


def test_mirror_has_two_distinguishable_colors():
    sides = [SimpleNamespace(race="Zerg")] * 2
    assert len(set(arena.scheme(sides))) == 2
