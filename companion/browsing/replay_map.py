"""Playback for the selected match, sharing the comparison's exact game-loop cursor."""

from functools import partial
from time import monotonic

from PySide6.QtCore import QEvent, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QGraphicsOpacityEffect, QWidget

from ..model import stamp
from ..opponents.tracker import FPS
from ..play.battle_camera import scheme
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
        self.reports.raise_()
        self.reports.rows.replay_requested.connect(self.replay_battle)
        self.reports.history_opened.connect(self.pause)
        self.reports.back.clicked.connect(self.return_to_replay)
        self.return_frame = self.stop_at = None
        self.controls = c = Transport(self.stage, self.camera)
        self.timer = QTimer(self, interval=33, timerType=Qt.PreciseTimer)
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
        shortcut = QShortcut(QKeySequence(Qt.Key_F11), self.stage)
        shortcut.setContext(Qt.WidgetWithChildrenShortcut)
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
        for panel, i in zip(self.split.rosters, self.order, strict=True):
            side = sides[i]
            panel.bind(side, self.colors[i], art[side.race])
        self.reports.rows.viewport().update()

    def ready(self, result):
        self.match, terrain, index = result
        self.view.remember(self.match)
        # Archived matches acquire their starting positions only after preparation.
        if self.order != spawn_order(self.match):
            self.bind_art(self.art)
        self.camera.bind(self.match, terrain, self.art, self.order)
        self.reports.bind(index)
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
        self.controls.drawing.reset()
        self.controls.drawing.setEnabled(False)
        self.camera.clear()
        self.split.place_reports()

    def seek(self, frame):
        if self.match is None:
            return
        self.controls.seek(frame)
        self.camera.seek(frame)
        self.reports.seek(frame, self.timer.isActive())
        for panel, i in zip(self.split.rosters, self.order, strict=True):
            panel.seek(self.match.timelines[i].at(frame))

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
        if state != Qt.ApplicationActive and self.timer.isActive():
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
        self.full = QDialog(self, Qt.Dialog | Qt.FramelessWindowHint)
        self.full.setWindowModality(Qt.WindowModal)
        self.full.setWindowTitle("Replay map")
        box(self.full).addWidget(self.stage)
        self.full.finished.connect(self.restore)
        self.controls.fullscreen(True)
        self.full.showFullScreen()
        self.camera.setFocus()
        self.reveal()

    def restore(self):
        dialog, self.full = self.full, None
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
        if obj is self.stage and kind == QEvent.Resize:
            c = self.controls
            c.setGeometry(0, self.stage.height() - c.height(), self.stage.width(), c.height())
            c.raise_()
            self.reveal()
        elif kind in (
            QEvent.MouseMove,
            QEvent.MouseButtonPress,
            QEvent.Wheel,
            QEvent.KeyPress,
            QEvent.FocusIn,
        ):
            self.reveal()
        return False
