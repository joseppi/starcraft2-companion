"""Local replay practice. The desktop never forwards a human endpoint to a bot."""

import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from companion.map_depot import MAX_MAP
from companion.opponents import controller
from companion.opponents.adaptive import Adaptation
from companion.opponents.controller import PLAY_STEP
from companion.opponents.tickets import validate
from companion.opponents.tracker import FPS

from . import bot_pipe, bot_runtime, client, ownership, queenbot
from .client import RACES, sc
from .paired import PairedHuman, PairedSteps

SCRIPT = _DEFAULT_SCRIPT = queenbot.PROJECT / "tools/replay_bots/player.py"


@dataclass(frozen=True)
class ReplayMatch:
    plan: dict
    data: bytes
    use_hotkeys: bool = True
    adaptation: Adaptation | None = None
    human: str = "Terran"
    continuation: dict | None = None
    paced: bool = False
    opening_only: bool = False

    def __post_init__(self):
        if (
            type(self.use_hotkeys) is not bool
            or type(self.paced) is not bool
            or type(self.opening_only) is not bool
            or self.human not in RACES
        ):
            raise ValueError("Invalid controls.")
        check(self.plan, self.data, self.adaptation)

    @property
    def arena(self):
        return self.adaptation.arena if self.adaptation else self.plan["map_name"]


def active_script():
    if SCRIPT != _DEFAULT_SCRIPT:
        return SCRIPT
    return bot_runtime.worker_script("replay_bots/player.py")


def installed():
    return active_script().is_file() and queenbot.installed()


@dataclass(frozen=True)
class OpeningResult:
    """Production counts for the finished match. Never a verification badge."""

    completed: int
    steps: int
    loop: int
    handoff: int | None


def opening_result(snapshot, plan):
    """Return only the final counts and time, excluding live economy and army data."""
    try:
        info = json.loads(snapshot.read_bytes())
        steps = info["steps"]
        completed = info["completed"]
        loop, handoff = info["loop"], info["handoff"]
        if (
            type(steps) is int
            and steps == len(plan["goals"])
            and type(completed) is int
            and 0 <= completed <= steps
            and type(loop) is int
            and loop >= 0
            and (handoff is None or type(handoff) is int and 0 <= handoff <= loop)
        ):
            return OpeningResult(completed, steps, loop, handoff)
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


@dataclass
class Progress:
    """Compare game clocks locally. A pause must never count as a stalled worker."""

    snapshot: Path
    observed: int = 0
    next_check: int = 0

    def check(self, loop):
        if loop < self.next_check:
            return
        self.next_check = loop + round(5 * FPS)
        try:
            at = json.loads(self.snapshot.read_bytes())["loop"]
            if type(at) is int and self.observed <= at <= loop + 10 * FPS:
                self.observed = at
        except (OSError, KeyError, TypeError, ValueError):
            # The worker may still be starting or replacing its Windows snapshot.
            pass
        if loop - self.observed > 75 * FPS:
            raise TimeoutError("The replay opponent stalled. Restart practice to try again.")


def check(plan, data, adaptation=None):
    validate(plan)
    if adaptation:
        adaptation.check(plan)
    target = adaptation.target if adaptation else plan["map_sha256"]
    if not 0 < len(data) <= MAX_MAP or sha256(data).hexdigest() != target:
        raise ValueError("The exact replay map is missing or changed.")
    if not installed():
        raise RuntimeError("The local replay opponent runtime is missing.")
    root = queenbot.active_root()
    for name, digest in queenbot.PINS.items():
        if sha256((root / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError(f"The local QueenBot installation changed. Check {name}.")


def join(game, race, ports, *, controller, slot=2, player=""):
    # Keep practice recordings identifiable even in a mirror. Stay within
    # the short ASCII names accepted by the local multiplayer client.
    name = "".join(c for c in player if c.isascii() and (c.isalnum() or c in "_-"))[:12]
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
        player_name=(f"Bot {slot} {name or race}" if controller else race),
        race=RACES[race],
        options=options,
        server_ports={"game_port": ports[2], "base_port": ports[3]},
        client_ports=[{"game_port": ports[4], "base_port": ports[5]}],
    ).player_id


def normalized(name):
    return "".join(c for c in name.casefold() if c.isalnum()).removesuffix("le")


def verify(slots, arena):
    expected = {game.player: (sc.Participant, RACES[race]) for game, race in slots}
    if (
        len(slots) != 2
        or len(expected) != 2
        or not all(expected)
        or len({game.child.pid for game, _ in slots}) != 2
    ):
        raise RuntimeError("Expected distinct SC2 clients and player IDs.")
    for game, _ in slots:
        info = game.request("game_info")
        observed = client.participants(info)
        if (
            game.status != sc.in_game
            or len(info.player_info) != 2
            or observed != expected
            or normalized(info.map_name) != normalized(arena)
            or info.options.raw_affects_selection
        ):
            raise RuntimeError("Wrong map, participants or controls for replay practice.")


@contextmanager
def worker(
    folder,
    plan,
    pool,
    cancelled,
    *,
    stepped=False,
    step=PLAY_STEP,
    adaptation=None,
    continuation=None,
    paced=False,
    opening_only=False,
    field_practice=None,
):
    """Use a fresh private process and config for each side, even in mirrors."""
    if type(opening_only) is not bool or opening_only and stepped:
        raise ValueError("Opening-only Play cannot run as a verification trial.")
    if type(paced) is not bool or paced and (stepped or type(step) is not int or step != PLAY_STEP):
        raise ValueError("Paced Play needs a normal practice worker.")
    if adaptation:
        if stepped or step != PLAY_STEP:
            raise ValueError("An Adaptive practice session cannot run as a verification trial.")
        adaptation.check(plan)
    if field_practice is not None:
        from tools.replay_bots.field_practice import validate_selection

        if (
            stepped
            or paced
            or opening_only
            or adaptation is not None
            or continuation is not None
            or step != PLAY_STEP
        ):
            raise ValueError("Field practice requires a real-time standalone match.")
        validate_selection(field_practice, plan)
    folder.mkdir(exist_ok=True)
    # Only the private stepped runner creates a new, checked source snapshot.
    # Play always uses the script from this Companion installation.
    resolved_script = active_script()
    script = (
        folder.parent / "source" / resolved_script.relative_to(queenbot.PROJECT)
        if stepped
        else resolved_script
    )
    (folder / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    session = {"stepped": stepped, "step": step}
    if field_practice is not None:
        session["field_practice"] = field_practice
    if paced:
        session["paced"] = True
    if opening_only:
        session["opening_only"] = True
    if continuation is not None:
        from companion.opponents.continuation import validate as check_continuation

        check_continuation(continuation, plan)
        session["continuation"] = continuation
    if adaptation:
        session["adaptive"] = adaptation.payload()
    (folder / "session.json").write_text(json.dumps(session), encoding="utf-8")
    with (
        (folder / "worker.log").open("xb") as log,
        client.launch(
            [str(queenbot.active_python()), "-I", "-B", str(script.resolve(strict=True))],
            folder,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ) as process,
    ):
        try:
            ready = pool.submit(bot_pipe.read, process.stdout)
            deadline = monotonic() + 60
            while not ready.done():
                if cancelled():
                    raise InterruptedError("Practice cancelled.")
                if monotonic() >= deadline:
                    raise TimeoutError("Replay opponent took too long to start.")
                try:
                    ready.result(timeout=0.1)
                except TimeoutError:
                    pass
            if ready.result() != bot_pipe.READY:
                raise ValueError("Unexpected replay worker version.")
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=5)


@contextmanager
def session(spec, folder, progress, cancelled, report=None, *, review=None):
    """Start a fresh practice game. Only the opponent can send raw actions."""
    check(spec.plan, spec.data, spec.adaptation)
    if spec.adaptation and spec.adaptation.controller != controller.current():
        raise ValueError("The controller changed. Choose Check again before starting Adaptive.")
    if review is not None:
        review.check(spec)
    client.ensure_idle()
    exe = client.locate()
    client.verify_binary(exe)
    local_map = {"map_data": spec.data}
    if review is not None:
        from .watch import _replay_map

        home = Path(os.environ.get("SC2_COMPANION_HOME", ""))
        if not home.is_absolute() or not Path(folder).resolve().is_relative_to(home.resolve()):
            raise ValueError("Field practice needs an isolated review profile.")
        # SC2 records TempLaunchMap even when map_data accompanies a durable path.
        cache = home / "practice" / "bot-matches"
        if any(p.is_symlink() or p.is_junction() for p in (cache.parent, cache)):
            raise ValueError("The practice cache must stay within the review profile.")
        local_map = {"map_path": _replay_map(cache, spec.data, repair=False)}
    race = spec.plan["race"]
    stopping = Event()
    steps = PairedSteps() if spec.paced else None

    def done():
        return stopping.is_set() or cancelled()

    with (
        ownership.claim(),
        client.shared_settings(),
        TemporaryDirectory(dir=folder, prefix="opponent-", ignore_cleanup_errors=True) as temp,
        ExitStack() as games,
        ThreadPoolExecutor(max_workers=2) as pool,
        worker(
            Path(temp),
            spec.plan,
            pool,
            done,
            adaptation=spec.adaptation,
            continuation=spec.continuation,
            paced=spec.paced,
            opening_only=spec.opening_only,
            **({"field_practice": review.selection} if review is not None else {}),
        ) as proc,
    ):
        try:
            client.ensure_idle()
            ports = queenbot.local_ports()
            bot = games.enter_context(
                client.open_client(exe, folder, ports[0], spec, done, bot=True)
            )
            watcher = pool.submit(queenbot.Minimized(bot.child).watch, stopping)
            progress("Starting SC2")
            human = games.enter_context(client.open_client(exe, folder, ports[1], spec, done))
            progress("Loading map")
            with human.profile() as human.expected_keys:
                human.request(
                    "create_game",
                    local_map=local_map,
                    player_setup=[{"type": sc.Participant}, {"type": sc.Participant}],
                    disable_fog=False,
                    realtime=not spec.paced,
                )
                joining = pool.submit(join, bot, race, ports, controller=True)
                join(human, spec.human, ports, controller=False)
                joining.result()
            verify([(human, spec.human), (bot, race)], spec.arena)
            human.check_keys()
            if steps:
                player = PairedHuman(human, steps)
                starting = pool.submit(steps.settle, bot)
                serving = None
            else:
                player = human
                endpoint = bot if review is None else review.attach(human, bot, spec, Path(temp))
                serving = pool.submit(queenbot.relay, endpoint, proc)
            deadline = monotonic() + 70
            ready = Path(temp) / "status.json"
            progress_check = Progress(ready)

            def monitor(loop=0):
                nonlocal serving, deadline
                if done():
                    return
                if watcher.done():
                    watcher.result()
                # A paused relay may be waiting at a tick barrier, unable to
                # detect a child exit by reading its pipe or socket.
                if steps and (proc.poll() is not None or bot.child.poll() is not None):
                    raise RuntimeError("The replay opponent closed. Restart practice.")
                if serving is None:
                    # The normal scheduler drives startup too. A user may hold
                    # the game at its very first frame for as long as needed.
                    if not starting.done():
                        return
                    if starting.result() != loop:
                        raise RuntimeError(
                            "The SC2 clocks disagree. Restart practice in real time."
                        )
                    serving = pool.submit(queenbot.relay, bot, proc, pacing=steps)
                    deadline = monotonic() + 70
                if serving.done():
                    serving.result()
                    if bot.status == sc.in_game:
                        raise RuntimeError("The replay opponent stopped during the match.")
                if monotonic() > deadline and not ready.is_file():
                    raise TimeoutError("The replay opponent never reported a live start.")
                progress_check.check(loop)

            yield player, monitor
        finally:
            stopping.set()
            if steps:
                steps.close()
            if report is not None:
                report(opening_result(Path(temp) / "status.json", spec.plan))
