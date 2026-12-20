"""Race-colored views of the shared opening records at three ticket sizes."""

import re

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QSizePolicy

from companion.artwork import GOLD
from companion.browsing.engagements.presentation import STYLES
from companion.browsing.icons import BrowseArt
from companion.browsing.openings import tournament
from companion.model import stamp
from companion.opponents.tracker import FPS
from companion.planning.catalog import TAGS
from companion.widgets import art_scale

# Fill, border and secondary text. Both screen layouts use the same race palette.
COLORS = {
    "Terran": ("#163960", "#3375ac", "#addaff"),
    "Zerg": ("#50202d", "#a14c59", "#ffc9c6"),
    "Protoss": ("#433719", "#997339", "#ffe4a0"),
}
ACCENT = "#69e3cb"
INK = "#f4f8ff"

SYMBOLS = {
    "custom": '<path d="M2 5h4m4 0h12M2 12h12m4 0h4M2 19h6m4 0h10"/>'
    '<circle cx="8" cy="5" r="2"/><circle cx="16" cy="12" r="2"/>'
    '<circle cx="10" cy="19" r="2"/>',
    "replay": '<rect x="2" y="4" width="20" height="16" rx="2"/>'
    '<path d="M7 4v16M17 4v16M2 9h5m-5 6h5M17 9h5m-5 6h5"/>',
    "search": '<circle cx="10" cy="10" r="7"/><path d="M15 15l6 6"/>',
    "play": '<path d="M6 4v16l14-8z" fill="#102729"/>',
    "watch": '<path d="M1.5 12Q12 -3 22.5 12Q12 27 1.5 12Z"/><circle cx="12" cy="12" r="3.5"/>',
    "swap": '<path d="M3 8h17l-4-4M21 16H4l4 4"/>',
    "random": '<path d="M3 6h3c5 0 7 12 12 12h3l-3-3m3 3-3 3M3 18h3q2 0 4-3'
    'M14 9q2-3 4-3h3l-3-3m3 3-3 3"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
}


def symbol(name, color="#b9cde3"):
    """Keep control icons independent of the installed game art and font glyphs."""
    data = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        f"{SYMBOLS[name]}</svg>"
    )
    pixmap = QPixmap(48, 48)
    pixmap.fill(Qt.GlobalColor.transparent)
    with QPainter(pixmap) as painter:
        QSvgRenderer(data.encode("ascii")).render(painter)
    return QIcon(pixmap)


def map_name(name):
    return re.sub(r"^\[[^]]{1,20}\]\s*", "", name)


def by_time(side):
    if side.point:
        return side.point.compact
    return f"By {stamp(side.counted_at / FPS)}" if side.counted_at else ""


def draw_time(p, bounds, side, scale=1):
    light = GOLD if side.point and side.point.label == "Ready" else COLORS[side.race][2]
    if not side.counted_at:
        line(p, bounds, side.race, round(12 * scale), light)
        return
    size = round(12 * scale)
    text = bounds.adjusted(size + 5, 0, 0, 0)
    value = by_time(side)
    p.setFont(font(size, True))
    if p.fontMetrics().horizontalAdvance(value) > text.width():
        line(p, bounds, value, size, light, True)
        return
    center = bounds.center().y()
    icon = QRect(bounds.x(), center - size // 2, size, size)
    p.save()
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(light), max(1, scale)))
    p.drawEllipse(icon.adjusted(1, 1, -1, -1))
    p.drawLine(icon.center().x(), center - size // 4, icon.center().x(), center)
    p.drawLine(icon.center().x(), center, icon.center().x() + size // 4, center + size // 6)
    p.restore()
    line(p, text, value, size, light, True)


def replay_time(game):
    card = game.sides[0].card
    return stamp(card.frames / FPS) if card and card.frames else ""


class PlayArt:
    """No mutation of the profile pack or of the race selected in Library."""

    def __init__(self, base, installed=None, *, paint_icon=None):
        self.base = base
        self.paint_icon = paint_icon
        self.races = {r: BrowseArt(base, r, installed if base.folder else None) for r in COLORS}

    def image(self, race, name):
        art = self.races[race]
        art.prepare(name)
        return art.pack.images[name]

    def coaching(self, build, race):
        art = self.races[race]
        for cue in build.visible:
            art.prepare(cue.structure)
        return art.pack


def font(size, bold=False):
    f = QFont("Segoe UI")
    f.setPixelSize(size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def line(p, location, value, size=13, color=INK, bold=False, align=Qt.AlignmentFlag.AlignLeft):
    if not value or location.width() < 5:
        return
    p.setFont(font(size, bold))
    p.setPen(QColor(color))
    p.drawText(
        location,
        align | Qt.AlignmentFlag.AlignVCenter,
        p.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, location.width()),
    )


def panel(p, rect, race, selected=False, hover=False):
    bg, border, _ = COLORS.get(race, ("#141f2e", "#30445a", "#b2c7dc"))
    p.setPen(
        QPen(QColor(ACCENT if selected else "#98c8ee" if hover else border), 2 if selected else 1)
    )
    p.setBrush(QColor(bg).lighter(112 if hover else 100))
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 9, 9)


def badge(p, bounds, tag, scale, *, styles=TAGS):
    if not tag:
        return 0
    fg, bg, _ = styles[tag]
    p.setFont(font(round(11 * scale), True))
    width = p.fontMetrics().horizontalAdvance(tag) + 14
    r = QRect(bounds.right() - width, bounds.top(), width, round(21 * scale))
    p.setBrush(QColor(bg))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(r, 5, 5)
    line(p, r, tag, round(11 * scale), fg, True, Qt.AlignmentFlag.AlignCenter)
    return width + 6


def image_at(p, bounds, image):
    target = QRect()
    target.setSize(image.size().scaled(bounds.size(), Qt.AspectRatioMode.KeepAspectRatio))
    target.moveCenter(bounds.center())
    p.drawImage(target, image)


def unit_label(name, count):
    if count == 1:
        return name
    irregular = {
        "Colossus": "Colossi",
        "Phoenix": "Phoenixes",
        "Roach": "Roaches",
        "Sentry": "Sentries",
    }
    return irregular.get(name, name if name.endswith("s") else name + "s")


def army(p, bounds, side, art, *, names=False, scale=1):
    if not side.army:
        return
    width = bounds.width() // len(side.army)
    caption = round(20 * scale) if names else 0
    size = min(bounds.height() - caption, width - 3, round((126 if names else 91) * scale))
    if size < 8:
        return
    for i, (name, n) in enumerate(side.army):
        cx = bounds.x() + i * width + width // 2
        icon = QRect(
            cx - size // 2, bounds.y() + (bounds.height() - caption - size) // 2, size, size
        )
        if side.card and art.paint_icon:
            art.paint_icon(p, art.races[side.race], icon, name, n)
        else:
            image_at(p, icon, art.image(side.race, name))
            digits = QPainterPath()
            number_size = max(12, min(60, round(size * 0.38)))
            digits.addText(0, 0, font(number_size, True), str(n))
            area = digits.boundingRect()
            digits.translate(cx - area.center().x(), icon.bottom() - area.bottom() - 1)
            p.setPen(
                QPen(
                    QColor("#091526"),
                    max(2, number_size * 0.16),
                    Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap,
                    Qt.PenJoinStyle.RoundJoin,
                )
            )
            p.setBrush(QColor(INK))
            p.drawPath(digits)
            p.fillPath(digits, QColor(INK))
        if names:
            line(
                p,
                QRect(cx - width // 2, icon.bottom() + 2, width, caption),
                unit_label(name, n),
                round(12 * scale),
                INK,
                True,
                Qt.AlignmentFlag.AlignCenter,
            )


def compact(p, r, side, art, scale, *, pair=False):
    light = COLORS[side.race][2]
    text_size = round(12 * scale)
    count = len(side.army)
    width = min(count * round(66 * scale), int(r.width() * 0.50))
    if not pair:
        padding = badge(p, r, side.tag, scale, styles=STYLES if side.card else TAGS)
        line(
            p,
            QRect(r.x(), r.y(), r.width() - padding, round(22 * scale)),
            side.title,
            round(14 * scale),
            INK,
            True,
        )
        r = r.adjusted(0, round(24 * scale), 0, 0)
    body = QRect(r.x(), r.y(), r.width() - width - 3, r.height())
    height = round(20 * scale)
    top = body.center().y() - height
    first = side.player if pair else " · ".join(filter(None, [side.player, map_name(side.arena)]))
    line(p, QRect(body.x(), top, body.width(), height), first, round(13 * scale), INK, True)
    lower = QRect(body.x(), top + height, body.width(), height)
    if pair:
        line(p, lower, side.title, text_size, light)
    else:
        draw_time(p, lower, side, scale)
    army(p, QRect(r.right() - width, r.y(), width, r.height()), side, art, scale=scale)


def replay_ticket(p, rect, game, art, scale, selected, hover):
    panel(p, rect, "", selected, hover)
    a, b = game.sides
    bounds = rect.adjusted(11, 8, -11, -10)
    title = ("✓  " if selected else "") + map_name(a.arena)
    height = round(21 * scale)
    for i, (left, right) in enumerate(
        (
            (title, replay_time(game)),
            (tournament(a.event), by_time(a) if a.counted_at == b.counted_at else ""),
        )
    ):
        y = bounds.top() + height * i
        line(
            p,
            QRect(bounds.x(), y, bounds.width() - 56, height),
            left,
            round((15 if not i else 12) * scale),
            INK if not i else "#c1d3e8",
            not i,
        )
        line(
            p,
            QRect(bounds.right() - 64, y, 64, height),
            right,
            round(12 * scale),
            "#bbd6ec",
            True,
            Qt.AlignmentFlag.AlignRight,
        )
    y = bounds.top() + height * 2 + 5
    h = (bounds.bottom() - y - 5) // 2
    for side in game.sides:
        row = QRect(bounds.left(), y, bounds.width(), h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(COLORS[side.race][0]).darker(115))
        p.drawRoundedRect(row, 5, 5)
        p.fillRect(
            row.x(), row.y() + 3, 3, row.height() - 6, QColor(COLORS[side.race][1]).lighter(135)
        )
        compact(p, row.adjusted(10, 4, -6, -4), side, art, scale, pair=True)
        y += h + 6


class ArmyStrip(QFrame):
    def __init__(self, *, names=False):
        super().__init__()
        self.setStyleSheet("background:transparent;")
        self.names = names
        self.side = None
        self.setMinimumHeight(52 if names else 37)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def bind(self, side, art):
        self.side, self.art = side, art
        units = ", ".join(f"{n} × {name}" for name, n in side.army) if side else ""
        point = side.point if side else None
        self.setAccessibleName(point.details if point else units)
        self.setToolTip(f"{point.details}\n{point.hint}" if point else units)
        self.update()

    def paintEvent(self, event):
        if not self.side:
            return
        with QPainter(self) as p:
            p.setRenderHints(
                QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
            )
            scale = art_scale(self)
            if self.names:
                army(p, self.rect(), self.side, self.art, names=True, scale=scale)
                return
            r = self.rect()
            width = min(round(95 * scale) * len(self.side.army), round(r.width() * 0.59))
            army(
                p, QRect(r.width() - width, 0, width, r.height()), self.side, self.art, scale=scale
            )
            x = r.width() - width - 3
            h = min(r.height() // 2, round(20 * scale))
            line(
                p, QRect(0, r.height() - 2 * h, x, h), map_name(self.side.arena), round(12 * scale)
            )
            draw_time(p, QRect(0, r.height() - h, x, h), self.side, scale)
