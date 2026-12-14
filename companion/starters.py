"""Reviewed timing sheets bundled with the desktop distribution."""

import json
from pathlib import Path

from .model import BYUN, Build, layout, seed
from .planning.benchmarks import fingerprint
from .planning.profiles import REPLAY_DEFAULTS
from .planning.reference import GAME5_HASH


def starter_openings():
    data = json.loads(Path(__file__).with_name("starters.json").read_text(encoding="utf-8"))
    for entry in data:
        build = Build.model_validate(entry)
        if REPLAY_DEFAULTS.get(fingerprint(build)) != (build.name, build.cutoff):
            raise ValueError("Bundled opening does not match the reviewed cue sequence.")
        layout(build, 6)
        yield build


def missing_from(library):
    """Offer new starters without replacing renamed games, custom cues or saved copies."""
    origins = {(b.origin, b.team) for b in library}
    names = {b.name.casefold() for b in library}
    if any(origin == GAME5_HASH for origin, _ in origins):
        origins.add((BYUN, None))
    return [
        b
        for b in (seed(), *starter_openings())
        if (b.origin, b.team) not in origins and b.name.casefold() not in names
    ]
