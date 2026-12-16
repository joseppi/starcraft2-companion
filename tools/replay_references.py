"""Collect the known test games from local replay files and approved tournament packs."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from zipfile import ZipFile

from companion.discovery import EVENTS, MAX_ARCHIVE, cached
from companion.imports import MAX_REPLAY, decode_replay
from companion.planning.profiles import PROFILES
from companion.planning.reference import GAME5_HASH

ROOT = Path(__file__).resolve().parents[1]
FOLDER = Path(os.environ.get("SC2_REFERENCE_REPLAYS", ROOT / "replays/reference")).resolve()
# Both perspectives matter in the mirror. The reviewed profiles have a cancellation
# but no completed producer destroyed in their inspection window.
SITE_DELTA = "2104ffaf9a709714e8ced501275390bbdab1416002b2b98dd9414b091859f3d5"
RAINFALL = "ac66bde338006f83d9263d2c13690d58f6d48efb901e7524d2828bb6953e83e2"
PLAYERS = {
    GAME5_HASH: (1,),
    **{digest: (pid,) for digest, pid, _ in PROFILES.values() if digest},
    SITE_DELTA: (1, 2),
    RAINFALL: (1,),
}


def path_for(digest, folder=FOLDER):
    return folder / f"{digest}.SC2Replay"


def checked(digest, folder=FOLDER):
    path = path_for(digest, folder)
    if not cached(path, digest, MAX_REPLAY):
        raise ValueError(f"Missing or changed replay: {path}")
    return path


def local_games(folders):
    packs = {h for event in EVENTS.values() if event.archive for h in event.files.values()}
    for root in folders:
        for path in sorted(root.iterdir()) if root.is_dir() else ():
            if not path.is_file():
                continue
            # Discover caches downloads under their digest without an extension.
            if path.suffix.lower() == ".sc2replay" or path.name in PLAYERS:
                if path.stat().st_size <= MAX_REPLAY:
                    yield path.read_bytes()
            elif path.suffix.lower() == ".zip" or path.name in packs:
                if path.stat().st_size > MAX_ARCHIVE:
                    continue
                with path.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() not in packs:
                        continue
                with ZipFile(path) as archive:
                    for member in archive.infolist():
                        if (
                            member.filename.lower().endswith(".sc2replay")
                            and member.file_size <= MAX_REPLAY
                        ):
                            yield archive.read(member)


def collect(sources, folder=FOLDER):
    remaining = set(PLAYERS)
    for digest in PLAYERS:
        if path_for(digest, folder).exists():
            checked(digest, folder)
            remaining.remove(digest)
    if remaining:
        for raw in local_games(sources):
            digest = hashlib.sha256(raw).hexdigest()
            if digest not in remaining:
                continue
            folder.mkdir(parents=True, exist_ok=True)
            with path_for(digest, folder).open("xb") as out:
                out.write(raw)
            remaining.remove(digest)
            if not remaining:
                break
    return sorted(remaining)


def inventory():
    for digest, ids in PLAYERS.items():
        path = checked(digest)
        game = decode_replay(path.read_bytes())
        players = {p.pid: p for p in game.players}
        if any(pid not in players or players[pid].play_race != "Terran" for pid in ids):
            raise ValueError(f"Unverified player slot in {path}")
        yield {
            "sha256": digest,
            "map": game.map_name,
            "patch": game.release_string,
            "players": {pid: p.name for pid, p in players.items()},
            "inspect": ids,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("collect", "check"))
    parser.add_argument("folders", type=Path, nargs="*", help="Local source directories")
    args = parser.parse_args()
    if args.action == "collect":
        sources = args.folders or [
            ROOT / "build/inspection",
            ROOT / "replays/tournaments",
            ROOT / "build/discover",
        ]
        if missing := collect(sources):
            parser.exit(1, "Missing replay digests:\n" + "\n".join(missing) + "\n")
    items = list(inventory())
    if args.action == "collect":
        (FOLDER / "index.json").write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
    print(
        f"{len(items)} verified games, {sum(map(len, PLAYERS.values()))} player tracks in {FOLDER}"
    )


if __name__ == "__main__":
    main()
