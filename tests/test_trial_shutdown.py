"""Exercise the stepped relay with private in-memory pipes only."""

import io
import json
import os
import subprocess
from contextlib import nullcontext
from threading import Barrier, Event
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from companion.play import bot_pipe
from companion.play.client import sc
from tools.replay_bots import player, trial
from tools.replay_bots.field_wave import FieldWave


def relay(tmp_path, name="step", *, limit=False, peer=False, result=None):
    proc = Record(stdin=io.BytesIO(), stdout=io.BytesIO())
    request = sc.Request()
    getattr(request, name).SetInParent()
    if name == "step":
        request.step.count = 4
    bot_pipe.write(proc.stdout, request.SerializeToString())
    proc.stdout.seek(0)
    game = Record(player=2, status=sc.in_game)

    def exchange(operation, body):
        game.status = sc.ended
        reply = sc.Response(status=sc.ended)
        getattr(reply, operation).SetInParent()
        if operation == "observation":
            reply.observation.player_result.add(player_id=1, result=sc.Victory)
            own = reply.observation.player_result.add(player_id=2)
            if result is not None:
                own.result = result
        return reply

    game._exchange = Mock(side_effect=exchange)
    barrier = Barrier(1, action=lambda: trial.synchronize([side]))
    side = trial.Side(game, proc, 4, 120, tmp_path, barrier, Event())
    side.loop = 120 if limit else 116
    if peer:
        side.ended.set()
        barrier.abort()
    return side, request


@pytest.mark.parametrize(
    ("name", "limit", "peer", "own", "reason", "expected"),
    [
        ("step", True, False, None, "limit", None),
        ("step", False, True, None, "peer-ended", None),
        ("step", True, True, None, "peer-ended", None),
        ("step", False, False, None, "ended", None),
        ("observation", False, False, None, "ended", None),
        ("observation", False, False, sc.Defeat, "ended", "Defeat"),
        ("observation", False, False, sc.Undecided, "ended", None),
        ("observation", False, False, sc.Tie, "ended", "Tie"),
    ],
)
def test_pending_request_gets_one_stop(tmp_path, name, limit, peer, own, reason, expected):
    side, request = relay(tmp_path, name, limit=limit, peer=peer, result=own)
    side.run()
    assert side.game._exchange.call_count == int(not limit and not peer)
    source = side.process.stdin
    source.seek(0)
    assert sc.ResponseJoinGame.FromString(bot_pipe.read(source)).player_id == 2
    assert b"QueenBot/stop/" in source.getvalue()
    with pytest.raises(player.TrialStop) as caught:
        player.pipe_exchange(io.BytesIO(), source, request, True)
    assert not isinstance(caught.value, Exception)
    assert source.read() == b""
    assert (caught.value.reason, caught.value.result) == (reason, expected)
    evidence = Record(emit=Mock(), log=Mock())
    bot = Record(state=Record(game_loop=side.loop), motion=None, evidence=evidence)
    player.finish_trial(bot, caught.value.reason, caught.value.result)
    evidence.emit.assert_called_once_with(side.loop, "ended", reason=reason, result=expected)


@pytest.mark.parametrize("contact", [None, 80])
def test_finalization_once_on_last_processed_state(contact):
    emit = Mock()
    wave = FieldWave(None, emit)
    wave.launch(60, [Record(tag=1, type_id=Record(name="MARINE"), weapon_cooldown=0)])
    wave.contact = contact
    evidence = Record(emit=Mock(), log=Mock())
    bot = Record(state=Record(game_loop=92), motion=Record(wave=wave), evidence=evidence)
    player.finish_trial(bot, "limit", None)
    player.finish_trial(bot, "ended", "Victory")
    emit.assert_called_once()
    assert emit.call_args.args == ("field_result",)
    assert emit.call_args.kwargs["contact"] == contact
    assert emit.call_args.kwargs["end"] == 92
    evidence.emit.assert_called_once_with(92, "ended", reason="limit", result=None)
    evidence.log.flush.assert_called_once()


def test_inactive_wave_and_unknown_initial_state():
    emit = Mock()
    bot = Record(motion=Record(wave=FieldWave(None, emit)), evidence=Record(emit=emit, log=Mock()))
    player.finish_trial(bot, "peer-ended", None)
    emit.assert_called_once_with(None, "ended", reason="peer-ended", result=None)


def test_broken_barrier_close_to_limit_is_not_completion(tmp_path):
    side, _ = relay(tmp_path)
    side.barrier.abort()
    with pytest.raises(RuntimeError, match="stopped stepping"):
        side.run()
    side.game._exchange.assert_not_called()


def test_eof_and_invalid_protocol_are_not_results():
    request = sc.Request(step=sc.RequestStep(count=4))
    for payload in (b"", b"\x00\x00\x00\x01\xff", b"\x00\x00\x00\x05x"):
        with pytest.raises(player.TrialPipeError) as caught:
            player.pipe_exchange(io.BytesIO(), io.BytesIO(payload), request, True)
        assert not isinstance(caught.value, Exception)
    with pytest.raises(EOFError):
        player.pipe_exchange(io.BytesIO(), io.BytesIO(), request, False)


@pytest.mark.parametrize("stepped", [True, False])
def test_normal_reply_unchanged(stepped):
    source = io.BytesIO()
    request = sc.Request(step=sc.RequestStep(count=4))
    reply = sc.Response(status=sc.in_game, step=sc.ResponseStep())
    bot_pipe.write(source, reply.SerializeToString())
    source.seek(0)
    assert player.pipe_exchange(io.BytesIO(), source, request, stepped) == reply


def test_rejected_terminal_exchange_is_still_an_error(tmp_path):
    side, _ = relay(tmp_path)
    side.game.child = Mock()
    side.game.child.poll.return_value = None
    side.game._exchange.side_effect = ConnectionError("disconnected")
    with pytest.raises(ConnectionError):
        side.run()
    assert b"QueenBot/stop/" not in side.process.stdin.getvalue()


def test_barrier_abort_after_limit_release(tmp_path):
    side, _ = relay(tmp_path, limit=True)
    trial.synchronize([side])
    side.barrier.abort()
    side.run()
    assert b"QueenBot/stop/" in side.process.stdin.getvalue()
    side.game._exchange.assert_not_called()


@pytest.fixture
def simulated_trial(tmp_path, monkeypatch):
    (tmp_path / "plans").mkdir()
    (tmp_path / "maps").mkdir()
    arena = "a" * 64
    (tmp_path / "maps" / (arena + ".s2ma")).write_bytes(b"test")
    for slot in (1, 2):
        plan = {"map_sha256": arena, "race": "Terran", "against": "Terran"}
        (tmp_path / "plans" / f"test-{slot}.json").write_text(json.dumps(plan))
    folder = tmp_path / "games/test/run"

    def wait(timeout):
        assert 0 <= timeout <= 2
        assert (folder / "trial.SC2Replay").read_bytes() == b"MPQ1"
        assert (folder / "peer.SC2Replay").read_bytes() == b"MPQ2"
        raise subprocess.TimeoutExpired("worker", timeout)

    proc = Mock()
    proc.wait.side_effect = wait
    games = []
    for i in (1, 2):
        game = Mock(player=i, status=sc.ended)
        game._exchange.return_value.save_replay.data = b"MPQ" + str(i).encode()
        game.child.poll.return_value = 0
        games.append(nullcontext(game))
    for module, names in (
        (
            trial.client,
            "locate verify_binary ensure_idle configuration shared_settings open_client",
        ),
        (trial.match, "check ReplayMatch worker join verify"),
        (trial.controller, "runtime_files manifest fingerprint snapshot"),
        (trial.queenbot, "local_ports"),
        (trial.ownership, "claim"),
        (trial, "checkpoint_worker settle stable_join trial_end score_attempt"),
    ):
        for name in names.split():
            monkeypatch.setattr(module, name, Mock(return_value=None))
    trial.client.shared_settings.return_value = nullcontext()
    trial.ownership.claim.return_value = nullcontext()
    trial.client.open_client.side_effect = games
    trial.match.ReplayMatch.return_value = Record(arena="Test")
    trial.match.worker.side_effect = lambda *a, **kw: nullcontext(proc)
    trial.queenbot.local_ports.return_value = [1, 2]
    trial.stable_join.return_value = True
    return folder, proc


@pytest.mark.parametrize("fixed,expected", [(True, [44, 44]), (False, [44, 45])])
def test_controlled_seed_survives_a_rejected_join(
    tmp_path, monkeypatch, simulated_trial, fixed, expected
):
    folder, _ = simulated_trial
    monkeypatch.setattr(trial.Side, "serve", lambda self: None)
    games = list(trial.client.open_client.side_effect)
    trial.client.open_client.side_effect = games * 2
    host = games[0].enter_result
    trial.settle.side_effect = [[[0, 0], [5, 6]], [[0, 0], [5, 5], [9, 9]]]
    trial.stable_join.side_effect = [False, True]
    trial.play(tmp_path, "test", "run", passive=2, seed=44, fixed_seed=fixed)
    result = json.loads((folder / "result.json").read_bytes())
    assert result["discarded_joins"] == [[[0, 0], [5, 6]]]
    assert result["seed"] == expected[-1]
    assert result.get("fixed_seed", False) is fixed
    assert [call.kwargs["random_seed"] for call in host.request.call_args_list] == expected


def test_a_fixed_seed_requires_a_number(tmp_path, simulated_trial):
    with pytest.raises(ValueError, match="parameters"):
        trial.play(tmp_path, "test", "run", passive=2, fixed_seed=True)
    trial.client.open_client.assert_not_called()


def test_save_before_bounded_worker_drain(tmp_path, monkeypatch, simulated_trial):
    folder, proc = simulated_trial
    monkeypatch.setattr(trial.Side, "serve", lambda self: None)
    trial.play(tmp_path, "test", "run", passive=2)
    proc.wait.assert_called_once()
    result = json.loads((folder / "result.json").read_bytes())
    assert result["worker_shutdown"] == ["timeout", None]
    assert result["stage"] == "Complete"
    trial.score_attempt.assert_called_once()


@pytest.mark.parametrize("reason", ["limit", "ended", "peer-ended"])
def test_failed_stop_flush_preserves_both_saves(tmp_path, monkeypatch, simulated_trial, reason):
    folder, proc = simulated_trial
    reader, writer = os.pipe()
    proc.stdin = os.fdopen(writer, "wb")
    proc.stdout = io.BytesIO()
    bot_pipe.write(proc.stdout, sc.Request(step=sc.RequestStep(count=4)).SerializeToString())
    proc.stdout.seek(0)
    proc.wait.side_effect = None
    proc.wait.return_value = 0
    serve = trial.Side.serve

    def simulate(side):
        if not side.process:
            return
        # Consume the join, then close just as the last request reaches the relay.
        read = proc.stdout.read

        def read_request(size):
            if proc.stdout.tell() == 0:
                with os.fdopen(reader, "rb") as source:
                    assert sc.ResponseJoinGame.FromString(bot_pipe.read(source)).player_id == 1
            return read(size)

        proc.stdout.read = read_request
        side.loop = 120
        side.last = 120 if reason == "limit" else 124
        side.barrier = Barrier(1, action=lambda: trial.synchronize([side]))
        side.game.status = sc.in_game
        if reason == "peer-ended":
            side.ended.set()

        def exchange(name, body):
            if name == "step":
                side.game.status = sc.ended
                return sc.Response(status=sc.ended, step=sc.ResponseStep())
            assert name == "save_replay"
            return Record(save_replay=Record(data=b"MPQ1"))

        side.game._exchange.side_effect = exchange
        serve(side)

    monkeypatch.setattr(trial.Side, "serve", simulate)
    with pytest.raises(RuntimeError, match="trial stop"):
        trial.play(tmp_path, "test", "run", passive=2)
    assert (folder / "trial.SC2Replay").read_bytes() == b"MPQ1"
    assert (folder / "peer.SC2Replay").read_bytes() == b"MPQ2"
    assert proc.stdin.closed
    proc.stdin.close()  # Popen cleanup must not retry the buffered flush.
    proc.wait.assert_called_once()
    result = json.loads((folder / "result.json").read_bytes())
    assert result["worker_shutdown"] == ["exited", None]
    error = result["stop_errors"]["1"]
    assert error["reason"] == reason
    assert isinstance(error["errno"], int)
    failure = json.loads((folder / "1/participant-failure.json").read_bytes())
    assert failure["stop_error"] == result["stop_errors"]["1"]
    assert result["stage"] == "Worker stop failed"
    assert "trial_error" in result
    trial.score_attempt.assert_not_called()


def test_ordinary_write_error_still_aborts(tmp_path):
    side, _ = relay(tmp_path)
    side.process.stdin = Mock()
    side.process.stdin.flush.side_effect = OSError(22, "join failed")
    with pytest.raises(OSError):
        side.run()
    side.game._exchange.assert_not_called()
