"""One sidebar with independent replay and opening filter state."""

from contextlib import ExitStack

from PySide6.QtCore import QPoint, QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QLineEdit,
    QListWidgetItem,
    QSizePolicy,
    QWidget,
)

from ..map_depot import MapCard
from ..opening_hover import OpeningTimelineHover
from ..play.ticket_art import symbol
from ..replay_store import PAGE_SIZE
from ..sidebar import OpeningCard, OpeningList, OpeningTitle
from ..widgets import Toggle, box, button, card, combo, label, row
from .intent import OPENERS, STRATEGIES
from .openings import RACES, ordered_events, tournament
from .ticket_art import TicketDelegate
from .tickets import Filters


def selector(items, name):
    control = combo(items)
    control.setAccessibleName(name)
    control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    control.setMinimumWidth(54)
    control.setStyleSheet("padding:5px 8px;")
    return control


class TicketResults(OpeningList):
    """Show an opening timeline popup on Build Cards and a map popup only on Replay Cards."""

    def __init__(self, view, folder=None):
        super().__init__(folder)
        self.view = view
        self.timeline_hover = None

    def cancel_summary(self, *_, crossing=False):
        if self.timeline_hover:
            self.timeline_hover.dismiss()
        super().cancel_summary(crossing=crossing)

    def resizeEvent(self, event):
        if self.timeline_hover:
            self.timeline_hover.dismiss()
        super().resizeEvent(event)

    def show_summary(self):
        pos = QCursor.pos()
        item = self.itemAt(self.viewport().mapFromGlobal(pos))
        if (
            item
            and self.row(item) == self.hover_row
            and self.isVisible()
            and not QApplication.mouseButtons()
        ):
            target = self.link_at(self.viewport().mapFromGlobal(pos))
            ticket = item.data(Qt.ItemDataRole.UserRole)
            if not target and ticket is not None and not ticket.replay:
                if self.timeline_hover is None:
                    self.timeline_hover = OpeningTimelineHover(self)
                rect = self.visualItemRect(item)
                rect.moveTopLeft(self.viewport().mapToGlobal(rect.topLeft()))
                self.timeline_hover.show_for_card(
                    ticket.card,
                    rect,
                    pos,
                    folder=self.view.service.folder,
                    saved=self.view.saved,
                    art=self.view.art.get(ticket.card.race),
                    anchor_widget=self,
                    store=self.view.store,
                )
                return
        super().show_summary()


class TicketList(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.setMinimumWidth(264)
        self.setMaximumWidth(760)
        self.settings = view.host.browsing.settings
        self.prefix = "tickets/library/" if view.saved else "tickets/discover/"
        self.filters = {
            key: Filters.read(self.settings.value(self.prefix + suffix, "", type=str))
            for key, suffix in ((True, "games"), (False, "players"))
        }
        # A dropped practice attempt can be previewed without storing its identity.
        self.filters[None] = Filters()
        self.tabs = QButtonGroup(self)
        self.matches = button("Replays", lambda: view.switch(True))
        self.matches.setIcon(symbol("replay"))
        self.openings = button("Openings", lambda: view.switch(False))
        self.openings.setIcon(symbol("custom"))
        self.history = button(
            "Practice history",
            lambda: view.switch(True, history=True),
            tip="Review your practice games separately from saved replays and openings",
        )
        if not view.saved:
            self.history.hide()
        self.heading = row(gap=4)
        for control in self.matches, self.openings, self.history:
            self.tabs.addButton(control)
            control.setCheckable(True)
            control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            control.setStyleSheet("padding:7px 3px;")
            self.heading.addWidget(control, 5 if control is self.history else 4)
        self.query = QLineEdit()
        self.query.setAccessibleName("Search players, maps, events or builds")
        self.query.addAction(symbol("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.query.setPlaceholderText("Players, map or opening")
        self.query.setMaxLength(400)
        self.query.setClearButtonEnabled(True)
        self.matchup = selector(
            ["All matchups", "TvZ", "TvP", "PvZ", "TvT", "PvP", "ZvZ"], "Replay matchup"
        )
        self.opening = selector(["All races", *RACES], "Opening race")
        self.opponent = selector(["All races", *RACES], "Opponent race")
        self.strategy = selector(["Any strategy", *STRATEGIES], "Opening strategy")
        self.opener = selector(["Any opener", *OPENERS], "Earlier opening action")
        self.defenses = Toggle("Include defenses")
        self.defenses.setAccessibleName("Include defenses")
        self.defenses.setToolTip("Show openings recorded during a home defense.")
        self.defenses.toggled.connect(self.changed)
        self.event = selector(["All events"], "Tournament")
        self.races = QWidget()
        grid = box(self.races, gap=2)
        captions = row(label("Opening race", "hint"), label("Opponent race", "hint"), gap=8)
        captions.setStretch(0, 1)
        captions.setStretch(1, 1)
        grid.addLayout(captions)
        grid.addLayout(row(self.opening, self.opponent, gap=8))
        self.videos = button("VOD", self.changed, tip="Only show games with video")
        self.star = button("☆", self.changed, tip="Only show favorites")
        for control in self.videos, self.star:
            control.setCheckable(True)
        self.sort = selector(["Date", "Duration", "Map", "Player", "Patch", "Strategy"], "Sort by")
        self.sort.setFixedWidth(105)
        self.sort.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.reverse = button("↓", self.direction, tip="Reverse sort direction")
        self.count = OpeningTitle("")
        self.count.setStyleSheet("font-weight:600;")
        self.list = TicketResults(view, view.service.folder if view.host.native else None)
        self.list.setAccessibleName("Results")
        self.list.setItemDelegate(TicketDelegate(view))
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setUniformItemSizes(False)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMouseTracking(True)
        self.list.setMinimumHeight(60)
        self.list.setStyleSheet("QListWidget::item {border:0; padding:0; margin:0;}")
        self.list.currentItemChanged.connect(self.pick)
        self.page = QWidget()
        pager = box(self.page, gap=4, h=True)
        self.prev = button("‹", lambda: self.turn(-1), tip="Previous page")
        self.next = button("›", lambda: self.turn(1), tip="Next page")
        self.range = label("", "hint")
        self.range.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pager.addWidget(self.prev)
        pager.addWidget(self.range, 1)
        pager.addWidget(self.next)
        self.scan = button("Rescan", view.rescan, "flat", tip="Scan local replay folders again")
        self.legacy = button(
            "Practice builds" if view.saved else "Practice catalog", view.practice, "flat"
        )
        self.legacy.hide()
        self.clear = button("Clear filters", self.reset, "flat")
        self.scan.setVisible(not view.saved)
        self.videos.setVisible(True)
        self.note = OpeningTitle("hint")
        self.note.hide()
        self.plan, layout = card(11, 5)
        self.plan_group = OpeningTitle("hint")
        self.plan_group.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(row(label("Game Plan", "head"), self.plan_group))
        self.current = OpeningTitle("hint")
        layout.addWidget(self.current)
        self.use = button("", view.use_for_matchup, "primary")
        self.use.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.use)
        self.plan.hide()
        self.timer = QTimer(self, singleShot=True, interval=125)
        self.timer.timeout.connect(self.view.populate)
        self.query.textChanged.connect(self.queue_search)
        for control in self.combos:
            control.currentIndexChanged.connect(self.changed)
        for c in (
            self.videos,
            self.star,
            self.reverse,
            self.prev,
            self.next,
            self.scan,
            self.legacy,
            self.clear,
        ):
            c.setStyleSheet("padding:3px 6px;")
        self.root = box(self, gap=8)
        self.root.addLayout(self.heading)
        self.root.addWidget(self.query)
        self.root.addWidget(self.races)
        self.root.addLayout(row(self.matchup, self.strategy, self.event, gap=8))
        self.root.addLayout(row(self.opener, self.defenses, gap=8))
        stats = row(self.count, self.star, self.videos, self.sort, self.reverse, gap=5)
        stats.setStretch(0, 1)
        self.root.addLayout(stats)
        self.root.addWidget(self.list, 1)
        self.root.addWidget(self.page)
        self.root.addWidget(self.note)
        self.root.addLayout(row(self.scan, self.legacy, None, self.clear, gap=2))
        self.root.addWidget(self.plan)

    @property
    def combos(self):
        return (
            self.matchup,
            self.opening,
            self.opponent,
            self.strategy,
            self.opener,
            self.event,
            self.sort,
        )

    @property
    def filter_key(self):
        return None if self.view.history else self.view.replays

    @property
    def state(self):
        return self.filters[self.filter_key]

    def read(self):
        f = self.state
        f.query = self.query.text()
        f.matchup = self.matchup.currentText() if self.matchup.currentIndex() > 0 else ""
        f.race = self.opening.currentText() if self.opening.currentIndex() > 0 else ""
        f.opponent = self.opponent.currentText() if self.opponent.currentIndex() > 0 else ""
        f.strategy = self.strategy.currentText() if self.strategy.currentIndex() > 0 else ""
        f.opener = self.opener.currentText() if self.opener.currentIndex() > 0 else ""
        f.include_defenses = self.defenses.isChecked()
        f.event = self.event.currentData() or ""
        f.videos = self.videos.isChecked()
        f.favorites = self.star.isChecked()
        f.sort = self.sort.currentText()
        f.scroll = self.list.verticalScrollBar().value()

    def remember(self):
        if self.view.ready and not self.view.waiting:
            self.read()
        for key, suffix in ((True, "games"), (False, "players")):
            self.settings.setValue(self.prefix + suffix, self.filters[key].dump())
        self.settings.setValue(self.prefix + "replays", self.view.replays)

    def restore(self):
        self.timer.stop()
        games = self.view.replays
        f = self.state
        with ExitStack() as stack:
            for control in (*self.combos, self.query, self.defenses):
                stack.enter_context(QSignalBlocker(control))
            self.event.clear()
            self.event.addItem("All events", "")
            events = {t.card.event for t in self.view.deck.items(games)}
            for event in ordered_events(events):
                self.event.addItem(tournament(event), event)
            self.event.setCurrentIndex(max(0, self.event.findData(f.event)))
            if self.view.ready and self.event.currentIndex() == 0:
                f.event = ""
            for key, widget in (
                (f.matchup, self.matchup),
                (f.race, self.opening),
                (f.opponent, self.opponent),
                (f.strategy, self.strategy),
                (f.opener, self.opener),
                (f.sort, self.sort),
            ):
                widget.setCurrentIndex(max(0, widget.findText(key)))
            f.race = self.opening.currentText() if self.opening.currentIndex() > 0 else ""
            f.opponent = self.opponent.currentText() if self.opponent.currentIndex() > 0 else ""
            f.matchup = self.matchup.currentText() if self.matchup.currentIndex() > 0 else ""
            f.strategy = self.strategy.currentText() if self.strategy.currentIndex() > 0 else ""
            f.opener = self.opener.currentText() if self.opener.currentIndex() > 0 else ""
            self.defenses.setChecked(f.include_defenses)
            self.query.setText(f.query)
            self.videos.setChecked(f.videos)
            self.star.setChecked(f.favorites)
            self.reverse.setText("↓" if f.descending else "↑")
        self.races.setVisible(not games)
        self.matchup.setVisible(games)
        self.strategy.setVisible(not games)
        self.opener.setVisible(not games)
        self.defenses.setVisible(not games and not self.view.saved)
        self.star.setVisible(self.view.saved and not games)
        self.event.setVisible(not self.view.history)
        self.show_video_filter()
        self.query.setPlaceholderText(
            "Players, map, opening or trial" if self.view.history else "Players, map or opening"
        )
        active = self.history if self.view.history else self.matches if games else self.openings
        active.setChecked(True)
        self.list.doItemsLayout()

    def show_video_filter(self):
        compact = self.width() < 341 and self.view.saved and not self.view.replays
        self.videos.setVisible(not self.view.history and (not compact or self.videos.isChecked()))

    def direction(self):
        self.state.descending = not self.state.descending
        self.reverse.setText("↓" if self.state.descending else "↑")
        self.changed()

    def reset(self):
        self.filters[self.filter_key] = Filters()
        self.restore()
        self.changed()

    def reset_position(self):
        self.state.offset = 0
        self.state.scroll = 0
        self.state.selected = ""

    def queue_search(self, text):
        # A scan can finish and restore the controls between keystrokes.
        # Save the input now and debounce only the list refresh.
        self.state.query = text
        self.reset_position()
        self.timer.start()

    def changed(self, *_):
        self.timer.stop()
        self.read()
        self.reset_position()
        self.view.populate()

    def turn(self, delta):
        self.state.offset += delta * PAGE_SIZE
        self.state.selected = ""
        self.state.scroll = 0
        self.view.populate()

    def pick(self, current, previous):
        if current:
            item = current.data(Qt.ItemDataRole.UserRole)
            self.state.selected = item.key
            self.view.select(item)

    @staticmethod
    def fill(row, item):
        description = item.description
        row.setData(Qt.ItemDataRole.UserRole, item)
        row.setData(Qt.ItemDataRole.AccessibleTextRole, description)
        row.setData(OpeningCard.links, item.links)
        c = item.card
        row.setData(
            OpeningCard.map_card,
            MapCard(c.map_name, c.origin, c.creator, description) if item.replay else None,
        )
        row.setToolTip(description)

    def apply_orders(self, changed):
        """Keep the viewport and current replay intact during a long first scan."""
        f = self.state
        if f.query or (
            not self.view.replays
            and (
                f.opener
                or f.strategy
                or f.sort == "Strategy"
                or any(
                    not item.replay
                    and (item.card.replay_only or (item.card.defending and not f.include_defenses))
                    for item in changed.values()
                )
            )
        ):
            focus = self.view.selected.key if self.view.selected else ""
            f.scroll = self.list.verticalScrollBar().value()
            result = self.view.deck.search(f, replays=self.view.replays, focus=focus)
            self.bind(result, focus)
            self.list.verticalScrollBar().setValue(f.scroll)
            return
        with QSignalBlocker(self.list):
            for i in range(self.list.count()):
                row = self.list.item(i)
                key = row.data(Qt.ItemDataRole.UserRole).key
                if item := changed.get(key):
                    self.fill(row, item)

    def bind(self, result, focus):
        f = self.state
        f.offset = result.offset
        noun = "game" if self.view.history else "replay" if self.view.replays else "opening"
        self.count.setText(f"{result.matches:,} {noun}{'' if result.matches == 1 else 's'}")
        self.count.setToolTip(f"{result.matches:,} of {result.total:,}")
        self.page.setVisible(result.matches > PAGE_SIZE)
        self.range.setText(
            f"{result.offset + 1} – {result.offset + len(result.rows)}  /  {result.matches:,}"
        )
        self.prev.setEnabled(result.offset > 0)
        self.next.setEnabled(result.offset + PAGE_SIZE < result.matches)
        selected = None
        with QSignalBlocker(self.list):
            self.list.clear()
            for item in result.rows:
                row = QListWidgetItem()
                self.fill(row, item)
                self.list.addItem(row)
                if item.key == (focus or f.selected):
                    selected = row
            if selected is None and not focus:
                selected = self.list.item(0)
            if selected:
                self.list.setCurrentItem(selected)
                self.list.doItemsLayout()
                self.list.verticalScrollBar().setValue(f.scroll)
                if focus:
                    self.list.scrollToItem(selected)
                chosen = selected.data(Qt.ItemDataRole.UserRole)
                f.selected = chosen.key
                return chosen
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        small = self.width() < 341
        scale = self.view.scale
        if (scale, self.width()) != getattr(self, "_layout", None):
            scroll = self.list.verticalScrollBar()
            top = self.list.indexAt(QPoint(2, 1))
            y = self.list.visualRect(top).y() if top.isValid() else 0
            selected = self.list.currentIndex()
            visible = selected.isValid() and self.list.visualRect(selected).intersects(
                self.list.viewport().rect()
            )
            self._layout = (scale, self.width())
            self.list.doItemsLayout()
            if top.isValid():
                scroll.setValue(scroll.value() + self.list.visualRect(top).y() - y)
            if visible:
                self.list.scrollToItem(self.list.currentItem())
        self.sort.setFixedWidth(82 if small else round(105 * max(1, scale)))
        self.show_video_filter()
        self.defenses.setText("Defenses" if small and scale > 1 else "Include defenses")
        self.history.setText("History" if small else "Practice history")
        hide_icons = small or (self.view.saved and self.width() < 390)
        for b in (self.matches, self.openings):
            side = 0 if hide_icons else round(16 * max(1, scale))
            b.setIconSize(QSize(side, side))
        self.root.setSpacing(5 if self.height() < 660 else 9)
        self.legacy.setText(
            ("Builds" if self.view.saved else "Practice")
            if small
            else ("Practice builds" if self.view.saved else "Practice catalog")
        )
