"""Use the selected desktop pack without adding other races to the overlay's Pack."""

from copy import copy
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ..research import key
from ..timeline import trim

# Small original silhouettes for the most common units. The label remains visible
# in the timeline and on hover, including when there is no local icon folder.
SHAPES = {
    "Zergling": (
        "M5 54 12 23 25 30 32 41 39 30 52 23 59 54 46 36 42 51 32 59 22 51 18 36Z M8 18 26 10 30 34Z M56 18 38 10 34 34Z",
        "M23 39 30 44 26 46Z M41 39 34 44 38 46Z",
    ),
    "Queen": (
        "M2 4 21 21 24 11 32 5 40 11 43 21 62 4 53 33 46 27 50 53 38 43 32 60 26 43 14 53 18 27 11 33Z",
        "M22 24 30 29 24 31Z M42 24 34 29 40 31Z M29 34H35L32 44Z",
    ),
    "Roach": (
        "M5 58 7 28 17 10 32 5 47 10 57 28 59 58 49 40 41 50 32 58 23 50 15 40Z",
        "M30 11V31L17 19Z M34 11V31L47 19Z M17 33 30 38 25 42Z M47 33 34 38 39 42Z",
    ),
    "Ravager": (
        "M5 2 23 18 32 7 41 18 59 2 54 33 60 56 45 45 32 61 19 45 4 56 10 33Z",
        "M32 17 43 29 32 44 21 29Z M12 24 18 30 14 34Z M52 24 46 30 50 34Z",
    ),
    "Baneling": (
        "M12 16Q32 0 52 16Q66 39 48 53Q32 64 16 53Q0 39 12 16Z M6 4 24 14 13 22Z M58 4 40 14 51 22Z",
        "M17 33Q17 17 32 17Q47 17 47 33Q46 46 32 48Q18 46 17 33Z",
    ),
    "Overlord": (
        "M7 25Q8 5 32 4Q56 5 57 25L47 37 50 57 39 40 32 60 25 40 14 57 17 37Z",
        "M15 19Q28 4 42 14L21 23Z M19 30H45L32 37Z",
    ),
    "Overseer": (
        "M3 19 14 21Q32 1 50 21L61 19 54 40 45 36 40 57 32 43 24 57 19 36 10 40Z",
        "M13 29Q32 9 51 29Q32 50 13 29Z",
    ),
    "Mutalisk": (
        "M2 10 25 23 32 10 39 23 62 10 53 35 44 30 37 43 32 60 27 43 20 30 11 35Z",
        "M12 19 22 26 14 28Z M52 19 42 26 50 28Z",
    ),
    "Stalker": (
        "M3 59 10 22 21 17 32 4 43 17 54 22 61 59 48 35 43 60 36 36H28L21 60 16 35Z",
        "M21 21 32 11 43 21 32 30Z",
    ),
    "Adept": (
        "M5 47 8 21 19 27 24 10 32 4 40 10 45 27 56 21 59 47 43 39 32 59 21 39Z",
        "M21 25 32 31 43 25 32 43Z M32 12 36 20 32 24 28 20Z",
    ),
    "Zealot": (
        "M3 8 21 30 19 40 13 38Z M61 8 43 30 45 40 51 38Z M22 23 32 4 42 23 39 36 53 45 32 59 11 45 25 36Z",
        "M26 23H38L32 34Z M21 44 32 47 43 44 32 53Z",
    ),
    "Sentry": (
        "M5 22 16 15 20 38 32 47 44 38 48 15 59 22 52 46 32 59 12 46Z M22 15 32 5 42 15V30L32 39 22 30Z",
        "M32 12 38 22 32 30 26 22Z",
    ),
    "Immortal": (
        "M3 12H16L19 28 32 16 45 28 48 12H61V37L52 41 57 58 42 50 38 39H26L22 50 7 58 12 41 3 37Z",
        "M7 18H13V31H7Z M51 18H57V31H51Z M24 31 32 24 40 31 32 35Z",
    ),
    "Oracle": (
        "M32 3 43 24 61 12 54 38 39 46 32 60 25 46 10 38 3 12 21 24Z",
        "M32 15 41 33 32 48 23 33Z M10 23 18 30 15 34Z M54 23 46 30 49 34Z",
    ),
    "Observer": (
        "M2 30 19 16 32 23 45 16 62 30 41 44 32 56 23 44Z",
        "M20 33Q32 17 44 33Q32 46 20 33Z",
    ),
    "Warp Prism": (
        "M2 9 24 19 32 4 40 19 62 9 51 45 38 38 32 59 26 38 13 45Z",
        "M32 14 39 28 32 43 25 28Z M11 18 20 23 15 33Z M53 18 44 23 49 33Z",
    ),
    "Phoenix": (
        "M2 12 24 31 32 3 40 31 62 12 52 42 38 39 32 58 26 39 12 42Z",
        "M32 17 36 32 32 43 28 32Z",
    ),
    "Colossus": (
        "M2 61 8 17 22 11 32 18 42 11 56 17 62 61 49 27 40 33 46 59 32 37 18 59 24 33 15 27Z",
        "M14 18 29 24 24 27Z M50 18 35 24 40 27Z",
    ),
    "Pylon": (
        "M32 2 43 25 32 46 21 25Z M4 22 20 40 32 50 44 40 60 22 51 52 32 61 13 52Z",
        "M32 10 38 25 32 36Z",
    ),
    "Gateway": (
        "M3 55 6 22 23 7 32 17 41 7 58 22 61 55 45 58 47 28 32 22 17 28 19 58Z",
        "M10 25 22 14 14 29 12 45Z M54 25 42 14 50 29 52 45Z",
    ),
    "Nexus": (
        "M2 46 16 11 21 30 32 2 43 30 48 11 62 46 32 61Z",
        "M32 15 43 40 32 53 21 40Z M10 43 16 28 17 46Z M54 43 48 28 47 46Z",
    ),
    "Hatchery": (
        "M3 28 15 38 14 12 26 24 32 7 38 24 50 12 49 38 61 28 55 52 32 59 9 52Z",
        "M16 43Q32 13 48 43L32 52Z",
    ),
}
COLORS = {
    "Terran": ("#9bceff", "#19354c"),
    "Protoss": ("#f6d586", "#42351f"),
    "Zerg": ("#ffc9c6", "#50202d"),
}


def fallback(name, race):
    color, bg = COLORS[race]
    image = QImage(80, 80, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if name in SHAPES:
            shape, detail = SHAPES[name]
            svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
            <path d="{shape}" fill="{color}" stroke="#091627" stroke-linejoin="round" stroke-width="2"/>
            <path d="{detail}" fill="{bg}"/></svg>"""
            QSvgRenderer(svg.encode("ascii")).render(p, QRectF(0, 0, 80, 80))
        else:
            p.setPen(QColor(color))
            p.setBrush(QColor(bg))
            p.drawRoundedRect(4, 4, 72, 72, 14, 14)
            words = name.split()
            code = "".join(word[0] for word in words) if len(words) > 1 else name[:2]
            font = QFont("Segoe UI", 10, QFont.Weight.Bold)
            font.setPixelSize(36 if len(code) < 3 else 28)
            p.setFont(font)
            p.drawText(image.rect(), Qt.AlignmentFlag.AlignCenter, code[:3].upper())
    return image


class BrowseArt:
    def __init__(self, pack, race, installed=None):
        self.base = pack
        self.race = race
        self.installed = installed or {}
        self.pack = copy(pack)
        self.pack.images = pack.images.copy()
        # A Terran pack preloads pictograms for missing artwork. Prefer verified
        # local research icons while keeping the user's custom pack untouched.
        for name, image in self.installed.items():
            if name in self.pack.images and name not in pack.custom:
                self.pack.images[name] = image
        self.pack.armies = {}
        self.fallbacks = set()
        self.icons = {}
        self.files = {}
        if pack.folder:
            try:
                self.files = {key(path.stem): path for path in Path(pack.folder).glob("*.png")}
            except OSError:
                pass

    def prepare(self, name):
        if name in self.pack.images:
            return
        for addon in ("Tech Lab", "Reactor"):
            if name.endswith(" " + addon):
                self.pack.images[name] = self.base.images[addon]
                return
        stem = key(name)
        for prefix in (
            "",
            "btnunit" + self.race.lower(),
            "btnbuilding" + self.race.lower(),
            "btnupgrade" + self.race.lower(),
        ):
            if path := self.files.get(prefix + stem):
                reader = QImageReader(str(path))
                if reader.size().isValid() and max(reader.size().toTuple()) <= 1024:
                    image = trim(reader.read())
                    if not image.isNull():
                        self.pack.images[name] = image
                        return
        local_name = "Warp Gate" if name == "Warp Gate research" else name
        if local_name in self.installed:
            self.pack.images[name] = self.installed[local_name]
            return
        for level in (" Level 3", " Level 2"):
            if name.endswith(level):
                base = name[: -len(level)]
                for tier in (" Level 2", " Level 1"):
                    alt = base + tier
                    if alt != name:
                        self.prepare(alt)
                        if alt not in self.fallbacks:
                            self.pack.images[name] = self.pack.images[alt]
                            return
        self.fallbacks.add(name)
        self.pack.images[name] = fallback(name, self.race)

    def icon(self, name):
        if name not in self.icons:
            self.prepare(name)
            self.icons[name] = QIcon(QPixmap.fromImage(self.pack.images[name]))
        return self.icons[name]

    def army_strip(self, units):
        for name in units:
            self.prepare(name)
        return self.pack.army_strip(units)
