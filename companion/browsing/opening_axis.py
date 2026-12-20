"""Opening-only landmarks. Match timelines have different filtering and counting rules."""

from dataclasses import dataclass

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QSlider

from ..cue_highlights import draw_upgrade
from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..planning.cards import loss_tint
from ..planning.reference import GAME5_HASH
from .openings import Step

# These are pairs of command and birth loops, not production durations. In this
# exact replay only, match Dark's repeated 6146 and 7744 commands to all births.
# Every Overlord command coincides with an Egg. The second Queen was queued.
# The final three Queen orders finish just outside the opening.
GAME5_ORDERS = {
    "Overlord": (
        (274, 674),
        (2534, 2934),
        (3471, 3871),
        (4344, 4744),
        (5223, 5623),
        (5266, 5666),
        (5806, 6206),
        (7290, 7690),
        (7318, 7718),
        (7348, 7748),
        (7456, 7856),
        (7570, 7970),
    ),
    "Queen": (
        (2163, 2963),
        (2762, 3762),
        (3371, 4171),
        (4948, 5748),
        (4951, 5751),
        (6028, 6828),
        (6119, 6919),
        (6876, 7676),
        (9448, 10248),
        (9454, 10254),
        (9464, 10264),
    ),
}


def opening_steps(recording):
    """Keep the original production events intact. Supply at birth isn't supply at order."""
    card = recording.card
    if (card.origin, card.pid) != (GAME5_HASH, 2):
        return recording.steps
    steps = list(recording.steps)
    for kind, pairs in GAME5_ORDERS.items():
        existing = [s for s in steps if s.name == kind]
        if not existing or [s.ready or s.frame for s in existing] != [
            ready for _, ready in pairs if ready <= card.end
        ]:
            continue
        steps = [s for s in steps if s.name != kind]
        for start, ready in pairs:
            if start <= card.end and ready <= (card.frames or card.end):
                steps.append(
                    Step(
                        frame=start,
                        ready=ready,
                        name=kind,
                        action="Overlord" if kind == "Overlord" else "Unit",
                    )
                )
    return tuple(sorted(steps, key=lambda s: s.frame))


def clock(frame):
    return stamp(frame / FPS)


def time_text(frame):
    return precise(frame / FPS)


def upgrade_timing(name, ready, research):
    finish = f"Upgrade ready {time_text(ready)}"
    for order in research or ():
        if order.name == name and order.ready == ready:
            return f"Ordered {time_text(order.frame)}   →   {finish}"
    return finish


def landmark(step):
    return step.action in {"Build", "Morph", "Upgrade", "Overlord"} or (
        step.action == "Unit" and step.name in {"Queen", "Overlord"}
    )


@dataclass(frozen=True)
class Group:
    steps: tuple[Step, ...]

    @property
    def name(self):
        return self.steps[0].name

    @property
    def count(self):
        return sum(s.count for s in self.steps)

    @property
    def center(self):
        return (self.steps[0].frame + self.steps[-1].frame) / 2

    def tooltip(self, *, reviewed_orders=False, research=()):
        rows = [self.name + (f"  × {self.count}" if self.count > 1 else "")]
        for step in self.steps:
            if step.action == "Upgrade" and step.ready is None:
                text = upgrade_timing(step.name, step.frame, research)
            elif step.ready is None:
                text = f"Completed   {time_text(step.frame)}"
            else:
                action = "Started" if step.action == "Build" else "Ordered"
                if step.action == "Overlord" and not reviewed_orders:
                    action = "Egg started"
                text = f"{action}   {time_text(step.frame)}    →    Ready   {time_text(step.ready)}"
            rows.append(text + (f"  × {step.count}" if step.count > 1 else ""))
        return "\n".join(rows)


def groups(steps, gap=16 * FPS):
    """Keep the original members of a cluster, measured from its first start."""
    result, recent = [], {}
    for step in steps:
        if not landmark(step):
            continue
        key = step.name, step.action
        batch = recent.get(key)
        if not batch or step.frame - batch[0].frame > gap:
            batch = recent[key] = []
            result.append(batch)
        batch.append(step)
    return tuple(sorted((Group(tuple(g)) for g in result), key=lambda g: g.center))


def preferred_lane(step, rows=3):
    if step.name in {"Supply Depot", "Pylon", "Overlord"}:
        return rows - 1
    if rows >= 4 and step.name in {"Extractor", "Refinery", "Assimilator", "Queen"}:
        return rows - 2
    if rows >= 5 and step.name in {"Command Center", "Hatchery", "Nexus"}:
        return rows - 3
    if step.action == "Build" and step.name not in {"Extractor", "Refinery", "Assimilator"}:
        return 1
    return 0


def _number(p, rect, text, size, loss=False):
    """Keep double digits legible over light and dark sprites."""
    font = QFont("Segoe UI", -1, QFont.Weight.Bold)
    font.setPixelSize(size)
    path = QPainterPath()
    path.addText(0, 0, font, text)
    bounds = path.boundingRect()
    p.save()
    p.translate(rect.center().x(), rect.top() + 2 if loss else rect.bottom() - 2)
    scale = min(1.0, (rect.width() - 3) / max(1, bounds.width()))
    p.scale(scale, scale)
    path.translate(-bounds.center().x(), -(bounds.top() if loss else bounds.bottom()))
    pen = QPen(QColor("#07101e"), max(2, size * 0.16))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.strokePath(path, pen)
    p.fillPath(path, QColor("#ff9991" if loss else "#f9fcff"))
    p.restore()


_SCALED_ICONS = {}


def _scaled_icon(image, pw, ph):
    if image.width() <= pw and image.height() <= ph:
        return image
    key = (image.cacheKey(), pw, ph)
    scaled = _SCALED_ICONS.get(key)
    if scaled is None:
        if len(_SCALED_ICONS) >= 512:
            _SCALED_ICONS.clear()
        scaled = image.scaled(
            pw, ph, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        _SCALED_ICONS[key] = scaled
    return scaled


def paint_icon(painter, art, rect, name, count=None, lost=0):
    """Paint a local SC2 icon with optional stock and loss overlays."""
    if not rect.isValid():
        return
    art.prepare(name)
    image = art.pack.images[name]
    if lost:
        image = loss_tint(image)
    target = QRect(rect)
    target.setSize(image.size().scaled(rect.size(), Qt.AspectRatioMode.KeepAspectRatio))
    target.moveCenter(rect.center())
    device = painter.device()
    dpr = device.devicePixelRatioF() if device is not None else 1.0
    drawn = _scaled_icon(
        image, max(1, round(target.width() * dpr)), max(1, round(target.height() * dpr))
    )
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    painter.drawImage(target, drawn)
    if count is not None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = min(60, max(12, round(min(rect.width(), rect.height()) * 0.40)))
        _number(painter, rect, str(count), size)
        if lost:
            _number(painter, rect, f"−{lost}", max(11, round(size * 0.8)), True)
    painter.restore()


def paint_upgrade(p, art, rect, name):
    side = min(rect.width(), rect.height())
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    radius = max(3, side // 7)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#211e19"))
    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
    inset = max(2, side // 16)
    paint_icon(p, art, rect.adjusted(inset, inset, -inset, -inset), name)
    draw_upgrade(p, rect, name)
    p.restore()


def _spread(centers, size, width):
    """Resolve collisions in both directions so clusters stay near their starts."""
    left, right = [], []
    for x in centers:
        left.append(max(x, left[-1] + size) if left else x)
    for x in reversed(centers):
        right.append(min(x, right[-1] - size) if right else x)
    for i, (a, b) in enumerate(zip(left, reversed(right), strict=True)):
        minimum = size // 2 + i * size
        maximum = minimum + width - size * len(centers)
        # Rounding half to even can put two odd-width markers one pixel too close.
        yield max(minimum, min(maximum, (a + b) // 2))


def placed(groups, width, height, x_at, rows=3, minimum=29):
    """Never evict another building to fit a larger icon."""
    if not groups or width < rows or height < rows:
        return
    max_size = min(108, height // rows, width // ((len(groups) + rows - 1) // rows))
    if not max_size:
        return
    targets = [(g, x_at(g.center), preferred_lane(g.steps[0], rows)) for g in groups]
    for size in range(max_size, min(max_size, minimum) - 1, -1):
        lanes = [[] for _ in range(rows)]
        for group, x, preferred in targets:
            choices = []
            for i, entries in enumerate(lanes):
                if len(entries) < width // size:
                    last = entries[-1][1] if entries else -size
                    choices.append((max(0, last + size - x) + (0 if preferred == i else 2), i))
            _, lane = min(choices)
            lanes[lane].append((group, x))
        layout = []
        drift = 0
        for i, entries in enumerate(lanes):
            y = (2 * i + 1) * height // (2 * rows)
            centers = _spread([x for _, x in entries], size, width)
            for (group, actual), x in zip(entries, centers, strict=True):
                area = QRect(x - size // 2, y - size // 2, size, size)
                layout.append((area, group))
                drift = max(drift, abs(actual - x))
        if drift < size * 0.52:
            break
    yield from layout


def axis_layout(steps, width, height, end, x_at):
    """Spend extra height on separate landmarks before compressing dense finishes.

    The opening still spans the whole panel. Keep exact ticks under moved
    sprites instead of letting a late cluster displace the first few minutes.
    """
    per_pixel = end / max(1, x_at(end) - x_at(0))
    gap = max(16 * FPS, min(42 * FPS, 36 * per_pixel))
    normal = 5 if height >= 425 else 4 if height >= 245 else 3
    dense = normal + 1 if height >= 88 else normal
    preferred = max(29, min(72, height // (normal + 1)))
    for rows, spacing, minimum, tolerance in (
        (normal, 16 * FPS, preferred, 0.70),
        (normal, gap, preferred - 1, 0.78),
        (dense, gap, 22, 1.10),
        (dense, max(gap, min(48 * FPS, 48 * per_pixel)), 22, 1.10),
    ):
        batches = groups(steps, spacing)
        hits = tuple(placed(batches, width, height, x_at, rows, minimum))
        if all(
            abs(rect.center().x() - x_at(g.center)) <= rect.width() * tolerance for rect, g in hits
        ):
            break
    return rows, batches, hits


class Track(QSlider):
    """Seek in game loops. A group is a visual aid, never a change to the clock."""

    def __init__(self, *, interactive=True):
        super().__init__(Qt.Orientation.Horizontal)
        self.interactive = interactive
        self.setAccessibleName("Opening timeline in game loops")
        self.setAccessibleDescription("Drag or use arrow keys to seek. Hover for exact times.")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(116)
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setMouseTracking(True)
        else:
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.setMouseTracking(False)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSingleStep(round(FPS))
        self.setPageStep(round(15 * FPS))
        self.setRange(0, 0)
        self.start = 25
        self.steps = self.groups = self.hits = self.losses = ()
        self.goal = 0

    def load(self, steps, art, goal, losses, *, reviewed_orders=False, research=()):
        self.steps, self.art, self.goal = steps, art, goal
        self.reviewed_orders = reviewed_orders
        self.research = research
        for step in steps:
            if landmark(step):
                art.prepare(step.name)
        self.losses = tuple(at for at in losses if at <= self.maximum())
        self.reflow()
        self.update()

    def x_at(self, frame):
        span = max(1, self.width() - 2 * self.start)
        return self.start + round(span * frame / max(1, self.maximum()))

    def frame(self, x):
        fraction = (x - self.start) / max(1, self.width() - 2 * self.start)
        return round(max(0, min(1, fraction)) * self.maximum())

    def reflow(self):
        self.start = max(25, min(54, self.width() // 46, self.height() // 7))
        self.ruler_height = max(20, self.fontMetrics().height() + 1)
        self.floor = self.height() - self.ruler_height - (11 if self.interactive else 4)
        self.lanes, self.groups, self.hits = axis_layout(
            self.steps, self.width(), self.floor - 7, self.maximum(), self.x_at
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            point = event.position().toPoint()
            frame = self.frame(point.x())
            for rect, group in self.hits:
                if rect.contains(point):
                    frame = min(group.steps, key=lambda step: abs(step.frame - frame)).frame
                    break
            self.setValue(frame)
            event.accept()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.setValue(self.frame(pos.x()))
            return
        for rect, group in self.hits:
            if rect.contains(pos):
                self.setToolTip(
                    group.tooltip(reviewed_orders=self.reviewed_orders, research=self.research)
                )
                return
        nearby = []
        if self.floor - 7 <= pos.y() <= self.floor:
            nearby = [time_text(t) for t in self.losses if abs(self.x_at(t) - pos.x()) < 4]
        self.setToolTip(
            "Units lost\n" + "\n".join(nearby) if nearby else time_text(self.frame(pos.x()))
        )

    def paintEvent(self, event):
        with QPainter(self) as p:
            if not self.maximum():
                p.setPen(QColor("#b4c8dd"))
                p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "No opening events recorded")
                return
            start, end = self.start, self.x_at(self.maximum())
            bottom = self.floor
            p.fillRect(0, 0, self.width(), bottom, QColor("#0a1422"))
            font = QFont("Consolas")
            font.setPixelSize(max(13, self.font().pixelSize()))
            p.setFont(font)
            margin = p.fontMetrics().horizontalAdvance("0:00") + 12
            every = 15 if self.maximum() < 90 * FPS else 60
            while self.x_at(every * FPS) - start < margin:
                every *= 2
            for at in [*range(0, self.maximum(), round(every * FPS)), self.maximum()]:
                x = self.x_at(at)
                if at != self.maximum() and end - x < margin:
                    continue
                p.setPen(QColor("#2b4056"))
                p.drawLine(x, 0, x, bottom)
                p.setPen(QColor("#b4c8dd"))
                p.drawText(
                    QRect(x - self.start, bottom, 2 * self.start, self.ruler_height),
                    Qt.AlignmentFlag.AlignCenter,
                    clock(at),
                )
            for i in range(1, self.lanes):
                p.fillRect(
                    0, round(i * (bottom - 7) / self.lanes), self.width(), 1, QColor("#1b2b3d")
                )
            if not self.groups:
                p.setPen(QColor("#b4c8dd"))
                p.drawText(
                    0,
                    0,
                    self.width(),
                    bottom,
                    Qt.AlignmentFlag.AlignCenter,
                    "No opening landmarks recorded",
                )
            for at in self.losses:
                p.fillRect(self.x_at(at) - 1, bottom - 7, 3, 7, QColor("#ff807e"))
            if self.goal <= self.maximum():
                p.fillRect(self.x_at(self.goal) - 1, 0, 2, bottom, QColor("#f2c469"))
            cursor = self.x_at(self.value())
            if self.interactive:
                p.fillRect(cursor - 1, 0, 2, bottom, QColor("#8aeeda"))
            for rect, group in self.hits:
                total = group.count if group.count > 1 else None
                if group.steps[0].action == "Upgrade":
                    paint_upgrade(p, self.art, rect, group.name)
                else:
                    paint_icon(p, self.art, rect, group.name, total)
                first, last = self.x_at(group.steps[0].frame), self.x_at(group.steps[-1].frame)
                if last - first >= 4 or abs(rect.center().x() - first) > 5:
                    y = rect.bottom()
                    p.setPen(QColor("#9db9d3"))
                    p.drawLine(min(first, rect.center().x()), y, max(last, rect.center().x()), y)
                    for step in group.steps:
                        x = self.x_at(step.frame)
                        p.drawLine(x, y - 2, x, y + 1)
            if not self.interactive:
                return
            y = self.height() - 8
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#415672"))
            p.drawRoundedRect(start, y - 2, end - start, 5, 2, 2)
            p.setBrush(QColor("#68e5ce"))
            p.drawRoundedRect(start, y - 2, cursor - start, 5, 2, 2)
            p.drawEllipse(cursor - 4, 0, 8, 8)
            p.setPen(QPen(QColor("#fff" if self.hasFocus() else "#68e5ce"), 2))
            p.setBrush(QColor("#e6fffa"))
            p.drawEllipse(cursor - 6, y - 6, 12, 12)
