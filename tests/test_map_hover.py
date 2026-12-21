"""Replay cards use verified map archives. These tests run without SC2 or the network."""

import json
from hashlib import sha256
from struct import pack
from types import SimpleNamespace
from zipfile import ZipFile

import httpx
import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtTest import QTest

from companion import discovery, imports, map_depot, map_preview
from companion.map_depot import LADDER, MapCard, archive, remember_map, resolve
from companion.map_hover import MapHover
from companion.maps import LADDER_MAPS
from companion.planning.reference import GAME5_HASH
from companion.sidebar import OpeningList
from companion.vods import card_links

ORIGIN = "a" * 64
MAP = "b" * 64


def test_replay_lookup_uses_exact_edition_and_keeps_ladder_status_separate(tmp_path):
    assert set(LADDER_MAPS) == LADDER.keys()
    assert MapCard("[ESL] Blackrock", "").in_pool
    assert not MapCard("Blackrock II LE", "").in_pool
    assert MapCard("", GAME5_HASH).title == "King Sejong Station LE"
    card = MapCard("Blackrock LE", ORIGIN)
    assert resolve(tmp_path, card) == (LADDER[card.name], True)
    remember_map(tmp_path, ORIGIN, MAP)
    assert resolve(tmp_path, card) == (MAP, False)
    assert resolve(tmp_path, MapCard("Blackrock LE", "c" * 64)) == (LADDER[card.name], True)
    remember_map(tmp_path, GAME5_HASH, MAP)
    assert resolve(tmp_path, MapCard("", GAME5_HASH)) == (map_depot.REVIEWED[GAME5_HASH][1], False)
    remember_map(tmp_path, "../not-a-replay", MAP)
    remember_map(tmp_path, ORIGIN, "not-a-map")
    assert resolve(tmp_path, MapCard("", ORIGIN)) == (MAP, False)
    assert resolve(tmp_path, MapCard("Unknown", ""))[0] is None


def test_local_import_only_remembers_replay_and_map_digests(tmp_path, monkeypatch):
    monkeypatch.setattr(imports, "decode_replay", lambda data: SimpleNamespace(map_hash=MAP))
    monkeypatch.setattr(imports, "replay_builds", lambda *_: [SimpleNamespace(origin=ORIGIN)])
    imports.replay(b"local game", folder=tmp_path)
    assert resolve(tmp_path, MapCard("Imported", ORIGIN)) == (MAP, False)
    assert [f.name for f in tmp_path.rglob("*") if f.is_file()] == [ORIGIN]


def test_resolve_legacy_catalog_rechecks_pack_and_replay_hash(tmp_path, monkeypatch):
    import sc2reader

    data = b"the exact game"
    digest = sha256(data).hexdigest()
    files = tmp_path / "discover" / "files"
    files.mkdir(parents=True)
    src = files / "sample.zip"
    with ZipFile(src, "w") as games:
        games.writestr("other.SC2Replay", b"unrelated")
        games.writestr("game.SC2Replay", data)
    key = sha256(src.read_bytes()).hexdigest()
    path = src.rename(files / key)
    monkeypatch.setitem(
        discovery.EVENTS, "event", discovery.Event("Cup", {}, {"one": key}, "", True)
    )

    def load(stream, *, load_level, load_map):
        assert stream.read() == data and load_level == 1 and not load_map
        return SimpleNamespace(map_hash=MAP)

    monkeypatch.setattr(sc2reader, "load_replay", load)
    card = MapCard("Map", digest, "Cup")
    assert resolve(tmp_path, card) == (MAP, False)
    assert resolve(tmp_path, MapCard("Map", ORIGIN, "Cup"))[0] is None
    path.write_bytes(b"replaced")
    assert discovery.verified_replay(path, True, digest) is None
    assert resolve(tmp_path, card) == (MAP, False)


def test_archive_checks_local_bytes_and_requests_only_the_map_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    content = b"map"
    key = sha256(content).hexdigest()
    folder = tmp_path / "Blizzard Entertainment" / "Battle.net" / "Cache" / key[:2] / key[2:4]
    folder.mkdir(parents=True)
    local = folder / f"{key}.s2ma"
    local.write_bytes(content)
    requests = []

    def fetch(request):
        requests.append(str(request.url))
        if request.url.host.startswith("eu-"):
            return httpx.Response(302, headers={"location": "https://example.com/redirect"})
        return httpx.Response(200, content=content)

    transport = httpx.MockTransport(fetch)
    assert archive(key, transport=transport) == content
    assert not requests
    local.write_bytes(b"bad")
    assert archive(key, transport=transport) == content
    assert local.read_bytes() == b"bad"
    assert requests == [
        f"https://{r}-s2-depot.classic.blizzard.com/{key}.s2ma" for r in ("eu", "us")
    ]
    with pytest.raises(ValueError, match="Unexpected map"):
        archive(MAP, transport=transport)
    with pytest.raises(ValueError, match="Invalid map"):
        archive("../bad", transport=transport)
    monkeypatch.setattr(map_depot, "MAX_MAP", 2)
    with pytest.raises(ValueError, match="too large"):
        archive(key, transport=transport)


def sample():
    info = SimpleNamespace(camera_left=10, camera_bottom=20, camera_right=134, camera_top=156)
    # A non-square map on a power-of-two canvas with different horizontal and vertical padding.
    header = pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, 128, 256, 24, 0x20)
    tga = header + b"\x30\x20\x10" * (128 * 256) + bytes(8) + b"TRUEVISION-XFILE.\0"
    objects = b"""<PlacedObjects>
        <ObjectPoint Type="StartLoc" Position="20,30,0"/>
        <ObjectPoint Type="StartLoc" Position="50,70,0"/>
        <ObjectUnit UnitType="XelNagaTower" Position="90,130,0"/>
        <ObjectUnit UnitType="XelNagaTower" Position="2,2,0"/>
        <ObjectUnit UnitType="MineralField" Position="15,28,0"/>
        <ObjectUnit UnitType="RichMineralField" Position="25,27,0"/>
        <ObjectUnit UnitType="VespeneGeyser" Position="27,25,0"/>
    </PlacedObjects>"""
    return map_preview.terrain(info, tga, objects)


def test_annotated_preview_has_real_proportions_and_usable_disk_cache(app, tmp_path, monkeypatch):
    data = sample()
    assert data.air == "50" and data.spawns == 2 and data.towers == 1
    assert (data.size, data.width, data.height) == ("Small", 124, 136)
    assert abs(data.image.width() / data.image.height() - 124 / 136) < 0.002
    assert map_preview.air_distance([(0, 0), (0, 30), (40, 0), (40, 30)]) == "30–50"
    monkeypatch.setattr(map_depot, "archive", lambda key: b"map")
    monkeypatch.setattr(map_preview, "render", lambda raw: data)
    assert map_preview.preview(tmp_path, MAP) == data
    (png,) = (tmp_path / "map-previews").glob("*.png")
    map_preview.preview.cache_clear()
    monkeypatch.setattr(map_depot, "archive", lambda key: pytest.fail("unnecessary request"))
    assert map_preview.preview(tmp_path, MAP) == data
    data.image.setText(
        "melee", json.dumps({"width": "123", "height": None, "towers": 3, "spawns": 4, "air": "1"})
    )
    assert data.image.save(str(png))
    assert map_preview.cached_preview(png) is None
    with pytest.raises(ValueError):
        map_preview.preview(tmp_path, "invalid")
    map_preview.preview.cache_clear()


def test_preview_reloads_routes_added_from_local_archive(app, tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    content = b"local map"
    key = sha256(content).hexdigest()
    local = map_depot.cache_file(key)
    local.parent.mkdir(parents=True)
    local.write_bytes(content)
    base = sample()
    mpq = object()

    def load(data):
        assert data == content
        return base, mpq

    def route_labels(archive, spawns):
        assert archive is mpq and spawns == base.spawns
        return "Short", "Typical", "Long"

    monkeypatch.setattr(map_depot, "archive", lambda key: pytest.fail("unnecessary request"))
    monkeypatch.setattr(map_preview, "load", load)
    monkeypatch.setattr(map_preview, "route_labels", route_labels)
    enriched = map_preview.enrich_routes(tmp_path, key, base)
    assert (enriched.ground, enriched.natural, enriched.third) == ("Short", "Typical", "Long")
    assert map_preview.preview(tmp_path, key) == enriched
    map_preview.preview.cache_clear()


def test_preview_still_renders_when_cache_directory_is_blocked(app, tmp_path, monkeypatch):
    blocked = tmp_path / "map-previews"
    blocked.write_bytes(b"occupied")
    data = sample()
    monkeypatch.setattr(map_depot, "archive", lambda key: b"map")
    monkeypatch.setattr(map_preview, "render", lambda raw: data)
    assert map_preview.preview(tmp_path, MAP) == data
    assert blocked.read_bytes() == b"occupied"
    map_preview.preview.cache_clear()


def test_hover_discards_stale_results_on_movement_and_on_close(app, tmp_path, monkeypatch):
    cards = OpeningList(tmp_path)
    cards.show()
    popup = MapHover(cards, tmp_path)
    a, b = MapCard("Rainfall LE", ORIGIN), MapCard("Oceanborn", MAP)
    requested = []

    def queue(card):
        requested.append(card)
        popup.busy = True

    monkeypatch.setattr(popup, "load", queue)
    try:
        box = QRect(0, 0, 280, 96)
        popup.request(a, box, box.center())
        popup.request(b, box, box.center())
        assert requested == [a]
        popup.finish(a, sample(), False)
        assert requested == [a, b] and popup.result is None
        popup.finish(b, None, False)
        assert popup.isVisible() and popup.hint == "Map preview unavailable"
        popup.request(a, box, box.center())
        popup.dismiss()
        popup.finish(a, sample(), False)
        assert not popup.isVisible() and popup.card is None
    finally:
        cards.close()
        cards.deleteLater()


def test_hover_opens_beside_card_and_yields_to_link_and_scroll(app, tmp_path, monkeypatch):
    cards = OpeningList(tmp_path)
    cards.resize(302, 162)
    cards.hover.setInterval(5)
    result = sample()
    monkeypatch.setattr(map_preview, "preview", lambda folder, key: result)
    for _ in range(4):
        cards.add_opening(
            None,
            "Game",
            "",
            "TvZ",
            "",
            (),
            links=card_links(GAME5_HASH),
            map_card=MapCard("", GAME5_HASH),
        )
    try:
        cards.show()
        app.processEvents()
        cards.viewport().grab()
        point = QPoint(21, 12)
        QTest.mouseMove(cards.viewport(), point)
        for _ in range(60):
            QTest.qWait(10)
            if cards.map_hover and cards.map_hover.result:
                break
        popup = cards.map_hover
        assert popup and popup.isVisible() and popup.result is result
        assert popup.screen().availableGeometry().contains(popup.geometry())
        _, boxes = cards.itemDelegate().regions[0]
        QTest.mouseMove(cards.viewport(), boxes[0][1].center())
        assert not popup.isVisible()
        QTest.mouseMove(cards.viewport(), point)
        QTest.qWait(50)
        assert popup.isVisible()
        cards.verticalScrollBar().setValue(50)
        assert not popup.isVisible()
    finally:
        cards.close()
        cards.deleteLater()


def test_hover_pool_labels_and_route_distance_metadata(app, tmp_path, monkeypatch):
    from companion.ladder import LADDER

    cards = OpeningList(tmp_path)
    cards.show()
    popup = MapHover(cards, tmp_path)
    # Both results are supplied by finish() below. Avoid a concurrent map lookup.
    monkeypatch.setattr(popup, "load", lambda card: None)
    box = QRect(0, 0, 280, 96)
    base = sample()
    try:
        # Enriching a live-pool map populates relative ground, natural, and third labels.
        enriched = map_preview.enrich_routes(tmp_path, LADDER["Blackrock LE"], base, "Blackrock LE")
        assert enriched.ground in {"Short", "Typical", "Long", "Varies"}
        assert enriched.natural in {"Short", "Typical", "Long", "Varies"}
        assert enriched.third in {"Short", "Typical", "Long", "Varies"}

        # Footer expands when route labels are present vs absent.
        popup.request(MapCard("Taito Citadel LE", ORIGIN), box, box.center())
        popup.finish(popup.card, base, False)
        compact_h = popup.height()
        popup.request(MapCard("Blackrock LE", ORIGIN), box, box.center())
        popup.finish(popup.card, enriched, False)
        expanded_h = popup.height()
        assert expanded_h > compact_h
        assert not popup.grab().isNull()

        # cached_preview round-trips route labels and rejects invalid values.
        png = tmp_path / "map-previews" / f"v1-{MAP}.png"
        png.parent.mkdir(parents=True, exist_ok=True)
        meta = {k: v for k, v in vars(enriched).items() if k != "image"}
        enriched.image.setText("melee", json.dumps(meta))
        assert enriched.image.save(str(png))
        loaded = map_preview.cached_preview(png)
        assert loaded is not None
        assert (loaded.ground, loaded.natural, loaded.third) == (
            enriched.ground,
            enriched.natural,
            enriched.third,
        )

        meta["ground"] = "Huge"
        enriched.image.setText("melee", json.dumps(meta))
        assert enriched.image.save(str(png))
        assert map_preview.cached_preview(png) is None
    finally:
        cards.close()
        cards.deleteLater()
