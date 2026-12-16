import pytest
from PySide6.QtCore import Qt

from companion import imports
from companion.dialogs import Review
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
def test_saved_legacy_sheets_reopen_for_review_and_repeated_practice(app, tmp_path, source):
    db = tmp_path / "local.sqlite"
    service = Service(db)
    if source == "url":
        html = player(1, "First", "Refinery") + player(2, "Second", "Supply Depot")
        build = imports.parse_page(html, "https://lotv.spawningtool.com/567/")[1]
        assert build.player == "Second"
    else:
        build = imports.paste(
            "14\t0:17\tSupply Depot\tnotes, Factory\n15 0:39 Marine x2, Barracks\n19\xa01:26 Reaper, Orbital Command\n21 1:59 Barracks Reactor"
        )[0]
    chosen = service.save(build)
    service.engine.dispose()
    service = Service(db)
    window = Window(service, False)
    review = Review(window, [service.get(chosen)], chosen)
    review.show()
    review.cut.setText("1:59")
    review.table.item(1, 0).setCheckState(Qt.Unchecked)
    review.name.setText("Two cues")
    review.save.click()
    assert service.active == 1 and service.selected == chosen != 1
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
