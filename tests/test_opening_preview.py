"""Offline opening details: timings, grouped markers, production evidence and cursor."""

import os
import struct
import zlib
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
from itertools import combinations
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest

from companion.browsing import installed_icons
from companion.browsing.comparison import placements
from companion.browsing.extract import extract
from companion.browsing.icons import BrowseArt
from companion.browsing.installed_icons import PINS
from companion.browsing.opening_axis import GAME5_ORDERS, axis_layout, groups, opening_steps, placed
from companion.browsing.opening_history import production_rows
from companion.browsing.openings import FOCUS, Card, Recording, Step
from companion.browsing.preview import ReplayPreview
from companion.imports import decode_replay
from companion.model import Producer
from companion.opponents.moves import selected_at, selected_commands
from companion.planning.reference import GAME5_HASH
from companion.replay_timeline import (
    FACILITY_ORDER,
    UNIT_ORDER,
    Count,
    Marker,
    PlayerTimeline,
    Snapshot,
    Start,
    build_timelines,
)
from companion.timeline import Pack
from companion.widgets import desktop_style


def opening(*steps, matchup="ZvZ", end=10080):
    card = Card(
        origin="a" * 64,
        pid=4,
        team=1,
        matchup=matchup,
        map_name="Island",
        player="One",
        opponent="Two",
        name="One",
        event="local",
        tag="",
        reviewed=False,
        played="",
        version="",
        end=end,
        frames=end,
        army=(),
    )
    return Recording(card=card, steps=steps)


@pytest.fixture
def view(app, tmp_path):
    preview = ReplayPreview(tmp_path, "opening-test")
    preview.setStyleSheet(desktop_style(100))
    preview.resize(994, 724)
    preview.show()
    app.processEvents()
    yield preview
    preview.close()
    preview.deleteLater()
    app.processEvents()


def test_large_viewports_add_lanes_without_changing_steps_or_scrub_position(app, view):
    steps = (
        Step(frame=300, name="Overlord", action="Overlord", ready=700),
        Step(frame=1200, name="Hatchery", action="Build", ready=2800),
        Step(frame=2200, name="Spawning Pool", action="Build", ready=3100),
        Step(frame=3200, name="Queen", action="Unit", ready=4000),
        Step(frame=3400, name="Zergling", action="Unit", count=2),
    )
    view.load(opening(*steps), BrowseArt(Pack(""), "Zerg"))
    view.track.setValue(4100)
    sizes = []
    for width, height, rows in ((1440, 900, 3), (2560, 1440, 4), (3840, 2160, 5), (1020, 742, 3)):
        view.resize(width, height)
        app.processEvents()
        track = view.track
        assert track.lanes == rows and track.value() == 4100
        assert {g.name for _, g in track.hits} == {"Overlord", "Hatchery", "Queen", "Spawning Pool"}
        assert all(track.rect().contains(r) for r, _ in track.hits)
        assert all(not a.intersects(b) for (a, _), (b, _) in combinations(track.hits, 2))
        sizes.append((track.hits[0][0].width(), view.stock.height(), view.order.iconSize().width()))
    for original, qhd, uhd, compact in zip(*sizes, strict=True):
        assert compact <= original < qhd < uhd


def test_clustered_replay_buildings_keep_all_totals_and_exact_event_references():
    markers = tuple(
        Marker("Barracks", total, (Start(at, at + 1040),))
        for at, total in ((600, 2), (780, 5), (960, 8), (9000, 9))
    )
    for width, height in ((630, 43), (1850, 190), (2810, 340)):
        bounds = QRect(50, 23, width, height)
        layout = list(placements(markers, bounds, lambda at, w=width: 50 + at * w // 30000))
        assert Counter(marker for _, marker in layout) == Counter(markers)
        assert all(bounds.contains(r) for r, _ in layout)
        assert all(not a.intersects(b) for (a, _), (b, _) in combinations(layout, 2))
        if width > 1000:
            assert len({rect.y() for rect, _ in layout}) >= 2
            assert min(rect.width() for rect, _ in layout) >= 70


def test_research_prefers_local_art_without_overriding_custom_art(app):
    pack = Pack("")
    name = "Mag-Field Accelerator"
    original = pack.images[name]
    installed = {name: pack.images["Marine"]}
    assert BrowseArt(pack, "Terran", installed).pack.images[name] is installed[name]
    assert pack.images[name] is original
    pack.custom.add(name)
    assert BrowseArt(pack, "Terran", installed).pack.images[name] is original


def test_large_research_icon_is_bounded_and_hash_verified(tmp_path, app, monkeypatch):
    def encoded(edge):
        dds = bytearray(128)
        struct.pack_into("<II", dds, 12, edge, edge)
        chunk = b"Z" + zlib.compress(dds + bytes((19, 47, 123, 255)) * edge**2)
        header = struct.pack(">4sIII20x", b"BLTE", 36, 1, len(chunk))
        return (header + chunk).ljust(140_259, b"\0")

    assert installed_icons.decode(encoded(76)).width() == 76
    assert installed_icons.decode(encoded(255)).isNull()
    content = encoded(256)
    prefix = b"x" * 9
    address = bytes(5)
    index = tmp_path / "synthetic.idx"
    index.touch()
    archive = tmp_path / "data.000"
    archive.write_bytes(bytes(30) + content)
    pin = f"{prefix.hex()} {sha256(content).hexdigest()}"
    record = (prefix, address, len(content) + 30)
    monkeypatch.setattr(installed_icons, "records", lambda path: [record])

    def read(name):
        monkeypatch.setattr(installed_icons, "PINS", {name: pin})
        return installed_icons.read_icons(tmp_path, lambda: False)

    assert not read("Probe")
    name = "Tectonic Destabilizers"
    image = read(name)[name]
    assert image.width() == image.height() == 256
    assert image.pixelColor(255, 255).name() == "#7b2f13"
    archive.write_bytes(bytes(30) + content[:-1] + b"\1")
    assert not read(name)


def test_opening_groups_exclude_army_and_reconnects_at_every_width():
    steps = [
        Step(name="Overlord", action="Overlord", frame=50, ready=450),
        Step(name="Spawning Pool", action="Build", frame=84, ready=1050),
        Step(name="Queen", action="Unit", frame=1150),
        Step(name="Zergling", action="Unit", frame=1150, count=2),
        Step(name="Baneling", action="Unit", frame=1200),
        Step(name="Marine", action="Unit", frame=1201),
        Step(name="Siege Tank", action="Unit", frame=1210),
        Step(name="Medivac", action="Unit", frame=1211),
        Step(name="Warp Prism", action="Unit", frame=1214),
        Step(name="Pylon", action="Build", frame=1230, ready=1630),
        Step(name="Barracks", action="Build", frame=1300, ready=2300),
        Step(name="Barracks", action="Build", frame=1350, ready=2350, count=2),
        Step(name="Barracks", action="Relocate", frame=2400, ready=2600),
        Step(name="Barracks Reactor", action="Attach", frame=2601),
        Step(name="Stimpack", action="Upgrade", frame=2650),
        Step(name="Barracks", action="Build", frame=2700, ready=3700),
    ]
    visible = groups(steps)
    assert [g.name for g in visible] == [
        "Overlord",
        "Spawning Pool",
        "Queen",
        "Pylon",
        "Barracks",
        "Stimpack",
        "Barracks",
    ]
    assert [g.count for g in visible if g.name == "Barracks"] == [3, 1]
    assert visible[4].tooltip().count("Ready") == 2
    assert "Egg started" in visible[0].tooltip()
    assert "Completed" in visible[2].tooltip()
    for width in (360, 515, 970):
        hits = list(placed(visible, width, 159, lambda f, w=width: round(f * w / 10080)))
        assert Counter(g for _, g in hits) == Counter(visible)
        assert all(not a.intersects(b) for (a, _), (b, _) in combinations(hits, 2))
        assert all(
            0 <= r.left() <= r.right() < width and 0 <= r.top() <= r.bottom() < 159 for r, _ in hits
        )


def test_dense_protoss_finish_keeps_every_icon_near_its_time_without_touching():
    kinds = (
        "Pylon",
        "Gateway",
        "Assimilator",
        "Nexus",
        "Cybernetics Core",
        "Stargate",
        "Warp Gate",
        "Shield Battery",
        "Twilight Council",
        "Forge",
        "Templar Archives",
        "Photon Cannon",
        "Robotics Facility",
        "Dark Shrine",
        "Fleet Beacon",
        "Robotics Bay",
    )
    starts = [
        Step(frame=7580 + i * 164, name=name, action="Build", ready=8200 + i * 164)
        for i, name in enumerate(kinds)
    ]
    for width in (465, 530, 974):

        def x_at(frame, width=width):
            return 25 + round((width - 50) * frame / 10080)

        lanes, batches, hits = axis_layout(starts, width, 96, 10080, x_at)
        assert lanes in (3, 4)
        assert len(batches) == len(hits) == len(starts)
        assert all(abs(r.center().x() - x_at(g.center)) < r.width() for r, g in hits)
        assert all(not a.intersects(b) for (a, _), (b, _) in combinations(hits, 2))


def test_no_backdating_or_supply_guess_for_an_unreviewed_side():
    recording = opening(
        Step(frame=674, action="Overlord", name="Overlord", supply=14, sample=670),
        Step(frame=2963, action="Unit", name="Queen"),
    )
    assert opening_steps(recording) == recording.steps
    other_pid = recording.card.model_copy(update={"origin": GAME5_HASH})
    assert opening_steps(Recording(card=other_pid, steps=recording.steps)) == recording.steps
    incomplete = other_pid.model_copy(update={"pid": 2})
    assert opening_steps(Recording(card=incomplete, steps=recording.steps)) == recording.steps


def test_preview_preserves_cursor_and_evidence_on_late_load_and_resizes(app, view):
    record = opening(
        Step(name="Spawning Pool", action="Build", frame=400, ready=1400, supply=15, sample=392),
        Step(name="Overlord", action="Overlord", frame=500, ready=900),
        Step(name="Queen", action="Unit", frame=2000),
        Step(name="Zergling", action="Unit", frame=2200, count=12),
    )
    art = BrowseArt(Pack(""), "Zerg")
    view.load(record, art)
    app.processEvents()
    assert view.track.value() == FOCUS
    assert view.production_tab.isChecked() and view.history.isVisible()
    assert view.stock_label.text() == "Produced"
    pool = next(r for r, g in view.track.hits if g.name == "Spawning Pool")
    QTest.mouseClick(view.track, Qt.MouseButton.LeftButton, pos=pool.center())
    assert view.track.value() == 400
    view.track.setValue(899)
    assert view.roster.units == ()
    view.track.setValue(900)
    assert view.roster.units == (("Overlord", 1, 0),)
    view.order_tab.click()
    view.units.click()
    assert view.order.rowCount() == 4 and view.order.item(0, 1).text() == "≈15"
    view.order.setCurrentCell(3, 0)
    assert view.track.value() == 2200
    view.track.setValue(2245)
    track = PlayerTimeline(
        record.card.origin,
        4,
        record.card.end,
        (
            Snapshot(0, (Count("Drone", 12, 0),), ()),
            Snapshot(2245, (Count("Drone", 12, 0), Count("Zergling", 10, 2)), ()),
        ),
        (2244, 2245),
        (),
        (0,) * 12,
    )
    view.load(record, art, replace(track, pid=3))
    assert view.timeline is None and not view.track.losses
    view.load(record, art, track)
    assert view.order_tab.isChecked() and view.track.value() == 2245
    assert view.roster.units[-1] == ("Zergling", 10, 2) and view.track.losses == (2244, 2245)
    assert view.stock_label.text() == "Units alive"
    view.totals.click()
    app.processEvents()
    assert view.production.isVisible()
    assert view.production.item(2, 1).text() == "12"
    view.production_tab.click()
    view.setStyleSheet(desktop_style(120))
    view.resize(515, 464)
    app.processEvents()
    assert view.width() == 515 and view.history.isVisible()
    assert all(group.name != "Zergling" for _, group in view.track.hits)
    view.target.click()
    assert view.track.value() == FOCUS
    QTest.mouseClick(view.track, Qt.MouseButton.LeftButton, pos=QPoint(view.track.x_at(0), 11))
    assert not view.track.value() and not view.production.rowCount()
    QTest.keyClick(view.track, Qt.Key.Key_Right)
    assert view.track.value() == view.track.singleStep()
    view.load(opening(matchup="PvP", end=0), BrowseArt(Pack(""), "Protoss"))
    assert not view.timeline and not view.track.losses and not view.history.rows
    assert not view.target.isEnabled() and not view.track.isEnabled()


def test_last_marker_seeks_exact_frame_but_scrub_bar_still_reaches_end(app, view):
    final = Step(frame=10079, name="Pylon", action="Build", ready=10480)
    record = opening(final, matchup="PvP")
    view.resize(485, 464)
    view.load(record, BrowseArt(Pack(""), "Protoss"))
    app.processEvents()
    track = view.track
    rect, group = track.hits[0]
    x = track.x_at(record.card.end)
    assert group.steps == (final,) and track.x_at(final.frame) == x
    QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=QPoint(x, rect.center().y()))
    assert track.value() == final.frame
    QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=QPoint(x, track.height() - 8))
    assert track.value() == record.card.end


def test_complete_producers_have_distinct_rows_and_unknown_assignments_stay_grouped():
    record = opening(Step(frame=1200, name="Marine", action="Unit", count=2), matchup="TvT")
    producers = (
        Producer(kind="Barracks", start=1, ready=900, births=[(1200, "Marine")]),
        Producer(kind="Barracks", start=2, ready=901, births=[(1200, "Marine")]),
    )
    track = PlayerTimeline(
        record.card.origin, 4, 10080, (Snapshot(0, (), ()),), (), (), (), producers
    )
    rows, _, _, proof = production_rows(record, track)
    assert proof and [r.title for r in rows] == ["Barracks #1", "Barracks #2"]
    assert [r.events for r in rows] == [[(1200, "Marine")], [(1200, "Marine")]]
    producers[0].complete_history = False
    rows, _, _, proof = production_rows(record, track)
    assert not proof and rows[0].kind == "Marine" and len(rows[0].events) == 2


def test_all_replay_units_and_facilities_have_art_or_installed_pins(app):
    assert not set(UNIT_ORDER + FACILITY_ORDER).difference(PINS, Pack("").images)
    assert len({prefix[:18] for prefix in PINS.values()}) == len(PINS)


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional user-owned Game 5 fixture")
def test_game5_command_pairs_and_both_opening_views(app, view):
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    assert sha256(raw).hexdigest() == GAME5_HASH
    game = decode_replay(raw)
    byun, dark = extract(game, GAME5_HASH)
    first, second = build_timelines(
        game.tracker_events, origin=GAME5_HASH, players=(1, 2), end=game.frames
    )
    # Validate fixture-only pairs against commands (including repeats) and actual
    # births. No other version or player inherits these command numbers.
    commands = defaultdict(list)
    previous = None
    for e in game.game_events:
        if e.pid != 2 or e.frame > dark.card.end:
            continue
        if e.name.endswith("CommandEvent"):
            previous = e.ability_id
        elif e.name != "CommandManagerStateEvent":
            continue
        commands[previous].append(e.frame)
    eggs = {
        e.frame
        for e in game.tracker_events
        if e.name == "UnitTypeChangeEvent" and e.unit_type_name == "Egg"
    }
    assert set(commands[6146]) <= eggs
    for name, ability in (("Overlord", 6146), ("Queen", 7744)):
        births = [
            e.frame
            for e in game.tracker_events
            if e.name == "UnitBornEvent"
            and e.control_pid == 2
            and e.unit_type_name == name
            and 0 < e.frame <= 10264
        ]
        assert tuple(zip(commands[ability], births, strict=True)) == GAME5_ORDERS[name]

    pack = Pack("")
    view.load(byun, BrowseArt(pack, "Terran"), first)
    app.processEvents()
    assert view.track.value() == 8383
    assert view.goal.counts == (("Marine", 28), ("Medivac", 2))
    drop = byun.card.engagement.opener
    assert drop.role == "Drop" and drop.order.frame == 6525
    assert drop.order.counts == (("Marine", 16), ("Medivac", 2))
    assert drop.order.ready == 6127
    view.track.setValue(drop.order.ready)
    assert view.track.value() == 6127 and view.history.counts == [18, 4, 13, 4, 0, 2]
    assert len(view.track.hits) == 33
    assert all(rect.width() >= 48 for rect, _ in view.track.hits)
    stim = next(rect for rect, group in view.track.hits if group.name == "Stimpack")
    QTest.mouseMove(view.track, stim.center())
    assert "Ordered 2:57.86" in view.track.toolTip()
    assert "Upgrade ready 4:59.29" in view.track.toolTip()
    QTest.mouseClick(view.track, Qt.MouseButton.LeftButton, pos=stim.center())
    assert view.track.value() == 6704
    view.track.setValue(drop.order.ready)
    view.expand.click()
    app.processEvents()
    assert view.history.expanded
    hit = next(rect for rect, tip, target in view.history.hits if "SCV" in tip and target == 284)
    QTest.mouseClick(view.history.viewport(), Qt.MouseButton.LeftButton, pos=hit.center())
    assert view.track.value() == 284
    view.track.setValue(10080)
    assert sum(view.history.counts) == sum(byun.production(10080).values()) + len(
        [t for t in first.workers if 0 < t <= 10080]
    )
    assert [r.kind for r in view.history.rows if not r.producer] == ["SCV", "Marine"]

    view.load(dark, BrowseArt(pack, "Zerg"), second)
    app.processEvents()
    groups = {
        e.frame: selected_at(units, 2, e.frame)
        for e, units in selected_commands(game, 2, 6726)
        if e.frame in (6725, 6726) and units
    }
    assert groups[6725]["QUEEN"] == 5
    assert groups[6726]["ZERGLING"] == 18 and groups[6726]["EGG"] == 4
    assert view.track.value() == 8615
    assert view.goal.counts == (("Zergling", 42), ("Baneling", 2))
    # Inspect the earlier practice moment independently of the observed defense.
    view.track.setValue(6657)
    app.processEvents()
    assert view.track.value() == 6657 and view.history.counts == [39, 5, 18, 7, 0]
    assert next(u.count for u in second.at(6656).units if u.kind == "Zergling") == 16
    assert not view.history.expanded and not view.expand.isVisible()
    assert "8 used for buildings" in next(
        hit[1] for hit in view.history.hits if "starting" in hit[1]
    )
    assert view.roster.units == (
        ("Drone", 43, 0),
        ("Zergling", 18, 0),
        ("Queen", 5, 0),
        ("Overlord", 8, 0),
    )
    assert sum(g.count for g in view.track.groups if g.name == "Queen") == 11
    assert sum(g.count for g in view.track.groups if g.name == "Overlord") == 12
    rect = next(r for r, g in view.track.hits if g.name == "Overlord" and g.count == 5)
    QTest.mouseMove(view.track, rect.center())
    app.processEvents()
    assert view.track.toolTip().count("Ordered") == 5
    assert "5:25.45" in view.track.toolTip() and "5:55.80" in view.track.toolTip()
    view.track.setValue(9184)
    assert ("Zergling", 38, 17) in view.roster.units
    view.setStyleSheet(desktop_style(120))
    view.resize(485, 464)
    app.processEvents()
    assert view.width() == 485 and not view.roster.horizontalScrollBar().maximum()
    assert view.cursor.text() == "6:50.00"
    assert all(rect.width() >= 30 for rect, _ in view.track.hits)
    view.track.setValue(6726)
    assert ("Zergling", 18, 0) in view.roster.units
