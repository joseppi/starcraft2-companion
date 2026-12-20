"""Arrange references to saved Library openings. Editing never arms or replaces a build."""

from PySide6.QtCore import QMimeData, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QCursor, QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QWidget,
)

from .browsing.benchmarks import benchmark
from .browsing.engagements.presentation import PRACTICE_FILTERS
from .browsing.icons import BrowseArt
from .browsing.openings import RACES
from .browsing.plan_card import PlanCard, PlanItem
from .maps import DEFAULT, groups_for
from .model import stamp
from .opening_hover import OpeningTimelineHover
from .planning.catalog import opening
from .planning.readiness import build_benchmark
from .sidebar import (
    OpeningCard,
    OpeningList,
    OpeningTitle,
    SidebarSplit,
    build_subtitle,
    build_summary,
)
from .strategy_ui import Strategy
from .widgets import Toggle, art_scale, box, button, card, combo, fit_ticket_page, label, row

MIME = "application/x-sc2companion-library-id"


def add_recording(view, art, card, *, first=False, point=None):
    default = first and getattr(view, "group", None) == DEFAULT
    title = ("◆  " if first and not default else "") + card.name
    point = point or benchmark(card)
    item = view.add_opening(
        art,
        title,
        f"{card.player} vs {card.opponent}",
        point.footer(card.matchup),
        card.badge,
        point.counts,
        key=card.id,
        note=point.details + "\n" + point.hint,
    )
    item.setData(OpeningCard.default_choice, default)
    return item


def add_build(view, pack, key, build, info, *, first=False, point=None):
    default = first and getattr(view, "group", None) == DEFAULT
    title = ("◆  " if first and not default else "") + build.name
    point = point or build_benchmark(build, info)
    subtitle = build_subtitle(build, info, point=point)
    item = view.add_opening(
        pack,
        title,
        subtitle,
        point.footer(build.matchup)
        if point
        else f"{build.matchup}  ·  Cutoff {stamp(build.cutoff)}",
        info.tag,
        point.counts if point else info.army,
        key=key,
    )
    item.setData(OpeningCard.default_choice, default)
    item.setToolTip(build_summary(build, info, point=point))
    item.setData(
        Qt.ItemDataRole.AccessibleTextRole, ("Default choice. " if first else "") + item.toolTip()
    )
    return item


class PresetList(OpeningList):
    """Library backlog list for dragging openings onto Strategy slots."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.group = ""
        self.setItemDelegate(PlanCard(self))
        self.setUniformItemSizes(False)
        self.setAccessibleName("Library backlog")
        self.setMinimumSize(125, 92)
        self.setDragEnabled(True)
        self.setDefaultDropAction(Qt.DropAction.CopyAction)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty = label("", "hint", True)
        self.empty.setParent(self.viewport())
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setStyleSheet("border:1px dashed #425974; border-radius:9px; padding:6px;")
        self.dragged = False
        self.itemClicked.connect(self.open_item)
        self.itemActivated.connect(self.open_item)

    def resizeEvent(self, event):
        self.page.hide_timeline_hover()
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(0, 1, -3, -2))
        delegate = self.itemDelegate()
        metrics = (delegate.card_height(), delegate.section_height(), self.viewport().width())
        if metrics != getattr(self, "_card_metrics", None):
            self._card_metrics = metrics
            self.doItemsLayout()

    def mousePressEvent(self, event):
        self.dragged = False
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            item = self.itemAt(point)
            if item:
                rect = self.visualItemRect(item)
                if point.x() > rect.right() - 38 and point.y() - rect.top() < 38:
                    self.options(item, event.globalPosition().toPoint())
                    return
        super().mousePressEvent(event)

    def open_item(self, item):
        if not self.dragged and self.isVisible():
            self.page.open_details(item.data(Qt.ItemDataRole.UserRole))

    def keyPressEvent(self, event):
        item = self.currentItem()
        if item and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.page.open_details(item.data(Qt.ItemDataRole.UserRole))
        elif item and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Menu):
            self.options(item, self.viewport().mapToGlobal(self.visualItemRect(item).center()))
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        item = self.itemAt(self.viewport().mapFromGlobal(event.globalPos()))
        if item:
            self.options(item, event.globalPos())

    def options(self, item, pos):
        key = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("Open in Library", lambda: self.page.open_details(key))
        menu.addAction("Use for next game", lambda: self.page.queue(key))
        selected = self.page.strategy.selected
        if selected[0]:
            menu.addAction(
                f"Assign to {selected[0]} · {selected[1]}",
                lambda: self.page.assign(*selected[:2], key),
            )
        menu.exec(pos)
        menu.deleteLater()

    def cancel_summary(self, *_, crossing=False):
        self.page.hide_timeline_hover()
        super().cancel_summary(crossing=crossing)

    def show_summary(self):
        pos = QCursor.pos()
        item = self.itemAt(self.viewport().mapFromGlobal(pos))
        if (
            item
            and self.row(item) == self.hover_row
            and self.isVisible()
            and not QApplication.mouseButtons()
        ):
            rect = self.visualItemRect(item)
            rect.moveTopLeft(self.viewport().mapToGlobal(rect.topLeft()))
            self.page.show_timeline_hover(item.data(Qt.ItemDataRole.UserRole), rect, pos)

    def startDrag(self, supported):
        item = self.currentItem()
        if not item:
            return
        self.cancel_summary()
        self.page.hide_timeline_hover()
        self.dragged = True
        mime = QMimeData()
        mime.setData(MIME, str(item.data(Qt.ItemDataRole.UserRole)).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        rect = self.visualItemRect(item).intersected(self.viewport().rect())
        drag.setPixmap(
            self.viewport()
            .grab(rect)
            .scaled(
                QSize(330, 90),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        drag.exec(Qt.DropAction.CopyAction)
        drag.deleteLater()


class PlanSidebar(SidebarSplit):
    def default_width(self, available):
        # Give all three matchups room at common laptop resolutions.
        return max(248, min(470, available // 4, available - 1000))


class Maps(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.service = host.service
        self.memory = host.library.settings
        self.race = self.service.presets.race
        self.groups = groups_for(self.race)
        self.info = {}
        self.records = {}
        self.focus_key = self.focus_group = None
        self.queued = None
        self.timeline_hover = OpeningTimelineHover(self)
        root = box(self, gap=8)
        self.race_picker = combo(RACES)
        self.race_picker.setAccessibleName("Playing as")
        self.race_picker.setCurrentText(self.race)
        self.race_picker.currentTextChanged.connect(self.switch_race)
        self.action = Toggle("Automatic practice")
        self.action.clicked.connect(self.toggle_auto)
        self.selection = OpeningTitle("head")
        self.next_button = button("Use for next game", self.queue_selection, "primary")
        self.playing_label = label("Playing as", "hint")
        toolbar = row(
            self.playing_label,
            self.race_picker,
            self.selection,
            self.next_button,
            self.action,
            gap=6,
        )
        toolbar.setStretch(2, 1)
        root.addLayout(toolbar)
        self.banner, _ = card(0, 0)
        self.banner.setStyleSheet("#card { background:#112f32; border-color:#347f78; }")
        self.banner_text = OpeningTitle("head")
        change = button("Change", self.change_next_game)
        cancel = button("Cancel", self.cancel_next_game)
        notice = row(label("Next game only", "good"), self.banner_text, change, cancel)
        notice.setContentsMargins(14, 5, 7, 5)
        notice.setStretch(1, 1)
        self.banner.layout().addLayout(notice)
        root.addWidget(self.banner)
        library, inside = card(9, 6)
        library.setMinimumWidth(212)
        self.total = label("", "hint")
        heading = row(label("Library", "head"), self.total, None)
        inside.addLayout(heading)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search builds or units")
        self.search.textChanged.connect(self.fill_backlog)
        inside.addWidget(self.search)
        self.matchup = combo(["Matchup", *self.groups[1:]])
        self.tag = combo(["All tags", *PRACTICE_FILTERS])
        for pick, text in ((self.matchup, "Library matchup"), (self.tag, "Library strategy")):
            pick.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            pick.setStyleSheet("QComboBox {padding-left:6px; padding-right:4px;}")
            pick.setAccessibleName(text)
            pick.currentIndexChanged.connect(self.fill_backlog)
        inside.addLayout(row(self.matchup, self.tag, gap=5))
        self.backlog = PresetList(self)
        inside.addWidget(self.backlog, 1)
        self.issue = label("", "warn", True)
        inside.addWidget(self.issue)
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        content.setMinimumWidth(425)
        pane = box(content, gap=0)
        self.strategy = Strategy(self)
        pane.addWidget(self.strategy, 1)
        empty = QWidget()
        empty.hide()
        self.split = PlanSidebar(self.service.folder, "gamePlan", library, content, empty, heading)
        root.addWidget(self.split, 1)
        self.refresh()

    def resizeEvent(self, event):
        self.hide_timeline_hover()
        super().resizeEvent(event)
        fit_ticket_page(self)
        self.arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self.arrange()

    def hideEvent(self, event):
        self.hide_timeline_hover()
        super().hideEvent(event)

    def show_timeline_hover(self, key, anchor_rect, cursor_pos):
        record = self.records.get(key)
        if record is None:
            self.hide_timeline_hover()
            return
        self.timeline_hover.show_for(key, record, anchor_rect, cursor_pos, page=self)

    def hide_timeline_hover(self):
        if hasattr(self, "timeline_hover"):
            self.timeline_hover.dismiss()

    def arrange(self):
        scale = art_scale(self) * getattr(self.window(), "text_percent", 100) / 100
        self.playing_label.setVisible(self.width() >= 810 * scale)
        self.strategy.arrange()

    def switch_race(self, race):
        self.hide_timeline_hover()
        self.service.set_race(race)
        self.host.match_overlay.pending = None
        self.refresh()

    def adapt_race(self):
        race = self.service.presets.race
        if self.race == race:
            return
        self.race = race
        self.groups = groups_for(race)
        with (
            QSignalBlocker(self.race_picker),
            QSignalBlocker(self.matchup),
            QSignalBlocker(self.search),
            QSignalBlocker(self.tag),
        ):
            self.race_picker.setCurrentText(race)
            self.matchup.clear()
            self.matchup.addItems(["Matchup", *self.groups[1:]])
            self.search.clear()
            self.tag.setCurrentIndex(0)
        self.strategy.select("", "", None)

    def refresh(self):
        self.hide_timeline_hover()
        self.timeline_hover.clear_cache()
        self.adapt_race()
        s = self.service
        with s.lock:
            self.revision = s.revision
            self.builds = dict(s.builds) if self.race == "Terran" else {}
            self.info = {key: opening(b) for key, b in self.builds.items()}
            self.action.setEnabled(s.usable(s.active) or s.usable(s.selected) or s.has_plan)
            self.action.setChecked(s.automatic)
            self.issue.setText(s.plan_library.issue)
            self.issue.setVisible(bool(s.plan_library.issue))
            cards = {k: c for k, c in s.plan_library.cards.items() if c.race == self.race}
            self.records = {
                k: PlanItem.from_build(k, b, self.info[k], cards) for k, b in self.builds.items()
            }
            self.hidden_keys = {record.origin for record in self.records.values()}
            for key, c in cards.items():
                # A reviewed copy can be created after the player placed a saved
                # recording. Existing slots must still resolve that reference.
                if key in s.plan_library.timings:
                    self.records[key] = PlanItem.from_card(c)
                    self.builds[key] = self.info[key] = c
        browser = self.host.browsing
        self.art = BrowseArt(
            self.host.pack, self.race, browser.installed if self.host.pack.folder else None
        )
        self.fill_backlog()
        self.strategy.refresh()
        self.show_queue()
        self.update_selection()

    def filtered_keys(self):
        query = self.search.text().casefold().strip()
        for key, b in sorted(
            self.builds.items(), key=lambda p: (not p[1].favorite, p[1].name.casefold())
        ):
            if key in self.hidden_keys:
                continue
            info = self.info[key]
            if self.matchup.currentIndex() and b.matchup != self.matchup.currentText():
                continue
            ref = self.records[key].card
            style = ref.badge if ref else info.tag
            if self.tag.currentIndex() and self.tag.currentText() != style:
                continue
            data = (
                b.search
                if isinstance(key, str)
                else " ".join(
                    (
                        b.name,
                        b.player,
                        b.map_name,
                        b.matchup,
                        info.title,
                        style,
                        info.original,
                        info.alias,
                        *info.units,
                    )
                ).casefold()
            )
            if query in data or (ref and query in ref.search):
                yield key

    def fill_backlog(self, *_):
        keys = list(self.filtered_keys())
        self.total.setText("1 opening" if len(keys) == 1 else f"{len(keys)} openings")
        view = self.backlog
        scroll = view.verticalScrollBar()
        pos = scroll.value()
        empty = "No matching openings" if self.builds else f"Save a {self.race} opening in Library"
        with QSignalBlocker(view):
            view.clear()
            for key in keys:
                point = self.records[key].point
                if isinstance(key, str):
                    add_recording(view, self.art, self.builds[key], point=point)
                else:
                    add_build(
                        view,
                        self.host.pack,
                        key,
                        self.builds[key],
                        self.info[key],
                        point=point,
                    )
            view.empty.setText(empty)
            view.empty.setVisible(not view.count())
            scroll.setValue(pos)

    def opening_menu(self, menu, choose, group):
        keys = list(self.filtered_keys())
        keys.sort(key=lambda k: self.builds[k].matchup != group)
        for key in keys:
            name = self.records[key].title
            menu.addAction(
                f"{self.builds[key].matchup}   ·   {name}", lambda checked=False, k=key: choose(k)
            )
        if not keys:
            menu.addAction("No matching Library openings").setEnabled(False)

    def drag_key(self, event):
        raw = bytes(event.mimeData().data(MIME)).decode("ascii", "ignore")
        return int(raw) if raw.isdigit() and len(raw) < 20 else raw

    def assign(self, arena, group, key):
        if key is not None and key not in self.records:
            return
        cfg = self.service.presets.model_copy(deep=True)
        cfg.replace(arena, group, [key] if key else [])
        self.service.set_presets(cfg)
        self.host.guide.check_matchups()
        self.refresh()
        self.strategy.select(arena, group, key)

    def update_selection(self):
        name, group, key = self.strategy.selected
        self.next_button.setVisible(True)
        self.next_button.setEnabled(key in self.records)
        if key in self.records:
            text = f"{name.removesuffix(' LE')}   /   {group}    ·    {self.records[key].title}"
        else:
            text = "Drag an opening or use +"
        self.selection.setText(text)
        self.selection.setToolTip(text)

    def queue_selection(self):
        name, group, key = self.strategy.selected
        if key:
            self.queue(key, name, group)

    def queue(self, key, arena="", group=""):
        self.service.use_next_game(key, arena, group)
        self.host.match_overlay.pending = None
        self.show_queue()

    def show_queue(self):
        self.queued = self.service.next_game
        plan = self.queued
        self.banner.setVisible(bool(plan))
        if plan:
            title = self.service.target(plan.keys[0]).name
            text = "   ·   ".join(filter(None, (plan.arena.removesuffix(" LE"), plan.group, title)))
            self.banner_text.setText(text)
            self.banner_text.setToolTip(
                text + "\nRegular Game Plan choices resume after this game."
            )
        self.backlog.viewport().update()
        self.strategy.table.viewport().update()

    def cancel_next_game(self):
        self.service.cancel_next_game()
        self.host.match_overlay.pending = None
        self.show_queue()

    def change_next_game(self):
        plan = self.service.next_game
        if plan and plan.arena:
            self.strategy.set_column(self.groups.index(plan.group) - 1)
            cell = self.strategy.slots[plan.arena, self.strategy.current]
            if plan.keys[0] in (cell.primary, cell.backup):
                self.strategy.select(plan.arena, plan.group, plan.keys[0])
                self.strategy.reveal_selection()
            cell.menu()
        else:
            menu = QMenu(self)
            self.opening_menu(menu, self.queue, "")
            menu.exec(self.banner.mapToGlobal(self.banner.rect().bottomLeft()))
            menu.deleteLater()

    def open_details(self, key):
        self.hide_timeline_hover()
        record = self.records.get(key)
        if record and record.origin:
            self.host.show_tickets(True, replays=False, key=record.origin)
            return
        if key not in self.service.builds:
            return
        self.host.browsing.switch("Terran")
        try:
            self.service.choose(key)
        except KeyError:
            self.refresh()
            return
        self.host.show_library()
        self.host.reset_filter()
        self.host.tick()
        if self.host.list.currentItem():
            self.host.list.scrollToItem(self.host.list.currentItem())

    def toggle_auto(self):
        if self.service.automatic:
            self.host.control("disarm")
        else:
            defaults = self.service.presets.choices(DEFAULT, DEFAULT)
            key = 0
            if self.race == "Terran":
                key = (
                    defaults[0]
                    if defaults and isinstance(defaults[0], int)
                    else self.service.selected
                )
            self.service.enable_practice(key)
            self.host.guide.check_matchups()
            self.host.tick()
        self.refresh()

    def reveal_default(self, key, *, animate=False):
        if key not in self.records:
            return
        group = next(
            (g for g in self.groups[1:] if key in self.service.presets.entries(DEFAULT, g)),
            self.groups[1],
        )
        self.strategy.select(DEFAULT, group, key)
