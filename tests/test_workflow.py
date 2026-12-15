from time import monotonic

import httpx
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from companion import imports
from companion.dialogs import ImportDialog, Review
from companion.service import Service
from companion.window import Window


def player(index, name, first):
    return f"""<div id="player-{index}"><h3>{name}<img alt="Terran"></h3>
        <table id="build-{index}">
        <tr><td>14</td><td>0:17</td><td>{first}</td><td>notes, Factory</td></tr>
        <tr><td>15</td><td>0:39</td><td>Marine, Barracks</td></tr>
        <tr><td>19</td><td>1:26</td><td>Reaper, Orbital Command</td></tr>
        <tr><td>21</td><td>1:59</td><td>Barracks Reactor</td></tr>
        </table></div>"""


@pytest.mark.parametrize("source", ["url", "paste"])
def test_from_import_to_repeated_practice(app, tmp_path, monkeypatch, source):
    db = tmp_path / "local.sqlite"
    service = Service(db)
    window = Window(service, False)
    dialog = ImportDialog(window)
    dialog.show()
    if source == "url":
        dialog.tabs.setCurrentIndex(0)
        html = player(1, "First", "Refinery") + player(2, "Second", "Supply Depot")
        fetch = imports.fetch
        mock = httpx.MockTransport(lambda req: httpx.Response(200, text=html))
        monkeypatch.setattr(imports, "fetch", lambda url: fetch(url, mock))
        dialog.url.setText("https://lotv.spawningtool.com/567/")
    else:
        dialog.tabs.setCurrentIndex(2)
        assert app.platformName() == "offscreen"
        app.clipboard().setText(
            "14\t0:17\tSupply Depot\tnotes, Factory\n15 0:39 Marine x2, Barracks\n19\xa01:26 Reaper, Orbital Command\n21 1:59 Barracks Reactor"
        )
        dialog.text.paste()
    dialog.submit.click()
    deadline = monotonic() + 3
    while dialog.isVisible() and monotonic() < deadline:
        QTest.qWait(20)
    assert dialog.result() == dialog.DialogCode.Accepted
    review = Review(window, dialog.choices)
    review.show()
    if source == "url":
        review.players.setCurrentIndex(1)
        assert review.build.player == "Second"
    review.cut.setText("1:59")
    review.table.item(1, 0).setCheckState(Qt.Unchecked)
    review.name.setText("Two cues")
    review.save.click()
    chosen = service.selected
    assert service.active == 1 and chosen != 1
    window.shutdown()
    service.engine.dispose()
    reopened = Service(db)
    window = Window(reopened, False)
    assert reopened.selected == chosen and reopened.active == 1
    build = reopened.get(chosen)
    assert [c.label for c in build.visible] == ["Supply Depot", "Orbital Command"]
    assert build.cues[3].enabled and not build.cues[1].enabled
    edit = Review(window, [build], chosen)
    edit.cut.setText("2:00")
    edit.activate.click()
    assert (
        reopened.active == chosen and reopened.get(chosen).visible[-1].label == "Barracks Reactor"
    )
    window.tick()
    window.control("toggle")
    window.control("toggle")
    assert reopened.snapshot()["status"] == "Paused"
    window.control("start")
    assert reopened.snapshot()["status"] == "Running" and reopened.snapshot()["elapsed"] < 1
    reopened.delete(chosen)
    window.tick()
    assert not window.overlay.isVisible() and reopened.selected == 1 and not reopened.active
    window.shutdown()
    reopened.engine.dispose()
