"""Synthetic Hotkeys screens only. Never include player screenshots or artwork."""

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter

from companion import artwork
from companion.dialogs import Preferences
from companion.hotkey_icons import UPGRADES, extract_icons, read_screenshot
from companion.model import STRUCTURES
from companion.planning.spec import UNITS
from companion.timeline import Pack
from companion.window import Window


def terran_screen(*, selected=True, panel=True):
    source = QImage(2560, 1440, QImage.Format.Format_RGB32)
    source.fill(Qt.GlobalColor.black)
    source.setText("Description", "Private profile name")
    with QPainter(source) as p:
        p.fillRect(500, 403, 180, 6, Qt.GlobalColor.white)
        for row, y in enumerate((262, 358, 454, 814, 910, 1006)):
            for col in range(5 if row % 3 == 2 else 6):
                x = 866 + col * 96
                active = (row, col) == ((4, 0) if selected else (0, 0))
                p.fillRect(x - 40, y - 40, 80, 80, QColor(30 * row, 30 * col, 64))
                if active:
                    # The selected rim has a blue glow just below its cyan line.
                    p.fillRect(x - 40, y - 41, 80, 4, QColor(118, 249, 255))
                    p.fillRect(x - 40, y - 37, 80, 2, QColor(20, 155, 239))
                else:
                    p.fillRect(x - 40, y - 41, 80, 5, QColor(131, 165, 254))
        if panel:
            for i, color in enumerate(
                (
                    Qt.GlobalColor.red,
                    Qt.GlobalColor.green,
                    Qt.GlobalColor.yellow,
                    Qt.GlobalColor.magenta,
                )
            ):
                x, y = 1461 + 72 * (i % 2), 250 + 72 * (i // 2)
                p.fillRect(x - 28, y - 28, 56, 56, color)
                p.fillRect(x - 28, y - 31, 56, 5, Qt.GlobalColor.blue)
    return source


@pytest.mark.parametrize("height", [720, 1080, 1440, 2160])
def test_terran_tiles_and_engineering_bay(height):
    source = terran_screen().scaledToHeight(height, Qt.TransformationMode.SmoothTransformation)
    icons = extract_icons(source)
    assert set(icons) == set(UNITS) | set(STRUCTURES) | {"MULE"} | set(UPGRADES)
    for name, color in (
        ("Hellion", QColor(30, 0, 64)),
        ("Cyclone", QColor(30, 90, 64)),
        ("Raven", QColor(60, 60, 64)),
        ("Banshee", QColor(60, 90, 64)),
        ("Engineering Bay", QColor(120, 0, 64)),
        ("Reactor", QColor(150, 120, 64)),
        ("Infantry Weapons Level 1", QColor(Qt.GlobalColor.red)),
        ("Infantry Armor Level 1", QColor(Qt.GlobalColor.green)),
        ("Hi-Sec Auto Tracking", QColor(Qt.GlobalColor.yellow)),
        ("Neosteel Armor", QColor(Qt.GlobalColor.magenta)),
    ):
        icon = icons[name]
        assert icon.pixelColor(icon.rect().center()) == color
        assert not icon.textKeys()


def test_never_assign_unrelated_commands_or_obscured_grids():
    for source in (terran_screen(selected=False), terran_screen(panel=False)):
        assert set(extract_icons(source)) == set(UNITS) | set(STRUCTURES) | {"MULE"}
    source = terran_screen()
    with QPainter(source) as p:
        p.fillRect(1580, 218, 54, 6, Qt.GlobalColor.blue)  # unexpected third command
    assert len(extract_icons(source)) == 34
    with QPainter(source) as p:
        p.fillRect(500, 315, 180, 6, Qt.GlobalColor.white)  # another race highlighted
        p.fillRect(500, 403, 180, 6, Qt.GlobalColor.black)
    with pytest.raises(ValueError, match="Terran"):
        extract_icons(source)
    source = terran_screen()
    with QPainter(source) as p:
        p.fillRect(800, 200, 400, 200, Qt.GlobalColor.black)
    with pytest.raises(ValueError, match="Terran"):
        extract_icons(source)


def test_preview_cancel_apply_and_reopen(app, service, tmp_path):
    path = tmp_path / "test.png"
    assert terran_screen().save(str(path))
    window = Window(service, False)
    try:
        dialog = Preferences(window)
        page = dialog.icon_page
        page.load(lambda: read_screenshot(path))
        dialog.refresh()
        folder = Path(dialog.icons.text())
        assert not service.settings.icons
        assert folder.parent == tmp_path
        assert {file.name for file in folder.iterdir()} == {
            artwork.ICON_FILES[name]
            for name in set(UNITS) | set(STRUCTURES) | {"MULE"} | set(UPGRADES)
        }
        assert "4 Engineering Bay upgrades" in page.details.text()
        page.load(QImage)
        assert not page.error.isHidden()
        assert dialog.icons.text() == str(folder)
        dialog.reject()
        assert not folder.exists() and not service.settings.icons

        dialog = Preferences(window)
        dialog.icon_page.load(terran_screen)
        dialog.apply()
        saved = Pack(service.settings.icons)
        assert saved.images["Hellbat"].cacheKey() == saved.images["Hellion"].cacheKey()
        assert saved.images["Infantry Weapons Level 1"].pixelColor(12, 12) == QColor(
            Qt.GlobalColor.red
        )
        for name in ("Infantry Weapons Level 2", "Stimpack"):
            assert saved.images[name] == artwork.default_icon(name)
        assert path.is_file()
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()
