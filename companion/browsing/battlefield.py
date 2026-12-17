"""Local replay terrain and the recorded layer of the Watch camera."""

from collections import Counter
from functools import lru_cache
from math import hypot

from PySide6.QtCore import QPointF, QRect, Qt
from PySide6.QtGui import QColor, QPen, QPolygonF

from .. import map_depot, map_preview
from ..model import stamp
from ..opponents.tracker import FPS
from ..play.battle_camera import BattleCamera, scheme
from ..play.ticket_art import line
from ..replay_timeline import LOSS_WINDOW
from .match_data import with_battlefield


@lru_cache(maxsize=3)
def local_terrain(folder, key):
    """Use only the exact edition. The regular hover helper can download on a miss."""
    if not key or not map_depot.DIGEST.fullmatch(key):
        raise ValueError("Missing map digest.")
    path = folder / "map-previews" / f"v1-{key}.png"
    if path.is_file() and (cached := map_preview.cached_preview(path)) and cached.bounds:
        return cached
    from ..play import queenbot
    from ..play.client import SUPPORTED_BUILD
    from ..play.roster import Catalog

    catalog = Catalog(folder, queenbot.PROJECT / "local/replay-opponents", SUPPORTED_BUILD)
    return map_preview.render(catalog.map_data(key))


def prepare(folder, match, archive):
    match = with_battlefield(match, archive)
    try:
        terrain = local_terrain(folder, match.map_hash)
    except Exception:  # noqa: BLE001 - malformed MPQs raise parser-specific exceptions.
        terrain = None
    return match, terrain


def clusters(losses):
    """Combine losses at the same fight, keeping simultaneous distant fights separate."""
    groups = []
    for mark in losses:
        for group in groups:
            if hypot(mark.x - group[0].x, mark.y - group[0].y) <= 10:
                group.append(mark)
                break
        else:
            groups.append([mark])
    return sorted(groups, key=len, reverse=True)


class ReplayCamera(BattleCamera):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(120, 110)
        self.setAccessibleName(
            "Replay battlefield. Drag or use arrows to pan. Scroll to zoom. Home fits the map."
        )
        self.clear()

    def clear(self, message="Loading replay map…"):
        self.empty_message = message
        self.bounds = self.tile = self.field = self.scene = self.drag = None
        self.labels = []
        self.hits.clear()
        self.setToolTip("")
        self.reset()

    def bind(self, match, terrain, art):
        self.clear("No positions recorded in this replay.")
        self.sides = tuple(r.card for r in match.pair)
        self.slots = {s.pid: i for i, s in enumerate(self.sides)}
        self.colors = scheme(self.sides)
        self.art = art
        self.field = match.battlefield
        if not self.field.bounds:
            return
        self.tile = terrain.image if terrain else None
        self.bounds = terrain.bounds if terrain else self.field.bounds

    def seek(self, frame):
        if self.field:
            self.frame = frame
            self.scene = self.field.at(frame)
            self.groups = clusters(self.scene.losses)
            self.update()

    def icon_pack(self, index):
        return self.art[self.sides[index].race]

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.drag is None:
            for rect, tip in self.labels:
                if rect.contains(event.position().toPoint()):
                    self.setToolTip(tip)
                    break

    def paint_markers(self, p, locate, scale, clip):
        self.labels.clear()
        if self.scene is None:
            return
        opening = not self.field.sightings or self.frame < self.field.sightings[0].frame
        for mark in (*self.scene.structures, *self.scene.sightings):
            if mark.role == "structure" and mark.ready and self.zoom < 1.6 and not opening:
                continue
            q = locate(mark)
            if not clip.contains(q):
                continue
            i = self.slots[mark.owner]
            status = "" if mark.ready else " · Under construction"
            if mark.role == "army":
                age = (self.frame - mark.frame) / LOSS_WINDOW
                p.setOpacity(min(1.0, 1.4 * (1 - age)))
                status = " · Seen at " + stamp(mark.frame / FPS)
            radius = 1.85 if mark.role == "base" else 1.1
            r = self.symbol(
                p, mark, q, QColor(self.colors[i]), scale, i, radius=radius, ready=mark.ready
            )
            p.setOpacity(1)
            self.hits.append((q, max(5, r), f"{self.sides[i].player} · {mark.name}{status}"))
        for group in self.groups:
            center = sum((locate(m) for m in group), QPointF()) / len(group)
            if self.rect().contains(center.toPoint()):
                self.annotate(p, center, group)
        if self.tile is None:
            rect = QRect(6, 6, min(self.width() - 12, 208), 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#101b2c"))
            p.drawRoundedRect(rect, 5, 5)
            line(p, rect, "Schematic · Terrain unavailable", 12, "#dbe6f8", False, Qt.AlignCenter)

    def annotate(self, p, center, group):
        n = len(group)
        title = f"{n} loss" if n == 1 else f"{n} losses"
        width = 94 if self.width() > 270 else 44
        if width == 44:
            title = f"×{n}"
        color = QColor("#ff9d8e")
        # Prefer an empty callout beside the fight, trying the opposite side near edges.
        x, y = round(center.x()), round(center.y())
        for dy in (44, -44, 80, -80):
            for sign in (-1, 1):
                left = x + 49 if sign > 0 else x - 49 - width
                rect = QRect(left, y + dy - 15, width, 30)
                if self.rect().contains(rect) and all(
                    not r.intersects(rect) for r, _ in self.labels
                ):
                    break
            else:
                continue
            break
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(color, 2))
            p.drawEllipse(center, 7, 7)
            rect = QRect(x - 8, y - 8, 16, 16)
        if rect.width() == width:
            edge = rect.left() if sign > 0 else rect.right()
            path = QPolygonF([center, QPointF(edge - sign * 14, y + dy), QPointF(edge, y + dy)])
            for shade, weight in ((QColor("#141726"), 4), (color, 1.6)):
                p.setPen(QPen(shade, weight))
                p.drawPolyline(path)
            p.setPen(QPen(color, 1))
            p.setBrush(QColor("#371e29"))
            p.drawRoundedRect(rect, 7, 7)
            line(p, rect, title, 14, "#ffb3a9", True, Qt.AlignCenter)
        details = ["Losses in the last 10 seconds"]
        for side in self.sides:
            counts = Counter(m.name for m in group if m.owner == side.pid)
            if counts:
                details.append(
                    side.player + " · " + ", ".join(f"{n} × {k}" for k, n in counts.items())
                )
        self.labels.append((rect, "\n".join(details)))
