"""Recognise the Terran Hotkeys screen and copy only the visible icon tiles."""

from statistics import median

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QImageReader, QPainter

# SC2 centres its menu and scales it with game height. Coordinates refer to 2560 × 1440.
UNITS = (
    "SCV",
    "MULE",
    "Marine",
    "Reaper",
    "Marauder",
    "Ghost",
    "Hellion",
    "Widow Mine",
    "Siege Tank",
    "Cyclone",
    "Thor",
    "Viking",
    "Medivac",
    "Liberator",
    "Raven",
    "Banshee",
    "Battlecruiser",
)
BUILDINGS = (
    "Command Center",
    "Orbital Command",
    "Planetary Fortress",
    "Refinery",
    "Supply Depot",
    "Barracks",
    "Engineering Bay",
    "Bunker",
    "Missile Turret",
    "Sensor Tower",
    "Ghost Academy",
    "Factory",
    "Armory",
    "Starport",
    "Fusion Core",
    "Tech Lab",
    "Reactor",
)
UPGRADES = (
    "Infantry Weapons Level 1",
    "Infantry Armor Level 1",
    "Hi-Sec Auto Tracking",
    "Neosteel Armor",
)
WRONG_SCREEN = "Open Hotkeys → Terran and capture the full game window without cropping."


def check_size(size):
    if size.width() * size.height() > 36_000_000:
        raise ValueError("Choose a screenshot up to 36 megapixels.")
    if size.height() < 540 or size.width() < 1.32 * size.height():
        raise ValueError(WRONG_SCREEN)


def read_screenshot(path):
    reader = QImageReader(str(path))
    if reader.format() not in (b"png", b"jpeg") or not reader.size().isValid():
        raise ValueError("Choose a readable PNG or JPEG screenshot.")
    check_size(reader.size())
    return reader.read()


class _Screen:
    def __init__(self, image):
        self.image = image
        self.scale = image.height() / 1440
        self.left = image.width() / 2 - 1280 * self.scale

    def border(self, x, y):
        # Sample a short strip across the top rim. Take a local peak to tolerate
        # resampling, JPEG compression and pixel rounding at different resolutions.
        def peak(dx):
            column = round(self.left + (x + dx) * self.scale)
            colors = (
                self.image.pixelColor(column, round((y + dy) * self.scale)).getRgb()
                for dy in range(-3, 4)
            )
            # SC2 uses blue for idle tiles and cyan for selection. A pure
            # blue score would pick the darker glow below the cyan line.
            return max(colors, key=lambda rgb: rgb[2] + rgb[1] / 2 - rgb[0] / 3)

        channels = zip(*(peak(dx) for dx in (-16, -10, 0, 10, 16)), strict=True)
        return tuple(median(channel) for channel in channels)

    def tile(self, x, y, side):
        size = round(side * self.scale)
        left = round(self.left + x * self.scale - size / 2)
        top = round(y * self.scale - size / 2)
        # Fresh pixels only. A copy of the source image could retain screenshot metadata.
        tile = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        with QPainter(tile) as painter:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(tile.rect(), self.image, QRect(left, top, size, size))
        return tile

    def engineering_bay(self):
        # The command panel uses a smaller grid. A selected building alone is
        # insufficient evidence if the right panel is missing or has changed.
        def occupied(x, y):
            r, _, b, _ = self.border(x, y - 29)
            return b > 125 and b - r > 35

        candidates = []
        for x in (1461, 1851):
            for y in (250, 526):
                cells = [(x + 72 * (i % 2), y + 72 * (i // 2)) for i in range(4)]
                if all(occupied(*pt) for pt in cells) and not any(
                    occupied(x + 144, y + dy) for dy in (0, 72)
                ):
                    candidates.append(cells)
        if len(candidates) != 1:
            return {}
        return {
            name: self.tile(x, y, 56) for name, (x, y) in zip(UPGRADES, candidates[0], strict=True)
        }


def extract_icons(image):
    if image.isNull():
        raise ValueError("No image found. Paste a screenshot or choose a PNG or JPEG file.")
    check_size(image.size())
    screen = _Screen(image)
    # The middle race tab must be highlighted. Other races use similar tile borders.
    protoss, terran, zerg = (screen.border(620, y)[1] for y in (318, 406, 494))
    if terran < max(protoss, zerg) + 35:
        raise ValueError(WRONG_SCREEN)
    positions = {
        name: (866 + (i % 6) * 96, top + (i // 6) * 96)
        for group, top in ((UNITS, 262), (BUILDINGS, 814))
        for i, name in enumerate(group)
    }
    rims = {name: screen.border(x, y - 39) for name, (x, y) in positions.items()}
    # A binding conflict can colour a button red. Reject shifted or obscured grids.
    if sum(b > 135 and b - r > 35 for r, _, b, _ in rims.values()) < len(rims) - 2:
        raise ValueError(WRONG_SCREEN)
    if any(screen.border(1346, y - 39)[2] > 110 for y in (454, 1006)):
        raise ValueError(WRONG_SCREEN)
    icons = {name: screen.tile(x, y, 80) for name, (x, y) in positions.items()}
    red, green, blue, _ = rims["Engineering Bay"]
    normal = median(color[1] for color in rims.values())
    if green > normal + 40 and blue - green < 60 and blue > 150 and green - red > 35:
        icons.update(screen.engineering_bay())
    return icons
