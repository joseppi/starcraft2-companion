"""No SC2 process, networking, private replays or file changes outside temporary profiles."""

import os
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter as now
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest
from PySide6.QtCore import QRect, Qt
from s2clientprotocol import raw_pb2 as raw

from companion.cue_highlights import cue_badges
from companion.model import DensityError, layout
from companion.planning.spec import LOOPS
from companion.play import client, hud, ownership, profiles, runner, screen
from companion.play.client import COMMANDS, LocalGame, MatchSpec, common, sc
from companion.play.telemetry import Event, Sample, Tracker
from companion.play.timing import (
    RecordedStart,
    SessionBuild,
    clock_text,
    difference,
    practice_targets,
)
from companion.play.trainer import MILESTONES, Attempt, Mode
from companion.play.training_data import ATTACHED, Production, TrainingData
from companion.session import Poller
from companion.window import Window


def building(tag, kind=19, progress=0.03, owner=1, ally=raw.Self, display=raw.Visible):
    return raw.Unit(
        tag=tag,
        unit_type=kind,
        owner=owner,
        alliance=ally,
        display_type=display,
        build_progress=progress,
    )


def frame(loop, *units, dead=(), pid=1):
    return sc.ResponseObservation(
        observation={
            "game_loop": loop,
            "player_common": {
                "player_id": pid,
                "minerals": 110,
                "vespene": 23,
                "food_used": 18,
                "food_cap": 23,
                "food_workers": 16,
                "idle_worker_count": 1,
                "army_count": 2,
            },
            "raw_data": {"units": units, "event": {"dead_units": dead}},
        }
    )


@pytest.fixture
def tracker():
    return Tracker(
        1, {19: "Supply Depot", 47: "Supply Depot", 20: "Refinery", 21: "Barracks", 46: "Barracks"}
    )


def test_self_only_and_no_hidden_placeholder_or_foreign_death(tracker):
    snap = tracker.read(
        frame(
            10,
            building(1, owner=2),
            building(2, ally=raw.Enemy),
            building(3, display=raw.Placeholder),
            building(4, display=raw.Snapshot),
            building(5, display=raw.Hidden),
            building(6, ally=raw.Ally),
            building(0),
            building(7, kind=99),
            dead=[1, 4, 99],
        )
    )
    assert snap == Sample(10, 110, 23, 18, 23, 16, ())
    assert tracker.seen == {}
    assert not hasattr(snap, "raw_data")
    with pytest.raises(ValueError):
        tracker.read(frame(20, pid=2))


def test_two_starts_same_tick_reordering_completion_and_lowering(tracker):
    assert tracker.read(frame(380, building(100), building(101))).events == (
        Event(380, "Supply Depot", 1, "started"),
        Event(380, "Supply Depot", 2, "started"),
    )
    assert not tracker.read(frame(381, building(101), building(100))).events
    assert tracker.read(frame(891, building(101, progress=1))).events == (
        Event(891, "Supply Depot", 2, "complete"),
    )
    assert not tracker.read(frame(903, building(101, 47, 1))).events
    assert tracker.read(frame(904, dead=[100, 101])).events == (
        Event(904, "Supply Depot", 1, "interrupted"),
        Event(904, "Supply Depot", 2, "lost"),
    )
    assert tracker.read(frame(905, building(102))).events == (
        Event(905, "Supply Depot", 3, "started"),
    )


def test_completed_initial_unit_is_never_an_invented_start(tracker):
    assert tracker.read(frame(10, building(1, 21, 1))).events == (
        Event(10, "Barracks", 1, "present"),
    )
    assert not tracker.read(frame(11, building(1, 46, 1))).events
    assert tracker.read(frame(12, building(2, 20))).events == (Event(12, "Refinery", 1, "started"),)
    with pytest.raises(ValueError):
        tracker.read(frame(8))


def test_only_own_terminal_result_and_no_end_stub_clock_jump(tracker):
    tracker.read(frame(1944))
    end = sc.ResponseObservation(
        observation={"game_loop": 0xFFFFFFFF},
        player_result=[
            {"player_id": 2, "result": sc.Victory},
            {"player_id": 1, "result": sc.Defeat},
        ],
    )
    last = tracker.read(end)
    assert last.result == "Defeat" and last.loop == 1944 and not last.events


def test_worker_resets_first_starts_after_restart_and_reports_result(tmp_path, monkeypatch):
    game = Mock(player=1, expected_keys={}, status=sc.in_game)
    game.child.pid = 5
    game.request.return_value.units = [
        SimpleNamespace(unit_id=i, name=n)
        for i, n in [(19, "SupplyDepot"), (20, "Refinery"), (21, "Barracks")]
    ]
    final = frame(410, building(1))
    final.player_result.add(player_id=1, result=sc.Victory)
    game.observe.side_effect = [frame(412, building(1)), final]
    monkeypatch.setattr(runner, "session", lambda *args: nullcontext(game))
    monkeypatch.setattr(runner, "configuration", dict)
    worker = runner.Worker(MatchSpec(), tmp_path)
    samples, stages, failures = [], [], []

    def receive(attempt, pid, when, sample):
        samples.append((attempt, pid, sample.events))
        if attempt == 1:
            worker.retry_requested.set()

    worker.frame.connect(receive)
    worker.stage.connect(stages.append)
    worker.failed.connect(failures.append)
    worker.run()
    game.restart.assert_called_once_with()
    assert not failures and stages == ["Restarting", "Victory"]
    assert samples == [
        (1, 5, (Event(412, "Supply Depot", 1, "started"),)),
        (2, 5, (Event(410, "Supply Depot", 1, "started"),)),
    ]


def test_allowlist_and_standard_difficulty():
    assert COMMANDS == {
        "ping",
        "create_game",
        "join_game",
        "game_info",
        "data",
        "observation",
        "restart_game",
        "quit",
    }
    assert tuple(client.LEVELS.values()) == tuple(range(sc.VeryEasy, sc.VeryHard + 1))
    for kwargs in ({"difficulty": "CheatVision"}, {"opponent": "Human"}, {"arena": "../arbitrary"}):
        with pytest.raises(ValueError):
            MatchSpec(**kwargs)
    game = LocalGame(None, None, MatchSpec())
    for name in (
        "action",
        "obs_action",
        "debug",
        "step",
        "map_command",
        "start_replay",
        "save_map",
        "quick_load",
    ):
        with pytest.raises(ValueError):
            game.request(name)
    with pytest.raises(ValueError):
        game.request("observation", disable_fog=True)
    with pytest.raises(RuntimeError):
        game.observe()


def test_cancel_while_waiting_for_sc2_does_not_repeat_request_or_block_quit():
    child = Mock()
    child.poll.return_value = None
    ws = Mock()
    cancelled = False

    def wait(timeout):
        nonlocal cancelled
        assert timeout <= 0.25
        cancelled = True
        raise TimeoutError

    ws.recv.side_effect = wait
    game = LocalGame(child, ws, MatchSpec(), lambda: cancelled)
    with pytest.raises(InterruptedError):
        game.request("ping")
    game.request("quit")
    assert ws.recv.call_count == 1
    assert [
        sc.Request.FromString(c.args[0]).WhichOneof("request") for c in ws.send.call_args_list
    ] == [
        "ping",
        "quit",
    ]


def test_create_join_normal_fog_selected_ai_and_no_multiplayer():
    game = LocalGame(
        None, None, MatchSpec(opponent="Protoss", difficulty="Harder", use_hotkeys=False)
    )
    game.status = sc.launched
    game.verify = Mock()
    game.request = Mock(return_value=SimpleNamespace(player_id=1))
    game.create(b"known")
    first, second = game.request.call_args_list
    assert first == call(
        "create_game",
        local_map={"map_data": b"known"},
        player_setup=[
            {"type": sc.Participant},
            {"type": sc.Computer, "race": common.Protoss, "difficulty": sc.Harder},
        ],
        disable_fog=False,
        realtime=True,
    )
    assert second.args == ("join_game",) and second.kwargs["race"] == common.Terran
    assert set(second.kwargs) == {"race", "options"}
    assert [k for k, v in second.kwargs["options"].items() if v] == ["raw"]
    assert game.player == 1
    game.verify.assert_called_once()


@pytest.mark.parametrize(
    "bad", ["observer", "human", "extra", "difficulty", "race", "id", "status", "map", "selection"]
)
def test_verify_rejects_nonpractice_sessions(bad):
    game = LocalGame(None, None, MatchSpec())
    game.status = sc.in_game
    game.player = 1
    info = sc.ResponseGameInfo(
        map_name="Fear and Faith LE",
        player_info=[
            {"player_id": 1, "type": sc.Participant, "race_actual": common.Terran},
            {
                "player_id": 2,
                "type": sc.Computer,
                "race_requested": common.Zerg,
                "difficulty": sc.VeryEasy,
            },
        ],
    )
    game.request = Mock(return_value=info)
    assert game.verify() == "Fear and Faith LE"
    me, ai = info.player_info
    if bad == "observer":
        me.type = sc.Observer
    if bad == "human":
        ai.type = sc.Participant
    if bad == "extra":
        info.player_info.add(type=sc.Observer)
    if bad == "difficulty":
        ai.difficulty = sc.CheatMoney
    if bad == "race":
        me.race_actual = common.Zerg
    if bad == "id":
        game.player = 2
    if bad == "status":
        game.status = sc.in_replay
    if bad == "map":
        info.map_name = "Other"
    if bad == "selection":
        info.options.raw_affects_selection = True
    with pytest.raises(RuntimeError):
        game.verify()


def test_detect_only_real_versions_and_refuse_changed_binary(tmp_path, monkeypatch):
    docs = tmp_path / "Documents"
    docs.mkdir()
    top = tmp_path / "SC2"
    (top / "Support64").mkdir(parents=True)
    for name in ("Base4", "Base33", "Base999bad", "Base100"):
        folder = top / "Versions" / name
        folder.mkdir(parents=True)
        if name != "Base100":
            (folder / "SC2_x64.exe").write_bytes(b"fixture")
    (docs / "ExecuteInfo.txt").write_text(f"executable = {top / 'Versions/Base4/SC2_x64.exe'}\n\0")
    monkeypatch.setattr(client, "documents", lambda: docs)
    with pytest.raises(RuntimeError, match="supports SC2 build"):
        client.locate()
    monkeypatch.setattr(client, "SUPPORTED_BUILD", 33)
    exe = client.locate()
    assert exe.parent.name == "Base33"
    with pytest.raises(RuntimeError):
        client.verify_binary(exe)


def test_existing_game_refusal_happens_before_launch(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "locate", lambda: tmp_path / "Versions/Base1/SC2_x64.exe")
    monkeypatch.setattr(
        client.psutil,
        "process_iter",
        lambda fields: [SimpleNamespace(info={"name": "SC2_x64.exe"})],
    )
    popen = Mock()
    monkeypatch.setattr(client.subprocess, "Popen", popen)
    with (
        pytest.raises(RuntimeError, match="already open"),
        client.session(MatchSpec(), tmp_path, lambda text: None, lambda: False),
    ):
        pytest.fail("Must refuse a second session")
    popen.assert_not_called()


def test_modified_cache_is_rejected_without_fetching(tmp_path, monkeypatch):
    monkeypatch.setenv("ProgramData", str(tmp_path))
    path = screen.cache_file(screen.LADDER[MatchSpec.arena])
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not the map")
    with pytest.raises(ValueError):
        client.map_bytes(MatchSpec.arena)
    assert path.read_bytes() == b"not the map"


def test_quit_keeps_connection_open_until_sc2_exits():
    local = Mock()
    local.child.poll.return_value = None
    client.close_client(local.child, local.game)
    assert local.mock_calls == [
        call.game.request("quit"),
        call.child.poll(),
        call.child.wait(timeout=12),
        call.game.ws.close(),
    ]


def test_early_game_exit_offers_a_recovery_step_without_connecting(monkeypatch):
    child = Mock()
    child.poll.return_value = 0x20010000
    connect = Mock()
    monkeypatch.setattr(client, "connect", connect)
    with pytest.raises(RuntimeError, match="display is active"):
        client.wait_for_socket(child, 12345, lambda: False)
    connect.assert_not_called()


def test_quit_reports_unresponsive_child_and_closes_socket():
    local = Mock()
    local.child.poll.return_value = None
    local.child.wait.side_effect = [client.subprocess.TimeoutExpired("practice", 12), 1]
    with pytest.raises(RuntimeError, match="unresponsive"):
        client.close_client(local.child, local.game)
    local.child.terminate.assert_called_once_with()
    local.game.ws.close.assert_called_once_with()


def test_read_only_handle_closes_after_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(client, "documents", lambda: tmp_path)
    config = tmp_path / "Variables.txt"
    config.write_text("unchanged")
    with pytest.raises(InterruptedError), client.shared_settings():
        assert config.read_text() == "unchanged"
        with pytest.raises(PermissionError):
            config.write_text("ignored")
        raise InterruptedError()
    assert config.read_text() == "unchanged"
    config.write_text("released")


@pytest.fixture
def page(app, service, tmp_path, monkeypatch):
    monkeypatch.setenv("SC2_COMPANION_HOME", str(tmp_path))
    monkeypatch.setattr(screen, "locate", lambda: Path("Versions/Base98745/SC2_x64.exe"))
    monkeypatch.setattr(screen, "documents", lambda: tmp_path)
    monkeypatch.setattr(screen, "show_game", lambda pid: True)
    monkeypatch.setattr(screen, "ensure_idle", lambda: None)
    monkeypatch.setattr(screen, "map_bytes", lambda name: b"test")
    monkeypatch.setattr(screen, "cache_file", lambda name: tmp_path / "mock")
    monkeypatch.setattr(screen.Catalog, "list", lambda _: ([], []))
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


def test_navigation_isolation_and_byun_mvp(page, app):
    w = page.host
    tabs = [w.discover_tab, w.library_tab, w.maps_tab, w.play_tab]
    assert [t.text() for t in tabs] == ["Discover", "Library", "Game Plan", "Play"]
    for i, tab in enumerate(tabs):
        tab.click()
        app.processEvents()
        assert tab.isChecked() and (page.isVisible() == (i == 3))
    assert page.level.currentText() == "Very Easy" and page.race.currentText() == "Zerg"
    assert page.build.name == "ByuN · 2-1-1 vs Dark"
    assert [c.at for c in page.build.visible[:3]] == [17, 39, 44]
    assert w.keys is None and w.tray is None and not page.busy


def training_sample(loop, *events, pending=(), attached=False, army=(0, 0), available=True):
    observed = frozenset(k[0] for k in MILESTONES)
    return Sample(
        loop,
        400,
        200,
        15,
        23,
        12,
        events,
        tracked=observed,
        training=TrainingData(
            Production(army[0]),
            Production(army[1]),
            attached,
            frozenset(pending),
            observed if available else frozenset(),
        ),
    )


@pytest.mark.parametrize("height,speed", [(1080, 3), (1440, 6), (2160, 16)])
def test_training_holds_at_confirmed_loop_release_on_order_score_foundation(
    page, monkeypatch, height, speed
):
    area = QRect(0, 0, height * 16 // 9, height)
    monkeypatch.setattr(hud, "game_area", lambda pid: area)
    page.host.service.settings.speed = speed
    attempt = Attempt()
    display = page.hud
    display.begin(555, attempt)
    states = page.host.overlay.highlights
    cue, target = display.targets["Supply Depot", 1]
    assert (
        round(next(c.at for *_, c in page.timeline.plan if c.structure == "Supply Depot") * LOOPS)
        == target
    )

    def show(t, snap):
        attempt.observe(snap)
        display.update(snap, t)
        assert display.paint(t + 0.096)
        return states.state(cue, page.host.overlay.t, page.host.overlay.next_cue())

    assert show(1, training_sample(target - 1)) == "ready"
    assert show(1.1, training_sample(target - 1)) == "ready"
    assert show(1.2, training_sample(target)) == "now"
    assert show(1.3, training_sample(target + 224)) == "now"
    assert states.delay(cue, cue) == "+10.0s"
    assert display.readout.shortcut.endswith(page.host.service.settings.keys[1])
    assert show(1.4, training_sample(6700)) == "now"  # holds after the original cutoff
    assert page.host.overlay.t == target / LOOPS
    assert show(1.5, training_sample(6702, pending={("Supply Depot", 1)})) == "ordered"
    assert not states.done(cue, page.host.overlay.t)
    assert page.host.overlay.next_cue().structure == "Barracks"
    assert show(1.6, training_sample(6710)) == "now"
    assert show(1.7, training_sample(6712, Event(6712, "Supply Depot", 1, "started"))) == "done"
    assert states.observed[id(cue)] == 6712
    assert states.sample_loop == 6712 and states.presentation_loop == target
    assert not display.paint(2.71) and not display.readout.isVisible()
    display.reset()


def test_training_reanchors_on_foundation_without_reversing_the_strip(page, monkeypatch):
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    display = page.hud
    attempt = Attempt()
    display.begin(555, attempt)
    positions = []
    for loop in range(379, 525, 2):
        events = (Event(461, "Supply Depot", 1, "started"),) if loop == 461 else ()
        snap = training_sample(
            loop, *events, pending={("Supply Depot", 1)} if 395 <= loop < 461 else ()
        )
        attempt.observe(snap)
        display.update(snap, snap.seconds)
        assert display.paint(snap.seconds + 0.07)
        positions.append(page.host.overlay.t)
    assert positions == sorted(positions)
    assert attempt.offset == 461 - 382
    assert positions[-1] < 895 / LOOPS
    display.reset()


def test_training_mode_and_skip_shortcuts_are_scoped_to_own_match_and_fresh_attempt(
    page, monkeypatch
):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    monkeypatch.setattr(screen, "game_area", lambda pid: None)
    assert page.coaching.mode == Mode.ASSISTED and not page.coaching.paced
    assert page.coaching.isVisible()
    page.start_button.click()
    worker = page.worker
    assert not worker.spec.paced and ATTACHED in worker.targets
    page.accept(1, 555, now(), training_sample(450))
    assert page.training.holding == ("Supply Depot", 1)
    page.host.control("reset")
    assert not page.training.skipped
    monkeypatch.setattr(screen, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    page.host.control("reset")
    assert page.training.skipped == {("Supply Depot", 1)}
    assert page.recorded["Supply Depot"].text() == "Skipped"
    page.accept(1, 555, now(), training_sample(460, Event(460, "Supply Depot", 1, "started")))
    assert page.recorded["Supply Depot"].text() == clock_text(460)
    assert "Skipped" in page.recorded["Supply Depot"].toolTip()
    page.coaching.modes.actions()[2].trigger()
    assert page.training.mode == Mode.CHALLENGE
    assert page.table.isColumnHidden(3) and not page.progress.isVisible()
    assert page.host.overlay.next_cue() is None
    for cue in page.hud.build.visible:
        assert page.host.overlay.highlights.state(cue, 100, None) == "later"
        assert not page.host.overlay.highlights.delay(cue, None)
    assert page.hud.end == 460 / LOOPS
    page.retry()
    assert not page.training and not page.starts
    page.accept(2, 555, now(), training_sample(0))
    assert page.training.mode == Mode.CHALLENGE
    assert not page.training.actual and not page.training.skipped
    page.accept(2, 555, now(), training_sample(6300, attached=True, army=(16, 2)))
    assert page.training.produced_at == 6300
    page.stop()
    page.finished()
    assert page.progress.isVisible() and not page.table.isColumnHidden(3)
    assert (
        "1/9" in page.progress.heading.text()
        and clock_text(6300) in page.progress.production.text()
    )
    assert page.recorded[ATTACHED].text() == clock_text(6300)


def test_paced_launch_is_explicit_and_never_uses_saved_profile_settings(page, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    monkeypatch.setattr(screen, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    saved = page.host.service.settings.model_dump()
    page.coaching.clocks.actions()[1].trigger()
    page.coaching.modes.actions()[1].trigger()
    page.start_button.click()
    worker = page.worker
    assert worker.spec.paced and not page.coaching.clocks.isEnabled()
    page.accept(1, 555, now(), training_sample(610))
    page.accept(1, 555, now(), training_sample(612))
    assert page.training.mode == Mode.GUIDED
    assert not worker.simulation.paused and "Showing delays" in page.progress.note.text()
    page.host.control("toggle")
    assert worker.simulation.paused and page.controls.pause.text() == "Resume"
    page.controls.pause.click()
    assert not worker.simulation.paused
    page.stop()
    page.finished()
    assert page.host.service.settings.model_dump() == saved


def test_missing_map_can_be_rechecked_without_reopening(page, monkeypatch):
    unavailable = Mock(side_effect=[ValueError("Missing or changed map"), b"verified"])
    monkeypatch.setattr(screen, "map_bytes", unavailable)
    page.refresh()
    assert not page.ready and not page.start_button.isEnabled()
    assert page.check_button.isVisible() and "local SC2 cache" in page.problem.text()
    assert "Open the map" in page.message.text()
    page.check_button.click()
    assert not page.check_button.isVisible() and page.ready and not page.error
    assert page.start_button.isEnabled() and page.status.text().startswith("Ready")


def test_no_client_or_existing_game_keeps_library_controls_and_overlay(page, monkeypatch):
    hide = Mock()
    monkeypatch.setattr(page.hud, "hide", hide)
    page.overlay.click()
    monkeypatch.setattr(screen, "ensure_idle", Mock(side_effect=RuntimeError("Already open")))
    page.start_button.click()
    assert page.error == "Already open" and page.host.library_tab.isEnabled()
    assert not page.busy and not page.host.service.playing_offline
    monkeypatch.setattr(screen, "locate", Mock(side_effect=FileNotFoundError("Open SC2 once")))
    page.refresh()
    assert not page.ready and "Open SC2" in page.problem.text()
    assert "Open the map" not in page.message.text()
    hide.assert_not_called()


def test_practice_pauses_manual_clock_and_rejects_late_http_poll(page, monkeypatch):
    service = page.host.service
    service.control("start")
    clock = service.clock
    poller = Poller(service)
    state = service.selected, service.active, service.presets.model_copy(deep=True)
    assert poller.accepts(clock) and clock.status == "Running"
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.start_button.click()
    worker = page.worker
    assert worker and not poller.accepts(clock) and clock.status == "Paused"
    page.launch()
    page.host.control("reset")
    page.host.control("visibility")
    assert not page.overlay.isChecked() and not clock.hidden
    assert page.worker is worker and service.clock is clock
    page.stop()
    assert worker.stop_requested.is_set() and not poller.accepts(clock)
    page.finished()
    assert poller.accepts(clock) and service.clock is clock and clock.status == "Running"
    assert (service.selected, service.active, service.presets) == state
    assert not page.elapsed.text()


@pytest.fixture
def practice_marker(monkeypatch):
    monkeypatch.setattr(ownership, "NAME", rf"Local\SC2Companion.test-{uuid4().hex}")


def test_other_profile_hides_existing_overlays_and_resumes(page, practice_marker):
    w = page.host
    service = w.service
    poller = Poller(service)
    service.control("start")
    w.tick()
    assert w.overlay.isVisible() and poller.accepts(service.clock)
    w.macro.show()
    w.match_overlay.pending = object()
    picker = w.match_overlay.picker = Mock()
    try:
        with ownership.claim():
            assert service.practice_active and not service.playing_offline
            assert not poller.accepts(service.clock)
            w.tick()
            assert not w.overlay.isVisible() and not w.macro.isVisible()
            assert w.match_overlay.pending is None
            picker.hide.assert_called()
            w.control("visibility")
            w.tick()
            assert not service.clock.hidden and not w.overlay.isVisible()
    finally:
        w.match_overlay.picker = None
    w.tick()
    assert w.overlay.isVisible() and poller.accepts(service.clock)


def test_play_owns_the_strip_even_when_practice_hud_is_toggled_off(
    page, practice_marker, monkeypatch
):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    w = page.host
    w.service.control("start")
    w.tick()
    assert w.overlay.isVisible()
    page.start_button.click()
    assert not w.overlay.isVisible()
    with ownership.claim():
        page.accept(1, 987, now(), Sample(0, 50, 0, 12, 15, 12, ()))
        w.tick()
        assert w.overlay.isVisible() and page.hud.readout.isVisible()
        page.overlay.click()
        w.tick()
        assert not w.overlay.isVisible() and not page.hud.readout.isVisible()
        page.retry()
        w.tick()
        assert not w.overlay.isVisible()
        page.stop()
    page.finished()
    assert w.overlay.isVisible() and not page.hud.readout.isVisible()


def test_game_claim_covers_startup_and_is_released_on_error(practice_marker, tmp_path, monkeypatch):
    monkeypatch.setattr(client, "ensure_idle", lambda: None)
    monkeypatch.setattr(client, "map_bytes", lambda name: b"mock")
    monkeypatch.setattr(client, "locate", lambda: tmp_path / "Versions/Base98745/SC2_x64.exe")
    monkeypatch.setattr(client, "verify_binary", lambda exe: None)

    def fail_before_launch():
        assert ownership.active()
        with pytest.raises(RuntimeError, match="already starting"), ownership.claim():
            pytest.fail("A second profile obtained the practice client")
        assert ownership.active()
        raise OSError("Startup failed")

    monkeypatch.setattr(client, "shared_settings", fail_before_launch)
    assert not ownership.active()
    with (
        pytest.raises(OSError, match="Startup failed"),
        client.session(MatchSpec(), tmp_path, lambda text: None, lambda: False),
    ):
        pytest.fail("Unexpected client start")
    assert not ownership.active()


def test_restart_rejects_old_frames_and_resets_measurements(page, app, tracker, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    page.accept(1, 987, now(), tracker.read(frame(400, building(1))))
    assert page.recorded["Supply Depot"].text() == "0:17.9"
    assert page.differences["Supply Depot"].text() == "+0.8s"
    assert not page.race.isEnabled()
    page.retry()
    assert not page.host.overlay.highlights.observed
    assert all(value.text() == "—" for value in page.differences.values())
    page.accept(1, 987, now(), tracker.read(frame(420, building(2, 21))))
    assert not page.starts and not page.hud.sample
    page.accept(2, 987, now(), Sample(0, 50, 0, 12, 15, 12, ()))
    assert page.stage == "Playing" and page.attempt == 2 and page.restart_button.isEnabled()
    assert all(value.text() == "—" for value in page.recorded.values())
    page.stop()
    page.accept(2, 987, now(), tracker.read(frame(600, building(3, 20))))
    assert not page.starts and not page.hud.sample
    page.finished()
    assert not page.busy and page.level.isEnabled() and page.start_button.isEnabled()


def test_foreground_cutoff_and_stale_clock(page, app, tracker, monkeypatch):
    display = page.hud
    area = QRect(0, 0, 1920, 1080)
    monkeypatch.setattr(hud, "game_area", lambda pid: area if pid == 300 else None)
    display.begin(300)
    display.update(tracker.read(frame(0)), 1)
    assert display.paint(1.7)
    assert page.host.overlay.t == 0
    assert page.host.overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert display.readout.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    display.update(tracker.read(frame(224)), 2)
    display.paint(2.6)
    assert page.host.overlay.t == 10  # waiting must not move beyond loop 224
    assert not display.paint(3.1)
    assert not page.host.overlay.isVisible() and not display.readout.isVisible()
    display.update(tracker.read(frame(225)), 3.2)
    display.pid = 301
    assert not display.paint(3.2)
    display.pid = 300
    display.update(tracker.read(frame(6160)), 3.3)
    assert not display.paint(3.3)
    page.host.service.settings.macro_enabled = True
    assert display.paint(3.3) and page.host.macro.isVisible()
    display.reset()
    assert not page.host.macro.isVisible()


@pytest.mark.parametrize(
    "actual,expected",
    [(1006, "+0.8s"), (977, "−0.5s"), (988, "0.0s"), (987, "0.0s"), (989, "0.0s")],
)
def test_difference_uses_unrounded_loops_and_never_displays_negative_zero(actual, expected):
    assert clock_text(988) == "0:44.1"
    assert clock_text(1006) == "0:44.9"
    assert clock_text(1343) == "1:00.0"
    assert difference(actual, 988)[0] == expected


def test_running_and_recorded_delay_use_the_same_rounding_as_play(page):
    display = page.hud
    display.begin(555)
    depot, target = display.targets["Supply Depot", 1]
    states = page.host.overlay.highlights
    for late, text in [(28, "+1.2s"), (84, "+3.8s"), (140, "+6.2s"), (588, "+26.2s")]:
        sample = Sample(target + late, 110, 0, 14, 15, 14, ())
        display.update(sample, sample.seconds)
        assert states.delay(depot, depot) == difference(sample.loop, target)[0] == text
    event = Event(sample.loop, "Supply Depot", 1, "started")
    display.update(Sample(sample.loop, 10, 0, 14, 15, 14, (event,)), sample.seconds)
    assert states.delay(depot, None) == "+26.2s"
    display.reset()


def test_practice_only_uses_game_five_targets_within_the_opening(page):
    timed, targets = practice_targets(page.build)
    assert [c.at for c in page.build.visible[:3]] == [17, 39, 44]
    assert [round(c.at * 22.4) for c in timed.visible[:3]] == [382, 895, 988]
    assert [loop for _, loop in targets.values()] == [
        382,
        895,
        988,
        1949,
        2232,
        2466,
        2667,
        2766,
        2970,
        3233,
        3529,
        3843,
        3984,
        4383,
        4478,
        4974,
        5115,
        5640,
        5822,
        5899,
        5956,
    ]
    assert targets["Command Center", 2][1] == 2232
    assert targets["Factory Reactor", 1][1] == 4478
    assert targets["Stimpack", 1][1] == 3984
    assert page.timeline.goals and page.timeline.build is page.build
    assert ("Supply Depot", 6) not in targets
    assert ("Barracks", 3) not in targets
    other = page.build.model_copy(update={"origin": "different-game"})
    assert practice_targets(other) == (other, {})


@pytest.mark.parametrize("height,speed", [(1080, 3), (1440, 6), (2160, 16)])
def test_practice_warning_does_not_move_the_building_crossing(page, monkeypatch, height, speed):
    area = QRect(0, 0, height * 16 // 9, height)
    monkeypatch.setattr(hud, "game_area", lambda pid: area)
    page.host.service.settings.speed = speed
    page.hud.begin(555)
    overlay = page.host.overlay
    tracked = frozenset(name for name, _ in page.hud.targets)
    prior = ()
    for (name, number), (cue, target) in page.hud.targets.items():
        for loop in (target - 1, target, target + 1):
            sample = Sample(loop, 0, 0, 14, 15, 13, prior, tracked=tracked)
            page.hud.update(sample, sample.seconds)
            assert page.hud.paint(sample.seconds)
            assert overlay.next_cue() is cue
            rect = next(r for c, r, _ in overlay.sprites(cue) if c is cue)
            head, _ = overlay.axis()
            assert rect.left() - head == pytest.approx((target - loop) * speed / LOOPS)
        prior = (Event(target + 2, name, number, "started"),)
    page.hud.reset()


def test_research_on_the_strip_crosses_at_order_and_resolves_on_observed_start(page, monkeypatch):
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    name = "Infantry Weapons Level 1"
    build = SessionBuild(
        "Weapons",
        "Test",
        "Terran",
        "TvZ",
        "a" * 64,
        300,
        (RecordedStart(6273 / LOOPS, name, None), RecordedStart(290, "Supply Depot", None)),
    )
    display = page.hud
    display.select(build)
    display.begin(555)
    overlay = page.host.overlay
    cue = display.targets[name, 1][0]
    for loop, state in ((6250, "ready"), (6273, "now"), (6279, "done")):
        events = (Event(loop, name, 1, "started"),) if state == "done" else ()
        sample = Sample(
            loop, 150, 150, 50, 64, 31, events, tracked={name}, mineral_costs=((name, 100),)
        )
        display.update(sample, sample.seconds)
        assert display.paint(sample.seconds)
        assert overlay.highlights.state(cue, overlay.t, overlay.next_cue()) == state
        if state != "done":
            assert display.readout.parts[-1] == "Next   +1 Infantry Weapons"
        else:
            assert display.readout.parts[-1] == "Next   Supply Depot"
        if state == "now":
            rect = next(r for c, r, _ in overlay.sprites() if c is cue)
            assert rect.left() == pytest.approx(overlay.axis()[0])
        assert not overlay.grab().isNull()
    display.reset()


def test_missed_building_cannot_hide_a_due_upgrade_or_override_challenge_mode(page):
    display = page.hud
    display.begin(555)
    cue, target = display.targets["Stimpack", 1]
    sample = Sample(
        target, 200, 200, 30, 40, 20, (), tracked={"Stimpack"}, mineral_costs=(("Stimpack", 100),)
    )
    display.update(sample, sample.seconds)
    state = page.host.overlay.highlights
    building = display.build.visible[0]
    assert state.state(cue, sample.seconds, building) == "now"
    state.challenge = True
    assert state.state(cue, sample.seconds, building) == "later"
    display.reset()


def test_gas_delay_stays_with_its_own_cue_and_first_start(page, tracker, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    page.accept(1, 111, now(), tracker.read(frame(1006, building(1, 20))))
    cue, _ = page.hud.targets["Refinery", 1]
    assert page.recorded["Refinery"].text() == "0:44.9"
    assert page.differences["Refinery"].text() == "+0.8s"
    states = page.host.overlay.highlights
    assert states.delay(cue, None) == "+0.8s"
    assert any(sprite is cue for *_, sprite in page.host.overlay.plan)
    page.accept(1, 111, now(), tracker.read(frame(1050, dead=(1,))))
    page.accept(1, 111, now(), tracker.read(frame(2959, building(2, 20))))
    assert page.differences["Refinery"].text() == "+0.8s"
    assert states.delay(cue, None) == "+0.8s"
    assert states.delay(page.hud.targets["Refinery", 2][0], None) is None
    assert len(states.observed) == 2
    page.stop()
    page.finished()
    assert not page.host.overlay.highlights.observed
    assert page.differences["Refinery"].text() == "+0.8s"


def test_completed_first_sighting_and_extra_structures_never_borrow_a_target(
    page, tracker, monkeypatch
):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    page.accept(1, 111, now(), tracker.read(frame(2100, building(1, 21, 1))))
    states = page.host.overlay.highlights
    first, _ = page.hud.targets["Barracks", 1]
    assert states.done(first, 94) and states.delay(first, None) is None
    page.accept(1, 111, now(), tracker.read(frame(2466, building(2, 21))))
    assert page.recorded["Barracks"].text() == "—"
    assert page.differences["Barracks"].text() == "—"
    assert states.delay(page.hud.targets["Barracks", 2][0], None) is None
    page.accept(1, 111, now(), tracker.read(frame(3000, building(3, 21))))
    assert len(states.observed) == 2
    page.stop()
    page.finished()


def test_multiplayer_schedule_has_one_next_cue_and_never_claims_a_delay(page):
    overlay = page.host.overlay
    overlay.load(page.build, page.host.pack, page.host.service.settings)
    depot, barracks = page.build.visible[:2]
    states = overlay.highlights
    for t, expected in (
        (11.99, "later"),
        (12.0, "ready"),
        (16.99, "ready"),
        (17, "now"),
        (17.99, "now"),
        (18, "done"),
    ):
        overlay.seek(t)
        focus = overlay.next_cue()
        assert focus is (barracks if t >= 17 else depot)
        assert states.state(depot, t, focus) == expected
        assert states.delay(depot, focus) is None
    overlay.seek(44.6)
    assert overlay.next_cue().label == "Orbital Command"
    assert not states.tracked and not states.observed
    assert all(states.delay(cue, cue) is None for cue in page.build.visible)
    states.observed[id(depot)] = None
    assert states.state(depot, 17.1, barracks) == "done"


@pytest.mark.parametrize("speed", [3, 6, 16])
def test_far_next_cue_is_still_visible_during_a_long_gap(page, speed):
    overlay = page.host.overlay
    settings = page.host.service.settings.model_copy(update={"speed": speed})
    overlay.load(page.build, page.host.pack, settings)
    overlay.seek(46)
    focus = overlay.next_cue()
    assert focus.label == "Orbital Command"
    assert overlay.highlights.state(focus, 46, focus) == "later"
    visible = [rect for cue, rect, _ in overlay.sprites(focus) if cue is focus]
    assert len(visible) == 1 and visible[0].right() <= overlay.track_width


def test_practice_only_times_a_confirmed_delay_and_resets_to_schedule(page, monkeypatch):
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    display = page.hud
    overlay = page.host.overlay
    display.begin(555)
    depot, barracks, gas = display.build.visible[:3]
    first = (Event(382, depot.label, 1, "started"), Event(884, barracks.label, 1, "started"))
    display.update(Sample(988, 80, 0, 17, 23, 16, first), 1)
    assert display.paint(1.09)
    states = overlay.highlights
    assert overlay.next_cue() is gas and states.state(gas, overlay.t, gas) == "now"
    assert states.delay(depot, gas) is states.delay(barracks, gas) is None
    assert states.delay(gas, gas) is None  # interpolation does not create a false warning
    display.update(Sample(999, 80, 0, 17, 23, 16, ()), 2)
    assert display.paint(2) and states.delay(gas, gas) == "+0.5s"
    assert display.readout.parts[-1] == "Next   Refinery"
    display.update(Sample(1006, 80, 0, 17, 23, 16, (Event(1006, "Refinery", 1, "started"),)), 3)
    assert display.paint(3)
    assert states.state(gas, overlay.t, overlay.next_cue()) == "done"
    assert states.delay(gas, None) == "+0.8s"
    assert display.readout.parts[-1] == "Next   Orbital Command"
    display.update(Sample(1300, 80, 0, 17, 23, 16, ()), 4)
    assert display.paint(4) and states.delay(gas, None) == "+0.8s"
    assert any(cue is gas for cue, _, _ in overlay.sprites())
    display.update(Sample(1950, 80, 0, 17, 23, 16, ()), 4.5)
    assert display.paint(4.5) and states.delay(gas, None) == "+0.8s"
    assert any(cue is gas and rect.left() < 0 < rect.right() for cue, rect, _ in overlay.sprites())
    display.update(Sample(2020, 80, 0, 17, 23, 16, ()), 5)
    assert display.paint(5)
    assert all(cue is not gas for cue, _, _ in overlay.sprites())
    assert overlay.next_cue().label == "Command Center"  # optional signal unavailable
    display.reset()
    assert not overlay.highlights.observed and not overlay.highlights.tracked


def test_out_of_order_completion_and_unmatched_base_cannot_hide_a_late_depot(page):
    display = page.hud
    overlay = page.host.overlay
    display.begin(555)
    depot, barracks = display.build.visible[:2]
    events = (Event(0, "Command Center", 1, "present"), Event(522, "Barracks", 1, "started"))
    display.update(Sample(525, 80, 0, 17, 23, 16, events), 1)
    overlay.seek(525 / 22.4)
    assert overlay.next_cue() is depot
    assert overlay.highlights.delay(depot, depot) == "+6.4s"
    assert overlay.highlights.done(barracks, overlay.t)
    overlay.seek(58)
    assert overlay.next_cue() is depot  # the icon is still partly visible
    overlay.seek(84)
    assert overlay.next_cue() is not depot  # skipping a cue cannot lock the strip
    display.reset()


@pytest.mark.parametrize("speed", [3, 6, 16])
def test_late_numbers_remain_attached_in_crowded_lanes_and_at_the_left_edge(page, speed):
    overlay = page.host.overlay
    settings = page.host.service.settings.model_copy(update={"speed": speed})
    overlay.load(page.hud.build, page.host.pack, settings)
    states = overlay.highlights
    states.tracked = {id(cue): loop for cue, loop in page.hud.targets.values()}
    for t in (54.1, 107, 126.2, 127.8, 201.4, 238.4, 274.8):
        states.observed = {
            key: loop + 18 for key, loop in states.tracked.items() if loop + 18 <= t * LOOPS
        }
        overlay.seek(t)
        focus = overlay.next_cue()
        sprites = list(overlay.sprites(focus))
        width = overlay.track_width
        height = overlay.track_height
        badges = list(
            cue_badges(sprites, states, focus, t, width, height / overlay.rows, lambda text: 33)
        )
        assert sum(label == "+0.8s" for _, label, _ in badges) == sum(
            id(cue) in states.observed for cue, _, _ in sprites
        )
        for i, (badge, text, state) in enumerate(badges):
            assert text == {"done": "+0.8s", "ready": "READY", "now": "NOW"}[state]
            assert 0 <= badge.left() < badge.right() <= width
            assert 0 <= badge.top() < badge.bottom() <= height
            assert not any(badge.intersects(other) for other, _, _ in badges[:i])


@pytest.mark.parametrize(("width", "speed"), [(1920, 3), (2560, 6), (3840, 16)])
def test_practice_adds_space_above_a_burst_without_moving_the_clock(
    page, monkeypatch, width, speed
):
    area = QRect(0, 0, width, width * 9 // 16)
    monkeypatch.setattr(hud, "game_area", lambda pid: area)
    settings = page.host.service.settings
    settings.speed = speed
    names = [
        "Barracks",
        "Engineering Bay",
        "Tech Lab",
        "Engineering Bay",
        "Supply Depot",
        "Factory",
    ]
    cues = tuple(RecordedStart((2240 + i * 4) / LOOPS, name, None) for i, name in enumerate(names))
    build = SessionBuild("Burst", "T", "Terran", "TvZ", "", 300, cues)
    # Practice has the uneditable source sequence. Keep ordinary editor validation strict.
    with pytest.raises(DensityError):
        layout(build, speed)
    display = page.hud
    overlay = page.host.overlay
    display.select(build, page.host.pack)
    display.begin(555)
    assert len(display.targets) == len(cues)
    page.timeline.load(build, page.host.pack, settings, practice=True)
    page.timeline.set_zoom(1, force_fit=True)
    assert len(page.timeline.plan) == len(cues)
    for seconds, rows in [(5, 3), (100, 6), (220, 3)]:
        display.update(Sample(round(seconds * LOOPS), 45, 0, 21, 31, 18, ()), seconds)
        assert display.paint(seconds)
        assert overlay.rows == rows
        assert overlay.speed == settings.speed == speed
        strip, readout = hud.regions(area, settings, overlay.track_height)
        usual, old_readout = hud.regions(area, settings)
        assert abs(strip.bottom() - usual.bottom()) <= 1
        assert readout.bottom() == old_readout.bottom()
        assert strip.width() == usual.width() and area.contains(strip)
        if seconds != 100:
            assert strip == usual
            continue
        assert strip.top() < usual.top()
        sprites = list(overlay.sprites(overlay.next_cue()))
        assert len(sprites) == len(cues)
        for i, (cue, rect, _) in enumerate(sprites):
            assert rect.left() == pytest.approx(204 + (cue.at - seconds) * speed)
            assert 0 <= rect.top() and rect.bottom() <= overlay.track_height
            assert not any(rect.intersects(other) for _, other, _ in sprites[:i])
    display.reset()
    overlay.load(page.build, page.host.pack, settings)
    assert overlay.track_height == 150


def test_practice_next_ready_now_and_running_late_above_the_same_building(page):
    overlay = page.host.overlay
    page.hud.begin(555)
    depot, target = page.hud.targets["Supply Depot", 1]
    states = overlay.highlights
    for delta, minerals, expected in [
        (-5, 100, ""),
        (-68 / LOOPS, 99, ""),
        (-3, 70, "IN 3s · NEED 30 M"),
        (-44 / LOOPS, 100, "IN 2s"),
        (-1, 99, "IN 1s · NEED 1 M"),
        (0, 99, "NEED 1 M"),
        (0.5, 99, "NEED 1 M  +0.5s"),
        (0.5, 100, "NOW  +0.5s"),
        (4, 0, "+0.8s"),
    ]:
        loop = target + round(delta * LOOPS)
        start = Event(target + 18, "Supply Depot", 1, "started")
        sample = Sample(loop, minerals, 0, 14, 15, 13, (start,) if delta == 4 else ())
        page.hud.update(sample, 10 + delta)
        overlay.seek(depot.at + delta)
        focus = overlay.next_cue()
        sprites = list(overlay.sprites(focus))
        icon = next(rect for cue, rect, _ in sprites if cue is depot)
        badges = list(cue_badges(sprites, states, focus, overlay.t, 408, 75, lambda s: len(s) * 7))
        if expected:
            ((badge, text, _),) = badges
            assert text == expected
            assert badge.center().x() == pytest.approx(icon.center().x())
            assert badge.center().y() < icon.center().y()
        else:
            assert not badges
    page.hud.reset()
    assert overlay.highlights.affordable is None


def test_practice_only_highlights_the_next_building_at_its_own_price(page):
    display = page.hud
    display.begin(555)
    overlay = page.host.overlay
    states = overlay.highlights
    depot, barracks, gas = display.build.visible[:3]
    loop = round((barracks.at - 1) * LOOPS)
    events = (Event(390, "Supply Depot", 1, "started"),)
    for minerals, expected in [(149, "next"), (150, "ready"), (75, "next")]:
        display.update(Sample(loop, minerals, 0, 16, 23, 15, events), 1)
        overlay.seek(loop / LOOPS)
        assert overlay.next_cue() is barracks
        assert states.state(depot, overlay.t, barracks) == "done"
        assert states.state(barracks, overlay.t, barracks) == expected
        assert states.state(gas, overlay.t, barracks) == "later"
    display.begin(556)
    assert not overlay.highlights.affordable and not overlay.highlights.observed
    display.reset()


def test_recorded_practice_uses_match_prices_and_never_guesses_ready(page):
    display = page.hud
    step = RecordedStart(45, "Hatchery", 16)
    display.select(SessionBuild("Opening", "Z", "Zerg", "ZvT", "", 300, (step,)))
    display.begin(555)
    cue, target = display.targets["Hatchery", 2]
    states = page.host.overlay.highlights
    prices = (("Hatchery", 275),)
    for catalogue, minerals, expected in [
        ((), 1000, "next"),
        (prices, 274, "next"),
        (prices, 275, "ready"),
        (prices, 225, "next"),
    ]:
        sample = Sample(
            target - 40,
            minerals,
            0,
            16,
            22,
            16,
            (),
            tracked=frozenset({"Hatchery"}),
            mineral_costs=catalogue,
        )
        display.update(sample, 10)
        assert states.state(cue, sample.seconds, cue) == expected
    display.update(Sample(target, 0, 0, 16, 22, 16, (), tracked=frozenset()), 12)
    assert states.state(cue, cue.at, None) == "done"
    display.reset()


def test_failed_launch_leaves_screen_usable(page, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    page.failure("Already running")
    page.finished()
    assert page.message.text() == "Already running" and page.start_button.isEnabled()
    assert page.host.maps_tab.isEnabled() and page.race.isEnabled()


@pytest.fixture
def controls(tmp_path, monkeypatch):
    profile = tmp_path / "Accounts" / "42" / "Hotkeys" / "Test.SC2Hotkeys"
    profile.parent.mkdir(parents=True)
    profile.write_bytes(
        b"[Commands]\nTerranBuild/SCV=W\nBarracks/SCV=A\nSupplyDepot/SCV=E\nRefinery/SCV=W\n"
    )
    (tmp_path / "Variables.txt").write_text("hotkeyprofile=Test\n")
    monkeypatch.setattr(client, "documents", lambda: tmp_path)
    return profile


def test_active_profile_is_default_and_only_present_during_load(
    controls, page, tmp_path, monkeypatch
):
    assert MatchSpec().use_hotkeys
    assert page.keys.isChecked() and page.keys.isEnabled()
    assert page.key_note.text() == "SC2 profile · Test"
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    assert not page.keys.isEnabled()
    assert page.worker.spec.use_hotkeys
    before = client.configuration()
    instance = LocalGame(None, None, page.worker.spec)
    instance.status = sc.launched

    def check_request(name, **kwargs):
        assert name in {"create_game", "join_game", "restart_game"}
        assert (tmp_path / "Hotkeys" / controls.name).read_bytes() == controls.read_bytes()
        return SimpleNamespace(player_id=1)

    instance.request = check_request
    instance.verify = Mock()
    instance.create(b"known")
    assert not (tmp_path / "Hotkeys").exists()
    assert instance.expected_keys == {"SupplyDepot": "WE", "Barracks": "WA", "Refinery": "WW"}
    page.checked_keys(screen.Worker.key_labels(instance))
    assert "Depot WE" in page.key_note.text() and "Gas WW" in page.key_note.text()
    instance.restart()
    assert not (tmp_path / "Hotkeys").exists()
    assert instance.verify.call_count == 2
    assert client.configuration() == before
    page.stop()
    page.finished()
    assert page.keys.isChecked() and page.keys.isEnabled()
    assert page.key_note.text() == "SC2 profile · Test"


def test_hotkey_opt_out_survives_tab_changes_and_play_again(controls, page, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.keys.click()
    page.host.library_tab.click()
    page.host.play_tab.click()
    assert not page.keys.isChecked() and page.key_note.text() == "Offline controls"
    page.launch()
    assert not page.worker.spec.use_hotkeys
    page.stop()
    page.finished()
    assert page.keys.isEnabled() and not page.keys.isChecked()
    page.keys.click()
    page.refresh_keys()
    assert page.keys.isChecked()


def test_offline_controls_when_unavailable_then_use_new_profile(page, tmp_path, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    assert not page.keys.isEnabled() and not page.keys.isChecked()
    page.launch()
    assert not page.worker.spec.use_hotkeys
    page.stop()
    page.finished()
    path = tmp_path / "Accounts" / "42" / "Hotkeys" / "New.SC2Hotkeys"
    path.parent.mkdir(parents=True)
    path.write_text("[Commands]")
    (tmp_path / "Variables.txt").write_text("hotkeyprofile=New\n")
    page.launch()
    assert page.worker.spec.use_hotkeys and page.key_note.text() == "SC2 profile · New"
    page.stop()
    page.finished()


def test_ambiguous_profile_never_picks_an_arbitrary_account(controls, page, tmp_path):
    other = tmp_path / "Accounts" / "43" / "Hotkeys" / controls.name
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other")
    page.refresh_keys()
    assert not page.keys.isEnabled() and not page.keys.isChecked()
    assert "unique" in page.key_note.toolTip()
    assert not (tmp_path / "Hotkeys").exists()


def test_launch_uses_the_current_profile_if_it_changed_with_play_open(
    controls, page, tmp_path, monkeypatch
):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    controls.with_name("Alternate.SC2Hotkeys").write_bytes(controls.read_bytes())
    (tmp_path / "Variables.txt").write_text("hotkeyprofile=Alternate\n")
    page.launch()
    assert page.worker.spec.use_hotkeys and page.key_note.text() == "SC2 profile · Alternate"
    page.stop()
    page.finished()


def test_remove_temporary_copy_on_connection_error_and_keep_external_changes(tmp_path, controls):
    with pytest.raises(OSError), profiles.temporary(tmp_path):
        raise OSError()
    assert not (tmp_path / "Hotkeys").exists()
    path = tmp_path / "Hotkeys" / controls.name
    with pytest.raises(RuntimeError, match="changed"), profiles.temporary(tmp_path):
        path.write_bytes(b"new")
    with pytest.raises(RuntimeError, match="existing"), profiles.temporary(tmp_path):
        pytest.fail()
    assert path.read_bytes() == b"new"


@pytest.mark.parametrize(
    "name", ["..", "../escape", "a/b", "C:\\a", "*", "CON", "com2", "A?", "a|b", "_", ""]
)
def test_document_control_path_is_a_single_safe_component(name, tmp_path, controls):
    (tmp_path / "Variables.txt").write_text("hotkeyprofile=" + name)
    with pytest.raises(RuntimeError), profiles.temporary(tmp_path):
        pytest.fail()
    assert not (tmp_path / "Hotkeys").exists()


def test_ambiguous_account_and_duplicate_ability_labels(tmp_path, controls):
    other = tmp_path / "Accounts" / "43" / "Hotkeys" / controls.name
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other")
    with pytest.raises(RuntimeError, match="unique"):
        profiles.available(tmp_path)
    instance = LocalGame(None, None, MatchSpec(use_hotkeys=True))
    instance.expected_keys = profiles.controls(controls.read_bytes())
    stats = sc.ResponseData(
        abilities=[{"button_name": k, "hotkey": v} for k, v in instance.expected_keys.items()]
    )
    stats.abilities.add(button_name="Refinery", hotkey="")
    instance.request = Mock(return_value=stats)
    instance.check_keys()
    stats.abilities[0].hotkey = "BS"
    with pytest.raises(RuntimeError, match="did not load"):
        instance.check_keys()


def test_returns_to_existing_game_without_sending_input(page, monkeypatch, tracker):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    bring = Mock(return_value=False)
    monkeypatch.setattr(screen, "show_game", bring)
    page.launch()
    page.accept(1, 111, now(), tracker.read(frame(10)))
    assert page.return_button.isVisible()
    bring.reset_mock()
    page.return_button.click()
    bring.assert_called_once_with(111)
    assert "Alt+Tab" in page.message.text()
    page.stop()
    assert not page.return_button.isVisible()
    page.finished()


@pytest.mark.parametrize("scale", [0.5, 1, 1.5, 2])
@pytest.mark.parametrize(
    "geometry",
    [
        (0, 0, 1920, 1080),
        (-2560, 0, 2560, 1440),
        (0, 0, 3840, 2160),
        (300, 70, 1130, 630),
        (0, 0, 3440, 1440),
    ],
)
def test_default_strip_avoids_command_menu_and_keeps_two_regions_inside(geometry, scale):
    from companion.model import Settings

    area = QRect(*geometry)
    options = Settings(scale=scale)
    a, b = hud.regions(area, options)
    assert area.contains(a) and area.contains(b)
    assert a.bottom() < b.top() and b.bottom() < area.y() + area.height() * 0.725
    assert options.bottom == 270


def test_no_stale_results_on_opponent_change(page, tracker, monkeypatch):
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    page.launch()
    page.accept(1, 111, now(), tracker.read(frame(396, building(1))))
    page.stop()
    page.finished()
    assert page.recorded["Supply Depot"].text() == "0:17.7"
    assert page.differences["Supply Depot"].text() == "+0.6s"
    page.race.setCurrentText("Protoss")
    assert page.recorded["Supply Depot"].text() == "—"
    assert page.differences["Supply Depot"].text() == "—"
    assert not page.attempt and page.start_button.text() == "Start practice"
    assert page.status.text().startswith("Ready")
    assert "Protoss" in page.you.summary.text()


@pytest.mark.parametrize("frozen", [False, True], ids=["reloaded-pythonw", "packaged"])
@pytest.mark.parametrize("fails", [False, True])
def test_game_uses_standard_windows_loader_and_restores_own_path(
    tmp_path, monkeypatch, fails, frozen
):
    private = tmp_path / "_internal"
    keep = tmp_path / "_internal-old"
    monkeypatch.setattr(client.sys, "frozen", frozen, raising=False)
    if frozen:
        monkeypatch.setattr(client.sys, "_MEIPASS", str(private), raising=False)
    else:
        monkeypatch.delattr(client.sys, "_MEIPASS", raising=False)
    monkeypatch.setenv(
        "PATH", os.pathsep.join(map(str, [keep, private, private / "Qt", "C:\\Windows"]))
    )
    monkeypatch.setenv("QT_PLUGIN_PATH", str(private / "plugins"))
    monkeypatch.setenv("PYTHONPATH", str(private))
    kernel = Mock()

    def path(length, output):
        output.value = str(private)
        return len(output.value)

    kernel.GetDllDirectoryW.side_effect = path
    monkeypatch.setattr(client.ctypes, "WinDLL", lambda *a, **kw: kernel)

    def start(args, *, cwd, env):
        kernel.SetDllDirectoryW.assert_called_once_with(None)
        assert env["PATH"] == os.pathsep.join([str(keep), "C:\\Windows"])
        assert env["QT_PLUGIN_PATH"] == env["PYTHONPATH"] == ""
        assert cwd == tmp_path and args == ["sc2-test"]
        if fails:
            raise OSError("Startup failed")
        return "ok"

    monkeypatch.setattr(client.subprocess, "Popen", start)
    if fails:
        with pytest.raises(OSError):
            client.launch(["sc2-test"], tmp_path)
    else:
        assert client.launch(["sc2-test"], tmp_path) == "ok"
    assert kernel.SetDllDirectoryW.call_args_list == [call(None), call(str(private))]
    assert os.environ["QT_PLUGIN_PATH"] == str(private / "plugins")


def test_custom_install_root_priority_and_validation(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    sc2 = tmp_path / "Games" / "StarCraft II"
    (sc2 / "Support64").mkdir(parents=True)
    exe = sc2 / "Versions" / f"Base{client.SUPPORTED_BUILD}" / "SC2_x64.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"exe")

    assert client.custom_install_root(profile) is None
    with pytest.raises(FileNotFoundError):
        client.validate_install_root(tmp_path / "missing")

    wrong = tmp_path / "WrongBuild"
    (wrong / "Support64").mkdir(parents=True)
    old = wrong / "Versions" / "Base90000" / "SC2_x64.exe"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    with pytest.raises(RuntimeError):
        client.validate_install_root(wrong)

    assert client.validate_install_root(sc2) == sc2
    client.set_custom_install_root(sc2, profile)
    assert client.custom_install_root(profile) == sc2
    monkeypatch.setenv("SC2_COMPANION_HOME", str(profile))
    monkeypatch.setattr(client, "documents", lambda: tmp_path / "no-docs")
    assert client.install_roots()[0] == sc2
    assert client.locate() == exe

    client.set_custom_install_root(None, profile)
    assert client.custom_install_root(profile) is None
