"""Game-window-only rendering. No process access beyond the HWND owner check."""

from ctypes import wintypes as wt

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QWidget

from companion.cue_highlights import CueHighlights
from companion.planning.spec import ACTIONS, LOOPS
from companion.research import RESEARCH_NAMES
from companion.session import macro_window
from companion.timeline import placement
from companion.windows import bounds, find_game, owns, user

from .timing import difference, selected_targets, trainer_available
from .trainer import MILESTONES, title, training_schedule
from .training_data import ATTACHED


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


def regions(area, settings, track_height=150, *, hint=False):
    """Reserve room for SC2's native command menu below the default practice strip."""
    layout = settings.model_copy(update={"bottom": 310}) if settings.bottom == 270 else settings
    height = track_height + (60 if hint else 34)
    group = placement(area, layout, (408, height))
    main = QRect(group)
    main.setHeight(round(group.height() * track_height / height))
    readout = QRect(group)
    readout.setTop(group.top() + round(group.height() * (track_height + 2) / height))
    return main, readout


def next_label(cue):
    """Keep the level visible even in the narrow economy readout."""
    name = cue.label
    group, _, level = name.rpartition(" Level ")
    if name in RESEARCH_NAMES and level.isdecimal():
        group = group.removeprefix("Protoss ").removeprefix("Zerg ").replace(" and ", "/")
        name = f"+{level} {group}"
    return f"Next   {name}"


class Readout(QWidget):
    """Draw the economy and, during training, one hint in the same 408px strip."""

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.parts = ()
        self.hint = ""
        self.shortcut = ""

    def set_sample(self, sample, upcoming, *, trainer=None, keys=(), paused=False):
        msg = next_label(upcoming) if upcoming else "Opening complete"
        hint = shortcut = ""
        if trainer and trainer.adaptive:
            msg = f"{trainer.count}/9   ·   {difference(trainer.offset, 0)[0]} vs ByuN"
            if trainer.pending.keys() & MILESTONES.keys():
                msg = f"{trainer.count}/9   ·   Order pending"
            hint = trainer.hint()
            if trainer.holding and keys:
                shortcut = f"Skip  {keys[1]}"
            elif upcoming and trainer.next_step:
                hint = next_label(upcoming)
        elif trainer:
            msg = "Challenge"
        if paused:
            hint = (
                f"Paused   ·   {title(trainer.holding)}"
                if trainer and trainer.holding
                else "Paused"
            )
            shortcut = f"Resume  {keys[0]}"
        parts = (f"{sample.minerals} M", f"{sample.gas} G", f"{sample.used}/{sample.cap}", msg)
        if (self.parts, self.hint, self.shortcut) != (parts, hint, shortcut):
            self.parts = parts
            self.hint, self.shortcut = hint, shortcut
            self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            height = 58 if self.hint else 32
            p.scale(self.width() / 408, self.height() / height)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(6, 18, 31, 229))
            p.drawRoundedRect(0, 0, 408, height, 5, 5)
            f = QFont("Segoe UI")
            f.setPixelSize(13)
            f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f)
            for x, width, color, value in zip(
                (0, 68, 133),
                (68, 65, 65),
                ("#78caff", "#8be596", "#e4effc"),
                self.parts[:3],
                strict=True,
            ):
                p.setPen(QColor(color))
                p.drawText(QRect(x, 0, width, 32), Qt.AlignmentFlag.AlignCenter, value)
            p.fillRect(198, 7, 1, 18, QColor("#344658"))
            area = QRect(205, 0, 198, 32)
            p.setPen(QColor("#c6d9e7"))
            text = p.fontMetrics().elidedText(
                self.parts[3], Qt.TextElideMode.ElideRight, area.width()
            )
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, text)
            if self.hint:
                p.fillRect(10, 31, 388, 1, QColor("#344658"))
                width = p.fontMetrics().horizontalAdvance(self.shortcut)
                area = QRect(11, 32, 380 - width, 25)
                p.setPen(QColor("#93efcb"))
                text = p.fontMetrics().elidedText(
                    self.hint, Qt.TextElideMode.ElideRight, area.width()
                )
                p.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
                p.setPen(QColor("#b7cde0"))
                p.drawText(
                    QRect(397 - width, 32, width, 25), Qt.AlignmentFlag.AlignCenter, self.shortcut
                )


class PracticeHud:
    def __init__(self, host, build):
        self.host = host
        self.select(build)
        self.readout = Readout()
        self.pid = None
        self.sample = None
        self.trainer = None
        self.paused = False

    def select(self, build, pack=None):
        self.pack = pack
        self.build, self.targets = selected_targets(build)
        self.supported = trainer_available(build)
        self.review_build, self.review_targets = (
            training_schedule(self.build, self.targets)
            if self.supported
            else (self.build, self.targets)
        )
        self.display_targets = self.targets

    def reset(self):
        self.hide()
        self.host.overlay.highlights = CueHighlights()
        self.pid = None
        self.sample = None
        self.trainer = None
        self.paused = False
        self.anchor = 0
        self.received = 0
        self.cycle = None
        self.host.current_plan = None

    def begin(self, pid, trainer=None):
        self.reset()
        self.pid = pid
        self.trainer = trainer
        self.load()

    def load(self):
        coached = self.trainer and self.trainer.adaptive
        self.floor = 0
        self.display_targets = self.review_targets if coached else self.targets
        self.host.overlay.load(
            self.review_build if coached else self.build,
            self.pack or self.host.pack,
            self.host.service.settings,
            practice=True,
        )
        self.host.overlay.highlights.affordable = set()
        self.host.overlay.setWindowOpacity(self.host.service.settings.opacity)
        self.readout.setWindowOpacity(self.host.service.settings.opacity)

    def update(self, sample, received):
        states = self.host.overlay.highlights
        previous = states.presentation_loop if self.sample else None
        if not self.sample or self.sample.loop != sample.loop:
            self.anchor = received
        self.sample = sample
        states.sample_loop = sample.loop
        prices = dict(sample.mineral_costs)
        states.tracked = {}
        states.affordable = set()
        states.missing_minerals.clear()
        states.blocked.clear()
        trainer = self.trainer
        if trainer:
            states.challenge = not trainer.adaptive
            states.offset = trainer.offset if trainer.adaptive else 0
            states.adjusted = trainer.position if trainer.adaptive else None
            focus = self.display_targets.get(trainer.focus(self.display_targets))
            states.focus = focus[0] if focus else None
            states.observed.clear()
            states.skipped.clear()
            states.pending.clear()
        for key, (cue, loop) in self.display_targets.items():
            name, _ = key
            if name in sample.tracked or name == ATTACHED:
                states.tracked[id(cue)] = loop
            if trainer:
                if key in trainer.actual:
                    states.observed[id(cue)] = trainer.actual[key]
                elif key in trainer.pending:
                    states.pending.add(id(cue))
                elif key in trainer.skipped:
                    states.skipped.add(id(cue))
            cost = prices.get(name)
            if cost is None and cue.structure in ACTIONS:
                cost = ACTIONS[cue.structure].minerals
            if trainer and key in MILESTONES and sample.training:
                if name in sample.training.available:
                    states.affordable.add(id(cue))
                elif name == ATTACHED:
                    states.blocked[id(cue)] = "ATTACH"
                elif cost is not None and sample.minerals < cost:
                    states.missing_minerals[id(cue)] = cost - sample.minerals
                elif (action := ACTIONS.get(cue.structure)) and sample.gas < action.gas:
                    states.blocked[id(cue)] = f"NEED {action.gas - sample.gas} G"
                else:
                    states.blocked[id(cue)] = "CHECK TECH"
                continue
            if cost is not None:
                if sample.minerals >= cost:
                    states.affordable.add(id(cue))
                else:
                    states.missing_minerals[id(cue)] = cost - sample.minerals
        for event in () if trainer else sample.events:
            target = self.targets.get((event.name, event.number))
            if target and event.state in ("started", "present", "complete"):
                observed = event.loop if event.state == "started" else None
                states.observed.setdefault(id(target[0]), observed)
        if trainer and trainer.adaptive and previous is not None:
            # Replacing an order time with its later foundation can move the
            # target back. Let the moving strip settle until the clock catches
            # up. A cancelled order must still bring its instruction back.
            if focus and focus[1] <= max(previous, self.floor):
                self.floor = 0
            else:
                self.floor = max(self.floor, previous)
        self._advance(previous, states.presentation_loop, received)

    def _advance(self, previous, loop, received):
        # Smooth only the last confirmed interval. Repeats, large jumps and
        # the crossing itself go straight to the sample, including after a pause.
        span = received - self.received if previous is not None else 0
        self.received = received
        self.end = loop / LOOPS
        self.duration = 0
        if (
            previous is not None
            and 0 < span <= 0.2
            and 0 < loop - previous <= 0.2 * LOOPS
            and not any(previous <= target <= loop for _, target in self.display_targets.values())
        ):
            self.start = previous / LOOPS
            self.duration = min(span, 0.1)

    def _position(self, now):
        pos = self.end
        if self.duration and now < self.received + self.duration:
            progress = max(0, now - self.received) / self.duration
            pos = self.start + (self.end - self.start) * progress
        return max(self.floor / LOOPS, pos)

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
        s = self.host.service.settings
        if self.end >= self.build.cutoff and not self.paused:
            self.readout.hide()
            self.host.overlay.hide()
            cycle = macro_window(t, self.build.cutoff, s.macro_interval, s.macro_duration)
            # The existing macro reminder is specific to SCVs and MULEs.
            if (
                s.macro_enabled
                and getattr(self.build, "race", "Terran") == "Terran"
                and cycle is not None
            ):
                age = t - self.build.cutoff - cycle * s.macro_interval
                self.host.macro.display(
                    area, s, self.host.pack, now, cycle != self.cycle and age < 1, age
                )
                self.cycle = cycle
                return True
            self.host.macro.hide()
            return False
        self.host.macro.hide()
        overlay = self.host.overlay
        overlay.seek(self._position(now))
        self.readout.set_sample(
            self.sample, overlay.next_cue(), trainer=self.trainer, keys=s.keys, paused=self.paused
        )
        rect, readout = regions(area, s, overlay.track_height, hint=bool(self.readout.hint))
        overlay.setGeometry(rect)
        self.readout.setGeometry(readout)
        if not overlay.isVisible():
            overlay.show()
            self.readout.show()
        return True
