"""Screen layout for replay armies. Keep the replay's individual positions intact."""

from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from math import ceil, hypot
from operator import attrgetter

from PySide6.QtCore import QPointF, QRectF

from ..replay_field import Mark
from ..replay_timeline import ARMY, UNIT_ORDER

ICON = 34
BADGE = 21
UNIT_DIAMETERS = {"Zergling": 0.83, "Marine": 0.89, "Baneling": 0.98}


def is_army(mark):
    return mark.role == "army" and mark.name in ARMY


def squads(units, span, gap_limit):
    """Split at gaps, bounding each squad so reinforcements can't join two distant fronts."""
    if len(units) > 1:
        widest = 0
        sides = []
        for axis in (attrgetter("x"), attrgetter("y")):
            ordered = sorted(units, key=axis)
            sides.append(axis(ordered[-1]) - axis(ordered[0]))
            gaps = [axis(b) - axis(a) for a, b in pairwise(ordered)]
            gap = max(gaps)
            if gap > widest:
                # Break ties near the middle of evenly spaced columns of units.
                cuts = (i for i, size in enumerate(gaps, 1) if size == gap)
                cut = min(cuts, key=lambda i: abs(2 * i - len(units)))
                widest, split = gap, ordered
        if widest > 0 and (widest >= gap_limit or hypot(*sides) >= span):
            yield from squads(split[:cut], span, gap_limit)
            yield from squads(split[cut:], span, gap_limit)
            return
    yield units


@dataclass(slots=True)
class Symbol:
    members: list[Mark]
    center: QPointF
    size: float
    label: QRectF | None = None

    @property
    def badge(self):
        if self.label is not None:
            return self.label
        width = 12 + 9 * len(str(len(self.members)))
        return QRectF(
            self.center.x() - width / 2, self.center.y() + self.size / 2 - 3, width, BADGE
        )

    @property
    def icon(self):
        r = self.size / 2
        return QRectF(self.center.x() - r, self.center.y() - r, self.size, self.size)

    @property
    def bounds(self):
        return self.icon.united(self.badge) if len(self.members) > 1 else self.icon


def formations(units, locate, scale, span, gap_limit, spacing):
    """Count each type independently. At map scale align nearby types in roster order."""
    groups = []
    for kind in sorted(units, key=UNIT_ORDER.index):
        for squad in squads(units[kind], span, gap_limit):
            center = sum((locate(m) for m in squad), QPointF()) / len(squad)
            size = min(ICON, max(20, scale))
            if len(squad) > 1:
                size += (ICON - size) * spacing
            symbol = Symbol(squad, center, size)
            if span < 12 or spacing < 1:
                yield [symbol]
                continue
            for group in groups:
                delta = center - group[0].center
                if group[-1].members[0].name != kind and hypot(delta.x(), delta.y()) <= 9 * scale:
                    group.append(symbol)
                    break
            else:
                groups.append([symbol])
    for group in groups:
        if len(group) > 1:
            center = sum((s.center for s in group), QPointF()) / len(group)
            columns = 3 if len(group) <= 6 else 4
            height = ceil(len(group) / columns)
            for i, symbol in enumerate(group):
                row, col = divmod(i, columns)
                width = min(columns, len(group) - row * columns)
                dx = (col - (width - 1) / 2) * (ICON + 6)
                dy = (row - (height - 1) / 2) * (ICON + BADGE + 2)
                symbol.size = ICON
                symbol.center = center + QPointF(dx, dy)
        yield group


def separate(blocks, viewport):
    """Move colliding armies equally along the axis that requires the smallest offset."""
    # A count can extend below the screen even when its icon is still visible.
    visible = [
        rect for _, rect, symbols in blocks if any(viewport.contains(s.center) for s in symbols)
    ]
    # Bound the work on crowded frames and stop as soon as the rectangles fit.
    for _ in range(16):
        moved = False
        for rect in visible:
            rect.moveLeft(max(viewport.left(), min(rect.left(), viewport.right() - rect.width())))
            rect.moveTop(max(viewport.top(), min(rect.top(), viewport.bottom() - rect.height())))
        by_left = sorted((rect for _, rect, _ in blocks), key=QRectF.left)
        for i, a in enumerate(by_left):
            for j in range(i + 1, len(by_left)):
                b = by_left[j]
                if b.left() >= a.right():
                    break
                if not a.intersects(b):
                    continue
                delta = b.center() - a.center()
                x = (a.width() + b.width()) / 2 - abs(delta.x())
                y = (a.height() + b.height()) / 2 - abs(delta.y())
                # Prefer side by side for similar distances so badges stay below their icons.
                if x < 1.25 * y:
                    shift = QPointF(x / 2 + 0.5, 0) * (1 if delta.x() >= 0 else -1)
                else:
                    shift = QPointF(0, y / 2 + 0.5) * (1 if delta.y() >= 0 else -1)
                a.translate(-shift)
                b.translate(shift)
                moved = True
        if not moved:
            break


def place_badges(symbols, viewport):
    """Keep the count below the sprite where possible. Move only the label in a crowd."""
    cores = [s.icon.adjusted(6, 6, -6, -6) for s in symbols]
    placed = []
    # Prefer the lower edge, then the sides and finally above the icon.
    anchors = (
        (0, 1),
        (-0.75, 0.8),
        (0.75, 0.8),
        (-1, 0),
        (1, 0),
        (-0.75, -0.8),
        (0.75, -0.8),
        (0, -1),
        # A small extra gap can fit a count between two crowded rows.
        (-0.55, 1.1),
        (0.55, 1.1),
        (-0.55, -1.1),
        (0.55, -1.1),
    )
    for symbol in symbols:
        if len(symbol.members) < 2:
            continue
        badge = symbol.badge
        dy = badge.center().y() - symbol.center.y()
        dx = (symbol.size + badge.width()) / 2 - 3
        area = symbol.icon.adjusted(-badge.width(), -BADGE, badge.width(), BADGE)
        nearby = [r for r in cores if area.intersects(r)]
        best = None
        for x, y in anchors:
            rect = badge.translated(x * dx, (y - 1) * dy)
            if not viewport.contains(rect):
                continue
            score = (
                sum(rect.intersects(r) for r in placed),
                sum(rect.contains(r.center()) for r in nearby),
                sum(rect.intersects(r) for r in nearby),
            )
            if best is None or score < best:
                symbol.label = rect
                best = score
            if not any(score):
                break
        placed.append(symbol.badge.adjusted(-1, -1, 1, 1))


def army_symbols(mobile, locate, scale, zoom, viewport, *, overlap=0.30):
    sides = defaultdict(lambda: defaultdict(list))
    individuals = []
    for mark in mobile:
        if mark.sampled:
            # Keep sampled armies on their actual paths, including in the overview.
            size = max(10, min(ICON, scale * UNIT_DIAMETERS.get(mark.name, 1.35)))
            symbol = Symbol([mark], locate(mark), size)
            if symbol.icon.intersects(viewport):
                individuals.append(symbol)
        elif is_army(mark):
            sides[mark.owner][mark.name].append(mark)

    # Fade out the overview offsets from 2× to 4×. Beyond that point only merge
    # sprites overlapping by more than the given fraction of their on-screen diameter.
    spacing = min(1.0, max(0.0, (4 - zoom) / 2))
    diameter = min(ICON, max(20, scale))
    reach = (1 - overlap) * diameter / scale
    overview = min(18, 180 / scale, 36 / min(zoom, scale / 6) ** 1.7)
    span = reach + (overview - reach) * spacing
    gap_limit = span * (1 - spacing / 2)
    blocks = []
    for owner in sorted(sides):
        for symbols in formations(sides[owner], locate, scale, span, gap_limit, spacing):
            rect = QRectF()
            for symbol in symbols:
                rect = rect.united(symbol.bounds)
            if rect.intersects(viewport) and (spacing or symbols[0].icon.intersects(viewport)):
                rect.adjust(-2, -2, 2, 2)
                blocks.append((QRectF(rect), rect, symbols))

    if spacing:
        separate(blocks, viewport)
        for original, rect, symbols in blocks:
            offset = (rect.topLeft() - original.topLeft()) * spacing
            for symbol in symbols:
                symbol.center += offset
    result = [s for _, _, group in blocks for s in group]
    if spacing < 1:
        place_badges(result, viewport)
    return result + individuals
