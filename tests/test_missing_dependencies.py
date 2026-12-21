"""Regression tests for graceful failures when maps, bots, or SC2 clients are absent."""

from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from companion.opponents.sources import ReplayUnavailable
from companion.opponents.tickets import MapUnavailable
from companion.play import client, queenbot, replay_match
from companion.play import replay_viewer as viewer


def _synthetic_replay(*, map_hash="", map_file_name="", build=client.SUPPORTED_BUILD):
    return SimpleNamespace(
        base_build=build,
        release_string=f"5.0.17.{build}",
        map_hash=map_hash,
        raw_data={"replay.initData": {"game_description": {"map_file_name": map_file_name}}},
    )


def test_replay_map_without_local_file_or_catalog_raises_cleanly(tmp_path, monkeypatch):
    digest = "a" * 64
    game = _synthetic_replay(map_hash=digest)
    monkeypatch.setattr(viewer.Catalog, "map_data", Mock(side_effect=MapUnavailable("Missing map")))
    with pytest.raises(MapUnavailable, match="Missing map"):
        viewer.replay_map(tmp_path, game, None)


def test_practice_replay_with_missing_map_file_never_guesses_or_launches(tmp_path, monkeypatch):
    key = "b" * 20
    game = _synthetic_replay(map_file_name=f"{key}.SC2Map")
    single_client = Mock(side_effect=AssertionError("SC2 must not launch without a map"))
    monkeypatch.setattr(client, "single_client", single_client)
    with pytest.raises(MapUnavailable, match="Choose the original"):
        viewer.replay_map(tmp_path, game, None)
    single_client.assert_not_called()


def test_missing_archived_replay_raises_replay_unavailable(tmp_path):
    card = SimpleNamespace(
        origin=sha256(b"absent").hexdigest(), version=f"5.0.17.{client.SUPPORTED_BUILD}"
    )
    archive = SimpleNamespace(original=lambda _origin: None)
    with pytest.raises(ReplayUnavailable, match="missing or changed"):
        viewer.prepare(tmp_path, card, None, archive, None, None)


def test_replay_match_check_rejects_missing_map_bytes(monkeypatch):
    monkeypatch.setattr(replay_match, "validate", lambda _plan: None)
    monkeypatch.setattr(replay_match, "installed", lambda: True)
    plan = {"map_sha256": sha256(b"expected map").hexdigest()}
    with pytest.raises(ValueError, match="exact replay map is missing or changed"):
        replay_match.check(plan, b"")


def test_replay_match_check_rejects_missing_bot_worker(monkeypatch):
    raw_map = b"MPQ fake map payload"
    plan = {"map_sha256": sha256(raw_map).hexdigest()}
    monkeypatch.setattr(replay_match, "validate", lambda _plan: None)
    monkeypatch.setattr(replay_match, "installed", lambda: False)
    with pytest.raises(RuntimeError, match="replay opponent runtime is missing"):
        replay_match.check(plan, raw_map)


def test_queenbot_map_bytes_rejects_missing_runtime(monkeypatch):
    monkeypatch.setattr(queenbot, "installed", lambda: False)
    with pytest.raises(RuntimeError, match="QueenBot runtime is missing"):
        queenbot.map_bytes()


def test_missing_sc2_client_reports_absent_without_crashing(tmp_path, monkeypatch):
    missing_root = tmp_path / "NoStarCraftII"
    monkeypatch.setattr(client, "install_roots", lambda: [missing_root])
    assert client.has_build(client.SUPPORTED_BUILD) is False
    assert client.installed_builds() == []
    with pytest.raises(FileNotFoundError, match="Open StarCraft II"):
        client.locate_build(client.SUPPORTED_BUILD)
    with pytest.raises(FileNotFoundError, match="Open StarCraft II"):
        client.locate()
