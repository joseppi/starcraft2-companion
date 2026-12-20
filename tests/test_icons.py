"""Verify offline icon packs with synthetic profiles, never the developer's artwork."""

import sys

import pytest
from PySide6.QtGui import QColor, QImage

from companion import artwork
from companion.service import Service
from companion.timeline import Pack
from tools.bundle import REQUIRED, export_icons


def solid_png(path, color, size=48):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def test_hellbat_prefers_specific_art_then_a_custom_hellion(app, tmp_path):
    folder = str(tmp_path)
    assert Pack(folder).images["Hellbat"] == artwork.default_icon("Hellbat")
    (tmp_path / "hellbat.png").write_bytes(b"invalid")
    solid_png(tmp_path / "Hellion.png", "red")
    shared = Pack(folder)
    assert shared.images["Hellbat"].cacheKey() == shared.images["Hellion"].cacheKey()
    assert shared.images["Hellbat"].pixelColor(0, 0) == QColor("red")
    solid_png(tmp_path / "Hellion Tank.png", "blue")
    assert Pack(folder).images["Hellbat"].pixelColor(0, 0) == QColor("blue")
    solid_png(tmp_path / "hellbat.png", "green")
    assert Pack(folder).images["Hellbat"].pixelColor(0, 0) == QColor("green")


def test_installed_icons_are_complete_high_resolution_and_generated_in_isolation(
    app, tmp_path, monkeypatch
):
    personal = tmp_path / "personal"
    personal.mkdir()
    solid_png(personal / "marine.png", "red")
    (tmp_path / "icons.local").write_text(str(personal))
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "icons"
    export_icons(folder)
    files = artwork.ICON_FILES
    assert len(set(files.values())) == len(files)
    assert set(files) == Pack("").images.keys()
    assert {p.name for p in folder.iterdir()} == set(files.values())
    assert {f"icons/{name}" for name in files.values()} <= REQUIRED
    for path in folder.iterdir():
        icon = QImage(str(path))
        assert icon.width() == icon.height() == 512
        assert icon.hasAlphaChannel() and icon.pixelColor(0, 0).alpha() == 0
    with pytest.raises(FileExistsError):
        export_icons(personal)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SC2Companion.exe"))
    monkeypatch.setattr(
        artwork, "render_icon", lambda *_: pytest.fail("The installed PNG should have loaded.")
    )
    artwork.default_icon.cache_clear()
    try:
        pack = Pack("")
        assert all(im.width() == im.height() == artwork.DISPLAY_SIZE for im in pack.images.values())
        assert pack.images["Marine"].pixelColor(0, 0).alpha() == 0
        mixed = Pack(str(personal))
        assert mixed.images["Marine"].pixelColor(0, 0) == QColor("red")
        assert mixed.images["Reaper"].cacheKey() == pack.images["Reaper"].cacheKey()
    finally:
        artwork.default_icon.cache_clear()


def test_missing_or_damaged_install_art_has_an_offline_fallback(app, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "SC2Companion.exe"))
    folder = tmp_path / "icons"
    folder.mkdir()
    (folder / "marine.png").write_bytes(b"invalid")
    solid_png(folder / "barracks.png", "red")
    artwork.default_icon.cache_clear()
    try:
        for name in ("Marine", "Barracks", "Stimpack", "Swap"):
            assert artwork.default_icon(name) == artwork.render_icon(name, artwork.DISPLAY_SIZE)
    finally:
        artwork.default_icon.cache_clear()


def test_profile_pack_survives_reinstallation_and_respects_user_choice(app, tmp_path):
    folder = tmp_path / "icons"
    folder.mkdir()
    solid_png(folder / "marine.png", "green")
    other = tmp_path / "alternate"
    other.mkdir()
    solid_png(other / "marine.png", "blue")
    path = tmp_path / "library.sqlite"

    def reopen(expected, next_choice=None):
        service = Service(path)
        try:
            assert service.settings.icons == expected
            if expected:
                color = "blue" if expected == str(other) else "green"
                assert Pack(expected).images["Marine"].pixelColor(0, 0) == QColor(color)
            if next_choice is not None:
                service.configure(service.settings.model_copy(update={"icons": next_choice}))
        finally:
            service.engine.dispose()

    reopen(str(folder), str(other))
    reopen(str(other))
    other.rename(tmp_path / "moved")
    reopen(str(folder), "")
    reopen("")
