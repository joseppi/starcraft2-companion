"""Physical structure counts or listed construction starts at the playhead."""

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter

from .cards import CountCards
from .spec import ADDONS


class Buildings(CountCards):
    def __init__(self):
        super().__init__()
        self.setAccessibleName("Buildings at playhead")
        self.counts = {}
        self.setMinimumHeight(46)
        self.hide()

    def load(self, pack, track, names=()):
        self.set_names(names)
        self.pack = pack
        self.counts = {}
        self.track = track
        self.totals = {}

    def highlight(self, t):
        counts = self.track.buildings_at(t)
        increases = set()
        for kind, (done, pending) in counts.items():
            earlier, building = self.counts.get(kind, (0, 0))
            if done > earlier or pending > building:
                increases.add(kind)
        self.changes(t, increases)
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

    def cards(self):
        names = self.names or self.counts
        if not names:
            return
        totals = 164 if self.width() >= 750 else 0
        top = 16 if not totals and self.height() >= 60 else 0
        cell = min(158, (self.width() - totals) // len(names))
        left = (self.width() - cell * len(names) + totals) // 2
        gap = 3 if cell >= 60 else 1
        for i, name in enumerate(names):
            yield (
                name,
                QRect(left + cell * i + gap, top + 2, cell - 2 * gap, self.height() - top - 4),
            )

    def paintEvent(self, event):
        if not self.counts:
            return
        p = QPainter(self)
        try:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            h = self.height()
            large = h >= 100 and self.width() >= 1250
            font = p.font()
            cards = list(self.cards())
            left = cards[0][1].left() - 166
            font.setBold(True)
            font.setPixelSize(16 if large else 12)
            p.setFont(font)
            if self.width() < 750 and h >= 60:
                p.setPen(QColor("#dce8f8"))
                p.drawText(
                    QRect(0, 0, self.width(), 16),
                    Qt.AlignmentFlag.AlignCenter,
                    "     ·     ".join(
                        f"{title}  {v}" + (f" +{n}" if n else "")
                        for title, (v, n) in self.totals.items()
                    ),
                )
            elif self.width() >= 750:
                for i, (title, (done, pending)) in enumerate(self.totals.items()):
                    r = QRect(left, h // 2 - 22 + 22 * i, 155, 22)
                    p.setPen(QColor("#dce8f8"))
                    p.drawText(
                        r,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        f"{title}   {done}",
                    )
                    if pending:
                        p.setPen(QColor("#ffce78"))
                        p.drawText(
                            r,
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                            f"+{pending}",
                        )
            for name, r in cards:
                done, pending = self.counts.get(name, (0, 0))
                self.background(p, r, name, 8)
                narrow = r.width() < 57 or r.height() < 48
                side = max(
                    1,
                    min(
                        r.height() - (19 if narrow else 25 if large else 6),
                        r.width() - (4 if narrow else 28),
                        82,
                    ),
                )
                image = self.pack.images[name]
                dst = QRect(
                    image.rect().topLeft(),
                    image.size().scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio),
                )
                dst.moveCenter(r.center())
                dst.translate(0 if narrow else -10, -8 if narrow else -9 if large else 0)
                p.setOpacity(1 if done or pending else 0.35)
                p.drawImage(dst, image)
                p.setOpacity(1)
                if narrow:
                    font.setPixelSize(11)
                    p.setFont(font)
                    p.setPen(QColor("#ffce78" if pending else "#92e7da" if done else "#71869e"))
                    p.drawText(
                        r.adjusted(0, 0, 0, -1),
                        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                        str(done) + (f"+{pending}" if pending else ""),
                    )
                    continue
                font.setPixelSize(19 if large else 15)
                p.setFont(font)
                p.setPen(QColor("#92e7da" if done else "#71869e"))
                p.drawText(
                    r.adjusted(0, 4, -6, 0),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                    str(done),
                )
                if pending:
                    font.setPixelSize(15 if large else 12)
                    p.setFont(font)
                    p.setPen(QColor("#ffce78"))
                    p.drawText(
                        r.adjusted(0, 29 if large else 23, -4, 0),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                        f"+{pending}",
                    )
                if large:
                    font.setPixelSize(12)
                    p.setFont(font)
                    p.setPen(QColor("#c2d6ed"))
                    text = "Bases" if name == "Command Center" else name
                    p.drawText(
                        r.adjusted(0, 0, 0, -5),
                        Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter,
                        p.fontMetrics().elidedText(
                            text, Qt.TextElideMode.ElideRight, r.width() - 4
                        ),
                    )
        finally:
            p.end()
