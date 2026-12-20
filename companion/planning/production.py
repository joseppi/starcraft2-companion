"""One card per unit type for replay totals or documented sheet orders."""

from math import ceil

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter, QPen

from .cards import CountCards, loss_tint
from .counts import unreplaced_losses

MIN_CARD_SIZE = 54


def unit_cards(width, height, count, *, desktop=False):
    """Wrap a narrow preview only when there's room for another readable row."""
    if not count:
        return
    rows = min(ceil(count / max(1, width // 104)), max(1, height // 48))
    if desktop:
        # Choose the grid with the largest usable icons, keeping the rows
        # stable as the live counts change and one or more units reach zero.
        rows = max(
            range(1, count + 1),
            key=lambda n: min(width / ceil(count / n), height / n),
        )
    columns = ceil(count / rows)
    rows = ceil(count / columns)
    w = min(560 if desktop else 440, width // columns)
    h = min(height // rows, round(w * 1.2) if desktop else w, 440 if desktop else 380)
    gap = 2 if w < 86 else 5
    for i in range(count):
        row, column = divmod(i, columns)
        used = min(columns, count - row * columns)
        x = (width - w * used) // 2 + column * w
        y = (height - h * rows) // 2 + row * h
        yield QRect(x + gap, y + 3, w - gap * 2, h - 6)


class Production(CountCards):
    def __init__(self):
        super().__init__()
        self.enabled = False
        self.alive = {}
        self.setAccessibleName("Live units at playhead")
        self.setMinimumHeight(38)
        self.hide()

    def load(self, pack, track, names=()):
        # The click-through in-game reference keeps showing only the current roster.
        self.set_names(names)
        self.fit_cards()
        self.track = track
        self.enabled = track is not None
        self.pack = pack
        self.losses = {}
        self.tinted = {}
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
        losses = unreplaced_losses(self.track, t) if self.names else {}
        if self.names:
            self.changes(
                t,
                {
                    k
                    for k, n in alive.items()
                    if k not in losses and n and n > (self.alive.get(k) or 0)
                },
            )
            self.increased.difference_update(losses)
        if self.alive == alive and self.origins == origins and losses == self.losses:
            return
        self.losses = losses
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
        elif origins and not self.names:
            tip += " SCVs are grouped by origin, including 12 starting workers. Transfers are not tracked."
        if losses:
            tip += "\nRed indicates a loss since the last completion of that unit type."
        self.setToolTip(self.accessibleDescription() + "\n" + tip)
        self.update()

    def fit_cards(self):
        if self.names:
            # A clipped viewport still needs a complete first row. Match the
            # square grid used by unit_cards instead of reserving an extra row.
            columns = max(1, self.width() // MIN_CARD_SIZE)
            self.setMinimumHeight(MIN_CARD_SIZE * ceil(len(self.names) / columns))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_cards()

    def cards(self):
        names = self.names or self.alive
        return zip(
            names,
            unit_cards(self.width(), self.height(), len(names), desktop=bool(self.names)),
            strict=True,
        )

    def paintEvent(self, event):
        if not self.alive and not self.names:
            return
        p = QPainter(self)
        try:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            font = p.font()
            for name, card in self.cards():
                amount = self.alive.get(name, 0)
                large = card.height() >= 148
                compact = card.height() < 62 or card.width() < 88
                narrow = card.width() < 65
                lost = name in self.losses
                self.background(
                    p, card, name, 12, QPen(QColor("#d96770" if lost else "#31465c"), 1)
                )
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
                # Reserve two digits for desktop scrubbing, so the icon does not move at ten.
                caption = 54 if large else 0 if compact else 22
                space = card.adjusted(inset, 8 if large else 2, -inset, -caption - 2)
                limit = badge.left() - inset
                if self.names and not narrow and len(value) == 1:
                    limit -= p.fontMetrics().horizontalAdvance("0")
                side = max(1, min(240, space.height(), limit - space.left()))
                icon = self.pack.images[name]
                if lost:
                    if name not in self.tinted:
                        self.tinted[name] = loss_tint(icon)
                    icon = self.tinted[name]
                dst = QRect(
                    icon.rect().topLeft(),
                    icon.size().scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio),
                )
                dst.moveCenter(space.center())
                if dst.right() >= limit:
                    dst.moveRight(limit - 1)
                p.setOpacity(1 if amount or lost else 0.35)
                p.drawImage(dst, icon)
                p.setOpacity(1)
                p.setPen(Qt.PenStyle.NoPen)
                badge_color = "#9fccff" if self.track.sheet else "#70ead1"
                p.setBrush(QColor("#ff9095" if lost else badge_color if amount else "#62758b"))
                p.drawRoundedRect(badge, 9, 9)
                p.setPen(QColor("#071920"))
                p.drawText(badge, Qt.AlignmentFlag.AlignCenter, value)
                if compact:
                    continue
                font.setPixelSize(17 if large else 12)
                p.setFont(font)
                p.setPen(QColor("#dae6f3"))
                p.drawText(
                    card.adjusted(0, 0, 0, -28 if large else -4),
                    Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                    p.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, card.width() - 6),
                )
                if large:
                    subtitle = "Alive"
                    if self.track.sheet:
                        subtitle = "Ordered" if amount is not None else "Unspecified"
                    elif lost:
                        subtitle = "Recent loss"
                    elif name == "SCV" and self.origins and not self.names:
                        subtitle = "By origin   " + " / ".join(map(str, self.origins))
                    font.setBold(False)
                    font.setPixelSize(13)
                    p.setFont(font)
                    p.setPen(QColor("#93acc6"))
                    p.drawText(
                        card.adjusted(0, 0, 0, -7),
                        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                        subtitle,
                    )
        finally:
            p.end()
