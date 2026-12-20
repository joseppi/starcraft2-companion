"""Direct manipulation shared by the two desktop placement previews."""

import math
import re

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPen, QRegion
from PySide6.QtWidgets import QWidget

LOADING_IMAGE = "maps/loadingImage"
GAME_IMAGE = "overlay/gameImage"
PICKER_SCALE = "maps/pickerScale"


def gameplay_image(folder, stem="overlay-preview"):
    for suffix in ("png", "jpg", "jpeg"):
        path = folder / (stem + "." + suffix)
        if not path.is_file():
            continue
        reader = QImageReader(str(path))
        size = reader.size()
        if (
            reader.format() not in (b"png", b"jpeg")
            or not size.isValid()
            or size.width() * size.height() > 36_000_000
        ):
            continue
        image = reader.read()
        if not image.isNull():
            return image
    return QImage()


def clamp(x, low, high):
    return min(high, max(low, x))


def fit(area, rect):
    """Keep the entire control on its client, including negative desktop origins."""
    r = QRect(rect)
    r.moveLeft(max(area.left(), min(rect.left(), area.right() - r.width() + 1)))
    r.moveTop(max(area.top(), min(rect.top(), area.bottom() - r.height() + 1)))
    return r


def anchor(area, rect):
    offset = rect.topLeft() - area.topLeft()
    return QPointF(
        clamp(offset.x() / max(1, area.width() - rect.width()), 0, 1),
        clamp(offset.y() / max(1, area.height() - rect.height()), 0, 1),
    )


def anchored(area, size, point):
    return QRect(
        area.topLeft()
        + QPoint(
            round((area.width() - size.width()) * point.x()),
            round((area.height() - size.height()) * point.y()),
        ),
        size,
    )


def scale_style(css, zoom):
    if zoom == 1:
        return css
    return re.sub(r"(\d+(?:\.\d+)?)px", lambda m: f"{max(1, round(float(m[1]) * zoom))}px", css)


def read_view(memory, key):
    """One optional value per layer. Existing profiles have no override."""
    v = memory.value(key)
    if isinstance(v, QRectF) and all(math.isfinite(x) for x in v.getRect()) and v.isValid():
        return v
    return None


def write_view(memory, key, view):
    if view is None:
        memory.remove(key)
    else:
        memory.setValue(key, view)
    memory.sync()


def image_view(area, rect):
    # Images may pan at full size. Keep most of the picture and at least one
    # pair of edges available to grab again.
    zoom = clamp(rect.width() / max(1, area.width()), 0.35, 1)
    left = clamp((rect.x() - area.x()) / max(1, area.width()), -zoom * 0.4, 1 - zoom * 0.6)
    top = clamp((rect.y() - area.y()) / max(1, area.height()), -zoom * 0.4, 1 - zoom * 0.6)
    return QRectF(left, top, zoom, zoom)


def image_rect(area, view):
    if not view:
        return QRect(area)
    zoom = clamp(view.width(), 0.35, 1)
    left = clamp(view.x(), -zoom * 0.4, 1 - zoom * 0.6)
    top = clamp(view.y(), -zoom * 0.4, 1 - zoom * 0.6)
    return QRect(
        area.topLeft() + QPoint(round(area.width() * left), round(area.height() * top)),
        area.size() * zoom,
    )


def resized(original, delta, corner, min_width, max_width):
    """Scale around the diagonal corner, even if a drag leaves the widget."""
    dx = delta.x() * corner.x() / max(1, original.width())
    dy = delta.y() * corner.y() / max(1, original.height())
    # Opposing mouse directions should cancel out rather than jump between
    # shrinking and growing as the pointer crosses the diagonal.
    ratio = 1 + (dx + dy if dx * dy < 0 else max(dx, dy, key=abs))
    width = clamp(round(original.width() * ratio), min_width, max_width)
    result = QRect(original.topLeft(), original.size() * (width / original.width()))
    if corner.x() < 0:
        result.moveRight(original.right())
    if corner.y() < 0:
        result.moveBottom(original.bottom())
    return result


class Outline(QWidget):
    """The visual outline can also sit on a native click-through window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide()

    def paintEvent(self, event):
        with QPainter(self) as p:
            border = self.rect().adjusted(2, 2, -3, -3)
            p.setPen(QPen(QColor("#041c30"), 4))
            p.drawRect(border)
            p.setPen(QPen(QColor("#59dcff"), 2))
            p.drawRect(border)
            p.setPen(QPen(QColor("#042234"), 2))
            p.setBrush(QColor("#b7f7ff"))
            for x in (1, self.width() - 13):
                for y in (1, self.height() - 13):
                    p.drawRect(x, y, 11, 11)


class Gizmo(QWidget):
    """Test-only mouse surface. Clicks within a picker still go to its buttons."""

    selected = Signal()
    edited = Signal(QRect, bool)
    finished = Signal()
    reset = Signal()

    def __init__(self, parent, name, *, corners_only=False, visual=None):
        super().__init__(parent)
        self.corners_only = corners_only
        self.setAccessibleName(name)
        self.setObjectName("transformGizmo")
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.outline = Outline(visual if visual is not None else self)
        self.drag = None
        self.min_width = 1
        self.max_width = 10000
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def sync(self, rect, lo, hi):
        self.min_width = max(1, round(lo))
        self.max_width = max(self.min_width, round(hi))
        if self.geometry() != rect:
            self.setGeometry(rect)
        self.outline.setGeometry(self.rect())
        if self.corners_only:
            region = QRegion()
            for x in (0, self.width() - 18):
                for y in (0, self.height() - 18):
                    region |= QRegion(x, y, 18, 18)
            self.setMask(region)

    def select(self, active):
        self.outline.setVisible(active)
        if active:
            self.outline.raise_()

    def corner(self, point):
        x = -1 if point.x() < 18 else 1 if point.x() >= self.width() - 18 else 0
        y = -1 if point.y() < 18 else 1 if point.y() >= self.height() - 18 else 0
        return QPoint(x, y) if x and y else None

    def hover(self, point):
        corner = self.corner(point)
        if corner:
            self.setCursor(
                Qt.CursorShape.SizeFDiagCursor
                if corner.x() == corner.y()
                else Qt.CursorShape.SizeBDiagCursor
            )
        else:
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def enterEvent(self, event):
        if not self.drag:
            self.hover(event.position().toPoint())

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            event.ignore()
            return
        self.selected.emit()
        corner = self.corner(event.position().toPoint())
        if self.corners_only and not corner:
            event.ignore()
            return
        rect = self.parentWidget().geometry() if self.corners_only else self.geometry()
        self.drag = event.globalPosition().toPoint(), rect, corner
        if not corner:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.drag and event.buttons() & Qt.MouseButton.LeftButton:
            start, rect, corner = self.drag
            delta = event.globalPosition().toPoint() - start
            if corner:
                candidate = resized(rect, delta, corner, self.min_width, self.max_width)
            else:
                candidate = rect.translated(delta)
            self.edited.emit(candidate, corner is not None)
        elif not self.drag:
            self.hover(event.position().toPoint())

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == Qt.MouseButton.LeftButton:
            self.drag = None
            self.hover(event.position().toPoint())
            self.finished.emit()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = None
            self.reset.emit()
            event.accept()

    def hideEvent(self, event):
        if self.drag:
            self.drag = None
            self.finished.emit()
        super().hideEvent(event)


class PictureLayer(Gizmo):
    """Image controls sit below the real controls and never resize the game client."""

    changed = Signal()

    def __init__(self, parent, view=None):
        super().__init__(parent, "Preview image")
        self.view = view
        self.setToolTip("Drag to move · Drag a corner to resize · Double-click to fit")
        self.edited.connect(self.transform_image)
        self.reset.connect(self.restore)
        self.lower()

    def arrange(self):
        area = self.parentWidget().rect()
        self.sync(image_rect(area, self.view), area.width() * 0.35, area.width())

    def transform_image(self, rect, _):
        self.view = image_view(self.parentWidget().rect(), rect)
        self.arrange()
        self.parentWidget().update()
        self.changed.emit()

    def restore(self):
        self.view = None
        self.arrange()
        self.parentWidget().update()
        self.changed.emit()
        self.finished.emit()
