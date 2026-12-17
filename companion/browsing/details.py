"""One selected match or one player's recording. Never change the practice selection."""

from dataclasses import dataclass

from PySide6.QtWidgets import QFrame, QMenu, QSizePolicy, QStackedWidget, QWidget

from ..sidebar import OpeningTitle
from ..vod_ui import activate_link, video_icon
from ..widgets import box, button, label, row, set_badge
from . import match_data
from .benchmarks import explain, facts, short_title
from .comparison import Comparison
from .preview import ReplayPreview
from .replay_map import ReplayMap


@dataclass(frozen=True)
class Detail:
    recording: object
    timeline: object = None
    match: object = None
    warning: str = ""


def resolve(store, archive, ticket, *, saved, match=None):
    """Blocking lookup. Archived snapshots take precedence over a stale source location."""
    c = ticket.card
    if not ticket.replay and saved:
        recording = store.load(c.id, saved=True)
        try:
            history = store.evidence(c.id)
        except ValueError:
            history = None
        if history is not None:
            return Detail(recording, history, match)
    else:
        recording = None
    if match is None:
        try:
            match = match_data.load_match(store, archive, c)
        except (ValueError, OSError) as exc:
            if ticket.replay:
                raise
            if recording is None:
                recording = store.load(c.id)
            return Detail(recording, warning=str(exc))
    rec, track = match.side(c.id)
    return Detail(recording or rec, track, match)


class Videos(QWidget):
    def __init__(self):
        super().__init__()
        self.layout_ = box(self, h=True, gap=2)
        self.title = label("Watch VOD", "hint")
        self.layout_.addWidget(self.title)
        self.controls = []

    def load(self, links):
        for control in self.controls:
            self.layout_.removeWidget(control)
            control.hide()
            control.deleteLater()
        self.controls = []
        for link in sorted(links, key=lambda v: v.platform == "SC2Links"):
            control = button(link.platform, style="flat", tip=link.label)
            control.setIcon(video_icon(link.platform))
            control.setStyleSheet("padding:1px 5px;")
            control.setAccessibleName(link.platform + " · " + link.label)
            control.clicked.connect(
                lambda checked=False, b=control, video=link: activate_link(
                    self, video, b.mapToGlobal(b.rect().bottomLeft())
                )
            )
            self.controls.append(control)
            self.layout_.addWidget(control)
        self.setVisible(bool(links))

    def fit(self, width):
        self.title.setVisible(width >= 520)
        for control in self.controls:
            control.setText(control.accessibleName().split(" · ")[0] if width >= 775 else "")


class Details(QWidget):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.data = None
        self.item = None
        self.in_library = False
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.title = OpeningTitle("title")
        self.badge = label()
        self.info = button("ⓘ", self.explain, "flat", tip="How this opening was identified")
        self.info.setStyleSheet("padding:0 3px;")
        self.info.setFixedWidth(25)
        self.subtitle = OpeningTitle("hint")
        self.videos = Videos()
        self.command = button("", view.save, "primary")
        self.review = button("Review / Edit", view.review)
        self.back = button("View replay", view.view_replay)
        self.favorite = button("☆", view.favorite, tip="Toggle favorite")
        self.more = button("•••", self.menu, tip="Ticket options and video links")
        for control in (self.command, self.review, self.back, self.favorite, self.more):
            control.setStyleSheet("padding:6px 9px;")
        self.switcher = QFrame()
        self.switcher.setStyleSheet("""
            QFrame {background:#0b141f;border:1px solid #293849;border-radius:9px;}
            QPushButton {border:none;border-radius:6px;background:transparent;
                color:#b0c1d5;padding:5px 15px;font:600 14px 'Segoe UI';}
            QPushButton:hover {background:#192c3d;}
            QPushButton:checked {background:#1b403f;color:#83efd7;}
            QPushButton:focus {border:1px solid #76dfd0;}
        """)
        tabs = box(self.switcher, pad=3, gap=2, h=True)
        self.overview_button = button("Overview", lambda: self.choose(False))
        self.map_button = button("Replay map", lambda: self.choose(True))
        for control in self.overview_button, self.map_button:
            control.setCheckable(True)
            control.setAutoExclusive(True)
            tabs.addWidget(control)
        self.actions = row(
            self.title,
            self.switcher,
            None,
            self.badge,
            self.info,
            self.review,
            self.back,
            self.command,
            self.favorite,
            self.more,
            gap=6,
        )
        self.actions.setStretch(0, 1)
        self.meta = row(self.subtitle, self.videos)
        self.meta.setStretch(0, 1)
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.comparison = Comparison()
        self.comparison.opening.connect(view.view_opening)
        self.replay_map = ReplayMap(view, self.comparison.axis)
        self.preview = ReplayPreview(
            view.host.service.folder, "saved" if view.saved else "discover"
        )
        self.stack.addWidget(self.comparison)
        self.stack.addWidget(self.preview)
        self.stack.addWidget(self.replay_map)
        self.notice = QFrame()
        self.notice.setObjectName("previewSection")
        inside = box(self.notice, pad=6, gap=5, h=True)
        self.warning = OpeningTitle("warn")
        self.locate = button("Locate replay…", view.relink)
        inside.addWidget(self.warning, 1)
        inside.addWidget(self.locate)
        self.notice.hide()
        root = box(self, gap=7)
        root.addLayout(self.actions)
        root.addLayout(self.meta)
        root.addWidget(self.notice)
        root.addWidget(self.stack, 1)

    def message(self, warning="", *, relink=False):
        self.warning.setText(warning)
        self.warning.setToolTip(warning)
        self.locate.setVisible(relink)
        self.notice.setVisible(bool(warning))

    def explain(self):
        from PySide6.QtWidgets import QMessageBox

        if self.data:
            QMessageBox.information(self, "Opening evidence", explain(self.data.recording))

    def menu(self):
        menu = QMenu(self)
        saved = self.view.saved and self.in_library
        rename = menu.addAction("Rename opening…") if saved and not self.item.replay else None
        video = menu.addAction("Edit video link…" if self.item.links else "Add video link…")
        remove = menu.addAction("Remove from Library…") if saved else None
        choice = menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))
        menu.deleteLater()
        if choice and choice == rename:
            self.view.rename()
        elif choice == video:
            card = self.item.card
            if self.view.host.edit_video(card, origin=card.origin):
                self.view.waiting = (self.item.key, self.data.match)
                self.view.reload()
        elif choice and choice == remove:
            self.view.remove()

    def choose(self, show_map):
        self.view.host.show_replay_map = show_map
        if show_map:
            self.map_button.setChecked(True)
            self.replay_map.bind(self.data.match, self.view.art)
            self.stack.setCurrentWidget(self.replay_map)
            if self.map_button.hasFocus():
                self.replay_map.camera.setFocus()
        else:
            self.overview_button.setChecked(True)
            self.stack.setCurrentWidget(self.comparison)

    def load(self, item, detail, art, member, position=None):
        self.data, self.item, self.in_library = detail, item, member
        c = detail.recording.card
        saved = self.view.saved and member
        self.review.setVisible(not item.replay and saved and c.race == "Terran")
        self.back.setVisible(not item.replay)
        self.command.setVisible(not saved)
        self.command.setEnabled(True)
        self.command.setText(
            "Open in Library" if member else "Save replay" if item.replay else "Save opening"
        )
        self.more.setVisible(saved or not self.view.saved)
        self.favorite.setVisible(saved and not item.replay)
        self.favorite.setText("★" if c.favorite else "☆")
        self.info.setVisible(not item.replay)
        self.switcher.setVisible(item.replay)
        self.videos.load(item.links)
        self.subtitle.setText(facts(c))
        self.subtitle.setToolTip(facts(c) + ("   ·   " + c.version if c.version else ""))
        self.message(detail.warning, relink=bool(detail.warning))
        if self.view.saved and not member:
            self.message("Preview from Play. Save this replay to keep it in Library.")
        if item.replay:
            match = detail.match
            self.title.setText(f"{c.player} vs {c.opponent}")
            winner = next((r.card.player for r in match.pair if r.card.pid == match.winner), "")
            outcome = f"{winner} won" if winner else "Result unavailable"
            self.badge.setText(outcome)
            self.badge.setMinimumHeight(27)
            self.badge.setMaximumHeight(36)
            self.badge.setToolTip(outcome)
            self.badge.setStyleSheet(
                "background:#362d1b;border:1px solid #6f5630;border-radius:6px;color:#ffce7b;font-weight:600;padding:4px 11px;"
            )
            self.comparison.load(match, art, position)
            self.choose(getattr(self.view.host, "show_replay_map", False))
        else:
            self.title.setText(f"{c.player} · {short_title(c)} vs {c.opponent}")
            self.badge.setStyleSheet("")
            set_badge(self.badge, c.tag)
            self.info.setToolTip(explain(detail.recording))
            self.stack.setCurrentWidget(self.preview)
            self.preview.load(detail.recording, art[c.race], detail.timeline)
        self.title.setToolTip(self.title.text())
        self.fit()

    def fit(self):
        if not self.item:
            return
        compact = self.width() < 680
        below = self.item.replay and self.width() < 810
        if below != (self.meta.indexOf(self.switcher) >= 0):
            if below:
                self.actions.removeWidget(self.switcher)
                self.meta.insertWidget(1, self.switcher)
            else:
                self.meta.removeWidget(self.switcher)
                self.actions.insertWidget(1, self.switcher)
        self.actions.setStretch(0, 26)
        if not below:
            self.actions.setStretch(2, 15 if self.item.replay else 0)
        else:
            self.actions.setStretch(1, 0)
        self.title.setStyleSheet("font:600 17px 'Segoe UI';" if compact else "")
        self.badge.setVisible(bool(self.badge.text()) and (self.item.replay or not compact))
        self.info.setVisible(not self.item.replay and not compact)
        self.back.setText("Replay" if compact else "View replay")
        self.review.setText("Edit" if compact else "Review / Edit")
        self.videos.fit(self.width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()
