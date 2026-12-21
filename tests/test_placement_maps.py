import json
from dataclasses import FrozenInstanceError, replace
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from tools import placement_maps as maps


def test_exact_sources_and_missing_ticket(tmp_path):
    payload = b"example"
    digest = maps.digest(payload)
    missing = "a" * 64
    (tmp_path / "a.S2MA").write_bytes(payload)
    (tmp_path / "ignore.bin").write_bytes(b"ignore")
    pack = tmp_path / "maps.zip"
    with ZipFile(pack, "w") as archive:
        archive.writestr("nested/a.SC2Map", payload)
        archive.writestr("other.txt", b"ignored")
    ticket = tmp_path / "ticket.json"
    ticket.write_text(json.dumps({"plan": {"map_sha256": missing, "map_name": "Same"}}))
    refs = [maps.Reference(digest, "first", "Same"), maps.Reference.from_ticket(ticket)]
    rows = {e.digest: e for e in maps.inventory([tmp_path], references=refs)}
    assert rows.keys() == {digest, missing}
    assert rows[digest].aliases == rows[missing].aliases == ("Same",)
    assert rows[missing].tickets == (str(ticket),)
    assert rows[missing].status == "archive unavailable"
    assert rows[digest].status == "non-MPQ payload"
    assert len(rows[digest].sources) == 2
    with pytest.raises(FrozenInstanceError):
        rows[digest].geometry = "other"
    member = maps.Source(pack, "nested/a.SC2Map")
    (one,) = maps.inventory(sources=[member])
    assert one.sources == (member,)
    (missing_member,) = maps.inventory(sources=[maps.Source(pack, "missing.s2ma")])
    assert missing_member.detail == "missing member"


def test_limits_do_not_drop_next_source(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "MAX_MAP", 3)
    monkeypatch.setattr(maps, "MAX_SOURCE", 4)
    (tmp_path / "bad.s2ma").write_bytes(b"12345")
    with ZipFile(tmp_path / "maps.zip", "w") as pack:
        pack.writestr("large.s2ma", b"1234")
        pack.writestr("../good.SC2Map", b"ok")
    rows = list(maps.inventory([tmp_path]))
    assert {e.detail for e in rows if not e.digest} == {"source limit", "member limit"}
    assert rows[-1].digest == maps.digest(b"ok")
    assert not (tmp_path.parent / "good.SC2Map").exists()


def fake_archive(monkeypatch, starts=2, script=True):
    xml = "".join(f'<Point Type="StartLoc" Position="{i},{i},0"/>' for i in range(starts))
    xml += '<Unit UnitType="MineralField" Position="1,2"/><Unit UnitType="Geyser" Position="2,1"/>'
    files = {"Objects": f"<Objects>{xml}</Objects>".encode()}
    if script:
        files["MapScript.galaxy"] = b"MeleeInitUnits(); MeleeInitResources();"
    archive = Mock(block_table=[])
    archive.read_file.side_effect = files.get
    monkeypatch.setattr(maps.mpyq, "MPQArchive", lambda *a, **kw: archive)
    return archive


def test_order_independent_geometry_preserves_exact_editions(tmp_path, monkeypatch):
    fake_archive(monkeypatch)
    first = ((0.0, 0.0), (1.0, 1.0))
    t = SimpleNamespace(
        starts=first,
        width=2,
        height=2,
        bounds=None,
        level=(0,) * 4,
        walk=bytes(4),
        build=bytes(4),
        sector=Mock(),
    )
    reverse = SimpleNamespace(**vars(t))
    reverse.starts = first[::-1]
    terrain = Mock(side_effect=[t, reverse])
    monkeypatch.setattr(maps, "read_terrain", terrain)
    for n in ("a", "b"):
        (tmp_path / f"{n}.SC2Map").write_bytes(b"MPQ\x1a" + n.encode())
    a, b = maps.inventory([tmp_path])
    assert a.digest != b.digest and a.geometry == b.geometry
    assert t.sector.call_count == 4
    assert len(list(maps.spawns([a, b]))) == 2
    assert len(list(maps.spawns([a, b], unique=False))) == 4
    assert len(list(maps.spawns([a, replace(b, geometry="different")]))) == 4
    assert maps._geometry(t, [("Geyser", 1, 2, "1")]) != maps._geometry(t, [("Geyser", 1, 2, "2")])


@pytest.mark.parametrize(
    ("starts", "script", "reason"),
    [(4, True, "unsupported multi-start"), (2, False, "unconfirmed melee script")],
)
def test_no_guessed_spawns(monkeypatch, starts, script, reason):
    fake_archive(monkeypatch, starts, script)
    row = maps._inspect("key", b"MPQ\x1a")
    assert row.status == reason and len(row.starts) == starts
    assert not list(maps.spawns([row]))


def test_invalid_ticket_digest():
    with pytest.raises(ValueError):
        list(maps.inventory(references=[maps.Reference("bad", "ticket")]))


def test_missing_paint_is_not_replaced(monkeypatch):
    archive = fake_archive(monkeypatch)
    archive.get_hash_table_entry.side_effect = lambda name: (
        None if name == "CellAttribute_Pnp" else 1
    )
    row = maps._inspect("key", b"MPQ\x1a")
    assert row.status == "unsupported terrain"
    assert row.detail == "Missing CellAttribute_Pnp"
    assert row.terrain is None


def test_bad_archive_and_missing_source_are_distinct(tmp_path):
    corrupt = tmp_path / "corrupt.s2ma"
    corrupt.write_bytes(b"MPQ\x1a")
    missing = maps.Source(tmp_path / "absent.SC2Map")
    failure, payload = maps.inventory([tmp_path], sources=[missing])
    assert failure.sources == (missing,) and not failure.digest
    assert payload.digest == maps.digest(corrupt.read_bytes())
    assert payload.status == "unreadable"
