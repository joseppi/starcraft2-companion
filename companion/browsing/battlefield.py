"""Local replay terrain and the recorded layer of the Watch camera."""

import re
import sqlite3
from collections import Counter, defaultdict
from functools import lru_cache
from hashlib import sha256
from itertools import chain, product
from math import cos, hypot, pi, sin, tau
from pathlib import Path, PureWindowsPath

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPen

from .. import map_depot, map_preview
from ..imports import decode_replay
from ..model import stamp
from ..opponents.tracker import FPS
from ..play.battle_camera import BattleCamera, scheme
from ..play.ticket_art import line
from ..producer_replay import ProducerReplay
from ..replay_workers import MAP_WORKERS
from . import index
from .army_groups import ICON, Symbol, army_symbols, is_army
from .match_data import with_battlefield


def _local_map_data(catalog, folder, key):
    try:
        return catalog.map_data(key)
    except Exception:
        from ..opponents.tickets import checked

        bot_map = folder / "practice" / "bot-matches" / "maps" / f"{key[:20]}.SC2Map"
        if content := checked(bot_map, key, map_depot.MAX_MAP):
            return content
        raise


@lru_cache(maxsize=3)
def local_terrain(folder, key):
    """Use only the exact edition. The regular hover helper can download on a miss."""
    folder = Path(folder)
    if not key or not map_depot.DIGEST.fullmatch(key):
        raise ValueError("Missing map digest.")
    from ..play import queenbot
    from ..play.client import SUPPORTED_BUILD
    from ..play.roster import Catalog

    catalog = Catalog(folder, queenbot.PROJECT / "local/replay-opponents", SUPPORTED_BUILD)
    try:
        return map_preview.load(_local_map_data(catalog, folder, key), detailed=True)[0]
    except Exception:  # Missing or unreadable local archive.
        path = folder / "map-previews" / f"v1-{key}.png"
        if path.is_file() and (cached := map_preview.cached_preview(path)) and cached.bounds:
            return cached
        raise


def _resolve_prefix(folder, stem):
    if len(stem) == 64:
        return stem
    from ..play import queenbot

    bot_map = folder / "practice" / "bot-matches" / "maps" / f"{stem}.SC2Map"
    if bot_map.is_file() and not bot_map.is_symlink():
        try:
            with bot_map.open("rb") as stream:
                data = stream.read(map_depot.MAX_MAP + 1)
            if len(data) <= map_depot.MAX_MAP:
                full = sha256(data).hexdigest()
                if full.startswith(stem):
                    return full
        except OSError:
            pass
    for root in (folder / "opponents" / "maps", queenbot.PROJECT / "local/replay-opponents/maps"):
        if root.is_dir():
            for candidate in root.glob(f"{stem}*.s2ma"):
                if map_depot.DIGEST.fullmatch(candidate.stem) and candidate.stem.startswith(stem):
                    return candidate.stem
    return ""


def _terrain_key(folder, match, archive, store):
    if match.map_hash and map_depot.DIGEST.fullmatch(match.map_hash):
        return match.map_hash
    try:
        with (folder / "map-previews" / "refs" / match.origin).open("rb") as stream:
            key = stream.read(65).decode("ascii")
        if map_depot.DIGEST.fullmatch(key):
            return key
    except (OSError, UnicodeError):
        pass
    try:
        raw = archive.original(match.origin) if archive is not None else None
        if raw is None and (store is not None or match.source):
            raw = index.original(store, match.origin, path=match.source)
        if raw and sha256(raw).hexdigest() == match.origin:
            game = decode_replay(raw, tracker=ProducerReplay)
            desc = game.raw_data["replay.initData"]["game_description"]
            path = PureWindowsPath(desc.get("map_file_name", ""))
            if (
                path.suffix.casefold() == ".sc2map"
                and re.fullmatch(r"[a-f0-9]{20}|[a-f0-9]{64}", path.stem)
                and (resolved := _resolve_prefix(folder, path.stem))
            ):
                map_depot.remember_map(folder, match.origin, resolved)
                return resolved
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, KeyError):
        pass
    if match.pair:
        return map_depot.LADDER.get(match.pair[0].card.map_name, "")
    return ""


def prepare(folder, match, archive, store=None):
    folder = Path(folder)
    match = with_battlefield(match, archive, store)
    key = _terrain_key(folder, match, archive, store)
    try:
        terrain = local_terrain(folder, key)
    except Exception:  # noqa: BLE001 - malformed MPQs raise parser-specific exceptions.
        terrain = None
    return match, terrain, match.battlefield.battles(match.end)


SMALL = {
    "Pylon",
    "Supply Depot",
    "Missile Turret",
    "Sensor Tower",
    "Photon Cannon",
    "Shield Battery",
    "Spine Crawler",
    "Spore Crawler",
    "Spire",
    "Greater Spire",
    "Dark Shrine",
    "Auto-Turret",
    "Stasis Ward",
}


def marker_pixels(mark, pixels_per_tile):
    """Size the foreground on the physical display, independently of the terrain bitmap."""
    if mark.role == "army":
        tiles = 1.15 if mark.name in MAP_WORKERS else 1.45
        return min(70, max(5, round(tiles * pixels_per_tile)))
    if mark.role == "base":
        tiles = 4.65
    elif mark.name == "Creep Tumor":
        tiles = 1.1
    elif mark.name in SMALL or mark.name.endswith(("Reactor", "Tech Lab")):
        tiles = 1.95
    else:
        tiles = 2.85
    return min(86, max(8, round(tiles * pixels_per_tile)))


def icon_tile(art, name, pixels):
    """Filter small icons once at the target pixel size, including fractional DPI."""
    art.prepare(name)
    return art.pack.images[name].scaled(
        pixels,
        pixels,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


def troop_centers(mobile, locate, scale):
    """Fan out icons sharing a tracker cell. Keep the recorded point at the center."""
    counts = Counter((m.x, m.y) for m in mobile)
    seen = Counter()
    for mark in mobile:
        key = mark.x, mark.y
        q = locate(mark)
        count = counts[key]
        if count > 1:
            angle = tau * seen[key] / count
            seen[key] += 1
            radius = min(0.9, 0.38 / sin(pi / count)) * scale
            q += QPointF(cos(angle), sin(angle)) * radius
        yield mark, q


def repair_symbol(crew, center, markers, viewport):
    """Keep the count next to its target, even when the building icon hits its size cap."""
    for symbol in markers:
        site = symbol.members[0]
        if site.role != "base" or site.owner != crew[0].owner:
            continue
        if hypot(site.x - crew[0].x, site.y - crew[0].y) <= 1:
            offset = (symbol.size + ICON) / 2 + 4
            side = -1 if symbol.center.x() >= offset + ICON / 2 else 1
            center = symbol.center + QPointF(side * offset, 0)
            break
    result = Symbol(crew, center, ICON)
    bounds = result.bounds
    center.setX(max(ICON / 2, min(center.x(), viewport.width() - ICON / 2)))
    center.setY(max(ICON / 2, min(center.y(), viewport.height() - bounds.height() + ICON / 2)))
    return result


class ReplayCamera(BattleCamera):
    report_clicked = Signal(int)
    fitted = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(120, 110)
        self.setAccessibleName(
            "Replay battlefield. Drag or use arrows to pan. Scroll to zoom. Home fits the map."
        )
        self.icon_tile = lru_cache(maxsize=384)(icon_tile)
        self.clear()

    def clear(self, message="Loading replay map…"):
        self.empty_message = message
        self.bounds = self.tile = self.field = self.scene = self.drag = None
        self.landmarks = None
        self.motion = None
        self.mobile = ()
        self.reports = ()
        self.report_hits = []
        self.labels = []
        self.hits.clear()
        self.icon_tile.cache_clear()
        self.setToolTip("")
        self.reset()

    def bind(self, match, terrain, art, order):
        self.clear("No positions recorded in this replay.")
        sides = tuple(r.card for r in match.pair)
        colors = scheme(sides)
        self.sides = tuple(sides[i] for i in order)
        self.colors = tuple(colors[i] for i in order)
        self.slots = {s.pid: i for i, s in enumerate(self.sides)}
        self.art = art
        self.field = match.battlefield
        self.motion = match.motion
        if not (bounds := self.field.bounds):
            return
        self.tile = terrain.image if terrain else None
        if isinstance(terrain, map_preview.ReplayPreview):
            self.landmarks = terrain.landmarks
        self.bounds = terrain.bounds if terrain else bounds

    def seek(self, frame):
        if self.field:
            self.frame = frame
            self.scene = self.field.at(frame)
            self.mobile = (
                self.motion.on_map(frame)
                if self.motion is not None
                else tuple(
                    m
                    for m in chain(self.scene.births, self.scene.sightings)
                    if m.name not in MAP_WORKERS
                )
            )
            if self.field.recorded is not None:
                self.mobile = self.field.recorded.on_map(frame, self.mobile)
            self.update()

    def reset(self):
        focused = getattr(self, "focused", None)
        self.focused = None
        super().reset()
        if focused is not None:
            self.fitted.emit()

    def focus_battle(self, battle):
        if not self.bounds:
            return
        self.focused = battle.number
        x0, y0, x1, y1 = self.bounds
        xs = [m.x for m in battle.losses]
        ys = [m.y for m in battle.losses]
        x = (min(xs) + max(xs)) / 2
        y = (min(ys) + max(ys)) / 2
        self.center = QPointF((x - x0) / (x1 - x0), (y1 - y) / (y1 - y0))
        fit = min(self.width() / (x1 - x0), self.height() / (y1 - y0))
        scale = min(
            self.width() / (max(xs) - min(xs) + 24),
            self.height() / (max(ys) - min(ys) + 24),
        )
        self.zoom = max(1.0, min(4.0, scale / fit))
        self.drag = None
        self.limit()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            for rect, number in self.report_hits:
                if rect.contains(event.position().toPoint()) and any(
                    b.number == number for b in self.reports
                ):
                    self.report_clicked.emit(number)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def icon_pack(self, index):
        return self.art[self.sides[index].race]

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.drag is None:
            for rect, tip in self.labels:
                if rect.contains(event.position().toPoint()):
                    self.setToolTip(tip)
                    break

    def paint_markers(self, p, locate, scale, clip):
        self.labels.clear()
        self.report_hits.clear()
        if self.scene is None:
            return
        ratio = self.devicePixelRatioF()
        sites = ((mark, locate(mark)) for mark in self.scene.structures)
        # A repair order locates the building, not each worker around it.
        crews = defaultdict(list)
        individuals = []
        for mark in self.mobile:
            if mark.repair_order:
                crews[mark.owner, mark.name, mark.x, mark.y].append(mark)
            elif not is_army(mark):
                individuals.append(mark)
        troops = troop_centers(individuals, locate, min(70 / ratio, 1.45 * scale))
        markers = [
            Symbol([mark], q, marker_pixels(mark, scale * ratio) / ratio)
            for mark, q in chain(sites, troops)
            if clip.contains(q)
        ]
        markers.extend(army_symbols(self.mobile, locate, scale, self.zoom, QRectF(self.rect())))
        for crew in crews.values():
            center = locate(crew[0])
            if self.rect().contains(center.toPoint()):
                markers.append(repair_symbol(crew, center, markers, self.rect()))
        if self.reports:
            # Keep the text beside the action and draw the lines underneath the icons.
            occupied = [symbol.bounds for symbol in markers]
            fights = []
            for battle in self.reports:
                first = battle.losses[0]
                x, y = battle.center
                center = locate(first) + QPointF(x - first.x, first.y - y) * scale
                if self.rect().contains(center.toPoint()):
                    fights.append((center, battle))
                    occupied.append(QRectF(center.x() - 8, center.y() - 8, 16, 16))
            for center, battle in fights:
                self.annotate(p, center, battle, occupied)
        counts = []
        for symbol in markers:
            mark, q = symbol.members[0], symbol.center
            i = self.slots[mark.owner]
            r = self.paint_icon(p, mark, q, i, round(symbol.size * ratio), ratio)
            name = mark.name
            status = "" if mark.ready else " · Under construction"
            count = len(symbol.members)
            if count > 1:
                name = f"{count} × {name}"
            if mark.repair_order:
                status = " · Repair order · Estimated position"
            elif count > 1:
                estimated = sum(m.estimated for m in symbol.members)
                status = f" · {estimated} of {count} positions estimated" if estimated else ""
            elif mark.role == "army":
                status = (
                    " · Estimated position"
                    if mark.estimated
                    else " · Last seen at " + stamp(mark.frame / FPS)
                )
            tip = f"{self.sides[i].player} · {name}{status}"
            self.hits.append((q, max(3, r), tip))
            if count > 1:
                counts.append((symbol.badge.toRect(), self.colors[i], count, tip))
        # Close-up sprites can intentionally overlap. Keep their counts on top.
        for badge, color, count, tip in counts:
            p.setPen(QPen(QColor(color), 1))
            p.setBrush(QColor("#071220"))
            p.drawRoundedRect(badge, 6, 6)
            line(p, badge, str(count), 16, "#ffffff", True, Qt.AlignmentFlag.AlignCenter)
            self.labels.append((badge, tip))
        if self.tile is None:
            rect = QRect(6, 6, min(self.width() - 12, 208), 26)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#101b2c"))
            p.drawRoundedRect(rect, 5, 5)
            line(
                p,
                rect,
                "Schematic · Terrain unavailable",
                12,
                "#dbe6f8",
                False,
                Qt.AlignmentFlag.AlignCenter,
            )

    def paint_icon(self, p, mark, q, index, size, ratio):
        mobile = mark.role == "army"
        color = QColor(self.colors[index])
        r = size / (2 * ratio)
        if mobile and size < 9:
            p.setPen(QPen(QColor("#071220"), 1 / ratio))
            p.setBrush(color)
            p.drawEllipse(q, r, r)
            return r
        border = 1 if size < 17 else 1.5 if size < 34 else 2
        pen = QPen(color, border / ratio)
        if not mark.ready:
            pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(color.darker(500))
        if mobile:
            p.drawEllipse(q, r, r)
        else:
            p.drawRoundedRect(QRectF(q.x() - r, q.y() - r, 2 * r, 2 * r), r * 0.28, r * 0.28)
        image = self.icon_tile(self.icon_pack(index), mark.name, size - round(border))
        target = QRectF(
            round(q.x() * ratio - image.width() / 2) / ratio,
            round(q.y() * ratio - image.height() / 2) / ratio,
            image.width() / ratio,
            image.height() / ratio,
        )
        p.drawImage(target, image)
        return r

    def annotate(self, p, center, battle, occupied):
        live = battle.closed is None
        focused = battle.number == self.focused
        counts = [battle.counts(s.pid) for s in self.sides]
        width = max(36, 12 * len(battle.label) + 10)
        if live and self.width() > 210:
            width += sum(20 + 8 * len(str(c.total())) for c in counts)
        color = QColor("#ffcf74" if live else "#71e5ce")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(color, 2 if focused else 1.4, Qt.PenStyle.DashLine))
        p.drawEllipse(center, 20 if focused else 11, 20 if focused else 11)
        # Prefer an empty callout beside the fight, trying the opposite side near edges.
        x, y = round(center.x()), round(center.y())
        # A mixed army can fill several columns. Try beyond it before hiding the loss total.
        for offset, dy in product((49, 105, 161), (44, -44, 80, -80, 116, -116)):
            for sign in (-1, 1):
                left = x + offset if sign > 0 else x - offset - width
                rect = QRect(left, y + dy - 15, width, 30)
                padded = QRectF(rect.adjusted(-4, -4, 4, 4))
                if not self.rect().contains(rect) or any(o.intersects(padded) for o in occupied):
                    continue
                edge = rect.left() if sign > 0 else rect.right()
                path = QPainterPath(center)
                path.lineTo(edge - sign * 14, y + dy)
                path.lineTo(edge, y + dy)
                if not any(
                    path.intersects(QRectF(r.adjusted(-3, -3, 3, 3))) for r, _ in self.labels
                ):
                    break
            else:
                continue
            break
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(color, 2))
            p.drawEllipse(center, 7, 7)
            rect = QRect(x - 8, y - 8, 16, 16)
        if rect.width() == width:
            occupied.append(path)
            p.setBrush(Qt.BrushStyle.NoBrush)
            for shade, weight in ((QColor("#141726"), 4), (color, 1.6)):
                p.setPen(QPen(shade, weight))
                p.drawPath(path)
            p.setPen(QPen(color, 1))
            p.setBrush(QColor("#183f43" if focused else "#0a1927"))
            p.drawRoundedRect(rect, 7, 7)
            name = QRect(rect)
            if live and self.width() > 210:
                name.setWidth(max(36, 12 * len(battle.label) + 10))
                left = name.right()
                for i, losses in enumerate(counts):
                    n = losses.total()
                    box = QRect(left, rect.y(), 20 + 8 * len(str(n)), rect.height())
                    line(
                        p,
                        box,
                        f"−{n}" if n else "0",
                        14,
                        self.colors[i],
                        True,
                        Qt.AlignmentFlag.AlignCenter,
                    )
                    left += box.width()
            line(p, name, battle.label, 14, color, True, Qt.AlignmentFlag.AlignCenter)
        self.report_hits.append((rect, battle.number))
        occupied.append(QRectF(rect))
        status = "In progress" if live else "Battle report"
        details = [f"{battle.label} · {status} · {stamp(battle.start / FPS)}"]
        for side, losses in zip(self.sides, counts, strict=True):
            if losses:
                details.append(
                    side.player + " · " + ", ".join(f"{n} × {k}" for k, n in losses.items())
                )
        details.append("Click to fit the map" if focused else "Click to focus")
        self.labels.append((rect, "\n".join(details)))
