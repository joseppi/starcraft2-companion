"""No sockets or SC2 processes. Exercise the real protocol, relay and launch sequence."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from s2clientprotocol import data_pb2, raw_pb2

from companion.opponents.controller import PLAY_STEP
from companion.play import bot_pipe, client, field, queenbot, recording, replay_match, watch
from companion.play.client import RACES, sc


class WorkerOutput(BytesIO):
    """A waiting worker only closes its pipe during cleanup."""

    def __init__(self, paced):
        super().__init__()
        self.closed_by_parent = Event()
        for request in (
            sc.Request(game_info={}),
            sc.Request(data={"unit_type_id": True}),
            sc.Request(observation={}),
            sc.Request(action={"actions": [{"action_raw": {"unit_command": {"ability_id": 1}}}]}),
            *([sc.Request(step={"count": PLAY_STEP})] if paced else []),
            sc.Request(observation={}),
        ):
            bot_pipe.write(self, request.SerializeToString())
        self.seek(0)

    def read(self, size):
        if self.tell() == self.getbuffer().nbytes:
            assert self.closed_by_parent.wait(4)
        return super().read(size)


class Match:
    ids = (2, 1)  # Deliberately reverse the two controller assignments.
    raw = b"MPQ\x1a" + bytes(range(255))

    def __init__(self, path):
        self.path = path
        self.specs = [
            replay_match.ReplayMatch(
                {"race": race, "map_name": "Example LE", "player": f"Seat{i}"},
                b"map",
                continuation={"slot": i},
                opening_only=i == 2,
            )
            for i, race in enumerate(("Terran", "Zerg"), 1)
        ]
        self.clients = {}
        self.opened = []
        self.hidden = {}
        self.paced = []
        self.opening_only = []
        self.closed = []
        self.workers = []
        self.minimized = []
        self.feed = field.Feed()
        self.stages = []
        self.stop = Event()
        self.behavior = "normal"
        self.ports = []
        self.bot_finish = Barrier(2, timeout=3)
        self.stepping = Barrier(2, timeout=3)

    def reserve(self):
        clients = 2
        self.joining = Barrier(clients, timeout=3)
        self.ports = list(range(40100, 40100 + clients * 3))
        return self.ports

    @contextmanager
    def worker(
        self,
        folder,
        plan,
        pool,
        done,
        *,
        adaptation=None,
        continuation=None,
        paced=False,
        opening_only=False,
    ):
        folder.mkdir()
        self.paced.append(paced)
        self.opening_only.append(opening_only)
        process = SimpleNamespace(stdin=BytesIO(), stdout=WorkerOutput(paced))
        self.workers.append((folder, plan, process, adaptation, continuation))
        try:
            yield process
        finally:
            process.stdout.closed_by_parent.set()

    @contextmanager
    def open(self, exe, folder, port, spec, cancelled, *, bot=False):
        i = self.ports.index(port)
        assert spec is self.specs[i]
        assert not cancelled()
        if self.behavior == "no display":
            raise RuntimeError("Check that the display is active.")
        requests = []
        self.clients[i] = requests
        self.opened.append(i)
        self.hidden[i] = bot
        loop = 224 - 1 - PLAY_STEP if self.paced[i] else 224
        if self.behavior == "unstable" or self.behavior == "retry" and len(self.opened) <= 2:
            loop += i

        def reply(timeout):
            nonlocal loop
            request = requests[-1]
            kind = request.WhichOneof("request")
            status = sc.in_game
            response = {}
            if kind == "create_game":
                status = sc.init_game
            elif kind == "join_game":
                self.joining.wait()
                if self.behavior == "cancel":
                    self.stop.set()
                if self.behavior == "reject":
                    response = {"error": sc.ResponseJoinGame.FeatureUnsupported}
                else:
                    response = {"player_id": self.ids[i]}
            elif kind == "game_info":
                rows = [
                    {
                        "player_id": self.ids[j],
                        "type": sc.Participant,
                        "race_requested": RACES[side.plan["race"]],
                    }
                    for j, side in enumerate(self.specs)
                ]
                area = {"p0": {"x": 4, "y": 2}, "p1": {"x": 144, "y": 142}}
                if self.behavior == "bad map":
                    area = {}
                response = {
                    "map_name": "Example LE",
                    "player_info": rows,
                    "start_raw": {"playable_area": area},
                }
            elif kind == "data":
                if self.behavior not in ("missing", "no types"):
                    response = {"units": [{"unit_id": 1, "name": "Marine"}]}
            elif kind == "step":
                assert self.paced[i] and request.step.count in (1, PLAY_STEP)
                self.stepping.wait()
                loop += request.step.count
                response = {"simulation_loop": loop}
            elif kind == "observation":
                later = any(r.HasField("action") for r in requests)
                if later:
                    self.bot_finish.wait()
                    if self.behavior == "stop":
                        self.stop.set()
                terminal = later and self.behavior in ("normal", "tie", "retry", "no types")
                response = {
                    "observation": {
                        "game_loop": 0xFFFFFFFF
                        if terminal
                        else 448
                        if self.behavior == "missing"
                        else loop,
                        "player_common": {"player_id": self.ids[i], "minerals": 30 + i},
                        "raw_data": {
                            "units": [
                                {
                                    "tag": 22 + i,
                                    "unit_type": 1,
                                    "owner": self.ids[i],
                                    "display_type": 1,
                                    "alliance": 1,
                                    "build_progress": 1,
                                    "pos": {"x": 20.123 + i, "y": 45.678},
                                }
                            ]
                        },
                    }
                }
                if terminal:
                    status = sc.ended
                    response["player_result"] = [
                        {"player_id": pid, "result": sc.Tie if self.behavior == "tie" else result}
                        for pid, result in ((1, sc.Victory), (2, sc.Defeat))
                    ]
            elif kind == "save_replay":
                response = {"data": self.raw}
            else:
                assert kind == "action"
            return sc.Response(id=request.id, status=status, **{kind: response}).SerializeToString()

        wire = SimpleNamespace(
            send=lambda packet: requests.append(sc.Request.FromString(packet)), recv=reply
        )
        child = SimpleNamespace(pid=100 + i, poll=lambda: None)
        try:
            yield client.LocalGame(child, wire, spec, cancelled)
        finally:
            if self.behavior not in ("retry", "unstable"):
                assert all(p.stdout.closed_by_parent.is_set() for _, _, p, _, _ in self.workers)
            self.closed.append(i)

    def run(self, record_only=False):
        try:
            return watch.run(
                *self.specs,
                self.path,
                self.stages.append,
                self.stop.is_set,
                record_only=record_only,
                feed=None if record_only else self.feed,
            )
        finally:
            assert self.closed == self.opened[::-1]


@pytest.fixture
def match(monkeypatch, tmp_path):
    monkeypatch.setattr(replay_match, "check", Mock())
    folder = tmp_path / "match"
    folder.mkdir()
    rig = Match(folder)
    for name in ("locate", "ensure_idle", "verify_binary"):
        monkeypatch.setattr(client, name, Mock())
    monkeypatch.setattr(client, "configuration", Mock(return_value={}))
    monkeypatch.setattr(client, "shared_settings", nullcontext)
    monkeypatch.setattr(watch.ownership, "claim", nullcontext)
    monkeypatch.setattr(queenbot, "local_ports", rig.reserve)
    monkeypatch.setattr(replay_match, "worker", rig.worker)
    monkeypatch.setattr(client, "open_client", rig.open)

    def minimize(guard, stop):
        rig.minimized.append(guard.child.pid)
        assert stop.wait(5)

    monkeypatch.setattr(queenbot.Minimized, "watch", minimize)
    return rig


@pytest.mark.parametrize("record_only", [False, True])
@pytest.mark.parametrize("mirror", [False, True])
def test_watch_uses_the_left_window_or_two_minimized_stepped_workers(match, record_only, mirror):
    if mirror:
        match.specs[1].plan["race"] = "Terran"
    result = match.run(record_only)
    assert result.winner == 2 and result.seconds == 10 and not result.stopped
    assert result.replay.parent == match.path and result.replay.read_bytes() == match.raw
    assert result.positions == {
        "version": 1,
        "origin": sha256(match.raw).hexdigest(),
        "samples": [[2, 22, 224, 20.12, 45.68], [1, 23, 224, 21.12, 45.68]],
    }
    assert list(match.path.iterdir()) == [result.replay]
    assert client.configuration.call_count == 2
    assert match.paced == [record_only, record_only]
    assert match.opening_only == [False, True]
    assert match.hidden == {0: record_only, 1: True}
    assert sorted(match.minimized) == ([100, 101] if record_only else [101])
    if record_only:
        assert match.feed.snapshot() == (None, None)
        assert match.feed.pid is None
        assert "Watching match" not in match.stages
    else:
        assert match.opened == [1, 0] and match.feed.pid == 100
        first, second = match.feed.snapshot()
        assert (first.minerals, second.minerals) == (30, 31)
        assert [x.tag for x in first.units] == [22]
        assert [x.tag for x in second.units] == [23]
        assert match.feed.bounds == (4, 2, 144, 142)
    n = 2
    assert len(match.clients) == n
    host = match.clients[0]
    creation = host[0].create_game
    assert [p.type for p in creation.player_setup] == [sc.Participant] * 2
    assert not creation.local_map.HasField("map_data") and not creation.disable_fog
    replay_map = Path(creation.local_map.map_path)
    assert replay_map == match.path.parent / "maps" / f"{sha256(b'map').hexdigest()[:20]}.SC2Map"
    assert creation.local_map.map_path == str(replay_map)
    assert replay_map.read_bytes() == b"map"
    assert creation.realtime is not record_only
    assert host[-1].HasField("save_replay")
    assert len({folder for folder, *_ in match.workers}) == 2
    for i, requests in match.clients.items():
        join = next(q.join_game for q in requests if q.HasField("join_game"))
        assert join.server_ports.game_port == match.ports[n]
        assert [p.game_port for p in join.client_ports] == match.ports[n + 2 :: 2]
        assert [p.base_port for p in join.client_ports] == match.ports[n + 3 :: 2]
        assert not any(q.observation.disable_fog for q in requests)
        assert [q.step.count for q in requests if q.HasField("step")] == (
            [1, PLAY_STEP, PLAY_STEP] if record_only else []
        )
        assert not join.options.raw_affects_selection
        assert join.player_name == f"Bot {i + 1} Seat{i + 1}"
        assert join.WhichOneof("participation") == "race"
        assert join.race == RACES[match.specs[i].plan["race"]]
        assert not join.options.show_cloaked and not join.options.show_burrowed_shadows
        assert not join.options.feature_layer.allow_cheating_layers
        assert any(q.HasField("action") for q in requests)
        _, plan, process, _, continuation = match.workers[i]
        assert plan is match.specs[i].plan and continuation == {"slot": i + 1}
        process.stdin.seek(0)
        assert (
            sc.ResponseJoinGame.FromString(bot_pipe.read(process.stdin)).player_id == match.ids[i]
        )
        info = sc.Response.FromString(bot_pipe.read(process.stdin)).game_info
        assert [row.type for row in info.player_info] == [sc.Participant] * 2
        assert sc.Response.FromString(bot_pipe.read(process.stdin)).data.units
        own = sc.Response.FromString(bot_pipe.read(process.stdin)).observation
        assert own.observation.player_common.player_id == match.ids[i]


def test_tie_is_not_assigned_to_either_bot(match):
    match.behavior = "tie"
    assert match.run(True).winner is None


@pytest.mark.parametrize("live", [False, True])
def test_positions_keep_only_complete_visible_own_army_with_tracker_tags(tmp_path, live):
    game = Mock(player=2, status=sc.in_game)
    feed = field.Feed() if live else None
    side = watch._Participant(game, {}, tmp_path, feed)
    game._exchange.return_value = sc.Response(
        data={
            "units": [
                {"unit_id": 1, "name": "Marine"},
                {"unit_id": 2, "name": "SCV"},
                {"unit_id": 3, "name": "Bunker", "attributes": [data_pb2.Structure]},
            ]
        }
    )
    side._exchange("data", {})
    reply = sc.Response(observation=frame(2, 7))
    obs = reply.observation.observation
    marine = {
        "owner": 2,
        "alliance": raw_pb2.Self,
        "display_type": raw_pb2.Visible,
        "unit_type": 1,
        "build_progress": 1,
        "pos": {"x": 0, "y": 1024},
    }
    obs.raw_data.units.add(tag=(1 << 40) + 77, **marine)
    obs.raw_data.units.add(tag=77, **marine)
    obs.raw_data.units.add(tag=1 << 40, **marine)
    # A duplicate full tag cannot supply a missing coordinate, even from the same side.
    obs.raw_data.units.add(tag=1003, **(marine | {"pos": {"y": 40}}))
    obs.raw_data.units.add(tag=1003, **(marine | {"owner": 1, "alliance": raw_pb2.Enemy}))
    obs.raw_data.units.add(tag=1004, **marine)
    obs.raw_data.units.add(tag=1004, **(marine | {"pos": {"x": 1, "y": 2}}))
    for tag, override in enumerate(
        (
            {"owner": 1},
            {"alliance": raw_pb2.Enemy},
            {"display_type": raw_pb2.Snapshot},
            {"is_hallucination": True},
            {"build_progress": 0.99},
            {"unit_type": 2},
            {"unit_type": 3},
            {"unit_type": 4},
            {"pos": {}},
            {"pos": {"y": 30}},
            {"pos": {"x": -0.001, "y": 10}},
            {"pos": {"x": 2, "y": 1024.001}},
            {"pos": {"x": float("inf"), "y": 20}},
            {"pos": {"x": 0, "y": float("nan")}},
        ),
        1,
    ):
        obs.raw_data.units.add(tag=tag, **(marine | override))
    game._exchange.return_value = reply
    obs.ClearField("game_loop")
    side._exchange("observation", {})
    assert not side.positions
    obs.game_loop = 7
    side._exchange("observation", {})
    assert side.positions == [[2, 77, 7, 0.0, 1024.0]]
    if live:
        assert feed.snapshot()[0].units[0].tag == (1 << 40) + 77


@pytest.mark.parametrize("live", [False, True])
def test_position_cadence_and_cap_do_not_throttle_the_live_feed(tmp_path, monkeypatch, live):
    assert watch.MAX_SIDE_POINTS == 200_000
    monkeypatch.setattr(watch, "MAX_SIDE_POINTS", 5)
    feed = field.Feed() if live else None
    for slot, owner in enumerate((2, 1)):
        game = Mock(player=owner, status=sc.in_game)
        side = watch._Participant(game, {}, tmp_path, feed, slot)
        side.projection.names = {1: ("Marine", "army")}
        sample = Mock(wraps=side.projection.sample)
        monkeypatch.setattr(side.projection, "sample", sample)
        ticks = [0, 4, 20, 24, 24, 12, 48, 72]
        for tick in ticks:
            reply = sc.Response(observation=frame(owner, tick))
            for tag in (99, 100):
                reply.observation.observation.raw_data.units.add(
                    owner=owner,
                    tag=tag,
                    unit_type=1,
                    alliance=raw_pb2.Self,
                    display_type=raw_pb2.Visible,
                    build_progress=1,
                    pos={"x": tick, "y": 5},
                )
            game._exchange.return_value = reply
            side._exchange("observation", {})
        assert side.positions == [
            [owner, 99, 0, 0, 5],
            [owner, 100, 0, 0, 5],
            [owner, 99, 24, 24, 5],
            [owner, 100, 24, 24, 5],
            [owner, 99, 48, 48, 5],
        ]
        assert sample.call_count == (len(ticks) if live else 3)
        if live:
            assert feed.snapshot()[slot].loop == 72


@pytest.mark.parametrize("saving_slot", [0, 1])
def test_stopped_recording_excludes_samples_beyond_saving_peer_clock(tmp_path, saving_slot):
    games = [Mock(player=i, status=sc.in_game) for i in (1, 2)]
    sides = [watch._Participant(game, {}, tmp_path) for game in games]
    games[0]._exchange.return_value = sc.Response(save_replay={"data": b"invalid"})
    games[saving_slot]._exchange.return_value = sc.Response(save_replay={"data": Match.raw})
    for i, side in enumerate(sides):
        side.loop = 96 if i == saving_slot else 120
        side.positions = [[side.player, 10 + i, 96, 7, 8]]
    peer = sides[1 - saving_slot]
    peer.positions.append([peer.player, 11 - saving_slot, 120, 9, 10])

    result = watch._save(sides, tmp_path / "stopped.SC2Replay", True)

    assert result.replay.read_bytes() == Match.raw
    assert result.positions["samples"] == [[1, 10, 96, 7, 8], [2, 11, 96, 7, 8]]
    assert result.stopped and result.winner is None


def test_record_only_saves_without_unit_types(match):
    match.behavior = "no types"
    result = match.run(True)
    assert result.positions == {
        "version": 1,
        "origin": sha256(match.raw).hexdigest(),
        "samples": [],
    }
    assert result.replay.read_bytes() == match.raw


def test_native_replay_map_cache_reuses_exact_editions_and_repairs_corruption(tmp_path):
    original = Path(watch._replay_map(tmp_path, b"edition one"))
    other = Path(watch._replay_map(tmp_path, b"edition two"))
    assert original != other and original.read_bytes() == b"edition one"
    original.write_bytes(b"damaged")
    assert Path(watch._replay_map(tmp_path, b"edition one")) == original
    assert original.read_bytes() == b"edition one" and other.read_bytes() == b"edition two"
    assert len(list(original.parent.iterdir())) == 2


def test_background_window_hides_only_its_own_bot_even_on_restore(monkeypatch):
    child = Mock(pid=81)
    child.poll.return_value = None
    windows = {20: 81, 21: 81, 22: 90}
    api = Mock()
    api.IsIconic.return_value = True
    lookup = Mock(side_effect=[20, 22, 21])
    monkeypatch.setattr(watch, "user", api)
    monkeypatch.setattr(watch, "find_game", lookup)
    monkeypatch.setattr(watch, "owns", lambda hwnd, pid: windows.get(hwnd) == pid)
    guard = watch._BackgroundWindow(child)
    guard.check()
    api.IsWindowVisible.return_value = False
    guard.check()
    api.IsWindowVisible.return_value = True
    api.IsIconic.return_value = False
    api.GetForegroundWindow.return_value = 20
    guard.check()
    windows[20] = 90
    guard.check()
    guard.check()
    child.poll.return_value = 0
    guard.check()
    assert lookup.call_args_list == [call(81)] * 3
    assert api.ShowWindowAsync.call_args_list == [
        call(20, 0),
        call(20, 6),
        call(20, 0),
        call(21, 7),
        call(21, 0),
    ]
    api.SetForegroundWindow.assert_not_called()


def test_only_unstable_recording_joins_retry_before_workers_receive_slots(match):
    match.behavior = "retry"
    assert match.run(True).winner == 2
    assert match.opened == [0, 1] * 2 and len(match.workers) == 2
    assert match.stages.count("Recording match") == 1
    assert match.stages.count("Resyncing SC2 before recording") == 1


def test_stopping_during_clock_check_never_launches_another_pair(match, monkeypatch):
    def cancel(*args):
        match.stop.set()
        raise recording.UnstableJoin("Different clocks")

    monkeypatch.setattr(recording, "start_clock", cancel)
    with pytest.raises(InterruptedError, match="cancelled"):
        match.run(True)
    assert match.opened == [0, 1]
    assert "Recording match" not in match.stages
    assert not list(match.path.iterdir())


def test_repeated_bad_join_is_bounded_and_never_plays_a_broken_recording(match):
    match.behavior = "unstable"
    with pytest.raises(recording.UnstableJoin, match="out of sync"):
        match.run(True)
    assert match.opened == [0, 1] * 4
    assert "Recording match" not in match.stages and not list(match.path.iterdir())
    assert all(not p.stdin.getvalue() for _, _, p, _, _ in match.workers)


@pytest.mark.parametrize(
    "ticks, error",
    [((0, 2, 6), False), ((0, 0, 4), True), ((0, 2, 7), True)],
)
def test_recording_isolates_the_initial_setup_tick_before_accepting_orders(ticks, error):
    games = [Mock(player=i, status=sc.in_game) for i in (1, 2)]
    for game in games:
        game.observe.side_effect = [frame(game.player, tick) for tick in ticks]
    with ThreadPoolExecutor(max_workers=2) as pool:
        if error:
            with pytest.raises(recording.UnstableJoin):
                recording.start_clock(games, pool)
        else:
            assert recording.start_clock(games, pool).loop == ticks[-1]
            for game in games:
                assert game._exchange.call_args_list == [
                    call("step", {"count": 1}),
                    call("step", {"count": PLAY_STEP}),
                ]


def frame(player, loop):
    return sc.ResponseObservation(
        observation={"game_loop": loop, "player_common": {"player_id": player}}
    )


def test_recording_requires_own_fresh_frame_and_exact_bot_stride(tmp_path):
    game = Mock(player=2, status=sc.in_game)
    side = watch._Participant(game, {}, tmp_path)
    clock = recording.RecordingSteps(9)
    with pytest.raises(RuntimeError, match="clocks"):
        clock.observed(2, frame(1, 9))
    with pytest.raises(RuntimeError, match="clocks"):
        clock.observed(2, frame(2, 10))
    with pytest.raises(ValueError, match="recording step"):
        clock.batch(side, sc.RequestStep(count=PLAY_STEP))
    clock.observed(2, frame(2, 9))
    for bad in (0, 1, PLAY_STEP + 1):
        with pytest.raises(ValueError, match="recording step"):
            clock.batch(side, sc.RequestStep(count=bad))
    game._exchange.assert_not_called()


def test_timed_out_step_never_leaves_a_late_peer_advancing_alone(tmp_path, monkeypatch):
    steps = recording.RecordingSteps(8)
    monkeypatch.setattr(steps._turn, "wait_for", lambda *args, **kwargs: False)
    for player, error in ((1, TimeoutError), (2, InterruptedError)):
        game = Mock(player=player, status=sc.in_game)
        side = watch._Participant(game, {}, tmp_path)
        steps.observed(player, frame(player, 8))
        with pytest.raises(error):
            steps.batch(side, sc.RequestStep(count=PLAY_STEP))
        game._exchange.assert_not_called()


def test_recording_progress_uses_both_accepted_clocks_and_play_time(monkeypatch):
    sides = [
        SimpleNamespace(status=sc.in_game, view=None, loop=loop, check=Mock())
        for loop in (224, 228)
    ]
    monotonic = Mock(side_effect=[70.0, 72.5])
    monkeypatch.setattr(watch, "monotonic", monotonic)
    report = Mock()
    assert watch._play(sides, [], [None, None], Mock(side_effect=[False, True]), report)
    report.assert_called_once_with(10, 4.0)


def test_recording_stop_releases_a_lone_waiter_before_saving(tmp_path, monkeypatch):
    game = Mock(player=1, status=sc.in_game)
    side = watch._Participant(game, {}, tmp_path)
    game._exchange.return_value = sc.Response(save_replay={"data": Match.raw})
    steps = recording.RecordingSteps(10)
    waiting = Event()
    wait = steps._turn.wait_for

    def signal_wait(*args, **kwargs):
        waiting.set()
        return wait(*args, **kwargs)

    monkeypatch.setattr(steps._turn, "wait_for", signal_wait)
    steps.observed(1, frame(1, 10))
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(steps.batch, side, sc.RequestStep(count=PLAY_STEP))
        try:
            assert waiting.wait(2)
            game._exchange.assert_not_called()
        finally:
            steps.close()
        with pytest.raises(InterruptedError):
            task.result(timeout=2)
    result = watch._save([side], tmp_path / "short.SC2Replay", True)
    assert result.stopped and result.replay.read_bytes() == Match.raw
    assert result.positions is None
    game._exchange.assert_called_once_with("save_replay", sc.RequestSaveReplay())


def test_recording_stop_finishes_a_committed_turn_on_both_clients(tmp_path):
    steps = recording.RecordingSteps(10)
    sides = [watch._Participant(Mock(player=i, status=sc.in_game), {}, tmp_path) for i in (1, 2)]

    # Cancel as soon as either endpoint is sent its step. The other endpoint
    # must still get an identical step before either can save the replay.
    def advance(name, options):
        assert name == "step" and options == {"count": PLAY_STEP}
        steps.close()
        return sc.Response(step={"simulation_loop": 10 + PLAY_STEP})

    for side in sides:
        steps.observed(side.player, frame(side.player, 10))
        side.game._exchange.side_effect = advance
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = [pool.submit(steps.batch, s, sc.RequestStep(count=PLAY_STEP)) for s in sides]
        assert all(t.result(timeout=2).step.simulation_loop == 10 + PLAY_STEP for t in tasks)
    assert steps.loop == 10 + PLAY_STEP
    for side in sides:
        with pytest.raises(InterruptedError):
            steps.batch(side, sc.RequestStep(count=PLAY_STEP))
        assert side.game._exchange.call_count == 1


def test_live_map_needs_confirmed_bounds_and_never_switches_mode_automatically(match):
    match.behavior = "bad map"
    with pytest.raises(watch.ObserverUnavailable, match="Record only") as exc:
        match.run()
    assert exc.value.result is None
    assert len(match.workers) == 2 and not list(match.path.iterdir())
    assert "Recording match" not in match.stages


def test_join_rejection_reports_sc2_reason_and_closes_clients(match):
    match.behavior = "reject"
    with pytest.raises(RuntimeError, match="FeatureUnsupported"):
        match.run()
    assert not list(match.path.iterdir())


def test_missing_map_data_preserves_available_recording(match):
    match.behavior = "missing"
    with pytest.raises(watch.ObserverUnavailable) as exc:
        match.run()
    result = exc.value.result
    assert result.stopped and result.winner is None and result.replay.read_bytes() == match.raw
    assert result.positions["samples"] == []


def test_stale_map_data_triggers_a_recording_offer_but_a_paused_game_does_not():
    side = SimpleNamespace(
        status=sc.in_game, loop=224, view=SimpleNamespace(last=SimpleNamespace(loop=224))
    )
    side.check = Mock()
    cancelled = Mock(side_effect=[False, True])
    assert watch._play([side], [], [Mock()], cancelled)
    side.loop = 700
    with pytest.raises(watch.ObserverUnavailable, match="Record only"):
        watch._play([side], [], [Mock()], lambda: False)


def test_live_timeout_saves_available_bytes_and_offers_a_separate_recording(match, monkeypatch):
    match.behavior = "missing"
    monkeypatch.setattr(watch._Participant, "check", Mock(side_effect=TimeoutError()))
    with pytest.raises(watch.ObserverUnavailable, match="Record only") as exc:
        match.run()
    result = exc.value.result
    assert result.stopped and result.winner is None and result.replay.read_bytes() == match.raw
    assert len(match.clients) == 2


@pytest.mark.parametrize("record_only", [False, True])
def test_explicit_stop_saves_when_safe_and_never_guesses_a_winner(match, record_only):
    match.behavior = "stop"
    result = match.run(record_only)
    assert result.stopped and result.winner is None and result.replay.read_bytes() == match.raw
    assert result.positions["samples"] == [[2, 22, 224, 20.12, 45.68], [1, 23, 224, 21.12, 45.68]]


def test_cancel_before_launch_has_no_side_effects(match):
    match.stop.set()
    with pytest.raises(InterruptedError):
        match.run()
    assert not match.workers and not match.clients


def test_cancel_during_join_releases_guards_workers_and_clients(match):
    match.behavior = "cancel"
    with pytest.raises(InterruptedError):
        match.run()
    assert not list(match.path.iterdir()) and len(match.closed) == 2


def test_adaptations_remain_independent_for_the_selected_edition(match, monkeypatch):
    monkeypatch.setattr(watch.controller, "current", lambda: "current")
    for i, spec in enumerate(match.specs):
        layout = SimpleNamespace(controller="current", arena="Example LE", slot=i)
        match.specs[i] = replace(spec, adaptation=layout)
    match.run()
    assert [worker[3].slot for worker in match.workers] == [0, 1]


def test_wrong_map_or_changed_controller_rejected_before_launch(match, monkeypatch):
    first, second = match.specs

    match.specs[0] = replace(first, data=b"other")
    with pytest.raises(ValueError, match="same map"):
        match.run()
    monkeypatch.setattr(watch.controller, "current", lambda: "new")
    adaptation = SimpleNamespace(controller="old", arena=second.arena)
    match.specs[0] = replace(first, adaptation=adaptation)
    with pytest.raises(ValueError, match="controller changed"):
        match.run()
    assert not match.clients and not match.workers


def test_existing_game_or_previous_recording_prevents_start(match):
    path = match.path / "Watch.SC2Replay"
    path.write_bytes(b"keep")
    with pytest.raises(ValueError, match="fresh folder"):
        match.run()
    assert path.read_bytes() == b"keep"
    match.path = match.path / "fresh"
    match.path.mkdir()
    client.ensure_idle.side_effect = RuntimeError("already open")
    with pytest.raises(RuntimeError, match="already open"):
        match.run()
    assert not match.clients and not match.workers


def test_live_mode_requires_a_feed_and_recording_only_refuses_one(match):
    with pytest.raises(ValueError, match="live map"):
        watch.run(*match.specs, match.path, match.stages.append, match.stop.is_set)
    with pytest.raises(ValueError, match="recording-only"):
        watch.run(
            *match.specs,
            match.path,
            match.stages.append,
            match.stop.is_set,
            record_only=True,
            feed=match.feed,
        )
    assert not match.clients


def test_check_surrender_triggers_when_crippled_or_hopeless():
    fps = watch.FPS
    a = SimpleNamespace(
        status=sc.in_game,
        surrendered=False,
        workers=0,
        army_and_worker_value=0,
        hopeless_since=None,
        surrender=Mock(),
    )
    b = SimpleNamespace(
        status=sc.in_game,
        surrendered=False,
        workers=20,
        army_and_worker_value=2000,
        hopeless_since=None,
        surrender=Mock(),
    )
    watch._check_surrender([a, b], 100)
    a.surrender.assert_not_called()
    watch._check_surrender([a, b], 100 + 15 * fps)
    a.surrender.assert_called_once()

    c = SimpleNamespace(
        status=sc.in_game,
        surrendered=False,
        workers=5,
        army_and_worker_value=200,
        hopeless_since=None,
        surrender=Mock(),
    )
    d = SimpleNamespace(
        status=sc.in_game,
        surrendered=False,
        workers=40,
        army_and_worker_value=5000,
        hopeless_since=None,
        surrender=Mock(),
    )
    t0 = 6 * 60 * fps
    watch._check_surrender([c, d], t0)
    c.surrender.assert_not_called()
    watch._check_surrender([c, d], t0 + 15 * fps)
    c.surrender.assert_called_once()


def test_foreign_observation_is_never_forwarded_to_a_worker(tmp_path):
    game = Mock(player=1, status=sc.in_game)
    game._exchange.return_value = sc.Response(
        observation={"observation": {"player_common": {"player_id": 2}}}
    )
    with pytest.raises(RuntimeError, match="another player's"):
        watch._Participant(game, {}, tmp_path)._exchange("observation", {})


def test_invalid_or_busy_first_endpoint_can_use_peer_recording_without_racing(tmp_path):
    games = [Mock(player=i, status=sc.ended) for i in (1, 2)]
    sides = [watch._Participant(game, {}, tmp_path) for game in games]
    games[0]._exchange.return_value = sc.Response(save_replay={"data": b"invalid"})
    games[1]._exchange.return_value = sc.Response(save_replay={"data": Match.raw})
    games[1].observe.side_effect = RuntimeError("no final result")
    result = watch._save(sides, tmp_path / "first.SC2Replay", False)
    assert result.winner is None and result.seconds is None
    assert result.replay.read_bytes() == Match.raw
    sides[0].access = Mock()
    sides[0].access.acquire.return_value = False
    other = watch._save(sides, tmp_path / "other.SC2Replay", True)
    assert other.stopped and other.replay.read_bytes() == Match.raw
    assert games[0]._exchange.call_count == 1


@pytest.mark.parametrize("stopped", [False, True])
def test_no_success_for_a_missing_or_malformed_replay(tmp_path, stopped):
    game = Mock(player=1, status=sc.ended)
    game._exchange.return_value = sc.Response(save_replay={"data": b"MPQ"})
    side = watch._Participant(game, {}, tmp_path)
    with pytest.raises(InterruptedError if stopped else RuntimeError, match="could not save"):
        watch._save([side], tmp_path / "watch.SC2Replay", stopped)
    assert not list(tmp_path.iterdir())


def test_record_only_failure_does_not_offer_another_automatic_retry(match):
    match.behavior = "no display"
    with pytest.raises(RuntimeError, match="display") as exc:
        match.run(True)
    assert not isinstance(exc.value, watch.ObserverUnavailable)
    assert not match.clients


def test_settings_changed_after_match_raises_and_retains_recording(match):
    client.configuration.side_effect = [{}, {"settings": "changed"}]
    with pytest.raises(RuntimeError, match="settings changed"):
        match.run(True)
    assert (match.path / "Watch.SC2Replay").read_bytes() == match.raw


@pytest.mark.parametrize("other", [sc.Computer, sc.Participant, sc.Observer])
def test_never_filter_an_unknown_player_or_overlapping_spectator(other):
    info = sc.ResponseGameInfo(
        player_info=[
            {"type": sc.Participant, "player_id": i, "race_actual": RACES["Terran"]} for i in (1, 2)
        ]
    )
    info.player_info.add(type=other, player_id=1 if other == sc.Observer else 3)
    with pytest.raises(RuntimeError):
        watch._participants(info, dict.fromkeys((1, 2), (sc.Participant, RACES["Terran"])))


@pytest.mark.parametrize(
    "request_fields",
    [
        {"obs_action": {}},
        {"action": {"actions": [{"action_chat": {"message": "no"}}]}},
        {"observation": {"disable_fog": True}},
        {"save_replay": {}},
        {"debug": {}},
        {"step": {}},
    ],
)
def test_watch_bridge_keeps_existing_bot_allowlist(tmp_path, request_fields):
    game = Mock(player=1, status=sc.in_game)
    side = watch._Participant(game, {}, tmp_path)
    proc = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO())
    bot_pipe.write(proc.stdout, sc.Request(**request_fields).SerializeToString())
    proc.stdout.seek(0)
    with pytest.raises(ValueError, match="Unexpected QueenBot"):
        queenbot.relay(side, proc)
    game._exchange.assert_not_called()
