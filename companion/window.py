import sqlite3
from time import perf_counter as monotonic

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QInputDialog,
    QLineEdit,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSystemTrayIcon,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from .browsing.library import Browser, practice_source, reviewed_event, summary
from .browsing.openings import search_terms
from .cards import BuildCard
from .dialogs import Preferences, Review
from .discover_ui import Discover
from .geometry import WindowGeometry, desktop_settings, text_size
from .getting_started import GettingStarted, GuideCue, is_tank_drop
from .macro import MacroPanel
from .map_depot import MapCard
from .maps import ALL_MAPS, DEFAULT
from .maps_ui import Maps
from .match_ui import MatchOverlay
from .model import MATCHES, stamp
from .planning.catalog import TAGS, opening, presentation
from .planning.readiness import build_benchmark
from .play.replay_viewer import ReplayViewer
from .play.ticket_art import PlayArt
from .replay_store import REVIEWED_NAME, ReplayStore
from .sc2_icons import GameIcons
from .sidebar import (
    OpeningCard,
    OpeningList,
    OpeningTitle,
    SidebarSplit,
    build_subtitle,
    build_summary,
)
from .timeline import Timeline, emblem, placement
from .updates import Updates
from .version import VERSION
from .vod_ui import VideoEditor
from .vods import DEFAULTS, card_links, recording_key
from .widgets import (
    Preview,
    box,
    button,
    card,
    choose_replay,
    combo,
    desktop_style,
    fit_ticket_page,
    label,
    row,
    set_badge,
)
from .windows import Hotkeys, bounds, find_game

AUTO_HELP = {
    "Waiting for SC2": "Start SC2 to practice.",
    "Menu / loading": "Waiting for the match clock.",
    "SC2 disconnected": "Reconnecting to SC2…",
    "Replay": "Replays are skipped.",
    "Game paused": "Waiting for the SC2 clock.",
    "Complete": "Ready for the next match.",
    "In game": "Following the SC2 clock.",
}


class WorkflowArrow(QWidget):
    """A fixed-size connector between practice steps."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(26, 18)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, event):
        arrow = QPainterPath()
        arrow.moveTo(2, 9)
        arrow.lineTo(24, 9)
        arrow.moveTo(17, 2)
        arrow.lineTo(24, 9)
        arrow.lineTo(17, 16)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#74d5c7"), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(arrow)


class Window(QWidget):
    def __init__(self, service, native=True):
        super().__init__()
        self.service = service
        self.updates = Updates(self, service.folder)
        self.native = native
        self.game_icons = GameIcons(self)
        self.pack = self.game_icons.pack(service.settings.icons)
        self.issue = ""
        self.api_issue = ""
        self.keys = None
        self.tray = None
        self.last_revision = -1
        self.last_status = None
        self.current_plan = None
        self.trial = None
        self.closing = False
        self.next_bounds = 0
        self.next_search = 0
        self.game = None
        self.target = None
        self.overlay_area = None
        self.overlay = Timeline(True)
        self.macro = MacroPanel()
        self.last_macro = None
        self.macro_match = None
        self.match_overlay = MatchOverlay(self)
        self.setWindowTitle(f"SC2 Companion {VERSION}")
        self.setWindowIcon(emblem())
        available = QApplication.primaryScreen().availableGeometry()
        compact = native and available.height() < 790
        self.setMinimumSize(900, 600 if compact else 680)
        self.set_text_size(text_size(desktop_settings(service.folder)))
        self.setAcceptDrops(True)
        root = box(self, 14 if compact else 22, 10 if compact else 18)
        logo = label()
        logo.setPixmap(self.windowIcon().pixmap(36, 36))
        self.settings = button(
            "Settings",
            self.preferences,
            "flat",
            "Overlay, shortcuts, icons, updates and local data",
        )
        self.discover = None
        self.collections = {}
        self.replay_viewer = ReplayViewer(self)
        self.replay_positions = {}
        self.scan_replays = native
        self.custom_vods = ReplayStore.saved_vods(service.folder / "discover")
        self.maps = None
        self.play = None
        self.nav = QButtonGroup(self)
        self.discover_tab = button("Discover", lambda: self.show_tickets(False))
        self.library_tab = button("Library", lambda: self.show_tickets(True))
        self.maps_tab = button("Game Plan", self.show_maps)
        self.play_tab = button("Play", self.show_play)
        for tab, purpose in (
            (self.discover_tab, "Step 1 of 4. Find an opening to add to your library."),
            (self.library_tab, "Step 2 of 4. Learn the build order."),
            (self.maps_tab, "Step 3 of 4. Choose builds for your next match."),
            (self.play_tab, "Step 4 of 4. Practice against a local opponent."),
        ):
            tab.setAccessibleDescription(purpose)
            tab.setCheckable(True)
            self.nav.addButton(tab)
        self.library_tab.setChecked(True)
        self.guide = GettingStarted(service)
        self.guide.shortcut_requested.connect(self.guide_shortcut)
        self.import_button = button("+  Import replay", self.import_build)
        self.brand = label("SC2 Companion", "brand")
        self.header = row(
            logo,
            self.brand,
            6,
            self.discover_tab,
            WorkflowArrow(),
            self.library_tab,
            WorkflowArrow(),
            self.maps_tab,
            WorkflowArrow(),
            self.play_tab,
            None,
            self.import_button,
            self.guide.toggle,
            self.settings,
        )
        root.addLayout(self.header)
        self.update_bar, update_layout = card(6, 0)
        self.update_title = label("", "good")
        update_layout.addLayout(
            row(
                5,
                self.update_title,
                None,
                button("What's new", lambda: self.updates.show_notes(self), "flat"),
                button(
                    "Download update",
                    self.updates.open_release,
                    "primary",
                    "Open the official release on GitHub",
                ),
                button("Later", self.defer_update, "flat"),
            )
        )
        self.update_bar.hide()
        root.addWidget(self.update_bar)
        self.updates.changed.connect(self.update_notice)
        left = box(gap=12)
        self.total = label("", "hint")
        self.saved_tickets = button(
            "Saved tickets",
            lambda: self.show_tickets(True),
            "flat",
            tip="Open saved replays and openings",
        )
        self.saved_tickets.setStyleSheet("padding:1px 3px;")
        heading = row(label("PRACTICE", "small"), self.total, None, self.saved_tickets, gap=4)
        left.addLayout(heading)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search openings")
        self.filter = combo(["All matchups"] + MATCHES)
        self.star = button("☆  Favorites", self.populate, tip="Show favorites only")
        self.star.setCheckable(True)
        left.addWidget(self.search)
        left.addLayout(row(self.filter, self.star))
        self.tag_filters = {}
        filters = box(gap=5)
        for index, (tag, (color, bg, tip)) in enumerate(TAGS.items()):
            if index % 3 == 0:
                line = row(gap=5)
                filters.addLayout(line)
            chip = button(tag, self.populate, tip=tip + " Select multiple tags to match any.")
            chip.setCheckable(True)
            chip.setStyleSheet(
                "QPushButton {font:600 12px 'Segoe UI'; padding:3px 4px; border-radius:6px;"
                f"color:{color}; background:{bg}; border:1px solid {bg};}}"
                f"QPushButton:hover {{border-color:{color};}}"
                f"QPushButton:checked {{background:{color};color:#081322;border-color:{color};}}"
            )
            line.addWidget(chip, 1)
            self.tag_filters[tag] = chip
        left.addLayout(filters)
        self.list = OpeningList(service.folder)
        self.list.setAccessibleName("Library openings")
        self.library_rows = None
        self.guided_item = None
        left.addWidget(self.list, 1)
        self.clear = button("Clear filters", self.reset_filter, "flat")
        left.addWidget(self.clear)
        sidebar = QWidget()
        self.sidebar = sidebar
        sidebar.setMinimumWidth(254)
        sidebar.setLayout(left)
        self.detail = QWidget()
        main = box(self.detail, gap=8 if compact else 13)
        self.title = OpeningTitle("title", wrap=True)
        self.tag = label()
        self.meta = OpeningTitle("hint")
        self.meta.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.favorite = button("☆", self.fav, tip="Toggle favorite")
        self.options = button("•••", self.menu, tip="More opening options")
        self.edit = button("Review / Edit", self.review)
        headline = row(self.tag, self.title, self.favorite, self.edit, self.options)
        headline.setStretch(1, 1)
        main.addLayout(headline)
        main.addWidget(self.meta)
        panel, inside = card(10 if compact else 16, 7 if compact else 10)
        practice, controls = card(8, 4)
        practice.setMinimumWidth(178)
        self.status = OpeningTitle("good", wrap=True)
        self.elapsed = label("", "clock")
        session_row = row(self.status, self.elapsed, gap=4)
        session_row.setStretch(0, 1)
        controls.addLayout(session_row)
        self.help = OpeningTitle("hint")
        controls.addWidget(self.help)
        self.show_overlay = button("Show overlay", lambda: self.control("visibility"))
        controls.addWidget(self.show_overlay)
        self.activate = button("Use this Build Order", self.use_opening, "primary")
        self.activate.setStyleSheet("""
            QPushButton {font:600 15px 'Segoe UI'; padding:7px 8px; min-height:25px;}
            QPushButton#using {background:#223244; border-color:#41536a; color:#d5e0ee;}
            QPushButton#using:hover {background:#2c445b; border-color:#69e3cb;}
        """)
        self.activate.setMaximumHeight(62)
        self.activate.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        controls.addWidget(self.activate, 1)
        self.preview = Preview(overview=self.pack, folder=service.folder, practice=practice)
        inside.addWidget(self.preview, 1)
        main.addWidget(panel, 1)
        self.warning = label("", "warn", True)
        self.warning.setMaximumWidth(650)
        main.addWidget(self.warning)
        self.empty = QWidget()
        blank = box(self.empty)
        blank.addStretch()
        blank.addWidget(label("Find your first opening", "title"), 0, Qt.AlignCenter)
        blank.addWidget(
            label("Browse local games or import a replay.", "hint"),
            0,
            Qt.AlignCenter,
        )
        blank.addWidget(
            button("Discover openings", lambda: self.show_tickets(False, replays=False), "primary"),
            0,
            Qt.AlignCenter,
        )
        blank.addStretch()
        self.library = SidebarSplit(
            service.folder, "library", sidebar, self.detail, self.empty, heading
        )
        root.addWidget(self.guide, 1)
        self.guide.pages.addWidget(self.library)
        self.browsing = Browser(self)
        self.browsing.images_ready.connect(self.update_plan_art)
        if (
            native
            and self.pack.folder
            and service.plan_library.timings
            and self.browsing.installed is None
        ):
            self.browsing.load_icons()
        self.preview.drill_finished.connect(lambda: self.guide.complete("drill"))
        self.search.textChanged.connect(self.populate)
        self.filter.currentIndexChanged.connect(self.populate)
        self.list.currentItemChanged.connect(self.select)
        self.list.itemDoubleClicked.connect(lambda *_: self.review())
        if native:
            self.keys = Hotkeys(self.control)
            try:
                self.keys.restore(service.settings)
            except ValueError as exc:
                self.issue = str(exc)
            if QSystemTrayIcon.isSystemTrayAvailable():
                self.create_tray()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.tick()
        width = 1320 if self.guide.enabled else 1020
        self.geometry_memory = WindowGeometry(self, "library", QSize(width, 742))
        if self.browsing.settings.value("tickets/start") == "saved":
            self.show_tickets(True)

    def defer_update(self):
        self.updates.dismissed = True
        self.update_bar.hide()

    def update_notice(self):
        release = self.updates.available
        if release:
            self.update_title.setText(f"Update available  ·  {release.version}")
        state = self.service.snapshot()
        self.update_bar.setVisible(
            bool(
                release
                and self.updates.automatic
                and not self.updates.dismissed
                and not self.trial
                and not self.service.playing_offline
                and not state["manual"]
                and state["status"] not in ("In game", "Game paused")
            )
        )

    def hide_tickets(self):
        for collection in self.collections.values():
            collection.hide()

    def show_tickets(self, saved, *, replays=None, key="", preview=None, history=None):
        from .browsing.collection import Collection

        if preview is not None and preview.practice:
            saved, history, replays, key = True, True, True, preview.origin
        self.hide_maps()
        if self.play:
            self.play.hide()
        if self.discover:
            self.discover.hide()
        self.library.hide()
        self.hide_tickets()
        if saved not in self.collections:
            self.collections[saved] = Collection(self, saved=saved)
            self.guide.pages.addWidget(self.collections[saved])
        page = self.collections[saved]
        (self.library_tab if saved else self.discover_tab).setChecked(True)
        self.import_button.show()
        page.show()
        page.open_view(replays=replays, key=key, preview=preview, history=history)
        return page

    def show_discover(self, *, find_tank=False, source=None):
        self.hide_tickets()
        if self.play:
            self.play.hide()
        self.hide_maps()
        try:
            if self.discover is None:
                self.discover = Discover(self)
                self.guide.pages.addWidget(self.discover)
                self.discover.preview.drill_finished.connect(lambda: self.guide.complete("drill"))
            elif not find_tank:
                self.discover.populate()
            if find_tank:
                self.discover.find_tank_drop()
        except (OSError, sqlite3.Error, ValueError):
            self.show_library()
            QMessageBox.warning(
                self,
                "Could not open Discover",
                "Your library is still available. Check the tournament database and free disk "
                "space in Settings → App & updates → Open data folder. "
                "Keep a copy of the profile before trying to restore a backup.",
            )
            return
        self.discover_tab.setChecked(True)
        self.library.hide()
        self.import_button.hide()
        self.discover.show()
        if find_tank:
            self.discover.highlight_result(source or self.discover_tab)
        elif (
            self.discover.current
            and self.discover.current.creator != REVIEWED_NAME
            and not self.discover.preview.isHidden()
        ):
            self.guide.complete("discover")

    def show_library(self):
        self.hide_tickets()
        self.browsing.settings.setValue("tickets/start", "practice")
        if self.play:
            self.play.hide()
        self.hide_maps()
        if self.discover:
            self.discover.hide()
            if self.custom_vods != self.discover.custom_vods:
                self.custom_vods = self.discover.custom_vods
                self.populate()
        self.library_tab.setChecked(True)
        self.library.show()
        self.import_button.setVisible(self.browsing.terran)

    def show_maps(self):
        self.hide_tickets()
        self.service.refresh_plan_library()
        if self.native and self.pack.folder and self.browsing.installed is None:
            self.browsing.load_icons()
        if self.play:
            self.play.hide()
        if self.discover:
            self.discover.hide()
        if self.maps is None:
            self.maps = Maps(self)
            self.guide.pages.addWidget(self.maps)
        else:
            self.maps.refresh()
        self.maps_tab.setChecked(True)
        self.library.hide()
        self.import_button.hide()
        self.maps.show()

    def show_play(self):
        from .play.screen import Practice

        self.hide_tickets()
        self.hide_maps()
        if self.discover:
            self.discover.hide()
        self.library.hide()
        self.import_button.hide()
        if self.play is None:
            self.play = Practice(self)
            self.guide.pages.addWidget(self.play)
        elif self.play.isHidden() or not self.play.ready:
            self.play.refresh()
        self.play_tab.setChecked(True)
        self.play.show()
        self.play_tab.setFocus(Qt.OtherFocusReason)

    def hide_maps(self):
        if self.maps:
            self.maps.hide()
        self.match_overlay.stop_test()

    def fit_header(self):
        # Keep Settings and Getting Started readable at the largest desktop text size.
        width = self.width()
        scale = max(0, self.text_percent - 100)
        compact = width < 925 + scale * 5
        self.brand.setVisible(width >= 1080 + scale * 7)
        self.header.setSpacing(4 if compact else 10)
        self.import_button.setText("+ Import" if compact else "+  Import replay")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_header()
        # Spend extra height on margins gradually so enlarging the window
        # never hides the unit cards at a single padding breakpoint.
        space = max(0, min(1, (self.height() - 705) / 120))
        pad = 8 + round(14 * space)
        self.layout().setContentsMargins(pad, pad, pad, pad)
        self.layout().setSpacing(6 + round(12 * space))
        self.detail.layout().setSpacing(6 + round(7 * space))

    def create_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        menu = QMenu(self)
        self.tray_status = menu.addAction("Waiting")
        self.tray_status.setEnabled(False)
        menu.addAction("Show library", self.restore)
        for text, action in [
            ("Start / pause / resume", "toggle"),
            ("Reset", "reset"),
            ("Show / hide overlay", "visibility"),
            ("Exit manual", "auto"),
        ]:
            menu.addAction(text, lambda checked=False, a=action: self.control(a))
        menu.addSeparator()
        menu.addAction("Quit SC2 Companion", lambda: QApplication.exit(0))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self.restore() if reason == QSystemTrayIcon.Trigger else None
        )
        self.tray.show()
        self.tray_hint_shown = False

    def restore(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if not self.closing and self.play and self.play.busy and not self.tray:
            event.ignore()
            self.play.request_close()
            return
        self.match_overlay.stop_test()
        if self.trial:
            self.trial.stop_test()
        if self.tray:
            event.ignore()
            self.hide()
            if not self.tray_hint_shown and not self.service.snapshot()["visible"]:
                self.tray_hint_shown = True
                self.tray.showMessage(
                    "SC2 Companion is running in the tray",
                    "Click the tray icon to reopen. Right-click it to quit.",
                    QSystemTrayIcon.Information,
                    4000,
                )
        else:
            self.overlay.hide()
            self.macro.hide()
            event.accept()

    def shutdown(self):
        self.closing = True
        if self.replay_viewer.current:
            self.replay_viewer.stop()
            self.replay_viewer.wait()
        if self.maps:
            self.maps.strategy.jobs.shutdown()
        for collection in self.collections.values():
            collection.shutdown()
        self.browsing.settings.sync()
        if self.play:
            self.play.shutdown()
        self.game_icons.cancelled.set()
        self.match_overlay.close()
        if self.discover:
            self.discover.stop()
        if self.trial:
            self.trial.stop_test()
        self.timer.stop()
        self.overlay.hide()
        self.macro.hide()
        if self.tray:
            self.tray.hide()
        if self.keys:
            self.keys.clear()

    def reset_filter(self, query=""):
        for chip in self.tag_filters.values():
            chip.setChecked(False)
        self.search.setText(query)
        self.filter.setCurrentIndex(0)
        self.star.setChecked(False)
        self.populate()

    def populate(self, *args):
        s = self.service
        tags = {tag for tag, chip in self.tag_filters.items() if chip.isChecked()}
        terms = search_terms(self.search.text())
        with s.lock, QSignalBlocker(self.list):
            rows = []
            automatic = s.automatic_default
            builds = s.builds if self.browsing.terran else {}
            for i, b in sorted(
                builds.items(),
                key=lambda item: (not item[1].favorite, item[1].name.casefold()),
            ):
                if self.star.isChecked() and not b.favorite:
                    continue
                if self.filter.currentIndex() and b.matchup != self.filter.currentText():
                    continue
                card_info = opening(b)
                title, tag = card_info.title, card_info.tag
                if tags and tag not in tags:
                    continue
                opponent = b.track.opponent if b.track else ""
                origin = recording_key(b)
                detail = (
                    f"{b.player} vs {opponent}   ·   {b.track.played[:10]}" if opponent else b.name
                )
                map_card = MapCard(b.map_name, origin or b.origin, b.creator, detail)
                search = " ".join(
                    (
                        b.name,
                        b.player,
                        title,
                        tag,
                        b.matchup,
                        reviewed_event(origin),
                        b.creator,
                        opponent,
                        b.map_name,
                        map_card.title,
                        card_info.original,
                        card_info.alias,
                        *card_info.units,
                    )
                ).casefold()
                if not all(term in search for term in terms):
                    continue
                prefix = "★  " if b.favorite else ""
                point = build_benchmark(b, card_info)
                subtitle = build_subtitle(b, card_info, with_map=False, point=point)
                meta = (
                    point.footer(b.matchup)
                    if point
                    else f"{b.matchup}  ·  Cutoff {stamp(b.cutoff)}"
                )
                links = card_links(origin, self.custom_vods.get(origin)) if origin else ()
                name = b.name
                if b.source == "Replay" and name == f"{b.player} · {b.map_name}":
                    name = f"{b.player} vs {opponent}" if opponent else b.player
                rows.append(
                    (
                        i,
                        prefix + name,
                        subtitle,
                        meta,
                        tag,
                        point.counts if point else card_info.army,
                        i == automatic,
                        links,
                        map_card,
                    )
                )
            self.browsing.append_rows(rows, tags, terms)
            choice = self.browsing.selected
            available = bool(builds or self.browsing.saved)
            # Selection alone must preserve the viewport, scroll position and row data.
            signature = (available, self.browsing.race, self.pack, rows)
            if signature == self.library_rows:
                selected = next((j for j, entry in enumerate(rows) if entry[0] == choice), -1)
                if self.list.currentRow() != selected:
                    self.list.setCurrentRow(selected)
                return
            self.guided_item = None
            self.list.build_art = self.browsing.art
            self.list.clear()
            for i, name, subtitle, meta, tag, army, armed, links, map_card in rows:
                item = self.list.add_opening(
                    self.browsing.art if isinstance(i, str) else self.pack,
                    name,
                    subtitle,
                    meta,
                    tag,
                    army,
                    key=i,
                    armed=armed,
                    links=links,
                    map_card=map_card,
                    replay_card=self.browsing.saved.get(i) if isinstance(i, str) else None,
                )
                if isinstance(i, str):
                    item.setToolTip(summary(self.browsing.saved[i]))
                else:
                    build = builds[i]
                    info = opening(build)
                    item.setData(OpeningCard.build_card, BuildCard.from_build(build, info))
                    item.setToolTip(build_summary(build, info, armed=armed))
                if i == choice:
                    self.list.setCurrentItem(item)
            self.total.setText(str(self.list.count()))
            self.clear.setVisible(available and not self.list.count())
            if not self.list.count() and available:
                item = QListWidgetItem("No matching openings")
                item.setFlags(Qt.NoItemFlags)
                self.list.addItem(item)
            self.library_rows = signature

    def select(self, current, previous):
        guided = current is self.guided_item
        self.guided_item = None
        if current and current.data(Qt.UserRole):
            if self.browsing.select(current.data(Qt.UserRole)):
                return
            try:
                self.service.choose(current.data(Qt.UserRole))
            except KeyError:
                self.populate()
                return
            if guided and self.guide.enabled and self.guide.tank_selected:
                self.show_tank_drop(self.list)

    @property
    def goal(self):
        return self.preview.markers.primary

    def refresh(self):
        s = self.service
        self.populate()
        self.guide.update_use()
        if self.play and self.play.timeline.pack is not self.pack:
            self.play.load_icons()
        if self.maps and self.maps.isVisible() and self.maps.revision != s.revision:
            self.maps.refresh()
        self.last_revision = s.revision
        self.last_status = None
        if self.browsing.render():
            self.detail.hide()
            self.empty.hide()
            return
        self.detail.setVisible(bool(s.selected))
        self.empty.setVisible(not s.selected)
        if not s.selected:
            return
        b = s.get(s.selected)
        self.edit.setVisible(b.plan is None)
        title, tag = presentation(b)
        self.title.setText(title)
        set_badge(self.tag, tag)
        self.title.setToolTip(title if title == b.name else f"{title}\n{b.name}")
        self.favorite.setText("★" if b.favorite else "☆")
        self.meta.setText(
            f"{b.matchup}    /    {len(b.visible)} actions    /    {stamp(b.cutoff)} cutoff    /    {b.source}"
            + (f"    /    {b.name}" if title != b.name else "")
            + practice_source(b)
        )
        self.meta.setToolTip(self.meta.text())
        previous = getattr(self, "preview_key", None)
        if previous != s.selected:
            GuideCue.clear(self)
        self.preview_key = s.selected
        position = self.preview.slider.value() / 1000 if previous == s.selected else b.visible[0].at
        signature = (
            s.selected,
            b.origin,
            b.player,
            b.matchup,
            b.cues,
            b.cutoff,
            b.track,
            s.settings.speed,
            self.pack,
        )
        if signature != getattr(self, "preview_signature", None):
            self.preview_signature = signature
            self.preview.load(
                b,
                self.pack,
                s.settings,
                position if position < b.cutoff else b.visible[0].at,
                at_target=previous != s.selected,
            )
        warning = self.issue or self.api_issue or self.pack.warning(b)
        self.warning.setText(warning)
        self.warning.setVisible(bool(warning))

    def hide_match_overlays(self):
        self.overlay.hide()
        self.macro.hide()
        self.match_overlay.pending = None
        if self.match_overlay.picker:
            self.match_overlay.picker.hide()
        self.next_bounds = self.next_search = 0
        self.game = self.target = None

    def tick(self):
        if self.closing:
            return
        if self.play and self.play.busy:
            self.play.tick()
            return
        if self.service.practice_active:
            # A different profile owns Play. Ignore the same game on port 6119
            # and hide even a previously visible strip or pending picker.
            if self.trial:
                self.trial.stop_test(restore=False)
            self.match_overlay.stop_test()
            self.hide_match_overlays()
            if self.timer.interval() != 100:
                self.timer.setInterval(100)
            return
        now = monotonic()
        trial = self.trial
        if trial and not trial.update_countdown(now):
            trial.stop_test(restore=False)
            trial = None
        s = self.service
        with s.lock:
            if self.last_revision != s.revision:
                self.refresh()
            state = s.snapshot()
            if self.maps and self.maps.isVisible() and self.maps.queued != s.next_game:
                self.maps.show_queue()
        if (
            self.match_overlay.testing
            and self.native
            and QApplication.applicationState() != Qt.ApplicationActive
            and self.match_overlay.game_area()
        ):
            self.match_overlay.stop_test()
        self.match_overlay.update_picker(state, now)
        if self.match_overlay.testing:
            if self.timer.interval() != 100:
                self.timer.setInterval(100)
            self.overlay.hide()
            self.macro.hide()
            self.next_bounds = 0
            return
        with s.lock:
            state = s.snapshot()
            i = state.get("opening", state["id"])
            # Before SC2 supplies a match, show the same Default as Game Plan.
            # The saved fallback ID can differ after a manual drag in Game Plan.
            current = i if state["manual"] or s.clock.match else s.automatic_default
            title = s.target(current).name if current else ""
            cycle = state["macro_cycle"]
            notify = False
            if self.macro_match is not s.clock.match:
                self.macro_match = s.clock.match
                self.last_macro = None
            if cycle is not None:
                token = (i, cycle, s.settings.macro_interval)
                age = state["game_time"] - s.target(i).cutoff - cycle * s.settings.macro_interval
                notify = token != self.last_macro and age < 1 and state["status"] == "In game"
                self.last_macro = token
                # Interpolate only the line. Confirmed samples control panel visibility.
                age += max(0, s.clock.elapsed(now) - state["game_time"])
            if (
                not trial
                and state["visible"]
                and cycle is None
                and self.current_plan != (s.revision, i)
            ):
                build = s.target(i)
                replay = isinstance(i, str)
                pack = self.pack
                if replay:
                    pack = PlayArt(pack, self.browsing.installed).coaching(build, build.race)
                self.overlay.load(build, pack, s.settings, practice=replay)
                self.overlay.setWindowOpacity(s.settings.opacity)
                self.current_plan = (s.revision, i)
                self.next_bounds = 0
        status = state["status"]
        moving = trial or (state["visible"] and status in ("Running", "In game"))
        # While Alt-Tabbed, only check for the game's return at the bounds cadence.
        interval = 16 if moving and (self.target or not self.next_bounds) else 100
        if self.timer.interval() != interval:
            self.timer.setTimerType(Qt.PreciseTimer if interval == 16 else Qt.CoarseTimer)
            self.timer.setInterval(interval)
        manual = state["manual"]
        seconds = int(state["elapsed"])
        if state["macro_active"]:
            seconds = int(state["game_time"])
        signature = (
            status,
            manual,
            seconds,
            state["hidden"],
            current,
            bool(trial),
            state["macro_active"],
        )
        if signature != self.last_status:
            self.last_status = signature
            if self.updates.available:
                self.update_notice()
            text = (
                ("Manual" if manual else "Auto")
                + "  ·  "
                + ("Waiting for match" if status == "Menu / loading" else status)
                + ("   ·   Hidden" if state["hidden"] else "")
                + ("   ·   Macro cycles" if state["macro_active"] else "")
            )
            other_build = bool(current and current != state["selected"])
            if other_build and (manual or status == "SC2 disconnected"):
                text += "   ·   " + title
            self.status.setToolTip(text)
            self.status.setText(text)
            self.elapsed.setText(stamp(seconds))
            self.elapsed.setVisible(bool(manual or seconds or state["visible"]))
            if self.tray:
                self.tray.setToolTip((text + "  " + stamp(seconds) + "\n" + title)[:120])
                self.tray_status.setText(text[:60])
            self.show_overlay.setVisible(state["hidden"])
            using = bool(
                s.automatic
                and s.presets.race == "Terran"
                and s.presets.entries(ALL_MAPS, DEFAULT)[:1] == [state["selected"]]
            )
            self.activate.setText("Using as default" if using else "Use this Build Order")
            self.activate.setToolTip(
                "View in Game Plan"
                if using
                else "Make this the default for all maps. Matchup presets take priority."
            )
            self.activate.setObjectName("using" if using else "primary")
            self.activate.style().unpolish(self.activate)
            self.activate.style().polish(self.activate)
            if manual:
                help_text = f"{s.settings.keys[0]}  Start / pause"
            elif status == "SC2 disconnected":
                help_text = AUTO_HELP[status]
            elif other_build:
                help_text = f"Active · {title}"
            elif not using:
                help_text = "Sets your default in Game Plan"
            else:
                help_text = AUTO_HELP.get(status, "Matchups take priority")
            self.help.setText(help_text)
            self.help.setToolTip(help_text)
        macro_preview = trial and trial.preview_macro
        if macro_preview or (not trial and cycle is not None and state["visible"]):
            self.overlay.hide()
            self.next_bounds = 0
            settings = trial.draft if trial else s.settings
            monitor = settings.macro_layout.screen
            desktop = macro_preview and trial.desktop_preview()
            if macro_preview:
                age = (now - trial.started) % settings.macro_duration
                notify = trial.preview_notify
                trial.preview_notify = False
            if desktop:
                area = bounds(None, monitor)
            else:
                if self.native and now >= self.next_search:
                    self.game = find_game()
                    self.next_search = now + 1
                area = bounds(self.game, monitor) if self.game or not self.native else None
            if macro_preview:
                trial.show_backdrop(area if desktop else None)
            if area:
                self.macro.display(
                    area, settings, trial.test_pack if trial else self.pack, now, notify, age
                )
                if desktop:
                    trial.backdrop.arrange(self.macro.geometry())
                    trial.above_strip()
            else:
                self.macro.hide()
            return
        self.macro.hide()
        if trial or state["visible"]:
            settings = trial.draft if trial else s.settings
            elapsed = (
                123 + max(0, now - trial.started) % trial.TEST_SECONDS
                if trial
                else state["elapsed"]
            )
            if now >= self.next_bounds or interval == 100:
                self.next_bounds = now + 0.10
                if self.native and (self.game or now >= self.next_search or not self.target):
                    self.game = find_game()
                    self.next_search = now + 1
                hwnd = self.game if self.native else None
                rect = (
                    bounds(hwnd, settings.screen)
                    if hwnd or not self.native or manual or trial
                    else None
                )
                if trial:
                    desktop = trial.desktop_preview()
                    if desktop:
                        rect = bounds(None, settings.screen)
                    elif not hwnd:
                        rect = None
                    trial.show_backdrop(rect if desktop else None)
                self.overlay_area = rect
                self.target = placement(rect, settings) if rect else None
                if self.target and self.target != self.overlay.geometry():
                    self.overlay.setGeometry(self.target)
            if self.target:
                if self.overlay.t != elapsed:
                    self.overlay.seek(elapsed)
                if not self.overlay.isVisible():
                    self.overlay.show()
                if (
                    not trial
                    and not manual
                    and status == "In game"
                    and self.native
                    and self.game
                    and self.overlay.isVisible()
                    and self.guide.enabled
                    and "match" not in self.guide.done
                ):
                    with s.lock:
                        if is_tank_drop(s.builds.get(i)):
                            self.guide.complete("match")
                if trial:
                    if trial.backdrop and trial.backdrop.isVisible():
                        trial.backdrop.arrange(self.target)
                    trial.above_strip()
                return
        if self.overlay.isVisible():
            self.overlay.hide()
        if not (trial or state["visible"]):
            self.next_bounds = 0
            self.next_search = 0

    def control(self, action):
        if self.play and self.play.busy:
            if action == "visibility":
                self.play.overlay.toggle()
            elif action == "companion":
                self.restore()
            elif action in {"toggle", "reset"}:
                self.play.shortcut(action)
            return
        if self.service.practice_active:
            if action == "companion":
                self.restore()
            return
        if action == "companion":
            self.match_overlay.shortcut()
            return
        s = self.service
        try:
            was_practicing = s.clock.manual and s.clock.status in ("Running", "Paused", "Complete")
            s.control(action)
            if action == "reset" and was_practicing:
                self.guide.complete("practice")
            self.tick()
        except KeyError:
            self.restore()

    def use_opening(self):
        key = self.service.selected
        old = self.service.presets.entries(ALL_MAPS, DEFAULT, race="Terran")[:1]
        try:
            self.service.use_default(key)
            if is_tank_drop(self.service.get(key)):
                self.guide.complete("default")
            self.guide.check_matchups()
        except KeyError:
            self.tick()
            return
        self.show_maps()
        self.tick()
        self.maps.reveal_default(key, animate=old != [key])

    def fav(self):
        s = self.service
        try:
            s.patch(s.selected, {"favorite": not s.get(s.selected).favorite})
        except KeyError:
            return

    def edit_video(self, build, *, origin=""):
        if not build:
            return
        origin = origin or recording_key(build)
        if not origin:
            return
        try:
            store = (
                self.discover.store
                if self.discover
                else ReplayStore(self.service.folder / "discover")
            )
            dialog = VideoEditor(self, store, build, origin, store.custom_vods().get(origin))
            accepted = dialog.exec()
            dialog.deleteLater()
            if accepted:
                self.custom_vods = store.custom_vods()
                self.populate()
                if self.discover:
                    self.discover.populate()
                return True
        except (OSError, sqlite3.Error, ValueError):
            QMessageBox.warning(
                self, "Video link", "Could not access saved video links in Discover."
            )

    def menu(self):
        s = self.service
        key = s.selected
        menu = QMenu(self)
        rename = menu.addAction("Rename…")
        origin = recording_key(s.get(key))
        video = None
        if origin:
            existing = origin in self.custom_vods or origin in DEFAULTS
            video = menu.addAction("Edit video link…" if existing else "Add video link…")
        delete = menu.addAction("Delete…")
        choice = menu.exec(self.options.mapToGlobal(self.options.rect().bottomLeft()))
        try:
            b = s.get(key)
            if video and choice == video:
                self.edit_video(b)
            elif choice == rename:
                text, ok = QInputDialog.getText(self, "Rename opening", "Name", text=b.name)
                if ok and text.strip():
                    s.patch(key, {"name": text.strip()[:140]})
            elif (
                choice == delete
                and QMessageBox.question(
                    self,
                    "Delete opening",
                    "Permanently remove this opening from your library?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                == QMessageBox.Yes
            ):
                s.delete(key)
        except KeyError:
            return
        except ValueError as exc:
            QMessageBox.warning(self, "Opening unchanged", str(exc))

    def set_text_size(self, percent):
        self.text_percent = percent
        self.setStyleSheet(desktop_style(percent))
        for page in (
            *getattr(self, "collections", {}).values(),
            getattr(self, "play", None),
            getattr(self, "maps", None),
        ):
            if page is not None:
                fit_ticket_page(page)
        if hasattr(self, "header"):
            self.fit_header()
        for view in self.findChildren(Preview):
            view.history_header()
        for items in self.findChildren(OpeningList):
            items.doItemsLayout()
        for page in getattr(self, "collections", {}).values():
            page.side.list.doItemsLayout()
        if getattr(self, "maps", None):
            self.maps.arrange()

    def update_plan_art(self):
        if self.closing:
            return
        if self.maps and self.maps.isVisible():
            self.maps.refresh()
        if self.match_overlay.picker:
            self.match_overlay.picker.signature = None
        if self.current_plan and isinstance(self.current_plan[1], str):
            self.current_plan = None

    def use_game_icons(self, path):
        if self.service.settings.icons != path:
            try:
                self.service.configure(self.service.settings.model_copy(update={"icons": path}))
            except (SQLAlchemyError, ValueError):
                self.issue = "Icons loaded for this session. Could not save the selection."
        self.pack = self.game_icons.pack(path)
        self.update_plan_art()
        self.last_revision = -1
        self.current_plan = None
        self.tick()
        if self.discover and self.discover.isVisible():
            self.discover.populate()
        for page in self.collections.values():
            page.update_art()

    def guide_shortcut(self, key):
        source = self.guide.shortcuts[key]
        target = {"find": self.discover_tab, "default": self.library_tab}.get(key, self.settings)
        if target.isChecked() or (key == "default" and self.guide.tank_selected):
            self.follow_shortcut(key, source)
            return
        cue = GuideCue(target, source, spotlight=False)
        self.nav.buttonClicked.connect(cue.cancel)
        cue.animation.finished.connect(lambda: self.follow_shortcut(key, target))
        cue.start()

    def follow_shortcut(self, key, source):
        if self.closing or not self.guide.panel.isVisible() or QApplication.activeModalWidget():
            return
        if key in ("find", "default") and self.guide.compact:
            self.guide.drawer_open = False
            self.guide.fit()
        if key == "find":
            self.show_discover(find_tank=True, source=source)
        elif key == "default":
            self.show_library()
            self.show_tank_drop(source)
        else:
            self.preferences(key)

    def show_tank_drop(self, source):
        self.browsing.practice()
        self.tick()
        if self.guide.tank_selected:
            target = self.preview.drill.exit if self.preview.drill else self.activate
            target.setFocus(Qt.ShortcutFocusReason)
            cue = GuideCue(target, source)
            self.list.currentItemChanged.connect(cue.cancel)
            cue.start()
            return
        tank = self.guide.tank_drop
        if not tank:
            return
        self.library.set_collapsed(False)
        self.reset_filter(tank.name)
        self.search.setFocus(Qt.ShortcutFocusReason)
        for index in range(self.list.count()):
            item = self.list.item(index)
            if is_tank_drop(self.service.builds.get(item.data(Qt.UserRole))):
                self.list.scrollToItem(item)
                self.guided_item = item
                GuideCue(self.list, source, item=item).start()
                return

    def preferences(self, customize=None):
        GuideCue.clear(self)
        dlg = Preferences(self)
        if customize:
            dlg.sections.setCurrentRow(0 if customize == "overlay" else 2)
            target = dlg.test if customize == "overlay" else dlg.test_loading
            target.setFocus(Qt.ShortcutFocusReason)
            QTimer.singleShot(0, dlg, lambda: GuideCue(target, dlg.sections).start())
        if self.keys:
            self.keys.clear()
        if not dlg.exec() and self.keys:
            try:
                self.keys.restore(self.service.settings)
            except ValueError as exc:
                self.issue = str(exc)
            self.last_revision = -1
        dlg.deleteLater()
        self.tick()
        if self.discover and self.discover.isVisible():
            self.discover.populate()

    def review(self, *, resume_ms=None):
        if not self.browsing.terran or self.browsing.reference:
            return
        key = self.service.selected
        try:
            if self.service.get(key).plan:
                return
            dlg = Review(self, [self.service.get(key)], key)
        except KeyError:
            return
        if resume_ms is not None:
            dlg.preview.slider.setValue(resume_ms)
        if dlg.exec():
            self.reset_filter()
        dlg.deleteLater()
        self.tick()

    def in_practice_history(self):
        page = self.collections.get(True)
        return bool(page and page.isVisible() and page.history)

    def import_build(self, path="", *, history=None):
        if history is None:
            history = self.in_practice_history()
        if not path:
            path = choose_replay(self, "Review practice game" if history else "Open replay")
        if path:
            self.show_tickets(history, replays=True, history=history).import_replay(path)

    def dragEnterEvent(self, e):
        urls = e.mimeData().urls()
        if urls and urls[0].isLocalFile() and urls[0].toLocalFile().lower().endswith(".sc2replay"):
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if not urls or not urls[0].isLocalFile():
            return
        path = urls[0].toLocalFile()
        if not path.lower().endswith(".sc2replay"):
            return
        e.acceptProposedAction()
        history = self.in_practice_history()
        QTimer.singleShot(0, lambda: self.import_build(path, history=history))
