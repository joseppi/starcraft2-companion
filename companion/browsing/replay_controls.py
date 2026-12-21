"""Playback transport painted over the bottom of the replay without taking map height."""

from bisect import bisect_right
from math import sqrt

from PySide6.QtCore import QPointF, QRectF, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QComboBox, QPushButton, QSlider, QWidget

from ..cue_highlights import UPGRADE
from ..map_drawing import DrawingTools
from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..widgets import box, label, row
from .opening_axis import upgrade_timing

SPEEDS = (1, 2, 4, 8, 16)
ACCENT = "#71e5ce"


def glyph(name):
    """Use vector geometry for the transport icons, including on high DPI monitors."""
    canvas = QPixmap(64, 64)
    canvas.fill(Qt.GlobalColor.transparent)
    with QPainter(canvas) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(2, 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#f8fcff"))
        if name == "Play":
            p.drawPolygon(QPolygonF([QPointF(8, 4), QPointF(8, 28), QPointF(27, 16)]))
        elif name == "Pause":
            for x in (7, 19):
                p.drawRect(x, 5, 6, 22)
        else:
            p.setPen(QPen(QColor("#f8fcff"), 2.5))
            for dx in (-1, 1):
                for dy in (-1, 1):
                    edge = 12 if name == "Fullscreen" else 5
                    x, y = 16 + dx * edge, 16 + dy * edge
                    step = 7 if edge == 5 else -7
                    p.drawLine(x, y, x + step * dx, y)
                    p.drawLine(x, y, x, y + step * dy)
    return QIcon(canvas)


def name_button(control, name, icon):
    control.setAccessibleName(name)
    control.setToolTip(name)
    control.setIcon(icon)


class CombatTrack(QSlider):
    """One overview bin per few pixels. Rebuild only on layout or match changes."""

    def __init__(self):
        super().__init__(Qt.Orientation.Horizontal)
        self.match = None
        self.bars = None
        self.upgrades = ()
        self.dragging = False
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSingleStep(round(FPS))
        self.setPageStep(round(10 * FPS))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(
            "Replay time, unit losses and upgrades. Arrows seek one second, Page Up and Page Down seek ten."
        )
        self.setFixedHeight(38)
        self.setStyleSheet("QSlider {background:transparent;}")

    def bind(self, match, colors):
        self.match, self.colors = match, colors
        self.upgrades = tuple(
            (side, upgrade)
            for side, track in enumerate(match.timelines)
            for upgrade in track.upgrades
        )
        self.bars = None
        self.dragging = False
        self.setRange(0, match.end)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.bars = None

    def frame_at(self, x):
        fraction = (x - 9) / max(1, self.width() - 18)
        return round(max(0, min(1, fraction)) * self.maximum())

    def x_at(self, frame):
        return 9 + max(1, self.width() - 18) * frame / max(1, self.maximum())

    def upgrades_at(self, point):
        # Leave the center line free for ordinary seeking, even in a dense fight.
        if not self.match or 10 <= point.y() < self.height() - 10:
            return []
        side = int(point.y() >= self.height() / 2)
        nearby = [
            upgrade
            for index, upgrade in self.upgrades
            if index == side and abs(self.x_at(upgrade.frame) - point.x()) <= 5
        ]
        return sorted(nearby, key=lambda u: abs(self.x_at(u.frame) - point.x()))

    def seek_at(self, point):
        ticks = self.upgrades_at(point)
        self.setValue(ticks[0].frame if ticks else self.frame_at(point.x()))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.sliderPressed.emit()
            self.seek_at(event.position())
            event.accept()

    def mouseMoveEvent(self, event):
        point = event.position()
        if self.dragging:
            self.setValue(self.frame_at(point.x()))
        elif ticks := self.upgrades_at(point):
            card = self.match.pair[int(point.y() >= self.height() / 2)].card
            self.setToolTip(
                "\n".join(
                    f"{card.player}   ·   {u.kind}\n{upgrade_timing(u.kind, u.frame, card.research)}"
                    for u in ticks
                )
            )
        else:
            self.setToolTip(
                precise(self.frame_at(point.x()) / FPS)
                + " · Unit losses · Gold ticks mark upgrades"
            )

    def mouseReleaseEvent(self, event):
        if self.dragging:
            self.dragging = False
            self.seek_at(event.position())
            event.accept()

    def histogram(self, width):
        bins = max(1, width // 4)
        step = width / bins
        for sign, timeline, color in zip((-1, 1), self.match.timelines, self.colors, strict=True):
            losses = timeline.losses
            offset = 0
            for i in range(bins):
                stop = bisect_right(losses, (i + 1) * self.maximum() // bins, lo=offset)
                if stop > offset:
                    height = min(13, sqrt(stop - offset) * 1.9)
                    y = -height - 3 if sign < 0 else 3
                    yield QRectF(9 + i * step, y, step - 1, height), QColor(color)
                    offset = stop

    def paintEvent(self, event):
        if not self.match:
            return
        w = max(1, self.width() - 18)
        if self.bars is None:
            self.bars = tuple(self.histogram(w))
        x = w * self.value() / max(1, self.maximum())
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(0, self.height() / 2)
            for rect, color in self.bars:
                p.fillRect(rect, color)
            for side, upgrade in self.upgrades:
                tick = QRectF(self.x_at(upgrade.frame) - 1, 11 if side else -18, 2, 7)
                p.fillRect(tick.adjusted(-1, -1, 1, 1), QColor("#101a28"))
                p.fillRect(tick, QColor(UPGRADE))
            p.fillRect(QRectF(9, -2, w, 4), QColor("#78889f"))
            p.fillRect(QRectF(9, -2, x, 4), QColor(ACCENT))
            p.setBrush(QColor(ACCENT))
            p.setPen(QPen(QColor("#ffffff" if self.hasFocus() else "#0a1926"), 2))
            p.drawEllipse(QPointF(9 + x, 0), 7.5, 7.5)


class Transport(QWidget):
    def __init__(self, parent, camera):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.track = CombatTrack()
        self.icons = {k: glyph(k) for k in ("Play", "Pause", "Fullscreen", "Exit fullscreen")}
        self.play = self.control("", "Play or pause")
        self.speed = QComboBox()
        self.speed.setAccessibleName("Playback speed")
        self.speed.setToolTip("Playback speed")
        self.speed.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        for value in SPEEDS:
            self.speed.addItem(f"{value}×", value)
        self.speed.setCurrentIndex(SPEEDS.index(8))
        self.automatic_speed = True
        self.speed.activated.connect(self.speed_chosen)
        self.speed.setStyleSheet("""
            QComboBox {font:600 14px 'Segoe UI'; color:#eff6ff; background:#152637;
              padding:4px 8px; border:1px solid #546779; border-radius:6px;}
            QComboBox QAbstractItemView {background:#142538; color:#e7f2ff;}
        """)
        self.clock = label("")
        self.clock.setStyleSheet("font:600 15px 'Segoe UI';color:#f5f8fe;")
        self.total = label("")
        self.total.setStyleSheet("font:14px 'Segoe UI';color:#c8d7e6;")
        self.legend = label("")
        self.legend.setStyleSheet("font:14px 'Segoe UI';color:#e4ecf7;")
        self.set_recorded(False)
        self.last = self.control("Last 60 s", "Play the final minute at the selected speed", True)
        self.drawing = DrawingTools(camera, parent)
        self.drawing.setEnabled(False)
        self.less = self.control("−", "Zoom out")
        self.fit = self.control("Fit", "Fit the entire map")
        self.more = self.control("+", "Zoom in")
        self.expand = self.control("", "Fullscreen")
        self.playing(False)
        self.fullscreen(False)
        controls = row(
            self.play,
            self.speed,
            5,
            self.clock,
            self.total,
            None,
            self.legend,
            None,
            self.last,
            6,
            self.drawing,
            6,
            self.less,
            self.fit,
            self.more,
            4,
            self.expand,
            gap=5,
        )
        root = box(self, gap=2)
        root.setContentsMargins(10, 16, 10, 7)
        root.addWidget(self.track)
        root.addLayout(controls)
        self.setFixedHeight(100)

    def control(self, text, tip, boxed=False):
        b = QPushButton(text)
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        b.setAccessibleName(tip)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setIconSize(QSize(25, 25))
        b.setFixedHeight(35)
        b.setMinimumWidth(34)
        base = (
            "background:#152637;border:1px solid #597588;padding:1px 14px;"
            if boxed
            else "background:transparent;border:1px solid transparent;padding:1px 4px;"
        )
        size = 21 if text in ("+", "−") else 15
        b.setStyleSheet(
            "QPushButton {color:#ebf4ff;border-radius:6px;font:600 "
            + str(size)
            + "px 'Segoe UI';"
            + base
            + "} QPushButton:hover,QPushButton:focus {background:#254151;border-color:#76dfd0;}"
        )
        return b

    def playing(self, active):
        name = "Pause" if active else "Play"
        name_button(self.play, name, self.icons[name])

    def fullscreen(self, active):
        name = "Exit fullscreen" if active else "Fullscreen"
        name_button(self.expand, name, self.icons[name])

    def speed_chosen(self):
        self.automatic_speed = False

    def set_recorded(self, recorded):
        if self.automatic_speed:
            self.speed.setCurrentIndex(SPEEDS.index(1 if recorded else 8))
        if recorded:
            self.legend.setText("Bot positions  ·  interpolated")
            self.legend.setToolTip(
                "Army positions are sampled about once a second during the bot match. "
                "Movement between samples is estimated. Other markers use replay data."
            )
        else:
            self.legend.setText("▣  Buildings      ●  Troop estimates")
            self.legend.setToolTip(
                "Movement is estimated from orders and sightings. Mining workers stay in "
                "the side panels. The map shows worker moves, attacks and repairs."
            )

    def bind(self, match, colors):
        with QSignalBlocker(self.track):
            self.track.bind(match, colors)
        self.total.setText("/  " + stamp(match.end / FPS))
        self.last.setEnabled(match.end > 0)
        self.play.setEnabled(match.end > 0)

    def seek(self, frame):
        with QSignalBlocker(self.track):
            self.track.setValue(frame)
        time = precise(frame / FPS)
        self.clock.setText(time if "." in time else time + ".00")

    def resizeEvent(self, event):
        width = self.width()
        self.drawing.compact(width < 680)
        self.legend.setVisible(width >= 1020)
        self.total.setVisible(width >= 772)
        for button in (self.less, self.more):
            button.setVisible(width >= 656)
        self.fit.setVisible(width >= 588)
        self.clock.setVisible(width >= 462)
        self.last.setText("Last 60 s" if width >= 738 else "60 s")
        self.last.setVisible(width >= 528)
        self.speed.setVisible(width >= 382)
        super().resizeEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            gradient = QLinearGradient(0, 0, 0, self.height())
            for at, opacity in ((0, 0), (0.33, 176), (0.67, 213), (1, 245)):
                gradient.setColorAt(at, QColor(6, 13, 22, opacity))
            p.fillRect(self.rect(), gradient)
