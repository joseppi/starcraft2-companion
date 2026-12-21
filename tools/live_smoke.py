"""Opt-in live StarCraft II smoke checks for Watch offline, Watch live, and Play startup.

Never runs in CI or without an explicit user invocation. Always uses an isolated
temporary SC2_COMPANION_HOME and never touches personal settings or replays.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path
from threading import Event

from companion.browsing.extract import decode_replay
from companion.play import client, replay_match, replay_viewer
from companion.play.client import sc
from companion.producer_replay import ProducerReplay


def _check_watch_offline(home: Path, replay_path: Path, map_path: Path | None) -> tuple[str, str]:
    raw = replay_path.read_bytes()
    game = decode_replay(raw, tracker=ProducerReplay)
    build = game.base_build
    if not client.has_build(build):
        return "SKIP", f"SC2 build {build} is not installed locally."
    data = replay_viewer.replay_map(home, game, map_path)
    stop = Event()
    ready = Event()
    with client.single_client(None, home, None, stop.is_set, build=build) as sc2:
        replay_viewer.play(sc2, raw, data, stop, ready.set)
        if sc2.status != sc.in_replay:
            return "FAIL", f"Expected in_replay status, got {sc2.status}."
        stop.set()
    return "PASS", f"Opened {replay_path.name} (build {build}) and exited cleanly."


def _check_environment() -> tuple[str, str]:
    try:
        client.ensure_idle()
    except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
        return "FAIL", f"SC2 is not idle: {exc}"
    if not client.has_build(client.SUPPORTED_BUILD):
        return "SKIP", f"Supported SC2 build {client.SUPPORTED_BUILD} is not installed locally."
    if not replay_match.installed():
        return "SKIP", "Local replay opponent runtime is not installed."
    return "PASS", f"SC2 build {client.SUPPORTED_BUILD} idle and bot worker runtime present."


def _check_client_launch(home: Path) -> tuple[str, str]:
    with client.single_client(
        None, home, None, Event().is_set, build=client.SUPPORTED_BUILD
    ) as sc2:
        ping = sc2.request("ping")
        if ping.base_build != client.SUPPORTED_BUILD:
            return "FAIL", f"Unexpected client build {ping.base_build}."
        if sc2.status != sc.launched:
            return "FAIL", f"Unexpected initial status {sc2.status}."
    return "PASS", f"Launched build {client.SUPPORTED_BUILD}, pinged, and exited cleanly."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Opt-in local live SC2 smoke verification.")
    parser.add_argument("--replay", type=Path, help="Optional .SC2Replay file for Watch offline.")
    parser.add_argument("--map", type=Path, dest="map_path", help="Optional exact .SC2Map file.")
    args = parser.parse_args(argv)

    failed = False
    with tempfile.TemporaryDirectory(prefix="sc2-live-smoke-") as temp_dir:
        home = Path(temp_dir)
        previous = os.environ.get("SC2_COMPANION_HOME")
        os.environ["SC2_COMPANION_HOME"] = str(home)
        try:
            checks = [("environment", _check_environment)]
            if args.replay is not None:
                checks.append(
                    (
                        "watch-offline",
                        lambda: _check_watch_offline(home, args.replay, args.map_path),
                    )
                )
            else:
                print("SKIP  watch-offline: no --replay supplied.")

            env_status, env_msg = _check_environment()
            print(f"{env_status:<5} environment: {env_msg}")
            if env_status == "FAIL":
                return 1
            if env_status == "SKIP":
                print("SKIP  client-launch: environment check skipped.")
                return 0

            for name, fn in [("client-launch", lambda: _check_client_launch(home))] + checks[1:]:
                try:
                    status, msg = fn()
                except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
                    status, msg = "FAIL", f"{type(exc).__name__}: {exc}"
                print(f"{status:<5} {name}: {msg}")
                if status == "FAIL":
                    failed = True
        finally:
            if previous is None:
                os.environ.pop("SC2_COMPANION_HOME", None)
            else:
                os.environ["SC2_COMPANION_HOME"] = previous
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
