"""Two local, stepped Ares opponents. No desktop calls into this test runner."""

import argparse
import io
import json
import re
import subprocess
import time
import traceback
from collections import deque
from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from threading import Barrier, BrokenBarrierError, Event

from companion.opponents import continuation, controller
from companion.opponents.moves import objective
from companion.opponents.tickets import atomic, bounded, digest, encode, key_for
from companion.opponents.tracker import FPS
from companion.play import bot_pipe, client, ownership, queenbot
from companion.play import replay_match as match
from companion.play.client import sc

from .field_strategy import compatible
from .ling_bane import committed_build
from .measure import assess
from .natural_bust import natural_wave
from .player import (
    GROUP_TRIAL,
    HOLD_RAID,
    NATURAL_BUST_TRIAL,
    NATURAL_WALL_TRIAL,
    RAMP_ESCORT_TRIAL,
    TRIAL_STOP,
    WALL_TRIAL,
)


def write(path, obj):
    atomic(path, json.dumps(obj, indent=2).encode("utf-8"))


def checkpoint_worker(folder):
    """Run both participants from the same fresh snapshot while development continues."""
    project = queenbot.PROJECT
    files = controller.sources(project)
    folder.mkdir()
    snapshot = {p.relative_to(project): p.read_bytes() for p in files}
    for path, data in snapshot.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if any((project / path).read_bytes() != data for path, data in snapshot.items()):
        raise RuntimeError("The controller changed during the snapshot. Start a fresh trial.")
    return [[path.as_posix(), sha256(data).hexdigest()] for path, data in snapshot.items()]


class Side:
    def __init__(self, game, worker, step, last, folder, barrier, ended):
        self.game = game
        self.process = worker
        self.step = step
        self.last = last
        self.folder = folder
        self.barrier = barrier
        self.ended = ended
        self.stop_error = None
        self.loop = -1
        self.orders = 0
        self.recent_actions = deque(maxlen=8)
        self.stride = step
        self.last_change = time.monotonic()

    def update(self, observation):
        obs = observation.observation
        if obs.player_common.player_id != self.game.player or obs.game_loop < self.loop:
            raise RuntimeError("Unexpected player or clock.")
        if obs.game_loop > self.loop:
            self.last_change = time.monotonic()
            self.loop = obs.game_loop

    def advance(self):
        # Both sets of requests must be complete before either game advances.
        # Synchronize clocks only. Neither player receives the other's data.
        try:
            self.barrier.wait(timeout=45)
        except BrokenBarrierError:
            if self.ended.is_set() or self.stride == 0:
                return False
            raise RuntimeError("The other SC2 participant stopped stepping.") from None
        return self.stride > 0

    def serve(self):
        try:
            self.run()
        except Exception:
            write(
                self.folder / "participant-failure.json",
                {
                    "loop": self.loop,
                    "status": self.game.status,
                    "worker": self.process.poll() if self.process else None,
                    "error": traceback.format_exc(),
                },
            )
            raise
        finally:
            # SC2 can notify the defeated participant first. Keep both
            # recordings and let the scorer compare their shared history.
            if self.game.status == sc.ended:
                self.ended.set()
            write(
                self.folder / "participant-exit.json",
                {"loop": self.loop, "status": self.game.status},
            )
            self.barrier.abort()

    def stop_worker(self, reason, result=None):
        frame = TRIAL_STOP + encode([reason, result])
        try:
            bot_pipe.write(self.process.stdin, frame)
        except OSError as exc:
            # A worker can close its reader after issuing the final request.
            # Defer only this delivery failure until both replays are safe.
            self.stop_error = {"reason": reason, "errno": exc.errno}

    def run(self):
        if not self.process:
            while self.game.status == sc.in_game and not self.ended.is_set():
                reply = self.game.observe()
                if self.game.status != sc.in_game:
                    break
                self.update(reply)
                if not self.advance():
                    break
                self.game._exchange("step", {"count": self.stride})
            return
        proc = self.process
        bot_pipe.write(
            proc.stdin, sc.ResponseJoinGame(player_id=self.game.player).SerializeToString()
        )
        while self.game.status == sc.in_game:
            request = sc.Request.FromString(bot_pipe.read(proc.stdout))
            name = request.WhichOneof("request")
            if name not in {"ping", "data", "observation", "game_info", "action", "query", "step"}:
                raise RuntimeError(f"Unexpected simulation operation {name}.")
            if request.observation.disable_fog or any(
                not a.HasField("action_raw") for a in request.action.actions
            ):
                raise RuntimeError("Expected normal vision and raw participant orders.")
            if name == "step" and (self.loop < 0 or request.step.count != self.step):
                raise RuntimeError("Both players must advance in sync.")
            if self.ended.is_set() or (name == "step" and not self.advance()):
                self.stop_worker("peer-ended" if self.ended.is_set() else "limit")
                return
            if name == "step":
                request.step.count = self.stride
            if name == "action":
                self.orders += len(request.action.actions)
                self.recent_actions.append(
                    {
                        "loop": self.loop,
                        "commands": [
                            [
                                c.ability_id,
                                list(c.unit_tags),
                                c.target_unit_tag,
                                [c.target_world_space_pos.x, c.target_world_space_pos.y],
                            ]
                            for a in request.action.actions
                            if a.action_raw.HasField("unit_command")
                            for c in (a.action_raw.unit_command,)
                        ],
                    }
                )
            try:
                reply = self.game._exchange(name, getattr(request, name))
            except Exception:
                write(
                    self.folder / "request-failure.json",
                    {
                        "request": name,
                        "loop": self.loop,
                        "commands": self.orders,
                        "recent_actions": list(self.recent_actions),
                        "exit_code": self.game.child.poll(),
                        "error": traceback.format_exc(),
                    },
                )
                raise
            if self.game.status == sc.ended:
                self.ended.set()
                own = next(
                    (
                        sc.Result.Name(p.result)
                        for p in reply.observation.player_result
                        if p.player_id == self.game.player
                        and p.HasField("result")
                        and p.result != sc.Undecided
                    ),
                    None,
                )
                self.stop_worker("ended", own)
                return
            if name == "observation" and self.game.status == sc.in_game:
                self.update(reply.observation)
            bot_pipe.write(proc.stdin, reply.SerializeToString())


def drain_workers(processes):
    """One shared grace period after both saves. Scope exit still owns termination."""
    deadline = time.monotonic() + 2
    statuses = []
    for proc in processes:
        if proc is None:
            statuses.append(None)
            continue
        try:
            code = proc.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            statuses.append("timeout")
        else:
            statuses.append("exited" if code == 0 else "failed")
    return statuses


def synchronize(sides):
    """Choose one next frame for both clients, including the first short step.

    On the retail client the first observation after join can be 1–3 loops
    ahead of the other participant. Never pass observations between players.
    """
    top = max(s.loop for s in sides)
    if any(s.loop < 0 or top - s.loop > 8 for s in sides):
        raise RuntimeError("The simulation clocks have diverged.")
    for side in sides:
        side.stride = min(side.last, top + side.step) - side.loop if top < side.last else 0


def settle(sides, pool):
    """Resolve the short step after join before permitting a production order."""

    def observe(side):
        side.update(side.game.observe())
        return side.loop

    def step(side):
        side.game._exchange("step", {"count": side.stride})
        return observe(side)

    history = [list(pool.map(observe, sides))]
    # When one client advances by two extra loops on the first step its
    # first commands can otherwise execute a frame earlier on that peer.
    # Give both clients one whole, already-aligned step before starting.
    for _ in range(5):
        synchronize(sides)
        history.append(list(pool.map(step, sides)))
        if (
            min(history[-2]) > 0
            and len(set(history[-2])) == 1
            and len(set(history[-1])) == 1
            and min(history[-1]) >= 4
        ):
            return history
    raise RuntimeError(f"No common starting frame after join {history}.")


def stable_join(history):
    """Keep the original recordings playable even if later clocks align.

    With a two-loop difference at the first step, recordings have shown
    conflicting birth times and deaths. Even a single-loop offset can make
    the retail replay viewer stall at that step despite matching trackers.
    """
    return bool(history) and all(left == right for left, right in history)


def initial_orientation(sides, plan):
    """Read the two local spawn sites without forwarding another player's state."""
    if len({s.loop for s in sides}) != 1 or any(s.orders for s in sides):
        raise RuntimeError("Seats must be assigned before the first order.")
    origin, other = tuple(plan["origin"]), tuple(plan["other"])
    starts = []
    for side in sides:
        # Inspect only this participant's own spawn. No observation goes to
        # the worker until that worker has been assigned its single client.
        own = side.game.observe().observation
        points = {
            (u.pos.x, u.pos.y)
            for u in own.raw_data.units
            if u.owner == side.game.player and (u.pos.x, u.pos.y) in {origin, other}
        }
        if own.game_loop != side.loop or len(points) != 1:
            raise RuntimeError("Could not verify the map's starting sites.")
        starts.append(points.pop())
    if set(starts) != {origin, other}:
        raise RuntimeError("Clients disagree on the initial sites.")
    return "original" if starts[0] == origin else "opposite"


def seat_mirror(sides, plan, orientation):
    """Seat same-race workers before their pipes open, with no change to the map."""
    if plan["race"] != plan["against"] or orientation not in {"original", "opposite"}:
        raise ValueError("Seat selection is available only in mirror matches.")
    if initial_orientation(sides, plan) != orientation:
        sides[0].game, sides[1].game = sides[1].game, sides[0].game


def strategies(root, pair, plans, through, passive):
    """Long practice runs always require two active sides and two verified inputs."""
    if through is None:
        return [None, None]
    if passive or type(through) is not int or not 1 <= through <= 2700:
        raise ValueError("Choose two active players and a duration of at most 45 minutes.")
    inputs = []
    for i, plan in enumerate(plans, 1):
        if round(through * FPS) <= plan["cutoff"]:
            raise ValueError("The simulation must continue beyond both openings.")
        data = json.loads(bounded(root / "continuations" / f"{pair}-{i}.json", 2 * 1024 * 1024))
        continuation.validate(data, plan)
        inputs.append(data)
    return inputs


def trial_end(plans, passive, step, tail, through):
    """Keep opening-only follow-through separate from a recorded continuation."""
    if type(tail) is not int or not 1 <= tail <= 300:
        raise ValueError("Choose a trial tail of 1–300 game seconds.")
    last = max(
        max((p.get("move") or {}).get("loop", 0), max(g["end"] for g in p["goals"]))
        for n, p in enumerate(plans, 1)
        if n != passive
    ) + round(tail * FPS)
    if through:
        last = round(through * FPS)
    # Both clients must finish in the same step interval.
    return ((last + step - 1) // step) * step


def wall_defender(plans, passive, through, raised_wall, *, natural_wall=False):
    """Select the defender without changing either recorded opening."""
    if raised_wall is False and natural_wall is False:
        return None
    if type(raised_wall) is not bool or type(natural_wall) is not bool:
        raise ValueError("Wall controls must be boolean.")
    if raised_wall and natural_wall:
        raise ValueError("Choose only one wall control.")
    races = [plan["race"] for plan in plans]
    if passive or through is not None or sorted(races) != ["Terran", "Zerg"]:
        raise ValueError("A raised wall requires two active TvZ openings without a continuation.")
    return races.index("Terran") + 1


def natural_attacker(plans, passive, through, natural_bust):
    """Reject short or incompatible Openings before locating a client."""
    if natural_bust is False:
        return None
    if natural_bust is True and not passive and through is None:
        for i, plan in enumerate(plans):
            if plans[1 - i]["race"] == "Terran" and natural_wave(plan):
                return i + 1
    raise ValueError(
        "A natural bust requires two active TvZ openings and a matching Ling–Bane wave."
    )


def ramp_attacker(plans, defender, natural_bust, ramp_escort):
    """Only pair a committed ramp attack with the raised main wall."""
    if ramp_escort is False:
        return None
    if ramp_escort is True and defender in (1, 2) and not natural_bust:
        plan = plans[2 - defender]
        if (plan.get("move") or {}).get("intent") == "speed" and committed_build(plan):
            return 3 - defender
    raise ValueError("A ramp escort requires --raised-wall and a committed Ling–Bane opening.")


def group_end(plans, passive, step, last, groups, until):
    """Check a reviewed seat against the exact saved input before locating a client."""
    if not isinstance(groups, dict) or not groups:
        raise ValueError("Missing reviewed group dispatch seats.")
    for seat, review in groups.items():
        if seat not in ("1", "2") or int(seat) == passive:
            raise ValueError("Group dispatch requires an active seat.")
        plan = plans[int(seat) - 1]
        if (
            not isinstance(review, dict)
            or set(review) != {"ticket", "plan_sha256", "strategy"}
            or review["ticket"] != key_for(plan)
            or review["plan_sha256"] != digest(encode(plan))
            or not compatible(plan, review["strategy"])
        ):
            raise ValueError("Incompatible group dispatch review or opening.")
    if until is None:
        return last
    if type(until) is not int or not 1 <= until <= 1200:
        raise ValueError("Choose a group trial endpoint of at most 1200 seconds.")
    end = round(until * FPS)
    if end <= max(max(p["cutoff"], *(g["end"] for g in p["goals"])) for p in plans):
        raise ValueError("Group trial must extend beyond both openings.")
    return ((end + step - 1) // step) * step


def write_inputs(
    here, plans, defender, result, attacker=None, *, natural_wall=False, escort=None, groups=None
):
    """Keep immutable inputs even if a port or worker fails before join."""
    if natural_wall and (
        defender not in (1, 2) or plans[defender - 1]["race"] != "Terran" or defender == attacker
    ):
        raise ValueError("The natural wall requires a dedicated Terran defender.")
    for i, plan in enumerate(plans, 1):
        write(here / str(i) / "plan.json", plan)
        if groups and str(i) in groups:
            write(here / str(i) / GROUP_TRIAL, dict(groups[str(i)], slot=str(i)))
            if (
                result.get("passive") == 3 - i
                and groups[str(i)]["strategy"] == "Macro"
                and objective(plan) == "hellions"
            ):
                (here / str(i) / HOLD_RAID).touch(exist_ok=False)
                result["hold_raid"] = i
    if groups:
        result["group_dispatch"] = groups
        opening_only = [int(i) for i, review in groups.items() if review["strategy"] == "Pressure"]
        if opening_only:
            result["opening_only"] = sorted(opening_only)
    if defender is not None:
        # Play owns session.json. Only this private worker gets a marker,
        # before its process starts and without changing either plan.
        marker = NATURAL_WALL_TRIAL if natural_wall else WALL_TRIAL
        (here / str(defender) / marker).touch(exist_ok=False)
        result["natural_wall" if natural_wall else "raised_wall"] = defender
    if attacker is not None:
        (here / str(attacker) / NATURAL_BUST_TRIAL).touch(exist_ok=False)
        result["natural_bust"] = attacker
    if escort is not None:
        (here / str(escort) / RAMP_ESCORT_TRIAL).touch(exist_ok=False)
        result["ramp_escort"] = escort


def play(
    root,
    pair,
    attempt,
    passive=0,
    step=4,
    tail=105,
    seed=None,
    host_slot=1,
    orientation=None,
    through=None,
    require_pass=False,
    raised_wall=False,
    natural_bust=False,
    natural_wall=False,
    ramp_escort=False,
    group_dispatch=None,
    group_until=None,
    fixed_seed=False,
):
    if not all(re.fullmatch(r"[a-z0-9-]{1,48}", s) for s in (pair, attempt)):
        raise ValueError("Invalid trial ID.")
    plans = [json.loads((root / "plans" / f"{pair}-{n}.json").read_bytes()) for n in (1, 2)]
    if not re.fullmatch("[0-9a-f]{64}", plans[0]["map_sha256"]):
        raise ValueError("Invalid map digest.")
    data = (root / "maps" / (plans[0]["map_sha256"] + ".s2ma")).read_bytes()
    for i, plan in enumerate(plans):
        match.check(plan, data)
        if plan["against"] != plans[1 - i]["race"]:
            raise ValueError("The pair does not match the recorded races.")
    if (
        step not in (2, 4, 8)
        or host_slot not in (1, 2)
        or passive not in (0, 1, 2)
        or orientation not in {None, "original", "opposite"}
        or (seed is not None and not 0 <= seed <= 0xFFFFFFFF)
        or (fixed_seed and seed is None)
    ):
        raise ValueError("Trial parameters out of range.")
    defender = wall_defender(plans, passive, through, raised_wall, natural_wall=natural_wall)
    attacker = natural_attacker(plans, passive, through, natural_bust)
    escort = ramp_attacker(plans, defender if raised_wall else None, natural_bust, ramp_escort)
    if group_dispatch is not None or group_until is not None:
        if through is not None or defender or attacker:
            raise ValueError("Group dispatch is separate from wall and continuation trials.")
        if group_dispatch is None:
            raise ValueError("A group endpoint requires reviewed seats.")
    profiles = strategies(root, pair, plans, through, passive)
    last = trial_end(plans, passive, step, tail, through)
    if group_dispatch is not None:
        last = group_end(plans, passive, step, last, group_dispatch, group_until)
    spec = match.ReplayMatch(plans[0], data, False)
    exe = client.locate()
    client.verify_binary(exe)
    client.ensure_idle()
    start = time.monotonic()
    stop = Event()
    here = root / "games" / pair / attempt
    here.mkdir(parents=True, exist_ok=False)
    before = client.configuration()
    children = []
    source = checkpoint_worker(here / "source")
    runtime = controller.manifest(queenbot.ROOT, controller.runtime_files(queenbot.ROOT))
    write(here / "runtime.json", runtime)
    result = {
        "pair": pair,
        "attempt": attempt,
        "build": client.SUPPORTED_BUILD,
        "last": last,
        "step": step,
        "passive": passive,
        "seed": seed,
        "host_slot": host_slot,
        "orientation": orientation,
        "normal_fog": True,
        "source": source,
        "controller": controller.fingerprint(source, runtime, step),
        "map": spec.arena,
        "map_sha256": plans[0]["map_sha256"],
        "plans": [digest(encode(p)) for p in plans],
    }
    if fixed_seed:
        result["fixed_seed"] = True
    sides = []
    if through:
        result["continuations"] = [digest(encode(profile)) for profile in profiles]
    write_inputs(
        here,
        plans,
        defender,
        result,
        attacker,
        natural_wall=natural_wall,
        escort=escort,
        groups=group_dispatch,
    )

    def cancelled():
        return (
            stop.is_set()
            or time.monotonic() - start > max(1200, 2 * (through or 0), 2 * (group_until or 0))
            or (root / "stop").exists()
            or (here / "stop").exists()
        )

    def phase(stage):
        result.update(stage=stage, elapsed=round(time.monotonic() - start, 2))
        write(here / "progress.json", result)
        print(pair, attempt, stage, flush=True)

    try:
        with (
            ownership.claim(),
            client.shared_settings(),
            ExitStack() as games,
            ThreadPoolExecutor(max_workers=5) as pool,
            ExitStack() as workers,
        ):
            try:
                phase("Starting isolated workers")
                client.ensure_idle()
                processes = []
                for i, plan in enumerate(plans, 1):
                    folder = here / str(i)
                    if i == passive:
                        processes.append(None)
                    else:
                        processes.append(
                            workers.enter_context(
                                match.worker(
                                    folder,
                                    plan,
                                    pool,
                                    cancelled,
                                    stepped=True,
                                    step=step,
                                    continuation=profiles[i - 1],
                                )
                            )
                        )
                result["discarded_joins"] = []
                result["discarded_spawns"] = []
                mirror = plans[0]["race"] == plans[1]["race"]
                choose_spawn = orientation is not None and not mirror
                # SC2 assigns mixed-race spawns. Retry a bounded number of
                # clean joins without changing the map or switching races.
                for retry in range(8 if choose_spawn else 4):
                    client.ensure_idle()
                    ports = queenbot.local_ports()
                    sides.clear()
                    slots = []
                    barrier = Barrier(2, action=lambda: synchronize(sides))
                    ended = Event()
                    for i, (p, proc) in enumerate(zip(plans, processes, strict=True)):
                        phase(f"Starting client {i + 1}")
                        game = games.enter_context(
                            client.open_client(exe, here, ports[i], spec, cancelled, bot=True)
                        )
                        children.append(game.child)
                        slots.append((game, p["race"]))
                        sides.append(
                            Side(game, proc, step, last, here / str(i + 1), barrier, ended)
                        )
                    phase("Joining")
                    if host_slot == 2:
                        slots.reverse()
                    host = slots[0][0]
                    current_seed = seed
                    if seed is not None and not fixed_seed:
                        current_seed = (seed + retry) % 2**32
                    result["seed"] = current_seed
                    options = {} if seed is None else {"random_seed": current_seed}
                    host.request(
                        "create_game",
                        local_map={"map_data": data},
                        player_setup=[{"type": sc.Participant}] * 2,
                        disable_fog=False,
                        realtime=False,
                        **options,
                    )
                    joins = [
                        pool.submit(match.join, game, race, ports, controller=True, slot=i)
                        for i, (game, race) in enumerate(slots, 1)
                    ]
                    for fut in joins:
                        fut.result()
                    match.verify(slots, spec.arena)
                    result["initial_loops"] = settle(sides, pool)
                    if not stable_join(result["initial_loops"]):
                        result["discarded_joins"].append(result.pop("initial_loops"))
                        phase("Unstable initial clocks")
                        if len(result["discarded_joins"]) >= 4:
                            raise RuntimeError("The two clients could not start in sync.")
                    elif choose_spawn:
                        assigned = initial_orientation(sides, plans[0])
                        if assigned == orientation:
                            break
                        result["discarded_spawns"].append(
                            {
                                "orientation": assigned,
                                "seed": current_seed,
                                "loops": result.pop("initial_loops"),
                            }
                        )
                        phase("Other spawn assigned")
                    else:
                        break
                    # Neither worker has received a player ID, an observation
                    # or permission to issue orders yet. Both are still fresh.
                    games.close()
                    if any(p.poll() is None for p in children) or before != client.configuration():
                        raise RuntimeError("The previous clients did not exit cleanly.")
                else:
                    raise RuntimeError("Could not start in sync at the requested spawn.")
                if orientation and mirror:
                    seat_mirror(sides, plans[0], orientation)
                result["participants"] = [s.game.player for s in sides]
                phase("Playing")
                for side in sides:
                    side.last_change = time.monotonic()
                futures = [pool.submit(s.serve) for s in sides]
                while True:
                    finished, pending = wait(futures, timeout=2, return_when=FIRST_EXCEPTION)
                    for fut in finished:
                        fut.result()
                    if not pending:
                        break
                    if cancelled() or any(time.monotonic() - s.last_change > 75 for s in sides):
                        raise TimeoutError("Stopped or stalled match.")
                    write(
                        here / "clock.json",
                        {
                            "loops": [s.loop for s in sides],
                            "elapsed": round(time.monotonic() - start, 2),
                        },
                    )
                result.update(
                    loops=[s.loop for s in sides],
                    commands=[s.orders for s in sides],
                    finished=any(s.game.status == sc.ended for s in sides),
                )
                stop_errors = {
                    str(i): side.stop_error
                    for i, side in enumerate(sides, 1)
                    if side.stop_error is not None
                }
                if stop_errors:
                    result["stop_errors"] = stop_errors
                phase("Saving")
                raw = host._exchange("save_replay", sc.RequestSaveReplay()).save_replay.data
                if not raw.startswith(b"MPQ") or len(raw) > 16 * 1024 * 1024:
                    raise ValueError("Invalid SC2 recording.")
                (here / "trial.SC2Replay").write_bytes(raw)
                result["recording"] = sha256(raw).hexdigest()
                other = (
                    slots[1][0]._exchange("save_replay", sc.RequestSaveReplay()).save_replay.data
                )
                if not other.startswith(b"MPQ") or len(other) > 16 * 1024 * 1024:
                    raise ValueError("Invalid second recording.")
                (here / "peer.SC2Replay").write_bytes(other)
                result["peer"] = sha256(other).hexdigest()
                result["worker_shutdown"] = drain_workers(processes)
                if stop_errors:
                    result["stage"] = "Worker stop failed"
                    for seat, error in stop_errors.items():
                        write(here / seat / "participant-failure.json", {"stop_error": error})
                        # Popen.__exit__ would flush the failed frame again on Windows.
                        stream = processes[int(seat) - 1].stdin
                        if isinstance(stream, io.BufferedWriter):
                            stream.raw.close()
                    raise RuntimeError(f"Failed to deliver trial stop: {stop_errors}")
                result["stage"] = "Complete"
            except Exception:
                result["trial_error"] = traceback.format_exc()
                raise
            finally:
                stop.set()
    except Exception:
        result["error"] = traceback.format_exc()
        raise
    finally:
        try:
            result["controller_after"] = controller.snapshot(here / "source", queenbot.ROOT, step)
        except OSError:
            # Keep both recordings even if the worker installation disappeared.
            result["controller_after"] = None
        result.update(
            elapsed=round(time.monotonic() - start, 2),
            clients_exited=all(p.poll() is not None for p in children),
            unchanged=before == client.configuration(),
        )
        write(here / "result.json", result)
        print(
            pair,
            attempt,
            result["elapsed"],
            result["clients_exited"],
            result["unchanged"],
            flush=True,
        )
    if not result["clients_exited"] or not result["unchanged"]:
        raise RuntimeError("Check local game cleanup before another trial.")
    score_attempt(here, passive, require_pass)


def score_attempt(here, passive, require_pass):
    """Keep both scores even when the first active participant fails the gate."""
    rejected = []
    for slot in (1, 2):
        if slot == passive:
            continue
        score = assess(here, slot)
        write(here / str(slot) / "score.json", score)
        print(here.parent.name, here.name, slot, score["status"], score["issues"], flush=True)
        if score["status"] != "Passed":
            rejected.append(f"slot {slot}: {score['status']}")
    if require_pass and rejected:
        raise RuntimeError("Trial did not pass: " + ", ".join(rejected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("pair")
    parser.add_argument("attempt")
    parser.add_argument("--passive", choices=(0, 1, 2), type=int, default=0)
    parser.add_argument("--step", type=int, default=4)
    parser.add_argument(
        "--tail",
        type=int,
        default=105,
        help="1–300 seconds after the last opening goal or order (default 105).",
    )
    parser.add_argument(
        "--through",
        type=int,
        help="Test both continuations through this many game seconds. No opening certification.",
    )
    parser.add_argument("--seed", type=int)
    parser.add_argument(
        "--fixed-seed",
        action="store_true",
        help="Keep --seed unchanged on bounded retries for a controlled comparison.",
    )
    parser.add_argument("--group-dispatch", type=json.loads, help="Reviewed trial seats as JSON.")
    parser.add_argument("--group-until", type=int, help="Private group trial endpoint in seconds.")
    wall = parser.add_mutually_exclusive_group()
    wall.add_argument(
        "--raised-wall",
        action="store_true",
        help="Experiment with a reactive Terran ramp wall in a paired TvZ opening. No certification.",
    )
    wall.add_argument(
        "--natural-wall",
        action="store_true",
        help="Experiment with one observed Terran Depot at the natural. No certification.",
    )
    parser.add_argument(
        "--ramp-escort",
        action="store_true",
        help="Keep Lings closer behind the Banes in a private --raised-wall trial.",
    )
    parser.add_argument(
        "--natural-bust",
        action="store_true",
        help="Experiment with a coordinated Ling–Bane attack at the enemy natural. No certification.",
    )
    parser.add_argument(
        "--require-pass", action="store_true", help="Fail unless every active opening passes."
    )
    parser.add_argument("--host-slot", type=int, choices=(1, 2), default=1)
    parser.add_argument(
        "--orientation",
        choices=("original", "opposite"),
        help="First opening's spawn. Mixed races may need up to five joins.",
    )
    args = parser.parse_args()
    play(**vars(args))
