import math
from functools import lru_cache
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from .artwork import default_icon
from .cue_highlights import CueHighlights, draw_badges, draw_cursor, draw_icon, draw_upgrade
from .model import STRUCTURES, groups, layout, precise, stamp
from .planning.catalog import timeline_goals
from .planning.spec import CC, MOVES, UNITS
from .research import RESEARCH, RESEARCH_NAMES
from .research import key as research_key

CC_ACCENT = "#d1adff"
ARMY_SLOT = 72


def expansion_numbers(cues):
    """A Terran opening already has its first base. Count only new foundations."""
    starts = (cue for cue in cues if cue.structure == CC)
    return {id(cue): number for number, cue in enumerate(starts, 2)}


def emblem():
    pix = QPixmap(128, 128)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#102436"))
    p.drawRoundedRect(2, 2, 124, 124, 29, 29)
    for x, y, h, color in [
        (24, 62, 35, "#52e6ca"),
        (47, 32, 65, "#52e6ca"),
        (70, 47, 50, "#8cb9ff"),
        (93, 20, 77, "#f0f9ff"),
    ]:
        p.setBrush(QColor(color))
        p.drawRoundedRect(x, y, 12, h, 5, 5)
    p.end()
    return QIcon(pix)


def trim(image):
    if image.isNull():
        return image
    alpha = image.convertToFormat(QImage.Format.Format_RGBA8888)
    data = bytes(alpha.constBits())[3::4]
    width = alpha.width()
    top, left = alpha.height(), width
    bottom = right = -1
    for y in range(alpha.height()):
        line = data[y * width : (y + 1) * width]
        visible = line.lstrip(b"\0")
        if visible:
            left = min(left, width - len(visible))
            right = max(right, len(line.rstrip(b"\0")))
            top = min(top, y)
            bottom = y
    if bottom < 0:
        return QImage()
    return image.copy(left, top, right - left, bottom - top + 1).convertToFormat(
        QImage.Format.Format_ARGB32_Premultiplied
    )


@lru_cache(maxsize=40)
def enlarged_icon(width, height, rgba):
    """Keep one 4× copy per distinct icon, prepared outside the animation loop."""
    source = Image.frombytes("RGBA", (width, height), rgba)
    # Pillow resamples RGBA in premultiplied space, keeping invisible colors out of the edges.
    large = source.resize((width * 4, height * 4), Image.Resampling.LANCZOS)
    image = QImage(large.tobytes(), *large.size, QImage.Format.Format_RGBA8888)
    return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


class Pack:
    def __init__(self, folder, *, upscale=False):
        self.folder = folder
        self.missing = []
        self.custom = set()
        self.images = {}
        self.large = {}
        self.armies = {}
        variants = {}
        if folder:
            try:
                for path in Path(folder).glob("*.png"):
                    key = path.stem.casefold().translate(str.maketrans("", "", " _-"))
                    variants.setdefault(key, path)
            except OSError:
                pass
        for move in MOVES:
            self.images[move] = default_icon(move)
        for name in (*STRUCTURES, *RESEARCH, *UNITS, "MULE", "Minerals", "Gas", "Hellbat"):
            base = name.lower().replace(" ", "")
            files = ["surveillancestation", base] if name == "Orbital Command" else [base]
            if name == "Viking":
                files.append("vikingfighter")
            if name == "Hellbat":
                files.extend(("helliontank", "hellionbattlemode", "btnunitterranhellionbattlemode"))
            if name in RESEARCH:
                _, _, tracker, aliases = RESEARCH[name]
                files = [research_key(s) for s in (name, tracker, *aliases)]
            image = QImage()
            if folder:
                for file in files:
                    path = Path(folder) / (file + ".png")
                    if not path.is_file() and file in variants:
                        path = variants[file]
                    if path.is_file():
                        raw = QImage(str(path))
                        if max(raw.width(), raw.height()) <= 1024:
                            image = trim(raw)
                            if not image.isNull():
                                break
            if not image.isNull():
                self.custom.add(name)
                if upscale and max(image.width(), image.height()) <= 76:
                    rgba = image.convertToFormat(QImage.Format.Format_RGBA8888)
                    self.large[name] = enlarged_icon(
                        rgba.width(), rgba.height(), bytes(rgba.constBits())
                    )
            elif name == "Hellbat" and "Hellion" in self.custom:
                # The Terran Hotkeys grid has one button for both modes.
                image = self.images["Hellion"]
            else:
                if folder and name in STRUCTURES:
                    self.missing.append(name)
                image = default_icon(name)
            self.images[name] = image

    def display_image(self, name, pixels):
        image = self.images[name]
        if pixels > max(image.width(), image.height()):
            return self.large.get(name, image)
        return image

    def warning(self, build=None):
        needed = {c.structure for c in build.visible} if build else set(STRUCTURES)
        missing = [s for s in self.missing if s in needed]
        if not missing:
            return ""
        return f"Using built-in artwork for {len(missing)} missing custom building icons."

    def army_strip(self, units):
        if units not in self.armies:
            strip = QPixmap(ARMY_SLOT * len(units), ARMY_SLOT)
            strip.fill(Qt.GlobalColor.transparent)
            with QPainter(strip) as painter:
                for index, kind in enumerate(units):
                    image = self.images[kind].scaled(
                        ARMY_SLOT - 4,
                        ARMY_SLOT - 4,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    painter.drawImage(
                        index * ARMY_SLOT + (ARMY_SLOT - image.width()) // 2,
                        (ARMY_SLOT - image.height()) // 2,
                        image,
                    )
            self.armies[units] = strip
        return self.armies[units]

    def icon(self, cue):
        image = self.images.get(cue if isinstance(cue, str) else cue.structure)
        return QIcon(QPixmap.fromImage(image)) if image else QIcon()


class Timeline(QWidget):
    inspected = Signal(object)
    picked = Signal(object)
    scrubbed = Signal(float)
    axis_changed = Signal()

    def __init__(self, overlay=False, *, fit=False):
        super().__init__()
        self.plan = []
        self.cutoff = 0
        self.speed = 6
        self.t = 0
        self.overlay = overlay
        self.fit = fit and not overlay
        self.ruler = False
        self.clusters = {}
        self.expansions = {}
        self.highlights = CueHighlights()
        self.rows = 2
        self.row_limit = 3
        self.show_end = not overlay
        self.drag_axis = None
        self.zoom = 1.0
        self.force_fit = False
        self.pan = None
        self.pan_limit = 0
        self.related_cue = None
        self.benchmark = None
        self.goals = ()
        self.unit_times = ()
        self.pointer = None
        self.hovered = None
        self.hovered_time = None
        if overlay:
            self.setWindowFlags(
                Qt.WindowType.Tool
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.WindowTransparentForInput
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            self.setMinimumSize(340, 90 if fit else 125)
            self.setAccessibleName("Timing preview")
            self.setMouseTracking(True)
            self.setCursor(Qt.CursorShape.SizeHorCursor)

    def load(self, build, pack, settings, *, practice=False, schedule=None):
        self.highlights = CueHighlights()
        self.drag_axis = None
        self.pan = None
        self.related_cue = None
        self.unit_times = ()
        self.clear_hover()
        self.pack = pack
        self.speed = settings.speed
        self.cutoff = build.cutoff
        self.goals = () if self.overlay else timeline_goals(build)
        self.benchmark = self.goals[0].at if self.goals else None
        # A Play overview can have precise session times. Keep the saved build
        # intact for source-based goals and use the session objects for layout.
        cues = schedule or build
        self.expansions = {} if self.overlay else expansion_numbers(cues.visible)
        self.plan = []
        self.update()
        grouped = groups(cues)
        self.clusters = {id(c): group for group in grouped if len(group) > 1 for c in group}
        self.build = build
        self.grouped = grouped
        # A recorded opening can have more than three simultaneous starts.
        # Keep every position at the configured speed. The editor and the
        # ordinary game strip retain their existing three-row validation.
        self.plan = layout(build, self.speed, clusters=grouped, row_limit=6 if practice else 3)
        self.row_limit = max(3, 1 + max((row for _, row, _, _ in self.plan), default=0))
        self.reflow()

    def set_zoom(self, factor, force_fit=False):
        self.zoom = max(1.0, factor)
        self.force_fit = force_fit
        self.pan = None
        if self.plan:
            self.reflow()
            self.axis_changed.emit()

    def reflow(self):
        if self.fit:
            # The desktop's vertical divider changes both sprite size and scale.
            # The game strip always retains the validated layout above.
            times = [group[0].at for group in self.grouped]
            span = min((b - a for a, b in zip(times, times[self.row_limit :])), default=math.inf)
            size = max(18, min(320, self.track_width // 5, self.track_height // 2 - 8))
            available = self.track_width - size - 28
            speed = available / self.cutoff
            if not self.force_fit:
                # Keep closely spaced starts selectable unless explicitly fitting all.
                speed = max(speed, min(self.speed, 20.01 / span)) * self.zoom
            self.pan_limit = round(max(0, self.cutoff * speed - available))
            if self.pan is not None:
                self.pan = min(self.pan, self.pan_limit)
            self.plan = layout(
                self.build,
                speed,
                clusters=self.grouped,
                min_gap=min(size * 0.6, speed * span * 0.9999),
                icon_size=size,
                third_row_size=max(10, self.track_height // self.row_limit - 8),
                row_limit=self.row_limit,
            )
        else:
            speed = self.speed
        self.plan_speed = speed
        self.rows = max(2, 1 + max((lane for _, lane, _, _ in self.plan), default=0))
        self.fit_practice_rows()
        if self.pointer is not None:
            self.inspect(self.pointer)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit and self.plan:
            self.reflow()
            self.axis_changed.emit()

    def group_description(self, cue):
        members = self.clusters.get(id(cue))
        if not members:
            if number := self.expansions.get(id(cue)):
                return f"Command Center #{number} starts at {precise(cue.at)}"
            return ""
        return "\n".join(f"{precise(c.at)}   {c.label}" for c in members)

    def fit_practice_rows(self):
        if not self.overlay or self.row_limit <= 3:
            return
        # Add space above the strip only while an extra row is in view.
        # The bottom lane, readout and timing line stay anchored throughout.
        head, speed = self.axis()
        focus = self.next_cue()
        self.rows = 3
        for offset, lane, size, cue in self.plan:
            x = head + offset - self.t * speed
            if cue is focus or -size < x < self.track_width:
                self.rows = max(self.rows, lane + 1)

    def seek(self, t):
        self.t = t
        self.fit_practice_rows()
        if self.fit and self.drag_axis is None and self.pan is not None:
            x = 20 + t * self.plan_speed - self.pan
            if x < 12 or x > self.width() - 24:
                self.pan = None
        if self.pointer is not None:
            self.inspect(self.pointer)
        self.update()

    @property
    def track_width(self):
        return 408 if self.overlay else self.width()

    @property
    def track_height(self):
        return (
            max(150, self.rows * 50) if self.overlay else self.height() - (24 if self.ruler else 0)
        )

    def set_ruler(self, enabled):
        if self.overlay or self.ruler == enabled:
            return
        self.ruler = enabled
        if self.fit and self.plan:
            self.reflow()
            self.axis_changed.emit()
        self.update()

    def pan_offset(self):
        if self.pan is not None:
            return self.pan
        return min(self.pan_limit, max(0, 20 + self.t * self.plan_speed - self.width() / 2))

    def pan_to(self, offset):
        if not self.fit or self.drag_axis is not None:
            return
        self.pan = max(0, min(self.pan_limit, offset))
        if self.pointer is not None:
            self.inspect(self.pointer)
        self.axis_changed.emit()
        self.update()

    def wheelEvent(self, event):
        if not self.fit or not self.pan_limit:
            super().wheelEvent(event)
            return
        pixels = event.pixelDelta()
        delta = event.angleDelta()
        amount = pixels.x() or pixels.y() or (delta.x() or delta.y()) / 120 * self.width() / 6
        self.pan_to(self.pan_offset() - amount)
        event.accept()

    def axis(self):
        """Return the playhead and pixels per second. Keep the game strip centered."""
        if self.drag_axis is not None:
            origin, speed = self.drag_axis
            return origin + self.t * speed, speed
        width = self.track_width
        if not self.fit or not self.cutoff:
            return width / 2, self.speed
        speed = self.plan_speed
        return 20 + self.t * speed - self.pan_offset(), speed

    def draw_ruler(self, p, head, speed):
        font = p.font()
        font.setPixelSize(12)
        p.setFont(font)
        step = next(
            (s for s in (5, 10, 15, 30, 60, 120, 300) if s * speed >= 68),
            60 * math.ceil(68 / (60 * speed)),
        )
        first = max(0, math.ceil((self.t - head / speed) / step) * step)
        label_y = self.track_height + 4
        for sec in range(first, self.cutoff + 1, step):
            x = round(head + speed * (sec - self.t))
            if x > self.width():
                break
            p.fillRect(x, 0, 1, label_y, QColor(152, 187, 225, 58 if sec % 60 == 0 else 24))
            p.setPen(QColor("#c5d9ec" if sec % 60 == 0 else "#93acc6"))
            p.drawText(QRect(x - 25, label_y, 50, 18), Qt.AlignmentFlag.AlignCenter, stamp(sec))

    def transform(self):
        if not self.overlay:
            return QTransform()
        scale = min(self.width() / 408, self.height() / self.track_height)
        return (
            QTransform.fromScale(scale, scale)
            if not scale
            else QTransform()
            .translate(
                (self.width() - 408 * scale) / 2, (self.height() - self.track_height * scale) / 2
            )
            .scale(scale, scale)
        )

    def sprites(self, focus=None):
        if self.t >= self.cutoff and not self.show_end:
            return
        width = self.track_width
        head, speed = self.axis()
        lane_height = self.track_height / self.rows
        pixel_scale = self.devicePixelRatioF() * self.transform().m11()
        for offset, lane, size, cue in self.plan:
            if self.fit:
                size = min(size, lane_height - 8)
            x = head + (cue.at - self.t) * speed if self.fit else head + offset - self.t * speed
            if self.overlay and cue is focus:
                # Keep the next cue in sight across a long gap. It joins the
                # moving strip at its actual position as soon as it fits.
                x = min(x, width - size - 5)
            if x >= width:
                if focus is not None and cue.at < focus.at:
                    continue
                break
            if x + size <= 0:
                continue
            image = self.pack.display_image(cue.structure, size * pixel_scale)
            ratio = size / max(image.width(), image.height())
            w, h = image.width() * ratio, image.height() * ratio
            if x + w > 0:
                y = self.track_height - (lane + 0.5) * lane_height
                yield cue, QRectF(x, y - h / 2, w, h), image

    def hit(self, point):
        if self.overlay:
            return None
        if not QRectF(self.rect()).contains(point):
            return None
        for cue, rect, _ in self.sprites():
            if id(cue) in self.expansions:
                rect = rect.adjusted(0, -3, 0, 4)
            if rect.contains(point):
                return cue
        return None

    def unit_at(self, point):
        if self.unit_times and 0 <= point.y() <= 13:
            head, speed = self.axis()
            nearest = min(
                self.unit_times, key=lambda t: abs(head + (t - self.t) * speed - point.x())
            )
            if abs(head + (nearest - self.t) * speed - point.x()) <= 6:
                return nearest
        return None

    def inspect(self, position):
        self.pointer = position
        time = self.unit_at(position) if position is not None else None
        cue = self.hit(position) if position is not None and time is None else None
        if self.hovered is not cue or self.hovered_time != time:
            self.hovered = cue
            self.hovered_time = time
            self.setToolTip(precise(time) if time is not None else self.group_description(cue))
            self.setCursor(
                Qt.CursorShape.PointingHandCursor
                if cue or time is not None
                else Qt.CursorShape.SizeHorCursor
            )
            self.inspected.emit(cue)
            self.update()

    def clear_hover(self):
        self.inspect(None)

    def mouseMoveEvent(self, event):
        if self.drag_axis is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.scrub(event.position().x())
            event.accept()
        elif not self.overlay:
            if self.drag_axis is not None:
                self.drag_axis = None
                self.axis_changed.emit()
            self.inspect(event.position())

    def leaveEvent(self, event):
        self.clear_hover()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.overlay or not self.plan or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self.clear_hover()
        if (time := self.unit_at(event.position())) is not None:
            self.scrubbed.emit(time)
        elif cue := self.hit(event.position()):
            self.picked.emit(cue)
        else:
            # Freeze the visible time range while dragging, even on a panning grid.
            head, speed = self.axis()
            self.drag_axis = (head - self.t * speed, speed)
            self.scrub(event.position().x())
        event.accept()

    def scrub(self, x):
        origin, speed = self.drag_axis
        self.scrubbed.emit(max(0.0, min(self.cutoff, (x - origin) / speed)))

    def mouseReleaseEvent(self, event):
        if self.drag_axis is not None and event.button() == Qt.MouseButton.LeftButton:
            self.drag_axis = None
            self.axis_changed.emit()
            self.update()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def draw_expansion(self, p, rect, image, number, hovered):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        accent = QColor("#f0deff" if hovered else CC_ACCENT)
        p.setPen(QPen(accent, 2 if hovered else 1.5))
        p.setBrush(QColor("#30234b"))
        p.drawRoundedRect(rect.adjusted(0.75, -3, -0.75, 3), 5, 5)
        p.drawImage(rect, image)
        font = p.font()
        font.setBold(True)
        font.setPixelSize(min(21, max(12 if self.rows == 2 else 10, round(rect.height() / 7))))
        p.setFont(font)
        text = f"CC {number}"
        if p.fontMetrics().horizontalAdvance(text) + 2 > rect.width():
            text = str(number)
        w = min(rect.width(), p.fontMetrics().horizontalAdvance(text) + 9)
        h = font.pixelSize() + 3
        badge = QRectF(rect.center().x() - w / 2, rect.bottom() + 4 - h, w, h)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawRoundedRect(badge, 3, 3)
        p.setPen(QColor("#211331"))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        p.restore()

    def next_cue(self):
        if self.highlights.coached:
            return self.highlights.focus
        head, speed = self.axis()
        for offset, _, size, cue in self.plan:
            if self.highlights.done(cue, self.t):
                continue
            x = head + offset - self.t * speed
            # Follow an outstanding cue until its last visible pixel, including
            # narrow artwork. A skipped cue must not lock the entire opening.
            image = self.pack.images[cue.structure]
            if x + size * image.width() / max(image.width(), image.height()) > 0:
                return cue
        return None

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            if self.t >= self.cutoff and not self.show_end:
                return
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setWorldTransform(self.transform())
            width = self.track_width
            height = self.track_height
            track = QRectF(0, 0, width, height + (24 if self.ruler else 0))
            p.setClipRect(track)
            p.fillRect(track, QColor(2, 9, 20, 142 if self.overlay else 202))
            if not self.plan:
                return
            head, speed = self.axis()
            if self.ruler:
                self.draw_ruler(p, head, speed)
            for i in range(1, self.rows):
                p.fillRect(
                    QRectF(0, i * height / self.rows - 0.5, width, 1), QColor(170, 213, 233, 34)
                )
            markers = [
                (head + speed * (mark.at - self.t), QColor(mark.color)) for mark in self.goals
            ]
            for goal, color in markers:
                shade = QColor(color)
                shade.setAlpha(42)
                p.fillRect(QRectF(goal - 8, 0, 16, height), shade)
                p.fillRect(QRectF(goal - 1.5, 0, 3, height), color)
            ticks = [head + speed * (t - self.t) for t in self.unit_times]
            for x in ticks:
                p.fillRect(QRectF(x - 1, 0, 2, height), QColor(100, 230, 209, 98))
            focus = self.next_cue() if self.overlay else None
            if self.overlay:
                draw_cursor(p, head, height)
            sprites = list(self.sprites(focus)) if self.overlay else self.sprites()
            for cue, rect, image in sprites:
                related = cue is self.related_cue
                if self.related_cue is not None and not related:
                    related = any(c is self.related_cue for c in self.clusters.get(id(cue), ()))
                if related:
                    p.fillRect(rect, QColor(100, 230, 209, 55))
                upgrade = cue.structure if cue.structure in RESEARCH_NAMES else None
                if self.overlay:
                    state = self.highlights.state(cue, self.t, focus)
                    draw_icon(p, rect, image, state, cue is focus, upgrade)
                elif number := self.expansions.get(id(cue)):
                    self.draw_expansion(p, rect, image, number, cue is self.hovered)
                else:
                    p.drawImage(rect, image)
                    if upgrade:
                        draw_upgrade(p, rect.toRect(), upgrade)
                if related or cue is self.hovered:
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(QColor("#69e3cb"), 2 if related else 1.5))
                    p.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 5, 5)
                if members := self.clusters.get(id(cue)):
                    p.save()
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
                    font = p.font()
                    font.setBold(True)
                    font.setPixelSize(13 if self.rows == 2 else 11)
                    p.setFont(font)
                    text = f"×{len(members)}"
                    size = p.fontMetrics().horizontalAdvance(text) + 7
                    if self.overlay:
                        # The top edge carries timing and the lower right carries the check.
                        badge = QRectF(rect.left(), rect.bottom() - 17, size, 17)
                    else:
                        badge = QRectF(rect.right() - size, max(0, rect.top() - 5), size, 17)
                    p.setBrush(QColor("#69e3cb"))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.drawRoundedRect(badge, 5, 5)
                    p.setPen(QColor("#06201e"))
                    p.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
                    p.restore()
            if not self.overlay:
                p.fillRect(QRectF(head - 1, 0, 2, height), QColor(255, 255, 255, 179))
            else:
                draw_badges(p, sprites, self.highlights, focus, self.t, width, height / self.rows)
            for x in ticks:
                p.fillRect(QRectF(x - 3, 0, 6, 10), QColor("#69e3cb"))
            for goal, color in markers:
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setBrush(color)
                p.setPen(Qt.PenStyle.NoPen)
                for y, h in ((0, 10), (height, -10)):
                    p.drawPolygon(
                        QPolygonF(
                            [QPointF(goal - 9, y), QPointF(goal + 9, y), QPointF(goal, y + h)]
                        )
                    )
        finally:
            p.end()


def strip_factor(rect):
    return min(rect.width() / 1920, rect.height() / 1080)


def placement(rect, settings, size=(408, 150)):
    # Keep icons square, while letting the insets reach both edges of any display.
    factor = strip_factor(rect)
    w = round(size[0] * factor * settings.scale)
    h = round(size[1] * factor * settings.scale)
    x = max(rect.x(), rect.right() + 1 - round(settings.right * rect.width() / 1920) - w)
    y = max(rect.y(), rect.bottom() + 1 - round(settings.bottom * rect.height() / 1080) - h)
    return QRect(x, y, w, h)
