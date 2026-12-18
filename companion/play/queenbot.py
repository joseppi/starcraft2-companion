"""A real-time match against the optional, locally installed QueenBot pilot."""

import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from companion.map_depot import REVIEWED
from companion.windows import find_game, owns, user

from . import bot_pipe, bot_runtime, client, ownership
from .client import common, sc

PROJECT = (
    Path(sys.executable).resolve().parents[2]
    if getattr(sys, "frozen", False) and Path(sys.executable).parent.parent.name == "dist"
    else Path(__file__).resolve().parents[2]
)
ROOT = _DEFAULT_ROOT = PROJECT / "local/queenbot/worker"
SCRIPT = _DEFAULT_SCRIPT = PROJECT / "tools/queenbot_player.py"
PYTHON = _DEFAULT_PYTHON = ROOT / "runtime/Scripts/python.exe"
ARENA, MAP_HASH = REVIEWED["ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076"]
HOST = "127.0.0.1"
PINS = {
    "candidate_roles.py": "d577c74b9c50cecc14d49b9d3efe1cb9eae0c9652c44b666bd486b2af4ba235b",
    "dark_worker.py": "79462f32628c3eae1152e061e2c1b703a87bcba4f8d89c9e3e0deff42a3560f5",
    "dark_telemetry.py": "e11a38fdb98410f35ee58b07c8609c2def83e5c202a5a95acebab0651ff8644d",
    "replay_sites.json": "2f5ecd803483b6c186c362a322976752b1469b1fbcf8325a96643c88b483280f",
    "opening/config.yml": "fb15588ef11592eabf2aa48178d82c7cabc515d40145e4ab50c15de64b8eb967",
    "opening/zerg_builds.yml": "cac4a170cc6329fb03cc29a260ef5787d0814ab053d4f76b406c4f888a18f560",
}


@dataclass(frozen=True)
class QueenMatch:
    """The pilot has one verified Zerg opening and map, independent of ladder settings."""

    use_hotkeys: bool = True
    human: str = "Terran"
    arena = ARENA

    def __post_init__(self):
        if self.human not in client.RACES or type(self.use_hotkeys) is not bool:
            raise ValueError("Invalid human race or controls.")


def active_root():
    if ROOT != _DEFAULT_ROOT:
        return ROOT
    return bot_runtime.runtime_root() or ROOT


def active_python():
    if PYTHON != _DEFAULT_PYTHON:
        return PYTHON
    return bot_runtime.python_executable()


def active_script():
    if SCRIPT != _DEFAULT_SCRIPT:
        return SCRIPT
    return bot_runtime.worker_script("queenbot_player.py")


def installed():
    return active_script().is_file() and active_python().is_file()


def map_bytes():
    if not installed():
        raise RuntimeError("The local QueenBot runtime is missing.")
    path = active_root() / f"{ARENA}.SC2Map"
    if path.is_file() and path.stat().st_size == 1_907_124:
        data = path.read_bytes()
        if sha256(data).hexdigest() == MAP_HASH:
            return data
    raise RuntimeError("QueenBot requires the verified King Sejong Station LE map.")


def local_ports():
    """Keep the two API ports and four game ports distinct, including UDP."""
    ports = []
    with ExitStack() as stack:
        for index in range(6):
            for attempt in range(32):
                # Windows can allocate a long sequence of TCP ports that
                # are unavailable for UDP. Alternate which protocol asks
                # the OS to choose, holding only the successful pairs.
                with ExitStack() as candidate:
                    tcp = candidate.enter_context(socket.socket())
                    try:
                        if index < 2:
                            tcp.bind((HOST, 0))
                        else:
                            udp = candidate.enter_context(socket.socket(type=socket.SOCK_DGRAM))
                            first, second = (udp, tcp) if attempt % 2 else (tcp, udp)
                            first.bind((HOST, 0))
                            second.bind(first.getsockname())
                    except OSError:
                        continue
                    ports.append(tcp.getsockname()[1])
                    stack.enter_context(candidate.pop_all())
                break
            else:
                raise RuntimeError("Could not reserve local practice ports.")
    return ports


class Minimized:
    """Keep only the owned Zerg client minimized across map loads and focus changes."""

    def __init__(self, child):
        self.child = child
        self.window = None

    def watch(self, stopping):
        # A map load can restore SC2 and block both join requests for several seconds.
        # Keep this independent of observations, including when the game is paused.
        while not stopping.is_set():
            self.check()
            stopping.wait(0.25)

    def check(self):
        if self.child.poll() is not None:
            return
        pid = self.child.pid
        if not owns(self.window, pid) or not user.IsWindowVisible(self.window):
            self.window = find_game(pid)
        hwnd = self.window
        if owns(hwnd, pid) and not user.IsIconic(hwnd) and self.child.poll() is None:
            # SW_MINIMIZE for an active game, SW_SHOWMINNOACTIVE otherwise.
            user.ShowWindowAsync(hwnd, 6 if hwnd == user.GetForegroundWindow() else 7)


def join(game, race, ports, *, controller):
    options = {
        "raw": True,
        "score": controller,
        "raw_affects_selection": False,
        "show_cloaked": False,
        "show_burrowed_shadows": False,
        "show_placeholders": False,
    }
    if controller:
        tiny = {"x": 1, "y": 1}
        options["feature_layer"] = {"resolution": tiny, "minimap_resolution": tiny}
    game.player = game.request(
        "join_game",
        player_name="QueenBot" if controller else race,
        race=client.RACES[race],
        options=options,
        server_ports={"game_port": ports[2], "base_port": ports[3]},
        client_ports=[{"game_port": ports[4], "base_port": ports[5]}],
    ).player_id


def verify(player, bot, human="Terran"):
    if (
        player.child.pid == bot.child.pid
        or not player.player
        or not bot.player
        or player.player == bot.player
    ):
        raise RuntimeError("Expected distinct human and Companion Bot participants.")
    for game in (player, bot):
        info = game.request("game_info")
        slots = client.participants(info)
        if (
            game.status != sc.in_game
            or len(info.player_info) != 2
            or slots
            != {
                player.player: (sc.Participant, client.RACES[human]),
                bot.player: (sc.Participant, common.Zerg),
            }
            or "kingsejongstation" not in "".join(info.map_name.casefold().split())
            or info.options.raw_affects_selection
        ):
            raise RuntimeError("Could not verify the QueenBot match and player controls.")
    player.check_keys()


def start(player, bot, data, ports, pool, human="Terran"):
    with player.profile() as player.expected_keys:
        player.request(
            "create_game",
            local_map={"map_data": data},
            player_setup=[{"type": sc.Participant}, {"type": sc.Participant}],
            disable_fog=False,
            realtime=True,
        )
        other = pool.submit(join, bot, "Zerg", ports, controller=True)
        join(player, human, ports, controller=False)
        other.result()
    verify(player, bot, human)


def relay(bot, process, *, pacing=None):
    """Serve only the worker's own endpoint. It never receives the human socket."""
    bot_pipe.write(process.stdin, sc.ResponseJoinGame(player_id=bot.player).SerializeToString())
    while bot.status == sc.in_game:
        request = sc.Request.FromString(bot_pipe.read(process.stdout))
        name = request.WhichOneof("request")
        if name == "step" and pacing is not None:
            response = pacing.batch(bot, request.step)
        elif (
            name
            not in {"ping", "data", "observation", "game_info", "action", "query", "leave_game"}
            or request.observation.disable_fog
            or any(not action.HasField("action_raw") for action in request.action.actions)
        ):
            raise ValueError("Unexpected QueenBot command.")
        else:
            response = bot._exchange(name, getattr(request, name))
            if pacing is not None and name == "observation" and bot.status == sc.in_game:
                pacing.observed(bot.player, response.observation)
        bot_pipe.write(process.stdin, response.SerializeToString())


@contextmanager
def worker(folder, pool, cancelled):
    root = active_root()
    for name, digest in PINS.items():
        data = (root / name).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise RuntimeError(f"The local QueenBot installation changed. Check {name}.")
        if name.startswith("opening/"):
            (folder / Path(name).name).write_bytes(data)
    with (
        (folder / "worker.log").open("xb") as log,
        client.launch(
            [str(active_python()), "-I", "-B", str(active_script())],
            folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as process,
    ):
        try:
            ready = pool.submit(bot_pipe.read, process.stdout)
            deadline = monotonic() + 40
            while not ready.done():
                if cancelled():
                    raise InterruptedError("Practice cancelled.")
                if monotonic() >= deadline:
                    raise TimeoutError("QueenBot took too long to start.")
                try:
                    ready.result(timeout=0.1)
                except TimeoutError:
                    pass
            if ready.result() != bot_pipe.READY:
                raise ValueError("Unexpected QueenBot worker version.")
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


@contextmanager
def session(spec, folder, progress, cancelled):
    client.ensure_idle()
    data = map_bytes()
    exe = client.locate()
    client.verify_binary(exe)
    stopping = Event()

    def done():
        return stopping.is_set() or cancelled()

    with (
        ownership.claim(),
        client.shared_settings(),
        TemporaryDirectory(dir=folder, prefix="queen-", ignore_cleanup_errors=True) as temp,
        ExitStack() as games,
        ThreadPoolExecutor(max_workers=2) as pool,
        worker(Path(temp), pool, done) as process,
    ):
        try:
            client.ensure_idle()
            ports = local_ports()
            bot = games.enter_context(
                client.open_client(exe, folder, ports[0], spec, done, bot=True)
            )
            watcher = pool.submit(Minimized(bot.child).watch, stopping)
            progress("Starting SC2")
            player = games.enter_context(client.open_client(exe, folder, ports[1], spec, done))
            progress("Loading map")
            start(player, bot, data, ports, pool, spec.human)
            serving = pool.submit(relay, bot, process)

            def monitor():
                if watcher.done():
                    watcher.result()
                if serving.done():
                    serving.result()
                    if bot.status == sc.in_game:
                        raise RuntimeError("QueenBot stopped during the match.")

            yield player, monitor
        finally:
            # Stop the pipe and finish all Zerg requests before either game is closed.
            stopping.set()
