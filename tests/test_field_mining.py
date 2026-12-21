"""Drop-off ownership and cargo order controls without the optional worker runtime."""

from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from tools.replay_bots.field_mining import Gathering, MiningView, reconcile, terran_mining


class Pool(list):
    def filter(self, predicate):
        return Pool(h for h in self if predicate(h))

    @property
    def tags(self):
        return {h.tag for h in self}


def hall(tag, x):
    return Record(
        tag=tag,
        position=(x, 0),
        is_ready=True,
        is_flying=False,
        type_id=Record(name="ORBITALCOMMAND"),
    )


@pytest.fixture
def ai():
    return Record(
        townhalls=Pool([hall(11, 10), hall(17, 70)]),
        time=410,
        unit_tags_received_action=set(),
        motion=Record(groups=Record(strategy="Macro")),
        race=Record(name="Terran"),
        opening=Record(end_reason="complete"),
        director=None,
        unit_tag_dict={
            66: Record(position=(16, 0)),
            77: Record(position=(76, 0)),
            201: Record(position=(70, 5)),
        },
    )


@pytest.mark.parametrize(
    "reason", ["opening", "pressure", "director", "protoss", "zerg", "unmarked"]
)
def test_scoped_to_terran_macro_handoff(ai, reason):
    assert terran_mining(ai)
    if reason == "opening":
        ai.opening.end_reason = None
    elif reason == "pressure":
        ai.motion.groups.strategy = "Pressure"
    elif reason == "director":
        ai.director = object()
    elif reason == "unmarked":
        ai.motion.groups = None
    else:
        ai.race.name = reason.capitalize()
    assert not terran_mining(ai)


@pytest.mark.parametrize("condition", ["flight", "animation", "unfinished", "dead", "diverted"])
def test_stale_minerals_and_gas_release_without_disrupting_home(ai, condition):
    origin = ai.townhalls[1]
    if condition == "flight":
        origin.is_flying = True
    elif condition == "animation":
        origin.type_id.name = "ORBITALCOMMANDFLYING"
    elif condition == "unfinished":
        origin.is_ready = False
    elif condition == "dead":
        ai.townhalls.pop()
    else:
        origin.position = (110, 0)
    manager = Record(
        ai=ai,
        worker_tag_to_townhall_tag={1: 11, 2: 17, 3: 17, 4: 17},
        worker_to_mineral_patch_dict={1: 66, 2: 77},
        worker_to_geyser_dict={3: 201},
    )

    def remove(tag):
        manager.worker_to_mineral_patch_dict.pop(tag, None)
        manager.worker_to_geyser_dict.pop(tag, None)

    manager.remove_worker_from_mineral = manager._remove_worker_from_vespene = remove
    view = MiningView(ai)
    reconcile(manager, view.townhalls)
    assert manager.worker_tag_to_townhall_tag == {1: 11}
    assert manager.worker_to_mineral_patch_dict == {1: 66}
    assert not manager.worker_to_geyser_dict
    if condition == "flight":
        assert ai.townhalls.tags == {11, 17} and view.ready_townhalls.tags == {11}


def test_nearby_grounded_hall_keeps_resource_assignments(ai):
    ai.townhalls[1].is_flying = True
    ai.townhalls.append(hall(21, 75))
    manager = Record(
        ai=ai,
        worker_tag_to_townhall_tag={2: 17, 3: 17},
        worker_to_mineral_patch_dict={2: 77},
        worker_to_geyser_dict={3: 201},
        remove_worker_from_mineral=Mock(),
        _remove_worker_from_vespene=Mock(),
    )
    reconcile(manager, MiningView(ai).townhalls)
    assert manager.worker_tag_to_townhall_tag == {2: 21, 3: 21}
    manager.remove_worker_from_mineral.assert_not_called()
    manager._remove_worker_from_vespene.assert_not_called()


@pytest.fixture
def cargo(ai):
    ai.townhalls[1].is_flying = True
    scv = Record(
        tag=44,
        position=(69, 0),
        is_carrying_resource=True,
        is_idle=False,
        is_returning=True,
        order_target=17,
        smart=Mock(return_value=True),
    )
    med = Record(
        is_position_safe=Mock(return_value=True),
        get_ground_grid=[],
        get_ground_avoidance_grid=[],
        get_units_from_role=lambda **kw: Pool([scv]),
        get_building_tracker_dict={},
    )
    return scv, med


@pytest.mark.parametrize("state", ["busy", "builder", "valid", "unsafe", "no_home", "empty"])
def test_no_competing_return_command(ai, cargo, state):
    worker, med = cargo
    if state == "busy":
        ai.unit_tags_received_action.add(44)
    elif state == "builder":
        med.get_building_tracker_dict[44] = {}
    elif state == "valid":
        worker.order_target = 11
    elif state == "unsafe":
        med.is_position_safe.return_value = False
    elif state == "no_home":
        ai.townhalls[0].is_flying = True
    else:
        worker.is_carrying_resource = False
    workers = Gathering(MiningView(ai), med, {}).get_units_from_role()
    assert bool(workers) == (state not in {"busy", "builder"})
    worker.smart.assert_not_called()


def test_loaded_return_limits_retries_even_after_local_rejection(ai, cargo):
    worker, med = cargo
    worker.smart.return_value = False
    retry = {}
    for now in (410, 410.2, 410.99):
        ai.time = now
        assert not Gathering(MiningView(ai), med, retry).available(worker)
    worker.smart.assert_called_once_with(ai.townhalls[0])
    ai.time = 411
    assert not Gathering(MiningView(ai), med, retry).available(worker)
    assert worker.smart.call_count == 2
    worker.is_carrying_resource = False
    assert Gathering(MiningView(ai), med, retry).available(worker)
    assert not retry
