import math
from time import perf_counter as monotonic

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QKeySequenceEdit,
    QListWidget,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QWidget,
)

from .geometry import TEXT_SIZES, text_size
from .getting_started import GuideSettings
from .icon_settings import IconSettings
from .model import (
    OverlayLayout,
    Settings,
    seed,
)
from .overlay_preview import GameplayBackdrop, pin_settings
from .play import client
from .timeline import strip_factor
from .transforms import GAME_IMAGE, clamp, fit, read_view, write_view
from .version import VERSION
from .widgets import box, button, combo, desktop_style, label, row


def format_bytes(size: int) -> str:
    if size >= 1024**3:
        return f"{size / (1024**3):.2f} GB"
    return f"{size / (1024 * 1024):.1f} MB"


class Preferences(QDialog):
    TEST_SECONDS = 20

    def __init__(self, parent):
        super().__init__(parent)
        self.host = parent
        self.setWindowTitle("Settings")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.memory = parent.geometry_memory.settings
        self.game_image = read_view(self.memory, GAME_IMAGE)
        self.preview_macro = False
        self.arranging = False
        self.backdrop = None
        self.pinned = False
        self.setMinimumWidth(595)
        s = parent.service.settings
        layout = box(self, 12, 8)
        self.tabs = QTabWidget()
        if parent.text_percent > 100:
            self.tabs.tabBar().setStyleSheet("QTabBar::tab {padding:10px 10px;}")
        if parent.screen().availableGeometry().height() < 810:
            self.tabs.setStyleSheet("""
                QSpinBox, QDoubleSpinBox, QKeySequenceEdit, QComboBox, QPushButton {
                    padding-top:3px; padding-bottom:3px;
                }
                QKeySequenceEdit QLineEdit { padding:0 6px; }
            """)
        layout.addWidget(self.tabs)
        customization = QWidget()
        checkbox_style = """
            QCheckBox::indicator {width:14px; height:14px; border:1px solid #6c8499; border-radius:4px; background:#142335;}
            QCheckBox::indicator:checked {background:#65dec9; border-color:#65dec9;}
            QCheckBox::indicator:hover {border-color:#eaf5ff;}
        """
        customization.setStyleSheet(checkbox_style)
        self.tabs.addTab(customization, "Customization")
        columns = box(customization, 10, 12, h=True)
        self.sections = QListWidget()
        self.sections.setAccessibleName("Customization sections")
        self.sections.addItems(["In-game overlay", "Macro cycles", "Loading screen"])
        self.sections.setFixedWidth(max(155, self.sections.sizeHintForColumn(0) + 18))
        self.sections.setCurrentRow(0)
        columns.addWidget(self.sections)
        self.pages = QStackedWidget()
        columns.addWidget(self.pages, 1)
        overlay, macro, loading = QWidget(), QWidget(), QWidget()
        for page in (overlay, macro, loading):
            self.pages.addWidget(page)
        self.sections.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.pages.currentChanged.connect(lambda _: self.stop_test())
        outer = box(overlay, 6, 8)
        self.options = {}

        def option(layout, key, title):
            field = QCheckBox(title)
            field.setChecked(getattr(s, key))
            layout.addWidget(field)
            self.options[key] = field

        option(outer, "strip_enabled", "Show build order in automatic practice")
        self.test = button(
            "Customize in-game overlay",
            self.toggle_test,
            "primary",
            "Show a 20-second ByuN sample with the current settings",
        )
        outer.addWidget(self.test)
        self.idle_text = "Move or resize the timing strip using ByuN’s opening. Macro cycles have their own layout."
        self.test_status = label(self.idle_text, "hint", True)
        self.test_status.setMaximumWidth(440)
        self.test_status.setMinimumHeight(3 * self.test_status.fontMetrics().lineSpacing())
        outer.addWidget(self.test_status)

        cycles = box(macro, 6, 8)
        option(cycles, "macro_enabled", "Enable Terran macro cycles")
        self.test_macro = button(
            "Customize macro cycle", lambda: self.toggle_test(macro=True), "primary"
        )
        cycles.addWidget(self.test_macro)
        cycles.addWidget(
            label(
                "Drag to move, resize from a corner or double-click to reset. Apply saves the layout.",
                "hint",
                True,
            )
        )
        timing = QFormLayout()
        timing.setSpacing(6)
        cycles.addLayout(timing)

        def seconds(title, minimum, maximum, value):
            field = QSpinBox()
            field.setAccessibleName(title)
            field.setRange(minimum, maximum)
            field.setValue(value)
            field.setSuffix(" s")
            field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            field.lineEdit().setMinimumWidth(128)
            field.lineEdit().setTextMargins(10, 0, 0, 0)
            less = button("−", field.stepDown, tip="Decrease " + title.lower())
            more = button("+", field.stepUp, tip="Increase " + title.lower())
            for control in (less, more):
                control.setFixedWidth(40)
                control.setAutoRepeat(True)
            timing.addRow(title, row(field, less, more, gap=5))
            return field

        self.macro_interval = seconds("Repeat every", 10, 120, s.macro_interval)
        self.macro_duration = seconds("Duration", 4, 8, s.macro_duration)
        self.macro_screen, self.macro_fields = self.layout_controls(timing, s.macro_layout)
        alerts = row()
        option(alerts, "macro_pulse", "Pulse on appearance")
        option(alerts, "macro_sound", "Play sound")
        cycles.addLayout(alerts)
        cycles.addWidget(
            label(
                "Reminders start at the opening cutoff, even when the timing strip is hidden.",
                "hint",
                True,
            )
        )
        cycles.addStretch()

        picker = box(loading, 6, 8)
        option(picker, "loading_enabled", "Show opening picker during loading")
        picker.addWidget(
            label(
                "Automatic practice still uses Game Plan when the picker is hidden.",
                "hint",
                True,
            )
        )
        self.test_loading = button("Customize loading screen", self.open_loading_preview, "primary")
        picker.addWidget(self.test_loading)
        picker.addWidget(
            label(
                "Drag to move, resize from a corner or double-click to reset. "
                "Position and size save immediately.",
                "hint",
                True,
            )
        )
        picker.addSpacing(8)
        option(picker, "detect_loading_map", "Read the map name during loading")
        picker.addWidget(
            label(
                "Use the Strategy opening for this map and matchup. "
                "Otherwise, use the Default row. Windows reads only the title area locally. "
                "Companion never saves or uploads the image.",
                "hint",
                True,
            )
        )
        picker.addStretch()

        self.sections.addItem("Desktop")
        desktop = QWidget()
        self.pages.addWidget(desktop)
        controls = box(desktop, 6, 12)
        self.text_size = combo([])
        self.text_size.setAccessibleName("Desktop text size")
        for size in TEXT_SIZES:
            self.text_size.addItem("100% (default)" if size == 100 else f"{size}%", size)
        self.original_text_size = text_size(self.memory)
        self.text_size.setCurrentIndex(self.text_size.findData(self.original_text_size))
        controls.addLayout(row(label("Text size"), self.text_size, None))
        sample = QWidget()
        preview = box(sample, 0, 6)
        preview.addWidget(label("Opening library", "head"))
        preview.addWidget(label("Choose an opening to practice."))
        preview.addWidget(label("In-game overlays keep their own scale.", "hint"))
        controls.addWidget(sample)
        controls.addStretch()

        def preview_text():
            sample.setStyleSheet(desktop_style(self.text_size.currentData()))

        self.text_size.currentIndexChanged.connect(preview_text)
        preview_text()
        self.sample = seed()
        self.icon_delay = QTimer(self)
        self.icon_delay.setSingleShot(True)
        self.icon_delay.timeout.connect(self.refresh)
        form = QFormLayout()
        form.setSpacing(6)
        self.screen, self.fields = self.layout_controls(form, s, strip=True)
        outer.addLayout(form)
        shortcuts = QWidget()
        self.tabs.addTab(shortcuts, "Shortcuts")
        keys = box(shortcuts, 18, 12)
        form = QFormLayout()
        keys.addLayout(form)
        keys.addStretch()
        self.keys = []
        for title, key in zip(
            ("Start / pause / resume", "Reset manual", "Toggle visibility", "Loading picker"),
            s.shortcuts,
        ):
            w = QKeySequenceEdit()
            w.setMaximumSequenceLength(1)
            w.setKeySequence(key)
            self.keys.append(w)
            form.addRow(title, w)
        outer.addWidget(
            label(
                "Insets and speed use 1920 × 1080 pixels. If the strip is missing in SC2, try Options → Graphics → Windowed (Fullscreen).",
                "hint",
                True,
            )
        )
        self.warning = label("", "warn", True)
        self.warning.setMaximumWidth(550)
        outer.addStretch()
        layout.addWidget(self.warning)
        self.icon_page = IconSettings(parent)
        self.icon_page.setStyleSheet(checkbox_style)
        self.tabs.addTab(self.icon_page, "Icons")
        self.add_application_tab()
        self.guide_page = GuideSettings(parent)
        self.tabs.addTab(self.guide_page, "Getting Started")
        self.show_guide = self.guide_page.switch
        self.reset_guide = self.guide_page.reset
        self.icons = self.icon_page.folder
        self.rejected.connect(self.icon_page.finish)
        self.icons.textChanged.connect(lambda: self.icon_delay.start(250))
        # A repair can replace a damaged PNG without changing the selected folder.
        parent.game_icons.ready.connect(self.refresh)
        self.icon_page.upscale.toggled.connect(self.refresh)
        for field in (*self.fields.values(), *self.macro_fields.values(), self.macro_duration):
            field.valueChanged.connect(self.update_test)
        self.macro_screen.currentIndexChanged.connect(self.update_test)
        self.screen.currentIndexChanged.connect(self.update_test)
        self.refresh()
        self.tabs.currentChanged.connect(lambda _: self.stop_test())
        self.apply_button = button("Apply", self.apply, "primary")
        parent.game_icons.changed.connect(self.update_icon_action)
        self.update_icon_action()
        layout.addLayout(
            row(
                button("Restore defaults", self.defaults, "flat"),
                None,
                button("Cancel", self.reject),
                self.apply_button,
            )
        )

    def update_icon_action(self):
        game = self.host.game_icons
        self.apply_button.setEnabled(not (game.busy and game.manual))

    @staticmethod
    def layout_controls(form, s, *, strip=False):
        screen = combo(
            ["Follow game / primary display"] + [d.name() for d in QApplication.screens()]
        )
        if s.screen:
            screen.setCurrentText(s.screen)
        form.addRow("Display", screen)
        fields = {}
        specs = [
            ("scale", "Strip scale", 0.5, 2, 0.05),
            ("opacity", "Strip opacity", 0.2, 1, 0.05),
            ("right", "Strip right inset · px", 0, 1900, 1),
            ("bottom", "Strip bottom inset · px", 0, 1060, 1),
        ]
        if strip:
            specs.insert(2, ("speed", "Scroll speed · px/s", 3, 16, 0.5))
        for attr, title, lo, hi, step in specs:
            if not strip:
                title = title.replace("Strip ", "").capitalize()
            field = QSpinBox() if step == 1 else QDoubleSpinBox()
            field.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            # Some Windows Qt styles collapse the editor to 1 px without native arrows.
            field.lineEdit().setMinimumWidth(128)
            field.lineEdit().setTextMargins(10, 0, 0, 0)
            field.setAccessibleName(title)
            field.setRange(lo, hi)
            field.setSingleStep(step)
            field.setValue(getattr(s, attr))
            fields[attr] = field
            down = button("−", field.stepDown, tip="Decrease " + title)
            up = button("+", field.stepUp, tip="Increase " + title)
            for control in (down, up):
                control.setFixedWidth(40)
                control.setAutoRepeat(True)
            form.addRow(title, row(field, down, up, gap=5))
        return screen, fields

    def add_application_tab(self):
        pane = QWidget()
        self.tabs.addTab(pane, "App && updates")
        updates = self.host.updates
        body = box(pane, 18, 12)
        body.addWidget(label(f"SC2 Companion  ·  {VERSION}", "title"))
        self.auto_updates = QCheckBox("Check for updates at launch, at most once a day")
        self.auto_updates.setChecked(updates.automatic)
        body.addWidget(self.auto_updates)
        body.addWidget(
            label(
                "Checks GitHub for stable releases. Your builds stay on this PC. "
                "You choose when to download and install each version.",
                "hint",
                True,
            )
        )
        self.check_now = button("Check for updates", lambda: updates.check(manual=True))
        self.notes = button("What's new", lambda: updates.show_notes(self), "flat")
        self.download_update = button("Download update", updates.open_release, "primary")
        body.addLayout(row(self.check_now, self.notes, self.download_update, None))
        self.update_status = label("", "good", True)
        body.addWidget(self.update_status)
        updates.changed.connect(self.display_update)
        self.display_update()
        body.addSpacing(12)
        body.addWidget(label("Local data", "head"))
        body.addWidget(
            label(
                "Your library, settings, tournament cache and migration backups stay here "
                "when you replace the application folder.",
                "hint",
                True,
            )
        )
        self.folder_status = label("", "warn", True)
        body.addLayout(row(button("Open data folder", self.open_folder), None))
        body.addWidget(self.folder_status)
        body.addSpacing(8)
        body.addWidget(label("Downloaded replay clients", "head"))
        self.replay_clients_summary = label("", "hint", True)
        self.remove_all_clients = button("Remove all", self.remove_all_replay_clients)
        body.addLayout(row(self.replay_clients_summary, None, self.remove_all_clients, gap=8))
        self.replay_clients_container = QWidget()
        self.replay_clients_box = box(self.replay_clients_container, gap=4)
        self.replay_clients_scroll = QScrollArea()
        self.replay_clients_scroll.setWidgetResizable(True)
        self.replay_clients_scroll.setWidget(self.replay_clients_container)
        self.replay_clients_scroll.setMaximumHeight(135)
        self.replay_clients_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        body.addWidget(self.replay_clients_scroll)
        self.replay_clients_status = label("", "warn", True)
        body.addWidget(self.replay_clients_status)
        self.refresh_replay_clients()
        check = self.host.service.menu_check
        self.menu_test = QCheckBox("Check SC2 menu signals for one match")
        self.was_enabled = check.enabled
        self.menu_test.setChecked(self.was_enabled)
        body.addWidget(self.menu_test)
        body.addWidget(
            label(
                "Open F10 and Options for a few seconds. Saves screen names and clock changes "
                "in menu-check.json on this PC. No player names or screenshots.",
                "hint",
                True,
            )
        )
        missing = self.host.service.missing_starters()
        self.add_starters = QCheckBox(
            "Add 1 missing starter opening"
            if len(missing) == 1
            else f"Add {len(missing)} missing starter openings"
        )
        self.add_starters.setVisible(bool(missing))
        self.add_starters.setToolTip("\n".join(b.name for b in missing))
        body.addWidget(self.add_starters)
        body.addStretch()
        body.addWidget(
            label(
                "Closing the main window keeps practice running in the system tray. "
                "Right-click the tray icon and choose Quit SC2 Companion before updating.",
                "hint",
                True,
            )
        )

    def open_folder(self):
        if not QDesktopServices.openUrl(
            QUrl.fromLocalFile(str(self.host.service.folder.resolve()))
        ):
            self.folder_status.setText(str(self.host.service.folder))

    def refresh_replay_clients(self):
        while self.replay_clients_box.count():
            item = self.replay_clients_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget():
                        child.widget().deleteLater()
        all_builds = client.installed_builds()
        if not all_builds:
            self.replay_clients_summary.setText("No StarCraft II clients found.")
            self.remove_all_clients.hide()
            self.replay_clients_scroll.hide()
            return
        older = [(b, p, s) for b, p, s, is_active in all_builds if not is_active]
        if older:
            total = sum(size for _, _, size in older)
            noun = "client" if len(older) == 1 else "clients"
            self.replay_clients_summary.setText(
                f"{len(older)} older SC2 replay {noun} · {format_bytes(total)} removable "
                "(shared Battle.net cache not included)"
            )
        else:
            self.replay_clients_summary.setText(
                "No older SC2 replay clients installed. Your active client is kept."
            )
        self.remove_all_clients.setVisible(bool(older))
        self.replay_clients_scroll.show()
        for build, _path, size, is_active in all_builds:
            line_row = QWidget()
            row_layout = box(line_row, gap=8, h=True)
            row_layout.addWidget(label(f"Base{build}  ·  {format_bytes(size)}"))
            row_layout.addStretch()
            if is_active:
                row_layout.addWidget(label("Current client", "hint"))
            else:
                remove_btn = button(
                    "Remove",
                    lambda checked=False, b=build, s=size: self.remove_replay_client(b, s),
                    "flat",
                )
                row_layout.addWidget(remove_btn)
            self.replay_clients_box.addWidget(line_row)

    def remove_replay_client(self, build: int, size: int):
        if (
            QMessageBox.question(
                self,
                "Remove replay client?",
                f"Remove StarCraft II Base{build} ({format_bytes(size)})?\n\n"
                "Replays from this build will ask to download it again before watching in SC2.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            client.remove_build(build)
        except (OSError, RuntimeError, ValueError, FileNotFoundError) as exc:
            self.replay_clients_status.setText(str(exc))
            return
        self.replay_clients_status.setText("")
        self.refresh_replay_clients()

    def remove_all_replay_clients(self):
        builds = client.replay_builds()
        if not builds:
            self.refresh_replay_clients()
            return
        total = sum(size for _, _, size in builds)
        if (
            QMessageBox.question(
                self,
                "Remove all older replay clients?",
                f"Remove {len(builds)} older StarCraft II replay builds ({format_bytes(total)})?\n\n"
                "Your active StarCraft II build will stay installed.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        try:
            for build, _path, _size in builds:
                client.remove_build(build)
        except (OSError, RuntimeError, ValueError, FileNotFoundError) as exc:
            self.replay_clients_status.setText(str(exc))
            self.refresh_replay_clients()
            return
        self.replay_clients_status.setText("")
        self.refresh_replay_clients()

    def display_update(self):
        updates = self.host.updates
        self.check_now.setEnabled(not updates.busy)
        self.download_update.setVisible(bool(updates.available))
        self.notes.setVisible(bool(updates.available))
        self.update_status.setText(updates.message)

    def refresh(self):
        self.icon_delay.stop()
        self.test_pack = self.host.game_icons.pack(
            self.icons.text().strip(), upscale=self.icon_page.upscale.isChecked()
        )
        self.icon_page.preview(self.test_pack)
        self.warning.setText(self.test_pack.warning())
        self.warning.setVisible(bool(self.warning.text()))
        self.refresh_replay_clients()
        self.update_test()

    def read_settings(self):
        return Settings(
            icons=self.icons.text(),
            macro_layout=OverlayLayout(
                screen=self.macro_screen.currentText() if self.macro_screen.currentIndex() else "",
                **{k: w.value() for k, w in self.macro_fields.items()},
            ),
            macro_interval=self.macro_interval.value(),
            macro_duration=self.macro_duration.value(),
            **{name: field.isChecked() for name, field in self.options.items()},
            screen=self.screen.currentText() if self.screen.currentIndex() else "",
            keys=tuple(w.keySequence().toString() for w in self.keys[:3]),
            companion_key=self.keys[3].keySequence().toString(),
            **{k: w.value() for k, w in self.fields.items()},
        )

    def open_loading_preview(self):
        if self.host.closing:
            return
        self.stop_test(restore=False)
        self.refresh()
        self.host.match_overlay.test(self)
        if self.host.match_overlay.testing:
            self.host.guide.complete("picker")

    def toggle_test(self, *, macro=False):
        if self.host.trial is self:
            self.stop_test()
            return
        if self.host.closing or self.host.trial:
            return
        self.host.match_overlay.stop_test()
        self.refresh()
        self.started = monotonic()
        self.arranging = False
        self.host.trial = self
        self.preview_macro = macro
        self.preview_notify = macro
        if macro:
            self.test_macro.setText("Stop preview")
            self.update_test()
            return
        self.test.setToolTip("Stop the test and return to normal practice")
        self.test_status.setText(
            "Click a layer to edit. Drag to move, pull a corner to resize or double-click to reset. Apply saves your layout."
        )
        self.update_test()
        if self.host.overlay.isVisible():
            self.host.guide.complete("overlay")

    def update_test(self, *args):
        if self.host.trial is not self:
            return
        self.draft = self.read_settings()
        self.host.current_plan = None
        self.host.next_bounds = 0
        if self.preview_macro:
            self.host.tick()
            return
        self.host.overlay.load(self.sample, self.test_pack, self.draft)
        self.host.overlay.setWindowOpacity(self.draft.opacity)
        self.host.tick()

    def placement_changed(self):
        return self.game_image != read_view(self.memory, GAME_IMAGE)

    def editing(self, layer):
        self.arranging = True
        if self.preview_macro:
            return
        self.test.setText("Stop test")
        self.test_status.setText(
            f"{layer}   ·   Drag to move, use the corners to resize or double-click to reset. Apply saves your layout."
        )

    def change_placement(self, rect, resizing):
        area = self.backdrop.rect()
        scale = self.draft.macro_layout.scale if self.preview_macro else self.draft.scale
        if resizing:
            scale = clamp(
                round(rect.width() / (self.backdrop.base_width * strip_factor(area)), 2), 0.5, 2
            )
        rect = fit(area, rect)
        right = round((area.right() - rect.right()) * 1920 / area.width())
        bottom = round((area.bottom() - rect.bottom()) * 1080 / area.height())
        self.set_placement(scale, right, bottom)

    def set_placement(self, scale, right, bottom):
        # Update the three controls as one edit. The current timeline and the
        # user's real practice clock continue without rebuilding the opening.
        for key, value in (("scale", scale), ("right", right), ("bottom", bottom)):
            field = (self.macro_fields if self.preview_macro else self.fields)[key]
            with QSignalBlocker(field):
                field.setValue(value)
        self.draft = self.read_settings()
        self.host.next_bounds = 0
        self.host.tick()

    def reset_placement(self):
        defaults = OverlayLayout()
        self.set_placement(defaults.scale, defaults.right, defaults.bottom)

    def desktop_preview(self):
        return (
            not self.host.native
            or self.isActiveWindow()
            or (self.backdrop is not None and self.backdrop.isActiveWindow())
        )

    def update_countdown(self, now):
        if self.preview_macro:
            return self.desktop_preview() or now - self.started < self.draft.macro_duration
        if self.arranging and self.desktop_preview():
            return True
        remaining = math.ceil(self.TEST_SECONDS - (now - self.started))
        if remaining <= 0:
            return False
        text = f"Stop test  ·  {remaining} s"
        if text != self.test.text():
            self.test.setText(text)
        return True

    def show_backdrop(self, rect):
        if rect is not None:
            if not self.backdrop:
                self.backdrop = GameplayBackdrop(self)
            if self.backdrop.geometry() != rect:
                self.backdrop.setGeometry(rect)
            if not self.backdrop.isVisible():
                self.backdrop.show()
                self.raise_()
        else:
            if self.backdrop:
                self.backdrop.hide()
            if self.pinned:
                pin_settings(self, False)
                self.pinned = False

    def above_strip(self):
        if self.backdrop and self.backdrop.isVisible() and not self.pinned:
            self.raise_()
            pin_settings(self, True)
            self.pinned = True

    def stop_test(self, *, restore=True):
        if self.host.trial is not self:
            return
        self.host.trial = None
        self.preview_macro = False
        self.test_macro.setText("Customize macro cycle")
        self.host.macro.hide()
        self.host.overlay.hide()
        self.show_backdrop(None)
        if self.backdrop:
            self.backdrop.dispose()
            self.backdrop = None
        self.host.current_plan = None
        self.host.next_bounds = 0
        self.arranging = False
        self.test.setText("Customize in-game overlay")
        self.test.setToolTip("Show a 20-second ByuN sample with the current settings")
        self.test_status.setText(self.idle_text)
        if restore:
            self.host.tick()

    def hideEvent(self, event):
        self.icon_delay.stop()
        self.stop_test()
        self.host.match_overlay.release_preview(self)
        super().hideEvent(event)

    def defaults(self):
        self.game_image = None
        if self.backdrop:
            self.backdrop.picture.restore()
        s = Settings()
        for name, field in self.options.items():
            field.setChecked(getattr(s, name))
        self.macro_interval.setValue(s.macro_interval)
        self.macro_duration.setValue(s.macro_duration)
        for attr, w in self.fields.items():
            w.setValue(getattr(s, attr))
        for w, k in zip(self.keys, s.shortcuts):
            w.setKeySequence(k)
        self.screen.setCurrentIndex(0)
        self.macro_screen.setCurrentIndex(0)
        for attr, field in self.macro_fields.items():
            field.setValue(getattr(s.macro_layout, attr))
        self.icons.clear()
        self.icon_page.automatic.setChecked(True)
        self.icon_page.upscale.setChecked(True)
        self.text_size.setCurrentIndex(self.text_size.findData(100))
        self.auto_updates.setChecked(True)
        self.add_starters.setChecked(False)

    def apply(self):
        old = self.host.service.settings
        try:
            self.stop_test()
            s = self.read_settings()
            if self.host.keys:
                self.host.keys.apply(s.shortcuts)
            self.host.service.configure(s, add_starters=self.add_starters.isChecked())
        except ValueError as exc:
            self.tabs.setCurrentIndex(0)
            self.warning.setText(str(exc))
            self.warning.show()
            if self.host.keys:
                try:
                    self.host.keys.restore(old)
                except ValueError:
                    pass
            return
        size = self.text_size.currentData()
        if size != text_size(self.memory):
            self.memory.setValue("desktop/textSize", size)
            self.memory.sync()
            self.host.set_text_size(size)
        write_view(self.memory, GAME_IMAGE, self.game_image)
        self.icon_page.finish(s.icons)
        self.host.updates.set_automatic(self.auto_updates.isChecked())
        if self.was_enabled != self.menu_test.isChecked():
            with self.host.service.lock:
                self.host.service.menu_check.set_enabled(self.menu_test.isChecked())
        self.host.game_icons.set_upscale(self.icon_page.upscale.isChecked())
        self.host.pack = self.host.game_icons.pack(s.icons)
        auto = self.icon_page.automatic.isChecked()
        enabled = auto and not self.host.game_icons.automatic
        self.host.game_icons.set_automatic(auto)
        if enabled:
            self.host.game_icons.check()
        guide = self.host.guide
        if self.reset_guide.isChecked():
            guide.reset()
        elif (old.right, old.bottom, old.scale) != (s.right, s.bottom, s.scale):
            guide.complete("placement")
        guide.enable(self.show_guide.isChecked())
        guide.refresh()
        self.host.issue = ""
        self.accept()
