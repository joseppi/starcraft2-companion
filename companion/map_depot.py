"""Read verified practice maps from the local SC2 cache."""

import os
import re
from hashlib import sha256
from pathlib import Path

# Reviewed replay digest → map digest. Tournament editions sometimes share a name.
REVIEWED = {
    "ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076": (
        "King Sejong Station LE",
        "f3614abb9f664e3a1840065e8fde7f94e170bc75a2bd1630e12e3b60085146a7",
    ),
}

LADDER = {
    "At Eternity's Edge LE": "d340aff4e6cefd978986f38f8a01d63e7b87e56ca764db706a418d97a4113b34",
    "Blackrock LE": "8d36855e0556dfcb38f59b9d7c24c9a959c001a215030d3c8150ad9ea391bfe6",
    "Fear and Faith LE": "5f3d3d8f928d06222c2f31028ebf47e2d9124e6222188a259267e3d9851d7e04",
    "Lockdown LE": "c344272e2067890edc8a888e53cbdb52e5186eae953e6891365ee66eb87c37a9",
    "Old Sun Temple LE": "7ed558024c008d5ec29e275a93f9210e1c2c9a2aac1344081bf374dd7ec86eb4",
    "Rainfall LE": "a697c6346cf091c062a1c3bb0eebd3b5a63d1b4517a8b1e38b9ea20b6804888b",
    "Rorschach LE": "b78623123c7394482d190cc33414844ff7b2fca34e803447a75bf01316ac4c9c",
    "Sanctuary III LE": "de8717e3aff6ad5e5a716714e3c70f22f3432a0d9f01b6cfaea09e3acb4e0071",
    "Washout LE": "985f80ae0a5f0cb0b9ac9da63325732e4b5a192fe28979f4b2fa3295418a89fd",
}

MAX_MAP = 24 * 1024 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")


def cache_file(key):
    if not DIGEST.fullmatch(key):
        raise ValueError("Invalid map digest.")
    if base := os.environ.get("PROGRAMDATA"):
        cache = Path(base) / "Blizzard Entertainment" / "Battle.net" / "Cache"
        return cache / key[:2] / key[2:4] / f"{key}.s2ma"


def cached_archive(key):
    """Read verified local bytes only. Offline practice must never fetch a map."""
    if path := cache_file(key):
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_MAP + 1)
            if len(data) <= MAX_MAP and sha256(data).hexdigest() == key:
                return data
        except OSError:
            pass
