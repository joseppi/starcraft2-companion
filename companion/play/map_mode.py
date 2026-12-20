"""Session-local replay map selection. Only prepare the most recent request."""

from dataclasses import dataclass
from functools import partial
from random import shuffle

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QSizePolicy

from companion.opponents import controller
from companion.opponents.adaptive import Adaptation
from companion.opponents.transfer import Edition, Transfers, editions

from . import replay_match
from .jobs import Latest
from .ticket_art import map_name


@dataclass
class Layout:
    choices: tuple[Edition, ...]
    selected: Edition | None
    revision: str | None
    adaptation: Adaptation | None = None
    data: bytes = b""
    error: str = ""


def prepare(catalog, cache, tickets, ticket, previous, choices, revision, another=False):
    """Run local archive reads, controller fingerprinting and planning off the UI thread."""
    if choices is None:
        choices = editions(catalog, tickets)
    eligible = list(choices)
    if ticket and not any(e.digest == ticket.map_id for e in choices):
        eligible.append(Edition(ticket.arena, ticket.map_id, ticket.arena, False))
    if not eligible:
        raise ValueError("No compatible two-start maps installed.")
    target = next((e for e in eligible if e.digest == previous), None)
    if target is None and previous and not another:
        # A local replay can supply its original map without registering it
        # for every other opponent. Keep an explicit new selection possible.
        return Layout(
            choices,
            None,
            revision,
            error="This map is unavailable for the selected opening. Choose another map.",
        )
    layout = Layout(choices, target, revision)
    candidates = [target] if target else []
    if another:
        candidates = [e for e in eligible if e != target]
        shuffle(candidates)
    try:
        if ticket:
            if ticket.original_only:
                raise ValueError(ticket.adaptive_issue or "Use the original map for this opening.")
            layout.revision = controller.current()
            if not layout.revision:
                raise RuntimeError("The local replay opponent runtime is missing.")
            plan, _ = catalog.resolve(ticket)
        for option in candidates:
            try:
                data = catalog.map_data(option.digest)
                adaptation = None
                if ticket and option.digest == ticket.map_id:
                    replay_match.check(plan, data)
                elif ticket:
                    adaptation = cache.prepare(catalog, ticket, option, layout.revision)
                    replay_match.check(plan, data, adaptation)
                elif another and len(cache.terrain(option.digest, data).sides) != 2:
                    continue
            except (OSError, ValueError):
                if another:
                    continue
                raise
            # Always preview one specific edition before enabling Start or Restart.
            layout.selected, layout.data, layout.adaptation = option, data, adaptation
            return layout
        layout.error = "No other compatible map found. Select a map or use the original map."
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        # Keep the selector usable if only this pairing is incompatible.
        layout.error = str(exc)[:230]
    return layout


class MapMode(QComboBox):
    """The selected map edition determines placement, never a separate toggle."""

    prepared = Signal(object, str)
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setAccessibleName("Companion Bot map")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")
        self.setMaxVisibleItems(12)
        self.setPlaceholderText("Choose a map")
        self.currentIndexChanged.connect(self.change_map)
        self.scan = Latest(self)
        self.work = Latest(self)
        self.selected = ""
        self.original = None
        self.reset()

    def change_map(self):
        if self.currentData():
            self.selected = self.currentData()
            self.setToolTip(self.currentText())
            self.changed.emit(self.selected)

    def reset(self):
        self.scan.cancel()
        self.cancel()
        self.choices = None
        self.revision = None
        self.cache = Transfers()

    def cancel(self):
        self.work.cancel()
        self.adaptation = None

    def populate(self, catalog, tickets, ticket, requested):
        self.selected = requested
        self.original = (
            Edition(ticket.arena, ticket.map_id, ticket.arena, False) if ticket else None
        )
        self.fill()
        if self.choices is None and not self.scan.active:
            self.scan.start(partial(editions, catalog, tuple(tickets)), self.scanned)

    def scanned(self, choices, error):
        self.choices = choices or ()
        self.fill()
        if error:
            self.setToolTip(error)

    def fill(self):
        with QSignalBlocker(self):
            self.clear()
            if self.original:
                self.addItem(map_name(self.original.name), self.original.digest)
            for option in self.choices or ():
                if not self.original or option.digest != self.original.digest:
                    name = map_name(option.label)
                    if self.findText(name) >= 0:
                        name += f" · {option.digest[:6]}"
                    self.addItem(name, option.digest)
            self.setCurrentIndex(self.findData(self.selected))
            self.setToolTip(self.currentText())
            width = max(
                (
                    self.fontMetrics().horizontalAdvance(self.itemText(i))
                    for i in range(self.count())
                ),
                default=0,
            )
            self.view().setMinimumWidth(width + 48)

    def request(self, catalog, tickets, ticket, *, random=False):
        self.cancel()
        self.work.start(
            partial(
                prepare,
                catalog,
                self.cache,
                tuple(tickets),
                ticket,
                self.selected,
                self.choices,
                self.revision,
                random,
            ),
            self.completed,
        )

    def completed(self, layout, error):
        if layout is not None:
            self.revision = layout.revision
            self.choices = layout.choices
            if not layout.error:
                self.selected = layout.selected.digest
                self.adaptation = layout.adaptation
            self.fill()
            error = layout.error
        self.prepared.emit(layout, error)
