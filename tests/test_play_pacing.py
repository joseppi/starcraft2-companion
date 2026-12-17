"""Paced Play with fake local SC2 transports. No game, API server or personal settings."""

from contextlib import nullcontext
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from companion.planning.spec import LOOPS
from companion.play import runner, simulation
from companion.play.client import LocalGame, MatchSpec, common, sc
from companion.play.simulation import Simulation


@pytest.fixture
def clock(monkeypatch):
    state = SimpleNamespace(t=0.0)

    def advance(seconds):
        assert seconds >= 0
        state.t += seconds

    monkeypatch.setattr(simulation, "now", lambda: state.t)
    monkeypatch.setattr(simulation, "sleep", advance)
    return state


def test_pacing_needs_explicit_bool_and_verified_local_session():
    with pytest.raises(ValueError):
        MatchSpec(paced=1)
    for paced in (False, True):
        spec = MatchSpec(use_hotkeys=False, paced=paced)
        game = LocalGame(None, None, spec)
        game.status = sc.in_game
        game.player = 1
        game._exchange = Mock()
        game._advance_observe = Mock()
        with pytest.raises(ValueError):
            game.request("step", count=1)
        with pytest.raises(RuntimeError):
            game.advance_one()
        game._exchange.assert_not_called()
        game.request = Mock(return_value=SimpleNamespace(player_id=1))
        game.join(b"map")
        first, second = game.request.call_args_list
        assert first.kwargs["realtime"] is not paced and not first.kwargs["disable_fog"]
        assert not second.kwargs["options"]["raw_affects_selection"]
        game.request.return_value = sc.ResponseGameInfo(
            map_name=spec.arena,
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
        game.verify()
        if paced:
            game.advance_one()
            game._advance_observe.assert_called_once_with()
        else:
            with pytest.raises(RuntimeError):
                game.advance_one()
        game.status = sc.ended
        with pytest.raises(RuntimeError):
            game.advance_one()


@pytest.mark.parametrize("rate", [1.0, 0.75, 0.5])
def test_one_loop_deadlines_rebase_after_a_stall_pause_and_restart(rate, clock):
    pace = Simulation(True, rate)
    stop, retry = Event(), Event()
    interval = 1 / (LOOPS * rate)
    for _ in range(224):
        assert pace.wait(stop, retry)
        clock.t += 0.002
    assert clock.t == pytest.approx(10 / rate + 0.002)
    clock.t += 0.5
    assert pace.wait(stop, retry)
    after = clock.t
    assert pace.wait(stop, retry)
    assert clock.t - after == pytest.approx(interval)
    assert pace.pause() and pace.paused
    clock.t += 30
    assert not pace.wait(stop, retry)
    assert pace.resume() and not pace.paused
    after = clock.t
    assert pace.wait(stop, retry)
    assert clock.t - after == pytest.approx(interval)
    pace.pause()
    pace.reset()
    assert not pace.paused and pace.rate == rate
    for request in (stop, retry):
        request.set()
        assert not pace.wait(stop, retry)
        request.clear()


def test_pause_resume_and_exit_during_a_wait_invalidate_the_pending_step(clock, monkeypatch):
    sim = Simulation(True)
    stop, retry = Event(), Event()

    def hold(seconds):
        sim.pause()
        sim.resume()

    for change in (hold, lambda _: stop.set(), lambda _: retry.set()):
        monkeypatch.setattr(simulation, "sleep", change)
        assert not sim.wait(stop, retry)
        stop.clear()
        retry.clear()
    disabled = Simulation(False)
    assert not disabled.pause() and not disabled.paused
    for rate in (True, 0, float("nan"), 1.1, 50):
        with pytest.raises(ValueError):
            sim.rate = rate


def observation(loop, ended=False):
    data = sc.ResponseObservation(
        observation={"game_loop": loop, "player_common": {"player_id": 1}, "raw_data": {}}
    )
    if ended:
        data.player_result.add(player_id=1, result=sc.Victory)
    return data


def test_held_worker_observes_and_restarts_without_replaying_steps(clock, tmp_path, monkeypatch):
    game = Mock(player=1, expected_keys={}, status=sc.in_game)
    game.child.pid = 5
    game.observe.side_effect = [
        observation(0),
        observation(1),
        observation(1),
        observation(1),
        observation(0),
        observation(1, ended=True),
    ]
    monkeypatch.setattr(runner, "session", lambda *args: nullcontext(game))
    monkeypatch.setattr(runner, "configuration", dict)
    monkeypatch.setattr(runner, "unit_names", lambda *args, **kwargs: {})
    worker = runner.Worker(MatchSpec(paced=True), tmp_path)
    seen, errors = [], []

    def frame(attempt, pid, when, sample):
        seen.append((attempt, sample.loop, worker.simulation.paused))
        if len(seen) == 2:
            worker.simulation.pause()
        if len(seen) == 4:
            worker.retry_requested.set()

    worker.frame.connect(frame)
    worker.failed.connect(errors.append)
    worker.run()
    assert seen == [
        (1, 0, False),
        (1, 1, False),
        (1, 1, True),
        (1, 1, True),
        (2, 0, False),
        (2, 1, False),
    ]
    assert not errors
    assert game.advance_one.call_args_list == [call(), call()]
    assert game.restart.call_count == 1


@pytest.mark.parametrize("fault", [None, "first", "second", "rejection", "stop"])
def test_human_queues_exactly_one_step_and_one_empty_observation(fault):
    pending = []
    child, socket = Mock(), Mock()
    child.poll.return_value = None
    stop = Event()
    game = LocalGame(child, socket, MatchSpec(paced=True, use_hotkeys=False), stop.is_set)
    game.player, game.status, game._paced = 1, sc.in_game, True

    def send(data):
        pending.append(sc.Request.FromString(data))

    def receive(timeout):
        assert len(pending) == 2  # Both are on the wire before the first read.
        assert pending[0] == sc.Request(id=1, step={"count": 1})
        assert pending[1] == sc.Request(id=2, observation={})
        if socket.recv.call_count == 1:
            if fault == "stop":
                stop.set()
            return sc.Response(
                id=2 if fault == "first" else 1, status=sc.in_game, step={}
            ).SerializeToString()
        result = sc.Response(
            id=1 if fault == "second" else 2, status=sc.in_game, observation=observation(3)
        )
        if fault == "rejection":
            result.error.append("denied")
        return result.SerializeToString()

    socket.send.side_effect = send
    socket.recv.side_effect = receive
    if fault:
        with pytest.raises(InterruptedError if fault == "stop" else RuntimeError):
            game.advance_one()
        assert game._frame is None
        return
    game.advance_one()
    with pytest.raises(RuntimeError):
        game.advance_one()
    assert game.observe() == observation(3)
    assert socket.send.call_count == socket.recv.call_count == 2
    game.request = Mock(return_value=observation(3))
    assert game.observe() == observation(3)
    game.request.assert_called_once_with("observation")
    game._frame = observation(9)
    game.verify = Mock()
    game.restart()
    assert game._frame is None and not game._paced
