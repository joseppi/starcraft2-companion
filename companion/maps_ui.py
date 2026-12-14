"""Arrange references to saved Library openings. Editing never arms or replaces a build."""

from PySide6.QtCore import QMimeData, QSignalBlocker, QSize, Qt
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QGridLayout,
    QLineEdit,
    QMenu,
    QSizePolicy,
    QWidget,
)

from .maps import ALL_MAPS, DEFAULT, GROUPS, LADDER_MAPS
from .model import MATCHES, stamp
from .planning.catalog import TAGS, opening
from .sidebar import OpeningList, OpeningTitle, build_summary
from .widgets import box, button, card, combo, label, row

MIME = "application/x-sc2companion-library-id"


def add_build(view, pack, key, build, info, *, first=False):
    title = ("◆  " if first else "") + build.name
    subtitle = (
        info.title
        if info.title != build.name
        else "  ·  ".join(filter(None, [build.player, build.map_name]))
    )
    item = view.add_opening(
        pack,
        title,
        subtitle,
        f"{build.matchup}  ·  {stamp(build.cutoff)}",
        info.tag,
        info.units,
        key=key,
    )
    item.setToolTip(build_summary(build, info))
    if first:
        item.setData(Qt.AccessibleTextRole, "Default choice. " + item.toolTip())
    return item


class PresetList(OpeningList):
    """Use a private drag type, so a failed drop can never delete a library record."""

    def __init__(self, page, group):
        super().__init__()
        self.page = page
        self.group = group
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

    def mousePressEvent(self, event):
        self.dragged = False
        super().mousePressEvent(event)

    def open_item(self, item):
        if not self.dragged and self.isVisible():
            self.page.open_details(item.data(Qt.UserRole))

    def keyPressEvent(self, event):
        item = self.currentItem()
        if item and event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.page.open_details(item.data(Qt.UserRole))
        elif item and self.group and event.key() == Qt.Key_Delete:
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
        if self.group:
            menu.addAction(
                "Make default", lambda: self.page.transfer(key, self.group, self.group, 0)
            )
            menu.addAction("Remove from list", lambda: self.page.transfer(key, self.group, ""))
        menu.addSeparator()
        for target in GROUPS:
            if target != self.group:
                menu.addAction(
                    f"Add to {target}",
                    lambda checked=False, t=target: self.page.transfer(key, "", t),
                )
        menu.exec(pos)

    def startDrag(self, supported):
        item = self.currentItem()
        if not item:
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
            and (source.group or self.group)
        )

    def dragEnterEvent(self, event):
        if self.accepts(event):
            event.acceptProposedAction()

    def drop_at(self, pos):
        item = self.itemAt(pos)
        if item:
            rect = self.visualItemRect(item)
            return self.row(item) + int(pos.y() > rect.center().y())
        return self.count()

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
        key = int(bytes(event.mimeData().data(MIME)))
        source = event.source().group
        index = self.drop_at(event.position().toPoint())
        copy = bool(event.modifiers() & Qt.ControlModifier) and self.group and source != self.group
        self.page.transfer(key, "" if copy else source, self.group, index)
        event.acceptProposedAction()


class Maps(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.service = host.service
        self.memory = host.library.settings
        self.lists = {}
        self.panels = []
        self.totals = {}
        self.wide = None
        self.info = {}
        root = box(self, gap=10)
        self.arena = combo([ALL_MAPS, *LADDER_MAPS])
        self.arena.setAccessibleName("Map to configure")
        self.arena.setCurrentText(self.memory.value("maps/arena", ALL_MAPS))
        self.arena.currentTextChanged.connect(self.change_map)
        self.enabled = QCheckBox("Use presets")
        self.enabled.setCursor(Qt.PointingHandCursor)
        self.enabled.setToolTip(
            "Use the first build in each list automatically while Companion is armed."
        )
        self.read_title = QCheckBox("Read map locally")
        self.read_title.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("""
            QCheckBox::indicator:unchecked {background:#162434; border:1px solid #58708b;
                                            border-radius:3px; width:12px; height:12px;}
            QCheckBox:checked {color:#81ead3;}
        """)
        self.read_title.setToolTip(
            "Optional Windows text recognition during SC2 loading only. No images are saved or sent. "
            "Choose a map manually if the title is missing."
        )
        self.enabled.clicked.connect(self.options)
        self.read_title.clicked.connect(self.options)
        self.test = button(
            "Test picker",
            self.test_picker,
            tip="Drag the picker on a sample loading screen. Placement saves automatically.",
        )
        root.addLayout(
            row(
                label("MAP", "small"),
                self.arena,
                10,
                self.enabled,
                self.read_title,
                None,
                self.test,
            )
        )
        self.hint = OpeningTitle("hint")
        root.addWidget(self.hint)
        self.panel = QGridLayout()
        self.panel.setContentsMargins(0, 0, 0, 0)
        self.panel.setSpacing(10)
        root.addLayout(self.panel, 1)
        for group, title in zip(("", *GROUPS), ("Library", "Default", "TvP", "TvZ", "TvT")):
            frame, inside = card(10, 7)
            self.panels.append(frame)
            total = self.totals[group] = label("", "hint")
            sub = {
                "": "BACKLOG",
                DEFAULT: "RANDOM / UNKNOWN",
                "TvP": "PROTOSS",
                "TvZ": "ZERG",
                "TvT": "TERRAN",
            }[group]
            eyebrow = label(sub, "small")
            eyebrow.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            header = row(label(title, "head"), eyebrow, total, gap=7)
            header.setStretch(1, 1)
            inside.addLayout(header)
            if not group:
                self.search = QLineEdit()
                self.search.setClearButtonEnabled(True)
                self.search.setPlaceholderText("Search builds or units")
                self.search.textChanged.connect(self.fill_backlog)
                inside.addWidget(self.search)
                self.matchup = combo(["All", *MATCHES])
                self.tag = combo(["All tags", *TAGS])
                self.matchup.setAccessibleName("Backlog matchup")
                self.tag.setAccessibleName("Backlog strategy")
                self.matchup.currentIndexChanged.connect(self.fill_backlog)
                self.tag.currentIndexChanged.connect(self.fill_backlog)
                inside.addLayout(row(self.matchup, self.tag, gap=5))
            view = self.lists[group] = PresetList(self, group)
            inside.addWidget(view, 1)
        self.backlog = self.lists[""]
        self.arrange()
        self.fallback = OpeningTitle("good")
        self.action = button("Arm selected", self.arm_selected, "primary")
        self.key = label("", "hint")
        footer = row(self.fallback, self.action, self.key)
        footer.setStretch(0, 1)
        root.addLayout(footer)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        wide = self.width() >= 1430
        if wide == self.wide:
            return
        self.wide = wide
        for index, frame in enumerate(self.panels):
            self.panel.removeWidget(frame)
            if not index:
                self.panel.addWidget(frame, 0, 0, 1 if wide else 2, 1)
            elif wide:
                self.panel.addWidget(frame, 0, index)
            else:
                self.panel.addWidget(frame, (index - 1) // 2, 1 + (index - 1) % 2)
            self.panel.setColumnStretch(index, 1 if wide or index < 3 else 0)
        self.panel.setRowStretch(0, 1)
        self.panel.setRowStretch(1, 0 if wide else 1)

    def change_map(self, arena):
        self.memory.setValue("maps/arena", arena)
        self.fill_groups()

    def options(self):
        cfg = self.service.presets.model_copy(deep=True)
        cfg.enabled = self.enabled.isChecked()
        cfg.read_title = self.read_title.isChecked()
        self.service.set_presets(cfg)
        self.refresh()

    def refresh(self):
        s = self.service
        with s.lock:
            self.revision = s.revision
            self.builds = dict(s.builds)
            self.info = {key: opening(b) for key, b in self.builds.items()}
            self.enabled.setChecked(s.presets.enabled)
            self.read_title.setChecked(s.presets.read_title)
            self.read_title.setEnabled(s.presets.enabled)
            self.action.setVisible(bool(s.active or s.selected))
            self.action.setText("Disarm" if s.active else "Arm for SC2")
            self.action.setObjectName("flat" if s.active else "primary")
            self.action.style().unpolish(self.action)
            self.action.style().polish(self.action)
            self.key.setText(f"{s.settings.companion_key}   ·   Picker / details")
            self.action.setToolTip(
                "Stop automatic practice"
                if s.active
                else f"Arm {s.get(s.selected).name}"
                if s.selected
                else ""
            )
            base = (
                f"Armed fallback   ·   {s.get(s.active).name}"
                if s.active
                else f"Disarmed   ·   Selected fallback   ·   {s.get(s.selected).name}"
                if s.selected
                else "Disarmed   ·   Add an opening in Library to enable automatic practice"
            )
            if not s.presets.enabled:
                base = "Presets off   ·   " + base
            self.fallback.setText(base)
            self.fallback.setToolTip(base)
        self.fill_backlog()
        self.fill_groups()

    def fill_backlog(self, *_):
        keys = []
        query = self.search.text().casefold().strip()
        for key, b in sorted(
            self.builds.items(), key=lambda p: (not p[1].favorite, p[1].name.casefold())
        ):
            info = self.info[key]
            if self.matchup.currentIndex() and b.matchup != self.matchup.currentText():
                continue
            if self.tag.currentIndex() and info.tag != self.tag.currentText():
                continue
            if (
                query
                not in " ".join(
                    (
                        b.name,
                        b.player,
                        b.map_name,
                        b.matchup,
                        info.title,
                        info.tag,
                        info.original,
                        info.alias,
                        *info.units,
                    )
                ).casefold()
            ):
                continue
            keys.append(key)
        self.fill("", keys, "No matching builds" if self.builds else "Add an opening in Library")

    def fill_groups(self):
        cfg = self.service.presets
        arena = self.arena.currentText()
        text = "Drag builds from Library. ◆ First plays automatically. Drag back to remove. Click for details or right-click for actions."
        if arena != ALL_MAPS:
            text = "Empty lists use All maps. " + text
        self.hint.setText(text)
        self.hint.setToolTip(text)
        for group in GROUPS:
            keys = cfg.entries(arena, group)
            text = "Drop a build here"
            if not keys and arena != ALL_MAPS and (fallback := cfg.entries(ALL_MAPS, group)):
                build = self.builds.get(fallback[0])
                if build:
                    text = f"Using All maps\n{build.name}\n\nDrop here to override"
            elif not keys:
                text += "\n\nUses armed build" if group == DEFAULT else "\n\nUses Default"
            self.fill(group, keys, text)
        self.test.setEnabled(bool(self.builds))

    def fill(self, group, keys, empty):
        view = self.lists[group]
        scroll = view.verticalScrollBar()
        pos = scroll.value()
        with QSignalBlocker(view):
            view.clear()
            for n, key in enumerate(keys):
                if key in self.builds:
                    add_build(
                        view,
                        self.host.pack,
                        key,
                        self.builds[key],
                        self.info[key],
                        first=bool(group and n == 0),
                    )
            view.empty.setText(empty)
            view.empty.setVisible(not view.count())
            self.totals[group].setText(str(view.count()))
            scroll.setValue(pos)

    def transfer(self, key, source, target, at=None):
        """Dragging from Library copies. Reordering and transfers never duplicate an ID."""
        s = self.service
        arena = self.arena.currentText()
        with s.lock:
            if key not in s.builds:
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
        self.refresh()
        if target:
            view = self.lists[target]
            view.setCurrentRow(cfg.entries(arena, target).index(key))
            view.scrollToItem(view.currentItem())

    def open_details(self, key):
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

    def arm_selected(self):
        if self.service.active:
            self.host.control("disarm")
        else:
            self.host.arm()
        self.refresh()

    def test_picker(self):
        self.host.test_picker(self.arena.currentText())
