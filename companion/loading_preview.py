"""A local, full-screen stand-in for SC2 loading. Never drawn during actual matches."""

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QApplication, QDialog

from .maps import ALL_MAPS
from .transforms import LOADING_IMAGE, PictureLayer, gameplay_image, read_view, write_view

BLUE = "#58c7ff"
RED = "#ff745e"
RIVALS = {"TvP": ("Protoss", 1), "TvZ": ("Zerg", 2), "TvT": ("Terran", 3)}
ART = Path(__file__).parent


def frame(p, rect, accent, *, cut=14):
    """Recessed panel with a bright chamfered lip."""
    x, y, w, h = rect.getRect()
    path = QPainterPath(QPointF(x + cut, y))
    for corner in [
        (x + w, y),
        (x + w, y + h - cut),
        (x + w - cut, y + h),
        (x, y + h),
        (x, y + cut),
    ]:
        path.lineTo(*corner)
    path.closeSubpath()
    fill = QLinearGradient(0, y, 0, y + h)
    fill.setColorAt(0, QColor("#f3163457"))
    fill.setColorAt(0.35, QColor("#ef0b2241"))
    fill.setColorAt(1, QColor("#f4031024"))
    p.setBrush(QBrush(fill))
    p.setPen(QPen(QColor("#071324"), 7))
    p.drawPath(path)
    p.setPen(QPen(QColor("#5380a5"), 1.5))
    p.drawPath(path)
    p.setPen(QPen(QColor(accent), 3))
    p.drawLine(QPointF(x + cut, y), QPointF(x + cut + 62, y))
    p.drawLine(QPointF(x + w - cut - 62, y + h), QPointF(x + w - cut, y + h))


def caption(p, rect, text, size, color="#e5f5ff", *, align=Qt.AlignmentFlag.AlignCenter, space=0):
    font = QFont("Segoe UI")
    font.setWeight(QFont.Weight.DemiBold)
    font.setPixelSize(size)
    if space:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, space)
    p.setFont(font)
    p.setPen(QColor("#010712"))
    p.drawText(rect.translated(0, 2), align, text)
    p.setPen(QColor(color))
    p.drawText(rect, align, text)


def progress(p, rect, color, percent):
    p.fillRect(rect, QColor("#030e1e"))
    fill = rect.adjusted(3, 3, -3, -3)
    fill.setWidth(fill.width() * percent)
    glow = QLinearGradient(0, fill.top(), 0, fill.bottom())
    glow.setColorAt(0, QColor(color).lighter(150))
    glow.setColorAt(0.25, QColor(color))
    glow.setColorAt(1, QColor(color).darker(190))
    p.fillRect(fill, glow)
    p.setPen(QPen(QColor("#537394"), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(rect)


def team(p, portraits, x, left, group):
    color = BLUE if left else RED
    race, index = ("Terran", 0) if left else RIVALS.get(group, ("Random", None))
    caption(p, QRectF(x, 389, 470, 52), "TEAM 1" if left else "TEAM 2", 23, color, space=4)
    frame(p, QRectF(x, 445, 470, 150), color)
    portrait = QRectF(x + 17 if left else x + 337, 462, 116, 116)
    if index is None:
        p.fillRect(portrait, QColor("#091429"))
        caption(p, portrait, "?", 68, color)
    else:
        side = portraits.width() // 2
        src = QRectF(index % 2 * side, index // 2 * side, side, side).adjusted(2, 2, -2, -2)
        p.drawImage(portrait, portraits, src)
    p.setPen(QPen(QColor(color), 2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(portrait)
    name = "You" if left else "Opponent"
    align = (
        Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignRight
    ) | Qt.AlignmentFlag.AlignVCenter
    label_x = x + 155 if left else x + 26
    caption(p, QRectF(label_x, 463, 289, 44), name, 32, align=align)
    caption(p, QRectF(label_x, 505, 289, 35), race, 23, color, align=align)
    progress(p, QRectF(label_x, 553, 289, 13), color, 0.92 if left else 0.69)


def align_canvas(p, size):
    """Use a centered 16:9 safe area for the matchup on other aspect ratios."""
    w, h = size.width(), size.height()
    unit = min(w / 1920, h / 1080)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.translate((w - 1920 * unit) / 2, (h - 1080 * unit) / 2)
    p.scale(unit, unit)


def heading(p, width, arena):
    p.save()
    # Keep the guide clear of the default picker without moving the map
    # or the player panels when a user changes their build selection.
    if width < 1080:
        p.translate(-480, 0)
    caption(p, QRectF(100, 111, 1720, 34), "1V1   /   LOADING PREVIEW", 18, BLUE, space=4)
    title = "Training Grounds" if arena == ALL_MAPS else arena
    caption(p, QRectF(240, 150, 1440, 60), title, 42)
    for x in (529, 1216):
        p.fillRect(QRectF(x, 230, 175, 2), QColor("#396489"))
    p.fillRect(QRectF(737, 230, 446, 2), QColor("#65d6ff"))
    p.restore()


def draw_background(p, size, portraits):
    space = QImage(str(ART / "loading-space.png"))
    terrain = QImage(str(ART / "loading-arena.png"))
    w, h = size.width(), size.height()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.fillRect(QRectF(0, 0, w, h), QColor("#040f22"))
    if not space.isNull():
        scale = max(w / space.width(), h / space.height())
        source = QRectF(0, 0, w / scale, h / scale)
        source.moveCenter(QRectF(space.rect()).center())
        p.drawImage(QRectF(0, 0, w, h), space, source)
    align_canvas(p, size)
    board = QRectF(708, 260, 504, 504)
    frame(p, board.adjusted(-16, -16, 16, 16), BLUE, cut=23)
    p.drawImage(board, terrain)
    for x, y, color in [(776, 322, BLUE), (1140, 699, RED)]:
        p.setBrush(QColor(color))
        p.setPen(QPen(QColor("#091832"), 4))
        p.drawEllipse(QPointF(x, y), 12, 12)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#c1edff"), 1.5))
        p.drawEllipse(QPointF(x, y), 15, 15)
    team(p, portraits, 125, True, None)
    frame(p, QRectF(490, 849, 940, 116), "#4c99cf")
    caption(
        p,
        QRectF(500, 864, 920, 37),
        "Drag the header to move the picker. Drag a corner to resize.",
        23,
    )
    caption(
        p,
        QRectF(500, 902, 920, 36),
        "Double-click the image to fit   ·   Esc to finish",
        19,
        "#9cc8e7",
    )
    progress(p, QRectF(530, 945, 860, 12), BLUE, 0.77)


class LoadingPreview(QDialog):
    """Own the test picker so it cannot hide behind the artwork or drift to another display."""

    def __init__(self, settings):
        super().__init__(
            settings,
            Qt.WindowType.Dialog
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setWindowTitle("SC2 Companion · Loading preview")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.panel = None
        self.scene = None
        self.cached = None
        self.personal = QImage()
        self.portraits = QImage()
        self.memory = settings.memory
        self.picture = PictureLayer(self, read_view(self.memory, LOADING_IMAGE))
        self.picture.selected.connect(lambda: self.select(self.picture))
        self.picture.finished.connect(
            lambda: write_view(self.memory, LOADING_IMAGE, self.picture.view)
        )

    def select(self, layer):
        self.picture.select(layer is self.picture)
        if self.panel:
            self.panel.gizmo.select(layer is self.panel.gizmo)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picture.restore()

    def begin(self, panel, match):
        settings = self.parentWidget()
        host = settings.host
        display = settings.read_settings().screen
        self.sample = settings.sample
        self.pack = settings.test_pack
        screen = next((s for s in QApplication.screens() if s.name() == display), host.screen())
        self.personal = gameplay_image(host.service.folder, "loading-preview")
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.panel = panel
        panel.display(match, self.rect())
        self.picture.arrange()
        self.select(panel.gizmo)
        self.showFullScreen()
        panel.title.setFocus()

    def set_match(self, arena, group):
        scene = arena, group
        if self.scene != scene:
            self.scene = scene
            if self.personal.isNull():
                self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.cached = None
        self.picture.arrange()
        if self.panel and self.panel.state:
            self.panel.area = self.rect()
            self.panel.place()

    def hideEvent(self, event):
        self.cached = None
        self.personal = QImage()
        self.portraits = QImage()
        super().hideEvent(event)

    def paintEvent(self, event):
        # Reuse the full-resolution scene while only the picker moves.
        dpr = self.devicePixelRatioF()
        if self.cached is None or self.cached.devicePixelRatio() != dpr:
            self.cached = QPixmap(self.size() * dpr)
            self.cached.setDevicePixelRatio(dpr)
            with QPainter(self.cached) as p:
                if self.personal.isNull():
                    self.portraits = QImage(str(ART / "loading-portraits.png"))
                    draw_background(p, self.size(), self.portraits)
                else:
                    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    p.drawImage(self.rect(), self.personal)
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor("#030912"))
            picture = self.picture.geometry()
            p.translate(picture.topLeft())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.scale(picture.width() / self.width(), picture.height() / self.height())
            p.drawPixmap(0, 0, self.cached)
            if self.personal.isNull():
                arena, group = self.scene
                align_canvas(p, self.size())
                heading(p, self.width(), arena)
                team(p, self.portraits, 1325, False, group)
