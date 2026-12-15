"""Render the verified practice map from its local MPQ archive."""

from dataclasses import dataclass
from io import BytesIO
from itertools import combinations
from math import dist, floor, log2
from xml.etree import ElementTree

import mpyq
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from . import map_depot

EDGE = 672


@dataclass(frozen=True)
class Preview:
    image: QImage
    width: int
    height: int
    spawns: int
    towers: int
    air: str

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


def terrain(info, minimap, objects):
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
    tile = tile.scaled(EDGE, EDGE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    image = tile.convertToFormat(QImage.Format_RGB32)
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

    def point(x, y):
        return QPointF(x * image.width() / width, y * image.height() / height)

    colors = {"mineral": "#74ceff", "gas": "#70ef9b", "rich": "#ffd04e"}
    with QPainter(image) as p:
        p.setRenderHint(QPainter.Antialiasing)
        # Lift the very dark in-game minimap while retaining terrain contrast.
        p.setCompositionMode(QPainter.CompositionMode_Screen)
        p.setOpacity(0.55)
        p.drawImage(0, 0, tile)
        p.setOpacity(1)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setPen(QPen(QColor("#071220"), 1.6))
        for feature, x, y in resources:
            p.setBrush(QColor(colors[feature]))
            r = 5 if feature == "gas" else 4
            p.drawEllipse(point(x, y), r, r)
        for x, y in towers:
            center = point(x, y)
            p.setBrush(QColor("#ffa76b"))
            p.setPen(QPen(QColor("#281206"), 3))
            p.drawPolygon(
                QPolygonF(
                    [center + QPointF(dx, dy) for dx, dy in ((0, -13), (11, 0), (0, 13), (-11, 0))]
                )
            )
        for x, y in starts:
            center = point(x, y)
            p.setBrush(QColor("#07131e"))
            p.setPen(QPen(QColor("#05121e"), 8))
            p.drawEllipse(center, 16, 16)
            p.setPen(QPen(QColor("#62ffdf"), 4))
            p.drawEllipse(center, 16, 16)
            p.setBrush(Qt.white)
            p.setPen(Qt.NoPen)
            p.drawEllipse(center, 5, 5)
    return Preview(image, width, height, len(starts), len(towers), air_distance(starts))


def render(data):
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
    return terrain(MapInfo(info), mpq.read_file("Minimap.tga") or b"", objects)
