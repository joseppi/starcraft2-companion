"""Screen geometry for replay map icons with a count."""

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF

from ..replay_field import Mark

ICON = 34
BADGE = 21


@dataclass(slots=True)
class Symbol:
    members: list[Mark]
    center: QPointF
    size: float

    @property
    def badge(self):
        width = 12 + 9 * len(str(len(self.members)))
        return QRectF(
            self.center.x() - width / 2, self.center.y() + self.size / 2 - 3, width, BADGE
        )

    @property
    def icon(self):
        r = self.size / 2
        return QRectF(self.center.x() - r, self.center.y() - r, self.size, self.size)

    @property
    def bounds(self):
        return self.icon.united(self.badge) if len(self.members) > 1 else self.icon
