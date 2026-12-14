"""Discover's one-click player and per-game video editor."""

import sqlite3

from PySide6.QtCore import QPointF, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QDialog, QLineEdit, QMessageBox

from .vods import DEFAULTS, parse_video, sources
from .widgets import box, button, label, row


def video_icon(platform):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        if platform == "YouTube":
            painter.setBrush(QColor("#ff163c"))
            painter.drawRoundedRect(1, 8, 46, 32, 8, 8)
            painter.setBrush(Qt.white)
            painter.drawPolygon(QPolygonF([QPointF(19, 16), QPointF(33, 24), QPointF(19, 32)]))
        else:
            painter.setBrush(QColor("#a970ff"))
            painter.drawPolygon(
                QPolygonF(
                    [
                        QPointF(x, y)
                        for x, y in (
                            (3, 10),
                            (10, 3),
                            (45, 3),
                            (45, 28),
                            (32, 40),
                            (22, 40),
                            (15, 47),
                            (15, 40),
                            (3, 40),
                        )
                    ]
                )
            )
            painter.setBrush(Qt.white)
            painter.drawRect(11, 8, 28, 22)
            painter.setBrush(QColor("#4b218b"))
            painter.drawRect(20, 13, 4, 12)
            painter.drawRect(29, 13, 4, 12)
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def open_url(parent, url):
    if not QDesktopServices.openUrl(QUrl(url)):
        QMessageBox.warning(parent, "Could not open browser", f"Open this link manually:\n{url}")


class VideoEditor(QDialog):
    def __init__(self, parent, event, build, custom):
        super().__init__(parent)
        self.store = parent.store
        self.origin = build.origin
        default = DEFAULTS.get(self.origin)
        video = custom or default
        self.setWindowTitle("Game VOD")
        self.setMinimumWidth(475)
        layout = box(self, 20, 12)
        layout.addWidget(label(f"{build.player} vs {build.track.opponent}", "head", True))
        layout.addWidget(
            label(f"{build.creator} · {build.map_name} · {build.track.played}", "hint", True)
        )
        layout.addLayout(
            row(
                *(
                    button(name, lambda u=url: open_url(self, u))
                    for name, url in sources(event, build)
                )
            )
        )
        layout.addWidget(
            label("Paste a YouTube or Twitch link at the start of this map.", "", True)
        )
        self.link = QLineEdit(video.url if video else "")
        self.link.setAccessibleName("Game VOD URL")
        self.link.setPlaceholderText("https://…")
        self.link.setClearButtonEnabled(True)
        self.link.selectAll()
        layout.addWidget(self.link)
        self.start = QLineEdit()
        self.start.setAccessibleName("Override start time")
        self.start.setPlaceholderText(
            "Use link time" + (f" · {video.clock}" if video else " or 0:00")
        )
        self.link.textChanged.connect(self.link_changed)
        layout.addLayout(row(label("Start (optional)", "hint"), self.start))
        self.error = label("", "warn", True)
        self.error.hide()
        layout.addWidget(self.error)
        self.remove = button(
            "Restore original" if default else "Remove link", lambda: self.save(True), "flat"
        )
        self.remove.setVisible(bool(custom))
        self.save_button = button("Save link", self.save, "primary")
        self.save_button.setDefault(True)
        layout.addLayout(row(self.remove, None, button("Cancel", self.reject), self.save_button))
        self.link.setFocus()

    def link_changed(self):
        self.error.hide()
        try:
            clock = parse_video(self.link.text()).clock
        except ValueError:
            clock = "0:00"
        self.start.setPlaceholderText(f"Use link time · {clock}")

    def save(self, remove=False):
        try:
            url = None if remove else parse_video(self.link.text(), self.start.text()).url
            self.store.set_vod(self.origin, url)
        except (ValueError, sqlite3.Error) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


class VideoControls:
    def __init__(self, page):
        self.page = page
        self.icons = {name: video_icon(name) for name in ("YouTube", "Twitch")}
        self.watch = button("Watch", self.play)
        self.watch.setIconSize(QSize(20, 20))
        self.edit = button("Find VOD", self.manage, "flat")
        for control in (self.watch, self.edit):
            control.setStyleSheet("padding: 2px 6px; font-size: 13px;")
        self.video = None

    def select(self, event, build, custom):
        self.event = event
        self.custom = custom
        self.video = video = custom or DEFAULTS.get(build.origin)
        self.watch.setVisible(bool(video))
        if video:
            self.watch.setIcon(self.icons[video.platform])
            tip = f"Watch this game on {video.platform} at {video.clock}"
            self.watch.setToolTip(tip)
            self.watch.setAccessibleName(tip)
        self.edit.setText("…" if video else "Find VOD")
        tip = "Edit game VOD" if video else "Find or add a video for this map"
        self.edit.setAccessibleName(tip)
        self.edit.setToolTip(tip)

    def play(self):
        if self.page.current and self.video:
            self.page.preview.stop()
            open_url(self.page, self.video.url)

    def manage(self):
        if not self.page.current:
            return
        self.page.preview.stop()
        dialog = VideoEditor(self.page, self.event, self.page.current, self.custom)
        if dialog.exec():
            self.page.populate()
        dialog.deleteLater()
