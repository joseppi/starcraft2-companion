"""Game icon downloads, local PNGs and private screenshot imports."""

from pathlib import Path

from PySide6.QtCore import QEvent, QStandardPaths, Qt, QTemporaryDir
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QLineEdit, QWidget

from .artwork import ICON_FILES
from .hotkey_icons import BUILDINGS, UNITS, UPGRADES, extract_icons, read_screenshot
from .widgets import box, button, label, row


class IconSettings(QWidget):
    def __init__(self, window):
        super().__init__()
        service = window.service
        self.profile = service.folder
        self.game = window.game_icons
        self.original = service.settings.icons
        self.pending = None
        self.tiles = {}
        body = box(self, 12, 5)
        controls = box(gap=5)
        controls.addWidget(label("StarCraft II icons", "head"))
        self.automatic = QCheckBox("Download at launch if no icon pack is loaded")
        self.automatic.setToolTip("Fetch missing game icons from Blizzard. Keep your custom pack.")
        self.automatic.setChecked(self.game.automatic)
        controls.addWidget(self.automatic)
        self.upscale = QCheckBox("Upscale game icons 4× in the timeline and overlay")
        self.upscale.setToolTip(
            "Smooth enlarged icons locally in the timeline and overlay. Keeps the original PNGs."
        )
        self.upscale.setChecked(self.game.upscale)
        controls.addWidget(self.upscale)
        self.check = button(
            "Download or repair",
            self.check_icons,
            "primary",
            "Use cached icons and download missing or damaged files from Blizzard.",
        )
        self.refresh = button(
            "Refresh all",
            lambda: self.check_icons(True),
            "",
            "Download all 35 game icons again from Blizzard.",
        )
        controls.addLayout(row(self.check, self.refresh, None))
        self.status = label("", "hint")
        controls.addWidget(self.status)
        self.sample = label()
        self.sample.setFixedSize(120, 120)
        self.sample.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sample_name = "Barracks"
        self.pack = None
        body.addLayout(row(controls, None, self.sample))
        self.game.changed.connect(self.update_status)
        self.game.ready.connect(self.select_game)
        self.update_status()
        shortcut = QShortcut(QKeySequence.StandardKey.Paste, self)
        shortcut.activated.connect(self.paste)
        self.error = label("", "warn", True)
        self.error.hide()
        body.addWidget(self.error)
        self.summary = label("", "head")
        self.caption = label("", "hint")
        body.addLayout(row(self.summary, None, self.caption))
        for title, names in (("Units", (*UNITS, "Hellbat")), ("Structures", BUILDINGS)):
            body.addWidget(label(title, "hint"))
            body.addLayout(row(*(self.tile(name) for name in names), None, gap=3))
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
        body.addWidget(label("Terran Hotkeys screenshot", "head"))
        body.addWidget(
            label(
                "Open Hotkeys → Terran, select Engineering Bay and capture the full window.", "hint"
            )
        )
        body.addLayout(
            row(
                button("Paste screenshot  ·  Ctrl+V", self.paste),
                button("Choose image…", self.choose_image),
                None,
            )
        )
        body.addSpacing(4)
        body.addWidget(label("Icon source", "head"))
        self.folder = QLineEdit(service.settings.icons)
        self.folder.setPlaceholderText("Leave empty for built-in icons")
        self.folder.setMaxLength(1000)
        self.folder.setClearButtonEnabled(True)
        self.folder.setToolTip(self.folder.text())
        self.folder.textChanged.connect(self.folder.setToolTip)
        self.folder.textChanged.connect(self.error.hide)
        self.cached = label("Blizzard · Saved on this PC")
        self.cached.setToolTip(str(self.game.folder))
        body.addLayout(
            row(
                self.cached,
                self.folder,
                button("Browse…", self.choose_folder),
                button("Use built-in", self.built_in),
            )
        )
        body.addWidget(
            label(
                "Apply selects the preview. Downloads stay cached on this PC.",
                "hint",
                True,
            )
        )

    def built_in(self):
        self.original = None
        self.automatic.setChecked(False)
        self.folder.clear()

    def update_status(self):
        self.check.setEnabled(not self.game.busy)
        self.refresh.setEnabled(not self.game.busy)
        self.status.setText(self.game.message or "35 icons from Blizzard · 76 × 76 px each")

    def check_icons(self, refresh=False):
        self.original = self.folder.text()
        self.game.check(manual=True, refresh=refresh)

    def select_game(self, path):
        if self.folder.text() == self.original and (self.game.manual or self.automatic.isChecked()):
            self.folder.setText(path)

    def tile(self, name):
        tile = self.tiles[name] = label()
        tile.setFixedSize(27, 27)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setAccessibleName(name)
        tile.installEventFilter(self)
        return tile

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Enter and self.pack:
            self.sample_name = watched.accessibleName()
            self.update_sample()
        return super().eventFilter(watched, event)

    def update_sample(self):
        pixels = self.sample.size() * self.sample.devicePixelRatioF()
        image = self.pack.display_image(self.sample_name, pixels.width())
        preview = image.scaled(
            pixels, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        preview.setDevicePixelRatio(self.sample.devicePixelRatioF())
        self.sample.setPixmap(QPixmap.fromImage(preview))
        self.sample.setAccessibleName(self.sample_name)
        self.sample.setToolTip(self.sample_name)
        self.caption.setText(self.sample_name + "  ·  Hover to preview")

    def preview(self, pack):
        self.pack = pack
        self.update_sample()
        managed = Path(pack.folder) == self.game.folder
        self.cached.setVisible(managed)
        self.folder.setVisible(not managed)
        source = "Game" if managed else "Custom"
        self.summary.setText(f"{source} icons" if pack.custom else "Built-in icons")
        for name, tile in self.tiles.items():
            image = pack.images[name].scaled(
                tile.size() * tile.devicePixelRatioF(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            image.setDevicePixelRatio(tile.devicePixelRatioF())
            tile.setPixmap(QPixmap.fromImage(image))
            tile.setToolTip(name + (" · " + source if name in pack.custom else " · Built-in"))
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
        self.details.setVisible(bool(self.details.text()))

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose external icon pack")
        if path:
            self.folder.setText(path)

    def choose_image(self):
        start = self.profile / "Terran-Hotkeys.jpg"
        if not start.is_file():
            docs = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation
            )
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
        if saved_folder is None and self.game.manual and self.game.busy:
            self.game.cancelled.set()
        if self.pending and saved_folder and Path(saved_folder) == Path(self.pending.path()):
            self.pending.setAutoRemove(False)
        self.pending = None
