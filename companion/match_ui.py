"""Foreground-only loading choices and optional, click-through reference details."""

from time import perf_counter as monotonic

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QButtonGroup, QGridLayout, QLabel, QWidget

from .loading_preview import LoadingPreview
from .map_title import request_title
from .maps import ALL_MAPS, DEFAULT, GROUPS, LADDER_MAPS, Match
from .maps_ui import add_build
from .model import stamp
from .planning.catalog import opening, timeline_goals
from .planning.counts import counts_for
from .planning.production import Production
from .sidebar import OpeningCard, OpeningList, OpeningTitle
from .widgets import STYLE, box, button, label, row
from .windows import bounds, find_game

POSITION = "maps/pickerAnchor"


class PickerGrip(QLabel):
    """Keep dragging on the header separate from clicking builds or choosing a map."""

    def __init__(self, picker):
        super().__init__("DRAG TO MOVE" if picker.testing else "CHOOSE OPENING", picker)
        self.picker = picker
        self.origin = None
        self.setObjectName("pickerGrip")
        self.setAccessibleName("Move opening picker")
        self.setToolTip(
            "Drag to move · Arrow keys for fine adjustments" if picker.testing else "Drag to move"
        )
        self.setCursor(Qt.OpenHandCursor)
        self.setMinimumHeight(30)
        if picker.testing:
            self.setFocusPolicy(Qt.StrongFocus)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#74d9ff"))
            for x in (4, 10):
                for dy in (-6, 0, 6):
                    p.drawRect(x, self.height() // 2 + dy - 1, 3, 3)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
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
        self.setStyleSheet(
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
        header = row(self.title)
        header.setStretch(0, 1)
        if self.testing:
            self.reset = button("Reset position", self.reset_position, "flat")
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
        groups = row(gap=5)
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
        self.list.setAccessibleName("Choose a build for this match")
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.itemClicked.connect(lambda item: self.choose(item.data(Qt.UserRole)))
        root.addWidget(self.list, 1)
        self.note = label("", "hint", True)
        root.addWidget(self.note)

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

    def place(self):
        rect = self.area
        width = min(436, max(348, round(rect.width() * 0.33)), rect.width() - 24)
        compact = rect.height() < 860
        short = rect.height() < 740 and not self.location.isChecked()
        gap = 4 if compact else 6
        pad = 4 if short else 6 if compact else 10
        self.layout().setContentsMargins(12, pad, 12, pad)
        self.layout().setSpacing(gap)
        top = 6 if short else min(24, rect.height() // 60)
        # The opponent panel starts about 36% down the loading screen.
        # Fit whole cards above it, keeping longer lists scrollable.
        chrome = 110 if short else 164 if compact else 180
        rows = max(1, min(4, (round(rect.height() * 0.36) - top - chrome) // OpeningCard.height))
        height = chrome + min(rows, max(1, self.list.count())) * OpeningCard.height
        extra = self.locations.sizeHint().height() + gap if self.location.isChecked() else 0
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
                    "Placement saves automatically."
                    if self.testing
                    else "Click to choose for this match only."
                )
        self.note.setText("   ·   ".join(filter(None, [self.source, note])))
        self.resize(width, height)
        if self.title.origin:
            self.move_inside(self.pos())
            return
        # Fractions of free travel preserve edge alignment when the list height,
        # display scale or the size of the game client changes.
        dx = max(0, rect.width() - self.width())
        dy = max(0, rect.height() - self.height())
        pos = self.memory.value(POSITION)
        if isinstance(pos, QPointF) and 0 <= pos.x() <= 1 and 0 <= pos.y() <= 1:
            offset = QPoint(round(dx * pos.x()), round(dy * pos.y()))
        else:
            right = 10 if rect.width() < 1080 else min(42, rect.width() // 40)
            offset = QPoint(max(0, dx - right), min(dy, top))
        self.move(rect.topLeft() + offset)

    def move_inside(self, pos):
        origin = self.area.topLeft()
        extent = self.area.size() - self.size()
        limit = origin + QPoint(max(0, extent.width()), max(0, extent.height()))
        self.move(
            max(origin.x(), min(pos.x(), limit.x())), max(origin.y(), min(pos.y(), limit.y()))
        )

    def save_position(self):
        offset = self.pos() - self.area.topLeft()
        extent = self.area.size() - self.size()
        pos = QPointF(offset.x() / max(1, extent.width()), offset.y() / max(1, extent.height()))
        self.memory.setValue(POSITION, pos)
        self.memory.sync()
        if self.testing:
            self.note.setText("Position saved   ·   Drag again to adjust")

    def reset_position(self):
        self.memory.remove(POSITION)
        self.memory.sync()
        self.place()
        self.note.setText("Default position restored")


def beside_strip(rect, strip, width, height):
    """Anchor a details panel to the closest free side of the configured strip."""
    candidates = [
        QRect(strip.right() - width + 1, strip.top() - height - 8, width, height),
        QRect(strip.right() - width + 1, strip.bottom() + 9, width, height),
        QRect(strip.left() - width - 8, strip.top(), width, height),
        QRect(strip.right() + 9, strip.top(), width, height),
    ]
    for area in candidates:
        area.moveLeft(max(rect.left(), min(area.left(), rect.right() - width + 1)))
        area.moveTop(max(rect.top(), min(area.top(), rect.bottom() - height + 1)))
        if rect.contains(area) and not area.intersects(strip):
            return area
    return None


class Details(QWidget):
    """Reference data only. There are no live unit counts in the local client API."""

    def __init__(self):
        super().__init__(
            None,
            Qt.Tool
            | Qt.WindowStaysOnTopHint
            | Qt.FramelessWindowHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet(STYLE)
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

    def display(self, area, strip, elapsed, build, pack):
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
                    icon.setPixmap(pack.icon(cue).pixmap(26, 26))
                    when.setText(stamp(cue.at))
                    title.setText(cue.label + (f"   ·   {cue.supply} supply" if cue.supply else ""))
        self.units.highlight(elapsed)
        width = min(max(strip.width(), 376), 560, area.width())
        height = 266 if self.units.enabled else 194
        target = beside_strip(area, strip, width, height)
        if target is None:
            self.hide()
        else:
            if target != self.geometry():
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
            self.details.display(
                area, strip, state["elapsed"], self.service.get(state["id"]), self.host.pack
            )
        elif self.details:
            self.details.hide()

    def close(self):
        for widget in (self.picker, self.scene, self.details):
            if widget:
                widget.close()
                widget.deleteLater()
        self.scene = self.preview = self.picker = self.details = None
