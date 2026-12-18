"""Offline tests for BotWorker packaging rules, map depot verification and standalone plans."""

from __future__ import annotations

import hashlib

import httpx
import pytest

from companion.map_depot import REVIEWED
from companion.planning.reference import GAME5_HASH
from companion.play import queenbot, replay_match
from tools import bot_worker, check_map_depot, verify_standalone


def _valid_worker_names() -> list[str]:
    return sorted(
        {
            *bot_worker.REQUIRED,
            "runtime/Lib/site-packages/numpy/__init__.py",
            "scripts/replay_bots/adapt.py",
            "tools/replay_bots/adapt.py",
            "vendor/queenbot/bot/main.py",
            "companion/__init__.py",
        }
    )


def test_bot_worker_audit_rejects_host_paths_caches_and_missing_files():
    base = _valid_worker_names()
    bot_worker.audit_names(base)

    for forbidden in (
        "runtime/pyvenv.cfg",
        "runtime/Lib/site-packages/__editable__.burnysc2-7.1.0.pth",
        "runtime/Lib/site-packages/PySide6/QtCore.pyd",
        "vendor/burny/sc2/__pycache__/main.cpython-312.pyc",
        "King Sejong Station LE.SC2Map",
        "cache/sources/queenbot.zip",
        "recovered-dark-orders.json",
        "../escape.txt",
        "C:/host/file.py",
    ):
        with pytest.raises(ValueError, match="archive"):
            bot_worker.audit_names([*base, forbidden])

    with pytest.raises(ValueError, match="Missing worker files"):
        bot_worker.audit_names([n for n in base if n != "runtime/Scripts/python312.dll"])


def test_check_map_depot_bypasses_cache_and_verifies_mpq_checksum(tmp_path, monkeypatch):
    payload = b"MPQ\x1a" + b"test-map-data" * 32
    digest = hashlib.sha256(payload).hexdigest()

    cached_dir = (
        tmp_path / "Blizzard Entertainment" / "Battle.net" / "Cache" / digest[:2] / digest[2:4]
    )
    cached_dir.mkdir(parents=True)
    # Poison local cache with wrong non-MPQ content matching hash? Impossible for real hash, so verify PROGRAMDATA is ignored.
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))

    seen_hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_hosts.append(request.url.host)
        if request.url.host == "eu-s2-depot.classic.blizzard.com":
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    assert check_map_depot.fetch_uncached(digest, transport=httpx.MockTransport(handler)) == payload
    assert seen_hosts == ["eu-s2-depot.classic.blizzard.com"]
    assert check_map_depot.os.environ["PROGRAMDATA"] == str(tmp_path)

    bad_payload = b"NOTMPQ" + b"\x00" * 32
    bad_digest = hashlib.sha256(bad_payload).hexdigest()
    with pytest.raises(ValueError, match="Unexpected .s2ma"):
        check_map_depot.fetch_uncached(
            bad_digest,
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=bad_payload)),
        )


def test_standalone_smoke_plans_remain_valid_for_current_controller(monkeypatch):
    map_bytes = b"MPQ\x1a" + b"synthetic" * 16
    map_hash = hashlib.sha256(map_bytes).hexdigest()
    map_name, _ = REVIEWED[GAME5_HASH]
    monkeypatch.setattr(replay_match, "installed", lambda: True)
    monkeypatch.setattr(queenbot, "PINS", {})
    first, second = verify_standalone.smoke_plans(map_hash, map_name, map_bytes)
    assert first.plan["race"] == "Terran" and second.plan["race"] == "Zerg"
