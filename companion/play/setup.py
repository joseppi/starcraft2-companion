"""The two setup layouts. Both report choices to the same practice controller."""

from PySide6.QtCore import QRect, QSignalBlocker, Qt, QTime, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFrame,
    QPushButton,
    QSizePolicy,
    QTimeEdit,
    QToolTip,
    QWidget,
)

from companion.artwork import GOLD
from companion.browsing.engagements.presentation import STYLES
from companion.map_depot import LADDER
from companion.map_hover import MapButton
from companion.model import stamp
from companion.opponents.tracker import FPS
from companion.sidebar import OpeningTitle
from companion.widgets import art_scale, box, button, card, combo, label, row, set_badge

from .bot_runtime import EXPERIMENTAL_DISCLAIMER
from .choices import Slot, Tray, tooltip
from .client import LEVELS, RACES, MatchSpec
from .map_guide import RouteSummary
from .map_mode import MapMode
from .ticket_art import ACCENT, COLORS, ArmyStrip, by_time, map_name, replay_time, symbol


def experimental_pill():
    pill = label("EXPERIMENTAL")
    pill.setObjectName("experimentalPill")
    pill.setStyleSheet(
        "background:#3b2d18; color:#ffcb84; border:1px solid #805933;"
        " border-radius:4px; padding:1px 6px; font-size:10px; font-weight:700;"
    )
    pill.setToolTip(EXPERIMENTAL_DISCLAIMER)
    return pill


def flat(text, action=None):
    control = button(text, action, "flat")
    control.setStyleSheet("""
        QPushButton#flat {color:#81e8d5; padding:3px 5px;}
        QPushButton#flat:hover, QPushButton#flat:focus {background:#203c46; border-color:#417d80;}
        QPushButton#flat:disabled {color:#70839a;}
    """)
    return control


def segmented(*buttons, compact=False):
    frame = QFrame()
    frame.setObjectName("playModes")
    frame.setStyleSheet(
        """
        QFrame#playModes {background:#111c2a;border:1px solid #2e425a;border-radius:8px;}
        QPushButton {border-color:transparent;background:transparent;color:#bfd0e3;padding:4px 10px;}
        QPushButton:checked {background:#1b403f;border-color:#427f7c;color:#8ff6df;}
        QPushButton:hover,QPushButton:focus {border-color:#75cecb;}
    """
        + ("QPushButton {padding:3px 6px;}" if compact else "")
    )
    group = QButtonGroup(frame)
    layout = box(frame, 4, 2, h=True)
    for control in buttons:
        control.setCheckable(True)
        group.addButton(control)
        layout.addWidget(control)
    return frame


def divider():
    line = QFrame()
    line.setObjectName("line")
    line.setFixedHeight(1)
    return line


def participant(side):
    return f"{side.player} · {side.race}" if side else "Choose an opening"


class BotInfo(QPushButton):
    def __init__(self):
        super().__init__("Companion Bot  ⓘ")
        self.setAccessibleName("Companion Bot")
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_text(None)

    def update_text(self, side):
        name = side.player if side else "the selected player"
        text = (
            f"A custom bot designed to reproduce {name}’s opening from this replay. "
            "After the opening, it continues playing on its own."
        )
        self.setToolTip(text)
        self.setAccessibleDescription(text)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        ):
            self.explain()

    def focusOutEvent(self, event):
        QToolTip.hideText()
        super().focusOutEvent(event)

    def explain(self):
        QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), self.toolTip(), self)


class Duration(QWidget):
    changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.setStyleSheet("Duration {background:transparent;}")
        self.end = QTimeEdit()
        self.end.setDisplayFormat("m:ss")
        self.end.setAccessibleName("Companion Bot opening duration")
        self.end.setToolTip("Change how long Companion Bot follows this opening.")
        self.end.setMinimumWidth(64)
        self.end.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.end.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.end.setStyleSheet("""
            QTimeEdit {font-weight:600; color:#e7fbff; background:#192536;
              border-radius:6px; border:1px solid #3c526a; padding:4px;}
            QTimeEdit:focus {border-color:#69e3cb;}
            QTimeEdit::up-button,QTimeEdit::down-button {width:0;border:none;margin:0;}
        """)
        self.value = 0
        self.end.editingFinished.connect(self.accept)
        box(self, gap=6, h=True).addLayout(row(label("Opening", "hint"), self.end, gap=6))
        self.hide()

    def accept(self):
        seconds = QTime(0, 0).secsTo(self.end.time())
        if self.isVisible() and seconds != self.value:
            self.changed.emit(seconds)

    def bind(self, side, seconds):
        self.setVisible(bool(side and side.adjustable))
        if side and side.adjustable:
            self.value = seconds
            with QSignalBlocker(self.end):
                self.end.setTimeRange(QTime(0, 0, 1), QTime(0, 0).addSecs(side.maximum))
                self.end.setTime(QTime(0, 0).addSecs(seconds))
            self.end.setToolTip(
                f"Follow {side.player}’s opening through this time. "
                f"Default {stamp(side.duration)} · Maximum {stamp(side.maximum)}"
            )


class MapFacts(OpeningTitle):
    """Keep the map dimensions ahead of optional landmarks in narrow panels."""

    def fitted(self):
        body = self.text()
        while "  ·  " in body and self.fontMetrics().horizontalAdvance(body) > self.width():
            body = body.rsplit("  ·  ", 1)[0]
        return self.font(), body


class Terrain(MapButton):
    def __init__(self):
        super().__init__()
        self.image = None
        self.guide = None
        self.setMinimumSize(85, 65)
        self.feedback = box(self, gap=0)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet("background:transparent;")

    def map_rect(self):
        if self.image is None or self.image.isNull() or self.feedback.count():
            return QRect()
        rect = self.rect()
        rect.setSize(self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio))
        rect.moveCenter(self.rect().center())
        return rect

    def open_map(self):
        if not self.map_rect().isEmpty():
            from companion.map_board import open_board

            open_board(self, self.accessibleName() or "Map", self.image, guide=self.guide)

    def paintEvent(self, event):
        rect = self.map_rect()
        if not rect.isEmpty():
            with QPainter(self) as painter:
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawImage(rect, self.image)
                if self.guide:
                    self.guide.paint_routes(painter, rect)


class LaunchPanel(QFrame):
    def __init__(self, *, replay=False):
        super().__init__()
        self.setObjectName("card")
        self.start = button("Start practice", style="primary")
        self.start.setIcon(symbol("play", "#102729"))
        self.start.setMinimumHeight(40)
        self.watch = button("Watch bots")
        self.watch.setIcon(symbol("watch"))
        self.watch.setMinimumHeight(40)
        self.watch.setEnabled(False)
        self.watch_badge = experimental_pill()
        self.watch_badge.hide()
        watch_box = row(self.watch, self.watch_badge, gap=4)
        watch_box.setStretch(0, 1)
        self.actions = row(self.start, watch_box, gap=7)
        for i, control in enumerate((self.start, watch_box)):
            if i == 0:
                control.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            self.actions.setStretch(i, 1)
        self.terrain = Terrain()
        self.size_note = label("", "hint") if replay else MapFacts("hint")
        self.compatibility = label("", "good")
        self.compatibility.setStyleSheet("font-weight:600;color:#97e7d8;")
        self.compatibility.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.duration = Duration()
        self.verification = label()
        if replay:
            layout = box(self, 12, 16, h=True)
            layout.addWidget(self.terrain, 35)
            details = box(gap=5)
            self.map = OpeningTitle("head")
            top = row(self.map, self.compatibility)
            top.setStretch(0, 1)
            details.addLayout(top)
            details.addWidget(divider())
            self.human = label()
            self.human_title = label("Your overlay", "hint")
            self.bot = label()
            self.info = BotInfo()
            self.info.setStyleSheet(
                "text-align:left;background:transparent;border:0;padding:0;color:#c4d7ed;"
            )
            self.info.clicked.connect(self.info.explain)
            details.addLayout(row(self.human_title, None, self.human, gap=3))
            details.addLayout(row(self.info, None, self.bot, gap=3))
            details.addLayout(row(self.verification, None, self.duration, gap=4))
            details.addLayout(self.actions)
            layout.addLayout(details, 65)
        else:
            body = box(self, 13, 9)
            self.arena = combo(list(LADDER))
            self.arena.setAccessibleName("Built-in AI map")
            self.arena.setCurrentText(MatchSpec.arena)
            self.arena.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            self.mode = MapMode()
            self.fixed = OpeningTitle("head")
            self.fixed.hide()
            self.random = flat("Random map")
            self.random.setIcon(symbol("random", ACCENT))
            self.random.setAccessibleName("Random compatible map")
            body.addWidget(self.arena)
            body.addWidget(self.mode)
            body.addWidget(self.fixed)
            body.addWidget(self.terrain, 1)
            facts = row(self.size_note, self.random, gap=2)
            facts.setStretch(0, 1)
            body.addLayout(facts)
            self.main_route = button("Main to main")
            self.expansions = button("Expansions")
            controls = segmented(self.main_route, self.expansions, compact=True)
            self.main_route.setChecked(True)
            self.terrain.guide = RouteSummary(
                self.terrain, controls, self.main_route, self.expansions
            )
            body.addWidget(controls)
            body.addWidget(self.terrain.guide)
            body.addWidget(self.compatibility)
            body.addLayout(self.actions)
            self.mode.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.terrain.guide:
            self.terrain.guide.fit()
            compact = self.height() < 560
            self.layout().setSpacing(4 if compact else 9)
            margin = 8 if compact else 13
            self.layout().setContentsMargins(margin, margin, margin, margin)
        needed = max(self.start.sizeHint().width(), self.watch.sizeHint().width())
        vertical = self.actions.geometry().width() < 2 * needed + self.actions.spacing()
        self.actions.setDirection(
            QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight
        )

    def set_status(self, status, note=""):
        self.verification.setText(status)
        self.verification.setToolTip(note)
        color = "#ffcb84" if status.startswith("Experimental") else ACCENT
        self.verification.setStyleSheet(f"font-weight:600; color:{color};")


class CustomPane(QWidget):
    def __init__(self):
        super().__init__()
        self.library = Tray()
        self.enemies = Tray(opponent=True)
        self.you = Slot(self.library.list, "Your opening")
        self.enemy = Slot(self.enemies.list, "Opponent")
        self.panel = LaunchPanel()
        self.bot = BotInfo()
        self.experimental_badge = experimental_pill()
        self.builtin = button("Built-in AI")
        self.swap = flat("Swap sides")
        self.swap.setIcon(symbol("swap", ACCENT))
        self.swap.setAccessibleName("Swap sides")
        body = box(self, gap=9)
        top = box(gap=16, h=True)
        top.addLayout(row(label("Your opening", "head"), None), 34)
        top.addLayout(row(None, self.swap, None), 29)
        self.enemy_label = label("Opponent", "head")
        top.addLayout(
            row(
                self.enemy_label,
                self.experimental_badge,
                None,
                segmented(self.bot, self.builtin, compact=True),
                gap=4,
            ),
            34,
        )
        self.builtin.setChecked(True)
        self.columns = box(gap=14, h=True)
        left = box(gap=10)
        right = box(gap=10)
        left.addWidget(self.you)
        left.addWidget(self.library, 1)
        right.addWidget(self.enemy)
        right.addWidget(self.enemies, 1)
        self.options, options = card(15, 9)
        options.addWidget(label("Built-in AI", "head"))
        options.addWidget(label("StarCraft II chooses the opponent’s opening.", "hint", True))
        self.level = combo(list(LEVELS))
        self.race = combo(list(RACES))
        for title, control in (("AI race", self.race), ("Difficulty", self.level)):
            control.setAccessibleName(title)
            options.addWidget(label(title))
            options.addWidget(control)
        options.addStretch()
        right.addWidget(self.options, 1)
        self.columns.addLayout(left, 34)
        self.columns.addWidget(self.panel, 29)
        self.columns.addLayout(right, 34)
        body.addLayout(top)
        self.experimental_banner = label(EXPERIMENTAL_DISCLAIMER, "hint", True)
        self.experimental_banner.setStyleSheet("color:#ffcb84;")
        body.addWidget(self.experimental_banner)
        body.addLayout(self.columns, 1)
        body.addWidget(divider())
        self.human = OpeningTitle("")
        self.opponent = OpeningTitle("")
        self.human_label = label("Your overlay", "hint")
        self.import_button = flat("Prepare opening…")
        self.import_button.setToolTip("Prepare an opponent from a tournament pack or replay file.")
        footer = row(
            self.human_label,
            self.human,
            self.import_button,
            self.panel.duration,
            label("Opponent", "hint"),
            self.opponent,
            self.panel.verification,
            gap=9,
        )
        footer.setStretch(1, 1)
        footer.setStretch(5, 1)
        body.addLayout(footer)
        self.builtin.toggled.connect(self.ai)
        self.ai(True)

    def ai(self, enabled):
        self.options.setVisible(enabled)
        self.enemy.setVisible(not enabled)
        self.enemies.setVisible(not enabled)
        self.panel.arena.setVisible(enabled)
        self.panel.mode.setVisible(not enabled)
        self.panel.fixed.hide()
        self.swap.setVisible(not enabled)
        self.import_button.setVisible(not enabled)
        self.experimental_banner.setVisible(not enabled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        height = min(round(170 * art_scale(self)), max(127, round(self.height() * 0.215)))
        for slot in (self.you, self.enemy):
            slot.setFixedHeight(height)
        # The compact mode buttons must still fit beside the Opponent heading.
        roomy = self.width() >= 1350
        if roomy != getattr(self, "_roomy", None):
            self._roomy = roomy
            for control in (self.bot, self.builtin):
                control.setStyleSheet("" if roomy else "font-size:12px;")
        self.columns.setSpacing(9 if self.width() < 950 else 16)
        self.enemy_label.setVisible(self.width() >= 900)

    def bind(self, state, art, summary, bot_detail, note):
        match = state.custom
        human, bot = match.human, match.bot
        self.you.bind(human, art, summary)
        self.enemy.bind(bot, art, bot_detail, note)
        self.bot.update_text(bot)
        self.swap.setEnabled(match.swappable)
        self.swap.setToolTip(
            "Exchange the human and bot openings."
            if match.swappable
            else "Both sides need replay openings to swap."
        )
        self.human.setText(participant(human))
        self.opponent.setText(
            f"{state.ai.opponent} · {state.ai.difficulty}" if state.builtin else participant(bot)
        )
        self.panel.duration.bind(None if state.builtin else bot, match.seconds)
        self.library.select(human.key if human else None)
        self.enemies.select(bot.key if bot else None)


class ReplaySide(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("replaySide")
        layout = box(self, 13, 5)
        self.race = label()
        self.tag = label()
        layout.addLayout(row(self.race, None, self.tag))
        self.player = OpeningTitle("title")
        self.title = OpeningTitle("head")
        self.production = label("", "hint")
        self.clock = label()
        self.clock.setScaledContents(True)
        self.clock.setFixedSize(13, 13)
        self.army = ArmyStrip(names=True)
        layout.addWidget(self.player)
        layout.addWidget(self.title)
        layout.addLayout(row(self.clock, self.production, None, gap=5))
        layout.addWidget(self.army, 1)
        self.play = button("")
        self.play.setCheckable(True)
        self.play.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.play)

    def bind(self, side, art, active):
        bg, edge, light = COLORS[side.race]
        self.setStyleSheet(f"""
            QFrame#replaySide {{background:{bg};border-radius:11px;
                border:2px solid {ACCENT if active else edge};}}
            QPushButton {{background:rgba(13,20,30,120); border-color:{edge};}}
            QPushButton:hover, QPushButton:focus {{border-color:{ACCENT};}}
            QPushButton:checked {{background:#d6fff5;color:#0a2529;border-color:{ACCENT};}}
        """)
        self.race.setText(side.race)
        self.race.setStyleSheet(f"font-weight:600;color:{light};")
        if side.card:
            set_badge(self.tag, side.card.badge, styles=STYLES)
        else:
            set_badge(self.tag, side.tag)
        self.title.setText(side.title)
        self.player.setText(side.player)
        if side.point:
            self.production.setText(side.point.caption)
            self.production.setToolTip(side.point.hint)
        else:
            self.production.setText(
                "Produced by " + stamp(side.counted_at / FPS) if by_time(side) else ""
            )
            self.production.setToolTip("")
        color = GOLD if side.point and side.point.label in {"Order", "Ready"} else light
        self.production.setStyleSheet(f"font-weight:600;color:{color};")
        self.clock.setVisible(bool(side.counted_at))
        self.clock.setPixmap(symbol("clock", color).pixmap(48, 48))
        self.army.bind(side, art)
        text = "Play as " + side.player
        self.play.setText(("✓  " if active else "") + text.replace("&", "&&"))
        self.play.setAccessibleName(text)
        self.play.setChecked(active)
        self.setToolTip(tooltip(side))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        size = round(13 * art_scale(self))
        self.clock.setFixedSize(size, size)
        self.layout().setSpacing(2 if self.height() < 310 else 5)


class ReplayPane(QWidget):
    def __init__(self):
        super().__init__()
        body = box(self, gap=16, h=True)
        self.list = Tray(games=True)
        self.open_file = button("Open .SC2Replay…")
        self.open_file.setAccessibleName("Open a local .SC2Replay file")
        browse = box(gap=8)
        browse.addWidget(self.list, 1)
        browse.addWidget(self.open_file)
        body.addLayout(browse, 34)
        line = QFrame()
        line.setFixedWidth(1)
        line.setStyleSheet("background:#30445a;")
        body.addWidget(line)
        self.empty = label("Select a replay to practice either opening.", "hint", True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.empty, 69)
        self.detail = QWidget()
        details = box(self.detail, gap=10)
        self.heading = OpeningTitle("title")
        self.subtitle = OpeningTitle("hint")
        title = box(gap=1)
        title.addWidget(self.heading)
        title.addWidget(self.subtitle)
        self.library = button("Open in Library")
        self.library.setToolTip("View this replay in Library without saving it or changing sides.")
        self.customize = button("Customize matchup  →")
        self.customize.setStyleSheet("color:#81e8d5;")
        self.customize.setToolTip("Copy both openings, your side and the map to Custom Match.")
        top = row(title, self.library, self.customize, gap=8)
        top.setStretch(0, 1)
        details.addLayout(top)
        self.sides = [ReplaySide(), ReplaySide()]
        self.players = QButtonGroup(self)
        pair = row(*self.sides, gap=12)
        for i, side in enumerate(self.sides):
            self.players.addButton(side.play, i)
            pair.setStretch(i, 1)
        details.addLayout(pair, 6)
        self.panel = LaunchPanel(replay=True)
        details.addWidget(self.panel, 5)
        body.addWidget(self.detail, 69)
        self.detail.hide()

    def bind(self, state, art, *, saved=False):
        game = state.game
        self.detail.setVisible(bool(game))
        self.empty.setVisible(not game)
        self.list.select(game.origin if game else None)
        if not game:
            return
        self.library.setEnabled(saved or all(side.card or side.recording for side in game.sides))
        self.heading.setText(game.title)
        self.heading.setToolTip(game.title)
        first = game.sides[0]
        self.subtitle.setText(
            " · ".join(
                filter(
                    None,
                    [
                        game.matchup,
                        map_name(first.arena),
                        first.card.played if first.card else "",
                        replay_time(game),
                    ],
                )
            )
        )
        self.subtitle.setToolTip(self.subtitle.text())
        match = state.replay
        for widget, side in zip(self.sides, game.sides, strict=True):
            widget.bind(side, art, match.human.pid == side.pid)
        self.panel.map.setText(map_name(first.arena))
        self.panel.map.setToolTip(first.arena)
        self.panel.human.setText(participant(match.human))
        self.panel.bot.setText(participant(match.bot))
        self.panel.info.update_text(match.bot)
        self.panel.duration.bind(match.bot, match.seconds)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.layout().setSpacing(8 if self.width() < 950 else 16)
