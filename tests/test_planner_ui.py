import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from companion.model import Build, Cue, Settings
from companion.planning.reference import GAME5_DROP, is_game5, original, structures_at
from companion.planning.spec import LOOPS
from companion.timeline import Pack, Timeline
from companion.widgets import Preview
from companion.window import Window


@pytest.fixture
def studio(app, service):
    window = Window(service, False)
    window.show()
    app.processEvents()
    yield window
    window.shutdown()
    window.close()
    window.deleteLater()
    app.processEvents()


@pytest.fixture
def replay_preview(app, studio):
    studio.resize(1600, 1000)
    app.processEvents()
    p = studio.preview
    p.load(original(), studio.pack, studio.service.settings, inspect_only=True)
    p.markers.primary.click()
    app.processEvents()
    return p


@pytest.mark.skipif(not os.environ.get("SC2_TEST_REPLAY"), reason="Game 5 file optional")
def test_drop_is_reconstructed_from_actual_selections():
    from pathlib import Path

    import sc2reader

    from companion.imports import replay_path
    from tools.drop_benchmark import first_drop

    path = Path(os.environ["SC2_TEST_REPLAY"])
    game = sc2reader.load_replay(str(path), load_map=False)
    assert (
        first_drop(game, next(p.pid for p in game.players if p.play_race == "Terran")) == GAME5_DROP
    )
    assert is_game5(replay_path(path)[0])


def test_buildings_at_playhead(replay_preview):
    preview = replay_preview
    counts = preview.buildings
    assert counts.isVisible()
    assert counts.totals == {"Buildings": (12, 3), "Add-ons": (3, 1)}
    assert counts.counts["Supply Depot"] == (4, 1)
    preview.jump_time(0)
    assert counts.totals == {"Buildings": (1, 0), "Add-ons": (0, 0)}
    preview.jump(preview.cues[0])
    assert counts.counts["Supply Depot"] == (0, 1)
    preview.jump_time(862 / LOOPS)
    assert counts.counts["Supply Depot"] == (1, 0)
    preview.jump_time(420)
    assert counts.counts["Command Center"] == (2, 1)
    assert counts.counts["Barracks"] == (2, 3)
    assert counts.totals == {"Buildings": (19, 4), "Add-ons": (5, 0)}
    preview.markers.primary.click()
    assert counts.totals["Buildings"] == (12, 3)
    for frame in (2508, 4402, 5228, 5308, 5371, 7942):
        assert structures_at(frame / LOOPS) == structures_at((frame - 1) / LOOPS)


def test_grid_updates_replay_totals(replay_preview, studio, app):
    studio.resize(3200, 1340)
    app.processEvents()
    p = replay_preview
    c = p.canvas
    head, speed = c.axis()
    point = c.rect().bottomLeft()
    point.setX(round(head + (100 - c.t) * speed))
    QTest.mouseClick(c, Qt.LeftButton, pos=point)
    assert abs(c.t - 100) < 0.15
    assert p.production.alive["Medivac"] == 0
    assert p.buildings.counts["Command Center"] == (1, 1)
    assert p.now.text().startswith(("1:39", "1:40"))


def test_first_drop_playback(replay_preview, studio):
    p = replay_preview
    assert "4:33.53" in p.markers.primary.text()
    assert p.slider.benchmark == 273527 and p.markers.primary.isChecked()
    assert p.production.alive == {"SCV": 34, "Marine": 16, "Medivac": 2, "Reaper": 1}
    assert p.production.origins == [30, 4]
    assert p.buildings.counts["Supply Depot"][0] == 4
    p.slider.setValue(273526)
    assert p.production.alive["Medivac"] == 0
    for frame in (GAME5_DROP.ready, GAME5_DROP.depart, GAME5_DROP.unload, GAME5_DROP.attack):
        p.jump_time(frame / LOOPS)
        assert 0 <= p.canvas.t - frame / LOOPS < 0.001
    p.jump_time(420)
    assert p.production.alive["Marine"] == 22
    assert p.production.alive["SCV"] == 46
    pos = p.slider.rect().center()
    pos.setX(p.slider.goal_x())
    QTest.mouseClick(p.slider, Qt.LeftButton, pos=pos)
    assert p.slider.value() == 273527
    assert studio.overlay.benchmark is None
    assert studio.service.get(1).cutoff == 275


def test_read_only_selection_and_units(replay_preview, service):
    before = service.get(1).model_dump()
    p = replay_preview
    cards = p.production
    assert not p.overview.isVisible()
    p.jump_time(0)
    assert cards.alive["SCV"] == 12 and cards.alive["Medivac"] == 0
    p.jump_time(320)
    assert cards.alive["Siege Tank"] == 1
    p.jump_time(420)
    assert cards.alive["Marine"] == 22 and cards.alive["Reaper"] == 0
    p.markers.primary.click()
    assert "Siege Tank" not in cards.alive
    assert service.get(1).model_dump() == before


@pytest.mark.parametrize("size", [(900, 680), (1280, 760), (2000, 1000)])
def test_responsive_inline_replay(replay_preview, studio, app, size):
    studio.resize(*size)
    app.processEvents()
    p = replay_preview
    assert p.canvas.width() == p.width()
    assert (
        p.canvas.mapTo(studio, p.canvas.rect().bottomLeft()).y()
        < p.slider.mapTo(studio, p.slider.rect().topLeft()).y()
    )
    assert p.production.isVisible()
    assert abs(p.buildings_section.height() - p.units_section.height()) <= 1
    timeline_height = p.markers.height() + p.canvas.height()
    assert abs(timeline_height - p.buildings_section.height() - p.units_section.height()) <= 2
    assert p.markers.primary.isVisible()


def test_no_benchmark_for_unverified_build(studio, app):
    assert is_game5(original())
    b = studio.service.get(1).model_copy(deep=True)
    b.cues[4].at += 1
    assert not is_game5(b)
    studio.service.save(b)
    studio.tick()
    app.processEvents()
    preview = studio.preview
    assert not preview.markers.phases and not preview.production.enabled
    assert not preview.buildings.isVisible()
    assert preview.slider.benchmark is None and preview.canvas.benchmark is None
    assert preview.canvas.cutoff == 275


def test_replay_opens_inline_only(studio, app):
    assert not hasattr(studio, "visualizer") and not hasattr(studio, "open_visualizer")
    studio.goal.click()
    assert studio.preview.isVisible() and studio.preview.slider.value() == 273527
    assert app.activeModalWidget() is None


def test_grouped_step_and_third_row(app):
    b = Build(
        name="Burst",
        cues=[
            Cue(at=1, structure="Barracks"),
            Cue(at=1.5, structure="Barracks"),
            Cue(at=2, structure="Barracks"),
            Cue(at=3, structure="Barracks"),
            Cue(at=3.1, structure="Supply Depot"),
            Cue(at=3.2, structure="Factory"),
            Cue(at=8, structure="Barracks"),
        ],
    )
    preview = Preview()
    preview.load(b, Pack(""), Settings(), 1)
    canvas = preview.canvas
    assert len(canvas.plan) == 4 and canvas.rows == 3
    assert len(canvas.group_description(b.cues[0]).splitlines()) == 4
    for cue in b.cues[1:4]:
        preview.step(1)
        assert preview.focus_cue is cue
        assert "×4" in preview.info.text()
    preview.step(1)
    assert preview.focus_cue is b.cues[4] and "×4" not in preview.info.text()
    overlay = Timeline(True)
    overlay.resize(408, 150)
    overlay.load(b, Pack(""), Settings())
    overlay.seek(1)
    assert overlay.rows == 3 and overlay.track_width == 408
    rects = [rect for _, rect, _ in overlay.sprites()]
    assert all(not a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1 :])
    assert overlay.grab().width() == 408
    overlay.close()
    preview.deleteLater()
