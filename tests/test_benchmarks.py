from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from companion.model import Settings, seed
from companion.planning.benchmarks import PROFILES, fingerprint, milestones
from companion.timeline import Pack, Timeline
from companion.widgets import Preview
from tools.inspect_benchmarks import analyze


def test_sheet_starts_and_replay_bindings(monkeypatch, app):
    build = seed()
    build.origin = "synthetic"
    monkeypatch.setitem(
        PROFILES, fingerprint(build), ("", 0, ((39, "Barracks", "Sheet"), (17, "Depot", "Sheet")))
    )
    assert not milestones(build)[0].recorded
    preview = Preview()
    preview.resize(1400, 300)
    preview.load(build, Pack(""), Settings())
    preview.show()
    app.processEvents()
    slider = preview.slider
    assert slider.benchmark == 39000
    labels = preview.markers
    assert labels.primary.text().startswith("Sheet · Barracks")
    assert labels.title.text() == "TIMELINE"
    assert labels.geometry().bottom() + 1 == preview.canvas.y()
    depot, barracks = (control for _, control in labels.phases)
    for width in (1400, 360, 1650):
        preview.resize(width, 420)
        app.processEvents()
        assert not depot.geometry().intersects(barracks.geometry())
        for control in (depot, barracks):
            assert labels.rect().contains(control.geometry())
            assert not labels.title.geometry().intersects(control.geometry())
            assert control.property("markerColor") == "#81bfff"
    labels.primary.click()
    assert slider.value() == 39000 and barracks.isChecked()
    head, speed = preview.canvas.axis()
    assert [x for _, x, _ in labels.leaders] == [
        round(head + (t - preview.canvas.t) * speed) for t, _ in labels.phases
    ]
    pos = slider.rect().center()
    pos.setX(slider.goal_x(17000))
    QTest.mouseClick(slider, Qt.MouseButton.LeftButton, pos=pos)
    assert slider.value() == 17000
    overlay = Timeline(True)
    overlay.load(build, Pack(""), Settings())
    assert not overlay.goals
    build.name = "renamed"
    assert len(milestones(build)) == 2
    build.matchup = "TvT"
    assert not milestones(build)
    build.matchup = "TvZ"
    build.cues[1].at += 1
    assert not milestones(build)
    preview.load(build, Pack(""), Settings())
    assert labels.primary is None and not labels.phases and not labels.leaders
    assert not depot.isVisible() and not barracks.isVisible()
    preview.close()


def test_independent_sites_scout_and_home_disruption():
    data = {
        "troops": {1: (1, "Reaper"), 2: (30, "Liberator"), 3: (35, "WidowMine")},
        "struct": [],
        "tech": [],
        "morph": [],
        "obs": [],
        "orders": [(50, [2, 3], "Attack", 0.6, None, [], 0, "TargetPointCommandEvent")],
        "lost": [
            (70, True, 1, None, 0.6, "Reaper", "Probe", (70, 70)),
            (80, True, 2, None, 0.7, "Liberator", "Probe", (70, 70)),
            (85, True, 3, None, 0.6, "WidowMine", "Probe", (10, 90)),
            (89, False, None, None, -0.8, "Zealot", "SCV", (10, 5)),
        ],
    }
    result = analyze(data)
    assert not result["original"]
    assert [w["units"] for w in result["waves"]] == [[2], [3]]
    assert result["disruption"] == 89
    assert result["orders"][0]["seen"] == [2, 3]
    data["orders"][0] = (50, [2, 3], "Attack", 0.6, None, [], 1, "TargetPointCommandEvent")
    assert not analyze(data)["orders"]


def test_banshee_harass_and_pressure_are_independent_targets(monkeypatch, app):
    from companion.planning.counts import counts_for
    from companion.planning.spec import LOOPS

    b = seed()
    b.origin = "test"
    b.cutoff = 315
    profile = next(p for p in PROFILES.values() if p[2][0][1] == "Banshee + Cloak")
    monkeypatch.setitem(PROFILES, fingerprint(b), profile)
    preview = Preview(overview=Pack(""))
    preview.resize(570, 391)
    preview.show()
    preview.load(b, Pack(""), Settings())
    app.processEvents()
    assert [color for _, color in preview.slider.goals] == ["#ffc454", "#81bfff", "#ffc454"]
    assert preview.canvas.geometry().bottom() < preview.slider.y()
    t, button = preview.markers.phases[-1]
    assert button.property("markerColor") == "#ffc454" and t == 6689 / LOOPS
    button.click()
    assert {"Marine": 6, "Cyclone": 2, "Siege Tank": 1}.items() <= preview.production.alive.items()
    assert counts_for(b).units_at(6688 / LOOPS)[0]["Marine"] < 6
    assert "6:21.43" in preview.history_section.hint.text()
    preview.close()


def test_library_profiles():
    assert len(PROFILES) == 25
    assert len({(sha, pid) for sha, pid, _ in PROFILES.values() if sha}) == 20
    for sha, player, marks in PROFILES.values():
        assert bool(sha) == bool(player)
        assert all(t > 0 and label and evidence for t, label, evidence in marks)
