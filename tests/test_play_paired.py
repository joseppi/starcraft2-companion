"""Paired, paced practice through the real relay and two in-memory SC2 sockets."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from io import BytesIO
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from companion.play import bot_pipe, client, ownership, queenbot, replay_match
from companion.play.client import RACES, sc
from companion.play.paired import PairedSteps


def test_paired_trial_excludes_other_worker_profiles(monkeypatch, tmp_path):
    monkeypatch.setattr(ownership, "NAME", rf"Local\SC2Companion.test-{uuid4().hex}")
    probe = """
import sys
from companion.play import ownership
ownership.NAME = sys.argv[1]
try:
    with ownership.claim():
        print("available")
except RuntimeError as error:
    if "already starting" not in str(error):
        raise
    print("busy")
"""

    def other_worker():
        return subprocess.check_output(
            [sys.executable, "-c", probe, ownership.NAME],
            env={**os.environ, "SC2_COMPANION_HOME": str(tmp_path / "other")},
            text=True,
            timeout=30,
        ).strip()

    with ownership.claim():
        assert other_worker() == "busy"
    assert other_worker() == "available"


def observation(player, loop):
    return sc.ResponseObservation(
        observation={"player_common": {"player_id": player}, "game_loop": loop, "raw_data": {}}
    )


class Socket:
    def __init__(self, player, together):
        self.player = player
        self.together = together
        self.loop = 0
        self.messages = []
        self.received = 0
        self.extra_at = None

    def send(self, data):
        self.messages.append(sc.Request.FromString(data))

    def recv(self, timeout):
        command = self.messages[self.received]
        self.received += 1
        name = command.WhichOneof("request")
        response = sc.Response(id=command.id, status=sc.in_game)
        getattr(response, name).SetInParent()
        if name == "join_game":
            response.join_game.player_id = self.player
        elif name == "game_info":
            response.game_info.map_name = "Test"
            for i, race in enumerate(("Terran", "Protoss"), 1):
                response.game_info.player_info.add(
                    player_id=i, type=sc.Participant, race_requested=RACES[race]
                )
        elif name == "step":
            assert command.step.count == 1
            if self.player == 1:
                assert self.messages[self.received].HasField("observation")
            else:
                assert self.received == len(self.messages)
            self.together.wait()
            self.loop += 1 + (self.loop == self.extra_at)
            if self.loop >= 4:
                response.step.simulation_loop = self.loop
        elif name == "observation":
            response.observation.CopyFrom(observation(self.player, self.loop))
        elif name == "action":
            assert self.player == 2
        else:
            assert name == "create_game" and self.player == 1
        if self.loop == 11:
            response.status = sc.ended
        return response.SerializeToString()


def worker_pipe(*requests):
    process = Mock(stdin=BytesIO(), stdout=BytesIO())
    process.poll.return_value = None
    for message in requests:
        bot_pipe.write(process.stdout, message.SerializeToString())
    process.stdout.seek(0)
    return process


@pytest.mark.parametrize(
    "scenario", ["stop", "end", "bonus", "offset", "drift", "late", "bot", "brain"]
)
def test_one_loop_per_side_and_close_mid_batch(monkeypatch, tmp_path, scenario):
    monkeypatch.setenv("SC2_COMPANION_HOME", str(tmp_path))
    clock = Mock(return_value=100)
    monkeypatch.setattr(replay_match, "monotonic", clock)
    monkeypatch.setattr(replay_match, "check", lambda *args: None)
    monkeypatch.setattr(replay_match.ownership, "claim", nullcontext)
    monkeypatch.setattr(client, "shared_settings", nullcontext)
    monkeypatch.setattr(client, "ensure_idle", lambda: None)
    monkeypatch.setattr(client, "locate", lambda: tmp_path / "offline")
    monkeypatch.setattr(client, "verify_binary", lambda exe: None)
    monkeypatch.setattr(queenbot, "local_ports", lambda: list(range(6)))
    monkeypatch.setattr(queenbot, "Minimized", Mock())
    finished = Event()
    write = bot_pipe.write

    def send(stream, message):
        write(stream, message)
        if stream is process.stdin and sc.Response.FromString(message).status == sc.ended:
            finished.set()

    match = replay_match.ReplayMatch(
        {"map_name": "Test", "race": "Protoss"},
        b"map",
        False,
        paced=True,
        opening_only=scenario == "end",
    )
    together = Barrier(2, timeout=2)
    human, bot = Socket(1, together), Socket(2, together)
    if scenario == "bonus":
        human.extra_at = bot.extra_at = 0
    elif scenario == "offset":
        bot.loop = 1
    elif scenario == "drift":
        bot.extra_at = 0
    elif scenario == "late":
        human.extra_at = bot.extra_at = 1
    process = worker_pipe(
        sc.Request(observation={}),
        sc.Request(action={"actions": [{"action_raw": {"unit_command": {"ability_id": 1}}}]}),
        sc.Request(step={"count": 4}),
        sc.Request(observation={}),
        sc.Request(step={"count": 4}),
    )
    header = BytesIO()
    bot_pipe.write(header, bot_pipe.READY)
    process.stdout = BytesIO(header.getvalue() + process.stdout.getvalue())

    monkeypatch.setattr(bot_pipe, "write", send)

    @contextmanager
    def launch(args, folder, **kwargs):
        config = json.loads((folder / "session.json").read_bytes())
        expected = {"step": 4, "stepped": False, "paced": True}
        if scenario == "end":
            expected["opening_only"] = True
        assert config == expected
        assert args[-1] == str(replay_match.SCRIPT.resolve())
        yield process

    @contextmanager
    def open_client(exe, folder, port, spec, done, **kwargs):
        socket = bot if kwargs.get("bot") else human
        child = socket.child = Mock(pid=socket.player)
        child.poll.return_value = None
        yield client.LocalGame(child, socket, spec, done)

    monkeypatch.setattr(client, "launch", launch)
    monkeypatch.setattr(client, "open_client", open_client)
    with replay_match.session(match, tmp_path, Mock(), lambda: False) as (player, monitor):
        with pytest.raises(ValueError):
            player.request("step", count=1)
        with pytest.raises(RuntimeError):
            player.advance_one()
        assert player._steps.ready.wait(2)
        clock.return_value += 300
        for _ in range(3):  # Paused polling cannot release the waiting bot.
            assert player.observe().observation.game_loop == 0
            monitor(0)
        assert not process.stdin.getvalue()
        if scenario in ("bot", "brain"):
            child = bot.child if scenario == "bot" else process
            child.poll.return_value = 1
            with pytest.raises(RuntimeError, match="opponent closed"):
                monitor(0)
            assert human.loop == bot.loop == 0
            return
        if scenario in ("offset", "drift", "late"):
            with pytest.raises(RuntimeError):
                for _ in range(2):
                    assert player._steps.ready.wait(2)
                    player.advance_one()
                    monitor(player.observe().observation.game_loop)
            assert not process.stdin.getvalue()
            return
        until = 5 if scenario == "stop" else 11
        for loop in range(2 if scenario == "bonus" else 1, until + 1):
            for _ in range(100):
                if player._steps.ready.wait(0.02):
                    break
                monitor(player.observe().observation.game_loop)
            assert player._steps.ready.is_set()
            player.advance_one()
            assert human.loop == bot.loop == loop
            assert player.observe().observation.game_loop == loop
            if loop <= 4:
                assert not process.stdin.getvalue()
            monitor(loop)
        if scenario == "stop":
            assert player._steps.ready.wait(2)  # Stop while the bot waits for tick two.
        else:
            assert player.status == sc.ended and finished.wait(2)
    process.terminate.assert_called_once()
    process.wait.assert_called_once()
    create, join = human.messages[:2]
    assert not create.create_game.realtime and not create.create_game.disable_fog
    assert not join.join_game.options.raw_affects_selection
    assert not any(m.HasField("action") for m in human.messages)
    assert sum(m.HasField("action") for m in bot.messages) == 1
    process.stdin.seek(0)
    assert sc.ResponseJoinGame.FromString(bot_pipe.read(process.stdin)).player_id == 2
    frames = []
    while process.stdin.tell() < len(process.stdin.getvalue()):
        reply = sc.Response.FromString(bot_pipe.read(process.stdin))
        if reply.HasField("observation"):
            assert reply.observation.observation.player_common.player_id == 2
        if reply.HasField("step"):
            frames.append(reply.step.simulation_loop)
    assert frames == ([] if scenario == "stop" else [8, 11])


@pytest.mark.parametrize(
    "request_fields",
    [
        {"debug": {}},
        {"step": {"count": 1}},
        {"step": {"count": 100}},
        {"observation": {"disable_fog": True}},
        {"action": {"actions": [{"action_chat": {"message": "no"}}]}},
    ],
)
def test_pacing_grants_no_other_commands(request_fields):
    steps = PairedSteps()
    steps.observed(2, observation(2, 0))
    bot = Mock(player=2, status=sc.in_game)
    with pytest.raises(ValueError):
        queenbot.relay(bot, worker_pipe(sc.Request(**request_fields)), pacing=steps)
    bot._exchange.assert_not_called()


def test_pacing_needs_explicit_bool_and_a_practice_worker(monkeypatch, tmp_path):
    monkeypatch.setattr(replay_match, "check", lambda *args: None)
    assert not replay_match.ReplayMatch({}, b"map").paced
    with pytest.raises(ValueError):
        replay_match.ReplayMatch({}, b"map", paced=1)
    for params in ({"stepped": True}, {"step": 1}, {"step": 4.0}):
        with (
            pytest.raises(ValueError),
            replay_match.worker(tmp_path, {}, None, None, paced=True, **params),
        ):
            pytest.fail("launched")


def test_opening_only_cannot_be_a_verification_worker(monkeypatch, tmp_path):
    monkeypatch.setattr(replay_match, "check", lambda *args: None)
    with pytest.raises(ValueError):
        replay_match.ReplayMatch({}, b"map", opening_only=1)
    with (
        pytest.raises(ValueError, match="Opening-only"),
        replay_match.worker(tmp_path, {}, None, None, opening_only=True, stepped=True),
    ):
        pytest.fail("launched")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("failure", ["clock", "stamp", "disconnect"])
def test_failed_peer_releases_waiter_without_advancing_a_second_tick(failure):
    steps = PairedSteps()
    reply = sc.Response(status=sc.in_game, step={"simulation_loop": 1})
    human = SimpleNamespace(_advance_observe=Mock(return_value=reply), cancelled=lambda: False)
    bot = SimpleNamespace(
        status=sc.in_game, _exchange=Mock(return_value=reply), cancelled=lambda: False
    )
    batch = sc.RequestStep(count=4)
    with pytest.raises(ValueError):
        steps.batch(bot, batch)
    with pytest.raises(RuntimeError):
        steps.observed(2, observation(1, 0))
    steps.observed(2, observation(2, int(failure == "clock")))
    if failure == "stamp":
        bot._exchange.return_value = sc.Response(status=sc.in_game, step={"simulation_loop": 3})
    if failure == "disconnect":
        bot._exchange.side_effect = RuntimeError("offline")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(steps.batch, bot, batch)
        try:
            assert steps.ready.wait(2)
            with pytest.raises(RuntimeError):
                steps.advance(human, 0)
            with pytest.raises(RuntimeError):
                future.result(timeout=2)
        finally:
            steps.close()
    assert bot._exchange.call_count == human._advance_observe.call_count == int(failure != "clock")


def test_no_bot_ready_never_advances_an_endpoint():
    game = Mock()
    steps = PairedSteps()
    with pytest.raises(TimeoutError):
        for _ in range(1600):
            assert not steps.advance(game, 0)
    game._advance_observe.assert_not_called()
