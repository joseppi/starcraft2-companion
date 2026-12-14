from threading import Event

import pytest
from PySide6.QtCore import QLockFile, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from companion.app import activate_existing, icon_folder, instance_name
from companion.dialogs import ImportDialog, Review
from companion.imports import paste
from companion.model import Settings, seed
from companion.session import Clock
from companion.timeline import Pack, Timeline
from companion.window import Window


@pytest.fixture
def studio(app, service):
    window = Window(service, False)
    window.show()
    window.activateWindow()
    app.processEvents()
    yield window
    window.shutdown()
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.mark.parametrize("scale", [1, 2])
def test_every_rendered_crossing(app, scale):
    strip = Timeline(True)
    strip.resize(408 * scale, 150 * scale)
    pack = Pack("")
    # A fully opaque test rectangle exposes the exact left edge under the white line.
    for key in pack.images:
        image = QImage(72, 72, QImage.Format_ARGB32)
        image.fill(Qt.red)
        pack.images[key] = image
    strip.load(seed(), pack, Settings())
    assert len(strip.plan) == 21
    for _, lane, _, cue in strip.plan:
        y = (37 if lane else 112) * scale
        for offset in (-0.5, 0, 0.5):
            strip.seek(cue.at + offset)
            frame = strip.grab().toImage()
            left = round((204 - offset * 6) * scale)

            # Ignore the line itself by testing red minus green.
            def red(x, frame=frame, y=y):
                pixel = frame.pixelColor(x, y)
                return pixel.red() - pixel.green() > 50

            assert not red(left - 1) and red(left), (cue.at, scale, offset)
    strip.seek(275)
    assert strip.grab().toImage().pixelColor(204 * scale, 37 * scale).alpha() == 0
    assert strip.hit(strip.rect().center()) is None


def test_preview_fits_opening_and_uses_extra_width(studio, app):
    preview = studio.preview
    canvas = preview.canvas
    preview.slider.setValue(123000)
    spacing = []
    for width in (1200, 2400):
        studio.resize(width, 800)
        app.processEvents()
        assert canvas.width() == preview.contentsRect().width()
        assert canvas.track_height > 0
        icons = {cue.at: rect for cue, rect, _ in canvas.sprites()}
        assert icons[123].left() == canvas.axis()[0]
        assert len(icons) == len(preview.cues)
        spacing.append(icons[132].left() - icons[123].left())
        for at, rect in icons.items():
            assert 0 <= rect.top() < rect.bottom() <= canvas.track_height
            assert canvas.hit(rect.center()).at == at
            assert not any(rect.intersects(other) for t, other in icons.items() if t != at)
    assert spacing[1] > spacing[0]


def test_inspect_click_and_keys(studio, app):
    p = studio.preview
    p.slider.setValue(123000)

    def center(at):
        return (
            p.canvas.transform()
            .map(next(rect.center() for cue, rect, _ in p.canvas.sprites() if cue.at == at))
            .toPoint()
        )

    pt = center(119)
    QTest.mouseMove(p.canvas, pt)
    app.processEvents()
    assert "Barracks #1 Reactor" in p.info.text() and "21 supply" in p.info.text()
    assert p.canvas.t == 123
    QTest.mouseClick(p.canvas, Qt.LeftButton, pos=pt)
    assert p.canvas.t == 119
    QTest.keyClick(p.slider, Qt.Key_Right, Qt.AltModifier)
    assert p.canvas.t == 123
    QTest.keyClick(p.slider, Qt.Key_Left, Qt.AltModifier)
    assert p.canvas.t == 119
    QTest.keyClick(p.slider, Qt.Key_Space, Qt.ControlModifier)
    assert p.timer.isActive()
    p.slider.setValue(259000)
    QTest.mouseClick(p.canvas, Qt.LeftButton, pos=center(259))
    assert "Factory Tech Lab" in p.info.text() and not p.timer.isActive()
    assert studio.service.snapshot()["elapsed"] == 0


@pytest.mark.parametrize("size", [(940, 740), (2400, 1340)])
def test_grid_scrubs_visible_range_without_drift(studio, app, size):
    studio.resize(*size)
    app.processEvents()
    p = studio.preview
    c = p.canvas
    p.jump(p.cues[8])
    p.play.click()
    head, speed = c.axis()
    origin = head - c.t * speed
    y = c.height() - 3
    start = QPoint(c.width() // 3, y)
    assert not c.hit(start)
    QTest.mousePress(c, Qt.LeftButton, pos=start)
    assert not p.timer.isActive() and p.focus_cue is None
    assert c.t == pytest.approx((start.x() - origin) / speed, abs=0.001)
    # Moving over icons after starting in the background must keep scrubbing.
    end = QPoint(c.width() * 2 // 3, 110)
    for pos in (end, start, end):
        QTest.mouseMove(c, pos)
        assert c.t == pytest.approx((pos.x() - origin) / speed, abs=0.001)
        assert p.slider.value() == round(c.t * 1000)
    QTest.mouseRelease(c, Qt.LeftButton, pos=end)
    assert c.drag_axis is None
    after = c.t
    QTest.mouseClick(c, Qt.RightButton, pos=start)
    assert c.t == after and studio.service.snapshot()["elapsed"] == 0
    if c.ruler:
        QTest.mouseClick(c, Qt.LeftButton, pos=QPoint(c.width() - 2, y))
        assert c.t == 275 and len(list(c.sprites())) == 21
        QTest.mouseClick(c, Qt.LeftButton, pos=QPoint(2, y))
        assert c.t == 0 and p.buildings.totals["Buildings"] == (1, 0)


def test_simultaneous_and_fractional(studio):
    p = studio.preview
    b = paste("1:00.01 Barracks Reactor, Factory Tech Lab\n1:23 Depot")[0]
    p.load(b, studio.pack, Settings())
    p.step(1)
    assert "1:00.01" in p.info.text() and "Barracks Reactor" in p.info.text()
    p.step(1)
    assert "Factory Tech Lab" in p.info.text()
    p.step(-1)
    assert "Barracks Reactor" in p.info.text()
    b.cues[0].at = 1949 / 22.4
    p.jump(b.cues[0])
    assert p.canvas.t == 1949 / 22.4 and "1:27.01" in p.info.text()


def test_loop_first_last_and_favorite(studio, service):
    p = studio.preview
    for t, bounds in [(17, (12000, 42000)), (265, (245000, 275000))]:
        p.slider.setValue(t * 1000)
        p.loop.click()
        assert p.slider.interval == bounds
        assert p.canvas.t < t
        studio.fav()
        studio.tick()
        assert p.slider.interval == bounds and p.timer.isActive()
        p.loop.click()
        assert not p.slider.interval
        p.stop()


def test_draft_per_player(studio, service):
    a = seed()
    b = paste("0:33 Depot\n1:03 Barracks")[0]
    b.player = "Another Terran"
    dlg = Review(studio, [a, b])
    dlg.name.setText("Drill")
    dlg.match.setCurrentText("TvX")
    dlg.cut.setText("3:30")
    dlg.table.item(0, 0).setCheckState(Qt.Unchecked)
    dlg.players.setCurrentIndex(1)
    assert dlg.name.text() == b.name
    dlg.players.setCurrentIndex(0)
    assert dlg.name.text() == "Drill" and dlg.cut.text() == "3:30"
    assert dlg.match.currentText() == "TvX" and not dlg.build.cues[0].enabled
    dlg.reject()
    assert service.get(1).cues[0].enabled


def test_inactive_selection_and_finish(studio, service, monkeypatch):
    t = 0
    monkeypatch.setattr("companion.service.monotonic", lambda: t)
    key = service.save(paste("0:02 Depot")[0])
    service.patch(key, {"cutoff": 3})
    studio.tick()
    assert service.active == 1 and service.selected == key
    studio.start.click()
    t = 2.999
    studio.tick()
    assert studio.overlay.isVisible()
    studio.disarm.click()
    assert service.snapshot()["manual"]
    t = 3
    studio.tick()
    assert not studio.overlay.isVisible() and studio.start.text() == "Retry"
    t = 65000
    studio.start.click()
    assert service.snapshot()["elapsed"] == 0
    studio.control("reset")
    t += 4
    assert service.snapshot()["elapsed"] == 0
    studio.exit.click()
    assert service.snapshot()["status"] == "Inactive"


def test_busy_profile_timeout(tmp_path, app):
    assert instance_name(tmp_path) != instance_name(tmp_path / "elsewhere")
    lock = QLockFile(str(tmp_path / "instance.lock"))
    assert lock.tryLock(0)
    try:
        assert not QLockFile(str(tmp_path / "instance.lock")).tryLock(0)
        assert not activate_existing(tmp_path, 0.1)
    finally:
        lock.unlock()


def test_frozen_icons_from_arbitrary_cwd(monkeypatch, tmp_path):
    import sys

    exe = tmp_path / "dist" / "SC2Companion" / "SC2Companion.exe"
    exe.parent.mkdir(parents=True)
    (tmp_path / "launch.pyw").touch()
    (tmp_path / "icons.local").write_text("example", encoding="utf-8-sig")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.chdir(exe.parent.parent)
    assert icon_folder() == "example"


def test_reconnect_pause_and_stall():
    c = Clock()

    def sample(t, n, screens=None):
        c.update(
            {"displayTime": t, "players": [{}], "isReplay": False},
            {"activeScreens": screens or []},
            n,
        )

    sample(274, 1)
    sample(274, 2.4)
    assert c.elapsed(1000) < 275
    sample(274, 1001, ["Menu"])
    frozen = c.elapsed(1002)
    c.fail(1003)
    sample(274, 1004)
    assert c.elapsed(1005) == frozen
    sample(275, 1006)
    assert c.elapsed(1006) == 275
    sample(0, 1007)
    assert c.elapsed(1008) == 0
    sample(30.125, 1009)
    before = c.elapsed(1009.3)
    sample(30.375, 1009.3)
    assert c.elapsed(1009.3) >= before
    assert c.elapsed(5010) <= 30.6751
    sample(1, 5011)
    sample(1, 5011.25)
    assert c.elapsed(5011.25) == 1


def test_worker_cancel_and_empty(studio, app, monkeypatch):
    dialog = ImportDialog(studio)
    assert dialog.tabs.currentIndex() == 1
    dialog.start()
    assert "replay" in dialog.error.text()
    dialog.tabs.setCurrentIndex(0)
    dialog.start()
    assert "link" in dialog.error.text()
    entered = Event()
    release = Event()

    def slow(url):
        entered.set()
        release.wait(1)
        return [seed()]

    monkeypatch.setattr("companion.imports.fetch", slow)
    dialog.show()
    dialog.url.setText("https://lotv.spawningtool.com/23543/")
    dialog.start()
    assert entered.wait(1)
    dialog.reject()
    release.set()
    QTest.qWait(100)
    assert not hasattr(dialog, "choices")
