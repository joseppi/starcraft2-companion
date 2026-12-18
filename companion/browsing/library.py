"""Shared race selection and the Library's saved replay references."""

import sqlite3
from threading import Thread

from PySide6.QtCore import QObject, QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QInputDialog, QMenu, QMessageBox, QWidget

from ..geometry import desktop_settings
from ..map_depot import MapCard
from ..model import MATCHES, stamp
from ..opponents.tracker import FPS
from ..planning.catalog import TAGS
from ..sidebar import OpeningTitle
from ..vods import card_links, recording_key
from ..widgets import box, button, card, label, row, set_badge
from .benchmarks import benchmark, short_title
from .engagements.presentation import STYLES
from .icons import COLORS, BrowseArt
from .installed_icons import installation, read_icons
from .openings import EVENT_BY_ORIGIN, RACES, reviewed_side, tournament
from .preview import ReplayPreview
from .store import BrowseStore

ERRORS = (OSError, sqlite3.Error, ValueError)


def matchups(race):
    return [f"{race[0]}v{enemy}" for enemy in "ZPT"]


def reviewed_event(origin):
    return tournament(EVENT_BY_ORIGIN[origin]) if origin in EVENT_BY_ORIGIN else ""


def practice_source(build):
    if build.track and build.creator:
        return f"    /    {build.creator}    /    {build.player} vs {build.track.opponent}    /    {build.map_name}"
    if event := reviewed_event(recording_key(build)):
        return f"    /    {event}    /    {build.map_name.split(' · ')[0]}"
    return ""


def race_picker(browser):
    bar = QWidget()
    bar.setAccessibleName("Browsing race")
    group = QButtonGroup(bar)
    layout = box(bar, gap=4, h=True)
    for race in RACES:
        color, bg = COLORS[race]
        pick = button(
            race,
            lambda r=race: browser.switch(r),
            tip=f"Browse {race} openings in Discovery and Library",
        )
        pick.setCheckable(True)
        pick.setStyleSheet(f"""
            QPushButton {{padding:5px 3px;color:#a8bed6;background:#131f2e;border-color:#26394d;}}
            QPushButton:hover, QPushButton:focus {{border-color:{color};color:{color};}}
            QPushButton:checked {{color:{color};background:{bg};border-color:{color};}}
        """)
        group.addButton(pick)
        layout.addWidget(pick, 1)
        pick.setChecked(race == browser.race)
        browser.changed.connect(lambda value, b=pick, r=race: b.setChecked(value == r))
    return bar


def metadata(item):
    duration = f"   ·   Game {stamp(item.frames / FPS)}" if item.frames else ""
    return (
        f"{item.matchup}   ·   {item.player} vs {item.opponent}   ·   {item.map_name}",
        f"{item.creator}   ·   {item.played}   ·   {item.version}{duration}",
    )


def subtitle(item, *, patch=False):
    context = item.version if patch else item.map_name
    if f"vs {item.opponent}" in item.name:
        return context
    player = "" if item.player in item.name else item.player + " "
    return f"{player}vs {item.opponent} · {context}"


def badge(widget, item):
    set_badge(widget, item.badge, styles=STYLES)
    if item.frames is None and item.tag:
        tip = (
            "Reviewed strategy"
            if item.reviewed
            else "Estimated from this player's opening production"
        )
        widget.setToolTip(tip)


def summary(item):
    first, second = metadata(item)
    if item.engagement:
        return "\n".join((short_title(item), first, second, benchmark(item).hint))
    strategy = item.badge or "Unclassified"
    if item.frames is None and item.tag and not item.reviewed:
        strategy += " (estimated)"
    lines = [item.name, first, second, strategy]
    point = benchmark(item)
    lines.extend((point.details, point.hint))
    return "\n".join(lines)


class SavedPanel(QWidget):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser
        layout = box(self, gap=9)
        self.title = OpeningTitle("title", wrap=True)
        self.tag = label()
        self.favorite = button("☆", self.toggle_favorite, tip="Toggle favorite")
        self.options = button("•••", self.menu, tip="More opening options")
        top = row(self.tag, self.title, self.favorite, self.options)
        top.setStretch(1, 1)
        layout.addLayout(top)
        self.match = OpeningTitle("good")
        self.tournament = OpeningTitle("hint")
        layout.addWidget(self.match)
        layout.addWidget(self.tournament)
        panel, inside = card(12, 5)
        self.preview = ReplayPreview(browser.folder, "library")
        self.preview.track.valueChanged.connect(browser.prioritize_ui)
        inside.addWidget(self.preview, 1)
        layout.addWidget(panel, 1)
        self.note = label("", "warn", True)
        layout.addWidget(self.note)

    def load(self, recording, art):
        item = recording.card
        badge(self.tag, item)
        self.title.setText(short_title(item) if item.engagement else item.name)
        self.favorite.setText("★" if item.favorite else "☆")
        first, second = metadata(item)
        self.match.setText(first)
        self.tournament.setText(second + "   ·   Replay reference")
        for widget in self.title, self.match, self.tournament:
            widget.setToolTip(widget.text())
        self.preview.load(recording, art)
        self.note.hide()

    def toggle_favorite(self):
        item = self.preview.recording.card
        self.browser.edit(item.id, favorite=not item.favorite)

    def menu(self):
        item = self.preview.recording.card
        menu = QMenu(self)
        rename = menu.addAction("Rename…")
        remove = menu.addAction("Remove from Library…")
        choice = menu.exec(self.options.mapToGlobal(self.options.rect().bottomLeft()))
        menu.deleteLater()
        if choice == rename:
            name, ok = QInputDialog.getText(self, "Rename opening", "Name", text=item.name)
            if ok and name.strip():
                self.browser.edit(item.id, name=name)
        elif (
            choice == remove
            and QMessageBox.question(
                self,
                "Remove opening",
                "Remove this saved reference from your library?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self.browser.edit(item.id, remove=True)


class Browser(QObject):
    changed = Signal(str)
    images_ready = Signal(object)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.folder = window.service.folder
        self.settings = desktop_settings(self.folder)
        race = self.settings.value("browse/race", "Terran", type=str)
        self.race = race if race in RACES else "Terran"
        self._store = None
        self._art = None
        self.installed = None
        self.images_ready.connect(self.update_icons)
        self.panel = None
        self.saved = {}
        self.reference = ""
        self.error = ""
        window.sidebar.layout().insertWidget(1, race_picker(self))
        self.empty = QWidget()
        blank = box(self.empty)
        blank.addStretch()
        self.message = label("", "head", True)
        self.message.setAlignment(Qt.AlignCenter)
        blank.addWidget(self.message)
        blank.addWidget(
            button("Discover openings", window.show_discover, "primary"), 0, Qt.AlignCenter
        )
        blank.addStretch()
        window.library.widget(1).layout().addWidget(self.empty)
        self.empty.hide()
        self.restore()

    @property
    def store(self):
        if self._store is None:
            self._store = BrowseStore(self.folder)
        return self._store

    @property
    def art(self):
        if not self._art or self._art.base is not self.window.pack or self._art.race != self.race:
            # Respect a user who has selected the built-in pack. Custom PNGs
            # take precedence over any available installed-game files.
            pack = self.window.pack
            if self.window.native and pack.folder and self.installed is None:
                self.load_icons()
            self._art = BrowseArt(pack, self.race, self.installed if pack.folder else None)
        return self._art

    def load_icons(self):
        self.installed = {}

        def run():
            try:
                images = read_icons(installation(), lambda: self.window.closing)
            except OSError:
                return
            if images and not self.window.closing:
                self.images_ready.emit(images)

        Thread(target=run, daemon=True, name="browse-icons").start()

    def update_icons(self, images):
        self.installed = images
        w = self.window
        if w.closing or not w.pack.folder:
            return
        self._art = None
        if self.saved:
            w.library_rows = None
            w.refresh()
        if w.discover and w.discover.browse.active:
            w.discover.populate()

    @property
    def terran(self):
        return self.race == "Terran"

    @property
    def selected(self):
        return self.reference or (self.window.service.selected if self.terran else None)

    @property
    def prefix(self):
        return f"browse/library/{self.race}/"

    def remember(self, tags):
        w = self.window
        for key, value in (
            ("query", w.search.text()),
            ("match", w.filter.currentText()),
            ("favorites", w.star.isChecked()),
            ("tags", ",".join(sorted(tags))),
            ("selected", self.reference),
        ):
            self.settings.setValue(self.prefix + key, value)

    def restore(self):
        w = self.window
        key = self.prefix
        prefs = self.settings
        with QSignalBlocker(w.search), QSignalBlocker(w.filter):
            w.filter.clear()
            w.filter.addItems(["All matchups", *(MATCHES if self.terran else matchups(self.race))])
            w.filter.setCurrentText(prefs.value(key + "match", "", type=str))
            w.search.setText(prefs.value(key + "query", "", type=str))
        w.search.setPlaceholderText("Opening, player, map or tournament")
        w.star.setChecked(prefs.value(key + "favorites", False, type=bool))
        tags = prefs.value(key + "tags", "", type=str).split(",")
        for tag, chip in w.tag_filters.items():
            chip.setChecked(tag in tags)
            text = TAGS[tag][2] if self.terran or tag != "Eco" else "Prioritizes a fast third base."
            chip.setToolTip(text + " Select multiple tags to match any.")
        w.import_button.setVisible(self.terran and w.library_tab.isChecked())
        self.reload(prefs.value(key + "selected", "", type=str))

    def reload(self, selection):
        self.saved = {}
        self.error = ""
        if self._store or (self.folder / "discover/races.sqlite").is_file():
            try:
                self.saved = {item.id: item for item in self.store.library(self.race)}
            except ERRORS:
                self.error = "Could not read the saved replay references."
        self.reference = selection if selection in self.saved else ""
        if not self.reference and (not self.terran or not self.window.service.selected):
            self.reference = next(iter(self.saved), "")

    def prioritize_ui(self):
        if self.window.discover:
            self.window.discover.browse.prioritize_ui()

    def switch(self, race):
        if race == self.race or race not in RACES:
            return
        self.prioritize_ui()
        self.race = race
        self.settings.setValue("browse/race", race)
        self.restore()
        self.window.refresh()
        self.changed.emit(race)

    def practice(self):
        self.switch("Terran")
        if self.reference:
            self.reference = ""
            self.window.refresh()

    def append_rows(self, rows, tags, terms):
        """Practice keys remain integers. A reference key never reaches Service.choose()."""
        self.remember(tags)
        w = self.window
        for item in self.saved.values():
            if w.star.isChecked() and not item.favorite:
                continue
            if w.filter.currentIndex() and item.matchup != w.filter.currentText():
                continue
            if tags and item.badge not in tags:
                continue
            if terms:
                search = item.search
                if not all(term in search for term in terms):
                    continue
            point = benchmark(item)
            rows.append(
                (
                    item.id,
                    ("★  " if item.favorite else "") + item.name,
                    subtitle(item),
                    point.footer(item.matchup),
                    item.badge,
                    point.counts,
                    False,
                    card_links(item.origin, w.custom_vods.get(item.origin)),
                    MapCard("", "", item.creator, summary(item)),
                )
            )
        if self.saved:
            rows.sort(key=lambda r: (not r[1].startswith("★  "), r[1].casefold()))

    def select(self, key):
        self.prioritize_ui()
        if isinstance(key, str):
            if key in self.saved:
                self.reference = key
                self.window.refresh()
            return True
        if self.reference and self.terran:
            self.reference = ""
            self.settings.setValue(self.prefix + "selected", "")
        return not self.terran

    def render(self):
        if self.panel and not self.reference:
            self.panel.hide()
        self.empty.hide()
        if self.terran and not self.reference:
            return False
        if self.reference:
            try:
                if not self.panel:
                    self.panel = SavedPanel(self)
                    self.window.library.widget(1).layout().addWidget(self.panel)
                previous = self.panel.preview.recording
                if (
                    previous is None
                    or previous.card != self.saved[self.reference]
                    or self.panel.preview.art is not self.art
                ):
                    self.panel.load(self.store.load(self.reference, saved=True), self.art)
                self.panel.show()
                return True
            except ERRORS:
                self.panel.hide()
                self.error = "Could not load this saved replay reference."
        self.message.setText(self.error or f"No saved {self.race} openings yet.")
        self.empty.show()
        return True

    def existing(self, item):
        if item.id in self.saved:
            return item.id
        if item.race == "Terran":
            service = self.window.service
            exact = sheet = None
            with service.lock:
                for key, build in service.builds.items():
                    if build.origin == item.origin:
                        same = (
                            build.track.pid == item.pid if build.track else build.team == item.team
                        )
                        if same and (not exact or key == service.selected):
                            exact = key
                    elif (
                        item.reviewed
                        and (not sheet or key == service.selected)
                        and reviewed_side(build) == (item.origin, item.pid)
                    ):
                        sheet = key
            return exact or sheet
        return None

    def save(self, item):
        if item.race != self.race:
            raise ValueError("Choose an opening from this race.")
        self.prioritize_ui()
        existing = self.existing(item)
        if isinstance(existing, int) and existing == self.window.service.selected:
            self.reference = ""
        else:
            self.store.save(item.id)
            self.window.service.refresh_plan_library()
            self.reload(item.id)
        self.window.show_library()
        self.window.refresh()
        # Preserve searches that already include the requested opening.
        if self.window.list.currentRow() < 0:
            self.window.reset_filter()

    def edit(self, key, *, remove=False, **changes):
        if key not in self.saved:
            return
        self.prioritize_ui()
        try:
            if remove:
                self.store.remove(key)
            else:
                self.store.edit(key, **changes)
            self.window.service.refresh_plan_library()
            self.reload(key)
            self.window.refresh()
        except ERRORS:
            self.panel.note.setText("Could not update this saved reference.")
            self.panel.note.show()
