"""Build the offline Discover catalog from verified public games, without player profiles."""

import argparse
import gzip
import hashlib
import shutil
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from companion.discovery import EVENTS, MAX_ARCHIVE, cached, sync
from companion.imports import MAX_REPLAY, decode_replay, replay_builds
from companion.planning.benchmarks import fingerprint, observed
from companion.planning.profiles import PROFILES, TANK_DROP
from companion.replay_store import BUNDLED, REVIEWED_NAME, ReplayStore
from companion.starters import starter_openings
from tools.replay_references import checked


def tournament_openings(files):
    """Reuse the app's manifest checks, roster validation and opening extraction."""
    with TemporaryDirectory() as root:
        # sync() writes verified map references next to the Discover directory.
        folder = Path(root) / "discover"
        store = ReplayStore(folder)
        (folder / "files").mkdir()
        for key, event in EVENTS.items():
            limit = MAX_ARCHIVE if event.archive else MAX_REPLAY
            for digest in event.files.values():
                if not cached(files / digest, digest, limit):
                    raise ValueError(f"Missing or changed tournament file: {digest}")
                shutil.copyfile(files / digest, folder / "files" / digest)
            count, skipped = sync(folder, key, lambda _: None, lambda: None)
            print(f"{key}  {count} openings, {skipped} unreadable", flush=True)
            with closing(store.connect()) as db:
                rows = db.execute(
                    "SELECT id FROM openings WHERE event=? ORDER BY origin, team", (key,)
                )
                for (row_id,) in rows:
                    yield store.load(row_id)


def reviewed_openings(seen):
    # Tank Drop is a Discover exercise, separate from the optional starter pack.
    reviewed = {(b.origin, b.team): fingerprint(b) for b in starter_openings()}
    origin, team, _ = PROFILES[TANK_DROP]
    reviewed[origin, team] = TANK_DROP
    for (origin, team), signature in reviewed.items():
        if (origin, team) in seen:
            continue
        data = checked(origin).read_bytes()
        (build,) = [b for b in replay_builds(decode_replay(data), data) if b.team == team]
        if fingerprint(build) != signature:
            raise ValueError(f"Unexpected cue sequence for {origin}")
        build.creator = REVIEWED_NAME
        yield build


def export(openings, path):
    seen = set()
    events = set()
    with TemporaryDirectory(dir=path.parent) as temp:
        output = Path(temp) / path.name
        with (
            output.open("wb") as file,
            gzip.GzipFile(filename="", fileobj=file, mode="wb", mtime=0) as stream,
        ):
            for collection in (openings, reviewed_openings(seen)):
                for build in collection:
                    identity = (build.origin, build.team)
                    if (
                        identity in seen
                        or not observed(build)
                        or build.track.ready is None
                        or not build.track.producers
                    ):
                        raise ValueError(f"Duplicate or invalid opening {identity}")
                    seen.add(identity)
                    events.add(build.creator)
                    payload = build.model_dump_json(exclude={"imported"}, exclude_defaults=True)
                    stream.write(payload.encode("utf-8") + b"\n")
        if events != {event.name for event in EVENTS.values()} | {REVIEWED_NAME}:
            raise ValueError("Missing or unexpected event")
        output.replace(path)
    print(f"Exported {len(seen)} openings to {path}")
    print(f"Review before updating BUNDLED_SHA256: {hashlib.sha256(path.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=Path, required=True, help="Local tournament file cache")
    export(tournament_openings(parser.parse_args().files), BUNDLED)
