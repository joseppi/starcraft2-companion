"""Replay targets, card rendering and offline Discover refresh."""

import sqlite3
from contextlib import closing

import pytest
from PySide6.QtGui import QFont, QFontMetrics

from companion import discovery
from companion.model import ReplayTrack, seed
from companion.planning.benchmarks import fingerprint, milestones
from companion.planning.catalog import CATALOG, opening, presentation, timeline_goals
from companion.planning.counts import counts_for
from companion.planning.inspection import milestone
from companion.planning.profiles import PROFILES
from companion.planning.recordings import RECORDINGS
from companion.planning.spec import LOOPS
from companion.replay_store import ReplayStore
from companion.sidebar import OpeningCard, OpeningTitle
from companion.starters import starter_openings
from companion.widgets import STYLE
from companion.window import Window


def reviewed_build(monkeypatch, name, cutoff):
    """Bind the saved replay evidence to test cues without needing a personal library."""
    key = next(k for k, entry in CATALOG.items() if entry[0] == name)
    build = seed().model_copy(update={"origin": "test", "name": name, "cutoff": cutoff})
    monkeypatch.setitem(CATALOG, fingerprint(build), CATALOG[key])
    monkeypatch.setitem(PROFILES, fingerprint(build), PROFILES[key])
    return build


def tournament_game(starter):
    b = next(b for b in starter_openings() if b.name.startswith(starter))
    digest, pid, _ = PROFILES[fingerprint(b)]
    end, units, buildings = RECORDINGS[digest, pid]
    target, ready, tag = milestone(units, buildings, False)
    b.track = ReplayTrack(
        signature=fingerprint(b),
        pid=pid,
        end=end,
        units=units,
        buildings=buildings,
        target=target,
        ready=ready,
        tag=tag,
        opponent="Opponent",
        played="2026-04-04",
    )
    b.creator = discovery.EVENTS["hsc28"].name
    return b


def test_six_hellions_come_from_the_first_banshee_frame(monkeypatch):
    b = reviewed_build(monkeypatch, "HeroMarine - 3CC Banshee", 286)
    card = opening(b)
    assert card.ready == 5919
    assert card.title == "Fast 3 CC · 6 Hellions + Banshee"
    assert card.units == ("Hellion", "Banshee")
    assert card.army == (("Hellion", 6), ("Banshee", 1))
    assert timeline_goals(b)[0].title == "6 Hellions + Banshee"
    assert timeline_goals(b)[0].color == milestones(b)[0].color
    b.name = "My Viking practice"
    assert presentation(b) == (b.name, "Eco")
    assert presentation(b, prefer_target=True) == (card.title, "Eco")
    assert opening(b).units == card.units
    b.cutoff = 264
    assert not opening(b).units


@pytest.mark.parametrize(
    "name,cutoff,expected,kinds",
    [
        (
            "HeroMarine - Raven Bio",
            345,
            "Raven + 2 Tanks → 21 Marines",
            ("Raven", "Siege Tank", "Marine"),
        ),
        (
            "Cloaked Banshee",
            315,
            "Cloaked Banshee → 6 Marines + 2 Cyclones + Tank",
            ("Banshee", "Marine", "Cyclone", "Siege Tank"),
        ),
    ],
)
def test_only_verified_followups_inside_cutoff(monkeypatch, name, cutoff, expected, kinds):
    b = reviewed_build(monkeypatch, name, cutoff)
    assert (opening(b).title, opening(b).units) == (expected, kinds)
    primary, followup = [m for m in milestones(b) if m.practice_target]
    b.cutoff = int(followup.at)
    assert primary.at < b.cutoff
    assert "→" not in opening(b).title
    assert "Marine" not in opening(b).units


def test_reviewed_push_supersedes_earlier_threshold_and_extra_defender(tmp_path):
    b = tournament_game("3 Rax")
    card = opening(b)
    assert b.track.ready == 5500 < card.ready == 6664
    assert counts_for(b).units_at(card.ready / LOOPS)[0]["Marine"] == 13
    assert card.title == "12 Marines + 6 Marauders"
    store = ReplayStore(tmp_path / "discover")
    store.replace("hsc28", b.creator, [b])
    with closing(store.connect()) as db, db:
        db.execute("PRAGMA user_version=4")
        db.execute("""UPDATE openings SET units='["Marine","Marauder"]'""")
    store = ReplayStore(tmp_path / "discover")
    (row,) = store.page(compatible=False).rows
    assert row.army == (("Marine", 12), ("Marauder", 6))
    assert list((tmp_path / "backups").glob("catalog-v4-*.sqlite"))
    assert (row.ready, row.units) == (card.ready, ("Marine", "Marauder"))
    assert row.name.startswith(card.title)
    assert store.load(row.id) == b


def test_automatic_checkpoint_uses_survivors_and_leaves_scouts_out():
    b = tournament_game("HeroMarine")
    b.origin = "different game"
    b.track.signature = fingerprint(b)
    frame = b.track.ready
    b.track.units.update(
        {
            "Hellion": ([frame - 20] * 7 + [frame + 1], [frame - 1]),
            "Cyclone": ([frame - 10, frame], []),
            "Siege Tank": ([frame - 20], []),
            "Reaper": ([frame - 40], []),
        }
    )
    card = opening(b)
    assert card.units == ("Hellion", "Cyclone", "Banshee")
    assert card.primary == "6 Hellions + 2 Cyclones + Banshee"
    assert not timeline_goals(b)[0].practice_target
    b.cues[0].at += 1
    assert not opening(b).units


def test_mine_checkpoint_uses_actual_count_without_home_marines():
    b = tournament_game("Clem · Mine drop")
    b.origin = "new tournament"
    b.track.signature = fingerprint(b)
    assert b.track.target == "2 Mines + Medivac"
    assert counts_for(b).units_at(b.track.ready / LOOPS)[0]["Marine"] == 7
    assert opening(b).primary == "3 Mines + Medivac"
    assert opening(b).units == ("Widow Mine", "Medivac")


def test_mixed_bio_and_dedicated_reaper_groups():
    b = tournament_game("Clem · Mine drop")
    b.origin = "other"
    b.track.signature = fingerprint(b)
    b.track.target = "2 Medivacs"
    b.track.tag = "Timing"
    b.track.units = {
        "Marine": ([1000] * 18, []),
        "Marauder": ([1200] * 3, []),
        "Medivac": ([b.track.ready] * 2, []),
    }
    assert opening(b).primary == "18 Marines + 3 Marauders + 2 Medivacs"
    assert opening(b).units == ("Marine", "Marauder", "Medivac")
    b.track.target = "4 Hellions"
    b.track.units = {"Reaper": ([1000] * 4, []), "Hellion": ([b.track.ready] * 4, [])}
    assert opening(b).primary == "4 Reapers + 4 Hellions"
    b.track.units["Reaper"][1].extend([2000, b.track.ready])
    assert opening(b).units == ("Hellion",)


def test_existing_catalog_refreshes_once_and_saves_the_same_force(app, service):
    b = tournament_game("Clem · Mine drop")
    b.name = "2 Mines + Medivac · Clem"
    folder = service.folder / "discover"
    store = ReplayStore(folder)
    store.replace("hsc28", b.creator, [b])
    with closing(store.connect()) as db, db:
        db.execute("PRAGMA user_version=1")
        db.execute("UPDATE openings SET units='[]', name=?, search_text='old'", (b.name,))
        original = db.execute("SELECT id,payload FROM timelines").fetchall()
    w = Window(service, False)
    try:
        w.show()
        w.discover_tab.click()
        app.processEvents()
        d = w.discover
        d.compatible.setChecked(False)
        d.search.setText("3 Mines")
        (row,) = d.rows
        assert row.name == d.title.text() == "3 Mines + Medivac · Clem"
        assert row.units == ("Widow Mine", "Medivac")
        assert d.list.item(0).data(OpeningCard.details)[3] == (3, 1)
        assert d.preview.markers.primary.text().startswith("3 Mines + Medivac")
        d.add.click()
        assert service.active == 1
        saved = service.get(service.selected)
        assert saved.name == row.name and opening(saved).units == row.units
        assert w.list.currentItem().data(OpeningCard.details)[3] == (3, 1)
        reopened = ReplayStore(folder)
        with closing(reopened.connect()) as db:
            assert db.execute("SELECT id,payload FROM timelines").fetchall() == original
        (backup,) = (folder.parent / "backups").glob("catalog-v1-*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute("SELECT name FROM openings").fetchone()[0] == b.name
    finally:
        w.shutdown()
        w.close()


def test_long_summary_wraps_between_units(app):
    font = QFont("Segoe UI")
    font.setPixelSize(12)
    metrics = QFontMetrics(font)
    text = "2 Mines + Liberator + 2 Tanks + 10 Marines"
    parts = OpeningCard.split_summary(text, metrics, 148)
    assert parts[1:] == ("2 Mines + Liberator", "+ 2 Tanks + 10 Marines")
    assert all(metrics.horizontalAdvance(line) <= 148 for line in parts[1:])
    assert not OpeningCard.split_summary(text, metrics, 28)


@pytest.mark.parametrize("style", ["head", "title"])
def test_target_heading_keeps_the_last_unit_in_a_narrow_pane(app, style):
    heading = OpeningTitle(style, wrap=True)
    heading.setStyleSheet(STYLE)
    heading.ensurePolished()
    heading.setText("18 Marines + 3 Marauders + 2 Medivacs · Clem")
    heading.resize(210, 35)
    font, text = heading.fitted()
    assert text.replace("\n", " ") == heading.text()
    assert "2 Medivacs" in text
    metrics = QFontMetrics(font)
    assert len(text.splitlines()) * metrics.height() <= heading.height()
    assert all(metrics.horizontalAdvance(line) <= heading.width() for line in text.splitlines())
    heading.resize(900, 35)
    assert heading.fitted() == (heading.font(), heading.text())
