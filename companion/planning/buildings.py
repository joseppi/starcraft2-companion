"""Physical structure counts or listed construction starts at the playhead."""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from .spec import ADDONS


class Buildings(QWidget):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("Buildings at playhead")
        self.counts = {}
        self.setMinimumHeight(28)
        self.hide()

    def load(self, pack, track):
        self.pack = pack
        self.counts = {}
        self.track = track
        self.totals = {}
        self.setVisible(track is not None)

    def highlight(self, t):
        counts = self.track.buildings_at(t)
        if self.counts == counts:
            return
        self.counts = counts
        self.totals = {}
        for title, addon in (("Buildings", False), ("Add-ons", True)):
            values = [pair for kind, pair in counts.items() if (kind in ADDONS) == addon]
            self.totals[title] = tuple(map(sum, zip(*values))) if values else (0, 0)
        lines = []
        for kind, (done, pending) in (self.totals | counts).items():
            lines.append(
                f"{kind} · {done} listed"
                if self.track.sheet
                else f"{kind} · {done} complete · {pending} under construction"
            )
        if self.track.sheet:
            lines.append(
                "Includes the starting base and listed starts. Completion and losses are unknown."
            )
        else:
            lines.append(
                "Command Centers include Orbitals. Lifted structures and detached add-ons still count."
            )
        self.setToolTip("\n".join(lines))
        self.setAccessibleDescription(self.toolTip())
        self.update()

    def paintEvent(self, event):
        if not self.counts:
            return
        p = QPainter(self)
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            h = self.height()
            compact = h < 52 or self.width() < 750
            large = h >= 100 and self.width() >= 1250
            font = p.font()
            if compact:
                font.setPixelSize(13)
                font.setBold(True)
                p.setFont(font)
                p.setPen(QColor("#c1dbf2"))
                p.drawText(
                    self.rect(),
                    Qt.AlignCenter,
                    "     ·     ".join(
                        f"{v} {title.lower().removesuffix('s') if v == 1 else title.lower()}"
                        + (f"  +{n}" if n else "")
                        for title, (v, n) in self.totals.items()
                    ),
                )
                return
            cell = min(158, (self.width() - 170) // len(self.counts))
            left = (self.width() - cell * len(self.counts) - 164) // 2
            font.setBold(True)
            font.setPixelSize(16 if large else 13)
            p.setFont(font)
            for i, (title, (done, pending)) in enumerate(self.totals.items()):
                r = QRect(left, h // 2 - 24 + 24 * i, 155, 24)
                p.setPen(QColor("#dce8f8"))
                p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, f"{title}   {done}")
                if pending:
                    p.setPen(QColor("#ffce78"))
                    p.drawText(r, Qt.AlignRight | Qt.AlignVCenter, f"+{pending}")
            for i, (name, (done, pending)) in enumerate(self.counts.items()):
                r = QRect(left + 164 + cell * i + 3, 2, cell - 6, h - 4)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#101b29"))
                p.drawRoundedRect(r, 8, 8)
                side = min(r.height() - (25 if large else 6), r.width() - 28, 82)
                image = self.pack.images[name]
                dst = QRect(
                    image.rect().topLeft(), image.size().scaled(side, side, Qt.KeepAspectRatio)
                )
                dst.moveCenter(r.center())
                dst.translate(-10, -9 if large else 0)
                p.setOpacity(1 if done or pending else 0.35)
                p.drawImage(dst, image)
                p.setOpacity(1)
                font.setPixelSize(19 if large else 15)
                p.setFont(font)
                p.setPen(QColor("#92e7da" if done else "#71869e"))
                p.drawText(r.adjusted(0, 4, -6, 0), Qt.AlignRight | Qt.AlignTop, str(done))
                if pending:
                    font.setPixelSize(15 if large else 12)
                    p.setFont(font)
                    p.setPen(QColor("#ffce78"))
                    p.drawText(
                        r.adjusted(0, 29 if large else 23, -4, 0),
                        Qt.AlignRight | Qt.AlignTop,
                        f"+{pending}",
                    )
                if large:
                    font.setPixelSize(12)
                    p.setFont(font)
                    p.setPen(QColor("#c2d6ed"))
                    text = "Bases" if name == "Command Center" else name
                    p.drawText(r.adjusted(0, 0, 0, -5), Qt.AlignBottom | Qt.AlignHCenter, text)
        finally:
            p.end()
