"""Foreground-only loading choices and optional, click-through reference details."""

from time import perf_counter as monotonic

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QGridLayout,
    QLabel,
    QStyleOptionViewItem,
    QWidget,
)

from .loading_preview import LoadingPreview
from .map_title import request_title
from .maps import ALL_MAPS, DEFAULT, GROUPS, LADDER_MAPS, Match
from .maps_ui import add_build
from .model import stamp
from .planning.catalog import opening, timeline_goals
from .planning.counts import counts_for
from .planning.production import Production
from .sidebar import OpeningCard, OpeningList, OpeningTitle
from .transforms import (
    PICKER_SCALE,
    REFERENCE,
    Gizmo,
    anchor,
    anchored,
    clamp,
    fit,
    read_view,
    scale_style,
)
from .widgets import STYLE, box, button, label, row
from .windows import bounds, find_game

POSITION = "maps/pickerAnchor"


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
    """Keep dragging on the header separate from clicking builds or choosing a map."""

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
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumHeight(30)
        if picker.testing:
            self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setPen(Qt.NoPen)
            p.translate(0, self.height() / 2)
            p.scale(self.picker.zoom, self.picker.zoom)
            p.setBrush(QColor("#74d9ff"))
            for x in (4, 10):
                for dy in (-6, 0, 6):
                    p.drawRect(x, dy - 1, 3, 3)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.picker.select_gizmo()
            self.origin = event.globalPosition().toPoint(), self.picker.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.origin and event.buttons() & Qt.LeftButton:
            start, pos = self.origin
            self.picker.move_inside(pos + event.globalPosition().toPoint() - start)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.origin:
            self.end_drag()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.picker.testing and event.button() == Qt.LeftButton:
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
            self.setCursor(Qt.OpenHandCursor)
            if self.picker.pos() != pos:
                self.picker.save_position()

    def keyPressEvent(self, event):
        step = {
            Qt.Key_Left: QPoint(-1, 0),
            Qt.Key_Right: QPoint(1, 0),
            Qt.Key_Up: QPoint(0, -1),
            Qt.Key_Down: QPoint(0, 1),
        }.get(event.key())
        if self.picker.testing and step is not None:
            self.picker.select_gizmo()
            self.picker.move_inside(
                self.picker.pos() + step * (10 if event.modifiers() & Qt.ShiftModifier else 1)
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
            Qt.Widget
            if backdrop is not None
            else Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.host = host
        self.done = done
        self.testing = backdrop is not None
        self.memory = host.geometry_memory.settings
        self.state = None
        self.signature = None
        self.setAttribute(Qt.WA_ShowWithoutActivating, not self.testing)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("openingPicker")
        self.setWindowTitle("SC2 Companion · Opening picker")
        self.zoom = 0
        self.preferred = None
        self.base_style = (
            STYLE
            + """
            QWidget#openingPicker {border:1px solid #4986b5; border-top:2px solid #71cefa;
                background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #142f4d,stop:0.25 #0c1929,stop:1 #091420);}
            QWidget#mapChoices {background:transparent;}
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
        self.location = button("All maps", self.toggle_maps, tip="Choose this match’s map")
        self.location.setCheckable(True)
        root.addWidget(self.location)
        self.locations = QWidget()
        self.locations.setObjectName("mapChoices")
        grid = QGridLayout(self.locations)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        self.map_buttons = {}
        for n, arena in enumerate((ALL_MAPS, *LADDER_MAPS)):
            btn = button(arena.removesuffix(" LE"), lambda a=arena: self.select_map(a))
            self.map_buttons[arena] = btn
            grid.addWidget(btn, n // 2, n % 2)
        root.addWidget(self.locations)
        self.locations.hide()
        self.buttons = {}
        self.nav = QButtonGroup(self)
        self.group_row = groups = row(gap=5)
        for group in GROUPS:
            btn = button(group, lambda g=group: self.select_group(g))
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
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.itemClicked.connect(lambda item: self.choose(item.data(Qt.UserRole)))
        root.addWidget(self.list, 1)
        self.note = label("", "hint", True)
        root.addWidget(self.note)
        if self.testing:
            self.note.setCursor(Qt.OpenHandCursor)
            self.auto.setCursor(Qt.OpenHandCursor)
            self.gizmo = Gizmo(self, "Resize opening picker", corners_only=True, visual=self)
            self.gizmo.selected.connect(self.select_gizmo)
            self.gizmo.edited.connect(self.resize_picker)
            self.gizmo.finished.connect(self.save_size)
            self.gizmo.reset.connect(self.reset_position)
            for btn in (self.location, *self.buttons.values()):
                btn.pressed.connect(self.select_gizmo)

    # Unhandled presses on the panel, including the caption and footer, can
    # move it too. Buttons, cards and the scrollbar keep their usual behavior.
    def mousePressEvent(self, event):
        if self.testing and event.button() == Qt.LeftButton:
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
        if self.testing and event.button() == Qt.LeftButton:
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

    def toggle_maps(self):
        self.locations.setVisible(self.location.isChecked())
        self.refresh()

    def select_map(self, arena):
        with self.host.service.lock:
            if (self.state.arena or ALL_MAPS) != arena:
                self.state.chosen = 0
            self.state.arena = arena
            self.state.manual_map = True
        self.location.setChecked(False)
        self.toggle_maps()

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
            self.location.setChecked(False)
            self.locations.hide()
        self.area = area
        self.refresh()
        if not self.isVisible():
            self.show()

    def refresh(self):
        s = self.host.service
        state = self.state
        with s.lock:
            arena = state.arena or ALL_MAPS
            group = state.group
            sig = (arena, group, state.chosen, s.revision, self.location.isChecked(), self.area)
            if sig == self.signature:
                return
            self.signature = sig
            self.buttons[group].setChecked(True)
            self.location.setText(
                f"{arena}     ▴" if self.location.isChecked() else f"{arena}     ▾"
            )
            for name, btn in self.map_buttons.items():
                btn.setText(("◆  " if name in s.presets.lists else "") + name.removesuffix(" LE"))
            available = s.presets.choices(arena, group)
            chosen = available or s.presets.choices(arena, DEFAULT)
            keys = [k for k in chosen if k in s.builds]
            if not keys and (key := s.active or (s.selected if self.testing else 0)):
                keys.append(key)
            self.list.clear()
            for n, key in enumerate(keys):
                b = s.get(key)
                add_build(self.list, self.host.pack, key, b, opening(b), first=n == 0)
            if state.chosen in s.builds:
                self.auto.setText("Selected   ·   " + s.get(state.chosen).name)
                if state.chosen in keys:
                    self.list.setCurrentRow(keys.index(state.chosen))
            elif keys:
                self.auto.setText("Auto   ·   " + s.get(keys[0]).name)
            else:
                self.auto.setText("No openings assigned")
            self.auto.setToolTip(self.auto.text())
            source = ""
            if not available:
                source = (
                    "Default list" if chosen else "Armed fallback" if s.active else "Preview only"
                )
            elif arena != ALL_MAPS and not s.presets.entries(arena, group):
                source = "All maps"
            self.source = source
        if self.testing:
            self.parentWidget().set_match(arena, group)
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
        self.locations.layout().setSpacing(round(4 * zoom))
        self.header.setSpacing(round(10 * zoom))
        self.group_row.setSpacing(round(5 * zoom))

    def place(self):
        rect = self.area
        width = min(436, max(348, round(rect.width() * 0.33)), rect.width() - 24)
        compact = rect.height() < 860
        short = rect.height() < 740 and not self.location.isChecked()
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
        chrome = 116 if short else 166 if compact else 186
        rows = max(
            1,
            min(4, (round((rect.height() * 0.36 - top) / natural) - chrome) // OpeningCard.height),
        )
        height = chrome + min(rows, max(1, self.list.count())) * OpeningCard.height
        map_rows = (len(self.map_buttons) + 1) // 2
        extra = map_rows * 30 + (map_rows - 1) * 4 + gap if self.location.isChecked() else 0
        maps_only = bool(extra) and chrome + OpeningCard.height + extra > rect.height() - 32
        self.auto.setVisible(not maps_only and not short)
        self.note.setVisible(not short)
        self.list.setVisible(not maps_only)
        if maps_only:
            height = chrome + extra
            note = "Choose a map to see its openings."
        else:
            height = min(height + extra, rect.height() - 32)
            if self.list.count() * OpeningCard.height > height - chrome - extra:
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
        self.layout().setContentsMargins(
            round(12 * zoom), round(pad * zoom), round(12 * zoom), round(pad * zoom)
        )
        self.layout().setSpacing(round(gap * zoom))
        # A top-level picker retains the last native minimum until the layout
        # has processed both the scaled controls and the map grid visibility.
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


def reference_rect(area, strip, view, has_units=True):
    """Preserve the user's location when possible and keep the cue strip readable."""
    height = 266 if has_units else 194
    if view is None:
        width = min(max(strip.width(), 376), 560, area.width())
        scale = 1
    else:
        scale = clamp(view.height() / 266, 0.8, 2.5)
        width = clamp(view.width(), 376 * scale, 560 * scale)
    # A size saved on a larger monitor can cover every free side. Fit it
    # temporarily in the largest available gap without rewriting the preference.
    free_x = max(strip.left() - area.left(), area.right() - strip.right()) - 8
    free_y = max(strip.top() - area.top(), area.bottom() - strip.bottom()) - 8
    w, h = round(width), round(height * scale)
    if w < 1 or h < 1:
        return None
    ratio = min(1, area.width() / w, area.height() / h, max(free_x / w, free_y / h))
    if h * ratio < height * 0.65:
        return None
    w, h = round(w * ratio), round(h * ratio)
    if view is None:
        x, y = strip.right() - w + 1, strip.top()
    else:
        point = QPointF(clamp(view.x(), 0, 1), clamp(view.y(), 0, 1))
        target = anchored(area, QSize(w, h), point)
        if not target.intersects(strip):
            return target
        x, y = target.x(), target.y()
    sides = [
        QRect(x, strip.top() - h - 8, w, h),
        QRect(x, strip.bottom() + 9, w, h),
        QRect(strip.left() - w - 8, y, w, h),
        QRect(strip.right() + 9, y, w, h),
    ]
    if view is not None:
        # Slide along the nearest edge while dragging instead of teleporting above.
        sides.sort(key=lambda r: (r.topLeft() - target.topLeft()).manhattanLength())
    for candidate in sides:
        result = fit(area, candidate)
        if not result.intersects(strip):
            return result
    return None


class Details(QWidget):
    """Reference data only. There are no live unit counts in the local client API."""

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.Widget
            if parent is not None
            else Qt.Tool
            | Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.zoom = 0
        self.setAttribute(Qt.WA_StyledBackground)
        self.setWindowTitle("SC2 Companion · Reference")
        layout = box(self, 12, 6)
        self.header = label("REFERENCE", "small")
        self.time = label("", "clock")
        layout.addLayout(row(self.header, None, self.time))
        self.name = OpeningTitle("head")
        self.goal = OpeningTitle("good")
        self.units = Production()
        layout.addWidget(self.name)
        layout.addWidget(self.goal)
        layout.addWidget(self.units, 1)
        self.actions = []
        for _ in range(3):
            icon, when, title = label(), label("", "good"), OpeningTitle("hint")
            when.setMinimumWidth(45)
            layout.addLayout(row(icon, when, title))
            self.actions.append((icon, when, title))
        self.signature = self.second = None

    def resize_content(self, zoom):
        if self.zoom == zoom:
            return
        self.zoom = zoom
        self.setStyleSheet(scale_style(STYLE, zoom))
        pad = round(12 * zoom)
        self.layout().setContentsMargins(pad, pad, pad, pad)
        self.layout().setSpacing(round((6 if self.units.enabled else 4) * zoom))
        self.units.setMinimumHeight(round(38 * zoom))
        for _, when, _ in self.actions:
            when.setMinimumWidth(round(45 * zoom))
        self.second = None

    def display(self, area, strip, elapsed, build, pack, view=None):
        if self.signature != (id(build), pack):
            self.signature = (id(build), pack)
            self.second = None
            self.name.setText(build.name)
            self.goals = timeline_goals(build)
            self.events = build.visible
            track = counts_for(build)
            self.header.setText(
                "REPLAY REFERENCE" if track and not track.sheet else "OPENING REFERENCE"
            )
            self.units.load(pack, track)
            self.units.setVisible(track is not None)
            self.zoom = 0
        target = reference_rect(area, strip, view, self.units.enabled)
        if target is None:
            self.hide()
            return
        self.resize_content(target.height() / (266 if self.units.enabled else 194))
        second = int(elapsed)
        if self.second != second:
            self.second = second
            self.time.setText(stamp(elapsed))
            goal = next(
                (m for m in sorted(self.goals, key=lambda g: g.at) if m.at >= elapsed),
                self.goals[0] if self.goals else None,
            )
            self.goal.setText(f"{stamp(goal.at)}    {goal.title}" if goal else opening(build).title)
            upcoming = [event for event in self.events if event.at >= second][:3]
            for i, controls in enumerate(self.actions):
                for w in controls:
                    w.setVisible(i < len(upcoming))
                if i < len(upcoming):
                    cue = upcoming[i]
                    icon, when, title = controls
                    side = round(26 * self.zoom)
                    icon.setPixmap(pack.icon(cue).pixmap(side, side))
                    when.setText(stamp(cue.at))
                    title.setText(cue.label + (f"   ·   {cue.supply} supply" if cue.supply else ""))
        self.units.highlight(elapsed)
        if target != self.geometry():
            # Flush stale top-level minimums before restoring a smaller size.
            self.layout().activate()
            self.setGeometry(target)
        if not self.isVisible():
            self.show()


class MatchOverlay:
    def __init__(self, host):
        self.host = host
        self.service = host.service
        self.picker = None
        self.preview = None
        self.scene = None
        self.details = None
        self.expanded = False
        self.details_clock = None
        self.pending = None
        self.expiry = 0
        self.attempt = None

    def test(self, arena):
        if self.preview is None:
            self.scene = LoadingPreview(self.host)
            self.preview = Picker(self.host, self.test_choice, backdrop=self.scene)
        self.scene.begin(self.preview, Match(arena=arena))
        self.host.tick()

    @property
    def testing(self):
        return self.scene is not None and self.scene.isVisible()

    def stop_test(self):
        if self.testing:
            self.scene.reject()

    def test_choice(self, match, key):
        self.stop_test()
        if key and key in self.service.builds:
            self.host.maps.hint.setText(
                "Test choice   ·   "
                + self.service.get(key).name
                + "   ·   Your armed build is unchanged."
            )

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
        if state["visible"]:
            if self.host.native and not state["manual"] and not self.game_area()[1]:
                return
            self.expanded = not self.expanded
            self.details_clock = s.clock
            self.host.tick()
            return
        if (
            state["manual"]
            or state["hidden"]
            or not state["active"]
            or not s.presets.enabled
            or not s.presets.lists
            or state["status"] in ("Replay", "Complete")
        ):
            return
        if not self.game_area()[1]:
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
        return hwnd, rect if rect and rect.width() >= 420 and rect.height() >= 400 else None

    def update_picker(self, state, now):
        s = self.service
        match = s.clock.match
        if self.pending and (
            now >= self.expiry
            or not s.active
            or state["manual"]
            or state["status"] == "Replay"
            or not s.presets.enabled
        ):
            self.pending = None
        if self.pending and match:
            with s.lock:
                pending = self.pending
                if pending.manual_map:
                    match.manual_map = True
                    match.arena = pending.arena
                if pending.manual_group:
                    match.manual_group = True
                    match.group = pending.group
                match.chosen = pending.chosen
                match.dismissed = pending.dismissed
                match.locked = 0
                self.pending = None
        candidate = match or self.pending
        if (
            candidate
            and candidate.loading
            and not candidate.dismissed
            and s.active
            and s.presets.lists
            and s.presets.enabled
            and not self.host.trial
            and not self.testing
            and not state["manual"]
            and not state["hidden"]
            and not QApplication.activeModalWidget()
            and (candidate is self.pending or state["status"] == "Menu / loading")
        ):
            hwnd, area = self.game_area()
            if area:
                if (
                    hwnd
                    and match
                    and match.screen_loading
                    and s.presets.read_title
                    and not match.arena
                    and not match.manual_map
                    and self.attempt is not match
                ):
                    self.attempt = match
                    request_title(s, match, hwnd, area)
                if self.picker is None:
                    self.picker = Picker(self.host, self.done)
                self.picker.display(candidate, area)
                return
        if self.picker:
            self.picker.hide()

    def update_details(self, state, area, strip):
        if self.details_clock is not self.service.clock or state["status"] in (
            "Complete",
            "Inactive",
            "Replay",
            "Waiting for SC2",
            "Menu / loading",
        ):
            self.expanded = False
        if (
            self.expanded
            and state["visible"]
            and area
            and strip
            and not self.host.trial
            and state["id"] in self.service.builds
        ):
            if self.details is None:
                self.details = Details()
                self.reference_view = read_view(self.host.geometry_memory.settings, REFERENCE)
            self.details.display(
                area,
                strip,
                state["elapsed"],
                self.service.get(state["id"]),
                self.host.pack,
                self.reference_view,
            )
        elif self.details:
            self.details.hide()

    def close(self):
        for widget in (self.picker, self.scene, self.details):
            if widget:
                widget.close()
                widget.deleteLater()
        self.scene = self.preview = self.picker = self.details = None
