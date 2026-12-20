"""Local first-run objectives and the shared, resizable right-hand panel."""

from math import pi, sin

from PySide6.QtCore import QEvent, QLineF, QPointF, QRectF, QSettings, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QListWidget,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QStyle,
    QWidget,
)

from .maps import DEFAULT, GROUPS
from .planning.profiles import PROFILES, REPLAY_DEFAULTS, TANK_DROP
from .widgets import Toggle, box, button, card, label, row

TANK_NAME = REPLAY_DEFAULTS[TANK_DROP][0]
FIRST_MATCH = {
    "find": (
        "Add your first Build Card",
        "Open Discover → Openings or import a replay, then choose Save opening.",
    ),
    "default": (
        "Use your Build Card",
        "In Library, choose Use as default to set your Game Plan default.",
    ),
    "matchups": (
        "Set up every matchup",
        "In Game Plan, put a Build Card in the Default row for TvT, TvP and TvZ.",
    ),
    "overlay": (
        "Customize in-game overlay",
        "Open Settings and highlight the in-game overlay preview.",
    ),
    "placement": ("Adjust the overlay", "Move or resize the strip, then choose Apply in Settings."),
    "picker": (
        "Customize loading screen",
        "Open Settings and highlight the loading screen preview.",
    ),
    "match": (
        "Play with a Build Card",
        "Start a regular Faster game in SC2 with your Build Card selected.",
    ),
}
EXPLORE = {
    "discover": (
        "Explore a tournament",
        "In Discover, preview a tournament replay or either opening.",
    ),
    "save": (
        "Save another opening",
        "In Discover → Openings, choose a player and select Save opening.",
    ),
    "practice": ("Start and reset practice", "Start manual practice, then reset the clock."),
}
GOALS = FIRST_MATCH | EXPLORE
DEFAULT_WIDTH = 280
# Leave room for both section counts even when a vertical scrollbar appears.
MIN_WIDTH = 232
CLOSE_BELOW = 100
GRIP = 18
CONTENT_MIN = 870


def is_tank_drop(build):
    # A renamed library entry is still the same opening. The other player is also Terran.
    return build is not None and (build.origin, build.team) == PROFILES[TANK_DROP][:2]


class GuideCue(QWidget):
    """Draw over the real controls without intercepting clicks or moving the layout."""

    SPOTLIGHT_MS = 2600

    def __init__(self, target, source, *, item=None, spotlight=True):
        super().__init__(target.window())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.target = target
        self.source = source
        self.spotlight = spotlight
        self.index = target.indexFromItem(item) if item is not None else None
        if self.index is not None:
            target.model().modelAboutToBeReset.connect(self.cancel)
            target.verticalScrollBar().valueChanged.connect(self.cancel)
            target.currentRowChanged.connect(self.cancel)
        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.motion = target.style().styleHint(QStyle.StyleHint.SH_Widget_Animate, None, target)
        # Distance and paint coordinates are logical pixels. Qt applies display scaling once.
        distance = QLineF(self.origin, self.landing(self.target_rect())).length()
        travel = min(1250 if spotlight else 950, 440 + round(distance * 0.30))
        self.travel = travel if self.motion else 0
        hold = self.SPOTLIGHT_MS if spotlight else (150 if self.motion else 0)
        self.animation.setDuration(self.travel + hold)
        self.animation.valueChanged.connect(self.update)
        self.animation.finished.connect(self.cancel)
        target.clicked.connect(self.cancel)

    @classmethod
    def current(cls, host):
        cues = host.findChildren(cls, options=Qt.FindChildOption.FindDirectChildrenOnly)
        return next((cue for cue in cues if not cue.isHidden()), None)

    @classmethod
    def clear(cls, host):
        if previous := cls.current(host):
            previous.cancel()

    def start(self):
        self.clear(self.parentWidget())
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        QApplication.instance().installEventFilter(self)
        self.animation.start()

    def cancel(self):
        QApplication.instance().removeEventFilter(self)
        self.animation.stop()
        self.hide()
        self.deleteLater()

    def eventFilter(self, obj, event):
        # A new command always wins over pending navigation. Never consume the input.
        kind = event.type()
        if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress, QEvent.Type.Shortcut) or (
            kind == QEvent.Type.Hide
            and (
                obj in (self.target, self.parentWidget())
                or (obj is self.source and not self.spotlight)
            )
        ):
            self.cancel()
        elif kind == QEvent.Type.Resize and obj is self.parentWidget():
            self.setGeometry(obj.rect())
        return False

    @property
    def origin(self):
        # A resize can move either end mid-flight. For a list, leave from the selected row.
        source = self.source
        if isinstance(source, QListWidget) and source.currentItem() is not None:
            point = source.visualItemRect(source.currentItem()).center()
            source = source.viewport()
        else:
            point = source.rect().center()
        host = self.parentWidget()
        pos = source.mapTo(host, point)
        # A previous page can be hidden and still have its pre-resize geometry.
        return QPointF(min(host.width() - 1, pos.x()), min(host.height() - 1, pos.y()))

    def target_rect(self):
        target = self.target
        if self.index is not None:
            area = target.visualRect(self.index).adjusted(0, 1, -5, -6)
            target = target.viewport()
            area = area.intersected(target.rect())
        else:
            area = target.rect()
        rect = QRectF(area)
        rect.moveTopLeft(QPointF(target.mapTo(self.parentWidget(), area.topLeft())))
        return rect

    def landing(self, rect):
        # Just inside the hit area, clear of the label. Clicking the ball clicks the control.
        right = self.index is not None or self.origin.x() >= rect.center().x()
        return QPointF(rect.right() - 4 if right else rect.left() + 4, rect.center().y())

    def paint_ball(self, p, rect, elapsed, gold, pulse):
        radius = max(10, min(18, self.width() / 175))
        end = pos = self.landing(rect)
        p.setPen(Qt.PenStyle.NoPen)
        if elapsed < self.travel:
            u = elapsed / self.travel
            u = u * u * (3 - 2 * u)
            path = QLineF(self.origin, end)
            bend = (QPointF(self.rect().center()) - path.center()) * 0.10
            pos = path.pointAt(u) + bend * sin(pi * u)
            # Keep the trail connected even on a full-width 4K crossing.
            tail = QLineF(pos, path.p1())
            if tail.length() > 1:
                tail.setLength(min(tail.length(), 12 * radius * sin(pi * u)))
                normal = tail.normalVector().unitVector()
                side = (normal.p2() - pos) * (radius * 0.75)
                trail = QLinearGradient(tail.p2(), pos)
                trail.setColorAt(0, Qt.GlobalColor.transparent)
                trail.setColorAt(1, gold)
                p.setBrush(trail)
                p.drawPolygon(QPolygonF([tail.p2(), pos + side, pos - side]))
        # Settle into the padding as the ball slows down, even on narrow buttons.
        resting = min(radius * 0.72, 8 if rect.width() < 200 else 12)
        radius = resting + (radius - resting) * min(1, max(0, self.travel - elapsed) / 140)
        halo = radius * (2.1 + 0.6 * pulse)
        glow = QRadialGradient(pos, halo)
        glow.setColorAt(0.35, QColor(255, 190, 53, 175))
        glow.setColorAt(1, Qt.GlobalColor.transparent)
        p.setBrush(glow)
        p.drawEllipse(pos, halo, halo)
        p.setPen(QPen(QColor("#0b1421"), 2))
        p.setBrush(gold)
        p.drawEllipse(pos, radius, radius)
        p.setPen(QPen(QColor("#fff6d5"), 1.5))
        p.drawEllipse(pos, radius - 1.8, radius - 1.8)

    def paintEvent(self, event):
        if not self.target.isVisible():
            return
        rect = self.target_rect()
        if rect.isEmpty():
            return
        elapsed = self.animation.currentTime()
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            gold = QColor("#ffcf66")
            pulse = 0
            fade = 1
            arrival = min(1, max(0, (elapsed - self.travel + 90) / 110)) if self.travel else 1
            if self.spotlight:
                # Keep the shade continuous from takeoff through the last pulse.
                t = max(0, elapsed - self.travel) / self.SPOTLIGHT_MS
                fade = min(1, elapsed / 210, (1 - t) * 6) if self.motion else 1
                p.setOpacity(fade)
                shade = QPainterPath()
                shade.addRect(QRectF(self.rect()))
                shade.addRoundedRect(rect.adjusted(-3, -3, 3, 3), 9, 9)
                p.fillPath(shade, QColor(3, 8, 15, 136))
                pulse = sin(3 * pi * t) ** 2 if self.motion else 1
                p.setOpacity((0.65 + 0.35 * pulse) * fade * arrival)
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                p.setOpacity(arrival)
                p.setBrush(QColor(255, 207, 102, 42))
            p.setPen(QPen(gold, 3))
            p.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 9, 9)
            p.setOpacity(fade if elapsed >= self.travel else 1)
            self.paint_ball(p, rect, elapsed, gold, pulse)


class Check(QWidget):
    """Keep the check legible across Windows fonts and display scales."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(18, 18)
        self.checked = False

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen if self.checked else QPen(QColor("#66809d"), 1.2))
            if self.checked:
                p.setBrush(QColor("#76e3a8"))
            p.drawEllipse(QPointF(9, 9), 8, 8)
            if self.checked:
                p.setPen(
                    QPen(
                        QColor("#0c2d22"),
                        2,
                        Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap,
                        Qt.PenJoinStyle.RoundJoin,
                    )
                )
                p.drawPolyline([QPointF(5.2, 9), QPointF(8, 11.6), QPointF(12.8, 6.4)])


class Handle(QWidget):
    """Use pointer travel beyond the readable minimum to preview dismissal."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.drag = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setAccessibleName("Resize Getting Started")
        self.setToolTip("Drag to resize or pull right to hide · Double-click to reset width")
        grip = QFrame()
        grip.setFixedSize(5, 50)
        grip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        box(self).addWidget(grip, 0, Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet("""
            Handle QFrame { background:#546e88; border-radius:2px; }
            Handle:hover QFrame, Handle:focus QFrame { background:#69e3cb; }
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = (event.globalPosition().x(), self.owner.panel.width())

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            start, width = self.drag
            self.owner.fit(round(width + start - event.globalPosition().x()))

    def mouseReleaseEvent(self, event):
        if self.drag is not None and event.button() == Qt.MouseButton.LeftButton:
            start, width = self.drag
            self.drag = None
            delta = round(start - event.globalPosition().x())
            if width + delta < CLOSE_BELOW:
                self.owner.enable(False)
            elif delta:
                self.owner.resize_panel(width + delta)
            else:
                self.owner.fit()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag = None
            self.owner.resize_panel(DEFAULT_WIDTH)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 16 if event.key() == Qt.Key.Key_Left else -16
            self.owner.resize_panel(self.owner.panel.width() + step)
        elif event.key() == Qt.Key.Key_Home:
            self.owner.resize_panel(DEFAULT_WIDTH)
        elif event.key() == Qt.Key.Key_Escape:
            self.drag = None
            self.owner.fit()
        else:
            super().keyPressEvent(event)


def progress_bar():
    progress = QProgressBar()
    progress.setAccessibleName("Objectives completed")
    progress.setRange(0, len(GOALS))
    progress.setTextVisible(False)
    progress.setFixedHeight(6)
    progress.setStyleSheet("""
        QProgressBar {background:#2b3c51; border:none; border-radius:3px;}
        QProgressBar::chunk {background:#69e3cb; border-radius:3px;}
    """)
    return progress


class GuideSettings(QWidget):
    """Preview visibility and reset here. Apply commits both choices together."""

    def __init__(self, host):
        super().__init__()
        self.guide = host.guide
        body = box(self, 18, 12)
        top, options = card(16, 8)
        body.addWidget(top)
        self.switch = Toggle("Show the Getting Started checklist")
        self.switch.setAccessibleName(self.switch.text())
        self.switch.setChecked(self.guide.enabled)
        self.status = label("", "hint")
        options.addLayout(row(self.switch, None, self.status))
        options.addWidget(
            label(
                "Apply saves your choice. Hiding the checklist keeps your progress.",
                "hint",
                True,
            )
        )
        self.total = label("", "good")
        body.addLayout(row(label("Your progress", "head"), None, self.total))
        self.progress = progress_bar()
        body.addWidget(self.progress)
        self.counts = []
        for title, goals, description in (
            (
                "First match",
                FIRST_MATCH,
                "Set up Game Plan, adjust the overlays and use Tank Drop in a regular SC2 match.",
            ),
            (
                "Explore the app",
                EXPLORE,
                "Browse a tournament, save another opening, try manual practice and test yourself with Recall.",
            ),
        ):
            count = label("", "hint")
            self.counts.append((count, goals))
            body.addLayout(row(label(title), None, count))
            body.addWidget(label(description, "hint", True))
        focus, layout = card(14, 6)
        body.addWidget(focus)
        self.title = label("NEXT STEP", "small")
        layout.addWidget(self.title)
        fields = row()
        self.icons = []
        for name in ("Siege Tank", "Medivac"):
            if name in host.pack.custom:
                icon = label()
                icon.setPixmap(host.pack.icon(name).pixmap(46, 46))
                self.icons.append(icon)
                fields.addWidget(icon)
        self.next_goal = label("", "head", True)
        self.hint = label("", "hint", True)
        text = box(gap=3)
        text.addWidget(self.next_goal)
        text.addWidget(self.hint)
        fields.addLayout(text, 1)
        layout.addLayout(fields)
        body.addStretch()
        self.reset = button("Reset progress")
        self.reset.setCheckable(True)
        self.note = label("", "hint", True)
        body.addLayout(row(self.note, None, self.reset))
        self.switch.toggled.connect(self.refresh)
        self.reset.toggled.connect(self.refresh)
        self.guide.progress_changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.status.setText("On" if self.switch.isChecked() else "Off")
        reset = self.reset.isChecked()
        self.reset.setEnabled(bool(self.guide.done) or reset)
        self.reset.setText("Undo reset" if reset else "Reset progress")
        self.note.setText(
            "Apply will clear completed steps. Your builds stay saved."
            if reset
            else "Resetting only clears completed steps."
        )
        done = set() if reset else self.guide.done
        self.progress.setValue(len(done))
        self.total.setText(f"{len(done)} of {len(GOALS)}")
        for count, goals in self.counts:
            count.setText(f"{len(done & goals.keys())} of {len(goals)}")
        key = next((key for key in GOALS if key not in done), None)
        self.title.setText("NEXT STEP" if key else "COMPLETE")
        for icon in self.icons:
            icon.setVisible(key in ("find", "default"))
        title, hint = GOALS.get(
            key, ("All steps complete", "Hide the checklist whenever you like.")
        )
        self.next_goal.setText(title)
        self.hint.setText(hint)


class GettingStarted(QWidget):
    """Own the page area so closing the guide restores every view's full width."""

    progress_changed = Signal(str)
    shortcut_requested = Signal(str)

    def __init__(self, service):
        super().__init__()
        self.service = service
        self.memory = QSettings(str(service.folder / "windows.ini"), QSettings.Format.IniFormat)
        self.memory.beginGroup("gettingStarted")
        self.first_show = service.new_profile
        self.enabled = self.memory.value("enabled", service.new_profile, type=bool)
        self.memory.setValue("enabled", self.enabled)
        self.preferred = max(MIN_WIDTH, self.memory.value("width", DEFAULT_WIDTH, type=int))
        if service.new_profile:
            self.memory.setValue("width", self.preferred)
            self.memory.sync()
        self.done = set(self.memory.value("done", "", type=str).split()) & GOALS.keys()
        self.content = QWidget(self)
        self.pages = box(self.content, gap=0)
        self.handle = Handle(self)
        self.suspended = False
        self.drawer_open = False
        self.toggle = button("Getting Started", self.toggle_panel)
        self.toggle.setCheckable(True)
        self.panel = QFrame(self)
        self.panel.setObjectName("card")
        body = box(self.panel, 14, 12)
        self.dismiss = button("×", lambda: self.enable(False), "flat")
        self.dismiss.setAccessibleName("Hide Getting Started")
        self.dismiss.setToolTip("Hide checklist · Reopen with Getting Started or in Settings")
        self.dismiss.setFixedSize(26, 26)
        self.dismiss.setStyleSheet("padding:0; font:20px 'Segoe UI';")
        body.addLayout(row(label("Getting Started", "head"), None, self.dismiss, gap=3))
        self.progress = progress_bar()
        self.count = label("", "good")
        body.addLayout(row(self.progress, self.count))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(
            "QScrollArea, QScrollArea QWidget {background:transparent;} QFrame#line {background:#2b3c51;}"
        )
        inside = QWidget()
        items = box(inside, gap=9)
        items.setContentsMargins(0, 0, 4, 0)
        self.sections = []
        self.rows = {}
        self.groups = {}
        self.shortcuts = {}
        for title, goals in (("Your first match", FIRST_MATCH), ("Explore Companion", EXPLORE)):
            rule = QFrame()
            rule.setObjectName("line")
            rule.setFixedHeight(1)
            items.addWidget(rule)
            header = button("", style="flat")
            header.setCheckable(True)
            header.setStyleSheet("""
                QPushButton#flat {text-align:left; padding:5px 0; font:600 14px 'Segoe UI'; color:#ecf3ff;}
                QPushButton#flat:checked {background:transparent;}
                QPushButton#flat:hover {background:#203248;}
            """)
            items.addWidget(header)
            group = QWidget()
            layout = box(group, gap=4)
            self.sections.append((title, goals, header))
            for key, (text, hint) in goals.items():
                line = QWidget()
                line.setToolTip(hint)
                mark = Check()
                name = label(text, wrap=True)
                name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                if key in ("find", "default", "overlay", "picker"):
                    shortcut = button("", tip=hint)
                    shortcut.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                    shortcut.setMinimumHeight(36)
                    shortcut.setAccessibleName(text)
                    shortcut.clicked.connect(
                        lambda checked=False, k=key: self.shortcut_requested.emit(k)
                    )
                    shortcut.setStyleSheet("""
                        QPushButton {padding:0; background:#193438; border:1px solid #34706e;}
                        QPushButton:hover, QPushButton:focus {background:#205053; border-color:#69e3cb;}
                        QPushButton:pressed {background:#10282d;}
                        QPushButton:disabled {background:#192637; border-color:#2b3c51;}
                        QLabel {font:600 13px 'Segoe UI'; color:#83efd7;}
                        QLabel:disabled {color:#93a6bc;}
                    """)
                    arrow = label("↗")
                    for child in (name, arrow):
                        child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                    contents = row(name, arrow, gap=3)
                    contents.setStretch(0, 1)
                    contents.setContentsMargins(9, 7, 9, 7)
                    shortcut.setLayout(contents)
                    self.shortcuts[key] = shortcut
                fields = row(mark, self.shortcuts.get(key, name), gap=9)
                pad = 2 if key in self.shortcuts else 6
                fields.setContentsMargins(2, pad, 2, pad)
                fields.setStretch(1, 1)
                line.setLayout(fields)
                layout.addWidget(line)
                self.rows[key] = (line, mark, name)
                if key == "matchups":
                    chips = row(28, gap=4)
                    for race in GROUPS[1:]:
                        chip = label(race)
                        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        self.groups[race] = chip
                        chips.addWidget(chip, 1)
                    layout.addLayout(chips)
                    layout.addSpacing(6)
            items.addWidget(group)
            header.toggled.connect(group.setVisible)
            header.toggled.connect(self.update_headers)
            header.setChecked(goals is FIRST_MATCH)
            group.setVisible(header.isChecked())
        items.addStretch()
        scroll.setWidget(inside)
        body.addWidget(scroll, 1)
        self.release = label("", "head", True)
        self.release.setParent(self)
        self.release.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.release.hide()
        self.refresh()

    @property
    def compact(self):
        return self.width() < CONTENT_MIN + GRIP + MIN_WIDTH

    @property
    def tank_drop(self):
        with self.service.lock:
            return next((b for b in self.service.builds.values() if is_tank_drop(b)), None)

    @property
    def tank_selected(self):
        with self.service.lock:
            return is_tank_drop(self.service.builds.get(self.service.selected))

    def toggle_panel(self):
        if not self.enabled:
            self.enable(True)
        elif self.compact:
            self.drawer_open = not self.drawer_open
            self.fit()
        else:
            self.enable(False)

    def suspend(self, busy):
        self.suspended = busy
        if busy:
            GuideCue.clear(self.window())
        self.toggle.setEnabled(not busy)
        self.fit()

    def enable(self, enabled):
        if self.enabled == enabled:
            return
        if not enabled:
            GuideCue.clear(self.window())
        self.enabled = enabled
        self.memory.setValue("enabled", enabled)
        self.drawer_open = enabled and self.compact
        self.fit()

    def resize_panel(self, width):
        self.preferred = max(MIN_WIDTH, min(width, self.limit()))
        self.memory.setValue("width", self.preferred)
        self.fit()

    def limit(self):
        return (
            self.width() // 2
            if self.compact
            else min(self.width() // 2, self.width() - CONTENT_MIN - GRIP)
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def showEvent(self, event):
        super().showEvent(event)
        if self.first_show:
            self.first_show = False
            if self.compact and self.enabled:
                self.drawer_open = True
                self.fit()

    def fit(self, drag_width=None):
        compact = self.compact
        if not compact:
            self.drawer_open = False
        visible = self.enabled and not self.suspended and (not compact or self.drawer_open)
        self.toggle.setChecked(visible)
        self.toggle.setToolTip(
            "Hide checklist and keep progress" if visible else "Show the Getting Started checklist"
        )
        width = self.preferred if drag_width is None else drag_width
        preview = visible and drag_width is not None and width < MIN_WIDTH
        if preview:
            closing = width < CLOSE_BELOW
            width = max(72, width)
            self.release.setText("Release\nto hide" if closing else "Keep dragging\nto hide")
            self.release.setStyleSheet(
                "background:#382a29; color:#ffc47d; border-radius:8px; font-size:14px;"
                if closing
                else "background:#141f2e; color:#abc1d5; border-radius:8px; font-size:14px;"
            )
        else:
            width = max(MIN_WIDTH, min(width, self.limit()))
        x = self.width() - width
        self.content.setGeometry(
            0, 0, x - GRIP if visible and not compact else self.width(), self.height()
        )
        self.handle.setGeometry(x - GRIP, 0, GRIP, self.height())
        self.panel.setGeometry(x, 0, width, self.height())
        self.release.setGeometry(x, 0, width, self.height())
        self.handle.setVisible(visible)
        self.panel.setVisible(visible and not preview)
        self.release.setVisible(preview)

    def complete(self, key):
        if self.enabled and key not in self.done:
            self.done.add(key)
            self.memory.setValue("done", " ".join(sorted(self.done)))
            self.refresh()

    def reset(self):
        self.done.clear()
        self.memory.remove("done")
        self.refresh()

    def check_matchups(self):
        if not self.enabled or "matchups" in self.done:
            return
        s = self.service
        with s.lock:
            if (
                s.presets.race == "Terran"
                and s.automatic
                and all(self.assigned(race) for race in self.groups)
            ):
                self.complete("matchups")
            else:
                self.refresh()

    def assigned(self, race):
        keys = self.service.presets.entries(DEFAULT, race, race="Terran")
        return bool(keys) and is_tank_drop(self.service.builds.get(keys[0]))

    def update_headers(self):
        for title, goals, header in self.sections:
            arrow = "▾" if header.isChecked() else "▸"
            header.setText(f"{arrow}  {title}   {len(self.done & goals.keys())}/{len(goals)}")

    def update_use(self):
        shortcut = self.shortcuts["default"]
        host = self.window()
        saved = bool(getattr(getattr(host, "browsing", None), "saved", None))
        available = saved or bool(self.service.plan_library.cards) or self.tank_drop is not None
        shortcut.setEnabled(available)
        shortcut.setCursor(
            Qt.CursorShape.PointingHandCursor if available else Qt.CursorShape.ArrowCursor
        )
        hint = (
            FIRST_MATCH["default"][1]
            if available
            else f"Add {TANK_NAME} from the Discover practice catalog first."
        )
        self.rows["default"][0].setToolTip(hint)
        shortcut.setToolTip(hint)

    def refresh(self):
        s = self.service
        with s.lock:
            for race, chip in self.groups.items():
                ready = "matchups" in self.done or self.assigned(race)
                chip.setStyleSheet(
                    "background:#1b423a; color:#80ebad; font:600 12px 'Segoe UI'; border-radius:4px; padding:3px;"
                    if ready
                    else "background:#223248; color:#abbcd2; font:600 12px 'Segoe UI'; border-radius:4px; padding:3px;"
                )
            keys = s.settings.keys
            self.update_use()
            self.rows["practice"][0].setToolTip(
                f"{keys[0]} starts manual practice. {keys[1]} resets it. Exit manual from the tray before a match."
            )
        self.progress.setValue(len(self.done))
        self.count.setText(f"{len(self.done)} / {len(GOALS)}")
        self.progress_changed.emit(self.count.text())
        for key, (_, mark, name) in self.rows.items():
            complete = key in self.done
            mark.checked = complete
            mark.update()
            pending = "" if key in self.shortcuts else "color:#c4d2e3;"
            name.setStyleSheet("color:#80ebad;" if complete else pending)
            name.setAccessibleName(GOALS[key][0] + (" completed" if complete else " pending"))
        self.update_headers()
