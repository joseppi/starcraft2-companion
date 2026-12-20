"""Shared card artwork, browser action and optional per-game video editing."""

import sqlite3

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QDialog, QLineEdit, QMenu, QMessageBox

from .vods import DEFAULTS, parse_video


def video_icon(platform):
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if platform == "YouTube":
            painter.setBrush(QColor("#ff163c"))
            painter.drawRoundedRect(1, 8, 46, 32, 8, 8)
            painter.setBrush(Qt.GlobalColor.white)
            painter.drawPolygon(QPolygonF([QPointF(19, 16), QPointF(33, 24), QPointF(19, 32)]))
        elif platform == "SC2Links":
            # Two interlocking links remain legible on dark cards at 16 logical pixels.
            painter.translate(24, 24)
            painter.rotate(-45)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(
                QPen(QColor("#63c8ff"), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            )
            for x in (-22, 3):
                painter.drawRoundedRect(QRectF(x, -10, 19, 20), 8, 8)
            painter.setPen(
                QPen(QColor("#eaf6ff"), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            )
            painter.drawLine(-10, 0, 10, 0)
        elif platform == "Bilibili":
            pink = QColor("#ff89b4")
            painter.setPen(QPen(pink, 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(4, 12, 40, 30), 7, 7)
            painter.drawLine(13, 4, 21, 12)
            painter.drawLine(35, 4, 27, 12)
            painter.drawLine(16, 23, 16, 30)
            painter.drawLine(32, 23, 32, 30)
        elif platform == "Twitch":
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
            painter.setBrush(Qt.GlobalColor.white)
            painter.drawRect(11, 8, 28, 22)
            painter.setBrush(QColor("#4b218b"))
            painter.drawRect(20, 13, 4, 12)
            painter.drawRect(29, 13, 4, 12)
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def open_url(parent, url):
    if not QDesktopServices.openUrl(QUrl(url)):
        warning = QMessageBox(
            QMessageBox.Icon.Warning,
            "Could not open browser",
            f"Open this link manually:\n{url}",
            parent=parent,
        )
        warning.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        warning.open()


def show_choices(parent, links, pos):
    """Keep the chooser beside the card. Opening it does not select the card."""
    menu = QMenu(parent)
    menu.setAccessibleName("Watch recording")
    for link in links:
        icon = video_icon(link.platform)
        for choice in link.choices:
            title = choice.title.replace("&", "&&")
            if choice.clock:
                title += "\t" + choice.clock
            action = menu.addAction(icon, title)
            action.triggered.connect(lambda checked=False, url=choice.url: open_url(parent, url))
    menu.aboutToHide.connect(menu.deleteLater)
    menu.popup(pos)


def activate_link(parent, link, pos):
    if len(link.choices) == 1:
        open_url(parent, link.choices[0].url)
    else:
        show_choices(parent, (link,), pos)


class VideoEditor(QDialog):
    def __init__(self, parent, store, build, origin, custom):
        from .widgets import box, button, label, row

        super().__init__(parent)
        self.store = store
        self.origin = origin
        default = DEFAULTS.get(self.origin)
        video = custom or default
        self.setWindowTitle("Edit video link" if video else "Add video link")
        self.setMinimumWidth(475)
        layout = box(self, 20, 12)
        layout.addWidget(label(build.name, "head", True))
        if getattr(build, "track", None):
            layout.addWidget(
                label(
                    f"{build.player} vs {build.track.opponent} · {build.map_name} · {build.track.played}",
                    "hint",
                    True,
                )
            )
        elif getattr(build, "opponent", None):
            layout.addWidget(
                label(
                    f"{build.player} vs {build.opponent} · {build.map_name} · {build.played}",
                    "hint",
                    True,
                )
            )
        layout.addWidget(
            label(
                "Paste a YouTube, Twitch or Bilibili link. Include the map’s start time in the link "
                "or enter it below.",
                "",
                True,
            )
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
            f"Use link time · {video.clock}" if video else "Start time · m:ss"
        )
        self.link.textChanged.connect(self.link_changed)
        layout.addLayout(row(label("Map starts at", "hint"), self.start))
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
            clock = parse_video(self.link.text(), require_time=True).clock
        except ValueError:
            clock = ""
        self.start.setPlaceholderText(f"Use link time · {clock}" if clock else "Start time · m:ss")

    def save(self, remove=False):
        try:
            url = (
                None
                if remove
                else parse_video(self.link.text(), self.start.text(), require_time=True).url
            )
            self.store.set_vod(self.origin, url)
        except (ValueError, sqlite3.Error) as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()
