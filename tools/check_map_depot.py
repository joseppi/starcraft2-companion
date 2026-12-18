"""Verify live Blizzard map depot downloads without falling back to local Battle.net cache."""

from __future__ import annotations

import argparse
import os
import time
from hashlib import sha256

from companion.ladder import LADDER
from companion.map_depot import DIGEST, MAX_MAP, REVIEWED, archive
from companion.planning.reference import GAME5_HASH


def default_targets() -> list[tuple[str, str]]:
    """Select one historical reviewed map and one current ladder map."""
    reviewed_name, reviewed_hash = REVIEWED[GAME5_HASH]
    ladder_name, ladder_hash = next(iter(LADDER.items()))
    return [(reviewed_name, reviewed_hash), (ladder_name, ladder_hash)]


def fetch_uncached(key: str, *, transport=None) -> bytes:
    """Download map bytes directly from Blizzard's depot, bypassing PROGRAMDATA cache."""
    if not DIGEST.fullmatch(key):
        raise ValueError(f"Invalid map digest: {key}")
    saved = os.environ.pop("PROGRAMDATA", None)
    try:
        data = archive(key, transport=transport)
    finally:
        if saved is not None:
            os.environ["PROGRAMDATA"] = saved
    if not 0 < len(data) <= MAX_MAP or not data.startswith(b"MPQ\x1a"):
        raise ValueError(f"Unexpected .s2ma payload for {key}.")
    if sha256(data).hexdigest() != key:
        raise ValueError(f"Checksum mismatch for {key}.")
    return data


def verify_targets(targets: list[tuple[str, str]], *, transport=None) -> None:
    """Download and verify each (label, sha256) pair, printing one summary line per map."""
    for label, key in targets:
        started = time.monotonic()
        data = fetch_uncached(key, transport=transport)
        elapsed = time.monotonic() - started
        print(f"OK {label} ({key[:12]}): {len(data):,} bytes in {elapsed:.2f}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hash",
        dest="hashes",
        action="append",
        help="Optional 64-char SHA-256 map digest to verify instead of defaults.",
    )
    args = parser.parse_args(argv)
    targets = (
        [(digest[:12], digest) for digest in args.hashes] if args.hashes else default_targets()
    )
    verify_targets(targets)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
