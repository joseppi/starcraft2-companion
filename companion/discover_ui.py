"""Browse competitive openings independently of the active practice session."""

import sqlite3
from contextlib import ExitStack
from math import ceil
from threading import Event, Thread
from zipfile import BadZipFile

import httpx
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QLineEdit,
    QSizePolicy,
    QWidget,
)

from . import discovery
from .browsing.discover import RaceDiscovery
from .browsing.openings import REVIEW
from .dialogs import Review
from .getting_started import TANK_NAME, GuideCue, is_tank_drop
from .map_depot import MapCard
from .model import DensityError, layout, precise
from .planning.catalog import TAGS, opening
from .planning.readiness import ESTIMATED, Benchmark, build_benchmark
from .planning.readiness import REVIEWED as REVIEWED_POINTS
from .planning.spec import LOOPS
from .replay_store import PAGE_SIZE, REVIEWED, REVIEWED_NAME, SORTS, ReplayStore, patch_warning
from .sidebar import OpeningList, OpeningTitle, SidebarSplit
from .vods import DEFAULTS, card_links
from .widgets import Preview, box, button, card, combo, label, row, set_badge


class Cancelled(Exception):
    pass


def short_label(style):
    field = label("", style)
    field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return field


class Discover(QWidget):
    progress = Signal(str)
    finished = Signal(str, object, str)

    def __init__(self, host):
        super().__init__()
        self.host = host
        self.service = host.service
        self.folder = self.service.folder / "discover"
        self.store = ReplayStore(self.folder)
        self.offset = 0
        self.current_id = None
        self.current = None
        self.guided_id = None
        self.cancel = None
        self.sidebar = QWidget()
        self.sidebar.setMinimumWidth(268)
        left = box(self.sidebar, gap=9)
        self.total = label("", "hint")
        heading = row(label("TOURNAMENTS", "small"), None, self.total)
        left.addLayout(heading)
        self.event_picker = combo(["All openings"])
        self.event_picker.setAccessibleName("Tournament")
        self.event_picker.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.event_picker.view().setMinimumWidth(310)
        self.fetch = button("Get replays", self.download)
        self.fetch.setToolTip(
            "Download the selected event or rebuild its index from verified local files."
        )
        left.addWidget(self.event_picker)
        left.addWidget(self.fetch)
        self.status = label("", "hint", True)
        left.addWidget(self.status)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Player, unit, map or patch")
        self.search.setClearButtonEnabled(True)
        self.matchup = combo(["Any matchup", "TvZ", "TvP", "TvT"])
        self.strategy = combo(["Any strategy", *TAGS])
        left.addWidget(self.search)
        left.addLayout(row(self.matchup, self.strategy, gap=5))
        self.clean = QCheckBox("Hide early SCV and home losses")
        self.clean.setToolTip(
            "Hide openings with an SCV lost anywhere or a loss near the starting base to the opponent through 5:00 or the unit milestone, whichever is later. Scouting and pressure can still change a build."
        )
        self.clean.setChecked(True)
        left.addWidget(self.clean)
        self.compatible = QCheckBox("Hide patch conflicts · 5.0.17")
        self.compatible.setToolTip(
            "Hide different starting economies and known opening cost, supply or tech changes. "
            "Research and combat timings can still differ."
        )
        self.compatible.setChecked(True)
        self.with_vod = QCheckBox("VOD")
        self.with_vod.setAccessibleName("Only games with a VOD")
        self.with_vod.setToolTip("Show only games with a timed YouTube, Twitch or Bilibili video.")
        left.addLayout(row(self.compatible, None, self.with_vod, gap=3))
        self.sort = combo(list(SORTS))
        self.sort.setAccessibleName("Sort openings by")
        self.direction = button("", self.reverse_sort)
        self.direction.setFixedWidth(43)
        order = row(label("Sort by", "hint"), self.sort, self.direction, gap=6)
        order.setStretch(1, 1)
        left.addLayout(order)
        self.list = OpeningList(self.service.folder)
        self.list.setAccessibleName("Competitive openings")
        left.addWidget(self.list, 1)
        self.pager = QWidget()
        self.previous = button("Previous", lambda: self.turn_page(-1), "flat")
        self.next_page = button("Next", lambda: self.turn_page(1), "flat")
        self.position = label("", "hint")
        self.pager.setLayout(row(self.previous, None, self.position, None, self.next_page, gap=3))
        left.addWidget(self.pager)
        self.detail = QWidget()
        right = box(self.detail, gap=9)
        self.title = OpeningTitle("head", wrap=True)
        self.tag = label()
        self.add = button("Add to Library", self.save, "primary")
        head = row(self.tag, self.title, self.add, gap=7)
        head.setStretch(1, 1)
        right.addLayout(head)
        self.source = short_label("hint")
        self.summary = short_label("good")
        self.evidence = short_label("hint")
        self.edit_video = button("•••", lambda: self.host.edit_video(self.current), "flat")
        self.edit_video.setStyleSheet("padding: 2px 6px; font-size: 13px;")
        source_row = row(self.source, self.edit_video, gap=3)
        source_row.setStretch(0, 1)
        right.addLayout(source_row)
        right.addWidget(self.summary)
        right.addWidget(self.evidence)
        self.warning = label("", "warn", True)
        right.addWidget(self.warning)
        panel, inside = card(10, 5)
        self.preview = Preview(overview=host.pack, folder=self.service.folder, view="discover")
        inside.addWidget(self.preview, 1)
        right.addWidget(panel, 1)
        self.blank = label("", "head", True)
        self.blank.setAlignment(Qt.AlignCenter)
        self.splitter = SidebarSplit(
            self.service.folder, "discover", self.sidebar, self.detail, self.blank, heading
        )
        prefs = self.splitter.settings
        self.sort.setCurrentText(prefs.value("discover/sort", "Date", type=str))
        self.descending = prefs.value("discover/descending", True, type=bool)
        self.show_direction()
        self.sort.currentTextChanged.connect(self.change_sort)
        box(self).addWidget(self.splitter)
        self.event_picker.currentIndexChanged.connect(self.change_event)
        self.search.textChanged.connect(self.filter_changed)
        self.matchup.currentIndexChanged.connect(self.filter_changed)
        self.strategy.currentIndexChanged.connect(self.filter_changed)
        self.compatible.toggled.connect(self.filter_changed)
        self.with_vod.toggled.connect(self.filter_changed)
        self.clean.toggled.connect(self.filter_changed)
        self.list.currentRowChanged.connect(self.select)
        self.finished.connect(self.done)
        errors = self.store.migrate(discovery.EVENTS)
        self.update_catalogs()
        self.browse = RaceDiscovery(self, left, inside, heading, order)
        self.progress.connect(self.browse.practice_status)
        if errors:
            self.status.setText("Download again · " + ", ".join(errors))
        if not self.browse.active and not self.catalogs and not errors:
            with QSignalBlocker(self.event_picker):
                if not self.browse.prefs.contains(self.browse.prefix + "event"):
                    self.event_picker.setCurrentIndex(self.event_picker.findData("hsc28"))
        self.change_event()
        self.browse.index()

    def update_catalogs(self):
        self.catalogs = self.store.events()
        with QSignalBlocker(self.event_picker):
            self.event_picker.clear()
            self.event_picker.addItem("All openings")
            if REVIEWED in self.catalogs:
                self.event_picker.addItem(REVIEWED_NAME, REVIEWED)
            for key, event in discovery.EVENTS.items():
                self.event_picker.addItem(
                    event.name if key in self.catalogs else "↓  " + event.name, key
                )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.detail.layout().setSpacing(5 if self.height() < 660 else 10)

    def reset(self, *, find_tank=False):
        filters = (self.matchup, self.strategy, self.event_picker)
        with ExitStack() as stack:
            for control in (*filters, self.search, self.clean, self.compatible, self.with_vod):
                stack.enter_context(QSignalBlocker(control))
            for control in filters:
                control.setCurrentIndex(0)
            self.search.setText(TANK_NAME if find_tank else "")
            self.clean.setChecked(True)
            # The reviewed Tank Drop predates the supported patch range. Keep its warning.
            self.compatible.setChecked(not find_tank)
            self.with_vod.setChecked(False)
            with QSignalBlocker(self.browse.defenses):
                self.browse.defenses.setChecked(False)
        self.change_event(0, find_tank=find_tank)

    def find_tank_drop(self):
        self.browse.practice()
        if REVIEWED not in self.catalogs:
            # Existing profiles can opt into the guide without losing custom catalogs.
            self.store.install_bundled()
            self.update_catalogs()
        self.splitter.set_collapsed(False)
        self.reset(find_tank=True)

    def highlight_result(self, source):
        self.search.setFocus(Qt.ShortcutFocusReason)
        if self.guided_id is not None:
            index = next(i for i, row in enumerate(self.rows) if row.id == self.guided_id)
            item = self.list.item(index)
            self.list.scrollToItem(item)
            GuideCue(self.list, source, item=item).start()

    def change_event(self, index=None, *, find_tank=False):
        key = self.event_picker.currentData()
        if self.cancel is None and not self.browse.active:
            if index is not None:
                self.status.clear()
            self.fetch.setVisible(key in discovery.EVENTS)
            if key in discovery.EVENTS:
                self.fetch.setText(
                    "Rebuild index"
                    if key in self.catalogs
                    else f"Get replays · {discovery.EVENTS[key].size}"
                )
        self.offset = self.browse.offset if index is None else 0
        self.browse.offset = 0
        self.populate(find_tank=find_tank)

    def filter_changed(self):
        self.offset = 0
        self.populate()

    def show_direction(self):
        order = "Descending" if self.descending else "Ascending"
        self.direction.setText("↓" if self.descending else "↑")
        self.direction.setAccessibleName(f"{order} · reverse order")
        self.direction.setToolTip(f"{order} · click to reverse")
        if self.sort.currentText() == "Tag":
            tags = [self.strategy.itemText(i) for i in range(1, self.strategy.count())]
            self.sort.setToolTip(" → ".join(reversed(tags) if self.descending else tags))
        else:
            self.sort.setToolTip(f"{self.sort.currentText()} · {order}")

    def reverse_sort(self):
        self.descending = not self.descending
        self.change_sort()

    def change_sort(self, key=None):
        if key is not None:
            self.descending = key in ("Date", "Patch")
        self.show_direction()
        prefs = self.splitter.settings
        if not self.browse.active:
            prefs.setValue("discover/sort", self.sort.currentText())
            prefs.setValue("discover/descending", self.descending)
        self.filter_changed()
        self.list.scrollToTop()

    def turn_page(self, direction):
        self.offset = max(0, self.offset + direction * PAGE_SIZE)
        self.populate()
        self.list.scrollToTop()

    def verified_origins(self):
        # The offline training examples have reviewed replay identities. The older
        # practice catalog by itself cannot establish the other player's start.
        origins = {origin for origin, _ in REVIEW}
        if self.browse.store:
            try:
                origins.update(self.browse.store.verified_origins())
            except (OSError, sqlite3.Error):
                pass
        return origins

    def populate(self, *, find_tank=False):
        self.browse.prioritize_ui()
        self.status.setVisible(bool(self.status.text()))
        key = self.event_picker.currentData()
        self.custom_vods = self.store.custom_vods()
        linked = DEFAULTS.keys() | self.custom_vods.keys() if self.with_vod.isChecked() else None
        page = (
            self.browse.search(linked)
            if self.browse.active
            else self.store.page(
                key,
                self.search.text(),
                self.matchup.currentText() if self.matchup.currentIndex() else "",
                self.strategy.currentText() if self.strategy.currentIndex() else "",
                self.clean.isChecked(),
                self.compatible.isChecked(),
                self.offset,
                sort=self.sort.currentText(),
                descending=self.descending,
                vod_origins=linked,
                verified_origins=self.verified_origins(),
            )
        )
        if self.offset and self.offset >= page.matches:
            self.offset = max(0, (page.matches - 1) // PAGE_SIZE * PAGE_SIZE)
            self.populate()
            return
        self.rows = page.rows
        self.total.setText(f"{page.matches} / {page.total}")
        self.pager.setVisible(page.matches > PAGE_SIZE)
        self.previous.setEnabled(self.offset > 0)
        self.next_page.setEnabled(self.offset + PAGE_SIZE < page.matches)
        self.position.setText(f"{self.offset + 1}–{self.offset + len(self.rows)}")
        self.guided_id = None
        selected = -1 if find_tank else 0
        with QSignalBlocker(self.list):
            self.list.clear()
            for i, b in enumerate(self.rows):
                if find_tank and b.event == REVIEWED and b.name == TANK_NAME:
                    self.guided_id = b.id
                if not find_tank and str(b.id) == self.browse.wanted:
                    selected = i
                if self.browse.active:
                    self.browse.add_card(b)
                    continue
                event = REVIEWED_NAME if b.event == REVIEWED else discovery.EVENTS[b.event].name
                point = Benchmark(b.ready, ESTIMATED, b.army)
                # The compact legacy index has the team number, not the player ID.
                # Read only potential matches to verify the exact participant and cues.
                if any(origin == b.origin for origin, _ in REVIEWED_POINTS):
                    build = self.store.load(b.id)
                    point = build_benchmark(build, opening(build)) or point
                date = b.played[:10]
                if self.sort.currentText() == "Patch":
                    date = b.version or "Unknown patch"
                links = card_links(b.origin, self.custom_vods.get(b.origin))
                self.list.add_opening(
                    self.host.pack,
                    b.name,
                    date,
                    point.footer(b.matchup),
                    b.tag,
                    point.counts,
                    links=links,
                    map_card=MapCard(
                        b.map_name,
                        b.origin,
                        event,
                        f"{b.player} vs {b.opponent}   ·   {b.played[:10]}",
                    ),
                    note=(
                        f"{point.hint}\n"
                        f"{b.player} vs {b.opponent} · {event} · {b.played} · {b.version}\n"
                        f"{b.map_name} · {b.disruption or 'No early loss flagged'}"
                        + "".join(f"\n{link.label}" for link in links)
                    ),
                )
            self.list.setCurrentRow(selected if self.rows else -1)
        if self.browse.active:
            self.blank.setText(self.browse.empty_message(page.total))
        elif self.guided_id is not None:
            self.blank.setText("Select an opening to preview it.")
        elif page.total and self.compatible.isChecked() and not page.compatible:
            self.blank.setText(
                "These games use older rules. Uncheck Hide patch conflicts to see them."
            )
        elif page.total and self.with_vod.isChecked():
            self.blank.setText("No matching recordings. Uncheck VOD to find or add a link.")
        elif page.total:
            self.blank.setText("No matching openings. Try another filter.")
        elif key in discovery.EVENTS:
            event = discovery.EVENTS[key]
            roster = "   ·   ".join(sorted(set(event.roster.values())))
            note = (
                "Only replays with 12 verified starting workers per player are eligible."
                if key == "hsc29"
                else "Recommended first tournament.\nGet replays to browse these openings offline."
                if key == "hsc28" and not self.catalogs
                else "Get replays to inspect the Terran openings."
            )
            self.blank.setText(f"{event.name}\n\n{roster}\n\n{note}")
        else:
            self.blank.setText("Choose a tournament to download its replays.")
        self.select(self.list.currentRow())

    def select(self, index):
        row_id = self.rows[index].id if index >= 0 else None
        self.browse.remember(row_id)
        if self.browse.active:
            self.browse.select(index)
            return
        if row_id is None or row_id != self.current_id:
            try:
                self.current = self.store.load(row_id) if row_id is not None else None
                if self.current and self.current.name.endswith(" · " + self.current.player):
                    # Previously generated tournament names may predate the current card rules.
                    self.current.name = self.rows[index].name
                self.current_id = row_id
            except (ValueError, sqlite3.Error) as exc:
                self.current_id = self.current = None
                self.blank.setText(f"Could not load opening. {str(exc)[:155]}")
        b = self.current
        self.detail.setVisible(bool(b))
        self.blank.setVisible(not b)
        if not b:
            return
        tip = (
            "Edit video link"
            if b.origin in self.custom_vods or b.origin in DEFAULTS
            else "Add video link"
        )
        self.edit_video.setAccessibleName(tip)
        self.edit_video.setToolTip(tip)
        t = b.track
        info = opening(b)
        ready = self.rows[index].ready
        set_badge(self.tag, info.tag)
        self.title.setText(self.rows[index].name)
        self.source.setText(
            f"{b.creator}   ·   {b.matchup}   ·   {b.player} vs {t.opponent}   ·   {b.map_name}   ·   {b.version}"
        )
        ccs = t.buildings["Command Center"][0]
        third = precise(ccs[2] / LOOPS) if len(ccs) > 2 else "not seen"
        self.summary.setText(
            f"{precise(ready / LOOPS)}  {info.primary or t.target}   ·   Third CC start {third}"
            + (f"   ·   Enemy-side kill {precise(t.contact / LOOPS)}" if t.contact else "")
        )
        self.evidence.setText(
            f"{t.disruption or 'No early loss flagged'}   ·   "
            f"{self.store.comparison(b, verified_origins=self.verified_origins())}   ·   {t.played}"
        )
        for w in (self.source, self.title, self.summary, self.evidence):
            w.setToolTip(w.text())
        self.evidence.setToolTip(
            self.evidence.text()
            + "\n"
            + self.clean.toolTip()
            + "\nMedian uses other unflagged games on the same patch with the same matchup, production order, strategy and unit checkpoint. At least three are required."
        )
        warning = patch_warning(b)
        self.warning.setText(warning)
        self.warning.setVisible(bool(warning))
        self.preview.setVisible(True)
        self.dense = False
        existing = self.existing()
        if existing:
            self.add.setText(
                "Open in Library" if self.service.selected == existing else "Select practice build"
            )
        else:
            self.add.setText("Add and select build")
        try:
            self.preview.load(
                b,
                self.host.pack,
                self.service.settings,
                ceil(ready / LOOPS * 1000) / 1000,
                inspect_only=True,
            )
            if self.isVisible() and b.creator != REVIEWED_NAME:
                self.host.guide.complete("discover")
        except DensityError:
            self.preview.hide()
        try:
            layout(b, self.service.settings.speed)
        except DensityError:
            self.dense = True
            self.warning.setText(
                (warning + "\n" if warning else "")
                + "These starts are too close for the overlay. Review the cutoff before saving."
            )
            self.warning.show()
            if not self.existing():
                self.add.setText("Review opening")
        if row_id == self.guided_id and is_tank_drop(b) and self.host.guide.enabled:
            self.add.setFocus(Qt.ShortcutFocusReason)
            GuideCue(self.add, self.list).start()

    def existing(self):
        with self.service.lock:
            return next(
                (
                    i
                    for i, b in self.service.builds.items()
                    if b.origin == self.current.origin
                    and b.track
                    and b.track.pid == self.current.track.pid
                ),
                None,
            )

    def save(self):
        b = self.current
        if not b:
            return
        if self.browse.active:
            self.browse.save()
            return
        if (
            not b.track
            or b.origin not in self.verified_origins()
            or b.track.units.get("SCV", ([], []))[0].count(0) != 12
        ):
            self.warning.setText("Locate a replay with 12 verified starting workers per player.")
            self.warning.show()
            return
        existing = self.existing()
        reviewed = False
        try:
            if existing:
                if self.service.selected != existing:
                    self.service.choose(existing)
            elif self.dense:
                dlg = Review(self.host, [b])
                accepted = dlg.exec()
                dlg.deleteLater()
                if not accepted:
                    return
                reviewed = dlg.use_saved
            else:
                self.service.save(b)
        except (ValueError, KeyError) as exc:
            self.warning.setText(str(exc))
            self.warning.show()
            return
        if is_tank_drop(b):
            self.host.guide.complete("find")
        elif not existing:
            self.host.guide.complete("save")
        if not reviewed:
            self.host.browsing.practice()
            self.host.show_library()
        guided = self.guided_id is not None and self.guided_id == self.current_id
        if guided:
            self.reset()
        self.host.reset_filter()
        self.host.tick()
        guide = self.host.guide
        if guided and guide.enabled and guide.tank_selected and "default" not in guide.done:
            self.host.show_tank_drop(self.add)

    def stop(self):
        self.browse.stop()
        if self.cancel:
            self.cancel.set()

    def download(self):
        if self.browse.active:
            return
        if self.cancel:
            self.cancel.set()
            self.fetch.setEnabled(False)
            return
        key = self.event_picker.currentData()
        if key not in discovery.EVENTS:
            return
        self.event_picker.setEnabled(False)
        self.fetch.setText("Cancel")
        self.status.setText("Checking tournament files…")
        self.status.show()
        self.cancel = cancel = Event()

        def check():
            if cancel.is_set():
                raise Cancelled()

        def run():
            count = 0
            try:
                count, skipped = discovery.sync(self.folder, key, self.progress.emit, check)
                msg = f"{count} openings indexed" + (f" · {skipped} unreadable" if skipped else "")
            except Cancelled:
                msg = "Canceled. Verified files kept for retry."
            except (
                httpx.HTTPError,
                OSError,
                sqlite3.Error,
                BadZipFile,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                msg = f"Could not index tournament. {str(exc)[:155]}"
            if not self.host.closing:
                self.finished.emit(key, count, msg)

        Thread(target=run, daemon=True).start()

    def done(self, key, count, msg):
        if count:
            self.catalogs.add(key)
            if not self.browse.active:
                self.event_picker.setItemText(
                    self.event_picker.findData(key), discovery.EVENTS[key].name
                )
        self.cancel = None
        self.browse.practice_status(msg)
        self.fetch.setEnabled(True)
        self.event_picker.setEnabled(True)
        if count:
            self.browse.downloaded()
        if not self.browse.active:
            self.change_event()
