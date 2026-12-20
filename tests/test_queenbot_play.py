"""Exercise private real-time practice without starting SC2 or installing a bot."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PySide6.QtCore import Qt

from companion import windows
from companion.play import bot_pipe, client, hud, queenbot, runner, screen
from companion.play.client import common, sc
from companion.play.session import PRESET
from companion.window import Window


@pytest.fixture
def page(app, service, tmp_path, monkeypatch):
    monkeypatch.setattr(queenbot, "installed", lambda: True)
    monkeypatch.setattr(screen.Catalog, "list", lambda _: ([], []))
    monkeypatch.setattr(queenbot, "map_bytes", lambda: b"queen")
    monkeypatch.setattr(screen, "map_bytes", lambda name: b"ladder")
    monkeypatch.setattr(screen, "cache_file", lambda name: None)
    monkeypatch.setattr(screen, "locate", lambda: None)
    monkeypatch.setattr(screen, "documents", lambda: tmp_path)
    monkeypatch.setattr(screen, "ensure_idle", lambda: None)
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    window = Window(service, False)
    window.show_play()
    window.resize(900, 680)
    window.show()
    app.processEvents()
    window.timer.stop()
    try:
        yield window.play
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_queenbot_switch_pins_map_and_keeps_builtin_choices(page, app):
    assert page.builtin.isChecked() and page.replays.isVisible()
    assert "Companion Bot" in page.replays.text() and PRESET in page.enemies.options
    page.race.setCurrentText("Protoss")
    page.level.setCurrentText("Hard")
    arena = page.arena.currentText()
    page.replays.click()
    page.enemies.search.setText("preset")
    item = page.enemies.list.rows.index(0)
    assert item.data(Qt.ItemDataRole.UserRole) == PRESET
    page.enemies.list.clicked.emit(item)
    app.processEvents()
    assert page.ready and page.custom.panel.fixed.text() == queenbot.ARENA
    assert page.custom.panel.fixed.isVisible() and page.enemy.isVisible()
    assert not page.race.isVisible() and not page.level.isVisible() and not page.arena.isVisible()
    assert "Zerg" in page.you.summary.text() and "Real time" in page.message.text()
    assert page.start_button.text() == "Start practice"
    page.start_button.click()
    active = page.worker
    assert active.spec == queenbot.QueenMatch(use_hotkeys=False)
    assert not page.builtin.isEnabled() and not page.replays.isEnabled()
    page.launch()
    assert page.worker is active
    page.stop()
    assert active.stop_requested.is_set()
    page.finished()
    assert page.replays.isChecked() and page.start_button.text() == "Start practice"
    page.builtin.click()
    assert page.race.isVisible() and page.arena.currentText() == arena
    assert page.level.currentText() == "Hard" and page.race.currentText() == "Protoss"
    assert page.start_button.text() == "Start practice"


@pytest.mark.parametrize("after_preview", [False, True])
def test_invalid_queenbot_map_does_not_launch_or_fall_back(page, monkeypatch, after_preview):
    if after_preview:
        page.pick_ticket(PRESET)
        assert page.ready
    monkeypatch.setattr(queenbot, "map_bytes", Mock(side_effect=RuntimeError("Map changed")))
    if not after_preview:
        page.pick_ticket(PRESET)
    page.start_button.click()
    assert not page.busy and not page.ready and page.problem.text() == "Map changed"
    assert page.check_button.isVisible() and not page.start_button.isEnabled()
    assert not page.use_ai.isVisible() and page.replays.isChecked()
    monkeypatch.setattr(queenbot, "map_bytes", lambda: b"queen")
    page.check_button.click()
    assert page.ready and page.start_button.isEnabled() and not page.error
    assert page.replays.isChecked() and not page.check_button.isVisible()
    page.builtin.click()
    assert page.start_button.isEnabled() and not page.error


def test_installed_is_optional_and_map_is_verified(monkeypatch, tmp_path):
    monkeypatch.setattr(queenbot, "PYTHON", tmp_path / "python.exe")
    monkeypatch.setattr(queenbot, "SCRIPT", tmp_path / "worker.py")
    monkeypatch.setattr(queenbot, "ROOT", tmp_path)
    assert not queenbot.installed()
    with pytest.raises(RuntimeError, match="runtime"):
        queenbot.map_bytes()
    queenbot.SCRIPT.touch()
    queenbot.PYTHON.touch()
    (tmp_path / f"{queenbot.ARENA}.SC2Map").write_bytes(b"x" * 1_907_124)
    with pytest.raises(RuntimeError, match="verified"):
        queenbot.map_bytes()


def test_minimize_only_verified_bot_on_start_restore_or_recreated_window(monkeypatch):
    child = Mock(pid=42)
    child.poll.return_value = None
    user = Mock()
    user.IsIconic.return_value = False
    user.GetForegroundWindow.return_value = 10
    handles = {10: 12, 20: 42, 30: 42}
    monkeypatch.setattr(queenbot, "user", user)
    monkeypatch.setattr(queenbot, "owns", lambda hwnd, pid: handles.get(hwnd) == pid)
    lookup = Mock(side_effect=[20, 10, 30])
    monkeypatch.setattr(queenbot, "find_game", lookup)
    guard = queenbot.Minimized(child)
    guard.check()
    user.ShowWindowAsync.assert_called_once_with(20, 7)
    user.IsIconic.return_value = True
    guard.check()
    user.IsIconic.return_value = False
    user.GetForegroundWindow.return_value = 20
    guard.check()
    handles[20] = 12
    guard.check()
    guard.check()
    child.poll.return_value = 0
    guard.check()
    assert lookup.call_args_list == [call(42)] * 3
    assert user.ShowWindowAsync.call_args_list == [call(20, 7), call(20, 6), call(30, 7)]
    user.SetForegroundWindow.assert_not_called()


def test_return_to_game_filters_by_pid_even_with_bot_in_front(monkeypatch):
    api = Mock()
    api.GetForegroundWindow.return_value = 9
    api.IsIconic.return_value = False

    def title(hwnd, buf, size):
        buf.value = "StarCraft II"

    def enum(callback, param):
        for hwnd in (9, 4):
            if not callback(hwnd, param):
                break

    def owner(hwnd, pid):
        return hwnd == pid

    api.GetWindowTextW.side_effect = title
    api.EnumWindows.side_effect = enum
    for module in (windows, hud):
        monkeypatch.setattr(module, "user", api)
        monkeypatch.setattr(module, "owns", owner)
    assert hud.show_game(4)
    assert api.SetForegroundWindow.call_args.args[0].value == 4
    assert not hud.show_game(55)
    assert api.SetForegroundWindow.call_count == 1


@pytest.mark.parametrize("bot", [True, False])
def test_player_inherits_display_and_only_bot_requests_minimized(tmp_path, monkeypatch, bot):
    exe = tmp_path / "Versions/Base98745/SC2_x64.exe"
    child = Mock()
    child.poll.return_value = None
    launch = Mock(return_value=child)
    socket = Mock()
    socket.recv.return_value = sc.Response(
        status=sc.launched, ping={"base_build": 98745}
    ).SerializeToString()
    monkeypatch.setattr(client, "launch", launch)
    monkeypatch.setattr(client, "wait_for_socket", lambda *args: socket)
    with client.open_client(exe, tmp_path, 8765, queenbot.QueenMatch(), lambda: False, bot=bot):
        args, directory = launch.call_args.args
        assert args[1:5] == ["-listen", "127.0.0.1", "-port", "8765"]
        assert directory == tmp_path / "Support64"
        if bot:
            assert "-displayMode" in args
            assert launch.call_args.kwargs["startupinfo"].wShowWindow == 7
        else:
            assert not launch.call_args.kwargs
            assert args[1::2] == ["-listen", "-port", "-dataDir", "-tempDir"]
    child.wait.assert_called_once()
    socket.close.assert_called_once()


def participants():
    info = sc.ResponseGameInfo(
        map_name=queenbot.ARENA,
        player_info=[
            {"type": sc.Participant, "player_id": 1, "race_actual": common.Terran},
            {"type": sc.Participant, "player_id": 2, "race_requested": common.Zerg},
        ],
    )
    games = []
    for pid in (1, 2):
        game = Mock(player=pid, status=sc.in_game)
        game.child.pid = pid + 100
        game.profile.return_value = nullcontext({"SupplyDepot": "WE"})
        game.request.side_effect = lambda name, player=pid, **kw: (
            info if name == "game_info" else SimpleNamespace(player_id=player)
        )
        games.append(game)
    return *games, info


def test_two_fresh_participants_normal_fog_realtime_and_native_input():
    player, bot, _ = participants()
    with ThreadPoolExecutor(1) as pool:
        queenbot.start(player, bot, b"verified", (111, 112, 121, 122, 123, 124), pool)
    first, human, _ = player.request.call_args_list
    zerg = bot.request.call_args_list[0]
    assert first.kwargs == {
        "local_map": {"map_data": b"verified"},
        "player_setup": [{"type": sc.Participant}] * 2,
        "disable_fog": False,
        "realtime": True,
    }
    assert player.expected_keys == {"SupplyDepot": "WE"}
    player.check_keys.assert_called_once()
    assert human.kwargs["race"] == common.Terran and zerg.kwargs["race"] == common.Zerg
    for join in (human, zerg):
        request = sc.RequestJoinGame(**join.kwargs)
        assert not request.options.raw_affects_selection and not request.options.show_cloaked
        assert request.server_ports.game_port == 121 and request.client_ports[0].base_port == 124
        assert request.host_ip == "" and not request.HasField("observed_player_id")
    assert not human.kwargs["options"].get("feature_layer")


@pytest.mark.parametrize("wrong", ["pid", "player", "map", "race", "select", "status"])
def test_verify_requires_two_matching_participants(wrong):
    player, bot, info = participants()
    if wrong == "pid":
        bot.child.pid = player.child.pid
    elif wrong == "player":
        bot.player = player.player
    elif wrong == "map":
        info.map_name = "Different edition"
    elif wrong == "race":
        info.player_info[1].race_requested = common.Protoss
    elif wrong == "select":
        info.options.raw_affects_selection = True
    elif wrong == "status":
        bot.status = sc.in_replay
    with pytest.raises(RuntimeError):
        queenbot.verify(player, bot)
    player.check_keys.assert_not_called()


def pipe(request):
    process = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO())
    bot_pipe.write(process.stdout, request.SerializeToString())
    process.stdout.seek(0)
    return process


@pytest.mark.parametrize(
    "request_fields",
    [
        {"debug": {}},
        {"step": {"count": 4}},
        {"create_game": {}},
        {"observation": {"disable_fog": True}},
        {"join_game": {}},
        {"restart_game": {}},
        {"action": {"actions": [{"action_chat": {"message": "no"}}]}},
    ],
)
def test_zerg_relay_rejects_nonpractice_commands(request_fields):
    bot = Mock(player=2, status=sc.in_game)
    with pytest.raises(ValueError, match="Unexpected QueenBot"):
        queenbot.relay(bot, pipe(sc.Request(**request_fields)))
    bot._exchange.assert_not_called()


def test_only_zerg_bridge_allows_a_raw_action():
    request = sc.Request(action={"actions": [{"action_raw": {"unit_command": {"ability_id": 1}}}]})
    bot = Mock(player=2, status=sc.in_game)

    def send(name, data):
        assert name == "action" and data == request.action
        bot.status = sc.ended
        return sc.Response(status=sc.ended, action={})

    bot._exchange.side_effect = send
    process = pipe(request)
    queenbot.relay(bot, process)
    process.stdin.seek(0)
    assert sc.ResponseJoinGame.FromString(bot_pipe.read(process.stdin)).player_id == 2
    assert sc.Response.FromString(bot_pipe.read(process.stdin)).status == sc.ended
    with pytest.raises(ValueError):
        client.LocalGame(None, None, queenbot.QueenMatch()).request("action")


@pytest.mark.parametrize("payload", [b"", b"\1", b"\xff" * 4, b"\0\0\0\2x"])
def test_short_and_unbounded_worker_messages_fail_closed(payload):
    with pytest.raises((EOFError, ValueError)):
        bot_pipe.read(BytesIO(payload))


def test_restart_replaces_both_clients_and_brain_before_second_attempt(tmp_path, monkeypatch):
    history = []

    @contextmanager
    def fresh(spec, folder, progress, cancelled):
        n = len(history) // 2 + 1
        history.append(("start", n))
        try:
            yield n, lambda: None
        finally:
            history.append(("end", n))

    monkeypatch.setattr(runner, "configuration", dict)
    monkeypatch.setattr(queenbot, "session", fresh)
    worker = runner.Worker(queenbot.QueenMatch(), tmp_path)
    worker.play = Mock(side_effect=[True, False])
    worker.run()
    assert history == [("start", 1), ("end", 1), ("start", 2), ("end", 2)]
    assert [c.args[1] for c in worker.play.call_args_list] == [1, 2]


@pytest.mark.parametrize("fail_at", ["loading", "playing", "never"])
def test_watchdog_covers_blocking_load_and_session_closes_both_clients(
    monkeypatch, tmp_path, fail_at
):
    seen = []
    loading, observed, finished = Event(), Event(), Event()
    player, zerg, _ = participants()
    monkeypatch.setattr(queenbot, "map_bytes", lambda: b"data")
    monkeypatch.setattr(client, "locate", lambda: "SC2")
    monkeypatch.setattr(client, "ensure_idle", lambda: None)
    monkeypatch.setattr(client, "verify_binary", lambda exe: None)
    monkeypatch.setattr(queenbot.ownership, "claim", nullcontext)
    monkeypatch.setattr(client, "shared_settings", nullcontext)
    monkeypatch.setattr(queenbot, "local_ports", lambda: [1, 2, 3, 4, 5, 6])

    @contextmanager
    def worker(folder, pool, done):
        try:
            yield "worker"
        finally:
            assert done()
            finished.set()

    @contextmanager
    def open_game(exe, folder, port, spec, cancelled, *, bot=False):
        seen.append(("open", port, bot))
        try:
            yield zerg if bot else player
        finally:
            assert finished.is_set()
            seen.append(("close", port))

    def check(guard):
        assert guard.child is zerg.child
        if loading.is_set():
            observed.set()

    def load(terran, other, data, ports, pool, race):
        assert race == "Terran"
        loading.set()
        assert observed.wait(timeout=2)
        assert pool.submit(lambda: 42).result(timeout=2) == 42
        if fail_at == "loading":
            raise RuntimeError("loading")

    monkeypatch.setattr(client, "open_client", open_game)
    monkeypatch.setattr(queenbot, "worker", worker)
    monkeypatch.setattr(queenbot.Minimized, "check", check)
    monkeypatch.setattr(queenbot, "start", load)
    monkeypatch.setattr(queenbot, "relay", lambda zerg, process: finished.wait(timeout=2))
    expected = nullcontext() if fail_at == "never" else pytest.raises(RuntimeError, match=fail_at)
    with (
        expected,
        queenbot.session(queenbot.QueenMatch(), tmp_path, Mock(), lambda: False) as match,
    ):
        game, monitor = match
        assert game is player and observed.is_set()
        monitor()
        if fail_at == "playing":
            raise RuntimeError("playing")
    assert seen == [("open", 1, True), ("open", 2, False), ("close", 2), ("close", 1)]
