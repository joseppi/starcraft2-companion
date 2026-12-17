"""Two independent views over the same match and player identities."""

from collections import OrderedDict
from functools import partial
from pathlib import Path
from threading import Event

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFileDialog,
    QInputDialog,
    QMessageBox,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from ..maps import ALL_MAPS
from ..sidebar import SidebarSplit
from ..vods import card_links
from ..widgets import box, button, label
from . import index, match_data
from .details import Details, resolve
from .icons import BrowseArt
from .jobs import Jobs
from .library import ERRORS
from .openings import RACES
from .practice import candidates, practice_build
from .ticket_list import TicketList
from .tickets import Deck, Filters, ticket


class TicketSplit(SidebarSplit):
    def fit(self):
        preferred = self.preferred
        if not preferred:
            self.preferred = max(284, min(380, round(self.width() * 0.32)))
        super().fit()
        self.preferred = preferred


class Collection(QWidget):
    """The main sidebar and detail always refer to the same immutable ticket."""

    def __init__(self, host, *, saved):
        super().__init__()
        self.host = host
        self.service = host.service
        self.saved = saved
        self.replays = not saved
        self.store = None
        self.archive = self.service.replays
        self.deck = Deck([], [])
        self.ready = False
        self.selected = None
        self.art = {}
        self.cache = OrderedDict()
        self.positions = host.replay_positions
        self.jobs = Jobs(self)
        self.stop_scan = Event()
        self.auto_scanned = False
        self.waiting = None
        self.members = set()
        self.scan_in_progress = False
        self.error = ""
        self.side = TicketList(self)
        self.replays = self.side.settings.value(self.side.prefix + "replays", not saved, type=bool)
        self.details = Details(self)
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.stack.addWidget(self.details)
        self.blank = QWidget()
        empty = box(self.blank)
        empty.addStretch()
        self.message = label("", "head", True)
        self.message.setAlignment(Qt.AlignCenter)
        self.retry = button("", self.empty_action, "primary")
        self.action = None
        empty.addWidget(self.message)
        empty.addWidget(self.retry, 0, Qt.AlignCenter)
        empty.addStretch()
        self.stack.addWidget(self.blank)
        placeholder = QWidget()
        placeholder.hide()
        self.split = TicketSplit(
            self.service.folder,
            "saved-tickets" if saved else "discover-tickets",
            self.side,
            self.stack,
            placeholder,
            self.side.heading,
        )
        box(self).addWidget(self.split)
        host.browsing.images_ready.connect(self.update_art)
        self.update_art()
        self.jobs.progress.connect(self.progress, Qt.QueuedConnection)
        self.debounce = QTimer(self, singleShot=True, interval=55)
        self.debounce.timeout.connect(self.request)

    @property
    def scale(self):
        return min(1.2, max(0.9, self.host.text_percent / 100))

    def update_art(self, *_):
        base = self.host.pack
        if self.host.native and base.folder and self.host.browsing.installed is None:
            self.host.browsing.load_icons()
        installed = self.host.browsing.installed if base.folder else None
        self.art = {race: BrowseArt(base, race, installed) for race in RACES}
        self.side.list.viewport().update()
        if self.isVisible() and self.selected and self.stack.currentWidget() == self.details:
            self.remember_position()
            self.render(self.details.data)

    def shutdown(self):
        self.details.replay_map.clear()
        self.side.remember()
        self.stop_scan.set()
        self.debounce.stop()
        self.jobs.shutdown()

    def remember_position(self):
        detail = self.details
        if self.stack.currentWidget() == detail and detail.item and detail.item.replay:
            self.positions[detail.item.key] = detail.comparison.axis.position()

    def hideEvent(self, event):
        self.remember_position()
        if self.ready and not self.waiting:
            self.side.read()
        super().hideEvent(event)

    def note(self, text):
        self.side.note.setText(text)
        self.side.note.setToolTip(text)
        self.side.note.setVisible(bool(text))

    def empty(self, message, caption="", action=None):
        self.details.replay_map.clear()
        self.stack.setCurrentWidget(self.blank)
        self.side.plan.hide()
        self.message.setText(message)
        self.retry.setText(caption)
        self.retry.setVisible(bool(action))
        self.action = action

    def empty_action(self):
        if self.action:
            self.action()

    def open_view(self, *, replays=None, key="", preview=None):
        # A previous visit may still have a loaded comparison. Discard its UI
        # before reloading so it cannot overwrite a newer seek on the other tab.
        self.jobs.cancel("selection")
        self.debounce.stop()
        self.empty("Opening Library…" if self.saved else "Reading local games…")
        if self.saved and preview is None:
            self.side.settings.setValue("tickets/start", "saved")
        if replays is not None:
            self.replays = replays
        if preview is not None:
            self.remember(preview)
        if self.art["Terran"].base is not self.host.pack:
            self.update_art()
        self.waiting = (key, preview)
        self.side.restore()
        self.reload()

    def reload(self):
        if not self.ready:
            self.empty("Opening Library…" if self.saved else "Reading local games…")
        try:
            self.store = self.host.browsing.store
        except ERRORS:
            self.store = None
            self.error = "The opening index could not be read. Practice builds are still available."
            if not self.saved:
                self.empty(self.error, "Practice builds", self.host.show_library)
                return
            self.note(self.error)
        store, archive, saved = self.store, self.archive, self.saved
        videos = dict(self.host.custom_vods)

        def read():
            deck = Deck.read(store, archive, videos, saved=saved)
            library = deck if saved else Deck.read(store, archive, {}, saved=True)
            return deck, {t.key for t in library.openings + library.replays}

        self.jobs.submit("deck", read, self.loaded, self.failed)

    def loaded(self, result):
        self.deck, self.members = result
        self.ready = True
        key, preview = self.waiting or ("", None)
        self.waiting = None
        if self.saved and self.store is None:
            self.replays = True
        self.side.restore()
        self.populate(key, preview)
        if not self.saved and not self.auto_scanned and self.host.scan_replays:
            self.auto_scanned = True
            self.rescan()

    def switch(self, replays):
        if self.replays == replays and not self.waiting:
            return
        self.side.read()
        if self.saved:
            self.side.settings.setValue("tickets/start", "saved")
        self.waiting = None
        self.replays = replays
        self.side.restore()
        self.populate()

    def populate(self, focus="", preview=None):
        self.remember_position()
        self.jobs.cancel("selection")
        self.debounce.stop()
        f = self.side.state
        result = self.deck.search(f, replays=self.replays, focus=focus or f.selected)
        if (
            focus
            and all(item.key != focus for item in result.rows)
            and any(t.key == focus for t in self.deck.items(self.replays))
        ):
            f = Filters()
            self.side.filters[self.replays] = f
            self.side.restore()
            result = self.deck.search(f, replays=self.replays, focus=focus)
        item = self.side.bind(result, focus)
        if not item and preview is not None:
            pair = preview.pair
            cards = tuple(r.card for r in pair if self.replays or r.card.id == focus)
            if cards:
                item = ticket(
                    cards, card_links(preview.origin, self.host.custom_vods.get(preview.origin))
                )
        if item:
            self.select(item)
        else:
            self.selected = None
            noun = "replays" if self.replays else "openings"
            if focus and not self.saved:
                self.empty(
                    "This replay is no longer indexed.",
                    "Locate replay…",
                    partial(self.locate, focus.partition(":")[0]),
                )
            elif result.total and not focus:
                self.empty(f"No matching {noun}.", "Clear filters", self.side.reset)
            elif self.saved:
                self.empty(
                    f"No saved {noun} yet.",
                    f"Discover {noun}",
                    lambda: self.host.show_tickets(False, replays=self.replays),
                )
            elif self.scan_in_progress:
                self.empty("Checking local replays…", "Open a replay", self.host.import_build)
            else:
                self.empty(
                    "Drop a .SC2Replay to compare both players.",
                    "Open a replay",
                    self.host.import_build,
                )

    def select(self, item):
        self.remember_position()
        self.jobs.cancel("selection")
        self.debounce.stop()
        self.selected = item
        self.empty("Loading replay…" if item.replay else "Loading opening…")
        self.debounce.start()

    def request(self):
        item = self.selected
        if not item:
            return
        match = self.cache.get(item.card.origin)
        self.jobs.submit(
            "selection",
            partial(
                resolve,
                self.store,
                self.archive,
                item,
                saved=self.saved and item.key in self.members,
                match=match,
            ),
            self.render,
            self.failed,
        )

    def remember(self, match):
        self.cache[match.origin] = match
        self.cache.move_to_end(match.origin)
        while len(self.cache) > 3:
            self.cache.popitem(last=False)

    def render(self, detail):
        if not self.selected or not detail or self.selected.card.id != detail.recording.card.id:
            return
        if detail.match:
            self.remember(detail.match)
        self.details.load(
            self.selected,
            detail,
            self.art,
            self.selected.key in self.members,
            self.positions.get(self.selected.card.origin),
        )
        self.stack.setCurrentWidget(self.details)
        self.plan()
        if not self.saved:
            self.host.guide.complete("discover")

    def failed(self, error):
        message = (
            str(error)
            if isinstance(error, (OSError, ValueError))
            else "Could not read the replay library."
        )
        if self.selected:
            self.empty(message, "Locate replay…", self.relink)
        else:
            self.empty(message, "Try again", self.reload)

    def operation_failed(self, error):
        self.details.command.setEnabled(True)
        self.details.review.setEnabled(True)
        self.side.use.setEnabled(True)
        reason = str(error) if isinstance(error, ERRORS) else "Check free disk space and try again."
        if self.stack.currentWidget() == self.details:
            self.details.message(
                reason, relink="original" in reason.lower() or "source" in reason.lower()
            )
        else:
            self.empty(reason, "Open a replay", self.host.import_build)

    def view_opening(self, key):
        match = self.details.data.match
        target = self.saved and key in self.members
        self.host.show_tickets(target, replays=False, key=key, preview=match)

    def view_replay(self):
        origin = self.selected.card.origin
        self.host.show_tickets(
            origin in self.members, replays=True, key=origin, preview=self.details.data.match
        )

    def practice(self):
        if self.saved:
            self.host.browsing.practice()
            self.host.show_library()
        else:
            self.host.show_discover()
            page = self.host.discover
            if page and page.browse.active:
                page.browse.practice()
                page.change_event()

    def rescan(self):
        if self.scan_in_progress:
            self.stop_scan.set()
            return
        if self.saved or not self.store:
            return
        self.scan_in_progress = True
        self.side.scan.setText("Stop")
        self.stop_scan.clear()
        if not self.deck.replays:
            self.empty("Checking local replays…", "Open a replay", self.host.import_build)
        self.note("Checking local replay folders…")
        self.jobs.submit(
            "scan",
            partial(
                index.scan,
                self.store,
                self.service.folder,
                project=index.project_root(),
                progress=self.jobs.progress.emit,
                cancelled=self.stop_scan.is_set,
            ),
            self.indexed,
            self.scan_failure,
        )

    def progress(self, added):
        if self.scan_in_progress:
            self.note(f"Indexing  ·  {added // 2:,} new replays")
            if (
                added
                and not self.deck.replays
                and not (self.jobs.tasks.keys() & {"deck", "import"})
            ):
                self.reload()

    def indexed(self, report):
        self.scan_in_progress = False
        self.side.scan.setText("Rescan")
        self.note("Scan paused. Rescan to continue." if report.cancelled else "")
        if "import" in self.jobs.tasks:
            return
        self.side.read()
        self.reload()

    def scan_failure(self, error):
        self.scan_in_progress = False
        self.side.scan.setText("Rescan")
        self.note("Could not finish scanning. Rescan to retry.")

    def import_replay(self, path, expected=""):
        if not self.store:
            self.empty("The local replay index is unavailable.", "Try again", self.reload)
            return
        self.jobs.cancel("deck")
        self.jobs.cancel("selection")
        self.debounce.stop()
        self.waiting = None
        self.empty("Verifying both players…")
        self.jobs.submit(
            "import",
            partial(match_data.import_file, self.store, Path(path), expected=expected),
            self.imported,
            self.operation_failed,
        )

    def imported(self, match):
        self.remember(match)
        self.replays = True
        self.waiting = (match.origin, match)
        self.reload()

    def relink(self):
        if self.selected:
            self.locate(self.selected.card.origin)

    def locate(self, origin):
        path, _ = QFileDialog.getOpenFileName(
            self, "Locate the original replay", "", "SC2 replay (*.SC2Replay)"
        )
        if path:
            self.host.show_tickets(False, replays=True).import_replay(path, origin)

    def save(self):
        item = self.selected
        if not item:
            return
        detail = self.details.data
        if item.key in self.members:
            self.host.show_tickets(True, replays=item.replay, key=item.key, preview=detail.match)
            return
        self.details.command.setEnabled(False)
        self.details.command.setText("Saving…")
        if item.replay:
            write = partial(match_data.save_match, self.store, self.archive, detail.match)
        else:
            write = partial(
                self.store.save, item.key, timeline=detail.timeline, recording=detail.recording
            )
        self.jobs.submit(
            "write:" + item.key, write, lambda _: self.saved_item(item, detail), self.write_failed
        )

    def write_failed(self, error):
        if self.selected:
            self.details.command.setText("Retry save")
        self.operation_failed(error)

    def saved_item(self, item, detail):
        self.members.add(item.key)
        self.side.settings.setValue("tickets/start", "saved")
        if not item.replay:
            self.host.guide.complete("save")
            self.host.browsing.reload(self.host.browsing.reference)
            self.host.library_rows = None
        if self.isVisible() and self.selected and self.selected.key == item.key:
            self.host.show_tickets(True, replays=item.replay, key=item.key, preview=detail.match)

    def favorite(self):
        card = self.details.data.recording.card
        self.edit(favorite=not card.favorite)

    def rename(self):
        card = self.details.data.recording.card
        name, ok = QInputDialog.getText(self, "Rename opening", "Name", text=card.name)
        if ok and name.strip():
            self.edit(name=name)

    def edit(self, **changes):
        item = self.selected
        self.jobs.submit(
            "edit:" + item.key,
            partial(self.store.edit, item.key, **changes),
            lambda _: self.refresh_saved(item.key),
            self.operation_failed,
        )

    def remove(self):
        item = self.selected
        message = (
            "Remove the archived replay and its private copy? Saved openings and your source file will remain."
            if item.replay
            else "Remove this opening? Your saved replay and practice builds will remain."
        )
        if (
            QMessageBox.question(
                self,
                "Remove from Library",
                message,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            return
        owner = self.archive if item.replay else self.store
        self.jobs.submit(
            "remove:" + item.key,
            partial(owner.remove, item.key),
            lambda _: self.refresh_saved(""),
            self.operation_failed,
        )

    def refresh_saved(self, key):
        self.host.browsing.reload(self.host.browsing.reference)
        self.host.library_rows = None
        self.waiting = (key, None)
        self.reload()

    def plan(self):
        item = self.selected
        visible = bool(self.saved and item and not item.replay and item.card.race == "Terran")
        self.side.plan.setVisible(visible)
        if not visible:
            return
        c = item.card
        first = self.service.presets.entries(ALL_MAPS, c.matchup)
        selected = self.service.builds.get(first[0]) if first else None
        self.side.plan_group.setText(f"{ALL_MAPS}   ·   {c.matchup}")
        name = selected.name if selected else "No first choice"
        self.side.current.setText("First choice    " + name if selected else "No first choice yet")
        self.side.current.setToolTip(name)
        assigned = bool(first and first[0] in candidates(self.service, c))
        self.side.use.setText(
            "Open Game Plan  →" if assigned else f"Use {c.player} for {c.matchup}  →"
        )
        self.side.use.setEnabled(True)
        self.side.use.setToolTip(self.side.use.text())

    def review(self):
        self.choose_practice(False)

    def use_for_matchup(self):
        self.choose_practice(True)

    def choose_practice(self, promote):
        c = self.selected.card
        options = candidates(self.service, c)
        if len(options) > 1:
            labels = [f"{self.service.get(k).name}  ·  #{k}" for k in options]
            name, ok = QInputDialog.getItem(
                self, "Choose a practice build", "Saved variations", labels, 0, False
            )
            if not ok:
                return
            key = options[labels.index(name)]
        else:
            key = next(iter(options), None)
        if key is not None:
            if promote:
                self.promote(c, key)
            else:
                self.review_build(c, self.service.get(key), key, False)
            return
        self.side.use.setEnabled(False)
        self.details.review.setEnabled(False)
        self.jobs.submit(
            "practice",
            partial(practice_build, self.store, self.archive, c),
            lambda b: self.review_build(c, b, None, promote),
            self.operation_failed,
        )

    def review_build(self, c, build, key, promote):
        from ..dialogs import Review

        self.side.use.setEnabled(True)
        self.details.review.setEnabled(True)
        if not self.isVisible() or not self.selected or self.selected.key != c.id:
            return
        dialog = Review(self.host, [build], key)
        dialog.select_saved = False
        dialog.activate.hide()
        if dialog.exec() and dialog.saved_key is not None:
            if promote:
                self.promote(c, dialog.saved_key)
            else:
                self.plan()
        dialog.deleteLater()

    def promote(self, card, key):
        from sqlalchemy.exc import SQLAlchemyError

        try:
            self.service.promote_matchup(key, card.matchup)
        except (ValueError, KeyError, SQLAlchemyError) as exc:
            self.operation_failed(exc)
            return
        self.host.show_maps()
        self.host.maps.arena.setCurrentText(ALL_MAPS)
        self.host.maps.refresh()
        self.host.maps.highlight(key, card.matchup)
