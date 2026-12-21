"""Private field reviews keep native replay maps. Regular Play still sends bytes."""

from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from companion.play import replay_match as match
from companion.play import replay_viewer, watch


@pytest.fixture
def practice(monkeypatch, tmp_path):
    monkeypatch.setenv("SC2_COMPANION_HOME", str(tmp_path))
    monkeypatch.setattr(match, "validate", Mock())
    monkeypatch.setattr(match, "installed", lambda: True)
    monkeypatch.setattr(match.queenbot, "PINS", {})
    for name in ("ensure_idle", "locate", "verify_binary"):
        monkeypatch.setattr(match.client, name, Mock())
    monkeypatch.setattr(match.ownership, "claim", nullcontext)
    guard = MagicMock()
    monkeypatch.setattr(match.client, "shared_settings", Mock(return_value=guard))
    human = MagicMock()
    bot = MagicMock()
    clients = Mock(side_effect=lambda *a, **kw: nullcontext(bot if kw.get("bot") else human))
    monkeypatch.setattr(match.client, "open_client", clients)
    monkeypatch.setattr(match, "worker", Mock(side_effect=lambda *a, **kw: nullcontext(Mock())))
    monkeypatch.setattr(match, "verify", Mock())
    monkeypatch.setattr(match, "join", Mock())
    monkeypatch.setattr(match.queenbot, "local_ports", lambda: range(6))
    monkeypatch.setattr(match.queenbot, "Minimized", Mock())
    monkeypatch.setattr(match.queenbot, "relay", Mock())
    folder = tmp_path / "drills" / "attempt"
    folder.mkdir(parents=True)
    data = b"MPQ exact edition"
    plan = {"map_sha256": sha256(data).hexdigest(), "race": "Zerg", "map_name": "Arena"}
    spec = match.ReplayMatch(plan, data, use_hotkeys=False)

    def start(review):
        return match.session(spec, folder, Mock(), lambda: False, review=review)

    return spec, start, human, folder, guard


def test_private_map_survives_cleanup_and_is_reused(practice, tmp_path, monkeypatch):
    spec, start, human, folder, guard = practice
    with start(Mock()):
        creation = match.sc.RequestCreateGame(**human.request.call_args.kwargs)
        assert not creation.local_map.HasField("map_data")
        assert creation.realtime and not creation.disable_fog
        path = Path(creation.local_map.map_path)
        assert path.parent == tmp_path / "practice/bot-matches/maps"
        assert path.name == spec.plan["map_sha256"][:20] + ".SC2Map"
        assert list(folder.glob("opponent-*"))
    assert not list(folder.iterdir())
    assert path.read_bytes() == spec.data
    game = SimpleNamespace(
        map_hash="",
        raw_data={"replay.initData": {"game_description": {"map_file_name": str(path)}}},
    )
    assert replay_viewer.replay_map(tmp_path, game, None) == spec.data
    guard.__exit__.assert_called_once()
    write = Mock(side_effect=AssertionError("cache rewrite"))
    monkeypatch.setattr(watch, "atomic", write)
    with start(Mock()):
        assert human.request.call_args.kwargs["local_map"] == {"map_path": str(path)}
    write.assert_not_called()


def test_default_play_never_creates_a_cache(practice, tmp_path, monkeypatch):
    spec, start, human, _, _ = practice
    monkeypatch.delenv("SC2_COMPANION_HOME")
    with start(None):
        assert human.request.call_args.kwargs["local_map"] == {"map_data": spec.data}
    assert not (tmp_path / "practice/bot-matches/maps").exists()


@pytest.mark.parametrize("reason", ["plan", "cache", "outside", "unset", "failed write"])
def test_review_fails_before_settings_or_clients(practice, tmp_path, monkeypatch, reason):
    spec, start, human, _, _ = practice
    path = tmp_path / "practice/bot-matches/maps" / (spec.plan["map_sha256"][:20] + ".SC2Map")
    if reason == "plan":
        spec.plan["map_sha256"] = "0" * 64
    elif reason == "cache":
        path.parent.mkdir(parents=True)
        path.write_bytes(b"other edition")
    elif reason == "outside":
        monkeypatch.setenv("SC2_COMPANION_HOME", str(tmp_path / "other"))
    elif reason == "unset":
        monkeypatch.delenv("SC2_COMPANION_HOME")
    else:
        monkeypatch.setattr(watch, "atomic", Mock())
    with pytest.raises((ValueError, RuntimeError)), start(Mock()):
        pytest.fail("unexpected start")
    match.client.shared_settings.assert_not_called()
    match.client.open_client.assert_not_called()
    match.worker.assert_not_called()
    human.profile.assert_not_called()
    if reason == "cache":
        assert path.read_bytes() == b"other edition"


def test_failed_create_releases_profile_and_temporary_files(practice):
    _, start, human, folder, guard = practice
    human.request.side_effect = RuntimeError("create failed")
    with pytest.raises(RuntimeError, match="create failed"), start(Mock()):
        pytest.fail("unexpected start")
    human.profile.return_value.__exit__.assert_called_once()
    guard.__exit__.assert_called_once()
    assert not list(folder.iterdir())
