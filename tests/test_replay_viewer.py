"""Offline spectator playback with synthetic originals and a local protocol double."""

from contextlib import contextmanager, nullcontext
from hashlib import sha256
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PySide6.QtWidgets import QFileDialog
from test_browsing import game
from test_browsing_ui import opened, practice_state
from test_ticket_browser import selected, until

from companion.browsing import extract, index, match_data
from companion.browsing.store import BrowseStore
from companion.opponents.sources import ReplayUnavailable
from companion.opponents.tickets import MapUnavailable
from companion.play import client
from companion.play import replay_viewer as viewer
from companion.play.client import LocalGame, sc

RAW = b"MPQ original game"
ORIGIN = sha256(RAW).hexdigest()
MAP = b"MPQ map edition"
KEY = sha256(MAP).hexdigest()
VERSION = f"5.0.17.{client.SUPPORTED_BUILD}"


@pytest.fixture
def recording(tmp_path, monkeypatch):
    replay = game()
    replay.release_string = VERSION
    replay.base_build = client.SUPPORTED_BUILD
    replay.map_hash = KEY
    replay.raw_data = {"replay.initData": {"game_description": {}}}
    for module in (extract, match_data, viewer):
        monkeypatch.setattr(module, "decode_replay", lambda *a, **k: replay)
    path = tmp_path / "source.SC2Replay"
    path.write_bytes(RAW)
    monkeypatch.setattr(client, "ensure_idle", Mock())
    monkeypatch.setattr(
        client, "single_client", Mock(side_effect=AssertionError("Unexpected launch"))
    )
    monkeypatch.setattr(viewer.Catalog, "map_data", Mock(return_value=MAP))
    return SimpleNamespace(game=replay, path=path)


def test_archived_original_precedes_a_changed_source_and_checks_the_actual_build(
    service, recording
):
    store = BrowseStore(service.folder)
    match = match_data.import_file(store, recording.path)
    card = match.pair[1].card
    args = service.folder, card, store, service.replays, None, None
    assert viewer.prepare(*args) == (RAW, MAP)
    match_data.save_match(store, service.replays, match)
    recording.path.write_bytes(b"MPQ replacement")
    assert viewer.prepare(*args) == (RAW, MAP)
    recording.game.base_build -= 1
    with pytest.raises(ValueError, match="different version"):
        viewer.prepare(*args)
    service.replays.remove(ORIGIN)
    with pytest.raises(ReplayUnavailable):
        viewer.prepare(*args)
    client.single_client.assert_not_called()


def test_private_preview_then_saved_history_never_uses_an_unrelated_index(
    service, recording, monkeypatch
):
    store = BrowseStore(service.folder)
    match = match_data.import_file(store, recording.path, practice=True)
    card = match.pair[0].card
    args = service.folder, card, None, service.practice_history
    assert viewer.prepare(*args, match.source, None) == (RAW, MAP)
    match_data.save_match(store, service.practice_history, match)
    recording.path.unlink()
    monkeypatch.setattr(
        index, "original", Mock(side_effect=AssertionError("Unexpected index read"))
    )
    assert viewer.prepare(*args, None, None) == (RAW, MAP)
    assert not service.replays.contains(ORIGIN)


@pytest.mark.parametrize("length", [20, 64])
def test_practice_map_uses_only_a_checked_filename_in_this_profile(tmp_path, recording, length):
    replay = recording.game
    replay.map_hash = ""
    name = KEY[:length] + ".SC2Map"
    desc = replay.raw_data["replay.initData"]["game_description"]
    desc["map_file_name"] = "//remote/untrusted/" + name
    with pytest.raises(MapUnavailable):
        viewer.replay_map(tmp_path, replay, None)
    local = tmp_path / "practice/bot-matches/maps" / name
    local.parent.mkdir(parents=True)
    local.write_bytes(MAP)
    assert viewer.replay_map(tmp_path, replay, None) == MAP
    local.write_bytes(b"MPQ incorrect edition")
    with pytest.raises(MapUnavailable, match="edition"):
        viewer.replay_map(tmp_path, replay, None)
    viewer.Catalog.map_data.assert_not_called()


def test_missing_map_is_never_downloaded_or_guessed_by_name(tmp_path, recording):
    replay = recording.game
    viewer.Catalog.map_data.side_effect = MapUnavailable("Missing map")
    with pytest.raises(MapUnavailable, match="Missing map"):
        viewer.replay_map(tmp_path, replay, None)
    viewer.Catalog.map_data.assert_called_once_with(KEY)
    path = tmp_path / "original.SC2Map"
    path.write_bytes(b"MPQ different")
    with pytest.raises(MapUnavailable, match="edition"):
        viewer.replay_map(tmp_path, replay, path)
    path.write_bytes(MAP)
    assert viewer.replay_map(tmp_path, replay, path) == MAP
    replay.map_hash = ""
    replay.raw_data["replay.initData"]["game_description"]["map_file_name"] = str(path)
    with pytest.raises(MapUnavailable, match="original map"):
        viewer.replay_map(tmp_path, replay, None)
    assert viewer.replay_map(tmp_path, replay, path) == MAP


def protocol(*, version="DATA", pid=0, status=sc.in_replay, arena="Island"):
    """Use real serialized requests, including the unchanged participant allowlist."""
    messages = [
        sc.Response(status=sc.launched, ping={"base_build": 98745, "data_version": "data"}),
        sc.Response(
            status=sc.launched,
            replay_info={"base_build": 98745, "data_version": version, "map_name": "Island"},
        ),
        sc.Response(status=status, start_replay={}),
        sc.Response(status=status, game_info={"map_name": arena}),
        sc.Response(
            status=status, observation={"observation": {"player_common": {"player_id": pid}}}
        ),
        sc.Response(status=sc.in_replay, step={"simulation_loop": 1}),
        sc.Response(status=sc.ended, step={"simulation_loop": 2}),
    ]
    ws = Mock()
    ws.recv.side_effect = [m.SerializeToString() for m in messages]
    child = Mock()
    child.poll.return_value = None
    game = LocalGame(child, ws, None)
    game.status = sc.launched
    return game


def requests(game):
    return [sc.Request.FromString(c.args[0]) for c in game.ws.send.call_args_list]


def test_spectator_uses_original_bytes_both_views_and_only_steps_in_replay():
    game = protocol()
    ready = Mock()
    viewer.play(game, RAW, MAP, Event(), ready)
    ready.assert_called_once_with()
    assert game.status == sc.ended
    sent = requests(game)
    assert [r.WhichOneof("request") for r in sent] == [
        "ping",
        "replay_info",
        "start_replay",
        "game_info",
        "observation",
        "step",
        "step",
    ]
    assert sent[1].replay_info.replay_data == RAW and not sent[1].replay_info.download_data
    replay = sent[2].start_replay
    assert replay.replay_data == RAW and replay.map_data == MAP
    assert replay.HasField("observed_player_id") and replay.observed_player_id == 0
    assert replay.disable_fog and not replay.realtime and not replay.record_replay
    assert not replay.options.raw_affects_selection
    assert sent[-1].step.count == sent[-2].step.count == 1
    with pytest.raises(ValueError):
        game.request("start_replay", replay_data=RAW)


@pytest.mark.parametrize(
    ("params", "error"),
    [
        ({"version": "OLD"}, "different versions"),
        ({"version": ""}, "different versions"),
        ({"status": sc.in_game}, "replay mode"),
        ({"pid": 1}, "spectator mode"),
        ({"arena": "Different"}, "different map"),
    ],
)
def test_mismatched_game_or_observer_never_advances(params, error):
    game = protocol(**params)
    ready = Mock()
    with pytest.raises((RuntimeError, ValueError), match=error):
        viewer.play(game, RAW, MAP, Event(), ready)
    ready.assert_not_called()
    sent = [r.WhichOneof("request") for r in requests(game)]
    assert "step" not in sent
    if "version" in params:
        assert "start_replay" not in sent


def test_no_attachment_to_a_participant_or_step_after_cancel():
    game = protocol()
    game.player = 1
    with pytest.raises(RuntimeError, match="new SC2"):
        viewer.play(game, RAW, MAP, Event(), Mock())
    assert requests(game) == []
    game.player = None
    stop = Event()
    viewer.play(game, RAW, MAP, stop, stop.set)
    assert not any(r.HasField("step") for r in requests(game))


def test_button_is_separate_from_view_replay_and_stops_the_same_session_across_views(
    app, service, recording, monkeypatch
):
    before = practice_state(service)
    launched, closed = Mock(), Event()
    ui = get_ident()

    @contextmanager
    def session(spec, folder, progress, cancelled):
        assert spec is None and folder == service.folder and not cancelled()
        assert get_ident() != ui
        try:
            yield "client"
        finally:
            closed.set()

    def run(game, raw, data, stop, ready):
        launched(game, raw, data)
        ready()
        assert stop.wait(10)

    monkeypatch.setattr(client, "single_client", session)
    monkeypatch.setattr(viewer, "play", run)
    with opened(app, service) as window:
        window.import_build(str(recording.path))
        page = selected(app, window, False, ORIGIN)
        details = page.details
        details.comparison.axis.setValue(5200)
        details.comparison.cards[0].click()
        selected(app, window, False, ORIGIN + ":2")
        assert details.back.isVisible() and details.watch.isVisible() and details.watch.isEnabled()
        details.watch.click()
        until(app, lambda: details.watch.text() == "Stop replay")
        assert page.selected.key == ORIGIN + ":2"
        details.back.click()
        selected(app, window, False, ORIGIN)
        assert details.comparison.axis.value() == 5200
        assert details.watch.isEnabled() and not details.back.isVisible()
        details.watch.click()
        assert not details.watch.isEnabled()
        until(app, lambda: window.replay_viewer.current is None)
        assert closed.is_set() and details.watch.text() == "Watch in SC2"
        assert details.watch.isEnabled() and not details.notice.isVisible()
        assert launched.mock_calls == [call("client", RAW, MAP)]
        assert practice_state(service) == before and not service.replays.contains(ORIGIN)


def test_old_version_can_still_be_viewed_in_companion(app, service, recording):
    recording.game.release_string = "3.7.1.47484"
    with opened(app, service) as window:
        window.import_build(str(recording.path))
        page = selected(app, window, False, ORIGIN)
        details = page.details
        assert not details.watch.isEnabled() and "3.7.1.47484" in details.watch.toolTip()
        details.comparison.cards[0].click()
        selected(app, window, False, ORIGIN + ":2")
        details.watch.click()
        assert not window.replay_viewer.current and details.back.isEnabled()
        details.back.click()
        selected(app, window, False, ORIGIN)
    client.ensure_idle.assert_not_called()


def test_missing_map_can_be_located_without_saving_or_launching_twice(
    app, service, recording, monkeypatch
):
    viewer.Catalog.map_data.side_effect = MapUnavailable("Original map required")
    path = service.folder / "edition.s2ma"
    path.write_bytes(MAP)
    picker = Mock(side_effect=[("", ""), (str(path), "")])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", picker)
    play = Mock()
    monkeypatch.setattr(viewer, "play", play)
    game = protocol()
    launch = Mock(return_value=nullcontext(game))
    monkeypatch.setattr(client, "single_client", launch)
    with opened(app, service) as window:
        window.import_build(str(recording.path))
        details = selected(app, window, False, ORIGIN).details
        details.watch.click()
        until(app, details.locate_map.isVisible)
        assert not details.locate.isVisible() and details.watch.isEnabled()
        details.locate_map.click()
        launch.assert_not_called()
        details.locate_map.click()
        until(app, lambda: not window.replay_viewer.current)
        assert play.call_args.args[:3] == (game, RAW, MAP)
        assert not details.notice.isVisible() and launch.call_count == 1
        assert not service.replays.contains(ORIGIN)


def test_existing_game_or_moved_replay_does_not_replace_the_comparison(app, service, recording):
    with opened(app, service) as window:
        window.import_build(str(recording.path))
        details = selected(app, window, False, ORIGIN).details
        client.ensure_idle.side_effect = RuntimeError("StarCraft II is already open.")
        details.watch.click()
        until(app, details.notice.isVisible)
        assert "already open" in details.warning.text() and not details.locate.isVisible()
        client.ensure_idle.side_effect = None
        recording.path.write_bytes(b"MPQ unrelated")
        details.watch.click()
        until(app, details.locate.isVisible)
        assert not details.locate_map.isVisible() and details.comparison.isVisible()
    client.single_client.assert_not_called()
