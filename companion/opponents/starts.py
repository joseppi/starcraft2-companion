"""Small, private start records for preparing adapted openings without the original pack."""

import json

from companion.map_depot import DIGEST

from .tickets import atomic, bounded, encode
from .tracker import STARTS, standard_economy, starting_units


def remember(root, replay, source):
    """Keep only the actual unit IDs for each race, never a path or player names."""
    if not DIGEST.fullmatch(source):
        raise ValueError("Invalid source replay.")
    players, initial = starting_units(replay)
    slots = [
        [pid, p.play_race, {k: sorted(initial[pid][k]) for k in STARTS[p.play_race]}]
        for pid, p in players.items()
    ]
    content = encode([source, replay.map_hash, replay.release_string, slots])
    path = root / "starts" / f"{source}.json"
    try:
        if bounded(path, 8192) == content:
            return
    except (OSError, ValueError):
        pass
    atomic(path, content)


def matches(data, plan):
    source, arena, patch, slots = json.loads(data)
    if (
        source != plan["replay_sha256"]
        or arena != plan["map_sha256"]
        or patch != plan["release"]
        or len(slots) != 2
    ):
        return False
    ids, tags = set(), set()
    for pid, race, units in slots:
        if (
            type(pid) is not int
            or pid in ids
            or race != plan["race" if pid == plan["pid"] else "against"]
            or not standard_economy(race, units)
        ):
            return False
        ids.add(pid)
        mine = {tag for kind in STARTS[race] for tag in units[kind]}
        if not tags.isdisjoint(mine):
            return False
        tags.update(mine)
    return plan["pid"] in ids


def require(catalog, plan):
    """Existing Accurate tickets stay playable even when the start record is absent."""
    source = plan["replay_sha256"]
    if DIGEST.fullmatch(source):
        for root in (catalog.library, catalog.cache):
            try:
                if matches(bounded(root / "starts" / f"{source}.json", 8192), plan):
                    return
            except (OSError, TypeError, AttributeError, KeyError, ValueError):
                continue
    raise ValueError("Adaptive needs both 12-worker starts. Prepare the original replay again.")
