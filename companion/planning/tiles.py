"""Read-only replay tiles for the build order and completed units."""

from dataclasses import dataclass
from math import ceil

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractScrollArea, QFrame

from ..model import precise, stamp
from ..timeline import CC_ACCENT
from .spec import CC


@dataclass(frozen=True)
class Tile:
    kind: str
    tip: str
    time: str = ""
    number: str = ""
    supply: int | None = None

    @classmethod
    def for_cue(cls, cue, number=""):
        desc = cue.label + (f" #{number}" if number else "")
        tip = f"{desc}   ·   {precise(cue.at)}"
        if cue.supply is not None:
            tip += f"   ·   {cue.supply} supply"
        return cls(cue.structure, tip, stamp(cue.at), number, cue.supply)


class Tiles(QAbstractScrollArea):
    picked = Signal(int)

    def __init__(self, pack, description, *, priority=False):
        super().__init__()
        self.pack = pack
        self.setAccessibleName(description)
        self.priority = priority
        self.items = []
        self.selected = -1
        self.hovered = -1
        self.origin = -1
        self.empty = ""
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if priority
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setStyleSheet(
            "QAbstractScrollArea {background:transparent; border:0;} QAbstractScrollArea > QWidget > QWidget {background:transparent;}"
        )
        self.cell_w, self.cell_h = (54, 66) if priority else (49, 51)
        self.setMinimumHeight(66 if priority else self.cell_h)
        if not priority:
            self.setFixedHeight(self.cell_h)
        self.setMinimumWidth(90)
        self.bar = self.verticalScrollBar() if priority else self.horizontalScrollBar()
        self.bar.setSingleStep(self.cell_h if priority else self.cell_w)

    def sizeHint(self):
        return QSize(500, 2 * self.cell_h) if self.priority else QSize(210, self.cell_h)

    def display(self, items, selected=-1, empty=""):
        self.origin = -1
        self.items = items
        self.selected = selected if 0 <= selected < len(items) else -1
        self.hovered = -1
        self.empty = empty
        self.setAccessibleDescription("\n".join(x.tip for x in items))
        if not self.priority:
            self.bar.setValue(0)
        self.reflow()
        self.viewport().update()

    def highlight(self, index):
        if self.selected != index:
            self.selected = index
            self.reveal(index)
            self.viewport().update()

    def reflow(self):
        w, h = self.viewport().width(), self.viewport().height()
        if self.priority:
            # Balance the rows so a wide window never strands one last icon.
            count = max(1, len(self.items))
            fit = max(1, w // self.cell_w)
            # Keep all actions visible first, then balance rows for square icons and labels.
            rows = ceil(count / fit)
            while (
                rows < count
                and h // (rows + 1) >= 92
                and (w / ceil(count / rows) < 120 or h / rows > 230)
            ):
                rows += 1
            self.columns = ceil(count / rows)
            rows = ceil(count / self.columns)
            self.cell_h = max(51, min(250, h // rows))
            if rows * self.cell_h > h and h < 102:
                self.cell_h = max(51, h)
            elif rows * self.cell_h > h:
                self.cell_h = max(51, min(74, h // (h // 51)))
            total = ceil(len(self.items) / self.columns) * self.cell_h
            self.bar.setRange(0, max(0, total - h))
            self.bar.setPageStep(h)
        else:
            self.columns = max(1, len(self.items))
            self.cell_w = min(68, max(42, w // self.columns))
            self.bar.setSingleStep(self.cell_w)
            self.bar.setRange(0, max(0, len(self.items) * self.cell_w - w))
            self.bar.setPageStep(w)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.priority:
            self.bar.setValue(0)
        self.reflow()
        self.reveal(self.selected)

    def rect_for(self, i):
        r, c = divmod(i, self.columns)
        if self.priority:
            w = self.viewport().width() / self.columns
            return QRect(round(c * w), r * self.cell_h - self.bar.value(), round(w), self.cell_h)
        return QRect(c * self.cell_w - self.bar.value(), 0, self.cell_w, self.cell_h)

    def index_at(self, pos):
        if not self.items:
            return -1
        if self.priority:
            r = max(0, (pos.y() + self.bar.value()) // self.cell_h)
            c = max(
                0, min(self.columns - 1, pos.x() * self.columns // max(1, self.viewport().width()))
            )
            i = r * self.columns + c
        else:
            i = max(0, (pos.x() + self.bar.value()) // self.cell_w)
        return i if i < len(self.items) and self.viewport().rect().contains(pos) else -1

    def reveal(self, i):
        if not 0 <= i < len(self.items):
            return
        r = self.rect_for(i)
        if self.priority:
            delta = min(0, r.top()) + max(0, r.bottom() + 1 - self.viewport().height())
        else:
            delta = min(0, r.left()) + max(0, r.right() + 1 - self.viewport().width())
        self.bar.setValue(self.bar.value() + delta)

    def wheelEvent(self, event):
        if self.priority:
            super().wheelEvent(event)
        else:
            step = event.angleDelta().y() or event.angleDelta().x()
            self.bar.setValue(self.bar.value() - round(step * self.cell_w / 120))
            event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = self.index_at(event.position().toPoint())

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        i = self.index_at(pos)
        if self.hovered != i:
            self.hovered = i
            self.viewport().setToolTip(self.items[i].tip if i >= 0 else "")
            self.viewport().setCursor(
                Qt.CursorShape.PointingHandCursor if i >= 0 else Qt.CursorShape.ArrowCursor
            )
            self.viewport().update()

    def leaveEvent(self, event):
        self.hovered = -1
        self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        origin, self.origin = self.origin, -1
        if (
            event.button() == Qt.MouseButton.LeftButton
            and origin >= 0
            and origin == self.index_at(event.position().toPoint())
        ):
            self.picked.emit(origin)

    def keyPressEvent(self, event):
        key = event.key()
        if not self.items:
            return super().keyPressEvent(event)
        i = max(0, self.selected)
        moves = {
            Qt.Key.Key_Left: -1,
            Qt.Key.Key_Right: 1,
            Qt.Key.Key_Up: -self.columns,
            Qt.Key.Key_Down: self.columns,
            Qt.Key.Key_Home: -i,
            Qt.Key.Key_End: len(self.items) - 1 - i,
        }
        if key in moves:
            dest = max(0, min(len(self.items) - 1, i + moves[key]))
            self.picked.emit(dest)
            self.reveal(dest)
        elif key in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.picked.emit(i)
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self.viewport())
        try:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            if not self.items:
                p.setPen(QColor("#92a9c2"))
                p.drawText(
                    self.viewport().rect(),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    self.empty,
                )
                return
            for i, tile in enumerate(self.items):
                rect = self.rect_for(i)
                if self.viewport().rect().intersects(rect):
                    self.draw(p, i, tile, rect)
        finally:
            p.end()

    def draw(self, p, i, tile, rect):
        p.save()
        rect = rect.adjusted(2, 2, -2, -2)
        selected = i == self.selected
        expansion = tile.kind == CC and tile.number not in ("", "1")
        if not expansion and self.selected >= 0 and i > self.selected:
            p.setOpacity(0.7)
        border = "#65e5cd" if selected else "#49657e" if i == self.hovered else "#243649"
        if expansion and not selected:
            border = CC_ACCENT
        p.setPen(QPen(QColor(border), 1.5 if selected else 1))
        p.setBrush(QColor("#17403f" if selected else "#21364b" if i == self.hovered else "#101b29"))
        p.drawRoundedRect(rect, 7, 7)
        icon = self.pack.images[tile.kind]
        details = self.priority and rect.height() >= 104 and rect.width() >= 85
        footer = 40 if details else 20 if tile.time else 5
        side = min(rect.width() - 6, rect.height() - footer, 148)
        size = icon.size().scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio)
        dst = QRect(QPoint(), size)
        dst.moveCenter(rect.center() - QPoint(0, footer // 2 - 2))
        p.drawImage(dst, icon)
        font = p.font()
        font.setPixelSize(13 if tile.time and self.cell_h > 80 else 11)
        font.setBold(True)
        p.setFont(font)
        if tile.time:
            p.setPen(QColor("#71e5ce" if selected else "#bdcfe4"))
            text = tile.time
            if details and tile.supply is not None:
                text += f"  ·  {tile.supply}"
                if p.fontMetrics().horizontalAdvance(text + " supply") <= rect.width() - 6:
                    text += " supply"
            p.drawText(
                QRect(rect.left(), rect.bottom() - 19, rect.width(), 18),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )
        if details:
            p.setPen(QColor("#edf5ff"))
            name = p.fontMetrics().elidedText(
                tile.kind, Qt.TextElideMode.ElideRight, rect.width() - 6
            )
            p.drawText(
                QRect(rect.left(), rect.bottom() - 38, rect.width(), 18),
                Qt.AlignmentFlag.AlignCenter,
                name,
            )
        if tile.number:
            self.badge(
                p, rect.left(), rect.top(), tile.number, CC_ACCENT if expansion else "#b2d4f7"
            )
        p.restore()

    @staticmethod
    def badge(p, x, y, text, color):
        p.setBrush(QColor("#0c1725"))
        p.setPen(Qt.PenStyle.NoPen)
        r = QRect(x, y, 17, 16)
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(color))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
