"""One card per unit type for replay totals or documented sheet orders."""

from math import ceil

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


def unit_cards(width, height, count):
    """Wrap a narrow preview only when there's room for another readable row."""
    if not count:
        return
    rows = min(ceil(count / max(1, width // 104)), max(1, height // 48))
    columns = ceil(count / rows)
    rows = ceil(count / columns)
    w = min(440, width // columns)
    h = min(height // rows, w, 380)
    gap = 2 if w < 86 else 5
    for i in range(count):
        row, column = divmod(i, columns)
        used = min(columns, count - row * columns)
        x = (width - w * used) // 2 + column * w
        y = (height - h * rows) // 2 + row * h
        yield QRect(x + gap, y + 3, w - gap * 2, h - 6)


class Production(QWidget):
    def __init__(self):
        super().__init__()
        self.enabled = False
        self.alive = {}
        self.setAccessibleName("Live units at playhead")
        self.setMinimumHeight(38)
        self.hide()

    def load(self, pack, track):
        self.track = track
        self.enabled = track is not None
        self.pack = pack
        self.alive = {}
        self.origins = []
        self.setAccessibleName(
            "Listed unit orders" if track and track.sheet else "Live units at playhead"
        )
        if not self.enabled:
            self.hide()
        self.update()

    def highlight(self, t):
        if not self.enabled:
            return
        alive, origins = self.track.units_at(t)
        if self.alive == alive and self.origins == origins:
            return
        self.alive = alive
        self.origins = origins
        self.setAccessibleDescription(
            " · ".join(
                f"{n if n is not None else 'Unspecified'} {unit}" for unit, n in alive.items()
            )
        )
        tip = "Alive in the recording at this time, including units outside the attack group."
        if self.track.sheet:
            tip = "Cumulative orders listed by this time. Starting workers, unlisted production, completions and losses are excluded. A dash means the quantity was unspecified."
        elif origins:
            tip += " SCVs are grouped by origin, including 12 starting workers. Transfers are not tracked."
        self.setToolTip(self.accessibleDescription() + "\n" + tip)
        self.update()

    def paintEvent(self, event):
        if not self.alive:
            return
        p = QPainter(self)
        try:
            p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            cards = unit_cards(self.width(), self.height(), len(self.alive))
            font = p.font()
            for card, (name, amount) in zip(cards, self.alive.items(), strict=True):
                large = card.height() >= 148
                compact = card.height() < 62 or card.width() < 88
                narrow = card.width() < 65
                p.setPen(QPen(QColor("#31465c"), 1))
                p.setBrush(QColor("#101b29"))
                p.drawRoundedRect(card, 12, 12)
                value = str(amount) if amount is not None else "—"
                font.setBold(True)
                font.setPixelSize(
                    11 if narrow else 13 if compact else min(36, max(16, card.height() // 7))
                )
                p.setFont(font)
                bw = p.fontMetrics().horizontalAdvance(value) + (
                    4 if narrow else 9 if compact else 16
                )
                inset = 2 if narrow else 6
                badge = QRect(
                    card.right() - bw - inset, card.top() + inset, bw, p.fontMetrics().height() + 4
                )
                # Reserve the actual count width before positioning the icon.
                caption = 54 if large else 0 if compact else 22
                space = card.adjusted(inset, 8 if large else 2, -inset, -caption - 2)
                side = max(1, min(240, space.height(), badge.left() - space.left() - inset))
                icon = self.pack.images[name]
                dst = QRect(
                    icon.rect().topLeft(), icon.size().scaled(side, side, Qt.KeepAspectRatio)
                )
                dst.moveCenter(space.center())
                if dst.right() >= badge.left() - inset:
                    dst.moveRight(badge.left() - inset - 1)
                p.setOpacity(1 if amount else 0.35)
                p.drawImage(dst, icon)
                p.setOpacity(1)
                p.setPen(Qt.NoPen)
                badge_color = "#9fccff" if self.track.sheet else "#70ead1"
                p.setBrush(QColor(badge_color if amount else "#62758b"))
                p.drawRoundedRect(badge, 9, 9)
                p.setPen(QColor("#071920"))
                p.drawText(badge, Qt.AlignCenter, value)
                if compact:
                    continue
                font.setPixelSize(17 if large else 12)
                p.setFont(font)
                p.setPen(QColor("#dae6f3"))
                p.drawText(
                    card.adjusted(0, 0, 0, -28 if large else -4),
                    Qt.AlignBottom | Qt.AlignHCenter,
                    p.fontMetrics().elidedText(name, Qt.ElideRight, card.width() - 6),
                )
                if large:
                    subtitle = "Alive"
                    if self.track.sheet:
                        subtitle = "Ordered" if amount is not None else "Unspecified"
                    elif name == "SCV" and self.origins:
                        subtitle = "By origin   " + " / ".join(map(str, self.origins))
                    font.setBold(False)
                    font.setPixelSize(13)
                    p.setFont(font)
                    p.setPen(QColor("#93acc6"))
                    p.drawText(
                        card.adjusted(0, 0, 0, -7), Qt.AlignBottom | Qt.AlignHCenter, subtitle
                    )
        finally:
            p.end()
