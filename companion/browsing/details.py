"""One selected match or one player's recording. Never change the practice selection."""

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QWidget,
)

from ..opponents.sources import ReplayUnavailable
from ..opponents.tickets import MapUnavailable
from ..play import client
from ..play.replay_viewer import ClientDownloadRequired, parse_build, unsupported
from ..play.ticket_art import map_name
from ..sidebar import OpeningTitle
from ..vod_ui import activate_link, video_icon
from ..widgets import box, button, label, row, set_badge
from . import match_data
from .benchmarks import explain, facts, label_evidence, short_title
from .comparison import Comparison
from .engagements.presentation import ROLES, STYLES, exact, sections
from .preview import ReplayPreview
from .replay_map import ReplayMap
from .review_bar import ReviewBar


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


class OrderEvidence(QDialog):
    """Long selections and multiple stages must fit even on a small display."""

    def __init__(self, parent, recording):
        super().__init__(parent)
        self.setWindowTitle("Opening evidence")
        c = recording.card
        e = c.engagement
        root = box(self, pad=16)
        title = label(f"{c.player} vs {c.opponent}  ·  {c.matchup}", "brand", True)
        role = label()
        set_badge(role, e.encounter, styles=ROLES)
        root.addLayout(row(title, None, label("Engagement", "hint"), role))
        root.addWidget(label(ROLES[e.encounter][2], "hint", True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        body = box(content, gap=5)
        for heading, lines in (*sections(c), ("Build label", [label_evidence(recording)])):
            body.addSpacing(6)
            body.addWidget(label(heading, "good"))
            text = label("\n".join(lines), wrap=True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            body.addWidget(text)
        body.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)
        summary = label(f"{e.order.total} selected at {exact(e.order.frame)}", "head")
        root.addLayout(row(summary, None, button("Close", self.accept)))
        screen = parent.screen().availableGeometry()
        self.resize(min(760, screen.width() - 48), min(710, screen.height() - 84))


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
        self._pending_map = None
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.title = OpeningTitle("title")
        self.badge = label()
        self.info = button("ⓘ", self.explain, "flat", tip="How this opening was identified")
        self.info.setStyleSheet("padding:0 3px;")
        self.info.setFixedWidth(25)
        self.subtitle = OpeningTitle("hint")
        self.second_side = OpeningTitle("hint")
        self.second_side.hide()
        self.videos = Videos()
        self.command = button("", view.save, "primary")
        self.back = button("View replay", view.view_replay)
        self.viewer = view.host.replay_viewer
        self.watch = button("Watch in SC2", self.watch_replay)
        self.viewer.changed.connect(self.update_watch)
        self.viewer.failed.connect(self.watch_failed)
        self.favorite = button("☆", view.favorite, tip="Toggle favorite")
        self.more = button("•••", self.menu, tip="Ticket options and video links")
        for control in (self.command, self.back, self.watch, self.favorite, self.more):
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
            self.back,
            self.watch,
            self.command,
            self.favorite,
            self.more,
            gap=6,
        )
        self.actions.setStretch(0, 1)
        captions = box(gap=0)
        captions.addWidget(self.subtitle)
        captions.addWidget(self.second_side)
        self.meta = row(captions, self.videos)
        self.meta.setStretch(0, 1)
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.comparison = Comparison(view.host.service.folder)
        self.comparison.opening.connect(view.view_opening)
        self.replay_map = ReplayMap(view, self.comparison.axis)
        self.review = ReviewBar(self.comparison.axis, self.replay_map.scrub)
        self.preview = ReplayPreview(
            view.host.service.folder,
            "saved" if view.saved else "discover",
            later_order=view.view_order,
        )
        self.stack.addWidget(self.comparison)
        self.stack.addWidget(self.preview)
        self.stack.addWidget(self.replay_map)
        self.notice = QFrame()
        self.notice.setObjectName("previewSection")
        inside = box(self.notice, pad=6, gap=5, h=True)
        self.warning = OpeningTitle("warn")
        self.locate = button("Locate replay…", view.relink)
        self.locate_map = button("Locate map…", self.choose_map)
        inside.addWidget(self.warning, 1)
        inside.addWidget(self.locate)
        inside.addWidget(self.locate_map)
        self.notice.hide()
        root = box(self, gap=7)
        root.addLayout(self.actions)
        root.addLayout(self.meta)
        root.addWidget(self.notice)
        root.addWidget(self.review)
        root.addWidget(self.stack, 1)

    def message(self, warning="", *, relink=False, map_needed=False):
        self.warning.setText(warning)
        self.warning.setToolTip(warning)
        self.locate.setVisible(relink)
        self.locate_map.setVisible(map_needed)
        self.notice.setVisible(bool(warning))

    def update_watch(self):
        if not self.item:
            return
        card = self.item.card
        active = self.viewer.current
        caption = "Watch in SC2"
        tip = "Watch both players from the start in the offline StarCraft II client."
        reason = unsupported(card.version) or self.data.warning
        build = parse_build(card.version)
        if not reason and build and build != client.SUPPORTED_BUILD:
            tip = f"Watch both players from the start in StarCraft II (requires build {build})."
        if active and active.origin == card.origin:
            caption = (
                "Stop replay"
                if self.viewer.started_playback
                else "Cancel download"
                if self.viewer.is_downloading
                else "Cancel launch"
            )
            tip = "Close the SC2 client opened for this replay."
            reason = "Closing SC2…" if self.viewer.stop_requested.is_set() else ""
        elif active:
            reason = f"SC2 is showing {active.player} vs {active.opponent}. Close it to switch."
        self.watch.setText(caption)
        self.watch.setEnabled(not reason)
        self.watch.setToolTip(reason or tip)
        self.watch.setAccessibleDescription(reason or tip)

    def confirm_download(self, version: str, build: int) -> bool:
        label_text = version or f"build {build}"
        reply = QMessageBox.question(
            self,
            "Download StarCraft II client?",
            f"This replay was recorded on StarCraft II {label_text}, which isn't installed locally.\n\n"
            "Download the matching StarCraft II client and game data from Battle.net to watch this replay? "
            "Each client binary uses roughly ~110 MB (plus patch data) and can be removed later in Settings → App & updates.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        return reply == QMessageBox.StandardButton.Yes

    def watch_replay(self, selected=None, *, allow_download=False):
        if self.viewer.current:
            self.viewer.stop()
            return
        card = self.item.card
        build = parse_build(card.version)
        if (
            not allow_download
            and build
            and build != client.SUPPORTED_BUILD
            and not client.has_build(build)
        ):
            if not self.confirm_download(card.version, build):
                return
            allow_download = True
        self._pending_map = selected
        self.replay_map.pause()
        self.message()
        source = self.data.match.source if self.data.match else None
        self.viewer.begin(
            card,
            self.view.store,
            self.view.archive,
            source,
            selected,
            allow_download=allow_download,
        )

    def watch_failed(self, origin, error):
        if not self.isVisible() or not self.item or self.item.card.origin != origin:
            return
        if isinstance(error, ClientDownloadRequired):
            if self.confirm_download(error.version, error.base_build):
                self.watch_replay(self._pending_map, allow_download=True)
            return
        reason = str(error)[:250] or "SC2 could not open this replay."
        self.message(
            reason,
            map_needed=isinstance(error, MapUnavailable),
            relink=isinstance(error, ReplayUnavailable),
        )

    def choose_map(self):
        item = self.item
        path, _ = QFileDialog.getOpenFileName(
            self, "Original map edition", "", "StarCraft II maps (*.SC2Map *.s2ma)"
        )
        if path and self.item is item and not self.viewer.current:
            self.watch_replay(Path(path))

    def explain(self):
        from PySide6.QtWidgets import QMessageBox

        if self.data:
            recording = self.data.recording
            if recording.card.engagement:
                dialog = OrderEvidence(self, recording)
                dialog.exec()
                dialog.deleteLater()
            else:
                QMessageBox.information(self, "Opening evidence", explain(recording))

    def menu(self):
        menu = QMenu(self)
        if self.item.card.practice_match:
            remove = menu.addAction("Remove from practice history…")
            if menu.exec(self.more.mapToGlobal(self.more.rect().bottomLeft())) == remove:
                self.view.remove()
            menu.deleteLater()
            return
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
        review = item.review if item.replay and saved and c.practice_match else None
        self.back.setVisible(not item.replay)
        self.update_watch()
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
        subtitle = facts(c)
        if c.practice_match:
            subtitle += "   ·   Practice history" if saved else "   ·   Preview • Not saved"
            self.command.setText("Keep in history")
        self.subtitle.setText(subtitle)
        tip = subtitle + ("   ·   " + c.version if c.version else "")
        self.subtitle.setToolTip(f"{review.title}\n{tip}" if review else tip)
        self.message(detail.warning, relink=bool(detail.warning))
        if self.view.saved and not member and not c.practice_match:
            self.message("Preview from Play. Save this replay to keep it in Library.")
        if item.replay:
            match = detail.match
            self.title.setText(f"{c.player} vs {c.opponent}")
            winner = next((r.card.player for r in match.pair if r.card.pid == match.winner), "")
            if review:
                self.title.setText(f"{map_name(c.map_name)} {review.trial} · Bots")
                winner = next((s.race for s in review.sides if s.pid == match.winner), "")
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
            set_badge(self.badge, c.badge, styles=STYLES)
            self.info.setToolTip(explain(detail.recording))
            self.stack.setCurrentWidget(self.preview)
            self.preview.load(detail.recording, art[c.race], detail.timeline)
        self.review.bind(review)
        self.title.setToolTip(review.title if review else self.title.text())
        self.title.setAccessibleName(self.title.toolTip())
        self.fit()

    def fit(self):
        if not self.item:
            return
        compact = self.width() < 680
        below = self.item.replay and self.width() < 930
        review = self.item.review if self.in_library and self.view.saved else None
        self.second_side.setVisible(bool(review and below))
        if review:
            left, right = review.sides
            caption = f"{left.label}     vs     {right.label}"
            if review.variant:
                caption = f"{review.variant}   ·   {caption}"
            self.subtitle.setText(left.label if below else caption)
            self.second_side.setText(right.label)
            self.second_side.setToolTip(self.subtitle.toolTip())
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
        self.videos.fit(self.width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()
