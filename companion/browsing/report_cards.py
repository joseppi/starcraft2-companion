"""One replay engagement per list row, from a narrow roster to a full map margin."""

from dataclasses import dataclass
from math import hypot

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from ..model import stamp
from ..opponents.tracker import FPS
from ..play.ticket_art import ACCENT, INK, line, unit_label
from ..replay_battles import Battle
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
            kinds = ", ".join(units(k, n) for k, n in counts.most_common())
            lines.append(f"{side.player} · {kinds or 'No losses'}")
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


def replay_rect(rect):
    pad = 11 if rect.width() >= 242 else 7
    width = min(72, rect.width() - 2 * pad)
    return QRect(rect.right() - width - pad, rect.bottom() - 37, width, 25)


def expanded_height(card):
    rows = max(map(len, card.sides))
    return 118 + 25 * rows if not card.source else 112 + max(2, rows) * 23


def compact_grid(width):
    # Keep names, totals and unit counts on one line unless the roster is very thin.
    offset = 86 if width >= 160 else 0
    return offset, max(1, (width - offset) // 44)


def compact_rows(counts, offset, columns):
    rows = (len(counts) + columns - 1) // columns
    return max(1, rows) if offset else 1 + rows


class ReportCard(QStyledItemDelegate):
    def crowded(self, card, width):
        view = self.parent()
        return card.live and width >= 177 and view.live_height > view.viewport().height()

    def sizeHint(self, option, index):
        card = index.data(Qt.UserRole)
        width = self.parent().viewport().width()
        crowded = self.crowded(card, width)
        if width < 242 or crowded:
            grid = compact_grid(width - (15 if width < 242 else 23))
            rows = sum(compact_rows(counts, *grid) for counts in card.sides)
            return QSize(width, (58 if crowded else 90) + rows * 22)
        return QSize(width, expanded_height(card))

    def paint(self, p, option, index):
        card = index.data(Qt.UserRole)
        if not card:
            return
        view = self.parent()
        camera = view.camera
        r = option.rect.adjusted(1, 1, -2, -7)
        w = r.width()
        crowded = self.crowded(card, option.rect.width())
        focused = card.battle.number == camera.focused
        hover = option.state & (QStyle.State_MouseOver | QStyle.State_HasFocus)
        tint = LIVE if card.live else ACCENT
        p.save()
        p.setClipRect(r.adjusted(-1, -1, 1, 1))
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(view.alpha(card))
        p.setPen(QPen(QColor(ACCENT if focused or hover else "#33495e"), 1.5 if focused else 1))
        p.setBrush(QColor("#143039" if focused else "#1a2c3f" if hover else "#132132"))
        p.drawRoundedRect(r, 9, 9)
        pad = 10 if w >= 239 else 6
        inside = r.adjusted(pad, 0, -pad, 0)
        badge = QRect(inside.x(), r.y() + 10, 28, 28)
        if w < 86:
            badge = QRect(inside.center().x() - 12, r.y() + 3, 24, 24)
        p.setBrush(QColor(tint if focused else "#0a1927"))
        p.setPen(QColor(tint))
        p.drawEllipse(badge)
        line(p, badge, card.battle.label, 12, "#0a1927" if focused else tint, True, Qt.AlignCenter)
        title = QRect(badge.right() + 7, r.y() + 5, inside.width() - 34, 20)
        if w >= 239:
            target = title.right() - 8
            p.setPen(QPen(QColor(ACCENT if focused or hover else MUTED), 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(target - 6, title.center().y() - 6, 12, 12)
            p.drawLine(target - 9, title.center().y(), target + 9, title.center().y())
            p.drawLine(target, title.center().y() - 9, target, title.center().y() + 9)
            title.adjust(0, 0, -23, 0)
        if w >= 174:
            line(p, title, card.title, 15 if w >= 239 else 13, INK, True)
            subtitle = "Live · " + card.time if crowded else card.subtitle
            line(p, title.translated(0, 18), subtitle, 12, LIVE if crowded else MUTED)
        elif w < 86:
            start = QRect(inside.x(), r.y() + 26, inside.width(), 17)
            line(p, start, stamp(card.battle.start / FPS), 11, MUTED, False, Qt.AlignCenter)
        else:
            short = card.source or card.title.removesuffix(" battle").removesuffix(" harass")
            line(p, title, short, 12, INK, True)
            line(p, title.translated(0, 18), stamp(card.battle.start / FPS), 12, MUTED)
        if w < 239 or crowded:
            self.compact(p, inside, card, camera)
        elif card.source:
            self.kills(p, inside, card, camera)
        else:
            self.columns(p, inside, card, camera)
        if crowded:
            p.restore()
            return
        bottom = replay_rect(option.rect)
        p.setPen(QColor("#33495e"))
        p.drawLine(inside.left(), bottom.top() - 5, inside.right(), bottom.top() - 5)
        if w >= 174:
            line(
                p,
                QRect(inside.x(), bottom.y(), bottom.left() - inside.x() - 2, 25),
                card.time,
                12,
                MUTED,
            )
        if card.live:
            line(p, bottom, "In progress" if w >= 239 else "Live", 12, LIVE, True, Qt.AlignCenter)
        else:
            p.setPen(QColor("#39776f"))
            p.setBrush(QColor("#193e41"))
            p.drawRoundedRect(bottom, 5, 5)
            line(p, bottom, "Replay", 13, ACCENT, True, Qt.AlignCenter)
        p.restore()

    @staticmethod
    def columns(p, rect, card, camera):
        col = rect.width() // 2
        y = rect.top() + 52
        p.setPen(QColor("#33495e"))
        p.drawLine(rect.x() + col, y, rect.x() + col, rect.bottom() - 42)
        for i, counts in enumerate(card.sides):
            x = rect.x() + i * (col + 7)
            header = QRect(x, y, col - 7, 21)
            line(
                p, header.adjusted(0, 0, -33, 0), camera.sides[i].player, 14, camera.colors[i], True
            )
            line(p, header, str(counts.total()), 18, camera.colors[i], True, Qt.AlignRight)
            if not counts:
                line(p, header.translated(0, 26), "No losses", 13, MUTED)
            for j, (kind, n) in enumerate(counts.most_common()):
                icon = QRect(x, y + 24 + j * 25, 22, 22)
                paint_icon(p, camera.icon_pack(i), icon, kind)
                line(p, QRect(x + 25, icon.y(), col - 30, 22), units(kind, n), 12, INK)

    @staticmethod
    def kills(p, rect, card, camera):
        victim = int(bool(card.sides[1]))
        killer = 1 - victim
        y = rect.top() + 49
        paint_icon(p, camera.icon_pack(killer), QRect(rect.left(), y + 2, 50, 50), card.source)
        row = QRect(rect.left() + 57, y, rect.width() - 57, 21)
        actor = f"{camera.sides[killer].player}’s {card.source}"
        line(p, row, actor, 14, camera.colors[killer], True)
        for j, (kind, n) in enumerate(card.sides[victim].most_common()):
            text = ("Killed " if not j else "+ ") + units(kind, n)
            line(p, row.translated(0, (j + 1) * 20), text, 13, INK, True)

    @staticmethod
    def compact(p, rect, card, camera):
        offset, columns = compact_grid(rect.width())
        y = rect.top() + 43
        for i, counts in enumerate(card.sides):
            row = QRect(rect.x(), y, offset - 6 if offset else rect.width(), 19)
            color = camera.colors[i]
            name = camera.sides[i].player
            if row.width() < 65:
                name = name[:1]
            line(p, row.adjusted(0, 0, -28, 0), name, 12, color, True)
            if card.source and not counts:
                paint_icon(p, camera.icon_pack(i), QRect(row.right() - 22, y, 21, 21), card.source)
            else:
                line(p, row, str(counts.total()), 14, color, True, Qt.AlignRight)
            top = y if offset else y + 22
            for j, (kind, n) in enumerate(counts.most_common()):
                dy, col = divmod(j, columns)
                tile = QRect(rect.x() + offset + col * 44, top + dy * 22, 21, 21)
                paint_icon(p, camera.icon_pack(i), tile, kind)
                line(p, tile.translated(22, 0), str(n), 12, INK)
            y += compact_rows(counts, offset, columns) * 22
