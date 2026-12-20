"""Bind verified local replay sides to Discover's existing filters, cards and pager."""

from contextlib import ExitStack
from threading import Event, Thread
from time import monotonic

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal

from .. import discovery
from ..map_depot import MapCard
from ..model import stamp
from ..opponents.tracker import FPS
from ..planning.catalog import TAGS
from ..replay_store import SORTS as PRACTICE_SORTS
from ..vods import DEFAULTS, card_links
from ..widgets import Toggle, button, row
from .benchmarks import benchmark, short_title
from .engagements.presentation import PRACTICE_FILTERS
from .index import folders, project_root, scan
from .library import ERRORS, badge, matchups, metadata, race_picker, subtitle, summary
from .openings import LOCAL, LOCAL_EVENTS, tournament
from .preview import ReplayPreview
from .store import SORTS, Page

UNAVAILABLE = "Cannot read the local replay index. Check the data folder and try Rescan."


class RaceDiscovery(QObject):
    progress = Signal(int)
    finished = Signal(object, str)

    def __init__(self, page, sidebar, panel, heading, order):
        super().__init__(page)
        self.page = page
        self.browser = page.host.browsing
        self.prefs = self.browser.settings
        self.home = page.service.folder
        self.store = None
        self.project = project_root() if page.host.native else None
        self.cancel = None
        self.pending = False
        self.report = None
        self.note = ""
        self.last_update = 0
        self.idle_after = 0
        self.suspended = Event()
        self.suspend(page.host.play_tab.isChecked())
        page.host.play_tab.toggled.connect(self.suspend)
        self.open_store()
        self.preview = ReplayPreview(self.home, "discover")
        self.preview.track.valueChanged.connect(self.prioritize_ui)
        page.host.library_tab.pressed.connect(self.prioritize_ui)
        page.host.discover_tab.pressed.connect(self.prioritize_ui)
        page.host.search.textEdited.connect(self.prioritize_ui)
        panel.addWidget(self.preview, 1)
        self.caption = heading.itemAt(0).widget()
        sidebar.insertWidget(1, race_picker(self.browser))
        self.defenses = Toggle("Include defenses")
        self.defenses.toggled.connect(page.filter_changed)
        sidebar.insertWidget(sidebar.indexOf(page.list), self.defenses)
        self.scope = button("Practice catalog", self.toggle, "flat")
        self.rescan = button("Rescan", self.index, "flat", "Check local replay files again")
        self.video = button("VOD", tip=page.with_vod.toolTip())
        self.video.setCheckable(True)
        self.video.setAccessibleName("Only games with a VOD")
        self.video.toggled.connect(page.with_vod.setChecked)
        self.video.setStyleSheet("padding:6px;")
        order.addWidget(self.video)
        for control in self.scope, self.rescan:
            control.setStyleSheet("padding:3px 4px;")
        sidebar.addLayout(
            row(self.scope, self.rescan, button("Clear filters", page.reset, "flat"), gap=2)
        )
        self.browser.changed.connect(self.change_race)
        self.progress.connect(self.update_progress)
        self.finished.connect(self.indexed)
        self.configure(self.preferred())

    def open_store(self):
        try:
            self.store = self.browser.store
        except ERRORS:
            self.note = UNAVAILABLE

    @property
    def prefix(self):
        scope = self.browser.race if self.active else "practice"
        return f"browse/discover/{scope}/"

    def preferred(self):
        if not self.browser.terran:
            return True
        if self.prefs.contains("browse/terranLocal"):
            return self.prefs.value("browse/terranLocal", True, type=bool)
        try:
            indexed = self.store and self.store.counts()
        except ERRORS:
            self.note = UNAVAILABLE
            indexed = False
        return bool(indexed) or any(path.is_dir() for path in folders(self.home, self.project))

    def configure(self, local):
        p = self.page
        self.active = local
        self.scope.setVisible(self.browser.terran)
        self.scope.setText("Practice catalog" if local else "Local replays")
        self.scope.setToolTip(
            "Open the separate Terran practice catalog and reviewed tutorial"
            if local
            else "Browse local games verified for both participants"
        )
        self.rescan.setVisible(local)
        self.video.setVisible(local)
        self.defenses.setVisible(local)
        p.with_vod.setVisible(not local)
        self.caption.setText("LOCAL REPLAYS" if local else "PRACTICE CATALOG")
        p.clean.setVisible(not local)
        p.compatible.setVisible(not local)
        p.fetch.setVisible(not local and p.cancel is not None)
        p.event_picker.setEnabled(local or p.cancel is None)
        p.status.setText(self.note if local else "")
        p.preview.setVisible(not local)
        p.edit_video.setVisible(not local)
        self.preview.setVisible(local)
        p.search.setPlaceholderText(
            "Player, map, tournament or unit" if local else "Player, unit, map or patch"
        )
        for field in p.source, p.summary, p.evidence:
            field.setTextFormat(Qt.TextFormat.PlainText)
        p.add.setToolTip("Save a replay reference for study in Library" if local else "")
        p.current_id = p.current = p.guided_id = None
        key = self.prefix
        prefs = self.prefs
        self.wanted = prefs.value(key + "selected", "", type=str)
        self.reposition = True
        with ExitStack() as stack:
            for control in (
                p.search,
                p.matchup,
                p.strategy,
                self.defenses,
                p.sort,
                p.event_picker,
                p.with_vod,
                p.clean,
                p.compatible,
            ):
                stack.enter_context(QSignalBlocker(control))
            p.matchup.clear()
            p.matchup.addItems(["Any matchup", *matchups(self.browser.race)])
            p.matchup.setCurrentText(prefs.value(key + "match", "", type=str))
            p.strategy.clear()
            p.strategy.addItems(["Any strategy", *(PRACTICE_FILTERS if local else TAGS)])
            self.defenses.setChecked(local and prefs.value(key + "defenses", False, type=bool))
            p.strategy.setCurrentText(prefs.value(key + "tag", "", type=str))
            p.search.setText(prefs.value(key + "query", "", type=str))
            p.with_vod.setChecked(prefs.value(key + "vod", False, type=bool))
            p.clean.setChecked(prefs.value(key + "clean", True, type=bool))
            p.compatible.setChecked(prefs.value(key + "compatible", True, type=bool))
            saved_sort = "Date" if local else prefs.value("discover/sort", "Date", type=str)
            saved_order = local or prefs.value("discover/descending", True, type=bool)
            p.sort.clear()
            p.sort.addItems(list(SORTS if local else PRACTICE_SORTS))
            p.sort.setCurrentText(prefs.value(key + "sort", saved_sort, type=str))
            p.descending = prefs.value(key + "descending", saved_order, type=bool)
            p.show_direction()
            if local:
                self.events()
            else:
                p.update_catalogs()
            value = prefs.value(key + "event", "", type=str)
            p.event_picker.setCurrentIndex(max(0, p.event_picker.findData(value)))
        try:
            self.offset = max(0, int(prefs.value(key + "offset", 0)))
        except (ValueError, TypeError):
            self.offset = 0

    def remember(self, key):
        p = self.page
        if key is not None:
            self.wanted = str(key)
        for name, value in (
            ("query", p.search.text()),
            ("match", p.matchup.currentText()),
            ("tag", p.strategy.currentText()),
            ("defenses", self.defenses.isChecked()),
            ("event", p.event_picker.currentData() or ""),
            ("vod", p.with_vod.isChecked()),
            ("clean", p.clean.isChecked()),
            ("compatible", p.compatible.isChecked()),
            ("sort", p.sort.currentText()),
            ("descending", p.descending),
            ("selected", self.wanted),
            ("offset", p.offset),
        ):
            self.prefs.setValue(self.prefix + name, value)

    def toggle(self):
        self.prefs.setValue("browse/terranLocal", not self.active)
        self.change_race()

    def change_race(self, *args):
        self.configure(self.preferred())
        self.page.change_event()
        if self.active and not self.cancel and not self.report:
            self.index()

    def practice(self):
        self.browser.practice()
        if self.active:
            self.configure(False)

    def events(self):
        picker = self.page.event_picker
        selected = picker.currentData()
        try:
            found = self.store.events(self.browser.race) if self.store else {}
        except ERRORS:
            self.message(UNAVAILABLE)
            found = {}
        with QSignalBlocker(picker):
            picker.clear()
            picker.addItem("All local replays")
            for key in (*discovery.EVENTS, *LOCAL_EVENTS):
                if key in found:
                    picker.addItem("Other local replays" if key == LOCAL else tournament(key), key)
            if selected:
                picker.setCurrentIndex(max(0, picker.findData(selected)))

    def suspend(self, selected):
        # A first scan can be CPU intensive. Pause it for the entire practice
        # session without opening or interacting with Play.
        if selected:
            self.suspended.set()
        else:
            self.suspended.clear()

    def prioritize_ui(self):
        # sc2reader is CPU-bound Python. Yield while the user is typing or seeking.
        if self.cancel:
            self.idle_after = monotonic() + 0.12

    def index(self):
        if self.cancel:
            self.cancel.set()
            return
        if not self.active:
            self.report = None
            return
        if not self.store:
            self.open_store()
        if not self.store:
            self.message(UNAVAILABLE)
            return
        self.cancel = cancel = Event()
        self.rescan.setText("Stop")
        self.rescan.setToolTip("Pause the local scan. Completed games are kept.")
        self.message("Checking local replays…")
        store, home, project = self.store, self.home, self.project

        def cancelled():
            while (delay := 0.25 if self.suspended.is_set() else self.idle_after - monotonic()) > 0:
                if cancel.wait(delay):
                    return True
            return cancel.is_set()

        def run():
            result = None
            error = ""
            try:
                result = scan(
                    store,
                    home,
                    project=project,
                    progress=self.progress.emit,
                    cancelled=cancelled,
                )
            except ERRORS:
                error = "Could not read the replay cache. Try Rescan."
            if not self.page.host.closing:
                self.finished.emit(result, error)

        Thread(target=run, daemon=True, name="discover-replays").start()

    def downloaded(self):
        if self.cancel:
            self.pending = True
        else:
            self.index()

    def practice_status(self, message):
        if not self.active:
            self.page.status.setText(message)

    def message(self, text):
        self.note = text
        if self.active:
            self.page.status.setText(text)
            self.page.status.setVisible(bool(text))

    def stop(self):
        if self.cancel:
            self.cancel.set()

    def update_progress(self, added):
        if self.page.host.closing:
            return
        self.message(f"Indexing local games… {added} openings added")
        p = self.page
        if self.active and (not p.rows or monotonic() - self.last_update >= 5):
            self.last_update = monotonic()
            self.events()
            if p.rows and not p.isVisible():
                return
            if p.next_page.isEnabled() and p.pager.isVisible():
                # Don't move a full page under the pointer as newer games arrive.
                linked = DEFAULTS.keys() | p.custom_vods.keys() if p.with_vod.isChecked() else None
                page = self.search(linked, counts_only=True)
                p.total.setText(f"{page.matches} / {page.total}")
            else:
                # Fill a partial page and unlock Next as soon as more matches exist.
                self.reposition = True
                p.populate()

    def indexed(self, report, error):
        self.cancel = None
        if self.page.host.closing:
            return
        self.report = report
        self.rescan.setText("Rescan")
        self.rescan.setToolTip("Recheck local files. Unchanged games are cached.")
        if report and report.cancelled:
            error = "Scan paused. Rescan to continue."
        elif report and report.skipped:
            details = "\n".join(f"{n}  {reason}" for reason, n in report.skipped.items())
            self.rescan.setToolTip(self.rescan.toolTip() + "\nExcluded on this scan\n" + details)
        self.message(error)
        if self.active and (not self.page.rows or not report or report.cached != report.files):
            self.events()
            self.reposition = True
            self.page.populate()
        elif not self.active and report and report.added:
            self.page.populate()
        if self.pending:
            self.pending = False
            if not (report and report.cancelled):
                self.index()

    def search(self, linked, *, counts_only=False):
        p = self.page
        # Clear filters blocks the practice checkbox's signals.
        with QSignalBlocker(self.video):
            self.video.setChecked(linked is not None)
        focus = self.wanted if self.reposition else None
        self.reposition = False
        try:
            page = (
                self.store.page(
                    self.browser.race,
                    p.event_picker.currentData(),
                    p.search.text(),
                    p.matchup.currentText() if p.matchup.currentIndex() else "",
                    p.strategy.currentText() if p.strategy.currentIndex() else "",
                    p.offset,
                    sort=p.sort.currentText(),
                    descending=p.descending,
                    vod_origins=linked,
                    focus=focus,
                    counts_only=counts_only,
                    include_defenses=self.defenses.isChecked(),
                )
                if self.store
                else Page([], 0, 0)
            )
        except ERRORS:
            self.message(UNAVAILABLE)
            page = Page([], 0, 0)
        p.offset = page.offset
        return page

    def add_card(self, item):
        p = self.page
        tip = summary(item)
        point = benchmark(item)
        links = card_links(item.origin, p.custom_vods.get(item.origin))
        p.list.add_opening(
            self.browser.art,
            item.name,
            subtitle(item, patch=p.sort.currentText() == "Patch"),
            point.footer(item.matchup),
            item.badge,
            point.counts,
            key=item.id,
            links=links,
            # OpeningList's text-only hover avoids a map depot request.
            map_card=MapCard("", "", item.creator, tip),
            note=tip,
            replay_card=item,
        )

    def empty_message(self, total):
        if self.note == UNAVAILABLE:
            return self.note
        if total:
            return "No matching openings. Try another filter."
        if self.cancel:
            return "Checking the starting workers for both players…"
        return (
            f"No verified {self.browser.race} openings yet.\n\n"
            "Rescan after adding local replays to the replays folder in your data directory. "
            "Both players need 12 starting workers."
        )

    def select(self, index):
        self.prioritize_ui()
        p = self.page
        item = p.rows[index] if index >= 0 else None
        p.detail.setVisible(item is not None)
        p.blank.setVisible(item is None)
        p.current_id = p.current = None
        if not item:
            return
        try:
            recording = self.store.load(item.id)
        except ERRORS:
            p.detail.hide()
            p.blank.setText("Could not read this recording. Rescan the local files.")
            p.blank.show()
            return
        p.current = item
        p.current_id = item.id
        p.title.setText(short_title(item) if item.engagement else item.name)
        badge(p.tag, item)
        first, second = metadata(item)
        p.source.setText(second)
        p.summary.setText(first)
        tag = (
            "Recorded order"
            if item.engagement
            else "Strategy unclear"
            if item.frames is not None
            else "Reviewed strategy"
            if item.reviewed
            else "Estimated strategy"
            if item.tag
            else "Unclassified"
        )
        p.evidence.setText(
            f"{tag}   ·   12 starting workers each   ·   Recorded through {stamp(item.end / FPS)}"
        )
        for widget in p.title, p.source, p.summary, p.evidence:
            widget.setToolTip(widget.text())
        p.warning.hide()
        p.add.setText("Open in Library" if self.browser.existing(item) else "Add to Library")
        self.preview.load(recording, self.browser.art)

    def save(self):
        try:
            self.browser.save(self.page.current)
        except ERRORS:
            self.page.warning.setText(
                "Could not save this replay reference. Check the local data folder."
            )
            self.page.warning.show()
