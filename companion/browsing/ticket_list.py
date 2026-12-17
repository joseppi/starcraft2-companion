"""One sidebar with independent replay and opening filter state."""

from contextlib import ExitStack

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QLineEdit,
    QListWidgetItem,
    QSizePolicy,
    QWidget,
)

from ..map_depot import MapCard
from ..planning.catalog import TAGS
from ..play.ticket_art import symbol
from ..replay_store import PAGE_SIZE
from ..sidebar import OpeningCard, OpeningList, OpeningTitle
from ..widgets import box, button, card, combo, label, row
from .openings import RACES, ordered_events, tournament
from .ticket_art import TicketDelegate
from .tickets import Filters


def selector(items, name):
    control = combo(items)
    control.setAccessibleName(name)
    control.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    control.setMinimumWidth(54)
    control.setStyleSheet("padding:5px 8px;")
    return control


class TicketList(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.setMinimumWidth(264)
        self.setMaximumWidth(620)
        self.settings = view.host.browsing.settings
        self.prefix = "tickets/library/" if view.saved else "tickets/discover/"
        self.filters = {
            key: Filters.read(self.settings.value(self.prefix + suffix, "", type=str))
            for key, suffix in ((True, "games"), (False, "players"))
        }
        self.tabs = QButtonGroup(self)
        self.matches = button("Replays", lambda: view.switch(True))
        self.matches.setIcon(symbol("replay"))
        self.openings = button("Openings", lambda: view.switch(False))
        self.openings.setIcon(symbol("custom"))
        self.heading = row(gap=4)
        for control in self.matches, self.openings:
            self.tabs.addButton(control)
            control.setCheckable(True)
            control.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            control.setStyleSheet("padding:7px 3px;")
            self.heading.addWidget(control, 1)
        self.query = QLineEdit()
        self.query.setAccessibleName("Search players, maps, events or builds")
        self.query.addAction(symbol("search"), QLineEdit.LeadingPosition)
        self.query.setPlaceholderText("Players, map or opening")
        self.query.setMaxLength(400)
        self.query.setClearButtonEnabled(True)
        self.matchup = selector(
            ["All matchups", "TvZ", "TvP", "PvZ", "TvT", "PvP", "ZvZ"], "Replay matchup"
        )
        self.opening = selector(["All races", *RACES], "Opening race")
        self.opponent = selector(["All races", *RACES], "Opponent race")
        self.strategy = selector(["Any strategy", *TAGS], "Opening strategy")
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
        self.sort.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.reverse = button("↓", self.direction, tip="Reverse sort direction")
        self.count = OpeningTitle("")
        self.count.setStyleSheet("font-weight:600;")
        self.list = OpeningList(view.service.folder if view.host.native else None)
        self.list.setAccessibleName("Results")
        self.list.setItemDelegate(TicketDelegate(view))
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setMouseTracking(True)
        self.list.setMinimumHeight(60)
        self.list.setStyleSheet("QListWidget::item {border:0; padding:0; margin:0;}")
        self.list.currentItemChanged.connect(self.pick)
        self.page = QWidget()
        pager = box(self.page, gap=4, h=True)
        self.prev = button("‹", lambda: self.turn(-1), tip="Previous page")
        self.next = button("›", lambda: self.turn(1), tip="Next page")
        self.range = label("", "hint")
        self.range.setAlignment(Qt.AlignCenter)
        pager.addWidget(self.prev)
        pager.addWidget(self.range, 1)
        pager.addWidget(self.next)
        self.scan = button("Rescan", view.rescan, "flat", tip="Scan local replay folders again")
        self.legacy = button(
            "Practice builds" if view.saved else "Practice catalog", view.practice, "flat"
        )
        self.clear = button("Clear filters", self.reset, "flat")
        self.scan.setVisible(not view.saved)
        self.videos.setVisible(True)
        self.note = OpeningTitle("hint")
        self.note.hide()
        self.plan, layout = card(11, 5)
        self.plan_group = OpeningTitle("hint")
        self.plan_group.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        layout.addLayout(row(label("Game Plan", "head"), self.plan_group))
        self.current = OpeningTitle("hint")
        layout.addWidget(self.current)
        self.use = button("", view.use_for_matchup, "primary")
        self.use.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.use)
        self.plan.hide()
        self.timer = QTimer(self, singleShot=True, interval=125)
        self.timer.timeout.connect(self.changed)
        self.query.textChanged.connect(lambda *_: self.timer.start())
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
        return (self.matchup, self.opening, self.opponent, self.strategy, self.event, self.sort)

    @property
    def state(self):
        return self.filters[self.view.replays]

    def read(self):
        f = self.state
        f.query = self.query.text()
        f.matchup = self.matchup.currentText() if self.matchup.currentIndex() > 0 else ""
        f.race = self.opening.currentText() if self.opening.currentIndex() > 0 else ""
        f.opponent = self.opponent.currentText() if self.opponent.currentIndex() > 0 else ""
        f.strategy = self.strategy.currentText() if self.strategy.currentIndex() > 0 else ""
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
            for control in (*self.combos, self.query):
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
                (f.sort, self.sort),
            ):
                widget.setCurrentIndex(max(0, widget.findText(key)))
            f.race = self.opening.currentText() if self.opening.currentIndex() > 0 else ""
            f.opponent = self.opponent.currentText() if self.opponent.currentIndex() > 0 else ""
            f.matchup = self.matchup.currentText() if self.matchup.currentIndex() > 0 else ""
            f.strategy = self.strategy.currentText() if self.strategy.currentIndex() > 0 else ""
            self.query.setText(f.query)
            self.videos.setChecked(f.videos)
            self.star.setChecked(f.favorites)
            self.reverse.setText("↓" if f.descending else "↑")
        self.races.setVisible(not games)
        self.matchup.setVisible(games)
        self.strategy.setVisible(not games)
        self.star.setVisible(self.view.saved and not games)
        (self.matches if games else self.openings).setChecked(True)
        self.list.doItemsLayout()

    def direction(self):
        self.state.descending = not self.state.descending
        self.reverse.setText("↓" if self.state.descending else "↑")
        self.changed()

    def reset(self):
        self.filters[self.view.replays] = Filters()
        self.restore()
        self.changed()

    def changed(self, *_):
        self.read()
        self.state.offset = 0
        self.state.scroll = 0
        self.state.selected = ""
        self.view.populate()

    def turn(self, delta):
        self.state.offset += delta * PAGE_SIZE
        self.state.selected = ""
        self.state.scroll = 0
        self.view.populate()

    def pick(self, current, previous):
        if current:
            item = current.data(Qt.UserRole)
            self.state.selected = item.key
            self.view.select(item)

    def bind(self, result, focus):
        f = self.state
        f.offset = result.offset
        noun = "replay" if self.view.replays else "opening"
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
                row.setData(Qt.UserRole, item)
                row.setData(Qt.AccessibleTextRole, item.description)
                row.setData(OpeningCard.links, item.links)
                c = item.card
                row.setData(
                    OpeningCard.map_card, MapCard(c.map_name, c.origin, c.creator, item.description)
                )
                row.setToolTip(item.description)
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
                chosen = selected.data(Qt.UserRole)
                f.selected = chosen.key
                return chosen
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        small = self.width() < 341
        self.sort.setFixedWidth(82 if small else 105)
        self.videos.setVisible(
            not (small and self.view.saved and not self.view.replays) or self.videos.isChecked()
        )
        for b in (self.matches, self.openings):
            b.setIconSize(QSize(0, 0) if small else QSize(16, 16))
        self.root.setSpacing(5 if self.height() < 660 else 9)
        self.legacy.setText(
            ("Builds" if self.view.saved else "Practice")
            if small
            else ("Practice builds" if self.view.saved else "Practice catalog")
        )
