"""Foreground-only loading choices."""

from functools import partial
from time import perf_counter as monotonic

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QLabel,
    QStyleOptionViewItem,
    QWidget,
)

from . import map_depot, map_preview
from .browsing.icons import BrowseArt
from .browsing.jobs import Jobs
from .ladder import LADDER
from .loading_preview import LoadingPreview
from .map_title import TitleReader
from .maps import ALL_MAPS, DEFAULT, GROUPS, Match, groups_for
from .maps_ui import add_build, add_recording
from .planning.catalog import opening
from .sidebar import OpeningCard, OpeningList, OpeningTitle
from .transforms import (
    PICKER_SCALE,
    Gizmo,
    anchor,
    anchored,
    clamp,
    fit,
    scale_style,
)
from .widgets import STYLE, box, button, label, row
from .windows import bounds, find_game

POSITION = "maps/pickerAnchor"


def _map_thumbnail(folder, name, allow_download):
    digest = LADDER.get(name)
    if not digest:
        return None
    path = folder / "map-previews" / f"v1-{digest}.png"
    if path.is_file() and (cached := map_preview.cached_preview(path)):
        return cached
    if not allow_download and not map_depot.cached_archive(digest):
        return None
    return map_preview.preview(folder, digest)


class PickerMap(QWidget):
    """Display the detected ladder map texture above the picker's opening list."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.zoom = 1.0
        self.setAccessibleName("Map preview")
        self.hide()

    def set_image(self, image, name=""):
        self.image = image
        self.setAccessibleName(f"{name} map preview" if name else "Map preview")
        self.setVisible(image is not None)
        self.update()

    def paintEvent(self, event):
        if self.image is None:
            return
        avail = self.rect().adjusted(2, 2, -2, -2)
        if avail.width() <= 0 or avail.height() <= 0:
            return
        size = self.image.size().scaled(
            avail.width(), avail.height(), Qt.AspectRatioMode.KeepAspectRatio
        )
        target = QRect(
            avail.left() + (avail.width() - size.width()) // 2,
            avail.top() + (avail.height() - size.height()) // 2,
            size.width(),
            size.height(),
        )
        radius = round(6 * self.zoom)
        clip = QPainterPath()
        clip.addRoundedRect(target, radius, radius)
        with QPainter(self) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            p.save()
            p.setClipPath(clip)
            p.drawImage(target, self.image)
            p.restore()
            p.setPen(QPen(QColor("#4986b5"), 1))
            p.drawRoundedRect(target, radius, radius)


class PickerCard(OpeningCard):
    """Reuse the Library painter in logical card coordinates at each picker scale."""

    zoom = 1

    def sizeHint(self, option, index):
        return QSize(round(190 * self.zoom), round(self.height * self.zoom))

    def paint(self, painter, option, index):
        if self.zoom == 1:
            super().paint(painter, option, index)
            return
        with_scale = QStyleOptionViewItem(option)
        with_scale.rect = QRect(0, 0, round(option.rect.width() / self.zoom), self.height)
        painter.save()
        try:
            painter.translate(option.rect.topLeft())
            painter.scale(self.zoom, self.zoom)
            super().paint(painter, with_scale, index)
        finally:
            painter.restore()


class PickerGrip(QLabel):
    """Keep dragging on the header separate from clicking builds or switching matchups."""

    def __init__(self, picker):
        super().__init__("DRAG TO MOVE" if picker.testing else "CHOOSE OPENING", picker)
        self.picker = picker
        self.origin = None
        self.setObjectName("pickerGrip")
        self.setAccessibleName("Move opening picker")
        self.setToolTip(
            "Drag to move · Arrow keys for fine adjustments · Double-click to reset"
            if picker.testing
            else "Drag to move"
        )
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setMinimumHeight(30)
        if picker.testing:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setPen(Qt.PenStyle.NoPen)
            p.translate(0, self.height() / 2)
            p.scale(self.picker.zoom, self.picker.zoom)
            p.setBrush(QColor("#74d9ff"))
            for x in (4, 10):
                for dy in (-6, 0, 6):
                    p.drawRect(x, dy - 1, 3, 3)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.picker.select_gizmo()
            self.origin = event.globalPosition().toPoint(), self.picker.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin and event.buttons() & Qt.MouseButton.LeftButton:
            start, pos = self.origin
            self.picker.move_inside(pos + event.globalPosition().toPoint() - start)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.origin:
            self.end_drag()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.picker.testing and event.button() == Qt.MouseButton.LeftButton:
            self.end_drag()
            self.picker.reset_position()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def hideEvent(self, event):
        self.end_drag()
        super().hideEvent(event)

    def end_drag(self):
        if self.origin:
            _, pos = self.origin
            self.origin = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if self.picker.pos() != pos:
                self.picker.save_position()

    def keyPressEvent(self, event):
        step = {
            Qt.Key.Key_Left: QPoint(-1, 0),
            Qt.Key.Key_Right: QPoint(1, 0),
            Qt.Key.Key_Up: QPoint(0, -1),
            Qt.Key.Key_Down: QPoint(0, 1),
        }.get(event.key())
        if self.picker.testing and step is not None:
            self.picker.select_gizmo()
            self.picker.move_inside(
                self.picker.pos()
                + step * (10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            )
            self.picker.save_position()
            event.accept()
        else:
            super().keyPressEvent(event)


class Picker(QWidget):
    """The game retains keyboard focus. Only the visible card area accepts mouse clicks."""

    def __init__(self, host, done, *, backdrop=None):
        super().__init__(
            backdrop,
            Qt.WindowType.Widget
            if backdrop is not None
            else Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.host = host
        self.done = done
        self.testing = backdrop is not None
        self.memory = host.geometry_memory.settings
        self.jobs = Jobs(self)
        self.map_name = ""
        self.map_cache = {}
        self.state = None
        self.signature = None
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, not self.testing)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setObjectName("openingPicker")
        self.setWindowTitle("SC2 Companion · Opening picker")
        self.zoom = 0
        self.preferred = None
        self.base_style = (
            STYLE
            + """
            QWidget#openingPicker {border:1px solid #4986b5; border-top:2px solid #71cefa;
                background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #142f4d,stop:0.25 #0c1929,stop:1 #091420);}
            QLabel#pickerGrip {color:#ade4ff; padding-left:22px; font:600 12px 'Segoe UI'; letter-spacing:1.2px;}
            QLabel#pickerGrip:hover, QLabel#pickerGrip:focus {color:white; background:#1c4265;}
            QPushButton {padding:5px 7px; font-size:13px; border-radius:4px;}
            QPushButton:checked {background:#164769; color:#d5f6ff; border-color:#4ca5d7;}
            QPushButton#primary {background:#83dcff; color:#0a1a2e; border-color:#bcecff;}
            QPushButton#primary:hover {background:#bcf1ff;}
        """
        )
        root = box(self, 12, 6)
        self.title = PickerGrip(self)
        self.dismiss = button(
            "Done" if self.testing else "Close",
            self.close_panel,
            "primary" if self.testing else "flat",
        )
        self.header = header = row(self.title)
        header.setStretch(0, 1)
        if self.testing:
            self.reset = button(
                "Reset", self.reset_position, "flat", "Reset picker size and position"
            )
            header.addWidget(self.reset)
        header.addWidget(self.dismiss)
        root.addLayout(header)
        self.context = label("", "good")
        self.context.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.context)
        self.context.hide()
        self.map_preview = PickerMap(self)
        root.addWidget(self.map_preview)
        self.buttons = {}
        self.nav = QButtonGroup(self)
        self.group_row = groups = row(gap=5)
        for group in GROUPS:
            btn = button(group)
            btn.clicked.connect(lambda checked=False, b=btn: self.select_group(b.text()))
            btn.setCheckable(True)
            self.nav.addButton(btn)
            self.buttons[group] = btn
            groups.addWidget(btn, 1)
        root.addLayout(groups)
        self.auto = OpeningTitle("good")
        root.addWidget(self.auto)
        self.list = OpeningList()
        self.cards = PickerCard(self.list)
        self.list.setItemDelegate(self.cards)
        self.list.setAccessibleName("Choose a build for this match")
        self.list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list.itemClicked.connect(lambda item: self.choose(item.data(Qt.ItemDataRole.UserRole)))
        root.addWidget(self.list, 1)
        self.note = label("", "hint", True)
        root.addWidget(self.note)
        if self.testing:
            self.note.setCursor(Qt.CursorShape.OpenHandCursor)
            self.auto.setCursor(Qt.CursorShape.OpenHandCursor)
            self.map_preview.setCursor(Qt.CursorShape.OpenHandCursor)
            self.gizmo = Gizmo(self, "Resize opening picker", corners_only=True, visual=self)
            self.gizmo.selected.connect(self.select_gizmo)
            self.gizmo.edited.connect(self.resize_picker)
            self.gizmo.finished.connect(self.save_size)
            self.gizmo.reset.connect(self.reset_position)
            for btn in self.buttons.values():
                btn.pressed.connect(self.select_gizmo)

    # Unhandled presses on the panel, including the caption and footer, can
    # move it too. Buttons, cards and the scrollbar keep their usual behavior.
    def mousePressEvent(self, event):
        if self.testing and event.button() == Qt.MouseButton.LeftButton:
            self.title.mousePressEvent(event)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.testing and self.title.origin:
            self.title.mouseMoveEvent(event)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.testing and self.title.origin:
            self.title.mouseReleaseEvent(event)
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.testing and event.button() == Qt.MouseButton.LeftButton:
            self.reset_position()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)

    def nativeEvent(self, event_type, message):
        if not self.testing:
            from ctypes.wintypes import MSG

            if MSG.from_address(int(message)).message == 0x0021:  # WM_MOUSEACTIVATE
                return True, 3  # MA_NOACTIVATE
        return super().nativeEvent(event_type, message)

    def select_group(self, group):
        with self.host.service.lock:
            if self.state.group != group:
                self.state.chosen = 0
            self.state.group = group
            self.state.manual_group = True
        self.refresh()

    def choose(self, key):
        self.done(self.state, key)

    def close_panel(self):
        self.done(self.state, None)

    def display(self, match, area):
        if match is not self.state or not self.isVisible():
            self.state = match
            self.signature = None
            # The other picker may have saved a new size since the last match.
            self.preferred = None
        self.area = area
        self.refresh()
        if not self.isVisible():
            self.show()

    def update_map_preview(self, name, folder):
        name = name if name in LADDER else ""
        if name == self.map_name:
            return
        self.map_name = name
        if not name:
            self.map_preview.set_image(None)
            return
        if name in self.map_cache:
            self.map_preview.set_image(self.map_cache[name], name)
            return
        path = folder / "map-previews" / f"v1-{LADDER[name]}.png"
        if path.is_file() and (cached := map_preview.cached_preview(path)):
            self.map_cache[name] = cached.image
            self.map_preview.set_image(cached.image, name)
            return
        self.map_preview.set_image(None)
        self.jobs.submit(
            "map-preview",
            partial(_map_thumbnail, folder, name, self.host.native),
            lambda result, target=name: self._map_loaded(target, result),
            lambda error, target=name: self._map_failed(target, error),
        )

    def _map_loaded(self, name, result):
        image = result.image if result is not None else None
        self.map_cache[name] = image
        if self.map_name == name and image is not None:
            self.map_preview.set_image(image, name)
            self.place()

    def _map_failed(self, name, error):
        self.map_cache[name] = None

    def shutdown(self):
        self.jobs.shutdown()

    def refresh(self):
        s = self.host.service
        state = self.state
        with s.lock:
            group = state.group
            override = None if self.testing else s.pending_for(state)
            race = "Terran" if self.testing else s.presets.race
            arena = state.arena if not self.testing and s.settings.detect_loading_map else ""
            sig = (
                race,
                group,
                arena,
                state.eligible,
                state.chosen,
                s.revision,
                override,
                self.area,
            )
            if sig == self.signature:
                return
            self.signature = sig
            targets = groups_for(race)
            self.buttons = dict(zip(targets, self.buttons.values(), strict=True))
            for name, btn in self.buttons.items():
                btn.setText(name)
                btn.setVisible(not override)
            self.buttons.get(group, self.buttons[DEFAULT]).setChecked(True)
            self.context.setVisible(bool(override or arena))
            strategy = s.map_choices(state) if arena and not override else []
            if override:
                name = override.arena.removesuffix(" LE")
                self.context.setText(
                    "   ·   ".join(filter(None, (name, override.group, "Next game only")))
                )
            elif arena:
                source = "Strategy" if strategy else "Default"
                self.context.setText(f"{arena.removesuffix(' LE')}   ·   {source}")
            self.list.clear()
            if self.testing:
                scene = self.parentWidget()
                sample = scene.sample
                add_build(self.list, scene.pack, 0, sample, opening(sample), first=True)
                self.auto.setText("Preview   ·   " + sample.name)
                self.auto.setToolTip(self.auto.text())
                self.source = ""
                scene.set_match(ALL_MAPS, group)
                self.update_map_preview("", s.folder)
                self.place()
                return
            keys = s.opening_choices(state)
            saved = s.plan_library.cards
            art = (
                BrowseArt(
                    self.host.pack,
                    race,
                    self.host.browsing.installed if self.host.pack.folder else None,
                )
                if any(isinstance(k, str) for k in keys)
                else None
            )
            for n, key in enumerate(keys):
                if isinstance(key, str):
                    item = add_recording(self.list, art, saved[key], first=n == 0)
                else:
                    b = s.get(key)
                    item = add_build(self.list, self.host.pack, key, b, opening(b), first=n == 0)
                if (
                    not override
                    and group != DEFAULT
                    and key in s.presets.entries(DEFAULT, group)
                    and (not strategy or key != strategy[0])
                ):
                    item.setData(OpeningCard.default_choice, True)
            if state.chosen in keys:
                self.auto.setText("Selected   ·   " + s.target(state.chosen).name)
                self.list.setCurrentRow(keys.index(state.chosen))
            elif keys:
                self.auto.setText("Auto   ·   " + s.target(keys[0]).name)
            else:
                self.auto.setText("No openings assigned")
            self.auto.setToolTip(self.auto.text())
            self.source = (
                "Default"
                if not override and not strategy and s.presets.choices(DEFAULT, group)
                else ""
            )
            target_map = override.arena if override else arena
        self.update_map_preview(target_map, s.folder)
        self.place()

    def select_gizmo(self):
        if self.testing:
            self.parentWidget().select(self.gizmo)

    def set_zoom(self, zoom):
        if self.zoom == zoom:
            return
        self.zoom = zoom
        self.setStyleSheet(scale_style(self.base_style, zoom))
        self.title.setMinimumHeight(round(30 * zoom))
        self.cards.zoom = zoom
        self.list.doItemsLayout()
        self.list.viewport().update()
        self.header.setSpacing(round(10 * zoom))
        self.group_row.setSpacing(round(5 * zoom))
        self.map_preview.zoom = zoom
        self.map_preview.update()

    def place(self):
        rect = self.area
        width = min(436, max(348, round(rect.width() * 0.33)), rect.width() - 24)
        compact = rect.height() < 860
        short = rect.height() < 740
        gap = 4 if compact else 6
        pad = 4 if short else 6 if compact else 10
        top = 6 if short else min(24, rect.height() // 60)
        # Size in logical pixels so 4K with Windows scaling remains usable.
        natural = clamp(min(rect.width() / 2048, rect.height() / 1152), 1, 1.65)
        if self.preferred is None:
            # QSettings INI values can be strings after a full restart.
            try:
                value = float(self.memory.value(PICKER_SCALE, 0))
            except (TypeError, ValueError, OverflowError):
                value = 0
            if 0.8 <= value <= 3:
                self.preferred = value
        # Keep a stable aspect during the drag. Extra builds are still scrollable.
        chrome = 83 if short else 130 if compact else 145
        if self.context.isVisibleTo(self) and self.buttons[DEFAULT].isVisibleTo(self):
            # A detected map keeps the matchup buttons below its caption.
            chrome += 24
        map_edge = 68 if short else 88 if compact else 108
        if self.map_preview.isVisibleTo(self):
            chrome += map_edge + gap
        rows = max(
            1,
            min(4, (round((rect.height() * 0.36 - top) / natural) - chrome) // OpeningCard.height),
        )
        if self.context.isVisibleTo(self):
            rows = max(2, rows)
        height = chrome + min(rows, max(1, self.list.count())) * OpeningCard.height
        self.auto.setVisible(not short)
        self.note.setVisible(not short)
        height = min(height, rect.height() - 32)
        if self.list.count() * OpeningCard.height > height - chrome:
            note = f"Scroll to see all {self.list.count()} openings."
        else:
            note = (
                "Size and position save automatically."
                if self.testing
                else "Click to choose for this match only."
            )
        self.note.setText("   ·   ".join(filter(None, [self.source, note])))
        self.base_width = width
        limit = min(3, rect.width() / width, rect.height() / height)
        zoom = clamp(self.preferred or natural, 0.8, limit)
        self.set_zoom(zoom)
        if self.map_preview.isVisibleTo(self):
            self.map_preview.setFixedHeight(round(map_edge * zoom))
        self.layout().setContentsMargins(
            round(12 * zoom), round(pad * zoom), round(12 * zoom), round(pad * zoom)
        )
        self.layout().setSpacing(round(gap * zoom))
        # A top-level picker retains the last native minimum until the layout
        # has processed both the scaled controls and the matchup buttons.
        self.layout().activate()
        self.resize(round(width * zoom), round(height * zoom))
        if self.testing:
            self.gizmo.sync(self.rect(), 0.8 * width, width * limit)
            self.gizmo.raise_()
        if self.title.origin or (self.testing and self.gizmo.drag):
            self.move_inside(self.pos())
            return
        pos = self.memory.value(POSITION)
        if isinstance(pos, QPointF) and 0 <= pos.x() <= 1 and 0 <= pos.y() <= 1:
            self.move(anchored(rect, self.size(), pos).topLeft())
        else:
            right = 10 if rect.width() < 1080 else min(42, rect.width() // 40)
            self.move_inside(QPoint(rect.right() + 1 - self.width() - right, rect.top() + top))

    def move_inside(self, pos):
        self.move(fit(self.area, QRect(pos, self.size())).topLeft())

    def resize_picker(self, rect, _):
        self.preferred = clamp(rect.width() / self.base_width, 0.8, 3)
        self.place()
        self.move_inside(rect.topLeft())
        self.note.setText(f"Picker size   ·   {self.zoom:.0%}")

    def save_size(self):
        if self.preferred is not None:
            self.memory.setValue(PICKER_SCALE, self.preferred)
        self.save_position()

    def save_position(self):
        self.memory.setValue(POSITION, anchor(self.area, self.geometry()))
        self.memory.sync()
        if self.testing:
            self.note.setText(f"Saved   ·   {self.zoom:.0%}   ·   Drag a corner to resize")

    def reset_position(self):
        self.memory.remove(POSITION)
        self.memory.remove(PICKER_SCALE)
        self.memory.sync()
        self.preferred = None
        self.select_gizmo()
        self.place()
        self.note.setText("Default size and position restored")


class MatchOverlay:
    def __init__(self, host):
        self.host = host
        self.service = host.service
        self.picker = None
        self.preview = None
        self.scene = None
        self.title_reader = TitleReader()
        self.pending = None
        self.expiry = 0

    def test(self, settings):
        if self.preview is None:
            self.scene = LoadingPreview(settings)
            self.preview = Picker(self.host, self.test_choice, backdrop=self.scene)
        self.scene.begin(self.preview, Match(group=settings.sample.matchup))
        self.host.tick()

    def release_preview(self, settings):
        if self.scene is not None and self.scene.parentWidget() is settings:
            self.stop_test()
            self.scene.deleteLater()
            self.scene = self.preview = None

    @property
    def testing(self):
        return self.scene is not None and self.scene.isVisible()

    def stop_test(self):
        if self.testing:
            self.scene.reject()

    def test_choice(self, match, key):
        self.stop_test()

    def done(self, match, key):
        with self.service.lock:
            if key and match is not self.pending:
                self.service.pick(match, key)
            elif key:
                match.chosen = key
            match.dismissed = True
        self.picker.hide()

    def shortcut(self):
        s = self.service
        state = s.snapshot()
        if self.host.trial or QApplication.activeModalWidget():
            return
        if self.picker and self.picker.isVisible():
            self.picker.close_panel()
            return
        if (
            not s.settings.loading_enabled
            or state["manual"]
            or state["hidden"]
            or not s.picker_enabled
            or state["status"] in ("Replay", "Complete")
        ):
            return
        if not self.game_area():
            return
        match = s.clock.match
        if match and match.loading:
            match.dismissed = False
        elif not match:
            if self.pending is None or monotonic() >= self.expiry:
                self.pending = Match()
            self.pending.dismissed = False
            self.expiry = monotonic() + 30
        self.host.tick()

    def game_area(self):
        hwnd = find_game() if self.host.native else None
        rect = bounds(hwnd, "") if hwnd or not self.host.native else None
        return rect if rect and rect.width() >= 420 and rect.height() >= 400 else None

    def update_picker(self, state, now):
        s = self.service
        match = s.clock.match
        if self.pending and (
            not s.settings.loading_enabled
            or now >= self.expiry
            or (not s.picker_enabled and not (match and match.override))
            or (match and match.eligible is False)
            or state["manual"]
            or state["status"] == "Replay"
        ):
            self.pending = None
        if self.pending and match:
            with s.lock:
                pending = self.pending
                if pending.manual_group:
                    match.manual_group = True
                    match.group = pending.group
                match.chosen = pending.chosen
                match.dismissed = pending.dismissed
                if pending.chosen and not match.loading:
                    match.frozen = None
                self.pending = None
        candidate = match or self.pending
        loading = (
            candidate is not None
            and candidate.loading
            and candidate.eligible is not False
            and not candidate.dismissed
            and s.picker_enabled
            and not self.host.trial
            and not self.testing
            and not state["manual"]
            and not state["hidden"]
            and not QApplication.activeModalWidget()
            and (candidate is self.pending or state["status"] == "Menu / loading")
        )
        if self.host.native and (self.title_reader.pending or (loading and s.has_map_plan)):
            self.title_reader.update(s, match if loading else None, now)
        if loading and s.settings.loading_enabled and (area := self.game_area()):
            if self.picker is None:
                self.picker = Picker(self.host, self.done)
            self.picker.display(candidate, area)
            return
        if self.picker:
            self.picker.hide()

    def close(self):
        self.title_reader.close()
        for widget in (self.picker, self.preview, self.scene):
            if widget:
                if hasattr(widget, "shutdown"):
                    widget.shutdown()
                if widget is not self.preview:
                    widget.close()
                    widget.deleteLater()
        self.scene = self.preview = self.picker = None
