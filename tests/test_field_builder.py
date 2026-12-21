"""Private expansion assignment, cancellation and ownership without Ares imports."""

from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from tools.replay_bots.field_economy import FieldBuilder, expansion_site, field_growth


@pytest.fixture
def order():
    site, alternate = (40, 0), (60, 0)
    worker = Record(
        tag=17, position=(0, 0), is_constructing_scv=False, order_target=None, stop=Mock()
    )
    ai = Record(
        opening=Record(end_reason="complete"),
        director=None,
        race=Record(name="Terran"),
        motion=Record(groups=Record(strategy="Macro"), ground_commitment=False),
        unit_tag_dict={17: worker},
        base_townhall_type="COMMANDCENTER",
        time=100,
        expansion_retry={},
        expansion_transfer=None,
        townhalls=[],
        start_location=(0, 0),
        enemy_start_locations=[(160, 0)],
        mineral_field=[
            Record(position=p, mineral_contents=500, is_visible=True) for p in (site, alternate)
        ],
        enemy_units=[],
        enemy_structures=[],
        is_visible=lambda p: True,
        location_is_blocked=lambda m, p: False,
        building_worker_blocked_by_burrowed_unit=lambda tag, p: False,
        event=Mock(),
        unit_tags_received_action=set(),
    )
    med = Record(
        get_ground_grid=[],
        get_own_expansions=[(site, 1), ((100, 0), 2), (alternate, 3)],
        is_position_safe=lambda **kw: True,
        can_place_structure=lambda **kw: True,
    )
    ai.get_next_expansion_location = lambda m, *, field_retry: (
        expansion_site(ai, m) if field_retry else None
    )
    task = {"target": site, "id": "COMMANDCENTER"}
    manager = Record(ai=ai, manager_mediator=med, building_tracker={17: task}, remove_unit=Mock())
    return Record(
        ai=ai,
        worker=worker,
        manager=manager,
        med=med,
        task=task,
        site=site,
        alternate=alternate,
        watch=FieldBuilder(task, worker, site, ai.time),
    )


@pytest.mark.parametrize(
    "reason",
    ["script", "director", "pressure", "zerg", "replaced", "foreign", "foundation", "constructing"],
)
def test_no_interference_with_other_ownership(order, reason):
    s = order
    if reason == "script":
        s.ai.opening.end_reason = None
    elif reason == "director":
        s.ai.director = object()
    elif reason == "pressure":
        s.ai.motion.groups.strategy = "Pressure"
    elif reason == "zerg":
        s.ai.race.name = "Zerg"
    elif reason == "replaced":
        s.manager.building_tracker[17] = s.task.copy()
    elif reason == "foreign":
        s.task["id"] = "BARRACKS"
    elif reason == "foundation":
        s.ai.townhalls = [Record(position=s.site, is_flying=False, is_ready=False)]
    else:
        s.worker.is_constructing_scv = True
    s.ai.time += 300
    s.watch.review(s.manager)
    assert s.task["target"] == s.site and not s.ai.expansion_retry
    s.manager.remove_unit.assert_not_called()
    s.worker.stop.assert_not_called()


@pytest.mark.parametrize(
    "case", ["visible", "blocked", "unsafe", "placement", "depleted", "burrowed"]
)
def test_late_denial_redirects_to_safe_home_side_only(order, case):
    s = order
    if case == "visible":
        s.ai.enemy_structures = [Record(is_visible=True, is_hallucination=False, position=(40, 9))]
    elif case == "blocked":
        s.ai.location_is_blocked = lambda m, p: p == s.site
    elif case == "unsafe":
        s.med.is_position_safe = lambda grid, position: position != s.site
    elif case == "placement":
        s.med.can_place_structure = lambda position, structure_type: position != s.site
    elif case == "depleted":
        s.ai.mineral_field.pop(0)
    else:
        s.ai.building_worker_blocked_by_burrowed_unit = lambda tag, p: True
    new = s.watch.review(s.manager)
    assert new.site == s.task["target"] == s.alternate
    assert s.ai.expansion_retry == {s.site: 145}
    s.manager.remove_unit.assert_not_called()


def test_stall_and_retry_boundaries_follow_best_progress(order):
    s = order
    s.ai.time = 119
    s.worker.position = (1, 0)
    assert s.watch.review(s.manager) is s.watch
    s.ai.time = 138
    s.worker.position = (0, 0)
    assert s.watch.review(s.manager) is s.watch
    s.ai.time = 139
    assert s.watch.review(s.manager) is None
    s.manager.remove_unit.assert_called_once_with(17)
    s.ai.time = 183
    assert expansion_site(s.ai, s.med) == s.alternate
    s.ai.time = 184
    assert expansion_site(s.ai, s.med) == s.site


@pytest.mark.parametrize("reason", ["transfer", "flying", "building", "restored"])
def test_reservations_release_only_unstarted_order(order, reason):
    s = order
    s.ai.motion.groups = None
    s.ai.motion.ground_commitment = True
    assert field_growth(s.ai)
    if reason == "transfer":
        s.ai.expansion_transfer = Record(pending=True)
    elif reason == "restored":
        s.ai.expansion_locations_list = [(0, 0), (20, 0)]
        for p in s.ai.expansion_locations_list:
            s.ai.townhalls.append(Record(position=p, is_flying=False, is_ready=True))
            s.ai.mineral_field.append(Record(position=p, is_visible=True, mineral_contents=900))
    else:
        s.ai.townhalls = [Record(position=(20, 0), is_flying=reason == "flying", is_ready=False)]
    assert s.watch.review(s.manager) is None
    s.manager.remove_unit.assert_called_once_with(17)
    assert not s.ai.expansion_retry


def test_new_worker_inherits_task_with_fresh_progress_window(order):
    s = order
    s.ai.time = 125
    s.worker.tag = 18
    s.ai.unit_tag_dict = {18: s.worker}
    s.manager.building_tracker = {18: s.task}
    assert s.watch.review(s.manager) is s.watch
    s.ai.time = 145
    assert s.watch.review(s.manager) is None
    s.manager.remove_unit.assert_called_once_with(18)


@pytest.mark.parametrize("ability,stop", [("PROTOSSBUILD_NEXUS", True), ("SMART", False)])
def test_stop_only_the_owned_order_when_no_safe_alternative(order, ability, stop):
    s = order
    s.ai.race.name = "Protoss"
    s.ai.base_townhall_type = s.task["id"] = "NEXUS"
    s.worker.order_target = s.site
    s.worker.orders = [Record(ability=Record(id=Record(name=ability)))]
    s.med.is_position_safe = lambda **kw: False
    assert s.watch.review(s.manager) is None
    assert s.worker.stop.called == stop
    s.manager.remove_unit.assert_called_once_with(17)


def test_refresh_of_expansion_list_keeps_assigned_point_identity(order):
    s = order
    s.med.get_own_expansions = [((s.site[0], s.site[1]), 1)]
    assert s.med.get_own_expansions[0][0] is not s.site
    s.med.can_place_structure = lambda position, structure_type: position is s.site
    assert s.watch.review(s.manager) is s.watch


def test_repeated_denials_do_not_ping_pong(order):
    s = order
    s.ai.location_is_blocked = lambda m, p: p == s.site
    new = s.watch.review(s.manager)
    s.ai.location_is_blocked = lambda m, p: p == s.alternate
    s.ai.time += 1
    assert new.review(s.manager) is None
    s.manager.remove_unit.assert_called_once_with(17)
    assert expansion_site(s.ai, s.med) is None


def test_missing_builder_with_no_replacement_does_not_hold_capacity(order):
    s = order
    s.ai.unit_tag_dict.clear()
    s.ai.time = 119
    assert s.watch.review(s.manager) is s.watch
    s.ai.time = 120
    assert s.watch.review(s.manager) is None
    s.manager.remove_unit.assert_called_once_with(17)
