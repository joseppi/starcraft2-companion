"""Offline spectator playback with synthetic originals and a local protocol double."""

from contextlib import contextmanager, nullcontext
from hashlib import sha256
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PySide6.QtWidgets import QFileDialog, QMessageBox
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
    assert viewer.prepare(*args) == (RAW, MAP, client.SUPPORTED_BUILD)
    match_data.save_match(store, service.replays, match)
    recording.path.write_bytes(b"MPQ replacement")
    assert viewer.prepare(*args) == (RAW, MAP, client.SUPPORTED_BUILD)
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
    assert viewer.prepare(*args, match.source, None) == (RAW, MAP, client.SUPPORTED_BUILD)
    match_data.save_match(store, service.practice_history, match)
    recording.path.unlink()
    monkeypatch.setattr(
        index, "original", Mock(side_effect=AssertionError("Unexpected index read"))
    )
    assert viewer.prepare(*args, None, None) == (RAW, MAP, client.SUPPORTED_BUILD)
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


def test_old_version_prompts_before_download_and_unknown_version_stays_disabled(
    app, service, recording, monkeypatch
):
    recording.game.release_string = "3.7.1.47484"
    recording.game.base_build = 47484
    monkeypatch.setattr(client, "has_build", Mock(return_value=False))
    ask = Mock(return_value=QMessageBox.StandardButton.No)
    monkeypatch.setattr(QMessageBox, "question", ask)
    with opened(app, service) as window:
        window.import_build(str(recording.path))
        page = selected(app, window, False, ORIGIN)
        details = page.details
        assert details.watch.isEnabled() and "47484" in details.watch.toolTip()
        details.comparison.cards[0].click()
        selected(app, window, False, ORIGIN + ":2")
        details.watch.click()
        assert ask.call_count == 1
        assert "3.7.1.47484" in ask.call_args.args[2]
        assert not window.replay_viewer.current and details.back.isEnabled()
        details.back.click()
        selected(app, window, False, ORIGIN)
        # Unknown version cannot be downloaded or launched, but remains viewable in Companion.
        details.item = SimpleNamespace(
            key=details.item.key,
            replay=details.item.replay,
            links=details.item.links,
            card=SimpleNamespace(**{**details.item.card.__dict__, "version": "unknown"}),
        )
        details.update_watch()
        assert not details.watch.isEnabled() and "unknown" in details.watch.toolTip()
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


def test_locate_build_has_build_and_verify_signature(tmp_path, monkeypatch):
    from pathlib import Path

    root = tmp_path / "StarCraft II"
    (root / "Support64").mkdir(parents=True)
    exe_current = root / "Versions" / f"Base{client.SUPPORTED_BUILD}" / "SC2_x64.exe"
    exe_old = root / "Versions" / "Base47484" / "SC2_x64.exe"
    exe_current.parent.mkdir(parents=True)
    exe_old.parent.mkdir(parents=True)
    exe_current.write_bytes(b"MZ")
    exe_old.write_bytes(b"MZ")
    monkeypatch.setattr(client, "install_roots", lambda: [root])
    assert client.locate_build(47484) == exe_old
    assert client.locate_build(99999) is None
    assert client.has_build(47484)
    assert not client.has_build(99999)
    with pytest.raises(RuntimeError, match="Blizzard signature"):
        client.verify_signature(exe_old)

    real_sc2 = Path(
        rf"C:\Program Files (x86)\StarCraft II\Versions\Base{client.SUPPORTED_BUILD}\SC2_x64.exe"
    )
    if real_sc2.is_file():
        client.verify_signature(real_sc2)

    monkeypatch.setattr(client, "install_roots", list)
    assert not client.has_build(47484)
    with pytest.raises(FileNotFoundError, match="Open StarCraft II"):
        client.locate_build(47484)


def test_open_client_passes_validated_data_version(tmp_path, monkeypatch):
    root = tmp_path / "StarCraft II"
    (root / "Support64").mkdir(parents=True)
    exe = root / "Versions" / "Base98745" / "SC2_x64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    with (
        pytest.raises(ValueError, match="data version"),
        client.open_client(exe, tmp_path, 5000, None, lambda: False, data_version="bad!"),
    ):
        pass

    launched_args = []
    game = protocol()
    monkeypatch.setattr(
        client, "launch", lambda args, cwd, **kw: launched_args.append(args) or game.child
    )
    monkeypatch.setattr(client, "wait_for_socket", lambda child, port, cancelled: game.ws)
    monkeypatch.setattr(client, "close_client", lambda child, g: None)
    dv = "0123456789abcdef0123456789abcdef"
    with client.open_client(exe, tmp_path, 5000, None, lambda: False, data_version=dv):
        pass
    assert ["-dataVersion", dv] == launched_args[0][-2:]


def test_fetch_client_requests_download_data_and_reports_errors():
    dv = "abcdef0123456789abcdef0123456789"
    ws = Mock()
    ws.recv.side_effect = [
        sc.Response(
            status=sc.launched,
            replay_info={"base_build": 47484, "data_version": dv},
        ).SerializeToString(),
        sc.Response(
            status=sc.launched,
            replay_info={
                "error": sc.ResponseReplayInfo.DownloadError,
                "error_details": "Network offline",
            },
        ).SerializeToString(),
    ]
    child = Mock()
    child.poll.return_value = None
    game = LocalGame(child, ws, None)
    game.status = sc.launched
    assert viewer.fetch_client(game, RAW) == (47484, dv)
    sent = requests(game)
    assert sent[0].replay_info.download_data is True
    with pytest.raises(RuntimeError, match="Network offline"):
        viewer.fetch_client(game, RAW)


def test_accepting_download_fetches_client_then_plays_matching_build(
    app, service, recording, monkeypatch
):
    recording.game.release_string = "3.7.1.47484"
    recording.game.base_build = 47484
    dv = "fedcba9876543210fedcba9876543210"
    builds = {client.SUPPORTED_BUILD: True}
    monkeypatch.setattr(client, "has_build", lambda b: builds.get(b, False))
    monkeypatch.setattr(
        client,
        "locate_build",
        lambda b: service.folder / f"Base{b}/SC2_x64.exe" if builds.get(b) else None,
    )
    ask = Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "question", ask)

    calls = []

    @contextmanager
    def fake_single(spec, folder, progress, cancelled, *, build=None, data_version=""):
        calls.append((build, data_version))
        yield ("game", build, data_version)

    def fake_fetch(game, raw):
        builds[47484] = True
        return 47484, dv

    played = []
    monkeypatch.setattr(client, "single_client", fake_single)
    monkeypatch.setattr(viewer, "fetch_client", fake_fetch)
    monkeypatch.setattr(
        viewer, "play", lambda g, raw, data, stop, ready: (played.append(g), ready())
    )

    with opened(app, service) as window:
        window.import_build(str(recording.path))
        details = selected(app, window, False, ORIGIN).details
        details.watch.click()
        until(app, lambda: window.replay_viewer.current is None and len(played) == 1)
    assert ask.call_count == 1
    assert calls == [(None, ""), (47484, dv)]
    assert played == [("game", 47484, dv)]


def test_installed_older_build_launches_without_prompt_and_prompts_on_data_mismatch(
    app, service, recording, monkeypatch
):
    recording.game.release_string = "3.7.1.47484"
    recording.game.base_build = 47484
    dv = "11112222333344445555666677778888"
    monkeypatch.setattr(client, "has_build", lambda b: True)
    monkeypatch.setattr(client, "locate_build", lambda b: service.folder / f"Base{b}/SC2_x64.exe")
    ask = Mock(return_value=QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "question", ask)

    calls = []

    @contextmanager
    def fake_single(spec, folder, progress, cancelled, *, build=None, data_version=""):
        calls.append((build, data_version))
        yield ("game", build, data_version)

    def fake_play(g, raw, data, stop, ready):
        if g[2] == "":
            raise ValueError("The replay and installed SC2 game data are from different versions.")
        ready()

    monkeypatch.setattr(client, "single_client", fake_single)
    monkeypatch.setattr(viewer, "fetch_client", lambda game, raw: (47484, dv))
    monkeypatch.setattr(viewer, "play", fake_play)

    with opened(app, service) as window:
        window.import_build(str(recording.path))
        details = selected(app, window, False, ORIGIN).details
        details.watch.click()
        until(app, lambda: len(calls) == 3 and window.replay_viewer.current is None)
    assert ask.call_count == 1
    assert calls == [(47484, ""), (None, ""), (47484, dv)]


def test_replay_builds_and_remove_build(tmp_path, monkeypatch):
    root = tmp_path / "StarCraft II"
    (root / "Support64").mkdir(parents=True)
    for build, size in [(client.SUPPORTED_BUILD, 100), (47484, 2048), (45000, 1024)]:
        exe = root / "Versions" / f"Base{build}" / "SC2_x64.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"X" * size)
    (root / "Versions" / "Base40000").mkdir(parents=True)  # Empty leftover folder
    monkeypatch.setattr(client, "install_roots", lambda: [root])

    assert [(b, s, a) for b, _p, s, a in client.installed_builds()] == [
        (client.SUPPORTED_BUILD, 100, True),
        (47484, 2048, False),
        (45000, 1024, False),
    ]
    found = client.replay_builds()
    assert [(b, s) for b, _p, s in found] == [(47484, 2048), (45000, 1024)]

    with pytest.raises(ValueError, match="active StarCraft II build"):
        client.remove_build(client.SUPPORTED_BUILD)
    client.remove_build(47484)
    assert not (root / "Versions" / "Base47484").exists()
    assert [(b, s) for b, _p, s in client.replay_builds()] == [(45000, 1024)]


def test_settings_displays_and_cleans_up_older_replay_clients(app, service, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QLabel, QPushButton

    from companion.dialogs import Preferences

    root = tmp_path / "StarCraft II"
    (root / "Support64").mkdir(parents=True)
    for build, size in [
        (client.SUPPORTED_BUILD, 100),
        (47484, 5 * 1024 * 1024),
        (45000, 3 * 1024 * 1024),
    ]:
        exe = root / "Versions" / f"Base{build}" / "SC2_x64.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"X" * size)
    monkeypatch.setattr(client, "install_roots", lambda: [root])
    monkeypatch.setattr(client, "ensure_idle", Mock())

    with opened(app, service) as window:
        prefs = Preferences(window)
        assert "2 older SC2 replay clients" in prefs.replay_clients_summary.text()
        assert "8.0 MB removable" in prefs.replay_clients_summary.text()
        assert prefs.replay_clients_box.count() == 3

        current_row = prefs.replay_clients_box.itemAt(0).widget()
        assert current_row.findChildren(QPushButton) == []
        assert any(w.text() == "Current client" for w in current_row.findChildren(QLabel))
        older_row = prefs.replay_clients_box.itemAt(1).widget()
        assert [b.text() for b in older_row.findChildren(QPushButton)] == ["Remove"]

        monkeypatch.setattr(
            QMessageBox, "question", Mock(return_value=QMessageBox.StandardButton.No)
        )
        prefs.remove_replay_client(47484, 5 * 1024 * 1024)
        assert (root / "Versions" / "Base47484").exists()

        monkeypatch.setattr(
            QMessageBox, "question", Mock(return_value=QMessageBox.StandardButton.Yes)
        )
        prefs.remove_replay_client(47484, 5 * 1024 * 1024)
        assert not (root / "Versions" / "Base47484").exists()
        assert "1 older SC2 replay client" in prefs.replay_clients_summary.text()

        prefs.remove_all_replay_clients()
        assert not (root / "Versions" / "Base45000").exists()
        assert (root / "Versions" / f"Base{client.SUPPORTED_BUILD}").exists()
        assert prefs.replay_clients_box.count() == 1
        assert prefs.remove_all_clients.isHidden()
        assert "No older SC2 replay clients installed" in prefs.replay_clients_summary.text()
        prefs.close()
