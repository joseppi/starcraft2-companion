"""Counts belong to one local force, including in mirror matchups and after a seek."""

from collections import Counter
from itertools import combinations
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QImage

from companion.browsing.army_groups import army_symbols
from companion.browsing.battlefield import ReplayCamera
from companion.replay_field import Battlefield, Mark


def layout(units, zoom=1, width=900, **options):
    viewport = QRectF(0, 0, width, width)
    scale = width / 150 * zoom

    def locate(mark):
        return viewport.center() + QPointF(mark.x - 75, 75 - mark.y) * scale

    return army_symbols(units, locate, scale, zoom, viewport, **options)


@pytest.mark.parametrize("width", [500, 900, 1400])
def test_local_counts_keep_opposing_armies_and_their_badges_apart(width):
    units = [
        Mark(0, owner, name, 75, 75, "army", tag=i)
        for owner, name, count in [(2, "Marine", 27), (2, "Medivac", 2), (5, "Marine", 12)]
        for i in range(count)
    ]
    units.extend(Mark(0, 2, "Marine", 115, y, "army") for y in (70, 71, 72))
    symbols = layout(units, width=width)
    assert sorted((s.members[0].owner, s.members[0].name, len(s.members)) for s in symbols) == [
        (2, "Marine", 3),
        (2, "Marine", 27),
        (2, "Medivac", 2),
        (5, "Marine", 12),
    ]
    assert all(not a.bounds.intersects(b.bounds) for a, b in combinations(symbols, 2))
    assert all(s.badge.center().y() > s.center.y() for s in symbols)
    assert all(len({(m.owner, m.name) for m in s.members}) == 1 for s in symbols)


def test_zoom_reveals_squads_then_individuals_without_losing_or_moving_units():
    units = [Mark(0, 2, "Stalker", x, 75, "army", tag=x) for x in (70, 72, 78, 80)]
    initial = layout(units)
    assert [len(s.members) for s in initial] == [4]
    assert [len(s.members) for s in layout(units, 3)] == [2, 2]
    close = layout(units, 8)
    assert [s.members for s in close] == [[u] for u in units]
    assert [s.center.x() for s in close] == [450 + (u.x - 75) * 48 for u in units]
    assert layout(units) == initial
    assert [u.x for u in units] == [70, 72, 78, 80]


def test_a_stream_of_reinforcements_cannot_merge_distant_fronts():
    units = [Mark(0, 5, "Zergling", 75, y, "army", tag=y) for y in range(50, 101, 2)]
    symbols = layout(units)
    assert 2 < len(symbols) < 6
    assert all(max(m.y for m in s.members) - min(m.y for m in s.members) <= 18 for s in symbols)
    assert Counter(m.tag for s in symbols for m in s.members) == Counter(u.tag for u in units)


@pytest.mark.parametrize("threshold", [0.1, 0.2, 0.3, 0.5])
@pytest.mark.parametrize("direction", [(0, 1), (1, 0), (0.6, 0.8)])
def test_close_up_uses_the_fraction_of_a_sprite_diameter_even_on_diagonals(threshold, direction):
    unit = Mark(0, 2, "Marine", 75, 75, "army")
    for zoom in (4, 8):
        scale = 6 * zoom
        diameter = layout([unit], zoom)[0].size
        for extra, count in ((-0.01, 2), (0.01, 1)):
            distance = (1 - threshold - extra) * diameter / scale
            x, y = (75 + distance * component for component in direction)
            other = Mark(0, 2, "Marine", x, y, "army")
            symbols = layout([unit, other], zoom, overlap=threshold)
            assert len(symbols) == count
            assert sum(len(s.members) for s in symbols) == 2


def test_offsets_fade_away_and_close_up_counts_move_without_displacing_a_unit():
    units = [Mark(0, owner, "Marine", 75, 75, "army", tag=i) for owner in (2, 5) for i in range(2)]
    center = QPointF(450, 450)
    wide, middle, close = (layout(units, zoom) for zoom in (2, 3, 4))
    assert (
        (wide[0].center - center).manhattanLength()
        > (middle[0].center - center).manhattanLength()
        > 0
    )
    assert all(s.center == center and len(s.members) == 2 for s in close)
    assert not close[0].badge.intersects(close[1].badge)
    assert all(not s.badge.contains(center) for s in close)


def test_close_zoom_keeps_small_overlaps_and_uses_the_replay_position_at_an_edge():
    # At 8× the icon is 34 pixels across. The default allows 10.2 pixels of overlap.
    units = [Mark(0, 2, "Marine", 75 + dx / 48, 75, "army") for dx in (0, 24)]
    assert [s.center for s in layout(units, 8)] == [QPointF(450, 450), QPointF(474, 450)]
    units[1] = Mark(0, 2, "Marine", 75 + 23 / 48, 75, "army")
    (pair,) = layout(units, 8)
    assert pair.center == QPointF(461.5, 450)
    edge = Mark(0, 2, "Marine", 75, 75 - 448 / 48, "army")
    (pair,) = layout([edge, edge], 8)
    assert pair.center == QPointF(450, 898)
    assert QRectF(0, 0, 900, 900).contains(pair.badge)


@pytest.mark.parametrize("x,y", [(1, 1), (149, 149), (75, 1)])
def test_counts_stay_inside_the_map_when_armies_meet_at_an_edge(x, y):
    units = [
        Mark(0, owner, kind, x, y, "army")
        for owner in (2, 5)
        for kind in ("Marine", "Marauder", "Medivac", "Ghost", "Viking")
        for _ in range(3)
    ]
    symbols = layout(units, width=500)
    assert len(symbols) == 10
    assert all(QRectF(0, 0, 500, 500).contains(s.bounds) for s in symbols)
    assert all(not a.bounds.intersects(b.bounds) for a, b in combinations(symbols, 2))


def test_replay_camera_groups_only_army_and_updates_counts_on_death_and_rewind(app, monkeypatch):
    camera = ReplayCamera()
    camera.resize(900, 900)
    camera.bounds = (0, 0, 150, 150)
    camera.tile = QImage(16, 16, QImage.Format.Format_RGB32)
    camera.tile.fill(Qt.GlobalColor.black)
    camera.slots = {2: 0}
    camera.colors = ("#70bdff",)
    camera.sides = (SimpleNamespace(player="A", race="Terran", pid=2),)
    camera.art = {"Terran": object()}
    monkeypatch.setattr(camera, "icon_tile", lambda *_: camera.tile)
    workers = tuple(
        Mark(0, 2, kind, 50, 50, "army")
        for kind in ("SCV", "Drone", "Probe", "MULE")
        for _ in range(2)
    )
    sites = tuple(Mark(0, 2, "Factory", x, 45, "structure") for x in (40, 45))
    troops = (
        Mark(0, 2, "Marine", 73, 75, "army", tag=1),
        Mark(0, 2, "Marine", 77, 75, "army", tag=2, until=60, estimated=True),
    )
    camera.field = Battlefield(sites, (), (), (*workers, *troops))
    camera.seek(59)
    assert camera.mobile == troops  # No orders are available in a tracker-only replay.
    # Workers on an active assignment still draw separately from the army.
    camera.motion = SimpleNamespace(on_map=lambda frame: camera.field.at(frame).births)
    camera.seek(59)
    initial = camera.grab().toImage()
    assert len(camera.hits) == len(workers) + len(sites) + 1
    assert sum("Factory" in tip for _, _, tip in camera.hits) == 2
    assert all(
        sum(kind in tip for _, _, tip in camera.hits) == 2 for kind in {w.name for w in workers}
    )
    ((badge, tip),) = camera.labels
    assert "2 × Marine" in tip and "1 of 2 positions estimated" in tip
    assert badge.center().y() > camera.hits[-1][0].y()
    camera.magnify(8)
    camera.grab()
    assert len(camera.hits) == 2 and not camera.labels
    camera.reset()
    camera.seek(60)
    camera.grab()
    assert not camera.labels and "Marine" in camera.hits[-1][2]
    camera.seek(59)
    assert camera.grab().toImage() == initial
