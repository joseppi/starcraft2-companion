"""Canonical BuildCard and ReplayCard models and renderers shared across surfaces."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .browsing.benchmarks import benchmark, match_label, short_title
from .browsing.engagements.presentation import STYLES, economy
from .browsing.opening_axis import _number
from .browsing.opening_ticket import GOLD, STANDARD, fit, group_boxes, measure
from .browsing.practice_review import PracticeReview
from .browsing.ticket_art import DARK, MUTED, icons, replay_label, time_label
from .model import stamp
from .opponents.tracker import FPS
from .planning.catalog import TAGS, opening
from .planning.readiness import ESTIMATED, PRODUCED, build_benchmark
from .play.ticket_art import ACCENT, COLORS, INK, badge, line, map_name, panel
from .vod_ui import video_icon

BUILD_CARD_HEIGHT = STANDARD


@dataclass(frozen=True)
class CardChrome:
    """Surface-specific decorators composed around a BuildCard or ReplayCard."""

    selected: bool = False
    hovered: bool = False
    inherited: bool = False
    status_badge: str = ""
    status_accent: bool = False
    kind_label: str = "Build Card"
    action_label: str = ""
    show_panel: bool = True
    links: tuple = ()
    hovered_link: object = None


def _draw_image_counts(p, art_lookup, area, counts, maximum):
    if not counts:
        return
    boxes = group_boxes(area, len(counts), maximum, gap=4)
    for (name, count), rect in zip(counts, boxes, strict=True):
        pic = art_lookup(name)
        if isinstance(pic, QPixmap) and not pic.isNull():
            p.drawPixmap(rect, pic)
        elif isinstance(pic, QImage) and not pic.isNull():
            p.drawImage(rect, pic)
        size = min(60, max(12, round(min(rect.width(), rect.height()) * 0.40)))
        _number(p, rect, str(count), size)


def _draw_counts(p, art, race, area, counts, maximum, gap=4):
    if not counts or not art or area.width() <= 0 or area.height() <= 0:
        return
    if isinstance(art, dict):
        art = art.get(race)
    elif hasattr(art, "races") and isinstance(art.races, dict):
        art = art.races.get(race) or art
    if hasattr(art, "prepare") and hasattr(art, "pack"):
        if gap == 4:
            icons(p, art, area, counts, maximum)
        else:
            from .browsing.ticket_art import paint_icon

            for (name, count), box in zip(
                counts, group_boxes(area, len(counts), maximum, gap), strict=True
            ):
                paint_icon(p, art, box, name, count)
    elif hasattr(art, "images"):
        _draw_image_counts(p, art.images.get, area, counts, maximum)
    elif hasattr(art, "image"):
        _draw_image_counts(p, art.image, area, counts, maximum)
    elif callable(art):
        _draw_image_counts(p, art, area, counts, maximum)


@dataclass(frozen=True)
class BuildCard:
    """Canonical Build Card data and renderer shared by Library, Discover, Game Plan, and Play."""

    title: str
    player: str
    players: str
    meta: str
    left_stat: str
    clock: str
    right_stat: str
    right_stat_compact: str = ""
    tag: str = ""
    race: str = "Terran"
    counts: tuple[tuple[str, int], ...] = ()
    opener_counts: tuple[tuple[str, int], ...] = ()
    favorite: bool = False
    use_replay_styles: bool = False
    matchup: str = ""
    renamed: bool = False
    role_caption: str = ""
    role_color: str = ""
    source_card: object = None

    @classmethod
    def from_opening(cls, card, *, title: str = "", subtitle: str = "") -> BuildCard:
        point = benchmark(card)
        meta = "  ·  ".join(
            filter(None, (card.matchup, map_name(card.map_name).removesuffix(" LE"), card.played))
        )
        players = subtitle or f"{card.player} vs {card.opponent}"
        opener_counts = (
            tuple(card.engagement.opener.counts)
            if (card.engagement and card.engagement.opener)
            else ()
        )
        if card.engagement:
            action = "defending" if card.defending or card.interrupted else "selected"
            left_stat = f"{card.engagement.order.total} {action}"
            right_stat = economy(card)
            right_compact = economy(card, compact=True)
            role_caption, role_color = replay_label(card)
        else:
            left_stat = point.label
            right_stat = "From production" if point.label in (ESTIMATED, PRODUCED) else "Reviewed"
            right_compact = right_stat
            role_caption, role_color = card.badge, COLORS[card.race][2]
        return cls(
            title=title or short_title(card),
            player=card.player,
            players=players,
            meta=meta,
            left_stat=left_stat,
            clock=point.clock,
            right_stat=right_stat,
            right_stat_compact=right_compact,
            tag=card.badge,
            race=card.race,
            counts=tuple(point.counts),
            opener_counts=opener_counts,
            favorite=bool(card.favorite),
            use_replay_styles=True,
            matchup=card.matchup,
            renamed=bool(card.renamed),
            role_caption=role_caption,
            role_color=role_color,
            source_card=card,
        )

    @classmethod
    def from_build(cls, build, info=None, point=None) -> BuildCard:
        info = info or opening(build)
        point = point or build_benchmark(build, info)
        if build.player and ((build.track and build.track.opponent) or " vs " in build.name):
            opp = (build.track.opponent if build.track else "") or build.name.rsplit(" vs ", 1)[1]
            players = f"{build.player} vs {opp}"
            player = build.player
        else:
            players = point.title_for(info) if point else info.title
            player = build.player or "You"
        arena = map_name(build.map_name).removesuffix(" LE") if build.map_name else ""
        year = str(build.created.year) if getattr(build, "created", None) else ""
        meta = "  ·  ".join(filter(None, (build.matchup, arena, year)))
        counts = point.counts if point else info.army
        total = sum(n for _, n in counts)
        left_stat = f"{total} units" if total else (point.label if point else "Cutoff")
        clock = point.clock if point else stamp(build.cutoff)
        right_stat = "Reviewed" if (point and point.label == "Ready") else "From production"
        return cls(
            title=build.name,
            player=player,
            players=players,
            meta=meta,
            left_stat=left_stat,
            clock=clock,
            right_stat=right_stat,
            right_stat_compact=right_stat,
            tag=info.tag,
            race="Terran",
            counts=tuple(counts),
            opener_counts=(),
            favorite=bool(getattr(build, "favorite", False)),
            use_replay_styles=False,
            matchup=build.matchup,
        )

    @classmethod
    def from_play_opening(cls, side) -> BuildCard:
        if side.card is not None:
            return cls.from_opening(side.card)
        if side.build is not None:
            return cls.from_build(side.build, point=side.point)
        clock = side.point.clock if side.point else stamp(side.cutoff)
        total = sum(n for _, n in side.army)
        left_stat = f"{total} units" if total else "Cutoff"
        arena = map_name(side.arena).removesuffix(" LE") if side.arena else ""
        return cls(
            title=side.title,
            player=side.player,
            players=side.player,
            meta=arena,
            left_stat=left_stat,
            clock=clock,
            right_stat="Reviewed" if side.point else "",
            right_stat_compact="Reviewed" if side.point else "",
            tag=side.tag,
            race=side.race,
            counts=tuple(side.army),
            opener_counts=(),
            favorite=False,
            use_replay_styles=bool(side.card),
        )

    def _layout(self, width: int, scale: float, *, subtitle: str = "", kind_label: str = ""):
        width = max(235, round(width / scale))
        small = width < 325
        players = subtitle or self.players
        space = width - 24
        text_width = space
        height = BUILD_CARD_HEIGHT
        opener_label, opener_icons = QRect(), QRect()
        if self.opener_counts:
            n = len(self.opener_counts)
            available = space - 5 - max(measure(players, 13), measure(self.meta, 11, False))
            label = measure("Opener", 12) + 7
            size = 30 if small else 34
            span = label + n * (size + 2)
            stacked = max(measure("Opener", 11) + 2, n * (29 if small else 31))
            if span <= available:
                text_width -= span + 5
                opener_label = QRect(width - span - 12, 33, label, size)
                opener_icons = QRect(opener_label.right() + 1, opener_label.y(), span - label, size)
            elif stacked <= available:
                text_width -= stacked + 5
                opener_label = QRect(width - 12 - stacked, 28, stacked, 14)
                opener_icons = QRect(opener_label.x(), 42, stacked, 27 if small else 29)
            else:
                opener_label = QRect(12, 69, label, 30)
                opener_icons = QRect(opener_label.right() + 1, 69, space - label, 30)
                height += 35
        elif kind_label:
            text_width -= measure(kind_label, 11, False) + 8
        return width, height, players, text_width, opener_label, opener_icons

    def height_for(self, width: int, scale: float = 1.0, *, subtitle: str = "") -> int:
        _, height, _, _, _, _ = self._layout(width, scale, subtitle=subtitle)
        return height

    def _fit_transform(
        self, rect: QRect, scale: float, *, subtitle: str = "", kind_label: str = ""
    ):
        width, height, players, text_w, opener_label, opener_icons = self._layout(
            rect.width(), scale, subtitle=subtitle, kind_label=kind_label
        )
        s = min(rect.width() / width, rect.height() / height)
        if rect.height() / height < rect.width() / width:
            width, height, players, text_w, opener_label, opener_icons = self._layout(
                rect.width(), s, subtitle=subtitle, kind_label=kind_label
            )
            s = min(rect.width() / width, rect.height() / height)
        dx = (rect.width() - width * s) / 2
        dy = (rect.height() - height * s) / 2
        return width, height, players, text_w, opener_label, opener_icons, s, dx, dy

    def link_boxes(self, rect: QRect, links, scale: float = 1.0, action: str = ""):
        if not links:
            return
        width, _, _, _, _, _, s, dx, dy = self._fit_transform(rect, scale)
        action_width = 25 if action else 0
        tag_reserve = measure(self.tag, 11) + 20 if self.tag else 0
        right = width - 12 - action_width - tag_reserve
        x = right - 23 * len(links)
        for link in links:
            yield (
                link,
                QRect(
                    rect.x() + round(dx + x * s),
                    rect.y() + round(dy + 8 * s),
                    round(18 * s),
                    round(18 * s),
                ),
            )
            x += 23

    def draw(
        self,
        p: QPainter,
        rect: QRect,
        art,
        scale: float = 1.0,
        chrome: CardChrome | None = None,
    ) -> None:
        chrome = chrome or CardChrome()
        subtitle = (
            f"{chrome.status_badge} · {self.players}"
            if chrome.status_badge and self.players
            else chrome.status_badge
        )
        width, height, players, text_w, opener_label, opener_icons, s, dx, dy = self._fit_transform(
            rect,
            scale,
            subtitle=subtitle,
            kind_label=chrome.kind_label if not self.opener_counts else "",
        )
        tint = COLORS.get(self.race, COLORS["Terran"])[2]

        p.save()
        p.setClipRect(rect)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )

        if chrome.show_panel:
            panel(p, rect, self.race, chrome.selected, chrome.hovered)
            if chrome.inherited:
                p.setBrush(QColor("#99142437"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 8, 8)

        p.translate(rect.left() + dx, rect.top() + dy)
        p.scale(s, s)

        action_width = 25 if chrome.action_label else 0
        top = QRect(12, 7, width - 22 - action_width, 21)
        if chrome.action_label:
            line(
                p,
                QRect(width - 34, 5, 23, 23),
                chrome.action_label,
                18,
                tint,
                True,
                Qt.AlignmentFlag.AlignRight,
            )

        if chrome.links:
            tag_reserve = measure(self.tag, 11) + 20 if self.tag else 0
            x = width - 12 - action_width - tag_reserve - 23 * len(chrome.links)
            for link in chrome.links:
                box = QRect(x, 8, 18, 18)
                if chrome.hovered_link == link:
                    p.setPen(QPen(QColor("#7dbfe0")))
                    p.setBrush(QColor("#28465c"))
                    p.drawRoundedRect(box.adjusted(-1, -1, 1, 1), 4, 4)
                video_icon(link.platform).paint(p, box)
                x += 23

        palette = STYLES if self.use_replay_styles else TAGS
        tag_w = badge(p, top, self.tag, 1, styles=palette) if self.tag else 0
        links_w = len(chrome.links) * 23 + (4 if chrome.links else 0)
        title_width = width - 24 - tag_w - links_w - action_width
        head = ("★  " if self.favorite else "") + self.title
        if not self.renamed and " → " in head and " · " in head and measure(head, 11) > title_width:
            head = ("★  " if self.favorite else "") + head.partition(" · ")[2]
        title_color = "#a0fff0" if chrome.selected else INK
        line(p, QRect(12, 5, title_width, 23), head, fit(head, 16, title_width), title_color, True)

        players_color = ACCENT if (chrome.status_badge and chrome.status_accent) else INK
        line(p, QRect(12, 30, text_w, 21), players, fit(players, 14, text_w), players_color, True)
        if not self.opener_counts and chrome.kind_label:
            kind_w = measure(chrome.kind_label, 11, False) + 8
            line(
                p,
                QRect(width - 12 - kind_w, 32, kind_w, 18),
                chrome.kind_label,
                11,
                tint,
                False,
                Qt.AlignmentFlag.AlignRight,
            )

        line(p, QRect(12, 51, text_w, 18), self.meta, fit(self.meta, 12, text_w, False), tint)

        if self.opener_counts:
            stacked = opener_label.height() < 20
            line(
                p,
                opener_label,
                "Opener",
                11 if stacked else 12,
                tint,
                True,
                Qt.AlignmentFlag.AlignCenter if stacked else Qt.AlignmentFlag.AlignLeft,
            )
            area = QRect(opener_icons)
            if height > BUILD_CARD_HEIGHT:
                area.setWidth(min(area.width(), len(self.opener_counts) * 32))
            _draw_counts(p, art, self.race, area, self.opener_counts, area.height(), gap=2)

        footer_top = height - 87
        p.setPen(QPen(QColor(210, 230, 245, 48), 1))
        p.drawLine(12, footer_top, width - 12, footer_top)
        middle = QRect((width - 64) // 2, footer_top + 1, 64, 26)
        left = QRect(12, middle.y(), middle.x() - 18, 26)
        end = QRect(middle.right() + 7, middle.y(), width - middle.right() - 19, 26)

        right = self.right_stat
        if self.opener_counts and measure(right, 11) > end.width() and self.right_stat_compact:
            right = self.right_stat_compact
        if self.opener_counts and measure(right, 11) > end.width():
            right = right.replace("  ·  ", " · ")

        line(p, left, self.left_stat, fit(self.left_stat, 13, left.width()), INK, True)
        line(
            p,
            middle,
            self.clock,
            fit(self.clock, 20, middle.width()),
            GOLD,
            True,
            Qt.AlignmentFlag.AlignCenter,
        )
        if self.opener_counts and measure(right, 11) > end.width() and " · " in right:
            upper, lower = right.split(" · ", 1)
            half = QRect(end.x(), end.y(), end.width(), end.height() // 2)
            line(p, half, upper, 11, tint, True, Qt.AlignmentFlag.AlignRight)
            line(
                p,
                half.translated(0, half.height()),
                lower,
                11,
                tint,
                True,
                Qt.AlignmentFlag.AlignRight,
            )
        else:
            line(
                p, end, right, fit(right, 13, end.width()), tint, True, Qt.AlignmentFlag.AlignRight
            )

        area = QRect(16, footer_top + 29, width - 32, 50)
        if self.counts:
            _draw_counts(p, art, self.race, area, self.counts, 50)
        else:
            line(
                p,
                area,
                "No army recorded by this time",
                12,
                tint,
                False,
                Qt.AlignmentFlag.AlignCenter,
            )

        p.restore()

    def draw_compact_row(
        self, p: QPainter, rect: QRect, art, scale: float = 1.0, *, plan=None
    ) -> None:
        """Render this BuildCard as one player row inside a ReplayCard."""
        color = COLORS[self.race][2]
        p.setBrush(QColor(DARK[self.race]))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, 6, 6)
        p.fillRect(rect.x(), rect.y() + 4, 3, rect.height() - 8, QColor(color))

        if self.source_card and self.source_card.engagement and not plan:
            from .browsing.ticket_art import draw_group

            draw_group(p, rect.adjusted(10, 3, -5, -3), self.source_card, art, scale)
            return

        if self.source_card:
            point = benchmark(self.source_card, replay=True)
            counts = point.counts
            caption = time_label(p, point, rect.width(), round(13 * scale), self.race)
            caption_color = color if point.label in (ESTIMATED, PRODUCED) else GOLD
        else:
            counts = self.counts
            caption = f"{self.race} · {self.clock}"
            caption_color = GOLD

        body = rect.adjusted(10, 3, -5, -3)
        label_width = 150 if plan else 114
        army_width = min(
            max(0, body.width() - round(label_width * scale)),
            round(body.width() * 0.53),
            round(71 * scale) * max(1, len(counts)),
        )
        labels = body.adjusted(1, 0, -army_width - 4, 0)
        h = labels.height() // 3
        first = QRect(labels.x(), labels.y(), labels.width(), h)
        player = f"{plan.player} · {plan.strategy}" if plan else self.player
        title = plan.opening if plan else self.title
        line(p, first, player, round(15 * scale), INK, True)
        line(p, first.translated(0, h), title, round(13 * scale), color)
        line(p, first.translated(0, h * 2), caption, round(13 * scale), caption_color, True)
        _draw_counts(
            p,
            art,
            self.race,
            QRect(body.right() - army_width + 1, body.y() + 1, army_width, body.height() - 2),
            counts,
            round(69 * scale),
        )


@dataclass(frozen=True)
class ReplayCard:
    """Two-sided replay summary composed of two player BuildCards."""

    map_name: str
    duration: str
    subtitle: str
    players: tuple[BuildCard, BuildCard]
    links: tuple = ()
    review: PracticeReview | None = None

    @classmethod
    def from_ticket(cls, ticket) -> ReplayCard:
        c = ticket.card
        duration = stamp(c.frames / FPS) if c.frames else ""
        subtitle = match_label(c) or c.played or c.matchup
        arena = map_name(c.map_name)
        sides = ticket.sides
        if review := ticket.review:
            arena = f"{arena} {review.trial} · Bots"
            races = " vs ".join(side.race for side in review.sides)
            subtitle = "   ·   ".join(filter(None, (races, review.variant or c.played)))
        return cls(
            map_name=arena,
            duration=duration,
            subtitle=subtitle,
            players=(BuildCard.from_opening(sides[0]), BuildCard.from_opening(sides[1])),
            links=tuple(ticket.links),
            review=ticket.review,
        )

    def link_boxes(self, rect: QRect, scale: float = 1.0):
        body = rect.adjusted(12, 8, -12, -9)
        h = round(24 * scale)
        size, step = round(18 * scale), round(23 * scale)
        y = body.top() + h + (h - 1) // 2 - size // 2
        x = body.right() - len(self.links) * step
        for link in self.links:
            yield link, QRect(x, y, size, size)
            x += step

    def draw(
        self,
        p: QPainter,
        rect: QRect,
        art: dict,
        scale: float = 1.0,
        chrome: CardChrome | None = None,
    ) -> None:
        chrome = chrome or CardChrome()
        p.save()
        p.setClipRect(rect)
        p.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )

        if chrome.show_panel:
            panel(p, rect, "", chrome.selected, chrome.hovered)

        body = rect.adjusted(12, 8, -12, -9)
        h = round(24 * scale)
        top = QRect(body.x(), body.y(), body.width(), h)
        links_width = len(self.links) * round(23 * scale)

        line(p, top, self.duration, round(14 * scale), MUTED, True, Qt.AlignmentFlag.AlignRight)
        line(
            p,
            top.adjusted(0, 0, -round(59 * scale), 0),
            self.map_name,
            round(17 * scale),
            INK,
            True,
        )
        line(
            p,
            top.translated(0, h).adjusted(0, 0, -links_width - 3, 0),
            self.subtitle,
            round(13 * scale),
            MUTED,
        )

        y = body.y() + 2 * h + 3
        height = (body.bottom() - y - 4) // 2
        for index, player_card in enumerate(self.players):
            bounds = QRect(body.x() - 4, y + index * (height + 5), body.width() + 8, height)
            plan = self.review.sides[index] if self.review else None
            player_card.draw_compact_row(p, bounds, art[player_card.race], scale, plan=plan)

        for link, bounds in self.link_boxes(rect, scale):
            video_icon(link.platform).paint(p, bounds)

        p.restore()


class BuildCardView(QWidget):
    """Composable Qt host widget for painting a single BuildCard."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._card: BuildCard | None = None
        self._art = None
        self._chrome = CardChrome(show_panel=False)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(BUILD_CARD_HEIGHT)

    def bind(self, card: BuildCard | None, art, chrome: CardChrome | None = None):
        self._card = card
        self._art = art
        if chrome is not None:
            self._chrome = chrome
        self.update()

    def sizeHint(self):
        return QSize(260, BUILD_CARD_HEIGHT)

    def paintEvent(self, event):
        if not self._card:
            return
        painter = QPainter(self)
        self._card.draw(painter, self.rect(), self._art, 1.0, self._chrome)
        painter.end()
