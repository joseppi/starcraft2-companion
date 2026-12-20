"""Temporary freehand marks tied to a camera's map rectangle."""

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
    QTransform,
)
from PySide6.QtWidgets import QMenu, QToolButton, QWidget

from .widgets import box, button

COLORS = {"Yellow": "#ffe34a", "White": "#ffffff", "Violet": "#d29aff"}


class InkLayer(QWidget):
    """Paint above the camera. Only intercept left-drag when the pen is selected."""

    changed = Signal(bool)

    def __init__(self, camera):
        super().__init__(camera)
        self.camera = camera
        self.color = COLORS["Yellow"]
        self.active = False
        self.drawing = False
        self.strokes = []
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(camera.rect())
        camera.installEventFilter(self)

    def enable_pen(self, active):
        self.active = active
        self.drawing = False
        self.camera.drag = None
        self.camera.setCursor(
            Qt.CursorShape.CrossCursor if active else Qt.CursorShape.OpenHandCursor
        )
        if active:
            self.camera.setToolTip("")

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            self.refresh()

    def clear(self):
        self.strokes.clear()
        self.refresh()

    def refresh(self):
        self.drawing = False
        self.changed.emit(bool(self.strokes))
        self.update()

    def point(self, pos):
        r = self.camera.viewport()
        if r.isValid() and r.contains(pos) and QRectF(self.rect()).contains(pos):
            return QPointF((pos.x() - r.x()) / r.width(), (pos.y() - r.y()) / r.height())

    def eventFilter(self, camera, event):
        kind = event.type()
        if kind == QEvent.Type.Resize:
            self.setGeometry(camera.rect())
        if kind in (
            QEvent.Type.Hide,
            QEvent.Type.UngrabMouse,
            QEvent.Type.WindowDeactivate,
            QEvent.Type.Resize,
        ):
            self.drawing = False
        if not self.active:
            return False
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            if event.button() == Qt.MouseButton.LeftButton:
                camera.setFocus(Qt.FocusReason.MouseFocusReason)
                start = self.point(event.position())
                self.drawing = start is not None
                if self.drawing:
                    self.strokes.append((self.color, QPainterPath(start)))
                    self.changed.emit(True)
                    self.update()
            return True
        if kind == QEvent.Type.MouseMove or (
            kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton
        ):
            if self.drawing:
                point = self.point(event.position())
                if point is not None:
                    self.strokes[-1][1].lineTo(point)
                    self.update()
                self.drawing = point is not None and bool(
                    event.buttons() & Qt.MouseButton.LeftButton
                )
            return True
        return kind == QEvent.Type.Wheel and self.drawing

    def paintEvent(self, event):
        area = self.camera.viewport()
        if not self.strokes or not area.isValid():
            return
        transform = QTransform.fromTranslate(area.left(), area.top())
        transform.scale(area.width(), area.height())
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setClipRect(area)
            for color, stroke in self.strokes:
                path = transform.map(stroke)
                for ink, size in (("#09111d", 6), (color, 3.5)):
                    pen = QPen(
                        QColor(ink),
                        size,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                    if path.isEmpty():
                        pen.setWidthF(size + 5)
                        painter.setPen(pen)
                        painter.drawPoint(path.currentPosition())
                    else:
                        painter.setPen(pen)
                        painter.drawPath(path)


def pencil(color):
    image = QPixmap(48, 48)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.translate(24, 24)
        p.rotate(45)
        p.drawRoundedRect(-6, -23, 12, 6, 2, 2)
        p.drawRect(-6, -14, 12, 27)
        tip = QPainterPath(QPointF(-6, 15))
        tip.lineTo(0, 24)
        tip.lineTo(6, 15)
        p.drawPath(tip)
    return QIcon(image)


class DrawingTools(QWidget):
    def __init__(self, camera, scope):
        super().__init__()
        self.layer = InkLayer(camera)
        self.draw = QToolButton()
        self.draw.setText("Draw")
        self.draw.setToolTip("Draw on the map · Turn off to pan")
        self.draw.setCheckable(True)
        self.draw.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.draw.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.draw.setIconSize(QSize(18, 18))
        self.draw.setIcon(pencil(self.layer.color))
        menu = QMenu(self.draw)
        for name, color in COLORS.items():
            action = menu.addAction(pencil(color), name)
            action.triggered.connect(lambda checked=False, ink=color: self.choose(ink))
        self.draw.setMenu(menu)
        self.draw.toggled.connect(self.layer.enable_pen)
        self.undo = button("Undo", self.layer.undo, tip="Undo last stroke (Ctrl+Z)")
        self.clear = button("Clear", self.layer.clear, tip="Clear all drawings")
        self.setStyleSheet("""
            DrawingTools {background:transparent;}
            QToolButton,QPushButton {font:600 14px 'Segoe UI'; color:#ebf4ff;
              border-radius:6px; border:1px solid transparent; background:transparent;
              padding:1px 8px;}
            QToolButton {background:#162739; border:1px solid #495e72; padding-right:19px;}
            QToolButton:checked {background:#1b403f; border-color:#54bbae; color:#98ffed;}
            QToolButton:hover,QToolButton:focus,QPushButton:hover,QPushButton:focus
              {background:#254151; border-color:#76dfd0;}
            QToolButton::menu-button {width:17px;border:none;}
            QPushButton:disabled,QToolButton:disabled {color:#738398;}
        """)
        root = box(self, gap=2, h=True)
        for control in self.draw, self.undo, self.clear:
            control.setFixedHeight(35)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            root.addWidget(control)
        self.shortcut = QShortcut(QKeySequence("Ctrl+Z"), scope)
        self.shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.shortcut.setAutoRepeat(False)
        self.shortcut.activated.connect(self.layer.undo)
        self.layer.changed.connect(self.undo.setEnabled)
        self.layer.changed.connect(self.clear.setEnabled)
        self.layer.changed.connect(self.shortcut.setEnabled)
        self.layer.clear()

    def choose(self, color):
        self.layer.color = color
        self.draw.setIcon(pencil(color))
        self.draw.setChecked(True)
        self.layer.camera.setFocus()

    def reset(self):
        self.draw.setChecked(False)
        self.layer.clear()

    def compact(self, compact):
        self.draw.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly
            if compact
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
