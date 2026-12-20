from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget

from companion.model import Build, Cue, Settings, seed
from companion.planning.counts import Recording, Sheet
from companion.planning.spec import LOOPS
from companion.recall import Recall
from companion.timeline import Pack
from companion.widgets import Preview


def test_repeated_cues_and_equal_starts_in_either_order():
    b = Build(
        name="Ties",
        cues=[
            Cue(at=1, structure="Supply Depot"),
            Cue(at=1.5, structure="Supply Depot"),
            Cue(at=10, structure="Barracks"),
            Cue(at=10, structure="Orbital Command"),
            Cue(at=10, structure="Refinery"),
            Cue(at=10.01, structure="Factory"),
            Cue(at=75, structure="Reactor", parent="Barracks", parent_id="#1"),
            Cue(at=80, structure="Tech Lab", parent="Starport"),
            Cue(at=90, structure="Stimpack"),
        ],
    )
    run = Recall(b.visible)
    assert run.answer("Supply Depot") is b.cues[0]
    assert run.answer("Refinery") is None
    assert run.answer("Barracks") is None
    assert run.answer("Supply Depot") is b.cues[1]
    assert run.answer("Factory") is None
    assert run.answer("Refinery") is b.cues[4]
    assert run.answer("Barracks") is b.cues[2]
    assert run.answer(None) is b.cues[5]
    assert run.answer("Stimpack") is b.cues[8]
    assert run.finished and set(run.misses) == {1, 2, 4}
    assert b.visible[2].structure == "Barracks"


def test_recall_skips_routine_steps_without_changing_the_timeline(app):
    p = Preview(overview=Pack(""))
    p.resize(502, 390)
    b = seed()
    before = b.model_dump()
    p.load(b, Pack(""), Settings(), 123)
    p.show()
    app.processEvents()
    assert not any(btn.text() in ("Play", "Loop 30 s") for btn in p.findChildren(QPushButton))
    p.recall.click()
    app.processEvents()
    d = p.drill
    expected = [
        c for c in b.visible if c.structure not in {"Tech Lab", "Reactor", "Orbital Command"}
    ]
    assert len(p.cues) == 21
    assert d.session.order == expected and d.progress.maximum() == 15
    assert set(d.choices.buttons) == {c.label for c in expected}
    assert not p.splitter.isVisible() and not p.order_section.isVisible()
    assert not d.history.items and not d.results.isVisible()
    assert d.choices.verticalScrollBar().maximum() == 0
    assert "first" in d.title.text()
    d.choices.buttons["Barracks"].click()
    assert d.session.index == 0 and not d.history.items
    assert d.choices.mistake is d.choices.buttons["Barracks"]
    d.choices.buttons["Supply Depot"].click()
    assert d.choices.mistake is None and "next" in d.title.text()
    d.reveal.click()
    for i, cue in enumerate(expected[2:], 2):
        assert len(d.history.items) == i
        d.choices.buttons[cue.label].click()
    assert d.session.finished and d.results.count() == len(d.history.items) == 15
    assert "13 / 15" in d.score.text()
    assert "Revealed" in d.results.item(1).text()
    assert b.model_dump() == before and p.canvas.t == 123
    d.retry.click()
    assert not d.session.misses and not d.history.items
    for cue in expected:
        d.choices.buttons[cue.label].click()
    app.processEvents()
    assert "15 / 15" in d.score.text()
    # The fourth question is the expansion after the skipped first Orbital.
    d.results.scrollToItem(d.results.item(3))
    QTest.mouseClick(
        d.results.viewport(),
        Qt.MouseButton.LeftButton,
        pos=d.results.visualItemRect(d.results.item(3)).center(),
    )
    assert p.drill is None and p.splitter.isVisible() and p.focus_cue is b.visible[4]
    p.prev.click()
    assert p.focus_cue is b.visible[3] and p.focus_cue.structure == "Orbital Command"
    p.close()


def test_recall_disabled_when_only_skipped_actions_remain(app):
    b = Build(
        name="Routine actions",
        cutoff=100,
        cues=[
            Cue(at=30, structure="Barracks", enabled=False),
            Cue(at=60, structure="Tech Lab", parent="Factory"),
            Cue(at=65, structure="Reactor", parent="Starport"),
            Cue(at=90, structure="Orbital Command"),
            Cue(at=100, structure="Command Center"),
        ],
    )
    pack = Pack("")
    p = Preview(overview=pack)
    p.load(b, pack, Settings())
    assert not p.recall.isEnabled() and len(p.cues) == 3
    p.recall.click()
    assert p.drill is None
    b.cutoff = 101
    p.load(b, pack, Settings())
    p.recall.click()
    assert p.drill.session.order == [b.cues[-1]]
    p.drill.reveal.click()
    assert p.drill.session.finished and "0 / 1" in p.drill.score.text()
    p.close()


def test_track_events_preserve_losses_and_distinguish_sheet_orders():
    replay = Recording(
        {"SCV": ([0, 0, 21], []), "Marine": ([29, 29], [32, 34]), "Banshee": ([100], [])},
        {"Command Center": ([0], [0], [], []), "Factory": ([80], [], [], [])},
    )
    events, structures = replay.card_events(2)
    assert events == {"SCV": (21 / LOOPS,), "Marine": (29 / LOOPS, 29 / LOOPS)}
    assert replay.units_at(2)[0] == {"SCV": 3}
    assert structures == ("Command Center",)
    sheet = Sheet({"Marine": (), "Reaper": (1, 2, 3)}, {"Command Center": [0]})
    assert sheet.card_events(2)[0] == {"Marine": (), "Reaper": (1,)}


def test_count_cards_link_to_starts_and_completions(app):
    p = Preview(overview=Pack(""))
    p.resize(1120, 650)
    p.load(seed(), Pack(""), Settings())
    p.show()
    p.activateWindow()
    app.processEvents()
    units = dict(p.production.cards())
    assert "Siege Tank" not in units
    barracks = next(hit for hit in p.history.hits if hit[1] == 2)
    QTest.mouseMove(p.history.viewport(), barracks[0].center())
    app.processEvents()
    assert p.canvas.related_cue is p.cues[1]
    assert p.slider.related == (39000,) and p.canvas.t == 0
    QTest.mouseClick(p.history.viewport(), Qt.MouseButton.LeftButton, pos=barracks[0].center())
    assert 0 <= p.canvas.t - p.history.rows[2].start / LOOPS < 0.001 and not p.pinned
    p.jump_time(173.6)
    QTest.mouseClick(p.production, Qt.MouseButton.LeftButton, pos=units["Marine"].center())
    assert len(p.canvas.unit_times) == 16 and p.canvas.related_cue is None
    p.next.click()
    assert p.production.alive["Marine"] == 1 and p.production.increased == {"Marine"}
    p.next.click()
    assert p.production.alive["Marine"] == 2
    QTest.mouseClick(p.production, Qt.MouseButton.LeftButton, pos=units["Medivac"].center())
    assert p.slider.related == (273527, 273527)
    head, speed = p.canvas.axis()
    x = round(head + (p.canvas.unit_times[0] - p.canvas.t) * speed)
    QTest.mouseClick(p.canvas, Qt.MouseButton.LeftButton, pos=QPoint(x, 5))
    assert p.slider.value() == 273527 and "×2" in p.info.text()
    assert units == dict(p.production.cards())
    QTest.keyClick(p.slider, Qt.Key.Key_Escape)
    assert not p.pinned and not p.canvas.unit_times and not p.slider.related
    p.prev.click()
    assert p.canvas.t == 265 and not p.production.increased
    p.close()


def test_folded_sections_preserve_preview_split_and_refresh_counts(app, tmp_path):
    pack = Pack("")

    def open_preview():
        p = Preview(overview=pack, folder=tmp_path, practice=QWidget())
        p.resize(1020, 670)
        p.load(seed(), pack, Settings())
        p.show()
        app.processEvents()
        return p

    p = open_preview()
    p.splitter.moveSplitter(280, 1)
    expanded = p.splitter.sizes()
    before = p.practice.height()
    p.units_section.toggle.click()
    app.processEvents()
    assert p.practice.height() > before and p.history.isVisible()
    assert not p.production.isVisible()
    p.close()
    other = open_preview()
    assert other.history.isVisible() and not other.production.isVisible()
    other.jump_time(274)
    other.units_section.toggle.click()
    app.processEvents()
    assert other.splitter.sizes() == expanded
    assert other.production.alive["Medivac"] == 2
    assert other.history.counts == [18, 4, 13, 4, 0, 2]
    other.close()
