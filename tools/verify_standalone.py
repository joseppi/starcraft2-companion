"""Pre-promotion local E2E check simulating a brand-new user from standalone ZIPs."""

from __future__ import annotations

import argparse
import hashlib
import os
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from zipfile import ZipFile

from companion.browsing.extract import read_openings
from companion.map_depot import REVIEWED
from companion.opponents.rules import VERSION as CONTROLLER_VERSION
from companion.opponents.tracker import FPS
from companion.planning.reference import GAME5_HASH
from companion.play import bot_runtime, client, queenbot, replay_match, watch
from companion.version import ZIP_NAME
from tools import bot_worker, bundle, check_map_depot
from tools.notices import ROOT

SECONDS_DEFAULT = 15
HARD_TIMEOUT_SECONDS = 90


def _verify_checksum(archive: Path) -> None:
    checksum_file = Path(f"{archive}.sha256")
    if not archive.is_file() or not checksum_file.is_file():
        raise FileNotFoundError(f"Missing standalone archive or checksum: {archive}")
    expected = checksum_file.read_text(encoding="ascii").strip().split()[0].lower()
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest().lower()
    if actual != expected:
        raise ValueError(f"Checksum mismatch for {archive.name}.")


def smoke_plans(
    map_hash: str, map_name: str, map_bytes: bytes
) -> tuple[replay_match.ReplayMatch, replay_match.ReplayMatch]:
    """Construct validated TvZ Watch Bots plans compatible with the downloaded map."""
    cutoff = round(300 * FPS)
    terran = {
        "version": CONTROLLER_VERSION,
        "replay_sha256": hashlib.sha256(b"standalone-smoke-terran").hexdigest(),
        "pid": 1,
        "map_sha256": map_hash,
        "cutoff": cutoff,
        "release": "5.0.17.98745",
        "race": "Terran",
        "against": "Zerg",
        "style": "Standard",
        "player": "StandaloneTerran",
        "opponent": "StandaloneZerg",
        "map_name": map_name,
        "origin": [30.5, 135.5],
        "other": [137.5, 28.5],
        "swap": False,
        "signs": [-1, -1],
        "opposite_gas": [],
        "main": 100,
        "boosts": [],
        "goals": [
            {
                "op": "build",
                "kind": "SUPPLYDEPOT",
                "start": 380,
                "end": 850,
                "count": 1,
                "producer": 0,
                "tag": 1,
                "site": [35.0, 135.0],
            }
        ],
    }
    zerg = {
        "version": CONTROLLER_VERSION,
        "replay_sha256": hashlib.sha256(b"standalone-smoke-zerg").hexdigest(),
        "pid": 2,
        "map_sha256": map_hash,
        "cutoff": cutoff,
        "release": "5.0.17.98745",
        "race": "Zerg",
        "against": "Terran",
        "style": "Standard",
        "player": "StandaloneZerg",
        "opponent": "StandaloneTerran",
        "map_name": map_name,
        "origin": [137.5, 28.5],
        "other": [30.5, 135.5],
        "swap": False,
        "signs": [-1, -1],
        "opposite_gas": [],
        "injects": [],
        "goals": [
            {
                "kind": "SPAWNINGPOOL",
                "start": 600,
                "end": 1600,
                "count": 1,
                "site": [132.0, 32.0],
            }
        ],
    }
    return (
        replay_match.ReplayMatch(terran, map_bytes, False),
        replay_match.ReplayMatch(zerg, map_bytes, False),
    )


def verify(*, reuse_dist: bool = False, seconds: int = SECONDS_DEFAULT, skip_sc2: bool = False):
    """Run fresh-user verification using standalone ZIPs, live depot download, and SC2."""
    dist = ROOT / "dist"
    app_zip = dist / ZIP_NAME
    worker_zip = dist / bot_runtime.BOT_ZIP_NAME
    if not reuse_dist:
        print("[1/5] Building standalone SC2Companion and BotWorker ZIPs...")
        bundle.build(bundle.VERSION, zip_only=True)
        bot_worker.build(zip_only=True)
    else:
        print("[1/5] Verifying existing standalone ZIP checksums...")
        _verify_checksum(app_zip)
        _verify_checksum(worker_zip)

    with TemporaryDirectory(prefix="sc2-companion-standalone-") as root_name:
        temp = Path(root_name)
        install_dir = temp / "install"
        home = temp / "home"
        smoke_dir = temp / "smoke"
        home.mkdir()

        print("[2/5] Extracting standalone app and BotWorker into isolated profile...")
        with ZipFile(app_zip) as archive:
            bundle.audit_names(archive.namelist())
            archive.extractall(install_dir)
        worker_dir = home / bot_runtime.BOT_FOLDER_NAME
        bot_runtime.safe_extract_zip(worker_zip, worker_dir)

        exe = install_dir / bundle.APP / bundle.EXE
        env = bot_worker.clean_env(home)
        print("[3/5] Running frozen SC2Companion.exe --smoke with stripped PATH...")
        proc = subprocess.run(
            [str(exe), "--smoke", str(smoke_dir)],
            cwd=install_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result_file = smoke_dir / "result.txt"
        status = result_file.read_text(encoding="utf-8") if result_file.is_file() else "missing"
        if proc.returncode or status != "PASS":
            raise RuntimeError(f"Standalone app smoke failed ({proc.returncode}): {status}")
        print(f"OK {exe.name} clean-room --smoke passed.")

        print("[4/5] Fetching live Blizzard depot map into clean SC2_COMPANION_HOME...")
        map_name, map_hash = REVIEWED[GAME5_HASH]
        map_bytes = check_map_depot.fetch_uncached(map_hash)
        dest_map = home / "opponents/maps" / f"{map_hash}.s2ma"
        dest_map.parent.mkdir(parents=True, exist_ok=True)
        dest_map.write_bytes(map_bytes)
        print(f"OK Downloaded {map_name} ({len(map_bytes):,} bytes) to isolated profile.")

        if skip_sc2:
            print("[5/5] Skipped real SC2 launch (--skip-sc2).")
            return

        print("[5/5] Running real Watch Bots SC2 simulation using extracted BotWorker...")
        sc2_exe = client.locate()
        client.verify_binary(sc2_exe)
        saved_home = os.environ.get("SC2_COMPANION_HOME")
        os.environ["SC2_COMPANION_HOME"] = str(home)
        try:
            if bot_runtime.runtime_root() != worker_dir:
                raise RuntimeError(
                    f"Expected isolated worker {worker_dir}, got {bot_runtime.runtime_root()}"
                )
            if replay_match.active_script() != worker_dir / "scripts/replay_bots/player.py":
                raise RuntimeError("Worker script fell back to development tree.")
            if queenbot.active_python() != worker_dir / "runtime/Scripts/python.exe":
                raise RuntimeError("Worker Python fell back to development tree.")

            first, second = smoke_plans(map_hash, map_name, map_bytes)
            match_dir = temp / "watch-match"
            match_dir.mkdir()
            stop = Event()
            started = time.monotonic()
            latest = [0, 0.0]

            def on_clock(game_seconds, speed):
                latest[0] = game_seconds
                latest[1] = speed
                if game_seconds >= seconds or time.monotonic() - started > HARD_TIMEOUT_SECONDS:
                    stop.set()

            result = watch.run(
                first,
                second,
                match_dir,
                lambda msg: print(f"  watch: {msg}"),
                stop.is_set,
                record_only=True,
                on_clock=on_clock,
            )
            if not result.replay.is_file() or result.replay.stat().st_size <= 0:
                raise RuntimeError("Real SC2 match finished without saving a replay.")
            raw = result.replay.read_bytes()
            recordings = read_openings(raw, hashlib.sha256(raw).hexdigest())
            if len(recordings) != 2 or (result.seconds or 0) < seconds:
                raise RuntimeError(
                    f"Unexpected E2E match result: seconds={result.seconds}, "
                    f"recordings={len(recordings)}"
                )
            print(
                f"OK Real SC2 Watch Bots verified ({result.seconds}s at {latest[1]:.1f}x, "
                f"replay {len(raw):,} bytes)."
            )
        finally:
            if saved_home is None:
                os.environ.pop("SC2_COMPANION_HOME", None)
            else:
                os.environ["SC2_COMPANION_HOME"] = saved_home


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reuse-dist",
        action="store_true",
        help="Verify existing dist/*.zip checksums instead of rebuilding both archives.",
    )
    parser.add_argument(
        "--seconds",
        type=int,
        default=SECONDS_DEFAULT,
        help="In-game seconds to simulate in Watch Bots before stopping cleanly.",
    )
    parser.add_argument(
        "--skip-sc2",
        action="store_true",
        help="Run standalone app, BotWorker and depot checks without launching SC2_x64.exe.",
    )
    args = parser.parse_args(argv)
    verify(reuse_dist=args.reuse_dist, seconds=args.seconds, skip_sc2=args.skip_sc2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
