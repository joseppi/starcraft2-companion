"""Copy-only opening cards and role-specific Play slots."""

from dataclasses import replace

from PySide6.QtCore import QAbstractListModel, QMimeData, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QLineEdit,
    QListView,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QWidget,
)

from companion.browsing.engagements.presentation import PRACTICE_FILTERS, STYLES
from companion.browsing.library import summary as card_summary
from companion.browsing.openings import matches_players, search_terms, versus
from companion.cards import BUILD_CARD_HEIGHT, BuildCard, BuildCardView, CardChrome
from companion.maps_ui import MIME
from companion.model import stamp
from companion.replay_store import PAGE_SIZE
from companion.sidebar import OpeningTitle
from companion.widgets import Toggle, art_scale, box, button, combo, label, row, set_badge

from . import shared
from .session import Replay
from .ticket_art import COLORS, ArmyStrip, by_time, compact, panel, replay_ticket, symbol

OPPONENT_MIME = "application/x-sc2companion-opponent-id"
CYCLONE_NOTE = "Cyclones now need a Tech Lab. The bot may add a Factory and run late."


def trial_marker(trial):
    label = "Move" if trial.move else (trial.milestone or "Milestone")
    when = f"{trial.delta:+.1f}s" if round(trial.delta, 1) else "on time"
    return f"{label} {when}"


def trial_summary(trial):
    if not trial:
        return ""
    extra = f"{trial.steps} {'step' if trial.steps == 1 else 'steps'} confirmed"
    if trial.sites:
        noun = "site" if trial.sites == 1 else "sites"
        unit = "tile" if trial.furthest == 1 else "tiles"
        amount = f"{trial.furthest:.2f}".rstrip("0").rstrip(".")
        placement = f"max {amount} {unit} off" if trial.furthest else "all exact"
        extra += f"  ·  {trial.sites} {noun}, {placement}"
    result = f"{extra}  ·  {trial_marker(trial)}"
    if trial.within_30s is not None and trial.largest_delta is not None:
        worst = trial.largest_delta
        result += f"\n{trial.within_30s}/{trial.steps} finished within 30s of the replay"
        if trial.outliers:
            for step, name, delta in trial.outliers[:5]:
                direction = "late" if delta > 0 else "early"
                result += f"\n#{step}  ·  {name}  ·  {abs(delta):.1f}s {direction}"
            if len(trial.outliers) > 5:
                result += f"\n{len(trial.outliers) - 5} more outside 30s"
        elif round(worst, 1):
            direction = "late" if worst > 0 else "early"
            result += f"  ·  Largest difference {abs(worst):.1f}s {direction}"
    return result


def step_warning(trial):
    """Report outliers on individual completions separately from departure timing."""
    if not trial or trial.largest_delta is None or abs(trial.largest_delta) <= 30:
        return ""
    direction = "late" if trial.largest_delta > 0 else "early"
    name = trial.outliers[0][1] if trial.outliers else "Step"
    return f"{name} {abs(trial.largest_delta):.1f}s {direction}"


def timing_warning(ticket):
    trial = ticket.trial
    if not (warning := step_warning(trial)):
        return ""
    previous = "Earlier test" if ticket.needs_retest else "SC2 test"
    return f"{previous}  ·  {warning}  ·  {trial_marker(trial)}"


def describe(ticket, point=None):
    counts = point.counts if point else ticket.army
    army = ", ".join(f"{n} × {name}" for name, n in counts) or "No army units yet"
    details = f"{ticket.player} vs {ticket.opponent}  ·  {ticket.matchup}  ·  {ticket.arena}"
    status = ticket.status
    if ticket.needs_retest:
        status += " · Needs retest\nEarlier controller"
    if ticket.proof:
        status += f" · {ticket.proof} against {ticket.against}"
    timing = point.caption if point else f"Production through {stamp(ticket.duration)}"
    if ticket.checkpoint:
        title, at = ticket.checkpoint
        timing += f"  ·  {title} at {stamp(at)} in the replay"
    note = CYCLONE_NOTE if ticket.legacy_cyclones else ""
    return "\n".join(
        filter(
            None,
            [
                details,
                army,
                timing,
                point.hint
                if point
                else "Counts include later losses and morphs. The first attack may use fewer units.",
                status,
                trial_summary(ticket.trial),
                note,
            ],
        )
    )


def adaptive_card(ticket):
    """Source-map test results must not follow a ticket onto another map."""
    return replace(
        ticket,
        status="Custom" if ticket.status == "Custom" else "Experimental",
        proof="",
        trial=None,
        needs_retest=False,
    )


def summary(ticket):
    """Keep the rehearsal cue and the kind of test readable in compact windows."""
    at = f"Through {stamp(ticket.duration)}"
    style = ticket.style
    if ticket.checkpoint:
        action, seconds = ticket.checkpoint
        at = f"{action} {stamp(seconds)}"
        if action == style:
            style = ""
    proof = "Needs retest" if ticket.needs_retest else ticket.proof
    return "  ·  ".join(filter(None, (at, proof, style)))


def tooltip(side, adaptive=False):
    if side.ticket:
        return describe(adaptive_card(side.ticket) if adaptive else side.ticket, side.point)
    if side.card:
        return card_summary(side.card)
    if side.preset:
        return "Dark’s original QueenBot preset requires King Sejong Station LE."
    if side.point:
        return "\n".join(
            filter(
                None, [side.build.name, side.arena, side.tag, side.point.details, side.point.hint]
            )
        )
    units = ", ".join(f"{n} × {name}" for name, n in side.army)
    return "\n".join(filter(None, [side.build.name, side.arena, side.tag, by_time(side), units]))


class TicketRows(QAbstractListModel):
    """Provide only the visible rows' metadata, even in a large opening collection."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.keys = []

    def replace(self, keys):
        self.beginResetModel()
        self.keys = keys
        self.endResetModel()

    def rowCount(self, parent=None):
        return 0 if parent is not None and parent.isValid() else len(self.keys)

    def flags(self, index):
        flags = super().flags(index)
        return flags | Qt.ItemFlag.ItemIsDragEnabled if self.view.dragEnabled() else flags

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.keys):
            return None
        key = self.keys[index.row()]
        if role == Qt.ItemDataRole.UserRole:
            return key
        entry = self.view.entries.get(key)
        if not entry:
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            return entry.title if isinstance(entry, Replay) else f"{entry.player} · {entry.title}"
        if role in (Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.AccessibleDescriptionRole):
            if item := shared.listing(entry.sides if self.view.replays else (entry,)):
                return item.description
            if isinstance(entry, Replay):
                return "\n\n".join(tooltip(side) for side in entry.sides)
            return tooltip(entry, self.view.adapted(entry))
        return None


class TicketCard(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.browser = shared.ticket_art.TicketDelegate(view)

    def sizeHint(self, option, index):
        entry = self.view.entries.get(index.data(Qt.ItemDataRole.UserRole))
        if self.browser and (self.view.replays or (entry and entry.card)):
            return self.browser.sizeHint(option, index, None if self.view.replays else entry.card)
        if not self.view.replays and entry and getattr(entry, "build", None) is not None:
            return QSize(1, round(BUILD_CARD_HEIGHT * self.view.scale) + 6)
        return QSize(1, self.view.item_height)

    def paint(self, painter, option, index):
        item = self.view.entries[index.data(Qt.ItemDataRole.UserRole)]
        rect = option.rect.adjusted(0, 0, 0, -6)
        selected = self.view.selected == index.data(Qt.ItemDataRole.UserRole) or (
            self.view.hasFocus() and option.state & QStyle.StateFlag.State_Selected
        )
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if ticket := shared.listing(item.sides if self.view.replays else (item,)):
            shared.ticket_art.draw_ticket(
                painter, rect, ticket, self.view.art.races, selected, hover, self.view.scale
            )
            return
        if not isinstance(item, Replay) and getattr(item, "build", None) is not None:
            BuildCard.from_play_opening(item).draw(
                painter,
                rect,
                self.view.art,
                self.view.scale,
                CardChrome(selected=selected, hovered=hover, show_panel=True),
            )
            return
        painter.save()
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        if isinstance(item, Replay):
            replay_ticket(painter, rect, item, self.view.art, self.view.scale, selected, hover)
        else:
            panel(painter, rect, item.race, selected, hover)
            compact(painter, rect.adjusted(12, 9, -12, -7), item, self.view.art, self.view.scale)
        painter.restore()


class Choices(QListView):
    """Like Game Plan, use copied IDs, never the default list move operation."""

    picked = Signal(object)
    resized = Signal()

    def __init__(self, mime, name, *, games=False):
        super().__init__()
        self.mime = mime
        self.replays = games
        self.setAccessibleName(name)
        self.art = None
        self.selected = None
        self.entries = {}
        self.item_height = 100
        self.scale = 1
        self.map_id = ""
        self.rows = TicketRows(self)
        self.setModel(self.rows)
        self.setItemDelegate(TicketCard(self))
        self.setUniformItemSizes(games)
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(125, 75)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.setStyleSheet("QListView {background:transparent; border:0; padding:0;}")
        self.setDragEnabled(not games)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        if not games:
            self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.pick)
        self.empty = label("", "hint", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setParent(self.viewport())
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty.hide()

    def adapted(self, side):
        return bool(self.map_id and side.ticket and self.map_id != side.ticket.map_id)

    def pick(self, index):
        if index.isValid():
            self.picked.emit(index.data(Qt.ItemDataRole.UserRole))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(8, 3, -8, -3))
        self.resized.emit()

    def keyPressEvent(self, event):
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
            and self.currentIndex().isValid()
        ):
            self.pick(self.currentIndex())
            event.accept()
        else:
            super().keyPressEvent(event)

    def startDrag(self, supported):
        item = self.currentIndex()
        if not item.isValid() or not self.dragEnabled():
            return
        mime = QMimeData()
        mime.setData(self.mime, str(item.data(Qt.ItemDataRole.UserRole)).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        rect = self.visualRect(item).intersected(self.viewport().rect())
        drag.setPixmap(
            self.viewport()
            .grab(rect)
            .scaled(
                QSize(330, 100),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        drag.exec(Qt.DropAction.CopyAction)
        drag.deleteLater()


class Slot(QFrame):
    """Only copy a known opening from this side's list."""

    cleared = Signal()

    def __init__(self, choices, heading):
        super().__init__()
        self.choices = choices
        self.heading = heading
        self.setAcceptDrops(True)
        self.setObjectName("practiceSlot")
        self.setMinimumWidth(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        content = box(self, 12, 3)
        self.player = label("", "title")
        self.player.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.badge = label("", "hint")
        self.tag = label()
        self.clear_button = button("×", self.cleared.emit, "flat", f"Clear {heading.lower()}")
        self.clear_button.setFixedSize(24, 24)
        self.clear_button.setStyleSheet("padding:0; font-size:19px; min-height:0;")
        content.addLayout(row(self.player, self.badge, self.tag, None, self.clear_button, gap=7))
        self.title = OpeningTitle("")
        self.title.setStyleSheet("font-weight:600;")
        self.summary = OpeningTitle("hint")
        self.army = ArmyStrip()
        content.addWidget(self.title)
        content.addWidget(self.summary)
        content.addWidget(self.army, 1)
        self.placeholder = label("", "hint", True)
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.placeholder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.placeholder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        content.addWidget(self.placeholder, 1)
        self.build_card = BuildCardView()
        self.build_card.hide()
        content.addWidget(self.build_card, 1)
        self.empty = True
        self.race = ""
        self.border()

    def bind(self, side, art, text="", note=""):
        self.empty = side is None
        use_build_card = bool(side is not None and side.build is not None)
        for widget in (
            self.player,
            self.badge,
            self.title,
            self.summary,
            self.army,
        ):
            widget.setVisible(not self.empty and not use_build_card)
        self.clear_button.setVisible(not self.empty)
        self.build_card.setVisible(use_build_card)
        self.placeholder.setVisible(self.empty)
        self.race = side.race if side else ""
        if not side:
            self.tag.hide()
            self.build_card.bind(None, None)
            self.placeholder.setText(
                f"Choose {self.heading.lower()}\nSelect or drag an opening here."
            )
            self.setToolTip("")
        else:
            self.player.setText(side.player)
            self.badge.setText(side.race)
            self.badge.setStyleSheet(f"color:{COLORS[side.race][2]};font-weight:600;")
            if use_build_card:
                self.tag.hide()
                self.build_card.bind(
                    BuildCard.from_play_opening(side),
                    art,
                    CardChrome(show_panel=False),
                )
            else:
                if side.card:
                    set_badge(self.tag, side.card.badge, styles=STYLES)
                else:
                    set_badge(self.tag, side.tag)
            self.title.setText(side.title)
            if side.card:
                text = ""
            self.summary.setText(text)
            self.summary.setVisible(bool(text) and not use_build_card)
            self.summary.setStyleSheet("color:#e6edf7;")
            self.army.bind(side, art)
            self.setToolTip(note or tooltip(side))
        self.setAccessibleName(self.heading + (" · " + side.player if side else ""))
        self.setAccessibleDescription(self.toolTip())
        self.border()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        scale = art_scale(self)
        size = round(24 * scale)
        if size != self.clear_button.width():
            self.clear_button.setFixedSize(size, size)
            self.clear_button.setStyleSheet(
                f"padding:0; font-size:{round(19 * scale)}px; min-height:0;"
            )
        self.player.setMaximumWidth(max(50, self.width() - round(187 * scale)))

    def border(self, hover=False):
        line = "dashed" if self.empty or hover else "solid"
        bg, edge, _ = COLORS.get(self.race, ("#141f2e", "#405a76", ""))
        if hover:
            bg, edge = "#173637", "#69e3cb"
        self.setStyleSheet(
            f"QFrame#practiceSlot {{background:{bg};border:1px {line} {edge};border-radius:10px;}}"
        )

    def selection(self, event):
        if not self.isEnabled() or event.source() is not self.choices:
            return None
        payload = bytes(event.mimeData().data(self.choices.mime))
        if not payload or len(payload) > 80:
            return None
        for key in self.choices.rows.keys:
            if str(key).encode("ascii") == payload:
                return key
        return None

    def dragEnterEvent(self, event):
        if self.selection(event) is not None:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.border(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.border()
        event.accept()

    def dropEvent(self, event):
        self.border()
        key = self.selection(event)
        if key is not None:
            self.choices.picked.emit(key)
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()


class Tray(QWidget):
    """Scroll independently under fixed selections. Page large replay lists like Library."""

    def __init__(self, opponent=False, *, games=False):
        super().__init__()
        self.games = games
        self.opponent = opponent
        self.options = {}
        self.saved = {}
        self.filtered = []
        self.page = 0
        self.setMinimumWidth(177)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        layout = box(self, gap=8)
        title = "Replays" if games else "Opponent openings" if opponent else "Your openings"
        self.source = combo(["Library", "All replays" if games else "All openings"])
        self.source.setAccessibleName(title + " source")
        self.source.setCurrentIndex(int(opponent or games))
        self.search = QLineEdit()
        self.search.addAction(symbol("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("Search " + title.lower())
        self.search.setPlaceholderText("Search replays" if games else "Search")
        self.search.setMinimumWidth(50)
        self.search.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if games:
            layout.addWidget(self.source)
            layout.addWidget(self.search)
        else:
            top = row(self.source, self.search, gap=7)
            top.setStretch(0, 43)
            top.setStretch(1, 57)
            layout.addLayout(top)
            self.race = combo(["All races", *COLORS])
            self.style_filter = combo(["All strategies", *PRACTICE_FILTERS])
            for box_, name in ((self.race, "race"), (self.style_filter, "strategy")):
                box_.setAccessibleName(title + " " + name)
                box_.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                box_.setMinimumWidth(75)
                box_.currentIndexChanged.connect(self.filter)
            layout.addLayout(row(self.race, self.style_filter, gap=7))
            self.defenses = Toggle("Include defenses")
            self.defenses.setToolTip("Show openings recorded during a home defense.")
            self.defenses.toggled.connect(self.filter)
            layout.addWidget(self.defenses)
        self.source.currentIndexChanged.connect(self.filter)
        self.search.textChanged.connect(self.filter)
        self.list = Choices(OPPONENT_MIME if opponent else MIME, title, games=games)
        self.list.resized.connect(self.resize_list)
        layout.addWidget(self.list, 1)
        if not games:
            return
        self.count = OpeningTitle("hint")
        self.prev = button("‹", lambda: self.turn(-1), tip="Previous page")
        self.next = button("›", lambda: self.turn(1), tip="Next page")
        for arrow in (self.prev, self.next):
            arrow.setFixedSize(28, 27)
            arrow.setStyleSheet("padding:0;min-height:0;font:17px 'Segoe UI';")
        layout.addLayout(row(self.count, self.prev, self.next, gap=5))

    def bind(self, saved, options, art):
        self.list.art = art
        self.saved = saved
        self.options = options
        self.filter(reset=False)

    def select(self, key):
        if self.list.selected == key:
            return
        self.list.selected = key
        if self.games and key in self.filtered:
            self.page = self.filtered.index(key) // PAGE_SIZE
            self.fill(focus=True)
        else:
            self.filter(reset=False)

    def turn(self, amount):
        self.page += amount
        self.fill(reset=True)

    def resize_list(self):
        scale = min(1.2, max(0.9, getattr(self.window(), "text_percent", 100) / 100))
        scale = min(1.9, scale * max(1, min(art_scale(self), self.list.width() / 465)))
        height = max(1, self.list.viewport().height())
        # Shared tickets take their height from the browser delegate. Only older
        # practice builds and compiled opponents need a compact fallback row.
        per = max(1, height // round(90 * scale))
        item = round(232 * scale) if self.games else min(round(112 * scale), height // per)
        item = max(round(90 * scale), item)
        width = self.list.viewport().width()
        if (item, scale, width) != (
            self.list.item_height,
            self.list.scale,
            getattr(self, "_list_width", 0),
        ):
            self._list_width = width
            self.list.item_height, self.list.scale = item, scale
            self.list.doItemsLayout()

    def map_changed(self, digest):
        self.list.map_id = digest

    def filter(self, *_, reset=True):
        if reset:
            self.page = 0
        browsing = bool(self.source.currentIndex())
        self.list.entries = self.options if browsing else self.saved
        if not self.games:
            self.defenses.setVisible(browsing)
        self.filtered = []
        words = search_terms(self.search.text())
        names = versus(self.search.text())
        for key, entry in self.list.entries.items():
            if not self.games:
                if key == self.list.selected:
                    continue
                if self.race.currentIndex() and self.race.currentText() != entry.race:
                    continue
                if (
                    browsing
                    and entry.card
                    and entry.card.defending
                    and not self.defenses.isChecked()
                ):
                    continue
                if (
                    self.style_filter.currentIndex()
                    and self.style_filter.currentText() != entry.tag
                ):
                    continue
            if words:
                sides = entry.sides if self.games else (entry,)
                if names and all(s.card for s in sides):
                    if self.games:
                        names_in_game = [s.player.casefold() for s in sides]
                        if not any(
                            names[0] in a and names[1] in b
                            for a, b in (names_in_game, names_in_game[::-1])
                        ) and not matches_players(sides[0].card, names):
                            continue
                    elif not matches_players(entry.card, names):
                        continue
                haystack = " ".join(
                    " ".join(
                        (
                            s.title,
                            s.player,
                            s.race,
                            s.arena,
                            s.tag,
                            s.search or s.card.search
                            if s.card
                            else tooltip(s, self.list.adapted(s)),
                        )
                    )
                    for s in sides
                ).casefold()
                if not all(word in haystack for word in words):
                    continue
            self.filtered.append(key)
        if words and not self.games:
            self.filtered.sort(
                key=lambda key: (
                    -sum(word in self.list.entries[key].player.casefold() for word in words)
                )
            )
        self.fill(reset=reset)

    def fill(self, *, reset=False, focus=False):
        total = len(self.filtered)
        noun = "replay" if self.games else "opening"
        scroll = self.list.verticalScrollBar()
        position = 0 if reset else scroll.value()
        keys = self.filtered
        if self.games:
            self.page = min(max(0, self.page), max(0, (total - 1) // PAGE_SIZE))
            start = self.page * PAGE_SIZE
            stop = min(total, start + PAGE_SIZE)
            keys = keys[start:stop]
            self.prev.setVisible(total > PAGE_SIZE)
            self.next.setVisible(total > PAGE_SIZE)
            self.prev.setEnabled(start > 0)
            self.next.setEnabled(stop < total)
            prefix = f"{start + 1}–{stop} of " if total > PAGE_SIZE else ""
            self.count.setText(f"{prefix}{total} replay{'s' if total != 1 else ''}")
        self.list.rows.replace(keys)
        self.list.doItemsLayout()
        if self.games and self.list.selected in keys:
            index = self.list.rows.index(keys.index(self.list.selected))
            self.list.setCurrentIndex(index)
            if focus:
                self.list.scrollTo(index)
        if not focus:
            scroll.setValue(position)
        self.list.setAccessibleDescription(f"{total} matching {noun}s")
        if not total:
            if self.search.text() or self.list.entries:
                blank = f"No other matching {noun}s"
            elif not self.source.currentIndex():
                blank = f"No saved {noun}s. Choose All {noun}s."
            else:
                blank = "Open a replay file or browse Discover first."
            self.list.empty.setText(blank)
        self.list.empty.setVisible(not total)
