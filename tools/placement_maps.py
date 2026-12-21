"""Offline placement inputs from explicit, trusted local map sources. No downloads."""

import json
import os
import zlib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

import mpyq

from companion.map_depot import DIGEST, MAX_MAP
from companion.opponents.atlas import MAX_BLOCK, read_terrain
from companion.opponents.terrain import Point, Terrain
from companion.opponents.tickets import MAX_PLAN, bounded, digest, encode

MAP_SUFFIXES = (".sc2map", ".s2ma")
# Some non-map depot MPQs exceed the terrain limit. Inspect only their directory.
MAX_SOURCE = 128 * 1024 * 1024
MAX_PACK = 512 * 1024 * 1024
MAX_ENTRIES = 10000


@dataclass(frozen=True)
class Source:
    path: Path
    member: str = ""


@dataclass(frozen=True)
class Reference:
    digest: str
    ticket: str
    name: str = ""

    @classmethod
    def from_ticket(cls, path: Path):
        """Read only the map reference. This does not certify a ticket for play."""
        if _linked(path):
            raise ValueError("Linked ticket")
        plan = json.loads(bounded(path, MAX_PLAN))["plan"]
        return cls(plan["map_sha256"], str(path), plan.get("map_name", ""))


@dataclass(frozen=True)
class Edition:
    """One exact payload or unresolved reference. Treat atlas terrain as read-only."""

    digest: str
    status: str
    sources: tuple[Source, ...] = ()
    aliases: tuple[str, ...] = ()
    tickets: tuple[str, ...] = ()
    starts: tuple[Point, ...] = ()
    geometry: str = ""
    terrain: Terrain | None = None
    detail: str = ""


def _point(obj):
    x, y = map(float, obj.get("Position", "").split(",")[:2])
    return x, y


def _geometry(t, resources):
    # Resource amounts and types distinguish otherwise identical painted grids.
    grid = {
        "width": t.width,
        "height": t.height,
        "bounds": t.bounds,
        "starts": sorted(t.starts),
        "level": t.level,
        "walk": list(t.walk),
        "build": list(t.build),
        "resources": sorted(resources, key=lambda row: (row[:3], str(row[3]))),
    }
    return digest(encode(grid))


def _inspect(key, raw):
    if raw[:4] not in (b"MPQ\x1a", b"MPQ\x1b"):
        return Edition(key, "non-MPQ payload")
    archive = mpyq.MPQArchive(BytesIO(raw), listfile=False)
    if archive.get_hash_table_entry("MapInfo") is None:
        return Edition(key, "non-map MPQ (no MapInfo)")
    if len(raw) > MAX_MAP or sum(b.size for b in archive.block_table) > MAX_BLOCK:
        return Edition(key, "oversize")
    strings = archive.read_file(r"enUS.SC2Data\LocalizedData\GameStrings.txt") or b""
    names = tuple(
        line.split("=", 1)[1]
        for line in strings.decode("utf-8-sig", "replace").splitlines()
        if line.startswith("DocInfo/Name=")
    )
    entry = Edition(key, "missing or oversized Objects", aliases=names)
    objects = archive.read_file("Objects")
    if not objects or len(objects) > 12 * 1024 * 1024:
        return entry
    root = ElementTree.fromstring(objects)
    starts = tuple(_point(obj) for obj in root if obj.get("Type") == "StartLoc")
    entry = replace(entry, starts=starts)
    resources = []
    for obj in root:
        kind = obj.get("UnitType", "")
        if "MineralField" in kind or "Geyser" in kind:
            resources.append((kind, *_point(obj), obj.get("Resources")))
    if not starts or not all(
        any(word in row[0] for row in resources) for word in ("MineralField", "Geyser")
    ):
        return replace(entry, status="non-melee geometry (missing starts or resources)")
    script = archive.read_file("MapScript.galaxy") or b""
    if not all(token in script for token in (b"MeleeInitUnits(", b"MeleeInitResources(")):
        return replace(entry, status="unconfirmed melee script")
    if len(starts) != 2:
        return replace(
            entry,
            status="unsupported multi-start" if len(starts) > 2 else "unsupported single start",
        )
    if archive.get_hash_table_entry("CellAttribute_Pnp") is None:
        return replace(entry, status="unsupported terrain", detail="Missing CellAttribute_Pnp")
    try:
        terrain = read_terrain(key, raw)
    except ValueError as exc:
        return replace(entry, status="unsupported terrain", detail=str(exc))
    try:
        for start in terrain.starts:
            terrain.sector(start)
    except ValueError as exc:
        return replace(entry, status="unsupported sector", detail=str(exc))
    return replace(
        entry, status="supported", terrain=terrain, geometry=_geometry(terrain, resources)
    )


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _discover(root):
    if root.is_file() and not root.name.lower().endswith((*MAP_SUFFIXES, ".zip")):
        return
    if _linked(root) or not root.is_dir():
        yield Source(root)
        return
    errors = []
    for parent, dirs, names in os.walk(root, onerror=errors.append):
        dirs[:] = sorted(
            d
            for d in dirs
            if d.lower() not in {".git", "accounts", "browsercookies", "credentials"}
            and not _linked(Path(parent, d))
        )
        for name in sorted(names):
            if name.lower().endswith((*MAP_SUFFIXES, ".zip")):
                yield Source(Path(parent, name))
    for error in errors:
        yield Source(Path(error.filename))


def _read(source):
    path = source.path
    if _linked(path) or not path.is_file():
        yield source, None, "missing or linked source"
        return
    if path.suffix.lower() != ".zip" and not source.member:
        with path.open("rb") as stream:
            size = os.fstat(stream.fileno()).st_size
            if size > MAX_SOURCE:
                yield source, None, "source limit"
                return
            raw = stream.read(size + 1)
            if len(raw) != size:
                yield source, None, "source changed"
            else:
                yield source, raw, ""
        return
    if path.stat().st_size > MAX_PACK:
        yield source, None, "pack limit"
        return
    with ZipFile(path) as pack:
        if len(pack.infolist()) > MAX_ENTRIES:
            yield source, None, "pack entry limit"
            return
        total = 0
        found = False
        for item in pack.infolist():
            if item.is_dir() or not item.filename.lower().endswith(MAP_SUFFIXES):
                continue
            if source.member and item.filename != source.member:
                continue
            found = True
            member = Source(path, item.filename)
            if item.file_size > MAX_MAP or total + item.file_size > MAX_PACK:
                yield member, None, "member limit"
                continue
            total += item.file_size
            try:
                with pack.open(item) as stream:
                    raw = stream.read(MAX_MAP + 1)
                if len(raw) != item.file_size:
                    raise BadZipFile("Map size mismatch")
            except (BadZipFile, RuntimeError, OSError, EOFError, zlib.error, ValueError) as exc:
                yield member, None, type(exc).__name__
                continue
            yield member, raw, ""
        if source.member and not found:
            yield source, None, "missing member"


def inventory(
    roots: Iterable[Path] = (),
    *,
    sources: Iterable[Source] = (),
    references: Iterable[Reference] = (),
) -> Iterator[Edition]:
    """Scan only supplied roots or exact files. Match references strictly by SHA-256."""
    paths = dict.fromkeys(source for root in roots for source in _discover(root))
    paths.update(dict.fromkeys(sources))
    refs = defaultdict(list)
    for ref in references:
        if not DIGEST.fullmatch(ref.digest):
            raise ValueError("Invalid map digest")
        refs[ref.digest].append(ref)
    entries = {}
    locations = defaultdict(dict)
    for source in paths:
        try:
            for location, raw, error in _read(source):
                if raw is None:
                    yield Edition("", "unreadable", (location,), detail=error)
                    continue
                key = digest(raw)
                locations[key][location] = None
                if key not in entries:
                    try:
                        entries[key] = _inspect(key, raw)
                    except Exception as exc:  # noqa: BLE001 - malformed MPQ must not hide other maps
                        entries[key] = Edition(key, "unreadable", detail=type(exc).__name__)
        except (BadZipFile, OSError, EOFError, ValueError) as exc:
            yield Edition("", "unreadable", (source,), detail=type(exc).__name__)
    for key in sorted(entries.keys() | refs.keys()):
        entry = entries.get(key, Edition(key, "archive unavailable"))
        aliases = set(entry.aliases) | {ref.name for ref in refs[key] if ref.name}
        tickets = {ref.ticket for ref in refs[key]}
        yield replace(
            entry,
            sources=tuple(locations[key]),
            aliases=tuple(sorted(aliases)),
            tickets=tuple(sorted(tickets)),
        )


def spawns(editions: Iterable[Edition], *, unique: bool = True) -> Iterator[tuple[Edition, Point]]:
    """One representative per geometry by default. Never pair unsupported starts."""
    seen = set()
    for entry in editions:
        if entry.terrain is None or (unique and entry.geometry in seen):
            continue
        seen.add(entry.geometry)
        for start in entry.terrain.starts:
            yield entry, start
