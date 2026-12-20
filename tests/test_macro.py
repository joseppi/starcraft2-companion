import sqlite3
from contextlib import closing
from itertools import product

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from companion.app import unsaved
from companion.dialogs import Preferences
from companion.maps import DEFAULT, Presets
from companion.model import OverlayLayout, Settings
from companion.service import Service
from companion.session import macro_window
from companion.timeline import placement
from companion.window import Window


@pytest.fixture
def host(app, service, monkeypatch):
    window = Window(service, False)
    window.timer.stop()
    monkeypatch.setattr("companion.window.bounds", lambda *_: QRect(0, 0, 1920, 1080))
    yield window
    window.shutdown()
    window.close()
    window.deleteLater()
    app.processEvents()


def report(window, t, *, screens=(), replay=False, now=1):
    service = window.service
    game = {"players": [{"race": "Terr"}, {"race": "Zerg"}], "displayTime": t, "isReplay": replay}
    service.clock.update(game, {"activeScreens": list(screens)}, now)
    window.tick()
    return service.snapshot()


def test_confirmed_windows():
    assert [macro_window(t, 275, 30, 6) for t in (274.99, 275, 280.99, 281, 305, 366)] == [
        None,
        0,
        0,
        None,
        1,
        3,
    ]
    assert macro_window(295, 275, 10, 4) == 2
    assert macro_window(394, 275, 120, 8) is None


def test_icons_fill_the_panel_without_captions(host, service):
    service.configure(Settings(macro_enabled=True, macro_pulse=False))
    icon = QImage(60, 60, QImage.Format.Format_ARGB32)
    icon.fill(Qt.GlobalColor.red)
    for name in ("SCV", "MULE", "Barracks", "Supply Depot"):
        host.pack.images[name] = icon
    report(host, 275)
    image = host.macro.grab().toImage()
    for center in (35, 105, 175, 245):
        assert all(image.pixelColor(center, y) == Qt.GlobalColor.red for y in range(4, 64))


@pytest.mark.parametrize("loading,strip,macro", list(product([True, False], repeat=3)))
def test_independent_features(host, service, loading, strip, macro, monkeypatch):
    monkeypatch.setattr(host.match_overlay, "game_area", lambda: QRect(0, 0, 1920, 1080))
    other = service.save(service.get(1).model_copy(update={"cutoff": 300}))
    prefs = Presets()
    prefs.replace(DEFAULT, "TvZ", [other])
    service.set_presets(prefs)
    service.configure(Settings(loading_enabled=loading, strip_enabled=strip, macro_enabled=macro))
    report(host, 0, screens=["ScreenLoading/ScreenLoading"])
    picker = host.match_overlay.picker
    assert bool(picker and picker.isVisible()) == loading
    if not loading:
        host.control("companion")
        assert host.match_overlay.picker is None
    assert report(host, 299.99)["id"] == other
    assert host.overlay.isVisible() == strip and not host.macro.isVisible()
    state = report(host, 300)
    assert not host.overlay.isVisible() and host.macro.isVisible() == macro
    assert (state["status"] == "Complete") != macro
    assert not report(host, 306)["visible"]
    assert report(host, 330)["visible"] == macro
    host.control("start")
    assert host.overlay.isVisible() and not host.macro.isVisible()


def test_announcement_lifecycle(host, service, monkeypatch):
    beeps = []
    monkeypatch.setattr(QApplication, "beep", lambda: beeps.append(1))
    service.configure(Settings(macro_enabled=True, macro_sound=True))
    assert report(host, 275)["macro_cycle"] == 0
    assert host.macro.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert host.macro.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert host.macro.geometry() == QRect(1616, 742, 280, 68)
    assert host.macro.brightness and len(beeps) == 1
    assert report(host, 275, now=3)["status"] == "Game paused"
    host.control("visibility")
    assert not host.macro.isVisible()
    host.control("visibility")
    assert host.macro.isVisible() and len(beeps) == 1
    service.clock.fail(4)
    host.tick()
    assert not host.macro.isVisible()
    report(host, 276)
    assert len(beeps) == 1
    with monkeypatch.context() as context:
        context.setattr("companion.window.bounds", lambda *_: None)
        report(host, 305)
        assert not host.macro.isVisible()
    host.tick()
    assert host.macro.isVisible() and len(beeps) == 1
    report(host, 369)
    assert host.macro.isVisible() and len(beeps) == 1
    report(host, 395)
    assert len(beeps) == 2
    report(host, 395, screens=["ScreenScore/Score"])
    assert not host.macro.isVisible()
    report(host, 275, replay=True)
    assert not host.macro.isVisible()
    report(host, 0)
    report(host, 275)
    assert len(beeps) == 3


@pytest.mark.parametrize("width", (1920, 2560, 3840))
def test_settings_preview(host, service, app, monkeypatch, width):
    area = QRect(-width, 0, width, width * 9 // 16)
    monkeypatch.setattr("companion.window.bounds", lambda *_: area)
    d = Preferences(host)
    d.show()
    app.processEvents()
    assert d.tabs.count() == 5 and d.pages.count() == 4
    assert d.tabs.tabText(d.tabs.indexOf(d.guide_page)) == "Getting Started"
    d.test.click()
    d.sections.setCurrentRow(1)
    assert not host.trial and not host.overlay.isVisible()
    app.processEvents()
    assert d.macro_interval.lineEdit().width() >= 90
    assert d.macro_interval.text() == "30 s"
    assert d.macro_duration.text() == "6 s"
    d.macro_duration.setValue(4)
    d.options["macro_enabled"].click()
    d.options["macro_pulse"].click()
    d.macro_interval.setValue(20)
    d.test_macro.click()
    assert host.macro.isVisible() and not host.macro.brightness
    assert d.update_countdown(d.started + 3.99)
    assert d.update_countdown(d.started + 60)
    assert d.backdrop.strip.outline.isVisible()
    assert host.macro.geometry().bottomRight() == placement(area, d.read_settings()).bottomRight()
    assert host.macro.width() == round(280 * width / 1920)
    assert not host.macro.grab().isNull()
    d.sections.setCurrentRow(2)
    assert not host.trial and not host.macro.isVisible() and unsaved(d)
    d.reject()
    assert service.settings == Settings()
    d = Preferences(host)
    d.show()
    d.options["macro_enabled"].click()
    d.defaults()
    assert not unsaved(d)
    d.options["macro_enabled"].click()
    d.macro_interval.setValue(45)
    d.macro_duration.setValue(8)
    d.apply()
    assert service.settings == Settings(macro_enabled=True, macro_interval=45, macro_duration=8)


def test_overlay_settings_upgrade(tmp_path):
    path = tmp_path / "library.sqlite"
    old = Service(path)
    old.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=4")
        db.execute("""UPDATE prefs SET value='{"scale":1.5,"right":75}' WHERE name='settings'""")
    new = Service(path)
    try:
        assert new.settings == Settings(
            scale=1.5, right=75, macro_layout=OverlayLayout(scale=1.5, right=75)
        )
        assert len(list((tmp_path / "backups").glob("library-v4-*.sqlite"))) == 1
    finally:
        new.engine.dispose()


@pytest.mark.parametrize("duration", [4, 6, 8])
def test_pacing_line(host, service, monkeypatch, duration):
    service.configure(Settings(macro_enabled=True, macro_duration=duration))
    monkeypatch.setattr("companion.window.monotonic", lambda: 1)
    for step in range(4):
        report(host, 275 + duration * step / 4)
        assert host.macro.isVisible()
        assert host.macro.progress == pytest.approx(step / 4)
    report(host, 275 + duration)
    assert not host.macro.isVisible()
    report(host, 305)
    assert host.macro.progress == 0


def test_live_macro_uses_saved_layout_on_its_own_display(host, service, monkeypatch, app):
    screens = {"": QRect(0, 0, 1920, 1080), "Left": QRect(-1920, 0, 1920, 1080)}
    monkeypatch.setattr("companion.window.bounds", lambda _, monitor: screens[monitor])
    d = Preferences(host)
    d.show()
    d.sections.setCurrentRow(1)
    d.options["macro_enabled"].click()
    d.test_macro.click()
    d.macro_screen.addItem("Left")
    d.macro_screen.setCurrentText("Left")
    d.macro_fields["scale"].setValue(1.5)
    d.macro_fields["bottom"].setValue(120)
    d.macro_fields["right"].setValue(45)
    expected = QRect(-465, 858, 420, 102)
    assert host.macro.geometry() == expected
    assert d.backdrop.strip.geometry().translated(d.backdrop.pos()) == expected
    d.apply()
    app.processEvents()
    reopened = Service(service.folder / "library.sqlite")
    try:
        assert reopened.settings.macro_layout == OverlayLayout(
            screen="Left", scale=1.5, bottom=120, right=45
        )
        assert reopened.settings.screen == ""
    finally:
        reopened.engine.dispose()
    report(host, 274)
    assert host.overlay.geometry() == placement(screens[""], Settings())
    report(host, 275)
    assert host.macro.geometry() == expected
    assert not any(
        child.isVisible() for child in host.macro.children() if hasattr(child, "isVisible")
    )
