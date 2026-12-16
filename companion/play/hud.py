"""Game-window-only rendering. No process access beyond the HWND owner check."""

from ctypes import wintypes as wt

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from companion.cue_highlights import CueHighlights
from companion.session import macro_window
from companion.timeline import placement
from companion.windows import bounds, find_game, owns, user

from .timing import selected_targets


def game_area(pid):
    hwnd = user.GetForegroundWindow()
    return bounds(hwnd, None) if owns(hwnd, pid) else None


def show_game(pid):
    """Make one ordinary Windows activation request, restricted to our own game."""
    if not pid:
        return False
    hwnd = find_game(pid)
    if not owns(hwnd, pid):
        return False
    if user.IsIconic(hwnd):
        user.ShowWindow(wt.HWND(hwnd), 9)  # SW_RESTORE
    return bool(user.SetForegroundWindow(wt.HWND(hwnd)))


def regions(area, settings):
    """Reserve room for SC2's native command menu below the default practice strip."""
    layout = settings.model_copy(update={"bottom": 310}) if settings.bottom == 270 else settings
    group = placement(area, layout, (408, 184))
    main = QRect(group)
    main.setHeight(round(group.height() * 150 / 184))
    readout = QRect(group)
    readout.setTop(group.top() + round(group.height() * 152 / 184))
    return main, readout


class Readout(QWidget):
    """One line under the familiar timeline. Draw in its logical 408px space."""

    def __init__(self):
        super().__init__(
            None,
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)
        self.parts = ()

    def set_sample(self, sample, upcoming):
        msg = f"Next   {upcoming.label}" if upcoming else "Opening complete"
        parts = (f"{sample.minerals} M", f"{sample.gas} G", f"{sample.used}/{sample.cap}", msg)
        if self.parts != parts:
            self.parts = parts
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.scale(self.width() / 408, self.height() / 32)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(6, 18, 31, 229))
            p.drawRoundedRect(0, 0, 408, 32, 5, 5)
            f = QFont("Segoe UI")
            f.setPixelSize(13)
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            for x, width, color, value in zip(
                (0, 68, 133),
                (68, 65, 65),
                ("#78caff", "#8be596", "#e4effc"),
                self.parts[:3],
                strict=True,
            ):
                p.setPen(QColor(color))
                p.drawText(QRect(x, 0, width, 32), Qt.AlignCenter, value)
            p.fillRect(198, 7, 1, 18, QColor("#344658"))
            area = QRect(205, 0, 198, 32)
            p.setPen(QColor("#c6d9e7"))
            text = p.fontMetrics().elidedText(self.parts[3], Qt.ElideRight, area.width())
            p.drawText(area, Qt.AlignCenter, text)


class PracticeHud:
    def __init__(self, host, build):
        self.host = host
        self.select(build)
        self.readout = Readout()
        self.pid = None
        self.sample = None

    def select(self, build, pack=None):
        self.pack = pack
        self.build, self.targets = selected_targets(build)

    def reset(self):
        self.hide()
        self.host.overlay.highlights = CueHighlights()
        self.pid = None
        self.sample = None
        self.anchor = 0
        self.received = 0
        self.cycle = None
        self.host.current_plan = None

    def begin(self, pid):
        self.reset()
        self.pid = pid
        self.host.overlay.load(self.build, self.pack or self.host.pack, self.host.service.settings)
        self.host.overlay.setWindowOpacity(self.host.service.settings.opacity)
        self.readout.setWindowOpacity(self.host.service.settings.opacity)

    def update(self, sample, received):
        if not self.sample or self.sample.loop != sample.loop:
            self.anchor = received
        self.sample = sample
        self.received = received
        states = self.host.overlay.highlights
        states.sample_loop = sample.loop
        states.tracked = {
            id(cue): loop
            for (name, _), (cue, loop) in self.targets.items()
            if name in sample.tracked
        }
        for event in sample.events:
            target = self.targets.get((event.name, event.number))
            if target and event.state in ("started", "present", "complete"):
                observed = event.loop if event.state == "started" else None
                states.observed.setdefault(id(target[0]), observed)

    def hide(self):
        self.host.overlay.hide()
        self.host.macro.hide()
        self.readout.hide()

    def paint(self, now):
        area = game_area(self.pid)
        if not area or not self.sample or self.sample.result or now - self.received > 1:
            self.hide()
            return False
        t = self.sample.seconds
        # The real-time countdown holds loop 0. Limit visual prediction to one poll.
        elapsed = t + (min(0.1, max(0, now - self.anchor)) if t else 0)
        s = self.host.service.settings
        if t >= self.build.cutoff:
            self.readout.hide()
            self.host.overlay.hide()
            cycle = macro_window(t, self.build.cutoff, s.macro_interval, s.macro_duration)
            # The existing macro reminder is specific to SCVs and MULEs.
            if (
                s.macro_enabled
                and getattr(self.build, "race", "Terran") == "Terran"
                and cycle is not None
            ):
                age = elapsed - self.build.cutoff - cycle * s.macro_interval
                self.host.macro.display(
                    area, s, self.host.pack, now, cycle != self.cycle and age < 1, age
                )
                self.cycle = cycle
                return True
            self.host.macro.hide()
            return False
        self.host.macro.hide()
        rect, readout = regions(area, s)
        overlay = self.host.overlay
        overlay.setGeometry(rect)
        overlay.seek(min(elapsed, self.build.cutoff - 0.001))
        self.readout.set_sample(self.sample, overlay.next_cue())
        self.readout.setGeometry(readout)
        if not overlay.isVisible():
            overlay.show()
            self.readout.show()
        return True
