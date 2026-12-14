"""Per-library desktop window geometry, independent of in-game overlay placement."""

from PySide6.QtCore import QByteArray, QEvent, QObject, QSettings, QSize
from PySide6.QtWidgets import QApplication


class WindowGeometry(QObject):
    def __init__(self, window, key, default):
        super().__init__(window)
        self.settings = QSettings(str(window.service.folder / "windows.ini"), QSettings.IniFormat)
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
        window.installEventFilter(self)
        QApplication.instance().aboutToQuit.connect(self.save)

    def save(self):
        window = self.parent()
        if window.isVisible():
            self.store(window)

    def store(self, window):
        self.settings.setValue(self.key, window.saveGeometry())
        self.settings.sync()

    def eventFilter(self, window, event):
        if event.type() == QEvent.Hide and not window.isMinimized():
            self.store(window)
        return False
