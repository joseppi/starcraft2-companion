"""Map route overlays and their corresponding travel estimates in Custom Match."""

from statistics import median
from typing import NamedTuple

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from companion.ladder import map_medians
from companion.map_preview import EDGE
from companion.model import stamp
from companion.opponents.tracker import FPS
from companion.widgets import art_scale

from .map_routes import AIR, GROUND, examples, expansion_note, route_length, span
from .ticket_art import font, image_at, line

GOLD = "#ffca72"
BLUE = "#85dcff"
INK = "#091320"
WORKER_SPEED = 3.9375


class Reading(NamedTuple):
    label: str
    unit: str
    distance: str
    time: str
    caption: str


def stroke(painter, path, color, width, dashed):
    pen = QPen(
        QColor(INK),
        width + 2.2,
        Qt.PenStyle.SolidLine,
        Qt.PenCapStyle.RoundCap,
        Qt.PenJoinStyle.RoundJoin,
    )
    painter.setPen(pen)
    painter.drawPath(path)
    pen.setWidthF(width)
    pen.setColor(QColor(color))
    if dashed:
        pen.setDashPattern([2.5, 2.1])
    painter.setPen(pen)
    painter.drawPath(path)


def plot(painter, rect, bounds, groups, expand):
    """Project world coordinates onto the fitted image, excluding letterboxing."""
    left, bottom, right, top = bounds

    def project(p):
        return QPointF(
            rect.x() + (p[0] - left) * rect.width() / (right - left),
            rect.y() + (top - p[1]) * rect.height() / (top - bottom),
        )

    scale = max(0.82, min(rect.width(), rect.height()) / 360)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Leave the original spawn rings visible above both paths.
    clip = QPainterPath()
    clip.addRect(QRectF(rect))
    radius = 18 * max(rect.width(), rect.height()) / EDGE
    starts = [leg.path[0] for leg in groups[0]] if expand else groups[1][0].path
    for start in starts:
        clip.addEllipse(project(start), radius, radius)
    painter.setClipPath(clip)
    markers = []
    for i, legs in enumerate(groups):
        color = (GOLD, BLUE)[i]
        # With four starts the rows give the full range. Trace just one linked pair.
        for leg in legs if expand else legs[:1]:
            points = [project(xy) for xy in leg.path]
            path = QPainterPath(points[0])
            for point in points[1:]:
                path.lineTo(point)
            stroke(painter, path, color, 2.8 * scale, bool(i and not expand))
            if expand:
                markers.append((points[-1], color, i + 2))
    for pos, color, number in markers:
        painter.setBrush(QColor(INK))
        painter.setPen(QPen(QColor(color), 1.6 * scale))
        painter.drawEllipse(pos, 10 * scale, 10 * scale)
        painter.setFont(font(round(13 * scale), True))
        painter.drawText(
            QRectF(pos.x() - 12 * scale, pos.y() - 12 * scale, 24 * scale, 24 * scale),
            Qt.AlignmentFlag.AlignCenter,
            str(number),
        )


def comparison(routes, walk, fly, opening):
    if len(routes.ground) > 1:
        return "4 starts  ·  Shortest pair shown"
    ground, air = routes.ground[0].tiles, routes.air[0].tiles
    shortcut = round(100 * (1 - air / ground))
    length = route_length(routes.ground, "ground") or "Typical"
    army = dict(opening.army) if opening else {}
    if army.get(walk) and army.get(fly) and fly in ("Medivac", "Warp Prism"):
        saved = round(ground / GROUND[walk]) - round(air / AIR[fly])
        if saved > 0:
            return f"{length} walk  ·  Drop saves ≈{saved}s"
    if shortcut > 0:
        return f"{length} walk  ·  {shortcut}% shorter by air"
    return "Similar ground and air distances"


class RouteSummary(QWidget):
    def __init__(self, terrain, controls, main, expand):
        super().__init__()
        self.terrain = terrain
        self.controls = controls
        self.main = main
        self.expand = expand
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("background:transparent;")
        self.setAccessibleName("Map travel estimates")
        expand.toggled.connect(self.refresh)
        self.clear()

    def clear(self):
        self.info = self.routes = self.opening = None
        self.rows = []
        self.groups = ()
        self.setAccessibleDescription("")
        self.setToolTip("")
        self.hide()
        self.controls.hide()

    def bind(self, info, routes, opening, art):
        self.info, self.routes = info, routes
        self.opening, self.art = opening, art
        self.controls.setVisible(bool(routes and routes.third))
        if not routes or not routes.third:
            self.main.setChecked(True)
        self.refresh()
        self.show()

    def refresh(self):
        if not self.info:
            return
        routes = self.routes
        walk, fly, worker = examples(self.opening)
        self.race = self.opening.race if self.opening else "Terran"
        self.rows = []
        self.groups = ()
        if not routes:
            self.note = f"{self.info.spawns} starts  ·  {self.info.air} tiles by air"
            tip = "Ground route unavailable. Direct distances use the start markers."
        else:
            expand = self.expand.isChecked()
            if expand:
                self.groups = routes.natural, routes.third
                labels = ("Main → natural", "Natural → third")
                units = (worker, worker)
                speeds = (WORKER_SPEED, WORKER_SPEED)
                self.note = expansion_note(routes, worker)
                tip = "Estimated worker travel to a natural (2) and one possible third (3) at each start."
                tip += (
                    f"\nLadder median · {median(map_medians('natural'))} tiles to the natural, "
                    f"then {median(map_medians('third'))} to the third."
                )
            else:
                self.groups = routes.ground, routes.air
                labels = ("Ground", "Air")
                units = (walk, fly)
                speeds = (GROUND[walk], AIR[fly])
                self.note = comparison(routes, walk, fly, self.opening)
                tip = "Main-to-main travel using units in your opening when available."
                if self.info.spawns > 2:
                    tip += " Times cover every spawn pair. Both lines show the pair with the shortest walk."
                else:
                    tip += (
                        f"\nLadder median · {median(map_medians('ground'))} tiles by ground, "
                        f"{median(map_medians('air'))} by air."
                    )
            arrivals = []
            army = dict(self.opening.army) if self.opening else {}
            start = self.opening.counted_at / FPS if self.opening else 0
            for label, unit, speed, legs in zip(labels, units, speeds, self.groups, strict=True):
                tiles = span(leg.tiles for leg in legs)
                time = span(leg.tiles / speed for leg in legs)
                caption = label if expand else unit
                if not expand and not army.get(unit):
                    caption = f"e.g. {unit}"
                elif not expand and start and len(legs) == 1:
                    arrivals.append(f"{unit} ≈{stamp(start + round(legs[0].tiles / speed))}")
                self.rows.append(Reading(label, unit, f"{tiles} tiles", f"≈{time}s", caption))
            if arrivals:
                tip += f"\nIf leaving at {stamp(start)} → " + ", ".join(arrivals) + "."
            tip += "\nShort and long compare the current 1v1 melee maps."
            tip += "\nEstimates use base speeds and starting terrain."
            tip += "\nBoosts, upgrades, creep, traffic and loading can change these times."
        details = "\n".join(
            "  ·  ".join(
                (
                    row.label,
                    row.unit if self.expand.isChecked() else row.caption,
                    row.distance,
                    row.time,
                )
            )
            for row in self.rows
        )
        self.setAccessibleDescription(self.note + "\n" + details)
        self.setToolTip(self.accessibleDescription() + "\n" + tip)
        self.terrain.setToolTip(self.terrain.accessibleDescription() + "\n" + self.toolTip())
        self.terrain.update()
        self.fit()
        self.update()

    def fit(self):
        self.scale = max(art_scale(self), getattr(self.window(), "text_percent", 100) / 100)
        self.setFixedHeight(round((len(self.rows) * 32 + 22) * self.scale))

    def paint_routes(self, painter, rect):
        if self.routes:
            plot(painter, rect, self.routes.bounds, self.groups, self.expand.isChecked())

    def columns(self, expanded):
        """Keep unit names and time ranges legible before adding optional details."""
        s = self.scale
        gap = round(8 * s)
        available = self.width() - round(34 * s)
        metrics = QFontMetrics(font(round(16 * s), True))
        times = max(metrics.horizontalAdvance(row.time) for row in self.rows) + gap
        metrics = QFontMetrics(font(round(13 * s)))
        tiles = max(metrics.horizontalAdvance(row.distance) for row in self.rows) + gap
        metrics = QFontMetrics(font(round(14 * s)))
        names = max(metrics.horizontalAdvance(row.caption) for row in self.rows) + gap
        spare = available - times - names
        icon = round(32 * s) + 4 if not expanded and spare >= round(32 * s) + 4 else 0
        if spare - icon < tiles:
            tiles = 0
        legend = round(60 * s) if not expanded and spare - icon - tiles >= round(60 * s) else 0
        return legend, icon, tiles, times

    def paintEvent(self, event):
        s = self.scale
        width = self.width()
        expanded = self.expand.isChecked()
        if self.rows:
            legend, icon, tile_w, time_w = self.columns(expanded)
        with QPainter(self) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            for i, reading in enumerate(self.rows):
                y = round(i * 32 * s)
                h = round(32 * s)
                color = (GOLD, BLUE)[i]
                key = QPainterPath(QPointF(3, y + h / 2))
                key.lineTo(round(25 * s), y + h / 2)
                stroke(p, key, color, 2.3 * s, i and not expanded)
                at = round(34 * s)
                if legend:
                    line(p, QRect(at, y, legend, h), reading.label, round(13 * s), color, True)
                    at += legend
                if icon:
                    target = QRect(at, y, h, h).adjusted(1, 1, -1, -1)
                    image_at(p, target, self.art.image(self.race, reading.unit))
                    at += icon
                available = width - at - time_w - tile_w
                line(p, QRect(at, y, available, h), reading.caption, round(14 * s))
                line(
                    p,
                    QRect(width - time_w - tile_w, y, tile_w, h),
                    reading.distance,
                    round(13 * s),
                    "#c0d0e3",
                    False,
                    Qt.AlignmentFlag.AlignRight,
                )
                line(
                    p,
                    QRect(width - time_w, y, time_w, h),
                    reading.time,
                    round(16 * s),
                    color,
                    True,
                    Qt.AlignmentFlag.AlignRight,
                )
            line(
                p,
                self.rect().adjusted(0, round(len(self.rows) * 32 * s), 0, 0),
                self.note,
                round(13 * s),
                "#b9cde3",
                False,
                Qt.AlignmentFlag.AlignCenter,
            )
