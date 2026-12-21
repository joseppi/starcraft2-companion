"""Observed hall transitions and command ownership without the optional SC2 runtime."""

import asyncio
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock, call

import pytest
from test_zerg_squads import Tile

from tools.replay_bots import expansion_transfer
from tools.replay_bots.expansion_transfer import ExpansionTransfer


@pytest.fixture
def scene(monkeypatch):
    monkeypatch.setattr(expansion_transfer, "ability", lambda name: name)
    home = Tile((10.5, 10.5))
    natural = Tile((10.5, 30.5))
    site = Tile((40.5, 30.5))
    origin = Tile((21.5, 10.5))
    hall = Mock(
        tag=33,
        position=origin,
        type_id=Record(name="COMMANDCENTER"),
        is_flying=False,
        is_ready=True,
        is_idle=True,
        orders=[],
        return_value=True,
    )
    halls = [
        Record(tag=i, position=p, is_ready=True, is_flying=False)
        for i, p in enumerate((home, natural), 1)
    ]
    builds = [
        Record(op="build", kind="COMMANDCENTER", start=i, tag=i, done=5, actual=tag)
        for i, tag in enumerate((2, 33), 1)
    ]
    ai = Record(
        opening=Record(end_reason="complete", relocations={}, jobs=builds, next_macro=0),
        start_location=home,
        enemy_start_locations=[Tile((120.5, 110.5))],
        expansion_locations_list=[home, natural, site],
        unit_tag_dict={33: hall},
        townhalls=[*halls, hall],
        unit_tags_received_action=set(),
        mineral_field=[
            Record(tag=18, position=Tile((45, 31)), is_visible=True, mineral_contents=900)
        ],
        units=[],
        enemy_units=[],
        motion=Record(picked=set(), groups=Record(active=set()), pressure=None),
        workers=[],
        mediator=Record(
            get_own_expansions=[(natural, 20), (site, 40)],
            get_ground_grid="ground",
            get_air_grid="air",
            is_position_safe=Mock(return_value=True),
        ),
        is_visible=Mock(return_value=True),
        location_is_blocked=Mock(return_value=False),
        can_place_single=AsyncMock(return_value=True),
    )
    transfer = ExpansionTransfer(ai, Mock())

    def tick(*loops):
        for loop in loops:
            asyncio.run(transfer.update(loop))

    return Record(ai=ai, hall=hall, transfer=transfer, tick=tick, site=site, origin=origin)


def airborne(scene):
    scene.hall.type_id.name += "FLYING"
    scene.hall.is_flying = True
    scene.tick(32)
    scene.hall.move.assert_called_once_with(scene.site)


@pytest.mark.parametrize("kind", ["COMMANDCENTER", "ORBITALCOMMAND"])
def test_confirm_exact_grounded_tag_and_observe_worker_orders(scene, kind):
    s = scene
    s.hall.type_id.name = kind
    s.tick(0, 4, 12)
    s.hall.assert_called_once_with("LIFT_" + kind)
    airborne(s)
    s.hall.is_idle = False
    s.tick(110, 150)
    s.hall.move.assert_called_once()
    s.hall.position = s.site
    s.hall.is_idle = True
    s.tick(200, 212, 220)
    assert s.hall.call_args_list == [call("LIFT_" + kind), call("LAND_" + kind, s.site)]
    assert s.ai.can_place_single.await_count == 2
    s.hall.is_flying = False
    s.tick(300)
    assert s.transfer.phase == "landing"
    s.hall.type_id.name = kind
    s.tick(304)
    assert s.transfer.phase == "landed"
    worker = Record(
        type_id=Record(name="SCV"),
        tag=41,
        position=s.ai.mineral_field[0].position,
        is_carrying_minerals=False,
        is_gathering=True,
        order_target=18,
    )
    s.ai.workers.append(worker)
    s.tick(308, 312, 316, 320)
    worker.is_gathering = False
    worker.is_returning = worker.is_carrying_minerals = True
    worker.order_target = 2
    s.tick(324)
    assert not s.transfer.returns
    worker.order_target = 33
    s.tick(328)
    assert not s.transfer.returns
    worker.is_gathering = True
    worker.is_returning = worker.is_carrying_minerals = False
    worker.order_target = 18
    s.tick(332, 336, 340, 344)
    worker.is_gathering = False
    worker.is_returning = worker.is_carrying_minerals = True
    worker.order_target = 33
    s.tick(348, 352, 2000)
    assert s.transfer.phase == "done"
    events = [args[0] for args, _ in s.transfer.emit.call_args_list]
    assert events.count("expansion_gather") == events.count("expansion_return") == 1


def test_opening_production_and_other_actions_own_the_hall_first(scene):
    s = scene
    s.ai.opening.end_reason = None
    s.tick(0)
    s.ai.opening.end_reason = "interrupted"
    s.tick(4)
    s.ai.opening.end_reason = "complete"
    s.ai.opening.next_macro = 16
    s.tick(8)
    s.ai.unit_tags_received_action.add(33)
    s.tick(12)
    s.ai.unit_tags_received_action.clear()
    s.ai.opening.relocations[33] = object()
    s.tick(16)
    s.ai.opening.relocations.clear()
    s.hall.orders = [object()]
    s.tick(20)
    s.hall.orders.clear()
    s.ai.opening.jobs.append(Record(op="land", tag=2, producer=2))
    s.tick(24)
    s.hall.assert_not_called()
    s.ai.can_place_single.assert_not_awaited()


@pytest.mark.parametrize(
    "blocked",
    ["fog", "empty", "air", "ground", "unit", "occupied", "enemy", "illegal", "natural", "mining"],
)
def test_decline_before_lift(scene, blocked):
    s = scene
    if blocked == "fog":
        s.ai.is_visible.return_value = False
    elif blocked == "empty":
        s.ai.mineral_field[0].mineral_contents = 0
    elif blocked in {"air", "ground"}:
        s.ai.mediator.is_position_safe.side_effect = lambda grid, position: grid != blocked
    elif blocked == "unit":
        s.ai.units.append(Record(position=s.site, radius=0.5, is_flying=False))
    elif blocked == "occupied":
        s.ai.townhalls.append(Record(position=s.site, is_ready=False, is_flying=False, tag=99))
    elif blocked == "enemy":
        s.ai.location_is_blocked.return_value = True
    elif blocked == "illegal":
        s.ai.can_place_single.return_value = False
    elif blocked == "natural":
        s.ai.townhalls.pop(1)
    else:
        s.hall.position = s.site
    s.tick(0, 4, 8, 12)
    s.hall.assert_not_called()
    assert s.ai.can_place_single.await_count <= 1


def test_lift_timeout_does_not_select_another_hall(scene):
    scene.tick(0, 160, 300)
    assert scene.transfer.phase == "lift_timeout"
    scene.hall.assert_called_once()


def test_delayed_vision_and_idle_frame_then_rejected_lift(scene):
    s = scene
    s.ai.is_visible.return_value = False
    s.tick(0, 24, 48)
    s.transfer.emit.assert_any_call(
        "expansion_transfer", phase="deferred", tag=33, reason="no_safe_site"
    )
    s.ai.is_visible.return_value = True
    s.ai.opening.next_macro = 80
    s.tick(72)
    s.hall.assert_not_called()
    s.hall.return_value = False
    s.tick(76, 80, 104, 400)
    s.hall.assert_called_once_with("LIFT_COMMANDCENTER")
    assert s.transfer.phase == "rejected"


def test_new_threat_aborts_outbound_flight(scene):
    s = scene
    s.tick(0)
    airborne(s)
    s.hall.position = Tile((32, 23))
    s.hall.is_idle = False
    s.ai.location_is_blocked.side_effect = lambda mediator, point: point == s.site
    s.tick(120, 144, 200)
    assert s.hall.move.call_args_list == [call(s.site), call(s.origin)]
    s.hall.assert_called_once()


def test_lost_hall_never_confirms_another_halls_landing(scene):
    scene.tick(0)
    airborne(scene)
    scene.ai.unit_tag_dict.clear()
    scene.tick(120, 400)
    assert scene.transfer.phase == "lost"
    scene.hall.assert_called_once()


def test_blocked_after_lift_recovers_to_legal_origin(scene):
    s = scene
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    s.ai.can_place_single.side_effect = lambda ability, point: point == s.origin
    s.tick(120, 220, 320, 420)
    assert s.transfer.returning
    s.hall.move.assert_called_with(s.origin)
    s.hall.position = s.origin
    s.tick(520)
    s.hall.assert_called_with("LAND_COMMANDCENTER", s.origin)
    s.hall.type_id.name = "COMMANDCENTER"
    s.hall.is_flying = False
    s.tick(620)
    assert s.transfer.phase == "recovered"


def test_lost_vision_never_forces_a_landing(scene):
    s = scene
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    s.ai.is_visible.return_value = False
    s.tick(*range(100, 3000, 4))
    assert s.transfer.phase == "recovery_timeout"
    s.hall.assert_called_once()
    assert s.hall.move.call_count <= 4
    s.ai.can_place_single.assert_awaited_once()


def reserve(s, kind="MARINE"):
    unit = Mock(
        type_id=Record(name=kind),
        tag=88,
        position=s.origin,
        is_flying=False,
        radius=0.5,
        is_idle=True,
        is_ready=True,
    )
    s.ai.units.append(unit)
    s.ai.unit_tag_dict[88] = unit
    s.ai.is_visible.return_value = False
    s.ai.mediator.find_raw_path = Mock(side_effect=lambda **kw: [kw["target"]])
    return unit


@pytest.mark.parametrize("kind", ["MARINE", "REAPER"])
def test_sight_while_busy_then_lift_only_on_free_frame(scene, kind):
    s = scene
    unit = reserve(s, kind)
    s.hall.is_idle = False
    s.tick(0, 4)
    assert s.transfer.scout == 88
    unit.move.assert_called_once_with(s.site.towards(s.ai.start_location, 5))
    s.hall.assert_not_called()
    unit.position = unit.move.call_args.args[0]
    s.ai.is_visible.return_value = True
    s.tick(24)
    s.hall.assert_not_called()
    s.hall.is_idle = True
    s.ai.opening.next_macro = 36
    s.tick(28)
    s.hall.assert_not_called()
    s.tick(32)
    assert s.transfer.scout is None
    s.hall.assert_called_once_with("LIFT_COMMANDCENTER")
    events = [args[0] for args, _ in s.transfer.emit.call_args_list]
    assert events.count("expansion_idle") == events.count("expansion_sight") == 2


@pytest.mark.parametrize(
    "block",
    [
        "worker",
        "picked",
        "active",
        "held",
        "committed",
        "action",
        "busy",
        "path",
        "danger",
        "enemy_side",
        "home",
        "before",
        "no_group",
    ],
)
def test_scout_rejects_reserved_or_unsafe(scene, block):
    s = scene
    unit = reserve(s, "SCV" if block == "worker" else "MARINE")
    ai = s.ai
    if block == "picked":
        ai.motion.picked.add(88)
    elif block == "active":
        ai.motion.groups.active.add(88)
    elif block in ("held", "committed"):
        ai.motion.pressure = Record(held=set(), committed=set())
        getattr(ai.motion.pressure, block).add(88)
    elif block == "action":
        ai.unit_tags_received_action.add(88)
    elif block == "busy":
        unit.is_idle = False
    elif block in ("path", "danger", "enemy_side"):
        via = ai.enemy_start_locations[0] if block == "enemy_side" else Tile((24, 14))
        ai.mediator.find_raw_path.side_effect = lambda **kw: (
            [] if block == "path" else [via, kw["target"]]
        )
        if block == "danger":
            ai.mediator.is_position_safe.side_effect = lambda grid, position: position != via
    elif block == "home":
        ai.enemy_units.append(Record(position=s.origin, is_visible=True))
    elif block == "before":
        ai.opening.end_reason = None
    elif block == "no_group":
        ai.motion.groups = None
        ai.motion.picked.add(88)
    s.tick(0, 4, 24)
    assert s.transfer.scout is None
    unit.move.assert_not_called()
    s.hall.assert_not_called()


@pytest.mark.parametrize("reason", ["dead", "home", "action", "end", "timeout", "active"])
def test_scout_releases(scene, reason):
    s = scene
    unit = reserve(s)
    s.tick(0)
    assert s.transfer.scout == 88
    if reason == "dead":
        del s.ai.unit_tag_dict[88]
    elif reason == "home":
        s.ai.enemy_units.append(Record(position=s.origin, is_visible=True))
    elif reason == "action":
        s.ai.unit_tags_received_action.add(88)
    elif reason == "active":
        s.ai.motion.groups.active.add(88)
    elif reason == "end":
        s.ai.opening.end_reason = "interrupted"
    s.tick(1300 if reason == "timeout" else 24)
    assert s.transfer.scout is None
    unit.move.assert_called_once()
    s.hall.assert_not_called()


def test_scout_budget_includes_rejected_moves(scene):
    unit = reserve(scene)
    unit.move.return_value = False
    scene.tick(*range(0, 240, 4))
    assert scene.transfer.scout is None
    assert unit.move.call_count == 3
    scene.hall.assert_not_called()


@pytest.mark.parametrize(
    "broken", ["short", "gap", "switch", "move", "missing", "far", "empty", "wrong_worker"]
)
def test_unrelated_cargo_does_not_count(scene, broken):
    s = scene
    t = s.transfer
    t.phase = "landed"
    t.tag = s.hall.tag
    t.target = s.hall.position = s.site
    t.deadline = 300
    patch = s.ai.mineral_field[0]
    worker = Record(
        tag=41,
        type_id=Record(name="SCV"),
        position=patch.position,
        is_gathering=True,
        is_returning=False,
        is_carrying_minerals=False,
        order_target=18,
    )
    s.ai.workers = [worker]
    if broken == "far":
        worker.position = s.origin
    if broken == "empty":
        patch.mineral_contents = 0
    s.tick(0, 4)
    if broken != "short":
        s.tick(8, 12)
    if broken == "switch":
        s.ai.mineral_field.append(
            Record(tag=19, position=patch.position, is_visible=True, mineral_contents=500)
        )
        worker.order_target = 19
        s.tick(16)
    if broken == "move":
        worker.is_gathering = False
        s.tick(16)
    if broken == "missing":
        s.ai.workers = []
        s.tick(16)
        s.ai.workers = [worker]
    if broken == "wrong_worker":
        worker.tag = 42
    worker.is_gathering = False
    worker.is_returning = worker.is_carrying_minerals = True
    worker.order_target = 33
    worker.position = s.site
    s.tick({"short": 8, "gap": 24, "switch": 20, "move": 20, "missing": 20}.get(broken, 16))
    assert not t.returns


def test_brief_sight_is_observed_even_between_scout_checks(scene):
    s = scene
    s.ai.is_visible.return_value = False
    s.hall.is_idle = False
    s.tick(0)
    s.ai.is_visible.return_value = True
    s.hall.is_idle = True
    s.tick(4)
    s.hall.assert_called_once_with("LIFT_COMMANDCENTER")
    observations = [
        kw["visible"] for args, kw in s.transfer.emit.call_args_list if args[0] == "expansion_sight"
    ]
    assert observations == [False, True]


@pytest.fixture
def macro(scene):
    s = scene
    s.ai.motion.groups.strategy = "Macro"
    s.ai.motion.groups.recalling = set()
    s.ai.in_map_bounds = Mock(return_value=True)
    s.ai.supply_workers = 66
    s.ai.structure_pending = Mock(return_value=0)
    s.ai.find_placement = AsyncMock(return_value=None)
    s.ai.enemy_structures = []
    s.ai.mineral_field.extend(
        Record(tag=i, position=Tile((45, i + 10)), is_visible=True, mineral_contents=900)
        for i in (19, 20, 21)
    )
    s.hall.type_id.name = "ORBITALCOMMAND"
    third = Record(
        tag=22,
        position=Tile((24, 35)),
        is_ready=True,
        is_flying=False,
        type_id=Record(name="ORBITALCOMMAND"),
    )
    s.ai.expansion_locations_list.append(third.position)
    s.ai.townhalls.append(third)
    for i, site in enumerate(
        (s.ai.start_location, s.ai.expansion_locations_list[1], third.position)
    ):
        s.ai.mineral_field.append(
            Record(tag=60 + i, position=site, is_visible=True, mineral_contents=700)
        )
    s.ai.unit_tag_dict[22] = third
    s.ai.opening.jobs[1].start = 4
    s.ai.opening.jobs.extend(
        [
            Record(op="build", kind="COMMANDCENTER", tag=3, start=3, done=4, actual=22),
            Record(op="land", kind="ORBITALCOMMAND", tag=3, producer=3, done=5),
            Record(op="morph", kind="ORBITALCOMMAND", tag=2, producer=2, done=6),
        ]
    )
    s.transfer = ExpansionTransfer(s.ai, Mock())
    s.transfer.pending_build = s.ai.structure_pending
    s.tick = lambda *loops: [asyncio.run(s.transfer.update(loop)) for loop in loops]
    return s


def test_macro_lifts_only_unscripted_fourth(macro):
    s = macro
    assert s.transfer.pending
    s.tick(0)
    s.hall.assert_called_once_with("LIFT_ORBITALCOMMAND")
    airborne(s)
    s.hall.position = s.site
    s.tick(120)
    s.hall.assert_called_with("LAND_ORBITALCOMMAND", s.site)
    s.hall.is_flying = False
    s.hall.type_id.name = "ORBITALCOMMAND"
    s.tick(224)
    assert s.transfer.phase == "landed" and not s.transfer.pending


@pytest.mark.parametrize(
    "reason",
    [
        "script",
        "site",
        "pending",
        "training",
        "upgrade",
        "production",
        "worker_deficit",
        "fog",
        "snapshot",
        "enemy",
        "non_site",
        "unfinished",
        "relocation",
    ],
)
def test_macro_defers_without_ownership_or_safe_site(macro, reason):
    s = macro
    ai = s.ai
    if reason == "script":
        ai.opening.jobs.append(Record(op="land", tag=2, producer=2, done=5))
    elif reason == "site":
        s.hall.position = s.site
    elif reason == "pending":
        ai.structure_pending.return_value = 1
    elif reason in ("training", "upgrade"):
        s.hall.orders = [reason]
    elif reason == "production":
        ai.opening.next_macro = 8
    elif reason == "worker_deficit":
        ai.supply_workers = 45
    elif reason == "fog":
        ai.is_visible.return_value = False
    elif reason == "snapshot":
        for patch in ai.mineral_field:
            patch.is_snapshot = True
    elif reason == "enemy":
        ai.enemy_units = [Record(is_visible=True, position=s.site)]
    elif reason == "non_site":
        ai.expansion_locations_list.remove(s.site)
    elif reason == "unfinished":
        ai.opening.jobs[-1].done = None
    elif reason == "relocation":
        ai.opening.relocations[33] = object()
    s.tick(0)
    s.hall.assert_not_called()


def test_macro_recovers_from_fog_and_blocked_origin(macro):
    s = macro
    s.tick(0)
    airborne(s)
    fallback = Tile((20.5, 18.5))
    s.ai.find_placement.return_value = fallback
    s.ai.is_visible.side_effect = lambda p: p != s.site
    s.ai.can_place_single.side_effect = lambda ability, p: p != s.origin
    s.hall.position = Tile((30, 20))
    s.tick(120)
    s.hall.move.assert_called_with(fallback)
    s.hall.position = fallback
    s.tick(240)
    s.hall.assert_called_with("LAND_ORBITALCOMMAND", fallback)


def test_macro_unsafe_flight_recovers_after_long_delay(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = Tile((30, 20))
    s.ai.mediator.is_position_safe.return_value = False
    s.tick(120, 1600, 3000)
    assert s.transfer.pending
    s.ai.mediator.is_position_safe.return_value = True
    s.tick(3400)
    s.hall.move.assert_called_with(s.origin)


def test_macro_rejected_lift_rechecks_before_retry(macro):
    s = macro
    s.hall.return_value = False
    s.tick(0, 4, 8)
    s.hall.assert_called_once()
    s.hall.return_value = True
    s.tick(320)
    assert s.hall.call_count == 2


def test_macro_pending_construction_in_flight_aborts_before_move_retry(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = Tile((25, 16))
    s.ai.structure_pending.return_value = 1
    s.tick(48)
    assert s.transfer.returning
    s.hall.move.assert_called_with(s.origin)


def test_macro_air_grid_rejects_route_and_never_uses_worker_as_scout(macro):
    s = macro
    worker = reserve(s, "SCV")
    s.tick(0)
    worker.move.assert_not_called()
    s.ai.is_visible.return_value = True
    s.ai.mediator.is_position_safe.side_effect = lambda grid, position: grid != "air"
    s.tick(60)
    s.hall.assert_not_called()


def test_macro_rejected_landing_keeps_flight_owned(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    s.hall.return_value = False
    s.tick(120, 220, 320, 420)
    assert s.transfer.pending and s.transfer.returning
    s.hall.move.assert_called_with(s.origin)
    s.hall.position = s.origin
    s.hall.return_value = True
    s.tick(540)
    s.hall.assert_called_with("LAND_ORBITALCOMMAND", s.origin)
    s.hall.is_flying = False
    s.hall.type_id.name = "ORBITALCOMMAND"
    s.tick(660)
    assert s.transfer.phase == "recovered"
    assert not s.transfer.pending


@pytest.mark.parametrize("block", ["occupied", "visible", "path"])
def test_scout_rotates_past_unusable_first_site(macro, block):
    s = macro
    scout = reserve(s)
    alt = Tile((38.5, 50.5))
    s.ai.expansion_locations_list.append(alt)
    s.ai.mediator.get_own_expansions.append((alt, 60))
    if block == "occupied":
        s.ai.location_is_blocked.side_effect = lambda med, p: p == s.site
    elif block == "visible":
        s.ai.is_visible.side_effect = lambda p: p == s.site
        s.ai.can_place_single.return_value = False
    else:
        s.ai.mediator.find_raw_path.side_effect = lambda **kw: (
            [kw["target"]] if kw["target"][1] > 40 else []
        )
    s.tick(0, 24)
    assert scout.move.called and s.transfer.scout_site == alt
    s.ai.is_visible.side_effect = lambda p: p == alt
    s.ai.can_place_single.return_value = True
    s.ai.mineral_field.extend(
        Record(tag=100 + i, position=alt, is_visible=True, mineral_contents=900) for i in range(3)
    )
    s.tick(60)
    assert s.transfer.target == alt


def test_blind_offset_repositions_then_releases_reservation(macro):
    s = macro
    scout = reserve(s)
    s.tick(0)
    scout.position = scout.move.call_args.args[0]
    s.tick(*range(24, 6000, 24))
    assert len({c.args[0] for c in scout.move.call_args_list}) == 3
    assert not s.transfer.pending and s.transfer.scout is None
    s.ai.is_visible.return_value = True
    s.tick(6100)
    s.hall.assert_not_called()


def test_macro_lift_retries_are_bounded_and_rotate_sites(macro):
    s = macro
    alt = Tile((38.5, 50.5))
    s.ai.expansion_locations_list.append(alt)
    s.ai.mediator.get_own_expansions.append((alt, 60))
    s.ai.mineral_field.extend(
        Record(tag=100 + i, position=alt, is_visible=True, mineral_contents=900) for i in range(3)
    )
    s.hall.return_value = False
    s.tick(*range(0, 6000, 240))
    assert s.hall.call_count == 3 and not s.transfer.pending
    assert {c.args[1] for c in s.ai.can_place_single.await_args_list} == {s.site, alt}


@pytest.mark.parametrize("failure", ["rejected", "stalled", "unsafe"])
def test_alternate_recovery_after_no_progress(macro, failure):
    s = macro
    s.tick(0)
    airborne(s)
    alt = Tile((28.5, 10.5))
    s.ai.find_placement.return_value = alt
    s.ai.is_visible.side_effect = lambda p: p != s.site
    s.hall.position = s.site
    if failure == "rejected":
        s.hall.position = s.origin
        s.hall.return_value = False
    elif failure == "stalled":
        s.hall.is_idle = False
    else:
        s.transfer.safe_route = lambda start, end: end != s.origin
    s.tick(*range(120, 6000, 120))
    assert s.transfer.pending and s.transfer.returning
    assert call(alt) in s.hall.move.call_args_list
    assert s.hall.call_count < 12
    assert all(c.kwargs["near"] != s.origin for c in s.ai.find_placement.await_args_list)


def test_foreign_airborne_orders_and_relocations_keep_ownership(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    s.hall.orders = ["external_move"]
    s.hall.is_idle = False
    s.tick(120)
    s.hall.orders = []
    s.ai.opening.relocations[33] = object()
    s.tick(240)
    assert s.transfer.pending and s.hall.call_count == 1
    s.ai.opening.relocations.clear()
    s.hall.orders = [Record(ability=Record(id=Record(name="MOVE")), target=s.site)]
    s.tick(360)
    s.hall.assert_called_with("LAND_ORBITALCOMMAND", s.site)


def test_two_grounded_sites_allow_transfer_with_44_workers(macro):
    s = macro
    s.ai.townhalls.pop()
    s.ai.supply_workers = 44
    s.tick(0)
    s.hall.assert_called_once_with("LIFT_ORBITALCOMMAND")


@pytest.mark.parametrize("accepted", [False, True])
def test_macro_late_flight_stays_reserved_before_every_production_tick(macro, accepted):
    s = macro
    s.hall.return_value = accepted
    s.tick(0, 136)
    assert s.transfer.phase == ("lift_timeout" if accepted else "rejected")
    s.hall.return_value = True
    s.hall.type_id.name += "FLYING"
    s.ai.opening.relocations[33] = object()
    for loop in range(140, 364, 4):
        if loop == 144:
            s.hall.is_flying = True
        if loop == 156:
            s.hall.is_idle = False
        if loop == 152:
            s.ai.opening.relocations.clear()
        assert s.transfer.pending
        s.tick(loop)
        if loop < 152:
            s.hall.move.assert_not_called()
        else:
            assert s.transfer.phase == "flying"
    assert s.hall.call_count == 1


def test_macro_loss_during_retry_releases_tag(macro):
    s = macro
    s.tick(0, 136)
    del s.ai.unit_tag_dict[33]
    assert not s.transfer.pending
    s.tick(140)
    assert s.transfer.phase == "lost"


def test_macro_partial_lift_at_release_keeps_ownership(macro):
    s = macro
    s.tick(0, 136)
    s.hall.type_id.name += "FLYING"
    s.tick(2020)
    assert s.transfer.pending
    s.hall.is_flying = True
    s.tick(2024)
    assert s.transfer.pending and s.transfer.phase == "flying"


def test_macro_unsafe_nearest_does_not_hide_safe_neighbour(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    safe = Tile((28.5, 10.5))
    unsafe = Tile((27.5, 10.5))
    s.ai.is_visible.side_effect = lambda point: point != s.site
    s.transfer.safe_route = lambda start, end: end != unsafe
    s.ai.can_place_single.side_effect = lambda ability, point: point in {safe, unsafe}
    s.ai.find_placement.side_effect = lambda ability, near, **kw: (
        unsafe if kw["max_distance"] else near
    )
    s.tick(120)
    s.hall.move.assert_called_with(safe)
    assert s.ai.find_placement.await_count == 1


def test_macro_blocked_rotation_has_fixed_budget_and_no_repeats(macro):
    s = macro
    s.tick(0)
    airborne(s)
    s.hall.position = s.site
    s.ai.is_visible.side_effect = lambda point: point != s.site
    s.ai.can_place_single.return_value = False
    s.ai.can_place_single.reset_mock()
    for loop in range(120, 120 + 144 * 24, 24):
        before = s.ai.find_placement.await_count
        s.tick(loop)
        assert s.ai.find_placement.await_count - before <= 2
        assert s.transfer.pending
    queries = s.ai.find_placement.await_args_list
    assert all(c.kwargs["max_distance"] == 0 for c in queries)
    sites = [c.kwargs["near"] for c in queries]
    assert len(sites) == len(set(sites))
    assert {Tile((28.5, 10.5)), Tile((21.5, 17.5)), Tile((28.5, 17.5))} <= set(sites)
    assert s.ai.can_place_single.await_count <= 144
    assert s.hall.move.call_count == 1


def test_a_dry_line_does_not_raise_the_inland_worker_threshold(macro):
    s = macro
    s.ai.supply_workers = 44
    s.ai.mineral_field[-1].mineral_contents = 0
    s.tick(0)
    s.hall.assert_called_once_with("LIFT_ORBITALCOMMAND")
