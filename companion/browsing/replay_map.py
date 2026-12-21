"""Playback for the selected match, sharing the comparison's exact game-loop cursor."""

from functools import partial
from time import monotonic

from PySide6.QtCore import QEvent, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QGraphicsOpacityEffect, QWidget

from ..model import stamp
from ..opponents.tracker import FPS
from ..play.battle_camera import scheme
from ..replay_stats import cumulative_losses, economy_at, supply_at, upgrades_at
from ..widgets import box
from .battle_reports import BattleReports
from .battlefield import ReplayCamera, prepare
from .replay_controls import Transport
from .replay_panels import ReplaySplit


def spawn_order(match):
    """Keep replay order unless both starting bases establish a left and right."""
    if match.battlefield is not None:
        starts = {
            site.owner: site.x
            for site in match.battlefield.structures
            if site.frame == 0 and site.role == "base"
        }
        first, second = (starts.get(r.card.pid) for r in match.pair)
        if first is not None and second is not None and first > second:
            return (1, 0)
    return (0, 1)


class ReplayMap(QWidget):
    def __init__(self, view, axis):
        super().__init__()
        self.view, self.axis = view, axis
        self.match = self.full = None
        self.stage = QWidget()
        box(self).addWidget(self.stage)
        self.camera = ReplayCamera()
        self.reports = BattleReports(self.stage, self.camera)
        self.split = ReplaySplit(view.service.folder, self.camera, self.reports)
        box(self.stage).addWidget(self.split)
        self.reports.rows.replay_requested.connect(self.replay_battle)
        self.reports.back.clicked.connect(self.return_to_replay)
        self.return_frame = self.stop_at = None
        self._caps = {}
        self._econ = {}
        self.controls = c = Transport(self.stage, self.camera)
        self.timer = QTimer(self, interval=33, timerType=Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.idle = QTimer(self, singleShot=True, interval=2300)
        self.idle.timeout.connect(self.fade_controls)
        self.opacity = QGraphicsOpacityEffect(c)
        self.opacity.setOpacity(1)
        c.setGraphicsEffect(self.opacity)
        self.fade = QPropertyAnimation(self.opacity, b"opacity", self, duration=220)
        self.fade.setEndValue(0.0)
        self.fade.finished.connect(c.hide)
        c.play.clicked.connect(self.toggle)
        c.track.sliderPressed.connect(self.pause)
        c.track.valueChanged.connect(self.scrub)
        c.last.clicked.connect(self.final_minute)
        c.speed.currentIndexChanged.connect(self.change_speed)
        c.more.clicked.connect(lambda: self.camera.magnify(1.4))
        c.less.clicked.connect(lambda: self.camera.magnify(1 / 1.4))
        c.fit.clicked.connect(self.camera.reset)
        c.expand.clicked.connect(self.fullscreen)
        self.axis.valueChanged.connect(self.seek)
        QApplication.instance().applicationStateChanged.connect(self.activation)
        for child in (self.stage, *self.stage.findChildren(QWidget)):
            child.setMouseTracking(True)
            child.installEventFilter(self)
        shortcut = QShortcut(QKeySequence(Qt.Key.Key_F11), self.stage)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self.fullscreen)

    def bind(self, match, art):
        if self.match is not None and self.match.origin == match.origin:
            if self.art is not art:
                self.bind_art(art)
                self.seek(self.axis.value())
            return
        self.clear()
        self.match = match
        self.bind_art(art)
        self.controls.bind(match, self.colors)
        self.seek(self.axis.value())
        self.view.jobs.submit(
            "battlefield",
            partial(prepare, self.view.service.folder, match, self.view.archive, self.view.store),
            self.ready,
            self.failed,
        )

    def bind_art(self, art):
        self.art = self.camera.art = art
        sides = tuple(r.card for r in self.match.pair)
        self.colors = scheme(sides)
        self.order = spawn_order(self.match)
        art_pair = tuple(art[sides[j].race] for j in self.order)
        for panel, i in zip(self.split.rosters, self.order, strict=True):
            side = sides[i]
            panel.bind(side, self.colors[i], art[side.race], art_pair)
        self.split.header.bind(
            tuple(sides[i] for i in self.order),
            tuple(self.colors[i] for i in self.order),
            art_pair,
        )
        self.reports.rows.viewport().update()

    def ready(self, result):
        self.match, terrain, index = result
        self.view.remember(self.match)
        # Archived matches acquire their starting positions only after preparation.
        if self.order != spawn_order(self.match):
            self.bind_art(self.art)
        self.camera.bind(self.match, terrain, self.art, self.order)
        self.controls.set_recorded(self.match.battlefield.recorded is not None)
        self.reports.bind(index)
        caps = {r.card.pid: [] for r in self.match.pair}
        for frame, pid, cap in getattr(self.match.battlefield, "supply_caps", ()):
            if pid in caps:
                caps[pid].append((frame, cap))
        self._caps = {pid: tuple(rows) for pid, rows in caps.items()}
        econ = {r.card.pid: [] for r in self.match.pair}
        for frame, pid, sample in getattr(self.match.battlefield, "economy", ()):
            if pid in econ:
                econ[pid].append((frame, sample))
        self._econ = {pid: tuple(rows) for pid, rows in econ.items()}
        self.controls.drawing.setEnabled(bool(self.camera.bounds))
        self.split.fit()
        self.seek(self.axis.value())

    def failed(self, error):
        self.camera.clear("Recorded positions unavailable.")
        self.camera.setToolTip(str(error))

    def clear(self):
        self.pause()
        self.cancel_review()
        self.reports.clear()
        if self.full:
            self.full.reject()
        self.view.jobs.cancel("battlefield")
        self.match = self.controls.track.match = None
        self._caps = {}
        self._econ = {}
        self.controls.drawing.reset()
        self.controls.set_recorded(False)
        self.controls.drawing.setEnabled(False)
        self.camera.clear()
        self.split.place_reports()

    def seek(self, frame):
        if self.match is None:
            return
        self.controls.seek(frame)
        self.camera.seek(frame)
        self.reports.seek(frame, self.timer.isActive())
        field = self.match.battlefield
        research = getattr(field, "research", ()) if field is not None else ()
        supplies, economies, upgrades_pair = [], [], []
        for panel, i in zip(self.split.rosters, self.order, strict=True):
            timeline = self.match.timelines[i]
            snapshot = timeline.at(frame)
            caps = self._caps.get(timeline.pid, ())
            supplies.append(supply_at(snapshot, caps, frame))
            economies.append(economy_at(self._econ.get(timeline.pid, ()), frame))
            upgrades_pair.append(upgrades_at(timeline, research, frame))
            lost = cumulative_losses(field, timeline.pid, frame)
            panel.seek(snapshot, lost=lost)
        self.split.header.seek(tuple(supplies), tuple(economies), tuple(upgrades_pair))

    def scrub(self, frame):
        self.pause()
        self.cancel_review()
        self.axis.setValue(frame)

    def replay_battle(self, battle):
        self.pause()
        focused = self.camera.focused == battle.number
        if self.camera.focused and not focused:
            self.camera.reset()
        if self.return_frame is None:
            self.return_frame = self.axis.value()
        self.stop_at = battle.closed
        self.reports.history.setChecked(False)
        self.reports.set_return(stamp(self.return_frame / FPS))
        self.axis.setValue(max(0, battle.start - round(2 * FPS)))
        if focused:
            self.camera.focus_battle(battle)
        self.start()

    def cancel_review(self):
        if self.return_frame is not None:
            self.stop_at = self.return_frame = None
            self.reports.set_return()

    def return_to_replay(self):
        if self.return_frame is not None:
            self.scrub(self.return_frame)

    def toggle(self):
        if self.timer.isActive():
            self.pause()
            return
        if self.stop_at is None:
            self.cancel_review()
        if self.axis.value() == self.axis.maximum():
            self.axis.setValue(0)
        self.start()

    def final_minute(self):
        self.pause()
        self.cancel_review()
        self.axis.setValue(max(0, self.axis.maximum() - round(60 * FPS)))
        self.start()

    def start(self):
        if self.reports.history.isChecked():
            self.reports.history.setChecked(False)
            self.reports.refresh()
        self.start_frame = self.axis.value()
        self.started = monotonic()
        self.rate = self.controls.speed.currentData()
        self.timer.start()
        self.controls.playing(True)
        self.reveal()

    def change_speed(self):
        if self.timer.isActive():
            self.tick()
            if self.timer.isActive():
                self.start()

    def tick(self):
        elapsed = monotonic() - self.started
        frame = self.start_frame + int(elapsed * self.rate * FPS)
        limit = self.stop_at if self.stop_at is not None else self.axis.maximum()
        self.axis.setValue(min(frame, limit))
        if frame >= limit:
            self.stop_at = None
            self.pause()

    def pause(self):
        self.timer.stop()
        self.controls.playing(False)
        self.reveal()

    def activation(self, state):
        if state != Qt.ApplicationState.ApplicationActive and self.timer.isActive():
            self.pause()

    def hideEvent(self, event):
        self.pause()
        self.cancel_review()
        if self.full:
            self.full.reject()
        super().hideEvent(event)

    def fullscreen(self):
        if self.full:
            self.full.reject()
            return
        self.full = QDialog(self, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.full.setWindowModality(Qt.WindowModality.WindowModal)
        self.full.setWindowTitle("Replay map")
        box(self.full).addWidget(self.stage)
        self.full.finished.connect(self.restore)
        self.controls.fullscreen(True)
        self.split.set_fullscreen(True)
        self.full.showFullScreen()
        self.seek(self.axis.value())
        self.camera.setFocus()
        self.reveal()

    def restore(self):
        dialog, self.full = self.full, None
        self.split.set_fullscreen(False)
        self.layout().addWidget(self.stage)
        self.stage.show()
        self.camera.setFocus()
        self.controls.fullscreen(False)
        self.reveal()
        dialog.deleteLater()

    def fade_controls(self):
        c = self.controls
        if (
            QApplication.mouseButtons()
            or c.track.dragging
            or c.speed.view().isVisible()
            or c.drawing.draw.isChecked()
            or c.drawing.draw.menu().isVisible()
            or c.isAncestorOf(QApplication.focusWidget())
        ):
            self.idle.start()
        else:
            self.fade.start()

    def reveal(self):
        self.fade.stop()
        self.opacity.setOpacity(1)
        if self.controls.isHidden():
            self.controls.show()
        if self.timer.isActive():
            self.idle.start()
        else:
            self.idle.stop()

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.stage and kind == QEvent.Type.Resize:
            c = self.controls
            c.setGeometry(0, self.stage.height() - c.height(), self.stage.width(), c.height())
            c.raise_()
            self.reveal()
        elif kind in (
            QEvent.Type.MouseMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
            QEvent.Type.KeyPress,
            QEvent.Type.FocusIn,
        ):
            self.reveal()
        return False
