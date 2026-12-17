"""Playback-aware live tallies, temporary battle reports and seekable history."""

from bisect import bisect_right
from time import monotonic

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QWidget,
)

from ..opponents.tracker import FPS
from ..widgets import box, button, label
from .report_cards import ReportCard, expanded_height, replay_rect, report

DISPLAY_SECONDS = 8
FADE_SECONDS = 0.35


class ReportList(QListWidget):
    focus_requested = Signal(int)
    replay_requested = Signal(object)
    viewport_changed = Signal()

    def __init__(self, camera):
        super().__init__()
        self.camera = camera
        self.live_height = 0
        self.setItemDelegate(ReportCard(self))
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Battle reports. Enter focuses a fight. R replays it.")
        self.setStyleSheet("QListWidget {background:transparent; border:0; outline:0;}")
        self.opacity = {}
        self.pressed_card = None

    def alpha(self, card):
        return self.opacity.get(card.battle.number, 1.0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()
        self.viewport_changed.emit()

    def display(self, cards):
        self.live_height = sum(expanded_height(card) for card in cards if card.live)
        for i, card in enumerate(cards):
            item = self.item(i)
            if item and item.data(Qt.UserRole) == card:
                continue
            if item is None:
                item = QListWidgetItem()
            description = card.details(self.camera.sides)
            hint = "Click the title to focus or fit the map."
            if not card.live:
                hint += " Press R to replay."
            item.setData(Qt.UserRole, card)
            item.setText(description)
            item.setToolTip(description + "\n" + hint)
            if item.listWidget() is None:
                self.addItem(item)
        while self.count() > len(cards):
            self.takeItem(self.count() - 1)
        self.doItemsLayout()

    def hit(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return None
        card = item.data(Qt.UserRole)
        replay = not card.live and replay_rect(self.visualItemRect(item)).contains(pos)
        return card.battle.number, replay

    def hovered(self):
        area = self.viewport()
        point = QCursor.pos()
        pos = area.mapFromGlobal(point)
        if (
            area.rect().contains(pos)
            and QApplication.widgetAt(point) is area
            and (hit := self.hit(pos))
        ):
            return hit[0]
        return None

    def mousePressEvent(self, event):
        self.pressed_card = self.hit(event.position().toPoint())
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint()
        hit = self.hit(pos)
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and hit and hit == self.pressed_card:
            if hit[1]:
                self.replay_requested.emit(self.itemAt(pos).data(Qt.UserRole).battle)
            else:
                self.focus_requested.emit(hit[0])
        self.pressed_card = None

    def keyPressEvent(self, event):
        if item := self.currentItem():
            card = item.data(Qt.UserRole)
            if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                self.focus_requested.emit(card.battle.number)
                return
            if event.key() == Qt.Key_R and not card.live:
                self.replay_requested.emit(card.battle)
                return
        super().keyPressEvent(event)


class BattleReports(QWidget):
    """The replay cursor determines the facts. Only the notification uses wall time."""

    history_opened = Signal()
    resized = Signal()

    def __init__(self, parent, camera):
        super().__init__(parent)
        self.camera = camera
        self.heading = label("Battle reports")
        self.heading.setStyleSheet("font:600 16px 'Segoe UI';color:#eef6ff;")
        self.history = button("History", tip="Show all reports up to the replay cursor")
        self.history.setCheckable(True)
        self.history.clicked.connect(self.toggle_history)
        self.back = button("", tip="Return to the previous replay position")
        self.back.hide()
        self.rows = ReportList(camera)
        self.rows.focus_requested.connect(self.focus)
        camera.report_clicked.connect(self.focus)
        camera.fitted.connect(self.unfocus)
        self.setStyleSheet("""
            QPushButton {font:600 13px 'Segoe UI';padding:3px 6px;border-radius:6px;
              background:#192c40;color:#82e8d6;border:1px solid #39536c;min-height:19px;}
            QPushButton:hover,QPushButton:focus,QPushButton:checked {
              background:#184341;border-color:#76dfd0;}
        """)
        root = box(self, gap=5)
        header = box(gap=4, h=True)
        header.addWidget(self.heading, 1)
        header.addWidget(self.history)
        root.addLayout(header)
        root.addWidget(self.back)
        root.addWidget(self.rows, 1)
        self.expiry = QTimer(self, interval=50)
        self.expiry.timeout.connect(self.expire)
        # A resize or scroll may happen partway through replacing the list.
        self.rows.viewport_changed.connect(self.markers, Qt.QueuedConnection)
        self.rows.verticalScrollBar().valueChanged.connect(self.markers, Qt.QueuedConnection)
        self.clear()

    def clear(self):
        self.expiry.stop()
        self.index = self.changes = self.active = self.completed = self.cards = ()
        self.frame = None
        self.deadlines = {}
        self.rows.opacity.clear()
        self.rows.pressed_card = None
        self.history.setChecked(False)
        self.back.hide()
        self.rows.clear()
        self.camera.reports = ()
        self.hide()

    def bind(self, index):
        self.clear()
        self.index = index
        frames = {m.frame for battle in index for m in battle.losses}
        self.changes = sorted(frames.union(b.closed for b in index))
        self.setVisible(bool(index))

    def set_return(self, time=None):
        if time:
            self.back.setToolTip("Back to " + time)
        self.back.setVisible(bool(time))
        self.caption()
        self.resized.emit()

    def toggle_history(self, checked):
        if checked:
            self.history_opened.emit()
        self.refresh()
        self.rows.scrollToTop()

    def resizeEvent(self, event):
        self.heading.setVisible(self.width() >= 238)
        self.caption()
        super().resizeEvent(event)

    def caption(self):
        if not self.back.isHidden():
            self.back.setText(self.back.toolTip() if self.width() >= 110 else "Back")
        n = len(self.completed)
        if self.history.isChecked():
            text = "Close" if self.width() >= 238 else "Live"
        elif self.width() < 116:
            text = "History"
        else:
            text = f"History ({n})"
        self.history.setText(text)
        self.history.setEnabled(n > 0)

    def seek(self, frame, playing):
        if not self.index or self.frame == frame:
            return
        previous = self.frame
        self.frame = frame
        moving = playing and previous is not None and frame > previous
        if moving and bisect_right(self.changes, previous) == bisect_right(self.changes, frame):
            return
        if not moving:
            self.deadlines.clear()
            self.rows.opacity.clear()
        live, done = [], []
        for battle in self.index:
            if battle.start > frame:
                break
            if battle.closed <= frame:
                done.append(battle)
            else:
                live.append(battle.at(frame))
        self.active = tuple(live)
        self.completed = tuple(
            sorted(done, key=lambda b: (b.closed, b.last, b.number), reverse=True)
        )
        since = previous if moving else frame - round(DISPLAY_SECONDS * FPS)
        for battle in self.completed:
            if battle.closed <= since:
                break
            if len(battle.losses) > 1:
                self.deadlines[battle.number] = monotonic() + DISPLAY_SECONDS
        if not self.completed:
            self.history.setChecked(False)
        if not moving and self.camera.focused and self.index[self.camera.focused - 1].start > frame:
            self.camera.reset()
        self.refresh()

    def expire(self):
        now = monotonic()
        removed = False
        hovered = self.rows.hovered()
        fading = bool(self.rows.opacity)
        for number, deadline in list(self.deadlines.items()):
            if number in (hovered, self.camera.focused):
                self.deadlines[number] = now + DISPLAY_SECONDS
                self.rows.opacity.pop(number, None)
            elif now >= deadline:
                del self.deadlines[number]
                self.rows.opacity.pop(number, None)
                removed = True
            elif deadline - now < FADE_SECONDS:
                self.rows.opacity[number] = (deadline - now) / FADE_SECONDS
        if removed:
            self.refresh()
        elif fading or self.rows.opacity:
            self.rows.viewport().update()

    def refresh(self):
        if not self.index:
            return
        self.caption()
        if self.history.isChecked():
            entries = self.completed
            self.rows.opacity.clear()
        else:
            entries = self.active + tuple(
                b
                for b in self.completed
                if b.number in self.deadlines or b.number == self.camera.focused
            )
        old = bool(self.cards)
        self.cards = tuple(report(b, self.camera) for b in entries)
        self.rows.display(self.cards)
        self.markers()
        if self.deadlines and not self.history.isChecked():
            if not self.expiry.isActive():
                self.expiry.start()
        else:
            self.expiry.stop()
        if bool(self.cards) != old:
            self.resized.emit()

    def markers(self):
        # Every ongoing fight stays on the map even if the player scrolls the list.
        if not self.index:
            return
        shown = list(self.active)
        for i, card in enumerate(self.cards):
            if card.live:
                continue
            visible = self.rows.visualItemRect(self.rows.item(i)).intersects(
                self.rows.viewport().rect()
            )
            if visible or card.battle.number == self.camera.focused:
                shown.append(card.battle)
        self.camera.reports = shown
        self.camera.update()

    def focus(self, number):
        if self.camera.focused == number:
            self.camera.reset()
            return
        if self.history.isChecked() and any(b.number == number for b in self.active):
            self.history.setChecked(False)
        battle = self.index[number - 1].at(self.frame)
        if battle is not None:
            self.camera.focus_battle(battle)
            self.rows.opacity.pop(number, None)
            self.refresh()
            for row, card in enumerate(self.cards):
                if card.battle.number == number:
                    self.rows.scrollToItem(self.rows.item(row))
                    break

    def unfocus(self):
        self.refresh()
        self.rows.viewport().update()
