"""Private, opt-in Hotkeys screenshot import for the Settings dialog."""

from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, QTemporaryDir
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QWidget

from .artwork import ICON_FILES
from .hotkey_icons import BUILDINGS, UNITS, UPGRADES, extract_icons, read_screenshot
from .widgets import box, button, label, row


class IconSettings(QWidget):
    def __init__(self, service):
        super().__init__()
        self.profile = service.folder
        self.pending = None
        self.tiles = {}
        body = box(self, 16, 10)
        body.addWidget(label("Terran Hotkeys", "head"))
        body.addWidget(
            label(
                "In StarCraft II, open Hotkeys → Terran. Select Engineering Bay "
                "(first building in the second row) to include its upgrades. "
                "Capture the full game window.",
                "hint",
                True,
            )
        )
        body.addLayout(
            row(
                button("Paste screenshot  ·  Ctrl+V", self.paste, "primary"),
                button("Choose image…", self.choose_image),
                None,
            )
        )
        shortcut = QShortcut(QKeySequence.Paste, self)
        shortcut.activated.connect(self.paste)
        self.error = label("", "warn", True)
        self.error.hide()
        body.addWidget(self.error)
        body.addSpacing(4)
        self.summary = label("", "head")
        body.addWidget(self.summary)
        for title, names in (("Units", UNITS), ("Structures", BUILDINGS)):
            body.addWidget(label(title, "hint"))
            body.addLayout(row(*(self.tile(name) for name in names), None, gap=4))
        body.addWidget(label("Engineering Bay", "hint"))
        upgrades = row(gap=6)
        for name, caption in zip(
            UPGRADES, ("Weapons 1", "Armor 1", "Hi-Sec", "Neosteel"), strict=True
        ):
            upgrades.addWidget(self.tile(name))
            upgrades.addWidget(label(caption))
            upgrades.addStretch()
        body.addLayout(upgrades)
        self.details = label("", "hint", True)
        body.addWidget(self.details)
        body.addStretch()
        body.addWidget(label("Custom PNG folder", "head"))
        self.folder = QLineEdit(service.settings.icons)
        self.folder.setPlaceholderText("Leave empty for built-in icons")
        self.folder.setMaxLength(1000)
        self.folder.setClearButtonEnabled(True)
        self.folder.setToolTip(self.folder.text())
        self.folder.textChanged.connect(self.folder.setToolTip)
        self.folder.textChanged.connect(self.error.hide)
        body.addLayout(row(self.folder, button("Browse…", self.choose_folder)))
        body.addWidget(
            label(
                "Only the cropped icons are saved on this PC. Cancel discards the preview.",
                "hint",
                True,
            )
        )

    def tile(self, name):
        tile = self.tiles[name] = label()
        tile.setFixedSize(27, 27)
        tile.setAlignment(Qt.AlignCenter)
        tile.setAccessibleName(name)
        return tile

    def preview(self, pack):
        self.summary.setText(
            f"{len(pack.custom)} custom icons" if pack.custom else "Built-in icons"
        )
        for name, tile in self.tiles.items():
            image = pack.images[name].scaled(
                tile.size() * tile.devicePixelRatioF(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            image.setDevicePixelRatio(tile.devicePixelRatioF())
            tile.setPixmap(QPixmap.fromImage(image))
            tile.setToolTip(name + (" · Custom" if name in pack.custom else " · Built-in"))
        notes = []
        if "Hellion" in pack.custom and "Hellbat" not in pack.custom:
            notes.append("Hellbats use the Hellion icon.")
        if self.pending and Path(self.folder.text()) == Path(self.pending.path()):
            count = len(pack.custom.intersection(UPGRADES))
            notes.append(
                f"{count} Engineering Bay upgrades found."
                if count
                else "No Engineering Bay upgrades detected. Built-in icons fill the gaps."
            )
        elif pack.folder and not pack.custom:
            notes.append("No matching PNGs found in that folder.")
        else:
            notes.append(pack.warning())
        self.details.setText(" ".join(filter(None, notes)))

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose external icon pack")
        if path:
            self.folder.setText(path)

    def choose_image(self):
        start = self.profile / "Terran-Hotkeys.jpg"
        if not start.is_file():
            docs = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
            start = Path(docs) / "StarCraft II" / "Screenshots"
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Choose a Terran Hotkeys screenshot",
            str(start),
            "Screenshots (*.png *.jpg *.jpeg)",
        )
        if path:
            self.load(lambda: read_screenshot(path))

    def paste(self):
        self.load(QApplication.clipboard().image)

    def load(self, read_image):
        try:
            icons = extract_icons(read_image())
            # A unique, auto-removed folder lets the live preview use the normal
            # loader. Never modify a user's pack, even on a second import.
            pending = QTemporaryDir(str(self.profile / "Terran-icons-XXXXXX"))
            if not pending.isValid():
                raise ValueError("Cannot create an icon folder. Check the app data folder.")
            path = Path(pending.path())
            for name, image in icons.items():
                if not image.save(str(path / ICON_FILES[name]), "PNG"):
                    raise ValueError("Cannot save the icons. Check the free space on this PC.")
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.pending = pending
        self.folder.setText(str(path))

    def finish(self, saved_folder=None):
        if self.pending and saved_folder and Path(saved_folder) == Path(self.pending.path()):
            self.pending.setAutoRemove(False)
        self.pending = None
