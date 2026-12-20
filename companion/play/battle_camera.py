"""Project observed units on the same terrain used by the drawing board."""

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF

from companion.map_camera import MapCamera

from . import shared
from .ticket_art import line

TEAMS = {"Terran": "#70bdff", "Zerg": "#ff747c", "Protoss": "#ffcf63"}
MUTED = "#a3b6cd"


def scheme(sides):
    first, other = (TEAMS[s.race] for s in sides)
    return first, other if first != other else "#55e3c9"


class BattleCamera(MapCamera):
    """Project world positions with Y increasing upward."""

    def __init__(self):
        super().__init__()
        self.hits = []

    def mouseMoveEvent(self, event):
        if self.drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            return super().mouseMoveEvent(event)
        self.setToolTip(
            next(
                (
                    msg
                    for pos, r, msg in reversed(self.hits)
                    if (pos - event.position()).manhattanLength() < r * 1.6
                ),
                "",
            )
        )

    def paintEvent(self, event):
        self.hits.clear()
        with QPainter(self) as p:
            area = self.paint_terrain(p)
            if not area.isValid():
                line(
                    p,
                    self.rect(),
                    self.empty_message,
                    16,
                    MUTED,
                    True,
                    Qt.AlignmentFlag.AlignCenter,
                )
                return
            x0, _y0, x1, y1 = self.bounds
            scale = area.width() / (x1 - x0)
            clip = QRectF(self.rect()).adjusted(-32, -32, 32, 32)

            def locate(u):
                return QPointF(area.left() + (u.x - x0) * scale, area.top() + (y1 - u.y) * scale)

            self.paint_markers(p, locate, scale, clip)

    def symbol(self, p, u, q, color, scale, index, *, radius, ready, flying=False):
        worker = u.role == "worker"
        aerial = flying or u.role == "scout"
        structure = u.role in {"base", "structure", "production"}
        r = min(40, max(2.2 if worker else 3.8, scale * radius))
        if u.role == "army":
            r = max(r, 4.2)
        square = QRectF(q.x() - r, q.y() - r, r * 2, r * 2)
        p.setPen(QPen(QColor("#030b14"), 1 if worker else 1.6))
        p.setBrush(color)
        if structure:
            pen = QPen(color, 2.0 if u.role == "base" else 1.4)
            if not ready:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor("#101b2c"))
            p.drawRoundedRect(square, 3, 3)
            if u.role in {"base", "production"} and ready:
                p.fillRect(square.adjusted(r * 0.45, r * 0.45, -r * 0.45, -r * 0.45), color)
        elif aerial:
            p.drawPolygon(
                QPolygonF(
                    [
                        q + QPointF(x * r, y * r)
                        for x, y in ((0, -1.3), (1.2, 0), (0, 1.3), (-1.2, 0))
                    ]
                )
            )
        else:
            p.drawEllipse(square)
        # As the player zooms in, resolve supply, defense and tech buildings
        # as well as producers. Keep workers small until their icons fit.
        if self.zoom >= 2 and r >= (12 if worker or structure else 9):
            size = min(66, round(r * 2))
            icon = QRect(round(q.x() - size / 2), round(q.y() - size / 2), size, size)
            shared.paint_icon(p, self.icon_pack(index), icon, u.name)
        return r
