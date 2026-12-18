from types import SimpleNamespace

from companion.model import seed
from companion.planning.benchmarks import PROFILES, fingerprint
from companion.planning.counts import RECORDINGS, SHEET_ORDERS, Recording, counts_for
from companion.planning.profiles import REPLAY_DEFAULTS
from companion.planning.spec import LOOPS
from companion.window import Window
from tools.export_counts import extract


def test_tournament_armies_exist_at_gold_and_fit_practice_window():
    expected = {
        "One-Base Tank Drop": {"Marine": 5, "Siege Tank": 1, "Medivac": 1},
        "3 Rax - Stim +1 (Nicoract)": {"Marine": 13, "Marauder": 6},
        "Proxy Marauder (ByuN)": {"Marine": 3, "Marauder": 2},
        "Clem - Hellion Liberator": {"Hellion": 6, "Liberator": 1},
        "Three-Base Turtle Mech (Dolan)": {"Siege Tank": 3, "Raven": 2},
        "Widow Mine Drop into 3 CC (Vindicta)": {"Widow Mine": 2, "Medivac": 1},
        "Clem · Mine drop vs ShoWTimE": {"Widow Mine": 3, "Medivac": 1},
        "HeroMarine · 3 CC vs Serral": {"Hellion": 6, "Banshee": 1},
        "Maru · Raven vs Cure": {"Siege Tank": 1, "Cyclone": 1, "Raven": 1},
    }
    for key, (name, cutoff) in REPLAY_DEFAULTS.items():
        sha, pid, marks = PROFILES[key]
        last, units, buildings = RECORDINGS[sha, pid]
        frame = marks[0][0]
        assert frame < cutoff * LOOPS <= last
        track = Recording(units, buildings)
        army = expected.pop(name)
        assert army.items() <= track.units_at(frame / LOOPS)[0].items()
        assert not army.items() <= track.units_at((frame - 1) / LOOPS)[0].items()
    assert not expected


def test_tracks_cover_reviewed_library():
    assert set(SHEET_ORDERS) == {key for key, (sha, _, _) in PROFILES.items() if not sha}
    assert set(RECORDINGS) == {(sha, pid) for sha, pid, _ in PROFILES.values() if sha}
    for sha, pid, goals in PROFILES.values():
        if not sha:
            continue
        end, units, buildings = RECORDINGS[sha, pid]
        assert max(g[0] for g in goals) <= end
        track = Recording(units, buildings)
        assert track.units_at(0)[0] == {"SCV": 12}
        assert track.buildings_at(0) == {"Command Center": (1, 0)}
        frames = {
            f for row in [*units.values(), *buildings.values()] for series in row for f in series
        }
        for f in frames:
            alive, _ = track.units_at(f / LOOPS)
            assert all(n >= 0 for n in alive.values())
            assert all(min(pair) >= 0 for pair in track.buildings_at(f / LOOPS).values())
        if goals[0][1] == "6 Hellbats ready":
            for (frame, _, _), kind in zip(goals[:2], ("Hellbat", "Hellion"), strict=True):
                alive, _ = track.units_at(frame / LOOPS)
                assert alive[kind] == 6 and alive.get("Hellion", 0) + alive.get("Hellbat", 0) == 6


def test_extract_cancellation_morph_and_death():
    def event(frame, name, tag, raw="", pid=1):
        return SimpleNamespace(
            frame=frame,
            name="Unit" + name + "Event",
            unit_id=tag,
            unit_type_name=raw,
            control_pid=pid,
        )

    events = [
        event(0, "Born", 1, "CommandCenter"),
        event(1, "Init", 2, "StarportTechLab"),
        event(2, "Born", 3, "Hellion"),
        event(2, "Born", 4, "Marine", 2),
        event(3, "TypeChange", 1, "OrbitalCommand"),
        event(4, "Died", 2),
        event(5, "TypeChange", 3, "HellionTank"),
        event(6, "Init", 5, "FactoryReactor"),
        event(7, "Done", 5),
        event(8, "TypeChange", 5, "StarportReactor"),
        event(9, "Died", 3),
        event(10, "Died", 5),
    ]
    track = Recording(*extract(events, 1, 10))
    assert track.units_at(4 / LOOPS)[0] == {"Hellion": 1}
    assert track.units_at(5 / LOOPS)[0] == {"Hellbat": 1}
    assert track.units_at(9 / LOOPS)[0] == {}
    assert track.buildings_at(3 / LOOPS)["Tech Lab"] == (0, 1)
    assert track.buildings_at(4 / LOOPS) == {"Command Center": (1, 0)}
    assert track.buildings_at(8 / LOOPS)["Reactor"] == (1, 0)
    assert track.buildings_at(10 / LOOPS) == {"Command Center": (1, 0)}


def test_sheet_counts_are_orders(monkeypatch):
    build = seed()
    build.origin = "sheet"
    key = fingerprint(build)
    monkeypatch.setitem(PROFILES, key, ("", 0, ((118, "Research", "Sheet"),)))
    monkeypatch.setitem(SHEET_ORDERS, key, {"Marine": (), "Marauder": (118, 118)})
    track = counts_for(build)
    assert track.sheet
    assert track.units_at(117)[0] == {"Marine": None, "Marauder": 0}
    assert track.units_at(118)[0]["Marauder"] == 2
    assert track.buildings_at(99)["Command Center"] == (2, 0)
    assert "Orbital Command" not in track.buildings_at(118)
    build.cues[1].at += 1
    assert counts_for(build) is None


def test_library_count_updates_when_scrubbing(app, service, monkeypatch):
    build = seed()
    build.origin = "recording"
    key = fingerprint(build)
    profile = next(p for p in PROFILES.values() if p[2][0][1] == "4 Hellions + Banshee")
    monkeypatch.setitem(PROFILES, key, profile)
    service.save(build)
    window = Window(service, False)
    try:
        window.timer.stop()
        window.resize(1650, 1000)
        window.hide_tickets()
        window.library.show()
        window.empty.hide()
        window.detail.show()
        window.show()
        app.processEvents()
        p = window.preview
        p.load(build, window.pack, service.settings)
        p.markers.primary.click()
        app.processEvents()
        assert p.production.isVisible() and p.history.isVisible()
        assert p.production.alive["Hellion"] == 4 and p.production.alive["Banshee"] == 1
        assert p.history.bases == 3 and p.history.counts[2] == 0
        p.jump_time(0)
        assert p.production.alive == {"SCV": 12}
        assert not any(p.history.counts)
        assert not window.overlay.goals
    finally:
        window.shutdown()
        window.close()
