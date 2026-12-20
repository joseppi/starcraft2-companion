"""Offline estimates for the selected Custom Match map. No game or map download."""

from dataclasses import replace
from math import dist, sqrt
from types import SimpleNamespace
from unittest.mock import Mock
from xml.etree import ElementTree

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPainter

from companion.map_preview import Preview
from companion.opponents.terrain import Base, Terrain
from companion.play import map_routes as maps
from companion.play.map_guide import plot
from companion.play.session import Opening
from companion.play.setup import LaunchPanel
from companion.play.ticket_art import PlayArt


def grid(starts=((4.5, 5.5), (43.5, 5.5)), *, blocked=(), cliffs=(), sites=()):
    width, height = 48, 32
    walk = bytearray([1] * (width * height))
    levels = [64] * len(walk)
    for x, y in blocked:
        walk[y * width + x] = 0
    for x, y in cliffs:
        levels[y * width + x] = 128
    return Terrain(
        width,
        height,
        bytes(walk),
        bytes(walk),
        tuple(levels),
        starts,
        tuple(Base(p, (p,), ()) for p in (*starts, *sites)),
        (),
        bounds=(0, 0, width, height),
    )


def test_distance_includes_diagonals_but_never_cuts_a_corner_or_cliff():
    start, end = (3.5, 3.5), (4.5, 4.5)
    leg = maps.paths(grid(), start, [end])[end]
    assert leg.tiles == pytest.approx(sqrt(2))
    assert leg.path == (start, end)
    for board in (grid(blocked=[(4, 3)]), grid(cliffs=[(4, 3)])):
        route = maps.paths(board, start, [end])[end]
        assert route.tiles == 2
        assert route.path == (start, (3.5, 4.5), end)
    assert not maps.paths(grid(), (-1, 3), [end])
    assert not maps.paths(grid(), start, [(48, 3), (-1, 2)])


def test_detour_and_missing_expansions_do_not_invent_open_ground():
    wall = [(22, y) for y in range(32)]
    board = grid(blocked=wall[:18])
    guide = maps.routes((board,))
    assert guide.ground[0].tiles > guide.air[0].tiles == 39
    assert (22.5, 18.5) in guide.ground[0].path
    assert not guide.natural and not guide.third
    with pytest.raises(ValueError, match="starting routes"):
        maps.routes((grid(blocked=wall),))


def test_expansions_use_both_starts_and_measure_from_natural_to_third():
    board = grid(sites=((12.5, 5.5), (19.5, 5.5), (34.5, 5.5), (26.5, 5.5)))
    guide = maps.routes((board,))
    assert [leg.tiles for leg in guide.natural] == [8, 9]
    assert [leg.tiles for leg in guide.third] == [7, 8]
    assert all(n.path[-1] == t.path[0] for n, t in zip(guide.natural, guide.third, strict=True))
    assert maps.span(leg.tiles for leg in guide.natural) == "8–9"


def test_distance_labels_require_agreement_across_spawns():
    def legs(*values):
        return tuple(maps.Leg(n, ()) for n in values)

    assert maps.route_length(legs(163, 191), "ground") == ""
    assert maps.route_length(legs(162, 166), "ground") == "Short"
    assert maps.route_length(legs(181, 190), "ground") == "Long"
    candidates = SimpleNamespace(natural=legs(30, 34), third=legs(38, 42))
    assert "Long walk to third" in maps.expansion_note(candidates, "Probe")
    candidates.natural = legs(24, 25)
    assert "Short walk to natural" in maps.expansion_note(candidates, "Drone")


def test_four_start_guide_measures_all_pairs_without_editing_the_original(monkeypatch):
    objects = b"""<Objects>
      <ObjectPoint Type="StartLoc" Position="4.5,5.5,0"/>
      <ObjectPoint Type="StartLoc" Position="43.5,5.5,0"/>
      <ObjectPoint Type="StartLoc" Position="4.5,25.5,0"/>
      <ObjectPoint Type="StartLoc" Position="43.5,25.5,0"/>
      <ObjectUnit UnitType="DestructibleRock" Position="21,17,0"/>
    </Objects>"""
    archive = SimpleNamespace(read_file={"Objects": objects, "MapInfo": b"original"}.get)

    def parse(view):
        markers = ElementTree.fromstring(view.read_file("Objects"))
        assert view.read_file("MapInfo") == b"original"
        assert markers[-1].get("UnitType") == "DestructibleRock"
        return grid(tuple(maps.position(m) for m in markers[:-1]))

    monkeypatch.setattr(maps, "approximate", parse)
    guide = maps.routes(maps.boards(archive, 4))
    assert archive.read_file("Objects") == objects
    assert len(guide.air) == len(guide.ground) == 6
    assert maps.span(leg.tiles for leg in guide.air) == "20–44"
    assert guide.ground[0].tiles == 20
    assert len({leg.path for leg in guide.air}) == 6
    for air, ground in zip(guide.air, guide.ground, strict=True):
        assert air.path == (ground.path[0], ground.path[-1])
        assert air.tiles == dist(*air.path)
    with pytest.raises(ValueError):
        maps.boards(archive, 3)


def test_cache_follows_the_bytes_and_retains_preview_on_incomplete_terrain(monkeypatch):
    info = SimpleNamespace(spawns=2)
    decode = Mock(return_value=(info, object()))
    monkeypatch.setattr(maps, "load", decode)
    monkeypatch.setattr(maps, "boards", Mock(side_effect=[(grid(),), ValueError("No terrain")]))
    reader = maps.MapReader()
    first = reader.read(b"a")
    assert first[1] and reader.read(b"a") is first
    assert reader.read(b"b") == (info, None)
    assert decode.call_count == 2
    decode.side_effect = ValueError("Invalid archive")
    with pytest.raises(ValueError, match="Invalid archive"):
        reader.read(b"invalid")


@pytest.mark.parametrize(
    ("race", "army", "expected"),
    [
        ("Terran", (("Reaper", 2), ("Hellion", 4), ("Marine", 0)), ("Hellion", "Medivac", "SCV")),
        (
            "Zerg",
            (("Zergling", 14), ("Roach", 16), ("Corruptor", 3)),
            ("Roach", "Corruptor", "Drone"),
        ),
        ("Protoss", (("Stalker", 3), ("Phoenix", 2)), ("Stalker", "Phoenix", "Probe")),
        ("Protoss", (), ("Zealot", "Oracle", "Probe")),
    ],
)
def test_estimates_follow_the_opening_and_use_race_specific_examples(race, army, expected):
    assert maps.examples(Opening(1, "Player", race, "Test", "Map", army=army)) == expected


def test_preview_coordinates_follow_fitted_map_and_preserve_spawn_markers(app):
    image = QImage(240, 160, QImage.Format.Format_ARGB32)
    image.fill(0)
    start, end = (15, 25), (45, 25)
    line = maps.Leg(30, (start, end))
    with QPainter(image) as painter:
        plot(painter, QRect(20, 30, 200, 100), (10, 20, 50, 40), ((line,), (line,)), False)
    assert image.pixelColor(120, 105).alpha() > 0
    assert image.pixelColor(120, 55).alpha() == 0
    assert image.pixelColor(45, 105).alpha() == 0
    assert image.pixelColor(195, 105).alpha() == 0
    assert image.pixelColor(15, 105).alpha() == 0


def test_custom_map_switches_routes_without_affecting_the_match(app):
    panel = LaunchPanel()
    image = QImage(128, 128, QImage.Format.Format_RGB32)
    image.fill(0)
    info = Preview(image, 148, 148, 2, 2, "151")
    side = Opening(
        1, "ByuN", "Terran", "Drop", "Map", army=(("Marine", 16), ("Medivac", 2)), counted_at=6127
    )

    def leg(length):
        return (maps.Leg(length, ((10.5, 10.5), (125.5, 115.5))),)

    lines = maps.Routes((0, 0, 148, 148), leg(190), leg(151), leg(33), leg(44))
    art = Mock(spec=PlayArt)
    art.image.return_value = image
    guide = panel.terrain.guide
    panel.terrain.image = image
    panel.start.setEnabled(False)
    try:
        panel.resize(270, 475)
        panel.text_percent = 120
        panel.show()
        guide.bind(info, lines, side, art)
        app.processEvents()
        assert "17s" in guide.note
        assert "Marine ≈5:33, Medivac ≈5:16" in panel.terrain.toolTip()
        assert "≈60s" in guide.accessibleDescription() and "≈43s" in guide.accessibleDescription()
        assert not panel.grab().isNull()
        panel.expansions.click()
        assert "SCV" in guide.note and "Natural → third" in panel.terrain.toolTip()
        assert "≈8s" in guide.toolTip() and "≈11s" in guide.toolTip()
        assert guide.groups == (lines.natural, lines.third)
        assert not panel.start.isEnabled()
        guide.bind(info, lines, replace(side, race="Zerg", army=()), art)
        assert "Drone" in guide.note
        panel.main_route.click()
        assert "Zergling" in guide.toolTip() and "Mutalisk" in guide.toolTip()
        assert "e.g. Mutalisk" in guide.toolTip() and "If leaving" not in guide.toolTip()
        panel.expansions.click()
        guide.bind(info, None, None, art)
        assert panel.main_route.isChecked() and not panel.expansions.isVisible()
        assert "151 tiles by air" in guide.note and not guide.groups
        guide.clear()
        assert guide.isHidden() and not guide.rows and not guide.toolTip()
        assert LaunchPanel(replay=True).terrain.guide is None
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
