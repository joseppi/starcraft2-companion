"""Render playable terrain and landmarks from the map's own MPQ, off the UI thread."""

import json
import re
from dataclasses import dataclass, replace
from functools import lru_cache
from io import BytesIO
from itertools import combinations
from math import dist, floor, log2
from xml.etree import ElementTree

import mpyq
from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QPolygonF

from . import map_depot

EDGE = 672
ROUTE_LABELS = frozenset({"", "Short", "Typical", "Long", "Varies"})


@dataclass(frozen=True)
class Preview:
    image: QImage
    width: int
    height: int
    spawns: int
    towers: int
    air: str
    # Older annotated PNGs lack the origin needed to project replay coordinates.
    left: int | None = None
    bottom: int | None = None
    ground: str = ""
    natural: str = ""
    third: str = ""

    @property
    def bounds(self):
        if self.left is not None and self.bottom is not None:
            return self.left, self.bottom, self.left + self.width, self.bottom + self.height

    @property
    def size(self):
        # Tertiles of playable area in the 5.0.17 nine-map pool.
        area = self.width * self.height
        return "Small" if area <= 18544 else "Large" if area >= 21904 else "Medium"


def air_distance(starts):
    """Show the possible range for maps with more than two start locations."""
    gaps = [round(dist(a, b)) for a, b in combinations(starts, 2)]
    if not gaps:
        return "—"
    low, high = min(gaps), max(gaps)
    return str(low) if low == high else f"{low}–{high}"


def terrain(info, minimap, objects, *, archive=None):
    width = info.camera_right - info.camera_left
    height = info.camera_top - info.camera_bottom
    if not (16 <= width <= 512 and 16 <= height <= 512):
        raise ValueError("Invalid playable bounds")
    if (
        len(minimap) < 18
        or max(int.from_bytes(minimap[12:14], "little"), int.from_bytes(minimap[14:16], "little"))
        > 2048
    ):
        raise ValueError("Invalid minimap size")
    raw = QImage.fromData(minimap, "TGA")
    if raw.isNull():
        raise ValueError("Map has no readable minimap")
    # SC2 centers playable terrain on a power-of-two canvas. The padding can
    # differ on each axis (10000 Feet is 124×136 inside a 128×256 texture).
    scale = 2 ** floor(log2(min(raw.width() / width, raw.height() / height)))
    w, h = round(width * scale), round(height * scale)
    tile = raw.copy((raw.width() - w) // 2, (raw.height() - h) // 2, w, h)
    detail = None
    if archive is not None:
        from .replay_terrain import detailed_tile

        try:
            detail = detailed_tile(archive, info, tile)
        except Exception:  # noqa: BLE001 - optional MPQ layers may use unsupported compression.
            detail = None
    tile = detail or tile.scaled(
        EDGE, EDGE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )
    image = tile.convertToFormat(QImage.Format.Format_RGB32)
    starts, towers, resources = [], [], []
    for obj in ElementTree.fromstring(objects):
        kind = obj.get("UnitType", "")
        if obj.tag == "ObjectPoint" and obj.get("Type") == "StartLoc":
            feature = "start"
        elif kind == "XelNagaTower":
            feature = "tower"
        elif "MineralField" in kind or "Geyser" in kind:
            feature = "rich" if "Rich" in kind else "gas" if "Geyser" in kind else "mineral"
        else:
            continue
        x, y = map(float, obj.get("Position", "").split(",")[:2])
        x, y = x - info.camera_left, info.camera_top - y
        if not (0 <= x <= width and 0 <= y <= height):
            continue
        if feature == "start":
            starts.append((x, y))
        elif feature == "tower":
            towers.append((x, y))
        else:
            resources.append((feature, x, y))
    if not 2 <= len(starts) <= 16:
        raise ValueError("Missing melee start positions")

    landmarks = Landmarks(width, height, starts, towers, resources)
    measurements = (
        width,
        height,
        len(starts),
        len(towers),
        air_distance(starts),
        info.camera_left,
        info.camera_bottom,
    )
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Lift the very dark in-game minimap while retaining terrain contrast.
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
        p.setOpacity(0.55)
        p.drawImage(0, 0, tile)
        if archive is None:
            p.setOpacity(1)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
            landmarks.paint(p, QRectF(image.rect()))
    if archive is not None:
        return ReplayPreview(image, *measurements, landmarks=landmarks)
    return Preview(image, *measurements)


@dataclass(frozen=True)
class Landmarks:
    width: int
    height: int
    starts: list
    towers: list
    resources: list

    def paint(self, p, area):
        """Use the same map projection for cached previews and sharp zoomable landmarks."""
        scale = max(area.width(), area.height()) / EDGE

        def point(x, y):
            return QPointF(x * area.width() / self.width, y * area.height() / self.height) / scale

        colors = {"mineral": "#74ceff", "gas": "#70ef9b", "rich": "#ffd04e"}
        p.save()
        p.translate(area.topLeft())
        p.scale(scale, scale)
        p.setPen(QPen(QColor("#071220"), 1.6))
        for feature, x, y in self.resources:
            p.setBrush(QColor(colors[feature]))
            r = 5 if feature == "gas" else 4
            p.drawEllipse(point(x, y), r, r)
        for x, y in self.towers:
            center = point(x, y)
            p.setBrush(QColor("#ffa76b"))
            p.setPen(QPen(QColor("#281206"), 3))
            p.drawPolygon(
                QPolygonF(
                    [center + QPointF(dx, dy) for dx, dy in ((0, -13), (11, 0), (0, 13), (-11, 0))]
                )
            )
        for x, y in self.starts:
            center = point(x, y)
            p.setBrush(QColor("#07131e"))
            p.setPen(QPen(QColor("#05121e"), 8))
            p.drawEllipse(center, 16, 16)
            p.setPen(QPen(QColor("#62ffdf"), 4))
            p.drawEllipse(center, 16, 16)
            p.setBrush(Qt.GlobalColor.white)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(center, 5, 5)
        p.restore()


@dataclass(frozen=True, kw_only=True)
class ReplayPreview(Preview):
    landmarks: Landmarks


def route_labels(mpq, spawns):
    from .ladder import distance_label
    from .play.map_routes import boards, routes

    try:
        measured = routes(boards(mpq, spawns))
    except (ValueError, KeyError, TypeError, IndexError, OSError, ElementTree.ParseError):
        return "", "", ""
    return (
        distance_label("ground", (round(leg.tiles) for leg in measured.ground))
        if measured.ground
        else "",
        distance_label("natural", (round(leg.tiles) for leg in measured.natural))
        if measured.natural
        else "",
        distance_label("third", (round(leg.tiles) for leg in measured.third))
        if measured.third
        else "",
    )


def render(data):
    result, mpq = load(data)
    ground, natural, third = route_labels(mpq, result.spawns)
    if ground or natural or third:
        return replace(result, ground=ground, natural=natural, third=third)
    return result


def load(data, *, detailed=False):
    """Return the preview and its validated archive for optional terrain analysis."""
    from sc2reader.objects import MapInfo

    if not data.startswith(b"MPQ\x1a") or len(data) > map_depot.MAX_MAP:
        raise ValueError("Invalid map archive")
    mpq = mpyq.MPQArchive(BytesIO(data), listfile=False)
    if sum(block.size for block in mpq.block_table) > 128 * 1024 * 1024:
        raise ValueError("Oversized map archive")
    info = mpq.read_file("MapInfo")
    objects = mpq.read_file("Objects")
    if not info or not objects or len(objects) > 12 * 1024 * 1024:
        raise ValueError("Missing melee map data")
    tile = mpq.read_file("Minimap.tga") or b""
    return terrain(MapInfo(info), tile, objects, archive=mpq if detailed else None), mpq


def cached_preview(path):
    reader = QImageReader(str(path), b"png")
    if not reader.size().isValid() or max(reader.size().toTuple()) > EDGE:
        return None
    image = reader.read()
    try:
        meta = json.loads(image.text("melee"))
        result = Preview(image, **meta)
        if (
            not image.isNull()
            and all(
                type(value) is int and 16 <= value <= 512 for value in (result.width, result.height)
            )
            and type(result.spawns) is int
            and 2 <= result.spawns <= 16
            and type(result.towers) is int
            and 0 <= result.towers <= 512
            and isinstance(result.air, str)
            and len(result.air) <= 12
            and all(
                v is None or (type(v) is int and 0 <= v <= 1024)
                for v in (result.left, result.bottom)
            )
            and all(v in ROUTE_LABELS for v in (result.ground, result.natural, result.third))
        ):
            return result
    except (ValueError, TypeError):
        return None


@lru_cache(maxsize=24)
def preview(folder, key):
    """Cache only the annotated PNG and its measurements, never a downloaded game archive."""
    if not map_depot.DIGEST.fullmatch(key):
        raise ValueError("Invalid map key")
    path = folder / "map-previews" / f"v1-{key}.png"
    if path.is_file() and (cached := cached_preview(path)):
        return cached
    result = render(map_depot.archive(key))
    meta = {k: v for k, v in vars(result).items() if k != "image"}
    result.image.setText("melee", json.dumps(meta))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        target = QSaveFile(str(path))
        if target.open(QIODevice.OpenModeFlag.WriteOnly) and result.image.save(target, "PNG"):
            target.commit()
    except OSError:
        pass
    return result


def _save_preview_meta(path, result):
    meta = {k: v for k, v in vars(result).items() if k != "image"}
    result.image.setText("melee", json.dumps(meta))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        target = QSaveFile(str(path))
        if target.open(QIODevice.OpenModeFlag.WriteOnly) and result.image.save(target, "PNG"):
            target.commit()
    except OSError:
        pass


def _pool_match(key, title):
    from .ladder import POOL

    def norm(name):
        cleaned = re.sub(r"^\[(?:EWC|ESL|M)\]\s*", "", name.split(" · ")[0], flags=re.IGNORECASE)
        return cleaned.casefold().removesuffix(" le")

    if key:
        for pool_name, edition in POOL.items():
            if edition.digest == key:
                return pool_name
    if title:
        wanted = norm(title)
        for pool_name in POOL:
            if norm(pool_name) == wanted:
                return pool_name
    return ""


def enrich_routes(folder, key, result, title=""):
    if result is None or result.ground:
        return result
    if pool_name := _pool_match(key, title):
        from .ladder import characteristics

        ground, _air, natural, third = characteristics(pool_name)
        return replace(result, ground=ground, natural=natural, third=third)
    if key and (archive := map_depot.cached_archive(key)):
        try:
            _, mpq = load(archive)
        except (ValueError, KeyError, TypeError, OSError):
            return result
        ground, natural, third = route_labels(mpq, result.spawns)
        if ground or natural or third:
            updated = replace(result, ground=ground, natural=natural, third=third)
            if folder:
                _save_preview_meta(folder / "map-previews" / f"v1-{key}.png", updated)
            return updated
    return result
