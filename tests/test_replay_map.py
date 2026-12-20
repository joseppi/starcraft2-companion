"""Spatial evidence, playback and resizing in the real selected-match viewer."""

import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from test_browsing import event, game
from test_browsing_ui import opened
from test_ticket_browser import selected, until

from companion.browsing import extract, match_data, replay_landings, replay_map
from companion.browsing.battlefield import ReplayCamera
from companion.browsing.replay_panels import ReplaySplit
from companion.opponents.compiler import LandingOrder
from companion.opponents.tracker import FPS
from companion.planning.reference import GAME5_HASH
from companion.replay_battles import QUIET, Battle, Loss
from companion.replay_field import Battlefield, FieldRecorder, Mark, Relocation, Scene
from companion.replay_timeline import LOSS_WINDOW, build_timelines


def positions(frame, *samples):
    return event("UnitPositionsEvent", frame, positions=list(samples))


def test_recorded_sites_lift_recycle_and_expiry_are_reversible(monkeypatch):
    # A tag changes its high-level identity when its raw index is reused.
    old, new, factory = (7 << 18) + 1, (7 << 18) + 2, 9 << 18
    events = [
        event("UnitInitEvent", 1, factory, 2, "Factory", location=(3, 5)),
        event("UnitDoneEvent", 10, factory),
        event("UnitBornEvent", 14, old, 2, "Marine", location=(4, 6)),
        positions(16, (7, (8, 8)), (70, (1, 1)), (7, None), (7, (1, float("nan")))),
        event("UnitTypeChangeEvent", 17, factory, 2, "FactoryFlying"),
        positions(18, (9, (50, 50))),
        event("UnitDiedEvent", 19, old, killer_pid=5, location=(8, 9)),
        positions(20, (7, (100, 100))),
        event("UnitBornEvent", 21, new, 2, "Roach", upkeep_pid=5),
        positions(22, (7, (2, 3))),
        event("UnitTypeChangeEvent", 24, factory, 2, "Factory"),
        event("UnitTypeChangeEvent", 26, new, 5, "Ravager"),
        positions(28, (9, (20, 20)), (7, (8, 8))),
        positions(29, (7, (12, 12))),
        event("UnitDiedEvent", 400, new, killer_pid=5, location=(12, 12)),
    ]
    recorder = FieldRecorder()
    first, second = build_timelines(
        events, origin="a" * 64, players=(2, 5), end=800, recorder=recorder
    )
    field = recorder.finish()
    assert not field.at(1).structures[0].ready
    assert field.at(10).structures[0].ready
    assert not field.at(14).sightings
    assert [m.name for m in field.at(14).births] == ["Marine"]
    assert not field.at(16).births
    assert not field.at(18).structures and not field.at(24).structures
    assert not field.at(20).sightings and not field.at(26).sightings
    assert field.at(28).structures[0].x == 20
    assert [(m.owner, m.name, m.x) for m in field.at(29).sightings] == [(5, "Ravager", 12)]
    assert field.at(399).sightings == field.at(29).sightings
    assert not field.at(400).sightings
    (fight,) = field.battles(800)
    assert fight.at(18) is None and fight.at(19).closed is None
    assert fight.at(19 + QUIET).closed is None
    assert fight.closed == 29 + QUIET and fight.at(fight.closed) == fight
    assert [(m.frame, m.owner) for m in field.losses] == [(19, 2)]
    assert first.losses == (19,) and not second.losses
    assert field.at(16).sightings[0].name == "Marine"
    assert [(r.lifted, r.frame, r.until) for r in field.relocations] == [(17, 24, 28)]
    order = LandingOrder(20, "LANDFACTORY", (90.5, 85.5), frozenset({factory}))
    monkeypatch.setattr(replay_landings, "player_commands", lambda *_: {"LANDFACTORY": [order]})
    replay = SimpleNamespace(players=[SimpleNamespace(pid=2)], frames=800)
    restored = replay_landings.restore(field, replay)
    assert restored.bounds[2:] == (102.5, 97.5)
    assert not restored.at(23).structures
    assert restored.at(24).structures[0].x == 90.5
    assert [m.x for m in restored.at(28).structures] == [20]


def test_map_retains_non_producers_and_units_without_changing_production():
    events = [
        event("UnitBornEvent", 0, 1, 2, "SupplyDepot", location=(2, 4)),
        event("UnitBornEvent", 0, 2, 2, "BarracksTechLab", location=(8, 10)),
        event("UnitBornEvent", 0, 3, 5, "Pylon", location=(18, 30)),
        event("UnitBornEvent", 0, 4, 5, "PhotonCannon", location=(18, 34)),
        event("UnitBornEvent", 0, 5, 2, "RichRefinery", location=(13, 9)),
        event("UnitBornEvent", 0, 6, 2, "MULE", location=(17, 7)),
        event("UnitBornEvent", 0, 7, 5, "Probe", location=(30, 15)),
        event("UnitInitEvent", 2, 8, 5, "Stalker", location=(35, 18)),
        event("UnitInitEvent", 3, 9, 5, "ShieldBattery", location=(15, 25)),
        event("UnitTypeChangeEvent", 4, 1, 2, "SupplyDepotLowered"),
        event("UnitTypeChangeEvent", 5, 2, 2, "TechLab"),
        event("UnitDiedEvent", 6, 9),
        event("UnitDoneEvent", 8, 8),
        event("UnitDiedEvent", 10, 7),
    ]
    recorder = FieldRecorder()
    options = {"origin": "d" * 64, "players": (2, 5), "end": 800}
    tracks = build_timelines(events, recorder=recorder, **options)
    assert tracks == build_timelines(events, **options)
    field = recorder.finish()
    assert [m.name for m in field.at(0).births] == ["MULE", "Probe"]
    assert not field.at(3).structures[-1].ready
    assert {m.name for m in field.at(10).births} == {"MULE", "Stalker"}
    assert field.at(800).births == field.at(10).births
    sites = {m.name: (m.x, m.y) for m in field.at(800).structures}
    assert sites == {
        "Supply Depot": (2, 4),
        "Tech Lab": (8, 10),
        "Refinery": (13.5, 9.5),
        "Pylon": (18, 30),
        "Photon Cannon": (18, 34),
    }


def test_shared_landing_order_requires_evidence_for_each_building():
    left, right = (Relocation(tag, 2, "Orbital Command", "base", 10, 80) for tag in (1, 2))
    field = SimpleNamespace(relocations=[left, right], structures=[])
    action = "LANDORBITALCOMMAND"
    commands = {action: [LandingOrder(20, action, (50, 55), frozenset({1, 2}))]}
    assert replay_landings.placement(left, field, commands) is None
    assert replay_landings.placement(right, field, commands) is None
    commands[action].append(LandingOrder(40, action, (20, 17), frozenset({1})))
    assert replay_landings.placement(left, field, commands) == (20, 17)
    assert replay_landings.placement(right, field, commands) == (50, 55)


@pytest.fixture
def replay_camera(app):
    camera = ReplayCamera()
    camera.tile = QImage(16, 16, QImage.Format.Format_RGB32)
    camera.tile.fill(Qt.GlobalColor.black)
    camera.slots = {2: 0}
    camera.colors = ("#70bdff",)
    camera.sides = (SimpleNamespace(player="A", race="Terran", pid=2),)
    camera.art = {"Terran": object()}
    return camera


def test_idle_troops_stay_at_full_opacity_until_death(replay_camera, monkeypatch):
    camera = replay_camera
    survivor = Mark(0, 2, "Marine", 10, 10, "army", tag=1)
    unit = Mark(0, 2, "Marine", 10, 10, "army", tag=2, until=3 * LOSS_WINDOW)
    camera.field = Battlefield((), (), (), (survivor, unit))
    camera.bounds = camera.field.bounds
    monkeypatch.setattr(camera, "icon_tile", lambda *_: camera.tile)
    camera.seek(0)
    initial = camera.grab().toImage()
    for frame in (LOSS_WINDOW - 1, 2 * LOSS_WINDOW, unit.until - 1):
        camera.seek(frame)
        assert camera.mobile == (survivor, unit)
        assert camera.grab().toImage() == initial
    camera.seek(unit.until)
    assert camera.mobile == (survivor,)
    assert camera.grab().toImage() != initial
    camera.seek(0)
    assert camera.grab().toImage() == initial


def test_fitted_camera_uses_available_physical_pixels_and_keeps_each_icon(
    replay_camera, monkeypatch
):
    camera = replay_camera
    camera.bounds = (0, 0, 148, 148)
    camera.frame = 0
    camera.scene = Scene(
        (
            Mark(0, 2, "Factory", 40, 50, "structure"),
            Mark(0, 2, "Factory Tech Lab", 42.5, 49.5, "structure"),
        ),
        (),
        (),
    )
    # Workers stay individually drawn even when nearby army units share a count.
    camera.mobile = (Mark(0, 2, "SCV", 80, 80, "army"), Mark(0, 2, "SCV", 80, 80, "army"))
    drawn = []

    def tile(art, name, size):
        drawn.append((name, size))
        return camera.tile

    monkeypatch.setattr(camera, "icon_tile", tile)
    monkeypatch.setattr(camera, "devicePixelRatioF", lambda: 1.0)
    camera.resize(400, 400)
    camera.grab()
    assert [name for name, _ in drawn] == ["Factory", "Factory Tech Lab"]
    assert len(camera.hits) == 4
    drawn.clear()
    camera.resize(1259, 1259)
    monkeypatch.setattr(camera, "devicePixelRatioF", lambda: 1.5)
    camera.grab()
    assert camera.zoom == 1
    assert drawn == [("Factory", 34), ("Factory Tech Lab", 23), ("SCV", 14), ("SCV", 14)]
    first, second = [pt for pt, _, _ in camera.hits[-2:]]
    assert first != second
    assert (first.x() + second.x()) / 2 == pytest.approx(80 * 1259 / 148)
    # The first candidate for a loss label would cover the Factory and its add-on.
    camera.reports = [
        Battle(1, (Loss(0, 2, "Marine", 52, 55),)),
        Battle(2, (Loss(0, 2, "Marine", 63, 50),)),
    ]
    camera.grab()
    (label, _), (second_label, _) = camera.labels
    assert label.width() > 40 and "Marine" in camera.labels[0][1]
    assert not label.intersects(second_label)
    assert not label.contains(QPointF(63 * 1259 / 148, 98 * 1259 / 148).toPoint())
    assert all(not label.contains(pos.toPoint()) for pos, _, _ in camera.hits)


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional ByuN vs Dark game 5")
def test_reference_end_fight_and_result():
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    match = match_data.decode(raw, expected=GAME5_HASH)
    assert [r.card.player for r in match.pair if r.card.pid == match.winner] == ["Dark"]
    field = match.battlefield
    at = round((22 * 60 + 30) * FPS)
    assert not field.at(0).sightings
    assert len(field.at(0).structures) == 2
    assert Counter(m.name for m in field.at(0).births) == {"SCV": 12, "Drone": 12, "Overlord": 1}
    assert len(field.losses) == sum(len(t.losses) for t in match.timelines)
    scene = field.at(at)
    assert len(scene.sightings) == 66
    assert len(scene.births) == 108
    assert len({m.tag for m in (*scene.sightings, *scene.births)}) == 174
    groups = field.battles(match.end)
    assert Counter(m for g in groups for m in g.losses) == Counter(field.losses)
    # The same Ultralisk kills two SCVs 6.56 seconds apart, with a combat sample in between.
    (raid,) = (g for g in groups if any(m.frame == 26557 and m.name == "SCV" for m in g.losses))
    victims = [m for m in raid.losses if m.frame in (26557, 26704) and m.name == "SCV"]
    before, after = victims
    assert before.killer == "Ultralisk" and before.killer_tag == after.killer_tag
    assert any(m.frame == 26640 and m.tag == before.killer_tag for m in field.contacts)
    # At 21:30 the army splits across a wide area. The fight to the south is independent.
    center, south = (g.at(28916) for g in groups if g.start <= 28916 < g.closed)
    assert (center.counts(1).total(), center.counts(2).total()) == (10, 34)
    assert center.counts(2)["Drone"] == 1
    assert south.counts(1) == {"Marine": 4, "Widow Mine": 1}
    assert south.counts(2) == {"Ultralisk": 1}
    # At 22:30 the Overview's last ten seconds would miss 51 units in one long battle.
    (fight,) = (g.at(at) for g in groups if g.start <= at < g.closed)
    assert fight.closed is None and len(fight.losses) == 62
    assert fight.counts(1).total() == 22 and fight.counts(2).total() == 40
    for track, n in zip(match.timelines, (3, 8), strict=True):
        assert sum(u.lost for u in track.at(at).units) == n
        assert sum(m.owner == track.pid and m.frame > at - LOSS_WINDOW for m in fight.losses) == n
    # At 11:00, two simultaneous fights have just finished and a third is underway.
    then = round(660 * FPS)
    (raid,) = (g for g in groups if g.attacker == "Liberator" and g.start < then <= g.closed + FPS)
    assert raid.closed < then and raid.counts(2) == {"Drone": 8, "Zergling": 1}
    (battle,) = (g for g in groups if g.start < raid.start < g.last and g != raid)
    assert battle.closed < then
    assert (battle.counts(1).total(), battle.counts(2).total()) == (26, 42)
    assert any(g.start < then < g.closed for g in groups)
    assert field.at(match.end) != scene
    assert field.at(at) == scene
    assert (
        match_data.with_battlefield(match, SimpleNamespace(original=lambda _: b"changed")) is match
    )
    prepared = match_data.with_battlefield(match, SimpleNamespace(original=lambda _: raw))
    assert len({m.tag for m in prepared.battlefield.structures}) == 168
    sites = prepared.battlefield.at(at).structures
    assert len(sites) == 111
    assert Counter(m.name for m in sites) >= Counter(
        {
            "Factory": 1,
            "Starport": 2,
            "Supply Depot": 17,
            "Creep Tumor": 31,
            "Barracks Reactor": 4,
            "Spore Crawler": 6,
        }
    )
    assert not any(m.name == "Factory" for m in prepared.battlefield.at(5308).structures)
    assert any(m.name == "Factory" and (m.x, m.y) == (135.5, 38.5) for m in sites)


def test_map_priority_independent_edges_and_layout_persistence(app, tmp_path):
    camera = ReplayCamera()
    camera.bounds = (10, 8, 158, 156)
    splitter = ReplaySplit(tmp_path, camera)
    splitter.resize(1396, 856)
    splitter.show()
    app.processEvents()
    try:
        assert splitter.sizes() == [540, 846]
        splitter.resize(1796, 1156)
        assert splitter.sizes()[1] == 1106
        assert camera.viewport().height() == camera.viewport().width() == 1106
        camera.magnify(2)
        camera.pan(QPointF(64, 80))
        center = camera.center
        QTest.keyClick(splitter.handle(1), Qt.Key.Key_Right)
        assert splitter.preferred == tuple(splitter.sizes())
        assert camera.center == center
        saved = splitter.preferred
        camera.reset()
        splitter.resize(460, 412)
        assert splitter.sizes()[1] >= camera.minimumWidth()
        splitter.resize(1796, 1156)
        assert splitter.sizes()[0] == round((1796 - splitter.handleWidth()) * saved[0] / sum(saved))
        other = ReplaySplit(tmp_path, ReplayCamera())
        other.resize(1796, 1156)
        other.show()
        app.processEvents()
        assert other.sizes() == splitter.sizes()
        other.close()
        QTest.mouseDClick(splitter.handle(1), Qt.MouseButton.LeftButton)
        assert splitter.preferred is None
        for w, h in ((90, 180), (180, 90)):
            camera.bounds = (0, 0, w, h)
            splitter.fit()
            area = camera.viewport()
            assert area.width() / area.height() == pytest.approx(w / h)
            assert area.width() <= camera.width() and area.height() <= camera.height()
    finally:
        splitter.close()


@pytest.mark.parametrize(
    ("first_x", "second_x", "order"),
    [(20, 140, (0, 1)), (140, 20, (1, 0)), (80, 80, (0, 1)), (140, None, (0, 1))],
)
def test_spawn_order_uses_only_original_main_bases(first_x, second_x, order):
    pair = tuple(SimpleNamespace(card=SimpleNamespace(pid=pid)) for pid in (2, 5))
    sites = [Mark(0, 2, "Command Center", first_x, 10, "base", until=20)]
    if second_x is not None:
        sites.append(Mark(0, 5, "Nexus", second_x, 100, "base"))
    sites.append(Mark(0, 5, "Pylon", 1, 50, "structure"))
    sites.append(Mark(30, 2, "Command Center", 5, 50, "base"))
    sites.append(Mark(40, 5, "Nexus", 10, 50, "base"))
    match = SimpleNamespace(pair=pair, battlefield=Battlefield(tuple(sites), (), ()))
    assert replay_map.spawn_order(match) == order


@pytest.fixture
def local_replays(tmp_path, monkeypatch):
    replay = game(
        "Terran",
        "Terran",
        events=[
            event("UnitBornEvent", 100, 55 << 18, 2, "Marine"),
            positions(390, (55, (12, 8))),
            event("UnitDiedEvent", 405, 55 << 18, killer_pid=5, location=(13, 9)),
        ],
    )
    # The second slot spawns on the left. Both players are Terran, so the
    # map must keep the original player colors when it swaps their columns.
    for e in replay.tracker_events:
        if e.frame == 0:
            e.location = (140, 30) if e.control_pid == 2 else (20, 120)
            if e.unit_type_name == "COMMANDCENTER":
                e.unit_type_name = "CommandCenter"
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    paths = []
    for name in ("one", "two"):
        path = tmp_path / (name + ".SC2Replay")
        raw = name.encode()
        path.write_bytes(raw)
        paths.append((path, sha256(raw).hexdigest()))
    return paths


def test_map_playback_uses_comparison_clock_and_survives_archival(
    app, service, local_replays, monkeypatch
):
    (path, origin), _ = local_replays
    now = [0.0]
    monkeypatch.setattr(replay_map, "monotonic", lambda: now[0])
    with opened(app, service) as w:
        w.scan_replays = False
        w.import_build(str(path))
        page = selected(app, w, False, origin)
        d = page.details
        r = d.replay_map
        c = r.controls
        assert d.badge.text() == "Result unavailable"
        assert not r.isVisible() and not service.replays.cards()
        d.comparison.set_zoom(2)
        r.axis.setValue(400)
        d.map_button.click()
        until(app, lambda: r.camera.scene is not None)
        assert r.colors[0] != r.colors[1] and r.camera.tile is None
        left, right = r.split.rosters
        assert [p.side.player for p in (left, right)] == ["Beta", "Alpha"]
        assert (left.color, right.color) == r.camera.colors == c.track.colors[::-1]
        assert r.camera.slots == {5: 0, 2: 1}
        assert left.alive.accessibleName() == "Beta · Troops alive"
        assert (left.alive.count(), right.alive.count()) == (1, 2)
        assert [t.pid for t in d.comparison.match.timelines] == [2, 5]
        assert len(r.camera.scene.sightings) == 1 and c.track.value() == 400
        assert (
            c.geometry().bottom() == r.stage.rect().bottom()
            and r.camera.height() == r.stage.height()
        )
        c.play.click()
        now[0] = 1
        r.tick()
        assert r.axis.value() == 400 + int(8 * FPS)
        assert not r.camera.scene.sightings
        assert (left.alive.count(), right.alive.count()) == (1, 1)
        assert len(r.reports.active) == 1 and not r.reports.cards
        c.speed.setCurrentIndex(0)
        now[0] += 1
        r.tick()
        assert r.axis.value() == 400 + int(8 * FPS) + int(FPS)
        now[0] += 15
        r.tick()
        assert len(r.reports.completed) == 1 and not r.reports.cards
        assert r.reports.completed[0].counts(2) == {"Marine": 1}
        d.overview_button.click()
        assert not r.timer.isActive() and r.axis.minutes == 2
        assert all(side.frame == r.axis.value() for side in d.comparison.live)
        d.map_button.click()
        c.speed.setCurrentIndex(3)
        c.last.click()
        assert r.axis.value() == r.match.end - round(60 * FPS)
        now[0] += 7.5
        r.tick()
        assert r.axis.value() == r.match.end and not r.timer.isActive()
        c.play.click()
        assert r.axis.value() == 0 and r.timer.isActive()
        QTest.mouseClick(c.track, Qt.MouseButton.LeftButton, pos=c.track.rect().center())
        assert not r.timer.isActive() and r.camera.drag is None
        c.track.setValue(400)
        assert len(r.camera.scene.sightings) == 1 and r.axis.value() == 400
        assert (left.alive.count(), right.alive.count()) == (1, 2)
        c.more.click()
        assert r.camera.zoom > 1
        c.expand.click()
        until(app, lambda: r.full and r.full.isVisible())
        QTest.keyClick(r.full, Qt.Key.Key_Escape)
        until(app, lambda: not r.full and r.stage.parent() == r)
        assert r.camera.zoom > 1 and r.axis.value() == 400
        c.fit.click()
        assert r.camera.zoom == 1
        d.command.click()
        saved = selected(app, w, True, origin)
        assert saved.details.map_button.isChecked()
        assert saved.details.replay_map.axis.value() == 400
    path.unlink()
    with opened(app, service) as w:
        w.show_tickets(True, replays=True, key=origin)
        page = selected(app, w, True, origin)
        d = page.details
        assert d.data.match.battlefield is None
        d.map_button.click()
        until(app, lambda: d.replay_map.camera.field is not None)
        assert page.cache[origin].battlefield is not None
        assert [r.card.pid for r in page.cache[origin].pair] == [2, 5]
        assert [p.side.pid for p in d.replay_map.split.rosters] == [5, 2]
        d.replay_map.scrub(405)
        assert d.replay_map.reports.active[0].counts(2) == {"Marine": 1}
        assert not d.replay_map.reports.cards
        assert len(d.replay_map.camera.field.at(400).sightings) == 1


def test_switch_clears_previous_map_and_discards_late_task(
    app, service, local_replays, monkeypatch
):
    (first, origin), (second, other) = local_replays
    started, resume = Event(), Event()

    def prepare(folder, match, archive, store):
        if match.origin == origin:
            started.set()
            resume.wait(5)
            return match, None, ()
        raise ValueError("Missing original")

    monkeypatch.setattr(replay_map, "prepare", prepare)
    with opened(app, service) as w:
        w.scan_replays = False
        w.import_build(str(first))
        page = selected(app, w, False, origin)
        d = page.details
        r = d.replay_map
        d.map_button.click()
        until(app, started.is_set)
        r.controls.play.click()
        w.import_build(str(second))
        try:
            assert not r.timer.isActive() and r.camera.field is None
            selected(app, w, False, other)
            until(app, lambda: "battlefield" not in page.jobs.tasks)
        finally:
            resume.set()
        QTest.qWait(50)
        assert r.match.origin == other and r.camera.field is None
        assert "unavailable" in r.camera.empty_message
        d.overview_button.click()
        assert d.comparison.isVisible() and d.comparison.match.origin == other


def test_prepare_resolves_terrain_for_offline_watch_replay(tmp_path, monkeypatch):
    from companion import map_depot
    from companion.browsing import battlefield

    map_bytes = b"MPQ\x1a" + b"test-map"
    full_digest = sha256(map_bytes).hexdigest()
    bot_maps = tmp_path / "practice" / "bot-matches" / "maps"
    bot_maps.mkdir(parents=True)
    (bot_maps / f"{full_digest[:20]}.SC2Map").write_bytes(map_bytes)

    raw = b"fake-replay-bytes"
    origin = sha256(raw).hexdigest()
    match = SimpleNamespace(
        origin=origin,
        source=None,
        map_hash="",
        pair=(SimpleNamespace(card=SimpleNamespace(map_name="Ultralove")),),
    )
    fake_game = SimpleNamespace(
        raw_data={
            "replay.initData": {
                "game_description": {
                    "map_file_name": f"C:/tmp/{full_digest[:20]}.SC2Map",
                }
            }
        }
    )
    monkeypatch.setattr(battlefield, "decode_replay", lambda *a, **kw: fake_game)
    archive = SimpleNamespace(original=lambda key: raw if key == origin else None)

    resolved = battlefield._terrain_key(tmp_path, match, archive, None)
    assert resolved == full_digest
    assert (tmp_path / "map-previews" / "refs" / origin).read_text(encoding="ascii") == full_digest

    # Cached reference works even without the replay bytes or map_hash.
    match_no_archive = SimpleNamespace(
        origin=origin,
        source=None,
        map_hash="",
        pair=(SimpleNamespace(card=SimpleNamespace(map_name="Ultralove")),),
    )
    assert battlefield._terrain_key(tmp_path, match_no_archive, None, None) == full_digest

    # Ladder fallback works if neither map_hash, ref, nor archive is present.
    ladder_match = SimpleNamespace(
        origin="b" * 64,
        source=None,
        map_hash="",
        pair=(SimpleNamespace(card=SimpleNamespace(map_name="Washout LE")),),
    )
    assert (
        battlefield._terrain_key(tmp_path, ladder_match, None, None)
        == map_depot.LADDER["Washout LE"]
    )


def test_fullscreen_expands_rosters_with_supply_upgrades_and_losses_without_clobbering_widths(
    app, service, local_replays
):
    (path, origin), _ = local_replays
    with opened(app, service) as w:
        w.scan_replays = False
        w.import_build(str(path))
        page = selected(app, w, False, origin)
        d = page.details
        r = d.replay_map
        d.map_button.click()
        until(app, lambda: r.camera.scene is not None)
        assert r.split.header.isVisible()
        assert all(panel.lost_grid.isVisible() for panel in r.split.rosters)
        r.split.moveSplitter(560, 1)
        app.processEvents()
        saved = r.split.preferred
        r.fullscreen()
        app.processEvents()
        assert r.full is not None
        assert r.split.preferred == saved

        # Dragging outer & inner dividers in fullscreen sticks independently of normal widths.
        r.full.resize(1920, 1080)
        app.processEvents()
        r.split.moveSplitter(900, 1)
        r.split.inner.moveSplitter(260, 1)
        app.processEvents()
        assert r.split.full_preferred is not None
        assert r.split.full_inner_preferred is not None
        assert r.split.sizes()[0] == r.split.full_preferred[0]
        assert r.split.preferred == saved

        # 4K height scales header, rosters, and unit icon cells.
        r.split.reset_sizes()
        r.full.resize(3840, 2160)
        app.processEvents()
        assert r.split.full_preferred is None
        assert r.split.header.scale >= 1.9
        assert all(panel.scale >= 1.9 for panel in r.split.rosters)
        assert r.split.rosters[0].alive.gridSize().width() >= 120

        r.restore()
        app.processEvents()
        assert r.full is None
        assert r.split.preferred == saved
