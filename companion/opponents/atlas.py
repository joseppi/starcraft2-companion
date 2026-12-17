"""Read the installed map's neutral objects and approximate its starting ground grids."""

import re
from hashlib import sha256
from io import BytesIO
from math import dist
from struct import unpack_from
from xml.etree import ElementTree

import mpyq
from sc2reader.objects import MapInfo

from companion.map_depot import MAX_MAP

from .terrain import Base, Terrain, around, cells

MAX_BLOCK = 128 * 1024 * 1024


def clusters(points, gap, level):
    """Separate neighboring resource lines by actual elevation and intervening gaps."""
    remaining = set(points)
    while remaining:
        group = [min(remaining)]
        remaining.remove(group[0])
        for p in group:
            local = [q for q in remaining if dist(p, q) <= gap and level(p) == level(q)]
            remaining.difference_update(local)
            group.extend(local)
        yield tuple(sorted(group))


def base_centers(starts, minerals, geysers, level, flat):
    """Find a legal 5x5 center on the resource arc, without assuming reflected symmetry."""
    lines = [g for g in clusters(minerals, 4, level) if 5 <= len(g) <= 10]
    gas = {g: [] for g in lines}
    for pos in geysers:
        neighbors = (
            (min(dist(pos, p) for p in line), line)
            for line in lines
            if level(pos) == level(line[0])
        )
        distance, nearest = min(neighbors, default=(100, None))
        if distance < 9:
            gas[nearest].append(pos)
    for line, wells in gas.items():
        resources = line + tuple(sorted(wells))
        center = tuple(sum(axis) / len(resources) for axis in zip(*resources, strict=True))
        main = next((p for p in starts if dist(p, center) <= 9), None)
        if main is not None:
            if not all(dist(main, q) < 11 for q in line):
                continue
            yield Base(main, line, tuple(wells))
            continue
        candidates = (
            p
            for p in around(center, 5, 9)
            if 3 < dist(p, center) < 9
            and all(6 <= dist(p, m) < 10.5 for m in line)
            and all(7 <= dist(p, g) < 12 for g in wells)
            and flat(p)
            and level(p) == level(line[0])
        )
        site = min(
            candidates,
            key=lambda p: sum(dist(p, resource) for resource in resources),
            default=None,
        )
        if site is not None:
            yield Base(site, line, tuple(wells))


def grids(width, height, bounds, levels, paint):
    left, bottom, right, top = bounds
    walk = bytearray(width * height)
    build = bytearray(width * height)
    for y in range(max(1, bottom), min(height - 1, top)):
        for i in range(y * width + max(1, left), y * width + min(width - 1, right)):
            level = levels[i]
            if (
                level
                and not paint[i]
                and abs(level - levels[i - 1]) < 32
                and abs(level - levels[i + 1]) < 32
                and abs(level - levels[i - width]) < 32
                and abs(level - levels[i + width]) < 32
            ):
                walk[i] = 1
                build[i] = level % 64 == 0
    return walk, build


def approximate(archive):
    """Missing terrain never defaults to a walkable or buildable rectangle."""
    info = MapInfo(archive.read_file("MapInfo"))
    w, h = info.width, info.height
    raw = archive.read_file("t3SyncCliffLevel") or b""
    paint = archive.read_file("CellAttribute_Pnp") or b""
    bounds = (info.camera_left, info.camera_bottom, info.camera_right, info.camera_top)
    if (
        not 16 <= w <= 256
        or not 16 <= h <= 256
        or not 0 <= bounds[0] < bounds[2] <= w
        or not 0 <= bounds[1] < bounds[3] <= h
        or raw[:4] != b"CLIF"
        or len(raw) != 32 + 2 * w * h
        or unpack_from("<II", raw, 8) != (w, h)
        or len(paint) != 4 + w * h
        or int.from_bytes(paint[:4], "little") != 8 * w * h
    ):
        raise ValueError("Missing or unsupported cliff and pathing data on this map.")
    levels = unpack_from(f"<{w * h}H", raw, 32)
    walk, build = grids(w, h, bounds, levels, paint[4:])
    objects = archive.read_file("Objects")
    if not objects or len(objects) > 12 * 1024 * 1024:
        raise ValueError("Missing or oversized object list.")
    starts, minerals, gas = [], [], []
    rich_geysers = set()

    def level(p):
        return levels[int(p[1]) * w + int(p[0])]

    def block(p, width, height, pathing=True):
        for x, y in cells(p, width, height):
            if 0 <= x < w and 0 <= y < h:
                build[y * w + x] = 0
                if pathing:
                    walk[y * w + x] = 0

    for obj in ElementTree.fromstring(objects):
        kind = obj.get("UnitType", "")
        spawn = obj.get("Type") == "StartLoc"
        if not (spawn or kind):
            continue
        x, y = map(float, obj.get("Position", "").split(",")[:2])
        p = x, y
        if not (0 <= x < w and 0 <= y < h):
            raise ValueError("Object outside the selected map.")
        if spawn:
            starts.append(p)
        elif "MineralField" in kind:
            block(p, 2, 1)
            if "450" not in kind and float(obj.get("Resources", 1500)) > 100:
                minerals.append(p)
        elif "Geyser" in kind:
            gas.append(p)
            if kind == "RichVespeneGeyser":
                rich_geysers.add(p)
            block(p, 3, 3)
        elif "Unbuildable" in kind:
            block(p, 2, 2, pathing=False)
        elif "Destructible" in kind or kind.startswith(
            ("Collapsible", "XelNaga", "Rocks", "Debris")
        ):
            shape = re.search(r"([246])x([246])", kind)
            if shape:
                block(p, int(shape[1]), int(shape[2]))
            elif "Huge" in kind:
                block(p, 6, 6)
            else:
                block(p, 2, 2)
    if len(starts) != 2 or not (8 <= len(minerals) <= 512 and 2 <= len(gas) <= 128):
        raise ValueError("Adaptive needs two start locations and known mineral and gas sites.")

    def flat(p):
        return all(
            0 <= x < w and 0 <= y < h and build[y * w + x] and levels[y * w + x] == level(p)
            for x, y in cells(p, 5)
        )

    bases = tuple(base_centers(starts, minerals, gas, level, flat))
    # Only use slopes present in the map. Some maps have no ramp at the main.
    sloped = [(i % w + 0.5, i // w + 0.5) for i, z in enumerate(levels) if z % 64 and walk[i]]
    if len(sloped) > 4096:
        raise ValueError("Unsupported ramp layout.")
    ramps = []
    for group in clusters(sloped, 1.5, lambda p: level(p) // 64):
        if len(group) >= 3:
            top = max(level(p) for p in group)
            edge = [p for p in group if level(p) == top]
            ramps.append(tuple(sum(axis) / len(edge) for axis in zip(*edge, strict=True)))
    return Terrain(
        w,
        h,
        bytes(walk),
        bytes(build),
        levels,
        tuple(starts),
        bases,
        tuple(ramps),
        tuple(minerals),
        tuple(gas),
        bounds,
        rich_geysers=frozenset(rich_geysers),
    )


def read_terrain(key, data):
    if not data or len(data) > MAX_MAP or sha256(data).hexdigest() != key:
        raise ValueError("The installed map is missing or has changed.")
    try:
        archive = mpyq.MPQArchive(BytesIO(data), listfile=False)
        if sum(b.size for b in archive.block_table) > MAX_BLOCK:
            raise ValueError("Oversized map archive.")
        return approximate(archive)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Cannot read terrain from the selected map.") from exc
