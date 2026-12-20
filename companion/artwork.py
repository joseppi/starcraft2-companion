"""Original vector pictograms. Each design has a silhouette, lit panels and a dark inset."""

import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QImage, QImageReader, QPainter, QPen, QPolygonF
from PySide6.QtSvg import QSvgRenderer

from .planning.spec import MOVES
from .research import RESEARCH, key

# Local 64 x 64 coordinates. The short codes help identify buildings in a moving strip.
# Each SVG path uses only local geometry.
MINT = "#5ce1c3"
BLUE = "#78bbff"
GOLD = "#ffca6c"
VIOLET = "#c5a0ff"
ORANGE = "#ff9566"
PINK = "#fe92b7"

DESIGNS = {
    "Supply Depot": (
        "DEPOT",
        MINT,
        "M5 22 17 10H47L59 22V54H5Z",
        "M9 22 19 13H45L55 22ZM11 29H17V48H11ZM47 29H53V48H47Z",
        "M21 27H43V51H21ZM28 33V45L38 39Z",
    ),
    "Barracks": (
        "RAX",
        BLUE,
        "M6 20 17 12H30V5H35V12H48L58 21V56H6Z",
        "M10 21 19 15H46L54 21ZM12 30H18V51H12ZM46 30H52V51H46Z",
        "M20 25H44V56H20ZM24 35 32 29 40 35V40L32 34 24 40ZM24 45 32 39 40 45V50L32 44 24 50Z",
    ),
    "Refinery": (
        "GAS",
        "#a4e86e",
        "M5 31 12 23V10H22V27H29V4H41V28H47V16H55V36H60V56H5Z",
        "M15 13H19V23H15ZM32 8H38V19H32ZM9 34H55V39H9Z",
        "M10 43H21V51H10ZM26 43H37V51H26ZM42 43H53V51H42Z",
    ),
    "Command Center": (
        "CC",
        VIOLET,
        "M3 32 13 22H18V13L32 5 46 13V22H51L61 32V52H49L44 58H20L15 52H3Z",
        "M22 16 32 10 42 16V23H22ZM7 34 15 26V43H7ZM49 26 57 34V43H49Z",
        "M19 30H45V53H19ZM25 37H39V44H25Z",
    ),
    "Orbital Command": (
        "ORBIT",
        VIOLET,
        "M15 8Q0 42 36 42L31 50H16V57H53V50H42L40 40Q51 38 57 32ZM35 21 47 5 52 10 40 25Z",
        "M16 13 52 33Q26 43 16 13ZM46 4H55V13H46Z",
        "M23 51H46V54H23Z",
    ),
    "Reactor": (
        "REACT",
        ORANGE,
        "M4 13 10 7H25L30 13V51L24 57H10L4 51ZM34 13 40 7H54L60 13V51L54 57H40L34 51Z",
        "M10 14H24V22H10ZM40 14H54V22H40Z",
        "M10 26H24V49H10ZM40 26H54V49H40ZM15 30H19V44H15ZM45 30H49V44H45Z",
    ),
    "Factory": (
        "FACT",
        GOLD,
        "M4 23 22 11V23L40 11V23L47 18V5H56L60 54H4Z",
        "M9 28H55V33H9ZM50 8H54V15H50Z",
        "M10 37H22V49H10ZM26 37H38V49H26ZM42 37H54V49H42Z",
    ),
    "Tech Lab": (
        "LAB",
        PINK,
        "M19 5H45V12H41V27L56 49Q59 58 49 58H15Q5 58 8 49L23 27V12H19Z",
        "M27 12H37V29L42 36H22L27 29Z",
        "M20 40H44L51 52H13ZM24 45H29V50H24ZM36 43H40V47H36Z",
    ),
    "Starport": (
        "PORT",
        "#73deff",
        "M3 34 13 13H51L61 34V49H3ZM7 52H57V57H7Z",
        "M6 5H12V22H6ZM52 5H58V22H52ZM11 31 18 17H46L53 31Z",
        "M14 44 19 24H45L50 44ZM24 28H29V33H35V28H40V41H35V37H29V41H24Z",
    ),
    "Engineering Bay": (
        "ENG",
        MINT,
        "M26 3H38L40 11 46 14 54 11 60 22 53 28V36L60 42 54 53 46 50 40 53 38 61H26L24 53 18 50 10 53 4 42 11 36V28L4 22 10 11 18 14 24 11Z",
        "M32 14A18 18 0 1 1 31.9 14Z",
        "M32 20A12 12 0 1 1 31.9 20Z",
    ),
    "Bunker": (
        "BUNK",
        BLUE,
        "M4 50V32Q8 10 32 10Q56 10 60 32V50Z",
        "M10 25Q32 3 54 25ZM6 45H58V51H6Z",
        "M11 30H53V39H11Z",
    ),
    "Armory": (
        "ARM",
        GOLD,
        "M6 11 32 4 58 11V29Q58 48 32 61Q6 48 6 29Z",
        "M13 16 29 11V50Q13 38 13 27Z",
        "M36 11 51 16V28Q51 38 36 50Z",
    ),
    "Missile Turret": (
        "TUR",
        ORANGE,
        "M4 13H24V36H4ZM40 13H60V36H40ZM26 22H38V46H53V55H11V46H26Z",
        "M8 17H20V23H8ZM44 17H56V23H44Z",
        "M8 26H20V32H8ZM44 26H56V32H44Z",
    ),
    "Sensor Tower": (
        "SCAN",
        MINT,
        "M28 20H36L43 50H52V57H12V50H21ZM20 5 24 10Q12 20 24 30L20 35Q2 20 20 5ZM44 5 40 10Q52 20 40 30L44 35Q62 20 44 5Z",
        "M32 13A7 7 0 1 1 31.9 13Z",
        "M32 33 36 48H28Z",
    ),
    "Ghost Academy": (
        "ACAD",
        PINK,
        "M4 20 32 6 60 20 32 34ZM12 29 32 39 52 29V46L32 57 12 46Z",
        "M10 20 32 10 54 20 32 24Z",
        "M29 40H35V51H29Z",
    ),
    "Fusion Core": (
        "CORE",
        VIOLET,
        "M32 2 58 17V47L32 62 6 47V17Z",
        "M32 8 52 20 32 31 12 20Z",
        "M32 19 44 26V39L32 46 20 39V26Z",
    ),
    "Planetary Fortress": (
        "PF",
        VIOLET,
        "M5 8H15V18H25V8H39V18H49V8H59V30L53 36V56H11V36L5 30Z",
        "M10 23H54V29H10Z",
        "M23 56V40L32 34 41 40V56Z",
    ),
    "Marine": (
        "",
        BLUE,
        "M15 31V21A17 17 0 0 1 49 21V31L56 34 62 48 50 56 41 51 36 60H28L23 51 14 56 2 48 8 34Z",
        "M18 20Q30 -4 46 20ZM10 37 19 34 15 47 7 45ZM54 37 45 34 49 47 57 45Z",
        "M19 23H45L42 32 32 35 22 32ZM26 38H38V46H26Z",
    ),
    "Marauder": (
        "",
        ORANGE,
        "M2 19 10 10H19V17L25 8H39L45 17V10H54L62 19V48H45V53L32 60 19 53V48H2Z",
        "M6 22 11 15H16V29H6ZM58 22 53 15H48V29H58ZM22 32H42L32 41Z",
        "M22 19H42L38 27H26ZM6 34H16V43H6ZM48 34H58V43H48Z",
    ),
    "Reaper": (
        "",
        GOLD,
        "M4 5 17 12V20L25 9H39L47 20V12L60 5V36L52 50 45 40 37 56H27L19 40 12 50 4 36Z",
        "M8 15 14 19V35L8 30ZM56 15 50 19V35L56 30ZM27 40H37V49H27Z",
        "M20 22 30 25V33L20 30ZM44 22 34 25V33L44 30Z",
    ),
    "Ghost": (
        "",
        VIOLET,
        "M32 4Q51 4 55 38L62 52 44 48 32 60 20 48 2 52 9 38Q13 4 32 4Z",
        "M14 28Q24 6 38 10L32 15Z",
        "M15 31 32 19 49 31 32 53ZM21 32H43L32 38Z",
    ),
    "SCV": (
        "",
        GOLD,
        "M6 26 10 10H23L26 4H38L41 10H54L58 26H62V32H55V48L43 59H21L9 48V32H2V26Z",
        "M15 14H21V24H15ZM29 8H35V24H29ZM43 14H49V24H43Z",
        "M14 33H50V43L40 50H24L14 43Z",
    ),
    "MULE": (
        "",
        GOLD,
        "M3 14H16V25H25V9H39V25H48V14H61V50H48V41H16V50H3Z",
        "M20 28H44V36H20Z",
        "M7 22H12V42H7ZM52 22H57V42H52Z",
    ),
    "Hellion": (
        "",
        ORANGE,
        "M3 30 17 26 25 15H41L47 26 61 24V43H4ZM16 36A9 9 0 1 0 16.1 36ZM48 36A9 9 0 1 0 48.1 36Z",
        "M21 27 28 19H38L42 27ZM48 15 57 6 53 17 62 15 53 23Z",
        "M16 40A5 5 0 1 0 16.1 40ZM48 40A5 5 0 1 0 48.1 40Z",
    ),
    "Hellbat": (
        "",
        ORANGE,
        (
            "M5 8H19L23 14H25V6H39V14H41L45 8H59L62 24 55 27 61 39 52 45 43 34"
            "L41 40 48 44 54 59H36L32 46 28 59H10L16 44 23 40 21 34 12 45 3 39"
            "L9 27 2 24ZM25 17H39V11H25Z"
        ),
        "M8 11H17L20 16H8ZM56 11H47L44 16H56ZM20 45H27L24 51H17ZM44 45H37L40 51H47Z",
        (
            "M9 19H17V25H9ZM47 19H55V25H47ZM21 20H43L39 37H25Z"
            "M27 32L29 26 32 29 35 23 37 32 32 35ZM9 36L15 30 18 34 12 40ZM55 36L49 30 46 34 52 40Z"
        ),
    ),
    "Siege Tank": (
        "",
        GOLD,
        "M2 36H62L55 53H9ZM8 26H20L24 16H40L44 21 59 13 62 19 44 29V33H8Z",
        "M14 29H39V32H14ZM26 19H37L40 24H24Z",
        "M9 40H55L51 48H13ZM19 40H23V48H19ZM31 40H35V48H31ZM43 40H47V48H43Z",
    ),
    "Widow Mine": (
        "",
        PINK,
        "M18 17 32 9 46 17 50 28 60 24 62 32 49 39 59 53 52 56 40 42H24L12 56 5 53 15 39 2 32 4 24 14 28Z",
        "M21 20 32 14 43 20Z",
        "M20 24H44V34H20ZM29 26H35V32H29Z",
    ),
    "Cyclone": (
        "",
        ORANGE,
        "M3 25H50L60 37V47H3ZM11 8H38L46 21H11ZM14 38A9 9 0 1 0 14.1 38ZM46 38A9 9 0 1 0 46.1 38Z",
        "M16 12H34L37 17H16ZM41 29H48L54 36H41Z",
        "M10 30H33V36H10ZM14 43A4 4 0 1 0 14.1 43ZM46 43A4 4 0 1 0 46.1 43Z",
    ),
    "Thor": (
        "",
        GOLD,
        "M2 7H12V23H19V3H26V20H38V3H45V23H52V7H62V42H47V55H36V42H28V55H17V42H2Z",
        "M6 27H16V35H6ZM48 27H58V35H48Z",
        "M22 25H42L36 36H28Z",
    ),
    "Medivac": (
        "",
        MINT,
        "M3 15H14V24H20L25 8H39L44 24H50V15H61V45H50V37H41L38 49 48 54V59H16V54L26 49 23 37H14V45H3Z",
        "M6 18H11V29H6ZM53 18H58V29H53ZM28 12H36L39 19H25Z",
        "M29 23H35V29H41V35H35V41H29V35H23V29H29Z",
    ),
    "Viking": (
        "",
        BLUE,
        "M1 12 23 25 32 3 41 25 63 12 54 42 42 38 45 55 32 47 19 55 22 38 10 42Z",
        "M6 18 21 28 16 33ZM58 18 43 28 48 33Z",
        "M32 14 37 31 32 40 27 31Z",
    ),
    "Liberator": (
        "",
        "#82dcff",
        "M2 40 19 21 25 22 32 4 39 22 45 21 62 40 60 56 38 43 32 53 26 43 4 56Z",
        "M6 41 20 26 16 40 6 47ZM58 41 44 26 48 40 58 47Z",
        "M32 17 38 35 32 42 26 35Z",
    ),
    "Banshee": (
        "",
        PINK,
        "M2 14 18 19 23 32 32 4 41 32 46 19 62 14 53 46 39 41 32 60 25 41 11 46Z",
        "M7 20 16 24 14 37ZM57 20 48 24 50 37Z",
        "M32 18 36 33 32 46 28 33Z",
    ),
    "Raven": (
        "",
        VIOLET,
        "M1 9 23 21 32 14 41 21 63 9 54 32 42 37 50 55 32 46 14 55 22 37 10 32Z",
        "M8 17 24 25 14 28ZM56 17 40 25 50 28Z",
        "M32 21 40 30 32 39 24 30Z",
    ),
    "Battlecruiser": (
        "",
        BLUE,
        "M3 9H61V26H45V39H53V54H37L32 60 27 54H11V39H19V26H3Z",
        "M7 13H57V18H7ZM15 43H23V49H15ZM41 43H49V49H41Z",
        "M26 23H38V44L32 51 26 44Z",
    ),
    "Minerals": (
        "",
        "#56c6ff",
        "M4 26 15 14 21 23 34 2 43 24 55 14 61 36 43 56H16Z",
        "M12 25 16 19 23 42ZM32 12 37 29 32 47Z",
        "M43 40 53 23 54 35 42 49Z",
    ),
    "Gas": (
        "",
        "#a4e86e",
        "M32 2Q42 22 53 33Q64 56 32 61Q0 56 11 33Z",
        "M24 28Q9 45 25 51Z",
        "M34 30 44 45 34 52Z",
    ),
}


ICON_FILES = {name: key(name) + ".png" for name in (*DESIGNS, *RESEARCH, *MOVES)}
EXPORT_SIZE = 512
DISPLAY_SIZE = 256


def _draw_pictogram(p, name):
    code, color, body, light, cut = DESIGNS[name]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
        <path d="{body}" fill="{color}" stroke="#0a1724" stroke-linejoin="round" stroke-width="2"/>
        <path d="{light}" fill="#f3fbff"/>
        <path d="{cut}" fill="#112239" fill-rule="evenodd"/>
    </svg>"""
    if code:
        p.setBrush(QColor("#122336"))
        p.setPen(QPen(QColor(color).darker(135), 4))
        p.drawRoundedRect(2, 2, 156, 156, 24, 24)
        font = QFont("Segoe UI", 10, QFont.Weight.Bold)
        font.setPixelSize(40 if len(code) < 5 else 35)
        p.setFont(font)
        p.setPen(QColor("#f0f8ff"))
        p.drawText(QRectF(0, 100, 160, 49), Qt.AlignmentFlag.AlignCenter, code)
    QSvgRenderer(svg.encode("ascii")).render(
        p, QRectF(28, 4, 104, 104) if code else QRectF(0, 0, 160, 160)
    )


def _draw_research(p, label):
    p.setBrush(QColor("#112838"))
    p.setPen(QPen(QColor("#65e5cd"), 6))
    p.drawRoundedRect(4, 4, 152, 152, 30, 30)
    font = QFont("Segoe UI", 10, QFont.Weight.Bold)
    font.setPixelSize(min(82, 205 // len(label)))
    p.setFont(font)
    p.setPen(QColor("#eafffb"))
    p.drawText(QRectF(0, 0, 160, 160), Qt.AlignmentFlag.AlignCenter, label)


def _draw_move(p, rotate):
    p.translate(80, 80)
    if rotate:
        p.rotate(-90)
    for color in ("#ffca85", "#6ce6d0"):
        p.setPen(
            QPen(
                QColor(color),
                12,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        p.drawLine(-58, -26, 58, -26)
        p.drawPolyline(QPolygonF([QPointF(30, -54), QPointF(58, -26), QPointF(30, 2)]))
        p.rotate(180)


def render_icon(name, size):
    """Render from the project's original artwork, independent of all personal folders."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    with QPainter(image) as p:
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 160, size / 160)
        if name in RESEARCH:
            _draw_research(p, RESEARCH[name][0])
        elif name in MOVES:
            _draw_move(p, name == "Lift & land")
        else:
            _draw_pictogram(p, name)
    return image


@lru_cache(maxsize=len(ICON_FILES))
def default_icon(name):
    """Share display-sized images across views. Keep full resolution files on disk."""
    if getattr(sys, "frozen", False):
        path = Path(sys.executable).parent / "icons" / ICON_FILES[name]
        reader = QImageReader(str(path), b"png")
        if reader.size() == QSize(EXPORT_SIZE, EXPORT_SIZE):
            reader.setScaledSize(QSize(DISPLAY_SIZE, DISPLAY_SIZE))
            image = reader.read()
            if not image.isNull():
                return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    return render_icon(name, DISPLAY_SIZE)
