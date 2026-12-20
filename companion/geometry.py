"""Per-library desktop window geometry, independent of in-game overlay placement."""

from PySide6.QtCore import QByteArray, QEvent, QObject, QRect, QSettings, QSize
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from .transforms import fit

TEXT_SIZES = (90, 100, 110, 120)
RESOLUTIONS = ((1280, 720), (1920, 1080), (2560, 1440), (3840, 2160))


def desktop_settings(folder):
    return QSettings(str(folder / "windows.ini"), QSettings.Format.IniFormat)


def text_size(settings):
    try:
        value = int(settings.value("desktop/textSize", 100))
    except (TypeError, ValueError):
        return 100
    return value if value in TEXT_SIZES else 100


class WindowGeometry(QObject):
    def __init__(self, window, key, default):
        super().__init__(window)
        self.settings = desktop_settings(window.service.folder)
        self.key = key
        parent = window.parentWidget()
        screen = parent.screen() if parent else window.screen()
        area = screen.availableSize()
        if parent:
            default = default.expandedTo(parent.size())
        elif area.width() >= 1600:
            default = default.expandedTo(area * 0.85)
        window.resize(default.boundedTo(area - QSize(30, 48)))
        saved = self.settings.value(key)
        if isinstance(saved, QByteArray):
            window.restoreGeometry(saved)
        for sequence, step in (("Ctrl+Up", 1), ("Ctrl+Down", -1)):
            shortcut = QShortcut(QKeySequence(sequence), window)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda direction=step: self.step_resolution(direction))
        window.installEventFilter(self)
        QApplication.instance().aboutToQuit.connect(self.save)

    def step_resolution(self, direction):
        """Step by client area so a manual resize needs no stored preset index."""
        window = self.parent()
        pixels = window.width() * window.height()
        for width, height in RESOLUTIONS[::direction]:
            if (width * height - pixels) * direction <= 0:
                continue
            area = window.screen().availableGeometry()
            if window.isMaximized() or window.isFullScreen():
                window.showNormal()
            available = area.marginsRemoved(window.windowHandle().frameMargins())
            client = QRect(0, 0, width, height)
            client.moveCenter(available.center())
            window.setGeometry(fit(available, client))
            break

    def save(self):
        window = self.parent()
        if window.isVisible():
            self.store(window)

    def store(self, window):
        self.settings.setValue(self.key, window.saveGeometry())
        self.settings.sync()

    def eventFilter(self, window, event):
        if event.type() == QEvent.Type.Hide and not window.isMinimized():
            self.store(window)
        return False
