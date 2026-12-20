"""One replay engagement per list row, from a narrow roster to a full map margin."""

from dataclasses import dataclass
from math import hypot

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from ..model import stamp
from ..opponents.tracker import FPS
from ..play.ticket_art import ACCENT, line, unit_label
from ..replay_battles import Battle
from ..replay_stats import battle_cost, format_res
from .opening_axis import paint_icon

MUTED = "#abc0d6"
LIVE = "#ffcf74"


def location(battle, camera):
    """Use only the original starting bases and the map's own coordinate system."""
    x, y = battle.center
    for base in camera.field.structures:
        if base.frame > 0:
            break
        if base.role == "base" and hypot(x - base.x, y - base.y) <= 14:
            return camera.sides[camera.slots[base.owner]].player + "’s main"
    x0, y0, x1, y1 = camera.bounds
    column = min(2, max(0, int(3 * (x - x0) / (x1 - x0))))
    row = min(2, max(0, int(3 * (y - y0) / (y1 - y0))))
    return (
        ("Southwest", "South", "Southeast"),
        ("West", "Center", "East"),
        ("Northwest", "North", "Northeast"),
    )[row][column]


def units(kind, count):
    return f"{count} {unit_label(kind, count)}"


@dataclass(slots=True)
class Report:
    battle: Battle
    title: str
    subtitle: str
    time: str
    sides: tuple
    source: str = ""

    @property
    def live(self):
        return self.battle.closed is None

    @property
    def totals(self):
        return tuple(c.total() for c in self.sides)

    def details(self, players):
        lines = [f"{self.battle.label} · {self.title} · {self.time}"]
        if self.source:
            actor = players[int(bool(self.sides[0]))]
            lines.append(f"{actor.player}’s {self.source}")
        for side, counts in zip(players, self.sides, strict=True):
            m, g = battle_cost(counts)
            cost = f" ({m}M/{g}G)" if m or g else ""
            kinds = ", ".join(units(k, n) for k, n in counts.most_common())
            lines.append(f"{side.player}{cost} · {kinds or 'No losses'}")
        return "\n".join(lines)


def report(battle, camera):
    area = location(battle, camera)
    sides = tuple(battle.counts(side.pid) for side in camera.sides)
    title, subtitle, source = area + " battle", "Units lost", ""
    if battle.harass and battle.attacker:
        source = battle.attacker
        title, subtitle = source + " harass", area
    elif len(battle.losses) == 1 and battle.closed is not None:
        source = battle.attacker
        title, subtitle = battle.losses[0].name + " lost", area
    elif battle.harass and any(not counts for counts in sides):
        title, subtitle = "Worker harass", area
    times = (stamp(battle.start / FPS), stamp(battle.last / FPS))
    time = times[0] if times[0] == times[1] else " – ".join(times)
    return Report(battle, title, subtitle, time, sides, source)


def _card_scale(width):
    return max(1.0, min(1.8, width / 310.0)) if width >= 360 else 1.0


def replay_rect(rect):
    s = _card_scale(rect.width())
    r = rect.adjusted(1, 1, -2, -6)
    w = r.width()
    pad = round(10 * s) if w >= 239 else 6
    btn_w = min(round(56 * s), max(36, w // 3))
    right_reserve = round(23 * s) if w >= 239 else 0
    return QRect(
        r.right() - pad - right_reserve - btn_w, r.y() + round(6 * s), btn_w, round(20 * s)
    )


def _column_cols(width):
    s = _card_scale(width)
    col = max(60, (width - round(23 * s)) // 2)
    pitch = round(27 * s)
    return max(1, (col - round(4 * s)) // pitch)


def expanded_height(card, width=268):
    s = _card_scale(width)
    cols = _column_cols(width)
    rows = max(1, max(((len(c) + cols - 1) // cols for c in card.sides), default=1))
    return round(62 * s) + round(27 * s) * rows


def compact_grid(width):
    # Keep names, totals and unit icons on one line unless the roster is very thin.
    offset = 78 if width >= 150 else 0
    return offset, max(1, (width - offset) // 25)


def compact_rows(counts, offset, columns):
    rows = (len(counts) + columns - 1) // columns
    return max(1, rows) if offset else 1 + rows


def _draw_unit_badge(p, art, tile, kind, n, *, font_size=10):
    paint_icon(p, art, tile, kind)
    text = str(n)
    bw = max(13, round(font_size * 0.65 * len(text) + 5))
    bh = font_size + 3
    badge = QRect(tile.right() - bw + 1, tile.bottom() - bh + 1, bw, bh)
    p.setPen(QColor("#39536c"))
    p.setBrush(QColor("#e80a141f"))
    p.drawRoundedRect(badge, 3, 3)
    line(p, badge, text, font_size, "#f3f9ff", True, Qt.AlignmentFlag.AlignCenter)


class ReportCard(QStyledItemDelegate):
    def crowded(self, card, width):
        view = self.parent()
        return card.live and width >= 177 and view.live_height > view.viewport().height()

    def sizeHint(self, option, index):
        card = index.data(Qt.ItemDataRole.UserRole)
        width = self.parent().viewport().width()
        crowded = self.crowded(card, width)
        if width < 242 or crowded:
            grid = compact_grid(width - (15 if width < 242 else 23))
            rows = sum(compact_rows(counts, *grid) for counts in card.sides)
            return QSize(width, (42 if crowded else 48) + rows * 23)
        return QSize(width, expanded_height(card, width))

    def paint(self, p, option, index):
        card = index.data(Qt.ItemDataRole.UserRole)
        if not card:
            return
        view = self.parent()
        camera = view.camera
        r = option.rect.adjusted(1, 1, -2, -6)
        w = r.width()
        crowded = self.crowded(card, option.rect.width())
        focused = card.battle.number == camera.focused
        hover = option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_HasFocus)
        tint = LIVE if card.live else ACCENT
        p.save()
        p.setClipRect(r.adjusted(-1, -1, 1, 1))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(view.alpha(card))
        p.setPen(QPen(QColor(ACCENT if focused or hover else "#33495e"), 1.5 if focused else 1))
        p.setBrush(QColor("#143039" if focused else "#1a2c3f" if hover else "#132132"))
        p.drawRoundedRect(r, 9, 9)
        pad = round(10 * _card_scale(option.rect.width())) if w >= 239 else 6
        s = _card_scale(option.rect.width())
        inside = r.adjusted(pad, 0, -pad, 0)
        badge_sz = round(21 * s) if w >= 86 else 19
        badge = QRect(inside.x(), r.y() + round(6 * s), badge_sz, badge_sz)
        if w < 86:
            badge = QRect(inside.center().x() - 10, r.y() + 3, 20, 20)
        p.setBrush(QColor(tint if focused else "#0a1927"))
        p.setPen(QColor(tint))
        p.drawEllipse(badge)
        line(
            p,
            badge,
            card.battle.label,
            round(10 * s),
            "#0a1927" if focused else tint,
            True,
            Qt.AlignmentFlag.AlignCenter,
        )
        bottom = replay_rect(option.rect)
        if w >= 239:
            target = inside.right() - round(8 * s)
            cy = bottom.center().y()
            rad = round(6 * s)
            arm = round(9 * s)
            p.setPen(QPen(QColor(ACCENT if focused or hover else MUTED), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(target - rad, cy - rad, 2 * rad, 2 * rad)
            p.drawLine(target - arm, cy, target + arm, cy)
            p.drawLine(target, cy - arm, target, cy + arm)
        if w >= 174:
            time_rect = QRect(
                badge.right() + round(7 * s),
                bottom.y(),
                max(20, bottom.left() - badge.right() - round(11 * s)),
                bottom.height(),
            )
            line(p, time_rect, card.time, round(11 * s), MUTED, False)
            if card.live:
                line(p, bottom, "Live", round(11 * s), LIVE, True, Qt.AlignmentFlag.AlignCenter)
            else:
                p.setPen(QColor("#39776f"))
                p.setBrush(QColor("#193e41"))
                p.drawRoundedRect(bottom, 5, 5)
                line(p, bottom, "Replay", round(11 * s), ACCENT, True, Qt.AlignmentFlag.AlignCenter)
        elif w < 86:
            start = QRect(inside.x(), r.y() + 24, inside.width(), 15)
            line(
                p,
                start,
                stamp(card.battle.start / FPS),
                10,
                MUTED,
                False,
                Qt.AlignmentFlag.AlignCenter,
            )
        else:
            time_rect = QRect(
                badge.right() + 5,
                r.y() + 6,
                max(20, inside.right() - badge.right() - 5),
                20,
            )
            line(p, time_rect, stamp(card.battle.start / FPS), 11, MUTED, False)
        if w < 239 or crowded:
            self.compact(p, inside, card, camera)
        else:
            self.columns(p, inside, card, camera, s)
        p.restore()

    @staticmethod
    def columns(p, rect, card, camera, s=1.0):
        col = rect.width() // 2
        y = rect.top() + round(31 * s)
        p.setPen(QColor("#33495e"))
        p.drawLine(rect.x() + col, y, rect.x() + col, rect.bottom() - round(6 * s))
        pitch = round(27 * s)
        tile_sz = round(24 * s)
        head_h = round(18 * s)
        gap = round(6 * s)
        cols = max(1, (col - gap) // pitch)
        for i, counts in enumerate(card.sides):
            x = rect.x() + i * (col + gap)
            header = QRect(x, y, col - gap, head_h)
            color = camera.colors[i] if counts else MUTED
            m, g = battle_cost(counts)
            cost_txt = format_res(m + g) if (m or g) else "0"
            line(
                p,
                header.adjusted(0, 0, -round(38 * s), 0),
                camera.sides[i].player,
                round(12 * s),
                camera.colors[i],
                True,
            )
            line(p, header, cost_txt, round(13 * s), color, True, Qt.AlignmentFlag.AlignRight)
            for j, (kind, n) in enumerate(counts.most_common()):
                dy, dx = divmod(j, cols)
                tile = QRect(x + dx * pitch, y + head_h + 2 + dy * pitch, tile_sz, tile_sz)
                _draw_unit_badge(p, camera.icon_pack(i), tile, kind, n, font_size=round(10 * s))

    @staticmethod
    def compact(p, rect, card, camera):
        offset, columns = compact_grid(rect.width())
        y = rect.top() + (38 if rect.width() >= 86 else 40)
        for i, counts in enumerate(card.sides):
            row = QRect(rect.x(), y, offset - 5 if offset else rect.width(), 19)
            color = camera.colors[i]
            name = camera.sides[i].player
            if row.width() < 60:
                name = name[:1]
            line(p, row.adjusted(0, 0, -28, 0), name, 11, color, True)
            m, g = battle_cost(counts)
            cost_txt = format_res(m + g) if (m or g) else "0"
            line(
                p, row, cost_txt, 11, color if counts else MUTED, True, Qt.AlignmentFlag.AlignRight
            )
            top = y if offset else y + 21
            for j, (kind, n) in enumerate(counts.most_common()):
                dy, col = divmod(j, columns)
                tile = QRect(rect.x() + offset + col * 25, top + dy * 23, 21, 21)
                _draw_unit_badge(p, camera.icon_pack(i), tile, kind, n, font_size=9)
            y += compact_rows(counts, offset, columns) * 23
