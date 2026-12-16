"""Identify both spawns and the matching resource sites on a replay's exact map."""

from hashlib import sha256
from io import BytesIO
from math import dist
from xml.etree import ElementTree

import mpyq

from companion.map_depot import MAX_MAP, cached_archive


def layout(opening, objects):
    """Resolve rotation or reflection from the actual neutral geysers on this map."""

    def xy(o):
        x, y = map(float, o.get("Position", "").split(",")[:2])
        if not (0 <= x <= 512 and 0 <= y <= 512):
            raise ValueError("Invalid map coordinate")
        return (x, y)

    origin = tuple(opening["origin"])
    starts = [xy(o) for o in objects if o.get("Type") == "StartLoc"]
    if len(starts) > 2:
        raise ValueError(
            f"This map has {len(starts)} starting positions. Replay bots need a two-start map. "
            "You can still study both openings in Library."
        )
    if len(starts) != 2 or len(set(starts)) != 2 or origin not in starts:
        raise ValueError("Expected two starting positions including the replay main")
    other = next(p for p in starts if p != origin)
    resources = {
        xy(o): "Geyser" in o.get("UnitType", "")
        for o in objects
        if any(n in o.get("UnitType", "") for n in ("Geyser", "MineralField"))
    }
    gases = [p for p, v in resources.items() if v]
    if not 2 <= len(gases) <= 256:
        raise ValueError("Unexpected map geysers")

    def transform(p, orientation):
        swap, horizontal, vertical = orientation
        x, y = p[0] - origin[0], p[1] - origin[1]
        if swap:
            x, y = y, x
        return other[0] + horizontal * x, other[1] + vertical * y

    def score(orientation):
        return sum(min(4, min(dist(transform(p, orientation), q) for q in gases)) for p in gases)

    options = [(False, -1, -1), (True, -1, -1), (True, 1, 1), (False, 1, -1), (False, -1, 1)]
    orientation = min(options, key=score)
    if score(orientation) >= len(gases) * 2 or dist(transform(other, orientation), origin) >= 4:
        raise ValueError("Cannot verify the opposite layout")
    matches = sum(transform(p, orientation) in resources for p in resources)
    pairs = []
    for row in opening["goals"]:
        if row["kind"] not in {"EXTRACTOR", "REFINERY", "ASSIMILATOR"}:
            continue
        p = tuple(row["site"])
        if any(previous == p for previous, _ in pairs):
            raise ValueError(
                f"Repeated {row['kind'].title()} on the same geyser. "
                "Choose a shorter opening with distinct gas sites."
            )
        expected = transform(p, orientation)
        target = min(gases, key=lambda q: dist(q, expected))
        if p not in gases or dist(expected, target) >= 2.8 or any(target == q for _, q in pairs):
            raise ValueError("Cannot identify a distinct opposite geyser for each gas building.")
        pairs.append((p, target))
    return {
        "other": other,
        "swap": orientation[0],
        "signs": orientation[1:],
        "opposite_gas": pairs,
        "resource_match": [matches, len(resources)],
    }


def map_layout(opening, map_data=None):
    """Resolve the two spawns and gas positions on this exact map edition."""
    digest = opening["map_sha256"]
    if map_data is None:
        map_data = cached_archive(digest)
    if not map_data or len(map_data) > MAX_MAP or sha256(map_data).hexdigest() != digest:
        raise ValueError("Supply the local map edition matching this replay")
    archive = mpyq.MPQArchive(BytesIO(map_data), listfile=False)
    if sum(b.size for b in archive.block_table) > 128 * 1024 * 1024:
        raise ValueError("Oversized map archive")
    objects = archive.read_file("Objects")
    if not objects or len(objects) > 12 * 1024 * 1024:
        raise ValueError("Missing or oversized map layout")
    return layout(opening, ElementTree.fromstring(objects))
