"""Replay map worker orders, without rendering or changing the economy timeline."""

from collections import namedtuple
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from companion.browsing.battlefield import ReplayCamera
from companion.replay_field import Battlefield, Mark
from companion.replay_motion import Motion

Unit = namedtuple("Unit", "id")


def select(frame, *tags):
    return SimpleNamespace(
        name="SelectionEvent",
        frame=frame,
        control_group=10,
        mask_type="ZeroIndices",
        mask_data=[],
        objects=[Unit(tag) for tag in tags],
    )


def order(frame, ability, target="", xy=(18, 12), *, queued=False, update=False):
    name = "TargetUnit" if target else "TargetPoint" if xy else "Basic"
    return SimpleNamespace(
        name=("Update" if update else "") + name + "CommandEvent",
        frame=frame,
        ability_name=ability,
        flag={"queued": queued, "smart_click": ability == "RightClick" and not update},
        location=xy,
        target=SimpleNamespace(name=target),
    )


def playback(field, *events, unit_types=None):
    player = SimpleNamespace(pid=1)
    for event in events:
        event.player = player
    game = SimpleNamespace(
        entities=[player],
        game_events=events,
        tracker_events=[],
        frames=2000,
        datapack=SimpleNamespace(units=unit_types or {}),
    )
    return Motion(field, game)


def visible(motion, frame):
    return {m.tag for m in motion.on_map(frame)}


def test_tracker_only_replay_keeps_troops_without_showing_unassigned_workers(app):
    scv = Mark(0, 1, "SCV", 4, 8, "army", tag=1, until=90)
    seen = Mark(90, 1, "SCV", 8, 8, "army", tag=1)
    marine = Mark(0, 1, "Marine", 6, 8, "army", tag=2, until=600)
    camera = ReplayCamera()
    camera.field = Battlefield((), (seen,), (), (scv, marine))
    for frame in (0, 90, 599, 10):
        camera.seek(frame)
        assert camera.mobile == (marine,)
    camera.seek(600)
    assert not camera.mobile


@pytest.mark.parametrize(
    ("kind", "activity", "resource"),
    [
        ("Probe", "Move", "LabMineralField750"),
        ("Drone", "Attack", "ExtractorRich"),
        ("SCV", "Patrol", "Refinery"),
        ("Probe", "RightClick", "Assimilator"),
        ("MULE", "MULERepair", "RichMineralField"),
    ],
)
def test_worker_orders_only_filter_map_sprites(kind, activity, resource):
    worker = Mark(0, 1, kind, 12, 12, "army", tag=1, until=600)
    marine = Mark(0, 1, "Marine", 10, 10, "army", tag=2)
    seen = Mark(600, 1, kind, 22, 16, "army", tag=1, until=900)
    field = Battlefield((), (seen,), (), (worker, marine))
    motion = playback(
        field,
        select(1, 1),
        order(5, "Gather", "MineralField"),
        order(10, activity),
        order(620, "RightClick", resource),
        order(650, "Attack", "Marine"),
        order(670, "ReturnCargo", xy=None),
        order(700, "RightClick"),
    )
    for frame in (0, 5, 9, 620, 649, 670, 699, 900):
        assert visible(motion, frame) == {2}
    for frame in (10, 599, 600, 619, 650, 700, 899, 10):
        assert visible(motion, frame) == {1, 2}
    assert seen in motion.on_map(600)
    assert {m.tag for m in motion.at(620)} == {1, 2}
    assert field.at(620).sightings == (seen,)


def test_target_updates_and_rally_do_not_reveal_miners():
    worker = Mark(0, 1, "SCV", 12, 12, "army", tag=1)
    field = Battlefield((), (), (), (worker,))
    motion = playback(
        field,
        select(0, 1),
        order(1, "RightClick", "MineralField"),
        order(2, "RightClick", "MineralField", update=True),
        order(5, "BuildBarracks"),
        order(10, "RightClick", "Probe"),
        order(12, "Attack", "Refinery", update=True),
        order(20, "HoldPosition", xy=None),
        order(30, "Gather", "MineralField"),
        select(35, 40),
        order(36, "SetWorkerRally", "MineralField"),
    )
    assert all(not visible(motion, t) for t in (0, 1, 2, 5, 12, 30, 36))
    assert visible(motion, 10) == visible(motion, 20) == {1}


def test_repair_pull_survives_queued_mining_and_seeks_both_ways():
    workers = tuple(Mark(0, 1, "SCV", 14, 14, "army", tag=i) for i in range(20))
    field = Battlefield((), (), (), workers)
    motion = playback(
        field,
        select(0, *range(20)),
        order(400, "SCVRepair", "PlanetaryFortress", (100, 40)),
        order(425, "RightClick", "MineralField", (33, 82), queued=True),
        select(429, 1),
        order(430, "RightClick", "MineralField", (98, 36)),
    )
    assert not motion.on_map(399)
    repairing = motion.on_map(426)
    assert len(repairing) == 20
    assert all(m.estimated and m.repair_order and (m.x, m.y) == (100, 40) for m in repairing)
    assert visible(motion, 430) == set(range(20)) - {1}
    assert not motion.on_map(1600)
    assert motion.on_map(426) == repairing


def test_new_move_cancels_pending_return_and_new_sighting_overrides_estimate():
    first = Mark(0, 1, "SCV", 10, 10, "army", tag=1, until=190)
    sighting = Mark(190, 1, "SCV", 40, 12, "army", tag=1)
    field = Battlefield((), (sighting,), (), (first,))
    motion = playback(
        field,
        select(0, 1),
        order(5, "Move", xy=(60, 10)),
        order(10, "Gather", "MineralField", queued=True),
        order(80, "SCVRepair", "PlanetaryFortress", (39, 10)),
        order(650, "Gather", "MineralField"),
    )
    assert visible(motion, 20) == {1}
    assert motion.on_map(190) == (sighting,)
    assert visible(motion, 649) == {1}
    assert not motion.on_map(650)


def test_fogged_target_and_queued_retarget_use_the_recorded_type():
    worker = Mark(0, 1, "Probe", 12, 12, "army", tag=1)
    field = Battlefield((), (), (), (worker,))
    # The replay can reuse tag zero and mislabel an update as an unrelated ability.
    mining = order(31, "SetRallyPoint", "WarpGate", xy=(38, 42), update=True)
    mining.target_unit_type = 545
    mining.target_unit_id = 0
    motion = playback(
        field,
        select(0, 1),
        order(1, "Stop", xy=None),
        order(5, "RightClick", xy=(40, 12)),
        order(30, "RightClick", xy=(39, 42), queued=True),
        mining,
        unit_types={545: SimpleNamespace(name="MineralField")},
    )
    assert not motion.on_map(1)
    assert visible(motion, 31) == {1}
    assert not motion.on_map(200)
    assert not motion.on_map(1900)
    assert visible(motion, 15) == {1}


def test_smart_click_on_enemy_gas_building_is_not_a_gather_order():
    worker = Mark(0, 1, "Probe", 12, 12, "army", tag=1)
    field = Battlefield((), (), (), (worker,))
    attack = order(10, "RightClick", "Refinery")
    attack.control_player_id = 2
    gather = order(30, "RightClick", "Assimilator")
    gather.control_player_id = 1
    motion = playback(field, select(0, 1), attack, gather)
    assert visible(motion, 20) == {1}
    assert not motion.on_map(30)


def test_repair_badge_counts_only_unlocated_workers_and_clears_on_target_death(app, monkeypatch):
    base = Mark(0, 1, "Planetary Fortress", 24, 24, "base", tag=50, until=700)
    workers = tuple(Mark(0, 1, "SCV", 8, 8, "army", tag=i) for i in range(3))
    workers[0].until = 520
    workers[1].until = 550
    seen = Mark(520, 1, "SCV", 24, 27, "army", tag=0)
    field = Battlefield((base,), (seen,), (), workers)
    repair = order(500, "SCVRepair", "PlanetaryFortress", xy=(24.5, 24.5))
    repair.target_unit_id = base.tag
    repair.target.died_at = base.until
    camera = ReplayCamera()
    camera.field = field
    camera.motion = playback(field, select(0, 0, 1, 2), repair, order(800, "Move"))
    camera.bounds = (0, 0, 48, 48)
    camera.tile = QImage(16, 16, QImage.Format.Format_RGB32)
    camera.tile.fill(Qt.GlobalColor.black)
    camera.slots = {1: 0}
    camera.colors = ("#70bdff",)
    camera.sides = (SimpleNamespace(player="A", race="Terran", pid=1),)
    camera.art = {"Terran": object()}
    monkeypatch.setattr(camera, "icon_tile", lambda *_: camera.tile)
    camera.resize(640, 480)
    camera.seek(499)
    assert not camera.mobile
    camera.seek(500)
    first = camera.grab().toImage()
    ((badge, tip),) = camera.labels
    assert "3 × SCV" in tip and "Repair order" in tip
    assert not badge.contains(camera.hits[0][0].toPoint())
    camera.seek(520)
    camera.grab()
    assert seen in camera.mobile and "2 × SCV" in camera.labels[0][1]
    camera.seek(550)
    camera.grab()
    assert not camera.labels and len(camera.mobile) == 2
    camera.seek(700)
    assert not camera.mobile
    camera.seek(800)
    assert len(camera.mobile) == 2
    camera.seek(500)
    assert camera.grab().toImage() == first
