"""Replay terrain uses verified local map layers and retains the standard preview fallback."""

from struct import pack
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage, QPainter

from companion import map_depot, map_preview
from companion.browsing.battlefield import local_terrain
from companion.play.roster import Catalog
from companion.replay_terrain import detailed_tile, mask_plane


def layers():
    # The playable area crops four tiles from every side, with a red upper-left
    # quadrant surrounded by blue. The MPQ stores the bottom row of blocks first.
    info = SimpleNamespace(
        width=24, height=24, camera_left=4, camera_right=20, camera_bottom=4, camera_top=20
    )
    solid = b"\xff" * (64 * 64 // 2)
    empty = bytes(len(solid))
    top_left = empty * 6 + solid + empty * 2
    other = bytes(255 - v for v in top_left)
    masks = pack("<4sI4xII44x", b"MASK", 102, 192, 192) + top_left + other + empty * 54
    height = pack("<4sIII48x", b"SMAP", 102, 25, 25) + pack("<i", 65536) * 625
    archive = SimpleNamespace(read_file={"t3TextureMasks": masks, "t3SyncHeightMap": height}.get)
    header = pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, 16, 16, 24, 0x20)
    red, blue = b"\x10\x20\xa0", b"\xa0\x20\x10"
    tga = header + (red * 4 + blue * 12) * 4 + blue * 192 + bytes(8) + b"TRUEVISION-XFILE.\0"
    objects = b"""<PlacedObjects>
        <ObjectPoint Type="StartLoc" Position="6,6,0"/>
        <ObjectPoint Type="StartLoc" Position="18,18,0"/>
        <ObjectUnit UnitType="MineralField" Position="14,8,0"/>
    </PlacedObjects>"""
    return archive, info, tga, objects


def test_native_mask_order_crop_and_orientation_match_the_playable_area():
    data = bytes(64) + b"\xe3" + bytes(2047) + b"\x17" * 2048
    mask = mask_plane(data, 128, 64, 0)
    assert [mask.getpixel((x, 0)) for x in (0, 1, 64, 65)] == [238, 51, 17, 119]

    archive, info, tga, _ = layers()
    raw = QImage.fromData(tga, "TGA")
    tile = detailed_tile(archive, info, raw)
    assert tile.size().toTuple() == (128, 128)
    assert tile.pixelColor(31, 31).red() > 100
    assert tile.pixelColor(32, 31).blue() > 100
    assert tile.pixelColor(31, 32).blue() > 100
    assert tile.pixelColor(100, 100).blue() > 100


@pytest.mark.parametrize("bad", ["t3TextureMasks", "t3SyncHeightMap", "compression"])
def test_unreadable_optional_layers_preserve_preview_and_project_landmarks_at_zoom(bad):
    archive, info, tga, objects = layers()
    standard = map_preview.terrain(info, tga, objects)
    read = archive.read_file

    def missing(name):
        if bad == "compression":
            raise RuntimeError("Unsupported compression")
        return read(name)[:-1] if name == bad else read(name)

    archive.read_file = missing
    replay = map_preview.terrain(info, tga, objects, archive=archive)
    assert replay.bounds == standard.bounds == (4, 4, 20, 20)
    assert replay.image.size() == standard.image.size()
    tile = replay.image.copy()
    with QPainter(tile) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        replay.landmarks.paint(p, QRectF(tile.rect()))
    assert tile == standard.image
    with QPainter(tile) as p:
        replay.landmarks.paint(p, QRectF(-504, -672, 1344, 1344))
    # (14, 8) becomes (10, 12) relative to the upper-left corner.
    assert tile.pixelColor(336, 336).name() == "#74ceff"


def test_replay_prefers_the_installed_map_but_can_use_an_offline_thumbnail(tmp_path, monkeypatch):
    key = "a" * 64
    source = {key: b"local map"}
    monkeypatch.setattr(map_depot, "archive", lambda *_: pytest.fail("unexpected download"))
    monkeypatch.setattr(Catalog, "map_data", lambda _, digest: source[digest])
    archive, info, tga, objects = layers()
    preview = map_preview.terrain(info, tga, objects)
    replay = map_preview.terrain(info, tga, objects, archive=archive)
    path = tmp_path / "map-previews" / f"v1-{key}.png"
    path.parent.mkdir()
    path.touch()
    monkeypatch.setattr(map_preview, "cached_preview", lambda _: preview)

    def load(data, *, detailed):
        assert detailed and data == b"local map"
        return replay, archive

    monkeypatch.setattr(map_preview, "load", load)
    assert local_terrain(tmp_path, key) is replay
    source.clear()
    local_terrain.cache_clear()
    assert local_terrain(tmp_path, key) is preview
