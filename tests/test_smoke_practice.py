"""Exercise the optional smoke capture without a client, private replay or art."""

import json
from hashlib import sha256

import pytest
from PySide6.QtGui import QImage
from test_browsing import event, game
from test_browsing_ui import opened

from companion.app import smoke_practice
from companion.browsing import extract, match_data


def test_smoke_practice_captures_the_requested_frame(app, service, tmp_path, monkeypatch):
    replay = game(
        events=[
            event("UnitInitEvent", 125, 1000, 2, "Barracks", location=(12, 14)),
            event("UnitDoneEvent", 350, 1000, 2, "Barracks"),
            event("UnitBornEvent", 400, 1001, 2, "Marine"),
            event("UnitBornEvent", 400, 1002, 5, "Zergling"),
            event("UnitBornEvent", 400, 1003, 5, "Queen", location=(30, 20)),
        ]
    )
    for reader in (extract, match_data):
        monkeypatch.setattr(reader, "decode_replay", lambda *args, **kwargs: replay)
    folder = tmp_path / "fixture"
    folder.mkdir()
    raw = b"MPQ synthetic practice"
    (folder / "practice_match.SC2Replay").write_bytes(raw)
    log = {
        "version": 1,
        "origin": sha256(raw).hexdigest(),
        "samples": [[2, 1001, 420, 10, 20], [2, 1001, 444, 14, 22], [5, 1002, 432, 20, 15]],
    }
    (folder / "samples.json").write_text(json.dumps(log), encoding="utf-8")
    monkeypatch.setenv("SC2_SMOKE_FRAME", "432")
    with opened(app, service) as window:
        smoke_practice(app, window, tmp_path, folder)
    assert not QImage(str(tmp_path / "practice.png")).isNull()
    rows = json.loads((tmp_path / "practice.json").read_bytes())
    assert [2, 1001, "Marine", 12, 21, True] in rows
    assert [5, 1002, "Zergling", 20, 15, False] in rows
    assert [2, 1000, "Barracks", 12.5, 14.5, False] in rows
    assert all(row[2] != "Queen" for row in rows)
    assert not service.replays.cards()


def test_smoke_practice_rejects_oversized_samples(app, service, tmp_path):
    with (tmp_path / "samples.json").open("wb") as stream:
        stream.truncate(32 * 1024 * 1024 + 1)
    with opened(app, service) as window, pytest.raises(ValueError, match="samples.json.*too large"):
        smoke_practice(app, window, tmp_path, tmp_path)
