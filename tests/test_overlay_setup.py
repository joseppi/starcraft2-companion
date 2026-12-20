from types import SimpleNamespace

import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from companion import windows
from companion.dialogs import Preferences
from companion.imports import paste
from companion.model import Settings, seed
from companion.timeline import placement
from companion.window import Window


def screen(name, rect, dpi):
    return SimpleNamespace(name=lambda: name, geometry=lambda: rect, devicePixelRatio=lambda: dpi)


@pytest.fixture
def setup(app, service, monkeypatch):
    now = [100.0]
    for module in ("window", "service", "dialogs"):
        monkeypatch.setattr(f"companion.{module}.monotonic", lambda: now[0])
    window = Window(service, False)
    window.show()
    dlg = Preferences(window)
    dlg.show()
    app.processEvents()
    yield window, dlg, now
    dlg.close()
    window.shutdown()
    window.close()
    window.deleteLater()
    app.processEvents()


def test_settings_previews_use_the_bundled_opening_with_empty_library(setup, service, app):
    w, d, _ = setup
    for key in list(service.builds):
        service.delete(key)
    w.tick()
    before = service.snapshot()
    d.test.click()
    assert w.overlay.isVisible() and w.overlay.build.name == seed().name
    d.test_loading.click()
    app.processEvents()
    ctrl = w.match_overlay
    assert ctrl.testing and not w.overlay.isVisible()
    assert ctrl.scene.sample.name == seed().name
    assert ctrl.preview.list.count() == 1
    assert ctrl.preview.list.item(0).data(Qt.ItemDataRole.UserRole) == 0
    QTest.keyClick(ctrl.scene, Qt.Key.Key_Escape)
    app.processEvents()
    assert not ctrl.testing and service.snapshot() == before and not service.builds


def test_live_adjustment_is_transient(setup, service, tmp_path, monkeypatch):
    w, d, t = setup
    primary = QRect(0, 0, 1920, 1080)
    secondary = QRect(-1920, 0, 1920, 1080)
    monkeypatch.setattr(
        "companion.window.bounds", lambda hwnd, monitor: secondary if monitor == "left" else primary
    )
    d.screen.addItem("left")
    assert all(field.lineEdit().width() >= 100 for field in d.fields.values())
    orig = service.settings.model_copy()
    initial = service.snapshot()
    d.test.click()
    assert w.overlay.geometry() == QRect(1488, 660, 408, 150)
    assert w.overlay.t == 123 and w.overlay.isVisible() and w.trial is d
    assert w.overlay.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert w.overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    image = QImage(22, 22, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.red)
    image.save(str(tmp_path / "supplydepot.png"))
    d.icons.setText(str(tmp_path))
    QTest.qWait(350)
    assert "Supply Depot" not in w.overlay.pack.missing
    d.screen.setCurrentText("left")
    for field, value in {
        "right": 50,
        "bottom": 100,
        "scale": 1.5,
        "speed": 9,
        "opacity": 0.6,
    }.items():
        d.fields[field].setValue(value)
    assert w.overlay.geometry() == QRect(-662, 755, 612, 225)
    assert w.overlay.speed == 9
    assert w.overlay.windowOpacity() == pytest.approx(0.6, abs=0.005)
    assert service.snapshot() == initial and service.settings == orig
    t[0] += 19.999
    w.tick()
    assert w.overlay.t == pytest.approx(142.999) and w.trial
    t[0] += 0.0011
    w.tick()
    assert not w.trial and not w.overlay.isVisible()
    d.test.click()
    d.test.click()
    assert not w.trial and not w.overlay.isVisible()
    d.test.click()
    d.reject()
    assert not w.trial and not w.overlay.isVisible()
    assert service.settings == orig and service.snapshot() == initial


@pytest.mark.parametrize("pause,hidden", [(False, False), (True, False), (False, True)])
def test_restores_manual_even_if_hidden(setup, service, pause, hidden):
    w, d, t = setup
    key = service.save(paste("0:40 Barracks")[0])
    w.control("start")
    t[0] += 2
    if pause:
        w.control("toggle")
    if hidden:
        w.control("visibility")
    clock = service.clock
    d.test.click()
    d.fields["speed"].setValue(12)
    assert len(w.overlay.plan) == 21
    t[0] += 5
    d.reject()
    assert service.clock is clock
    assert service.selected == key and service.active == 1
    assert service.snapshot()["elapsed"] == (2 if pause else 7)
    assert w.overlay.isVisible() != hidden
    if hidden:
        w.control("visibility")
    assert len(w.overlay.plan) == 1 and w.overlay.speed == 6
    assert w.overlay.t == service.snapshot()["elapsed"]


def test_apply_timeout_shutdown_and_cutoff(setup, service):
    w, d, t = setup
    service.patch(1, {"cutoff": 20})
    w.control("start")
    d.test.click()
    t[0] += 20
    w.tick()
    assert not w.overlay.isVisible() and not w.trial
    assert service.snapshot()["status"] == "Complete"
    d.test.click()
    d.fields["scale"].setValue(1.25)
    d.apply()
    w.tick()
    assert service.settings.scale == 1.25 and not w.overlay.isVisible()
    d.show()
    d.test.click()
    assert w.overlay.isVisible()
    w.shutdown()
    w.tick()
    assert not w.overlay.isVisible() and not w.trial and not w.timer.isActive()


def test_auto_attach_while_testing(setup, service):
    w, d, t = setup
    d.test.click()
    t[0] += 1
    service.clock.update(
        {"displayTime": 73, "isReplay": False, "players": [{}, {}]}, {"activeScreens": []}, t[0]
    )
    w.tick()
    assert w.overlay.t == 124
    d.test.click()
    assert w.overlay.t == 73 and w.overlay.isVisible()
    assert not service.clock.manual


def test_clips_native_client_in_mixed_dpi_desktop():
    left = screen("left", QRect(-1920, 0, 1920, 1080), 1)
    right = screen("right", QRect(0, 0, 3072, 1728), 1.25)
    screens = [left, right]
    assert windows.client_geometry(QRect(0, 0, 3840, 2160), screens) == right.geometry()
    assert windows.client_geometry(QRect(250, 125, 1920, 1080), screens) == QRect(
        200, 100, 1536, 864
    )
    for client, expected in [
        (QRect(-1720, 200, 1920, 1080), left),
        (QRect(-100, 0, 1920, 1080), right),
        (QRect(3000, 1200, 1920, 1080), right),
    ]:
        area = windows.client_geometry(client, screens)
        assert expected.geometry().contains(area)
        assert area.contains(placement(area, Settings(scale=2, right=1800, bottom=980)))
    assert windows.client_geometry(QRect(4096, 0, 1920, 1080), screens) is None
    assert windows.client_geometry(QRect(-16, 0, 0, 0), screens) is None


def test_foreground_minimized_and_display_override(monkeypatch, app):
    display = screen("primary", QRect(0, 0, 3072, 1728), 1.25)
    other = screen("secondary", QRect(-1920, 0, 1920, 1080), 1)
    monkeypatch.setattr(
        windows,
        "QGuiApplication",
        SimpleNamespace(screens=lambda: [display, other], primaryScreen=lambda: display),
    )
    foreground = [2]
    iconic = set()

    def title(h, b, n):
        b.value = "StarCraft II" if h in (1, 2) else "Other"

    def coords(h, p):
        p._obj.x, p._obj.y = 250, 125
        return True

    def size(h, p):
        p._obj.right, p._obj.bottom = 1920, 1080
        return True

    def enum(cb, param):
        for h in (1, 2, 3):
            if not cb(h, param):
                break

    monkeypatch.setattr(
        windows,
        "user",
        SimpleNamespace(
            EnumWindows=enum,
            GetWindowTextW=title,
            IsWindowVisible=lambda h: True,
            IsIconic=iconic.__contains__,
            GetForegroundWindow=lambda: foreground[0],
            GetClientRect=size,
            ClientToScreen=coords,
        ),
    )
    assert windows.find_game() == 2
    assert windows.bounds(2, "") == QRect(200, 100, 1536, 864)
    assert windows.bounds(2, "secondary") == other.geometry()
    assert windows.bounds(2, "disconnected") == QRect(200, 100, 1536, 864)
    foreground[0] = 3
    assert windows.bounds(2, "secondary") is None
    foreground[0] = 2
    iconic.add(2)
    assert windows.bounds(2, "") is None
    iconic.clear()
    assert windows.bounds(2, "") == QRect(200, 100, 1536, 864)
