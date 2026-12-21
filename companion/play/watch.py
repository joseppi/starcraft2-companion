"""Watch the left bot in SC2 or record a pair of bots at simulation speed."""

from collections import Counter
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic

from s2clientprotocol import raw_pb2
from websockets.exceptions import ConnectionClosed

from companion.imports import MAX_REPLAY
from companion.map_depot import MAX_MAP
from companion.opponents import controller
from companion.opponents.tickets import atomic, checked, digest
from companion.opponents.tracker import FPS
from companion.replay_positions import MAX_SIDE_POINTS, POSITION_INTERVAL
from companion.windows import find_game, owns, user

from . import client, field, ownership, queenbot, recording, replay_match
from .client import RACES, sc


@dataclass(frozen=True)
class Result:
    replay: Path
    winner: int | None  # The first or second selection, independent of SC2's player IDs.
    seconds: int | None
    stopped: bool = False
    positions: dict | None = None


class ObserverUnavailable(RuntimeError):
    """Offer recording as a separate user action after all owned clients close."""

    def __init__(self, reason):
        super().__init__(f"Live map unavailable. {reason} You can try Record only.")
        self.result = None


class _BackgroundWindow(queenbot.Minimized):
    """Keep a private bot out of Alt+Tab, even when SC2 restores it on map load."""

    def check(self):
        if self.child.poll() is not None:
            return
        pid = self.child.pid
        if not owns(self.window, pid):
            self.window = find_game(pid)
        hwnd = self.window
        if not owns(hwnd, pid) or not user.IsWindowVisible(hwnd) or self.child.poll() is not None:
            return
        # A hidden but restored client still renders. Minimize it first so
        # background rendering does not compete with the simulation.
        if not user.IsIconic(hwnd):
            user.ShowWindowAsync(hwnd, 6 if hwnd == user.GetForegroundWindow() else 7)
        user.ShowWindowAsync(hwnd, 0)  # SW_HIDE


def _check(first, second):
    arena = replay_match.normalized(first.arena)
    if first.data != second.data or not arena or arena != replay_match.normalized(second.arena):
        raise ValueError("Both bots need the same map edition.")
    revision = controller.current() if first.adaptation or second.adaptation else None
    for side in (first, second):
        replay_match.check(side.plan, side.data, side.adaptation)
        if side.adaptation and side.adaptation.controller != revision:
            raise ValueError("The controller changed. Check both bots again.")


def _participants(info, expected):
    if len(info.player_info) != 2 or client.participants(info) != expected:
        raise RuntimeError("The SC2 participants do not match the selected bots.")


def _replay_map(root, data, *, repair=True):
    """Keep the exact edition available after SC2 removes TempLaunchMap.SC2Map."""
    checksum = digest(data)
    # Retail can hang on join with a full SHA-256 filename. Shorten the
    # filename only, keeping the complete hash for every content check.
    path = root.absolute() / "maps" / f"{checksum[:20]}.SC2Map"
    if len(str(path).encode("utf-8")) >= 260:
        raise ValueError("The SC2 replay map path is too long. Use a shorter Companion folder.")
    if not repair and (path.parent.is_symlink() or path.parent.is_junction() or path.is_symlink()):
        raise ValueError("The practice map cache must be local to the review profile.")
    if not checked(path, checksum, MAX_MAP):
        if not repair and path.exists():
            raise ValueError("The cached practice map differs from the selected edition.")
        atomic(path, data)
        if not checked(path, checksum, MAX_MAP):
            raise RuntimeError("Could not verify the map for replay playback.")
    return str(path)


def _start(games, specs, ports, pool, feed, map_path):
    # Build 98745 only accepts two clients in a game with multiple agents.
    # The visible client is still a bot participant with normal vision.
    first, second = specs
    # On build 98745, passing map_data even alongside map_path records the
    # temporary launch filename. Both local clients can read our verified file.
    games[0].request(
        "create_game",
        local_map={"map_path": map_path},
        player_setup=[{"type": sc.Participant}, {"type": sc.Participant}],
        disable_fog=False,
        realtime=feed is not None,
    )
    joins = [
        pool.submit(
            replay_match.join,
            game,
            spec.plan["race"],
            ports,
            controller=True,
            slot=i,
            player=spec.plan["player"],
        )
        for i, (game, spec) in enumerate(zip(games, specs, strict=True), 1)
    ]
    done, pending = wait(joins, timeout=70, return_when=FIRST_EXCEPTION)
    for task in done:
        task.result()
    if pending:
        raise TimeoutError("SC2 took too long to join the match.")
    expected = {
        games[0].player: (sc.Participant, RACES[first.plan["race"]]),
        games[1].player: (sc.Participant, RACES[second.plan["race"]]),
    }
    if set(expected) != {1, 2} or games[0].child.pid == games[1].child.pid:
        raise RuntimeError("Could not verify separate SC2 clients and player roles.")
    for game in games:
        info = game.request("game_info")
        _participants(info, expected)
        if (
            game.status != sc.in_game
            or info.options.raw_affects_selection
            or replay_match.normalized(info.map_name) != replay_match.normalized(first.arena)
        ):
            raise RuntimeError("Wrong SC2 map or controls.")
        if feed is not None:
            area = info.start_raw.playable_area
            bounds = (area.p0.x, area.p0.y, area.p1.x, area.p1.y)
            if (
                not 16 <= bounds[2] - bounds[0] <= 512
                or not 16 <= bounds[3] - bounds[1] <= 512
                or feed.bounds not in (None, bounds)
            ):
                raise ObserverUnavailable("SC2 did not confirm the map dimensions.")
            feed.bounds = bounds
    if feed is not None:
        feed.pid = games[0].child.pid
    return expected


class _Participant:
    """One relay, one participant socket. Never forward another player's observation."""

    def __init__(self, game, expected, path, feed=None, slot=0):
        self.game = game
        self.player = game.player
        self.expected = expected
        self.feed = feed
        self.slot = slot
        self.projection = field.Perspective(self.player)
        self.view = self.projection if feed is not None else None
        self.positions = []
        self.next_position = 0
        self.monitor = replay_match.Progress(path / "status.json")
        self.access = Lock()
        self.closing = False
        self.last_request = monotonic()
        self.loop = None
        self.results = ()
        self.workers = None
        self.army_and_worker_value = None
        self.hopeless_since = None
        self.surrendered = False

    def update(self, observation):
        tick = observation.observation.game_loop
        # The final reply can contain a stub at UINT32_MAX.
        if observation.observation.HasField("game_loop") and tick != 0xFFFFFFFF:
            self.loop = max(self.loop or 0, tick)
        if observation.observation.HasField("player_common"):
            pc = observation.observation.player_common
            self.workers = pc.food_workers
            if observation.observation.HasField("score"):
                sd = observation.observation.score.score_details
                self.army_and_worker_value = sd.total_value_units + sd.total_value_structures
            else:
                self.army_and_worker_value = (pc.food_workers + pc.food_army) * 50
        if observation.player_result:
            self.results = tuple((p.player_id, p.result) for p in observation.player_result)

    def surrender(self):
        if self.surrendered or self.status == sc.ended:
            return
        self.surrendered = True
        with self.access:
            if not self.closing and self.game.status != sc.ended:
                try:
                    self.game.request("leave_game")
                except (InterruptedError, BrokenPipeError, EOFError, ConnectionClosed):
                    pass

    @property
    def status(self):
        return sc.ended if self.results else self.game.status

    def _sample(self, obs):
        due = (
            len(self.positions) < MAX_SIDE_POINTS
            and obs.HasField("game_loop")
            and obs.game_loop >= self.next_position
        )
        if not due and self.view is None:
            return
        sample = self.projection.sample(obs)
        if sample is None:
            return
        if self.view is not None:
            self.feed.publish(self.slot, sample)
        if not due:
            return

        self.next_position = sample.loop + POSITION_INTERVAL
        # A missing coordinate reads as zero. Check the same unique, full tag
        # before converting it to the replay tracker's shorter identifier.
        counts = Counter(u.tag for u in obs.raw_data.units)
        located = {
            u.tag
            for u in obs.raw_data.units
            if counts[u.tag] == 1
            and u.owner == self.player
            and u.alliance == raw_pb2.Self
            and u.pos.HasField("x")
            and u.pos.HasField("y")
        }
        points = {}
        remaining = MAX_SIDE_POINTS - len(self.positions)
        for unit in sample.units:
            tag = unit.tag & 0xFFFFFFFF
            if (
                unit.role != "army"
                or unit.progress < 1
                or not tag
                or unit.tag not in located
                or not 0 <= unit.x <= 1024
                or not 0 <= unit.y <= 1024
                or tag in points
            ):
                continue
            points[tag] = [self.player, tag, sample.loop, round(unit.x, 2), round(unit.y, 2)]
            if len(points) == remaining:
                break
        self.positions.extend(points.values())

    def _exchange(self, name, values):
        with self.access:
            if self.closing:
                raise InterruptedError("Match ended.")
            reply = self.game._exchange(name, values)
            self.last_request = monotonic()
            if name == "game_info":
                _participants(reply.game_info, self.expected)
            if name == "data" and reply.data.units:
                self.projection.names = field.kinds(reply.data)
            if name == "observation":
                observation = reply.observation
                player = observation.observation.player_common.player_id
                terminal = self.game.status == sc.ended or observation.player_result
                if player != self.player and not (terminal and not player):
                    raise RuntimeError("SC2 returned another player's observation.")
                self.update(observation)
                self._sample(observation.observation)
            return reply

    def check(self, task, loop, deadline):
        if task.done():
            try:
                task.result()
            except (BrokenPipeError, EOFError, ConnectionClosed) as exc:
                raise RuntimeError("A replay bot disconnected.") from exc
            if self.status != sc.ended:
                raise RuntimeError("A replay bot stopped during the match.")
        if monotonic() > deadline and not self.monitor.snapshot.is_file():
            raise TimeoutError("A replay bot never reported a live start.")
        if monotonic() - self.last_request > 75:
            raise TimeoutError("A replay bot stopped responding.")
        self.monitor.check(loop)


def _check_surrender(sides, loop):
    if len(sides) != 2:
        return
    for side, other in ((sides[0], sides[1]), (sides[1], sides[0])):
        if getattr(side, "surrendered", False) or side.status == sc.ended:
            continue
        workers = getattr(side, "workers", None)
        value = getattr(side, "army_and_worker_value", None)
        other_value = getattr(other, "army_and_worker_value", None)
        if workers is None or value is None or other_value is None:
            continue
        crippled = workers == 0 and value < 400
        hopeless = loop >= 6 * 60 * FPS and other_value > 0 and value < 0.15 * other_value
        if crippled or hopeless:
            if side.hopeless_since is None:
                side.hopeless_since = loop
            elif loop - side.hopeless_since >= 15 * FPS:
                side.surrender()
                return
        else:
            side.hopeless_since = None


def _play(sides, guards, tasks, cancelled, on_clock=None):
    started = monotonic()
    deadline = started + 70
    next_report = started + 1
    pause = Event()
    while True:
        if any(side.status == sc.ended for side in sides):
            return False
        if cancelled():
            return True
        for guard in guards:
            if guard.done():
                guard.result()
        loop = max(side.loop or 0 for side in sides)
        _check_surrender(sides, loop)
        for side, task in zip(sides, tasks, strict=True):
            try:
                side.check(task, loop, deadline)
            except TimeoutError as exc:
                if side.view is None:
                    raise
                raise ObserverUnavailable("SC2 stopped responding during the match.") from exc
            # Compare game time, so pausing both clients never looks like a
            # frozen view. A single early frame is not proof of a live feed.
            if side.view:
                last = side.view.last
                if loop - (last.loop if last else 0) > 15 * FPS:
                    raise ObserverUnavailable("SC2 stopped sending unit data for both players.")
        if on_clock and (now := monotonic()) >= next_report:
            seconds = min(side.loop or 0 for side in sides) / FPS
            on_clock(int(seconds), seconds / (now - started))
            next_report = now + 1
        pause.wait(0.20)


def _save(sides, path, stopped):
    # Stop accepting new worker requests. A pending observation may still be
    # blocked by a paused game. Only use a socket between completed requests.
    for side in sides:
        side.closing = True
    for side in sorted(sides, key=lambda s: s.status != sc.ended):
        if not side.access.acquire(timeout=1):
            continue
        try:
            raw = side.game._exchange("save_replay", sc.RequestSaveReplay()).save_replay.data
            if raw.startswith(b"MPQ") and 3 < len(raw) <= MAX_REPLAY:
                replay_loop = side.loop
                # The last action can report game end before any observation
                # includes results. Never discard good bytes over a missing score.
                if not stopped and not any(s.results for s in sides):
                    with suppress(ConnectionClosed, RuntimeError, OSError):
                        side.update(side.game.observe())
                break
        except (ConnectionClosed, RuntimeError, OSError):
            continue
        finally:
            side.access.release()
    else:
        if stopped:
            raise InterruptedError("Match stopped. SC2 could not save a replay yet.")
        raise RuntimeError("SC2 could not save this replay.")
    try:
        atomic(path, raw)
    except OSError as exc:
        raise RuntimeError(
            "Could not save this replay. Check disk space and folder access."
        ) from exc

    results = {pair for report in sides for pair in report.results}
    winner = None
    if not stopped:
        for i, side in enumerate(sides, 1):
            if (side.player, sc.Victory) in results and all(
                code == (sc.Victory if pid == side.player else sc.Defeat) for pid, code in results
            ):
                winner = i
    loop = max((report.loop for report in sides if report.loop is not None), default=None)
    positions = None
    if len(sides) == 2:
        samples = sides[0].positions + sides[1].positions
        if stopped and replay_loop is not None:
            # The other participant may have advanced past the saving client's
            # last confirmed loop. A single overrun invalidates an archived log.
            samples = [row for row in samples if row[2] <= replay_loop]
        positions = {
            "version": 1,
            "origin": digest(raw),
            "samples": samples,
        }
    return Result(path, winner, int(loop / FPS) if loop is not None else None, stopped, positions)


def run(first, second, folder, progress, cancelled, *, record_only=False, feed=None, on_clock=None):
    """Use a fresh match folder under the profile's shared bot-matches directory."""
    if cancelled():
        raise InterruptedError("Watch cancelled.")
    if type(record_only) is not bool:
        raise ValueError("Choose Watch or Record only.")
    if record_only and feed is not None:
        raise ValueError("A recording-only match cannot stream a live map.")
    if not record_only and feed is None:
        raise ValueError("Watch live in SC2 needs a live map feed.")
    _check(first, second)
    path = Path(folder) / "Watch.SC2Replay"
    if path.exists():
        raise ValueError("Choose a fresh folder for each match.")
    client.ensure_idle()
    exe = client.locate()
    client.verify_binary(exe)
    before = client.configuration()
    try:
        with ownership.claim(), client.shared_settings():
            return _run(exe, (first, second), path, progress, cancelled, feed, on_clock)
    finally:
        if client.configuration() != before:
            raise RuntimeError("SC2 settings changed during the match. Check display and hotkeys.")


def _open_pair(exe, folder, specs, clients, pool, done, progress, feed, closing):
    # Launch the minimized peer first so the last window to open is the one
    # the user chose. The setup cards, sockets and results stay in display order.
    recording_only = feed is None
    map_path = _replay_map(folder.parent, specs[0].data)
    attempts = 4 if recording_only else 1
    for attempt in range(attempts):
        if done():
            raise InterruptedError("Watch cancelled.")
        client.ensure_idle()
        ports = queenbot.local_ports()
        games = [None, None]
        guards = []
        progress("Starting SC2" if not attempt else "Resyncing SC2 before recording")
        for i in (0, 1) if recording_only else (1, 0):
            hidden = recording_only or i == 1
            game = clients.enter_context(
                client.open_client(exe, folder, ports[i], specs[i], done, bot=hidden)
            )
            games[i] = game
            if hidden:
                guards.append(pool.submit(_BackgroundWindow(game.child).watch, closing))
        progress("Loading map")
        expected = _start(games, specs, ports, pool, feed, map_path)
        try:
            steps = recording.start_clock(games, pool) if recording_only else None
            return games, expected, guards, steps
        except recording.UnstableJoin:
            if done():
                raise InterruptedError("Watch cancelled.") from None
            if attempt + 1 == attempts:
                raise
            # Neither worker has received a player ID yet. Discard only the
            # unstable join, never an ongoing match or a user's live session.
            closing.set()
            for guard in guards:
                guard.result()
            clients.close()
            closing.clear()


def _run(exe, specs, path, progress, cancelled, feed, on_clock):
    closing = Event()
    live = Event()
    steps = None

    def done():
        # During live play, finish a pending participant request before asking
        # for the recording. Startup and final shutdown are always interruptible.
        return closing.is_set() or (not live.is_set() and cancelled())

    with (
        TemporaryDirectory(dir=path.parent, prefix="watch-", ignore_cleanup_errors=True) as temp,
        ExitStack() as clients,
        ThreadPoolExecutor(max_workers=4) as pool,
        ExitStack() as workers,
    ):
        try:
            progress("Starting bots")
            folders = [Path(temp) / str(i) for i in (1, 2)]
            processes = []
            for folder, spec in zip(folders, specs, strict=True):
                processes.append(
                    workers.enter_context(
                        replay_match.worker(
                            folder,
                            spec.plan,
                            pool,
                            done,
                            adaptation=spec.adaptation,
                            continuation=spec.continuation,
                            paced=feed is None,
                            opening_only=spec.opening_only,
                        )
                    )
                )
            games, expected, guards, steps = _open_pair(
                exe, path.parent, specs, clients, pool, done, progress, feed, closing
            )
            if cancelled():
                raise InterruptedError("Watch cancelled.")
            live.set()
            sides = [
                _Participant(game, expected, folders[i], feed, i) for i, game in enumerate(games)
            ]
            tasks = [
                pool.submit(queenbot.relay, side, proc, pacing=steps)
                for side, proc in zip(sides, processes, strict=True)
            ]
            progress("Watching match" if feed is not None else "Recording match")
            try:
                stopped = _play(sides, guards, tasks, cancelled, on_clock if steps else None)
            except ObserverUnavailable as exc:
                with suppress(RuntimeError, InterruptedError):
                    exc.result = _save(sides, path, True)
                raise
            progress("Saving replay")
            if steps:
                steps.close()
            return _save(sides, path, stopped)
        finally:
            # Release both workers (including blocked pipe reads), then wait for
            # their relays and window guards before closing any SC2 connection.
            closing.set()
            if steps:
                steps.close()
