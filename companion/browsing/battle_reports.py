"""Playback-aware live tallies, temporary battle reports and seekable history."""

from bisect import bisect_right

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QWidget,
)

from ..replay_stats import battle_eligible
from ..widgets import box, button, label
from .report_cards import ReportCard, expanded_height, replay_rect, report

DISPLAY_SECONDS = 8
FADE_SECONDS = 0.35


class ReportList(QListWidget):
    focus_requested = Signal(int)
    replay_requested = Signal(object)

    def __init__(self, camera):
        super().__init__()
        self.camera = camera
        self.live_height = 0
        self.setItemDelegate(ReportCard(self))
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Battle reports. Enter focuses a fight. R replays it.")
        self.setStyleSheet("QListWidget {background:transparent; border:0; outline:0;}")
        self.pressed_card = None

    def alpha(self, card):
        return 1.0

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()

    def display(self, cards):
        self.live_height = sum(expanded_height(card) for card in cards if card.live)
        for i, card in enumerate(cards):
            item = self.item(i)
            if item and item.data(Qt.ItemDataRole.UserRole) == card:
                continue
            if item is None:
                item = QListWidgetItem()
            description = card.details(self.camera.sides)
            hint = "Click the title to focus or fit the map."
            if not card.live:
                hint += " Press R to replay."
            item.setData(Qt.ItemDataRole.UserRole, card)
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
        card = item.data(Qt.ItemDataRole.UserRole)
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
        if event.button() == Qt.MouseButton.LeftButton and hit and hit == self.pressed_card:
            if hit[1]:
                self.replay_requested.emit(self.itemAt(pos).data(Qt.ItemDataRole.UserRole).battle)
            else:
                self.focus_requested.emit(hit[0])
        self.pressed_card = None

    def keyPressEvent(self, event):
        if item := self.currentItem():
            card = item.data(Qt.ItemDataRole.UserRole)
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
                self.focus_requested.emit(card.battle.number)
                return
            if event.key() == Qt.Key.Key_R and not card.live:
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
        self.heading = label("Battles")
        self.heading.setStyleSheet("font:600 15px 'Segoe UI';color:#eef6ff;")
        self.history = button("Live only", tip="Hide finished battles and show live fights only")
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
        self.clear()

    def clear(self):
        self.index = self.changes = self.active = self.completed = self.cards = ()
        self.frame = None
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
        self.refresh()
        self.rows.scrollToTop()

    def resizeEvent(self, event):
        self.heading.setVisible(self.width() >= 150)
        self.caption()
        super().resizeEvent(event)

    def caption(self):
        if not self.back.isHidden():
            self.back.setText(self.back.toolTip() if self.width() >= 110 else "Back")
        n = sum(1 for b in self.completed if battle_eligible(b))
        if self.history.isChecked():
            text = f"All ({n})" if self.width() >= 120 else "All"
        else:
            text = "Live only" if self.width() >= 120 else "Live"
        self.history.setText(text)
        self.history.setEnabled(n > 0 or self.history.isChecked())

    def seek(self, frame, playing):
        if not self.index or self.frame == frame:
            return
        previous = self.frame
        self.frame = frame
        moving = playing and previous is not None and frame > previous
        if moving and bisect_right(self.changes, previous) == bisect_right(self.changes, frame):
            return
        live, done = [], []
        for battle in self.index:
            if battle.start > frame:
                break
            if battle.closed <= frame:
                done.append(battle)
            else:
                live.append(battle.at(frame))
        self.active = tuple(sorted(live, key=lambda b: (b.start, b.number), reverse=True))
        self.completed = tuple(
            sorted(done, key=lambda b: (b.closed, b.last, b.number), reverse=True)
        )
        if not self.completed:
            self.history.setChecked(False)
        if not moving and self.camera.focused and self.index[self.camera.focused - 1].start > frame:
            self.camera.reset()
        self.refresh()

    def refresh(self):
        if not self.index:
            return
        self.caption()
        focused = self.camera.focused
        live_entries = tuple(b for b in self.active if battle_eligible(b) or b.number == focused)
        if self.history.isChecked():
            entries = live_entries
        else:
            done_entries = tuple(
                b for b in self.completed if battle_eligible(b) or b.number == focused
            )
            entries = live_entries + done_entries
        old = bool(self.cards)
        self.cards = tuple(report(b, self.camera) for b in entries)
        self.rows.display(self.cards)
        # Keep active battle pins on the map; only explicit focus keeps a finished pin.
        self.camera.reports = self.active + tuple(b for b in self.completed if b.number == focused)
        self.camera.update()
        if bool(self.cards) != old:
            self.resized.emit()

    def focus(self, number):
        if self.camera.focused == number:
            self.camera.reset()
            return
        if self.history.isChecked() and not any(b.number == number for b in self.active):
            self.history.setChecked(False)
        battle = self.index[number - 1].at(self.frame)
        if battle is not None:
            self.camera.focus_battle(battle)
            self.refresh()
            for row, card in enumerate(self.cards):
                if card.battle.number == number:
                    self.rows.scrollToItem(self.rows.item(row))
                    break

    def unfocus(self):
        self.refresh()
        self.rows.viewport().update()
