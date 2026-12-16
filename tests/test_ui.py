from unittest.mock import Mock

import pytest
from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage, QScreen

from companion.app import unsaved
from companion.dialogs import Preferences, Review
from companion.imports import copied_table, paste
from companion.model import Settings, layout, seed
from companion.timeline import Pack, Timeline, placement, trim
from companion.window import Window
from companion.windows import combination


@pytest.fixture
def window(app, service):
    w = Window(service, False)
    w.show()
    app.processEvents()
    yield w
    w.shutdown()
    w.close()
    w.deleteLater()
    app.processEvents()


def test_geometry():
    s = Settings()
    assert placement(QRect(0, 0, 1920, 1080), s) == QRect(1488, 660, 408, 150)
    assert placement(QRect(0, 0, 3840, 2160), s) == QRect(2976, 1320, 816, 300)
    # 4K at 150% scaling is 2560 x 1440 in Qt device-independent coordinates.
    assert placement(QRect(-2560, 0, 2560, 1440), s) == QRect(-576, 880, 544, 200)
    assert placement(QRect(0, 0, 1920, 1080), Settings(right=1900, bottom=1060)).topLeft().isNull()


def test_icon_pack(tmp_path, app):
    img = QImage(80, 80, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    assert trim(img).isNull()
    for x in range(13, 60):
        for y in range(21, 62):
            img.setPixelColor(x, y, QColor("red"))
    img.save(str(tmp_path / "surveillancestation.png"))
    pack = Pack(str(tmp_path))
    icon = pack.images["Orbital Command"]
    assert icon.width() == 47 and icon.height() == 41
    assert "Orbital Command" not in pack.missing
    assert len(pack.missing) == 16


def test_layout():
    for speed in [3, 6, 9, 16]:
        plan = layout(seed(), speed)
        ends = [-1, -1]
        for x, lane, width, cue in plan:
            assert width <= 60 and x >= ends[lane]
            assert x - cue.at * speed == 0
            ends[lane] = x + width
        assert plan[0][1] == 0
        if speed == 6:
            assert plan[-3][2] == 34


def test_pixels(app, tmp_path):
    b = paste("1:00 Supply Depot")[0]
    img = QImage(20, 20, QImage.Format_ARGB32)
    img.fill(Qt.red)
    img.save(str(tmp_path / "supplydepot.png"))
    w = Timeline(True)
    w.resize(408, 150)
    w.load(b, Pack(str(tmp_path)), Settings())
    assert (
        w.windowFlags() & Qt.WindowTransparentForInput
        and w.windowFlags() & Qt.WindowDoesNotAcceptFocus
    )
    assert w.testAttribute(Qt.WA_ShowWithoutActivating)
    for t in (60, 30, 20, 54, 55, 100, 61):
        w.seek(t)
        pix = w.grab().toImage()
        assert pix.pixelColor(204, 1) == QColor("#63ee99")
        if t == 60:
            assert pix.pixelColor(202, 105) == QColor("#ffca77")
            assert pix.pixelColor(214, 105).red() == 255
        elif t == 61:
            assert 130 < pix.pixelColor(205, 105).red() < 180
            assert pix.pixelColor(250, 133) == QColor("#80b9e6")
        elif t in (20, 30):
            # Keep the entire next icon in view, even before it enters the strip.
            assert 190 < pix.pixelColor(362, 105).red() < 230
            assert pix.pixelColor(407, 105).red() < 10
        elif t == 54:
            assert pix.pixelColor(256, 133).red() < 230
        elif t == 55:
            assert pix.pixelColor(232, 105) == QColor("#63ee99")
            assert pix.pixelColor(256, 133).red() == 255
        else:
            assert 130 < pix.pixelColor(0, 105).red() < 180
    w.seek(300)
    assert w.grab().toImage().pixelColor(204, 105).alpha() == 0


def test_manual_and_scrub(window, app):
    w = window
    w.preview.slider.setValue(123000)
    assert "Supply Depot" in w.preview.info.text()
    w.preview.next.click()
    assert w.preview.canvas.t == 132
    w.preview.prev.click()
    assert w.preview.canvas.t == 123
    w.control("toggle")
    assert w.preview.canvas.t == 123
    assert w.overlay.isVisible() and "Running" in w.status.text()
    w.control("toggle")
    assert "Paused" in w.status.text()
    w.control("visibility")
    assert not w.overlay.isVisible()
    w.show_overlay.click()
    assert w.overlay.isVisible()
    w.control("start")
    assert w.service.snapshot()["elapsed"] < 1
    w.control("auto")
    assert not w.service.snapshot()["manual"]
    w.maps_tab.click()
    w.maps.action.click()
    assert not w.service.active
    w.show_library()
    assert w.activate.isEnabled()
    w.activate.click()
    assert w.service.active == 1


def test_library(window, service):
    w = window
    key = service.save(paste("0:33 Depot")[0])
    w.tick()
    assert w.list.count() == 2
    w.fav()
    w.tick()
    w.star.click()
    assert w.list.count() == 1 and w.list.item(0).data(Qt.UserRole) == key
    w.search.setText("abc")
    assert w.clear.isVisible()
    w.reset_filter()
    w.filter.setCurrentText("TvZ")
    assert w.list.count() == 1
    w.list.setCurrentRow(0)
    assert service.selected == 1
    service.delete(key)
    service.delete(1)
    w.tick()
    assert w.empty.isVisible()


def test_tag_filters_compose_and_clear(window, service, monkeypatch):
    from companion.planning.benchmarks import fingerprint
    from companion.planning.catalog import CATALOG

    w = window
    proxy = paste("0:33 Depot")[0]
    proxy.matchup = "TvP"
    proxy.player = "Sample"
    monkeypatch.setitem(CATALOG, fingerprint(proxy), (proxy.name, "2 Marauders", "Proxy"))
    key = service.save(proxy)
    w.tick()
    assert w.title.text() == "2 Marauders" and w.tag.text() == "Proxy"
    w.tag_filters["Timing"].click()
    assert w.list.count() == 1 and w.list.item(0).data(Qt.UserRole) == 1
    for query in ("ByuN", "2-1-1", "16 Marines"):
        w.search.setText(query)
        assert w.list.item(0).data(Qt.UserRole) == 1
    w.search.clear()
    w.tag_filters["Proxy"].click()
    assert w.list.count() == 2
    w.filter.setCurrentText("TvP")
    w.search.setText("sample")
    assert w.list.count() == 1 and w.list.item(0).data(Qt.UserRole) == key
    w.star.click()
    assert w.total.text() == "0"
    w.reset_filter()
    assert w.list.count() == 2 and not any(chip.isChecked() for chip in w.tag_filters.values())


def test_review(window, service, app):
    b = service.get(1)
    dlg = Review(window, [b], 1)
    dlg.show()
    app.processEvents()
    dlg.table.item(0, 0).setCheckState(Qt.Unchecked)
    dlg.cut.setText("0:30")
    assert not dlg.save.isEnabled()
    dlg.cut.setText("0:65")
    assert not dlg.save.isEnabled()
    dlg.cut.setText("2:10")
    dlg.seek(2, 2)
    assert dlg.preview.canvas.t == 44
    assert len(service.get(1).visible) == 21
    dlg.name.setText("Short")
    dlg.match.setCurrentText("TvT")
    dlg.activate.click()
    result = service.get(1)
    assert result.matchup == "TvT" and result.name == "Short"
    assert len(result.visible) == 7 and len(result.cues) == 21
    assert result.cutoff == 130 and not result.cues[0].enabled
    assert b.cues[0].enabled


def test_review_ambiguous(window, app):
    b = paste("0:10 Depot\n0:10 Factory\n0:10 Refinery\n0:10 Barracks\n0:11 Reactor")[0]
    dlg = Review(window, [seed(), b])
    dlg.players.setCurrentIndex(1)
    assert not dlg.save.isEnabled()
    assert "dense" in dlg.alert.text()
    assert not dlg.table.item(4, 0).flags() & Qt.ItemIsEnabled
    dlg.table.item(0, 0).setCheckState(Qt.Unchecked)
    assert dlg.save.isEnabled()
    dlg.reject()


def test_drop_and_file_picker_open_the_matching_replay_preview(window, app, monkeypatch, tmp_path):
    from PySide6.QtCore import QMimeData, QUrl

    path = str(tmp_path / "example.SC2Replay")
    picker = Mock(return_value=(path, ""))
    monkeypatch.setattr("companion.window.QFileDialog.getOpenFileName", picker)
    show = Mock()
    monkeypatch.setattr(window, "show_tickets", show)
    window.import_build()
    show.assert_called_once_with(False, replays=True)
    show.return_value.import_replay.assert_called_once_with(path)
    show.reset_mock()
    data = QMimeData()
    data.setUrls([QUrl.fromLocalFile(path)])
    drop = Mock()
    drop.mimeData.return_value = data
    window.dropEvent(drop)
    app.processEvents()
    show.assert_called_once_with(False, replays=True)
    show.return_value.import_replay.assert_called_once_with(data.urls()[0].toLocalFile())
    picker.assert_called_once()


@pytest.mark.parametrize(
    "area, expected, sidebar",
    [
        ((1280, 672), (1250, 624), 326),
        ((1366, 720), (1320, 672), 326),
        ((1536, 816), (1320, 742), 326),
        ((1920, 1032), (1632, 877), 326),
        ((2560, 1392), (2176, 1183), 454),
        ((3072, 1680), (2611, 1428), 470),
        ((3840, 2112), (3264, 1795), 470),
    ],
)
def test_first_run_layout(app, service, monkeypatch, area, expected, sidebar):
    monkeypatch.setattr(QScreen, "availableSize", lambda _: QSize(*area))
    monkeypatch.setattr(QScreen, "availableGeometry", lambda _: QRect(0, 0, *area))
    monkeypatch.setattr("companion.window.Hotkeys", Mock())
    monkeypatch.setattr("companion.window.find_game", lambda: None)
    monkeypatch.setattr("companion.window.QSystemTrayIcon.isSystemTrayAvailable", lambda: False)
    w = Window(service)
    try:
        w.show()
        app.processEvents()
        assert w.size() == QSize(*expected)
        assert w.guide.panel.isVisible() and w.guide.panel.width() == 280
        assert w.library.sizes()[0] == sidebar
        assert w.preview.splitter.preferred == [45, 55]
        assert w.preview.lower.preferred == [36, 64]
        assert w.preview.left.preferred == [69, 31]
        assert w.settings.font().pixelSize() == 14
    finally:
        w.shutdown()
        w.close()
        w.deleteLater()


def test_desktop_text_size(window, service, app):
    dlg = Preferences(window)
    assert dlg.text_size.currentData() == 100
    assert not unsaved(dlg)
    dlg.text_size.setCurrentIndex(dlg.text_size.findData(120))
    assert unsaved(dlg)
    dlg.reject()
    assert window.settings.font().pixelSize() == 14

    dlg = Preferences(window)
    assert dlg.text_size.currentData() == 100
    dlg.text_size.setCurrentIndex(dlg.text_size.findData(120))
    dlg.apply()
    app.processEvents()
    assert window.settings.font().pixelSize() == 17
    assert window.list.visualItemRect(window.list.item(0)).height() == 115
    assert service.settings.scale == service.settings.macro_layout.scale == 1

    restored = Window(service, False)
    try:
        restored.show()
        app.processEvents()
        assert restored.settings.font().pixelSize() == 17
        dlg = Preferences(restored)
        assert dlg.text_size.currentData() == 120
        dlg.defaults()
        dlg.apply()
        assert restored.settings.font().pixelSize() == 14
    finally:
        restored.shutdown()
        restored.close()
        restored.deleteLater()


def test_settings(window, service):
    dlg = Preferences(window)
    dlg.fields["scale"].setValue(1.5)
    dlg.apply()
    assert service.settings.scale == 1.5
    dlg.defaults()
    dlg.apply()
    assert service.settings.scale == 1
    assert combination("Ctrl+Alt+F8") == (0x4003, 119)
    for key in ["", "A", "Ctrl+A, Alt+B", "F1, F2"]:
        with pytest.raises(ValueError):
            combination(key)


def test_historical_html_rows_are_isolated_by_player():
    html = """<table>
    <tr><td>19</td><td>1:26</td><td>Reaper,&nbsp;<b>Orbital Command</b></td><td>Factory</td></tr>
    <tr><td>22</td><td>2:00</td><td>Marine x2, Barracks Reactor</td><td>also, Factory</td></tr>
    <tr><td>25</td><td></td><td>Starport</td></tr></table>"""
    assert [c.label for c in paste(copied_table(html))[0].visible] == [
        "Orbital Command",
        "Barracks Reactor",
    ]
    with pytest.raises(ValueError, match="one player"):
        copied_table(html + html)


def test_pack_variants(tmp_path, app):
    img = QImage(20, 20, QImage.Format_ARGB32)
    img.fill(Qt.red)
    for name in ("Tech_Lab", "Supply Depot", "orbital-command", "barracksreactor"):
        img.save(str(tmp_path / (name + ".png")))
    img.fill(Qt.blue)
    img.save(str(tmp_path / "surveillancestation.png"))
    pack = Pack(str(tmp_path))
    assert "Tech Lab" not in pack.missing and "Supply Depot" not in pack.missing
    assert "Reactor" in pack.missing
    assert pack.images["Orbital Command"].pixelColor(0, 0) == QColor("blue")


def test_hidden_rate(window, monkeypatch):
    monkeypatch.setattr("companion.window.bounds", lambda *_: None)
    window.control("start")
    window.tick()
    assert not window.overlay.isVisible() and window.timer.interval() == 100
    monkeypatch.setattr("companion.window.bounds", lambda *_: QRect(0, 0, 1920, 1080))
    window.tick()
    window.tick()
    assert window.overlay.isVisible() and window.timer.interval() == 16
