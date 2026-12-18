"""Arrange references to saved Library openings. Editing never arms or replaces a build."""

from PySide6.QtCore import (
    QEasingCurve,
    QMimeData,
    QPropertyAnimation,
    QRect,
    QSignalBlocker,
    QSize,
    Qt,
    QTimer,
)
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QLabel,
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
from .maps import ALL_MAPS, DEFAULT, groups_for
from .model import stamp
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
from .strategy_ui import OPPONENTS, PlanSplit, Strategy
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
    item.setData(Qt.AccessibleTextRole, ("Default choice. " if first else "") + item.toolTip())
    return item


class PresetList(OpeningList):
    """Use a private drag type, so a failed drop can never delete a library record."""

    def __init__(self, page, group):
        super().__init__()
        self.page = page
        self.group = group
        self.setItemDelegate(PlanCard(self))
        self.setUniformItemSizes(False)
        self.explicit = 0
        self.setAccessibleName(group or "Library backlog")
        self.setMinimumSize(125, 92)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDropIndicatorShown(False)
        self.setCursor(Qt.PointingHandCursor)
        self.empty = label("", "hint", True)
        self.empty.setParent(self.viewport())
        self.empty.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("border:1px dashed #425974; border-radius:9px; padding:6px;")
        self.line = QWidget(self.viewport())
        self.line.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.line.setStyleSheet("background:#69e3cb; border-radius:1px;")
        self.line.hide()
        self.dragged = False
        self.itemClicked.connect(self.open_item)
        self.itemActivated.connect(self.open_item)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(0, 1, -3, -2))
        delegate = self.itemDelegate()
        metrics = (delegate.card_height(), delegate.section_height(), self.viewport().width())
        if metrics != getattr(self, "_card_metrics", None):
            self._card_metrics = metrics
            self.doItemsLayout()

    def mousePressEvent(self, event):
        self.dragged = False
        if event.button() == Qt.LeftButton:
            point = event.position().toPoint()
            item = self.itemAt(point)
            if item:
                rect = self.visualItemRect(item)
                header = self.itemDelegate().section_height() if item.data(PlanCard.section) else 0
                offset = point.y() - rect.top()
                if offset < header:
                    self.page.edit_defaults()
                    return
                if point.x() > rect.right() - 38 and offset - header < 38:
                    self.options(item, event.globalPosition().toPoint())
                    return
        super().mousePressEvent(event)

    def open_item(self, item):
        if not self.dragged and self.isVisible():
            self.page.open_details(item.data(Qt.UserRole))

    def keyPressEvent(self, event):
        item = self.currentItem()
        if item and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.page.open_details(item.data(Qt.UserRole))
        elif (
            item
            and self.group
            and event.key() == Qt.Key_Delete
            and not item.data(PlanCard.inherited)
        ):
            self.page.transfer(item.data(Qt.UserRole), self.group, "")
        elif item and event.key() in (Qt.Key_Space, Qt.Key_Menu):
            self.options(item, self.viewport().mapToGlobal(self.visualItemRect(item).center()))
        else:
            super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        item = self.itemAt(self.viewport().mapFromGlobal(event.globalPos()))
        if item:
            self.options(item, event.globalPos())

    def options(self, item, pos):
        key = item.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction("Open in Library", lambda: self.page.open_details(key))
        menu.addAction("Use for next game", lambda: self.page.queue(key))
        if self.group and item.data(PlanCard.inherited):
            menu.addAction("Edit Default list", self.page.edit_defaults)
            menu.addAction(f"Add to {self.group}", lambda: self.page.transfer(key, "", self.group))
        elif self.group:
            menu.addAction(
                "Make first choice", lambda: self.page.transfer(key, self.group, self.group, 0)
            )
            menu.addAction("Remove from list", lambda: self.page.transfer(key, self.group, ""))
        if self.page.strategy_tab.isChecked():
            selected = self.page.strategy.selected
            if selected[0]:
                menu.addAction(
                    f"Assign to {selected[0]} · {selected[1]}",
                    lambda: self.page.assign(*selected[:2], key),
                )
            menu.exec(pos)
            menu.deleteLater()
            return
        menu.addSeparator()
        for target in self.page.groups:
            if target != self.group:
                menu.addAction(
                    f"Add to {target}",
                    lambda checked=False, t=target: self.page.transfer(key, "", t),
                )
        menu.exec(pos)
        menu.deleteLater()

    def startDrag(self, supported):
        item = self.currentItem()
        if not item or item.data(PlanCard.inherited):
            return
        self.cancel_summary()
        self.dragged = True
        mime = QMimeData()
        mime.setData(MIME, str(item.data(Qt.UserRole)).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        rect = self.visualItemRect(item).intersected(self.viewport().rect())
        drag.setPixmap(
            self.viewport()
            .grab(rect)
            .scaled(QSize(330, 90), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        drag.exec(Qt.CopyAction)
        drag.deleteLater()
        for view in self.page.lists.values():
            view.line.hide()

    def accepts(self, event):
        source = event.source()
        return (
            event.mimeData().hasFormat(MIME)
            and isinstance(source, PresetList)
            and source.page is self.page
            and self.page.drag_key(event) in self.page.records
            and (source.group or self.group)
        )

    def dragEnterEvent(self, event):
        if self.accepts(event):
            event.acceptProposedAction()

    def drop_at(self, pos):
        item = self.itemAt(pos)
        if item:
            rect = self.visualItemRect(item)
            return min(self.explicit, self.row(item) + int(pos.y() > rect.center().y()))
        return self.explicit

    def dragMoveEvent(self, event):
        if not self.accepts(event):
            return
        pos = event.position().toPoint()
        scroll = self.verticalScrollBar()
        if pos.y() < 22 or pos.y() > self.viewport().height() - 22:
            scroll.setValue(scroll.value() + (-14 if pos.y() < 22 else 14))
        i = self.drop_at(pos)
        y = self.visualItemRect(self.item(i - 1)).bottom() - 3 if i else 1
        self.line.setGeometry(0, max(1, y), self.viewport().width() - 3, 3)
        self.line.show()
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.line.hide()
        event.accept()

    def dropEvent(self, event):
        self.line.hide()
        if not self.accepts(event):
            return
        key = self.page.drag_key(event)
        source = event.source().group
        index = self.drop_at(event.position().toPoint())
        copy = bool(event.modifiers() & Qt.ControlModifier) and self.group and source != self.group
        self.page.transfer(key, "" if copy else source, self.group, index)
        event.acceptProposedAction()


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
        self.wide = None
        self.info = {}
        self.records = {}
        self.focus_key = self.focus_group = None
        self.queued = None
        self.lists = {}
        self.panels = []
        self.titles = []
        root = box(self, gap=8)
        self.multiplayer_tab = button("Multiplayer", self.show_multiplayer)
        self.strategy_tab = button("Strategy", self.show_strategy)
        self.views = QButtonGroup(self)
        for tab in (self.multiplayer_tab, self.strategy_tab):
            tab.setCheckable(True)
            self.views.addButton(tab)
        self.multiplayer_tab.setChecked(True)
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
            self.multiplayer_tab,
            self.strategy_tab,
            8,
            self.playing_label,
            self.race_picker,
            self.selection,
            self.next_button,
            self.action,
            gap=6,
        )
        toolbar.setStretch(5, 1)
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
            pick.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            pick.setStyleSheet("QComboBox {padding-left:6px; padding-right:4px;}")
            pick.setAccessibleName(text)
            pick.currentIndexChanged.connect(self.fill_backlog)
        inside.addLayout(row(self.matchup, self.tag, gap=5))
        self.backlog = self.lists[""] = PresetList(self, "")
        inside.addWidget(self.backlog, 1)
        self.issue = label("", "warn", True)
        inside.addWidget(self.issue)
        content = QWidget()
        content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        content.setMinimumWidth(425)
        pane = box(content, gap=0)
        self.multiplayer = PlanSplit(self, "rows", Qt.Vertical)
        self.top = PlanSplit(self, "top")
        self.bottom = PlanSplit(self, "bottom")
        self.multiplayer.addWidget(self.top)
        self.multiplayer.addWidget(self.bottom)
        for index, group in enumerate(self.groups):
            frame, inside = card(8, 6)
            frame.setMinimumWidth(150)
            self.panels.append(frame)
            title = label(group, "head")
            self.titles.append(title)
            subtitle = OpeningTitle("hint")
            subtitle.setText(OPPONENTS[index - 1] if index else "All matchups")
            add = button("+", lambda n=index: self.add_to(n), tip="Add opening")
            add.setFixedWidth(32)
            add.setStyleSheet("padding:3px; font-size:17px; color:#96dafa")
            bar = row(title, subtitle, add, gap=6)
            bar.setStretch(1, 1)
            inside.addLayout(bar)
            view = self.lists[group] = PresetList(self, group)
            inside.addWidget(view, 1)
            if group == DEFAULT:
                subtitle.setToolTip("After matchup openings. Used first for Random or unknown.")
            self.top.addWidget(frame)
        self.strategy = Strategy(self)
        self.strategy.hide()
        pane.addWidget(self.multiplayer, 1)
        pane.addWidget(self.strategy, 1)
        empty = QWidget()
        empty.hide()
        self.split = PlanSidebar(self.service.folder, "gamePlan", library, content, empty, heading)
        self.multiplayer.changed.connect(self.arrange)
        root.addWidget(self.split, 1)
        self.footer, details = card(8, 3)
        self.fallback = OpeningTitle("hint")
        self.target = OpeningTitle("hint")
        self.open = button("Open in Library", self.open_focused)
        footer = row(self.fallback, self.target, self.open)
        footer.setStretch(0, 1)
        footer.setStretch(1, 1)
        details.addLayout(footer)
        root.addWidget(self.footer)
        self.flight = QLabel(self)
        self.flight.hide()
        self.flight.setScaledContents(True)
        self.flight.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.animation = QPropertyAnimation(self.flight, b"geometry", self)
        self.animation.setDuration(350)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.finished.connect(self.finish_transfer)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        fit_ticket_page(self)
        self.arrange()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self, self.arrange)

    def arrange(self):
        scale = art_scale(self) * getattr(self.window(), "text_percent", 100) / 100
        self.playing_label.setVisible(self.width() >= 810 * scale)
        self.footer.setVisible(
            self.multiplayer_tab.isChecked() and (self.height() > 526 or bool(self.focus_key))
        )
        if self.strategy_tab.isChecked():
            self.strategy.arrange()
            return
        wide = self.multiplayer.width() >= 950 * scale
        if wide != self.wide:
            self.wide = wide
            for panel in self.panels[2:]:
                (self.top if wide else self.bottom).addWidget(panel)
                panel.show()
            self.bottom.setVisible(not wide)
            self.multiplayer.fit()
            self.top.fit()
            self.bottom.fit()

    def show_multiplayer(self):
        self.multiplayer_tab.setChecked(True)
        self.strategy.hide()
        self.multiplayer.show()
        self.action.show()
        self.update_selection()
        self.arrange()

    def show_strategy(self):
        self.finish_transfer()
        self.strategy_tab.setChecked(True)
        self.multiplayer.hide()
        self.action.hide()
        self.strategy.show()
        self.update_selection()
        self.arrange()

    def switch_race(self, race):
        self.service.set_race(race)
        self.host.match_overlay.pending = None
        self.refresh()

    def adapt_race(self):
        race = self.service.presets.race
        if self.race == race:
            return
        self.finish_transfer()
        self.focus_key = self.focus_group = None
        self.race = race
        self.groups = groups_for(race)
        self.lists = dict(zip(("", *self.groups), self.lists.values(), strict=True))
        for title, group in zip(self.titles, self.groups, strict=True):
            title.setText(group)
            view = self.lists[group]
            view.group = group
            view.setAccessibleName(group)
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
        self.fill_groups()
        self.strategy.refresh()
        self.show_queue()
        self.update_selection()
        self.highlight(self.focus_key, self.focus_group)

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
        self.fill(
            "",
            keys,
            "No matching openings" if self.builds else f"Save a {self.race} opening in Library",
        )

    def fill_groups(self):
        cfg = self.service.presets
        for group in self.groups:
            explicit = sum(k in self.records for k in cfg.entries(ALL_MAPS, group))
            keys = [k for k in cfg.choices(ALL_MAPS, group) if k in self.records]
            text = "Drop an opening here" if group == DEFAULT else f"Add a {group} opening"
            self.fill(group, keys, text, explicit)

    def fill(self, group, keys, empty, explicit=0):
        view = self.lists[group]
        scroll = view.verticalScrollBar()
        pos = scroll.value()
        with QSignalBlocker(view):
            view.clear()
            view.explicit = explicit
            for n, key in enumerate(keys):
                first = bool(group and n == 0)
                point = self.records[key].point
                if isinstance(key, str):
                    item = add_recording(view, self.art, self.builds[key], first=first, point=point)
                else:
                    item = add_build(
                        view,
                        self.host.pack,
                        key,
                        self.builds[key],
                        self.info[key],
                        first=first,
                        point=point,
                    )
                if group and n >= explicit:
                    item.setData(PlanCard.inherited, True)
                    item.setData(PlanCard.section, n == explicit)
                    item.setData(
                        Qt.AccessibleTextRole, "From Default. " + item.data(Qt.AccessibleTextRole)
                    )
            view.empty.setText(empty)
            view.empty.setVisible(not view.count())
            scroll.setValue(pos)

    def edit_defaults(self):
        defaults = self.lists[DEFAULT]
        defaults.setFocus()
        defaults.scrollToTop()
        defaults.setCurrentRow(0)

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

    def add_to(self, index):
        group = self.groups[index]
        menu = QMenu(self)
        self.opening_menu(menu, lambda k: self.transfer(k, "", group), group)
        view = self.lists[group]
        menu.exec(view.mapToGlobal(view.rect().topLeft()))
        menu.deleteLater()

    def drag_key(self, event):
        raw = bytes(event.mimeData().data(MIME)).decode("ascii", "ignore")
        return int(raw) if raw.isdigit() and len(raw) < 20 else raw

    def assign(self, arena, group, key):
        if key is not None and key not in self.records:
            return
        cfg = self.service.presets.model_copy(deep=True)
        cfg.replace(arena, group, [key] if key else [])
        self.service.set_presets(cfg)
        self.refresh()
        self.strategy.select(arena, group, key)

    def update_selection(self):
        name, group, key = self.strategy.selected
        selected = self.strategy_tab.isChecked()
        self.next_button.setVisible(selected)
        self.next_button.setEnabled(key in self.records)
        if selected and key in self.records:
            text = f"{name.removesuffix(' LE')}   /   {group}    ·    {self.records[key].title}"
        elif selected:
            text = "Drag an opening or use +"
        else:
            text = "Ladder & custom games"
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
                text + "\nRegular Multiplayer choices resume after this game."
            )
        for view in self.lists.values():
            view.viewport().update()

    def cancel_next_game(self):
        self.service.cancel_next_game()
        self.host.match_overlay.pending = None
        self.show_queue()

    def change_next_game(self):
        plan = self.service.next_game
        if plan and plan.arena:
            self.show_strategy()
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

    def transfer(self, key, source, target, at=None):
        """Dragging from Library copies. Reordering and transfers never duplicate an ID."""
        s = self.service
        arena = ALL_MAPS
        with s.lock:
            if key not in self.records:
                self.refresh()
                return
            cfg = s.presets.model_copy(deep=True)
            if source and source != target:
                cfg.replace(arena, source, [k for k in cfg.entries(arena, source) if k != key])
            if target:
                keys = list(cfg.entries(arena, target))
                if key in keys:
                    if source != target:
                        self.lists[target].scrollToItem(self.lists[target].item(keys.index(key)))
                        return
                    idx = keys.index(key)
                    keys.remove(key)
                    if at is not None and idx < at:
                        at -= 1
                keys.insert(len(keys) if at is None else at, key)
                cfg.replace(arena, target, keys)
            s.set_presets(cfg)
        self.host.guide.check_matchups()
        self.refresh()
        if target:
            view = self.lists[target]
            view.setCurrentRow(
                next(i for i in range(view.count()) if view.item(i).data(Qt.UserRole) == key)
            )
            view.scrollToItem(view.currentItem())

    def open_details(self, key):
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

    def highlight(self, key, group=None):
        self.focus_key, self.focus_group = key, group
        record = self.records.get(key)
        self.target.setVisible(bool(record))
        self.open.setVisible(bool(record))
        if not record:
            text = "Drag openings to reorder. Matchup choices play first, followed by Default."
            self.fallback.setText(text)
            self.fallback.setToolTip(
                text + f"\n{self.service.settings.companion_key}   ·   Loading picker"
            )
            return
        build = self.builds[key]
        entries = self.service.presets.entries(ALL_MAPS, group) if group else []
        choice = "First choice" if entries and entries[0] == key else "Opening"
        self.fallback.setText(f"{build.name}    ·    {choice} for {group or build.matchup}")
        self.target.setText(record.point.details)
        self.target.setToolTip(record.point.hint)
        for where in ("", group):
            if where not in self.lists:
                continue
            view = self.lists[where]
            row = next(
                (i for i in range(view.count()) if view.item(i).data(Qt.UserRole) == key), -1
            )
            if row >= 0:
                view.setCurrentRow(row)
                view.scrollToItem(view.item(row))

    def open_focused(self):
        if self.focus_key in self.builds:
            self.open_details(self.focus_key)

    def toggle_auto(self):
        if self.service.automatic:
            self.host.control("disarm")
        else:
            defaults = self.service.presets.entries(ALL_MAPS, DEFAULT)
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

    def reveal_default(self, key, *, animate):
        self.finish_transfer()
        self.show_multiplayer()
        # Column geometry and viewport widths settle after the page is shown.
        QTimer.singleShot(0, self, lambda: self.show_transfer(key, animate))

    def show_transfer(self, key, animate):
        target = self.lists[DEFAULT]
        item = target.item(0)
        if not self.isVisible() or not item or item.data(Qt.UserRole) != key:
            return
        target.setCurrentRow(0)
        target.scrollToTop()
        if not animate:
            return
        source = self.backlog
        card = next(
            (
                source.item(i)
                for i in range(source.count())
                if source.item(i).data(Qt.UserRole) == key
            ),
            None,
        )
        end = target.visualItemRect(item)
        if card:
            source.scrollToItem(card)
            start = source.visualItemRect(card)
            image = source.viewport().grab(start)
        else:
            # Keep any existing backlog search. The selected card may be
            # filtered out, but its destination already has the right artwork.
            start = QRect(0, 0, source.viewport().width(), end.height())
            image = target.viewport().grab(end)
        if not start.isValid() or not end.isValid():
            return
        self.flight.setPixmap(image)
        item.setData(OpeningCard.arriving, True)
        for view, rect in ((source, start), (target, end)):
            rect.moveTopLeft(view.viewport().mapTo(self, rect.topLeft()))
        self.flight.setGeometry(start)
        self.flight.show()
        self.flight.raise_()
        self.animation.setStartValue(QRect(start))
        self.animation.setEndValue(QRect(end))
        self.animation.start()

    def finish_transfer(self):
        self.animation.stop()
        self.flight.hide()
        item = self.lists[DEFAULT].item(0)
        if item and item.data(OpeningCard.arriving):
            item.setData(OpeningCard.arriving, False)

    def hideEvent(self, event):
        self.finish_transfer()
        super().hideEvent(event)
