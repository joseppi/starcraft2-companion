"""Spectate a fresh local 1v1 without attaching to an SC2 client or sending input."""

from math import ceil

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from companion.model import stamp
from companion.opponents.tracker import FPS
from companion.widgets import art_scale, box, button, label, row

from . import shared
from .battle_camera import MUTED, BattleCamera, scheme
from .ticket_art import line


class Ledger(QWidget):
    """The worker supply and army supply come directly from SC2's own counters."""

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.hits = []
        self.frame = None
        self.side = None

    def bind(self, side, color, art):
        self.side, self.color, self.art = side, color, art.races[side.race]
        self.setAccessibleName(side.player + "  " + side.race + " live units and production")

    def paintEvent(self, event):
        if not self.side:
            return
        self.hits.clear()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#26394f"), 1))
            p.setBrush(QColor("#121e2c"))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)
            scale = min(art_scale(self), self.height() / 534, self.width() / 224)
            scale = max(0.75, scale)
            pad = round(15 * scale)
            w, h = self.width() - 2 * pad, self.height() - 2 * pad
            y = pad
            band = QRect(pad, y, w, round(32 * scale))
            p.setBrush(QColor(self.color))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRect(pad, y + 4, 5, band.height() - 8), 2, 2)
            line(
                p, band.adjusted(14, 0, 0, 0), self.side.player, round(20 * scale), self.color, True
            )
            y += band.height()
            line(
                p,
                QRect(pad + 14, y, w - 14, round(21 * scale)),
                self.side.race + "  ·  Bot",
                round(13 * scale),
                MUTED,
            )
            y += round(38 * scale)
            data = self.frame
            if data is None:
                line(p, QRect(pad, y, w, 42), "Waiting for SC2…", round(14 * scale), MUTED)
                return
            for i, (name, value, color) in enumerate(
                (
                    ("Supply", f"{data.supply} / {data.cap}", "#ecf4ff"),
                    ("Workers", data.workers, "#ecf4ff"),
                    ("Minerals", f"{data.minerals:,}", "#96ccff"),
                    ("Gas", f"{data.gas:,}", "#86dfbc"),
                )
            ):
                x = pad + (i % 2) * ((w + 8) // 2)
                top = y + (i // 2) * round(60 * scale)
                r = QRect(x, top, (w - 5) // 2, round(20 * scale))
                line(p, r, name, round(13 * scale), MUTED)
                line(
                    p,
                    r.adjusted(0, r.height(), 0, round(29 * scale)),
                    str(value),
                    round(18 * scale),
                    color,
                    True,
                )
            y += round(127 * scale)
            spare = h + pad - y
            sections = (
                ("Army", data.army, f"{data.army_supply} supply", round(spare * 0.56)),
                ("Bases & production", data.buildings, "", spare - round(spare * 0.56)),
            )
            for title, items, count, height in sections:
                p.setPen(QColor("#2b3c50"))
                p.drawLine(pad, y, pad + w, y)
                header = QRect(pad, y, w, round(41 * scale))
                line(p, header, title, round(15 * scale), "#e9f2ff", True)
                if count:
                    line(
                        p,
                        header,
                        count,
                        round(13 * scale),
                        self.color,
                        True,
                        Qt.AlignmentFlag.AlignRight,
                    )
                area = QRect(
                    pad, y + header.height(), w, height - header.height() - round(9 * scale)
                )
                if items:
                    self.roster(p, area, items, scale)
                else:
                    line(
                        p,
                        area,
                        "No army units" if title == "Army" else "No production buildings",
                        round(13 * scale),
                        MUTED,
                        False,
                        Qt.AlignmentFlag.AlignCenter,
                    )
                y += height

    def roster(self, p, area, items, scale):
        if area.height() < 10:
            return

        def size(n):
            return min(area.width() // n, area.height() // ceil(len(items) / n), round(86 * scale))

        columns = max(range(1, len(items) + 1), key=size)
        edge = size(columns)
        for i, (name, count) in enumerate(items):
            r = QRect(
                area.x() + (i % columns) * edge,
                area.y() + (i // columns) * edge,
                edge - 2,
                edge - 2,
            )
            shared.paint_icon(p, self.art, r, name, count)
            self.hits.append((r, f"{count} × {name}"))

    def mouseMoveEvent(self, event):
        self.setToolTip(
            next((txt for r, txt in self.hits if r.contains(event.position().toPoint())), "")
        )


class Camera(BattleCamera):
    """Draw the latest live observations from both players."""

    def __init__(self):
        super().__init__()
        self.setAccessibleName(
            "Live battlefield. Drag or use arrow keys to pan. Scroll to zoom. Space fits the map."
        )
        self.frames = (None, None)

    empty_message = "Connecting to both players…"

    def paint_markers(self, p, locate, scale, clip):
        for layer in ("structure", "production", "base", "worker", "scout", "army"):
            for i, frame in enumerate(self.frames):
                if frame is None:
                    continue
                color = QColor(self.colors[i])
                for u in frame.units:
                    if u.role != layer:
                        continue
                    q = locate(u)
                    if clip.contains(q):
                        r = self.marker(p, u, q, color, scale, i)
                        percent = u.progress if u.progress < 1 else u.health
                        value = f"{self.sides[i].player}  ·  {u.name}  ·  {round(percent * 100)}%"
                        self.hits.append((q, max(5, r), value))
        p.setPen(QPen(QColor("#ff6659"), 2.8))
        for frame in self.frames:
            if frame:
                for m in frame.deaths:
                    q = locate(m)
                    for s in (-1, 1):
                        offset = QPointF(5 * s, 5)
                        p.drawLine(q + offset, q - offset)

    def icon_pack(self, index):
        return self.art.races[self.sides[index].race]

    def marker(self, p, u, q, color, scale, index):
        r = self.symbol(
            p, u, q, color, scale, index, radius=u.radius, ready=u.progress >= 1, flying=u.flying
        )
        worker = u.role == "worker"
        if u.progress < 1 or (u.health < 0.98 and (r >= 5 or not worker)):
            half = max(4, r)
            bar = QRectF(q.x() - half, q.y() - r - 5, 2 * half, 3)
            p.fillRect(bar.adjusted(-1, -1, 1, 1), QColor("#091525"))
            bar.setWidth(bar.width() * (u.progress if u.progress < 1 else u.health))
            p.fillRect(bar, QColor("#68e2cb") if u.progress < 1 else QColor("#ff796b"))
        return r


class Arena(QWidget):
    """Reuse the local map preview and SC2 icons, with no control over either player."""

    def __init__(self):
        super().__init__()
        self.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(85)
        self.timer.timeout.connect(self.refresh)
        self.feed = None
        self.clock = label("0:00", "clock")
        self.name = label("", "head")
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.camera = Camera()
        self.ledgers = Ledger(), Ledger()
        self.zoom = label("1×", "hint")
        self.live = label("LIVE MAP", "good")
        self.more = button("+", lambda: self.camera.magnify(1.4))
        self.less = button("−", lambda: self.camera.magnify(1 / 1.4))
        self.fit = button("Fit map", self.camera.reset)
        self.more.setAccessibleName("Zoom in")
        self.less.setAccessibleName("Zoom out")
        for control in (self.more, self.less):
            control.setMinimumWidth(38)
        toolbar = row(
            self.live, self.clock, self.name, self.less, self.zoom, self.more, self.fit, gap=12
        )
        toolbar.setStretch(2, 1)
        layout = box(self, gap=10)
        layout.addLayout(toolbar)
        body = row(self.ledgers[0], self.camera, self.ledgers[1], gap=12)
        for i, k in enumerate((5, 13, 5)):
            body.setStretch(i, k)
        layout.addLayout(body, 1)

    def begin(self, feed, sides, image, title, art):
        self.feed = feed
        self.camera.tile = image
        self.camera.frames = (None, None)
        self.camera.bounds = feed.bounds
        self.camera.reset()
        self.camera.art = art
        self.name.setText(title)
        self.name.setToolTip(title)
        self.clock.setText("0:00")
        self.camera.sides = sides
        self.camera.colors = scheme(sides)
        for panel, side, color in zip(self.ledgers, sides, self.camera.colors, strict=True):
            panel.frame = None
            panel.bind(side, color, art)
        self.show()
        self.camera.setFocus()
        self.refresh()
        self.timer.start()

    def refresh(self):
        if self.feed is None:
            return
        frames = self.feed.snapshot()
        self.zoom.setText(f"{self.camera.zoom:.1f}×")
        self.less.setEnabled(self.camera.zoom > 1)
        self.more.setEnabled(self.camera.zoom < 12)
        if not all(frames):
            self.live.setText("LOADING MAP")
            return
        if all(a is b for a, b in zip(frames, self.camera.frames, strict=True)):
            return
        self.live.setText("LIVE MAP")
        self.camera.frames = frames
        self.camera.update()
        self.clock.setText(stamp(min(f.loop for f in frames) / FPS))
        for panel, frame in zip(self.ledgers, frames, strict=True):
            if panel.frame is not frame:
                panel.frame = frame
                panel.update()

    def finish(self):
        self.timer.stop()
        self.hide()
        self.feed = None
        self.camera.tile = None
        self.camera.frames = (None, None)
        self.camera.hits.clear()
        self.camera.drag = None
        for panel in self.ledgers:
            panel.frame = None
            panel.hits.clear()
