"""Visual opening-timeline hover popup for Game Plan Build Cards."""

import sqlite3

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QSizePolicy, QStackedWidget

from .browsing.benchmarks import benchmark, short_title
from .browsing.opening_axis import Track, clock, opening_steps
from .browsing.store import BrowseStore
from .model import stamp
from .planning.reference import GAME5_HASH
from .sidebar import OpeningTitle
from .timeline import Timeline
from .widgets import box, row


class OpeningTimelineHover(QFrame):
    """Non-activating floating preview showing an opening's full timeline on hover."""

    def __init__(self, parent):
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.FramelessWindowHint,
        )
        self.setObjectName("openingTimelineHover")
        self.setAccessibleName("Opening timeline preview")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setStyleSheet("""
            QFrame#openingTimelineHover {
                background: #0f1c2b;
                border: 1px solid #4986b5;
                border-radius: 11px;
            }
            QLabel#hoverBadge {
                background: #23203b;
                color: #d6c8ff;
                border: 1px solid #4f467a;
                border-radius: 6px;
                padding: 2px 8px;
                font: 600 12px 'Segoe UI';
            }
            QLabel#hoverTiming {
                background: #2d261a;
                color: #ffd377;
                border: 1px solid #6a5632;
                border-radius: 6px;
                padding: 2px 8px;
                font: 600 12px 'Segoe UI';
            }
        """)
        self._cache = {}
        self.current_key = None

        root = box(self, pad=14, gap=8)
        self.title = OpeningTitle("head")
        self.title.setStyleSheet("font-size: 17px; font-weight: 600; color: #f2f7ff;")
        self.subtitle = OpeningTitle("hint")
        self.subtitle.setStyleSheet("font-size: 13px; color: #b4cbe0;")
        titles = box(None, pad=0, gap=2)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)

        self.badge = QLabel()
        self.badge.setObjectName("hoverBadge")
        self.badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.timing = QLabel()
        self.timing.setObjectName("hoverTiming")
        self.timing.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        header = row(titles, self.badge, self.timing, gap=8)
        header.setStretch(0, 1)
        root.addLayout(header)

        self.stack = QStackedWidget()
        self.track = Track(interactive=False)
        self.timeline = Timeline(overlay=False, fit=True)
        self.timeline.set_ruler(True)
        self.stack.addWidget(self.track)
        self.stack.addWidget(self.timeline)
        root.addWidget(self.stack, 1)

        self.footer = OpeningTitle("hint")
        self.footer.setStyleSheet("font-size: 12px; color: #c4d5e8;")
        root.addWidget(self.footer)

    def clear_cache(self):
        self._cache.clear()

    def _load_recording(self, folder, key, end, *, saved=True, store=None):
        cache_key = (saved, key)
        cached = self._cache.get(cache_key)
        if cached and cached[0] == end:
            return cached[1]
        try:
            recording = (store or BrowseStore(folder)).load(key, saved=saved)
        except (OSError, sqlite3.Error, ValueError, KeyError):
            recording = None
        if recording is not None:
            self._cache[cache_key] = (end, recording)
        return recording

    def _present(self, anchor_rect, cursor_pos, anchor_widget):
        screen = QApplication.screenAt(cursor_pos) or anchor_widget.screen()
        bounds = screen.availableGeometry().adjusted(12, 12, -12, -12)
        width = min(max(820, round(bounds.width() * 0.54)), 1120, bounds.width())
        track_h = min(300, max(220, round(bounds.height() * 0.30)))
        height = min(track_h + 104, bounds.height())

        x = anchor_rect.right() + 12
        if x + width > bounds.right():
            x = anchor_rect.left() - width - 12
        if x < bounds.left():
            x = cursor_pos.x() + 18
            if x + width > bounds.right():
                x = cursor_pos.x() - width - 18
        x = max(bounds.left(), min(x, bounds.right() - width + 1))
        y = max(bounds.top(), min(anchor_rect.top(), bounds.bottom() - height + 1))

        self.setGeometry(x, y, width, height)
        self.show()
        self.raise_()
        if self.stack.currentIndex() == 0:
            self.track.reflow()
            self.track.update()
        else:
            self.timeline.reflow()
            self.timeline.update()

    def show_for_card(
        self,
        card,
        anchor_rect,
        cursor_pos,
        *,
        folder,
        saved,
        art,
        anchor_widget,
        store=None,
    ):
        if card is None or not anchor_widget.isVisible():
            self.dismiss()
            return
        recording = self._load_recording(folder, card.id, card.end, saved=saved, store=store)
        if recording is None:
            self.dismiss()
            return
        point = benchmark(card)
        self.current_key = card.id
        self.title.setText(getattr(card, "name", "") or short_title(card))
        meta = "  ·  ".join(
            filter(
                None,
                (
                    f"{card.player} vs {card.opponent}",
                    card.matchup,
                    card.map_name.removesuffix(" LE") if card.map_name else "",
                ),
            )
        )
        self.subtitle.setText(meta)
        self.badge.setText(card.badge or "Opening")
        self.badge.setVisible(bool(card.badge))
        self.timing.setText(f"{point.label} {clock(point.frame)}  ·  0:00 – {clock(card.end)}")
        self.timing.setVisible(True)
        self.footer.setText(getattr(point, "details", "") or point.hint)
        self.stack.setCurrentIndex(0)
        self.track.setRange(0, card.end)
        self.track.load(
            opening_steps(recording),
            art,
            point.frame,
            (),
            reviewed_orders=(card.origin, card.pid) == (GAME5_HASH, 2),
            research=card.research,
        )
        self._present(anchor_rect, cursor_pos, anchor_widget)

    def show_for(self, key, record, anchor_rect, cursor_pos, *, page):
        if key is None or record is None or not page.isVisible():
            self.dismiss()
            return

        if isinstance(key, str):
            card = page.builds.get(key)
            if card is None:
                self.dismiss()
                return
            recording = self._load_recording(page.service.folder, key, card.end)
            if recording is None:
                self.dismiss()
                return
            self.current_key = key
            self.title.setText(record.title)
            meta = "  ·  ".join(
                filter(
                    None,
                    (
                        f"{card.player} vs {card.opponent}",
                        card.matchup,
                        card.map_name.removesuffix(" LE") if card.map_name else "",
                    ),
                )
            )
            self.subtitle.setText(meta)
            self.badge.setText(card.badge or "Opening")
            self.badge.setVisible(bool(card.badge))
            self.timing.setText(
                f"{record.point.label} {clock(record.point.frame)}  ·  0:00 – {clock(card.end)}"
            )
            self.timing.setVisible(True)
            self.footer.setText(record.point.details)
            self.stack.setCurrentIndex(0)
            self.track.setRange(0, card.end)
            self.track.load(
                opening_steps(recording),
                page.art,
                record.point.frame,
                (),
                reviewed_orders=(card.origin, card.pid) == (GAME5_HASH, 2),
                research=card.research,
            )
        else:
            build = page.service.builds.get(key)
            if build is None:
                self.dismiss()
                return
            self.current_key = key
            self.title.setText(build.name)
            meta = "  ·  ".join(
                filter(
                    None,
                    (
                        build.player,
                        build.matchup,
                        build.map_name.removesuffix(" LE") if build.map_name else "",
                    ),
                )
            )
            self.subtitle.setText(meta)
            tag = page.info[key].tag if key in page.info else ""
            self.badge.setText(tag)
            self.badge.setVisible(bool(tag))
            self.timing.setText(f"Cutoff {stamp(build.cutoff)}")
            self.timing.setVisible(True)
            self.footer.setText(record.point.details if record.point else "")
            self.stack.setCurrentIndex(1)
            self.timeline.load(build, page.host.pack, page.service.settings, practice=True)
            self.timeline.set_zoom(1.0, force_fit=True)

        self._present(anchor_rect, cursor_pos, page)

    def dismiss(self):
        self.current_key = None
        if self.isVisible():
            self.hide()
