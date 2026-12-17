"""Use synthetic economy, placement and unit observations. No SC2 runtime needed."""

from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from companion.opponents.anchors import Anchor
from companion.opponents.terrain import cells
from companion.opponents.zerg import Goal
from tools.queenbot_opening import Opening
from tools.replay_bots.extra_gas import ExtraGas
from tools.replay_bots.observe import EVENTS, pending_order
from tools.replay_bots.schedule import RejectedSites

HOME, SPARE, FIRST, SECOND = (11.5, 11.5), (18.5, 8.5), (37.5, 28.5), (4.5, 8.5)
ORDINARY = "SHAKURASVESPENEGEYSER"
ROLES = NS(GATHERING="mining", CONTROL_GROUP_NINE="building")


def well(site):
    return NS(position=site, is_visible=True, type_id=NS(name=ORDINARY))


@pytest.fixture
def trial():
    book = Opening(
        [
            Goal("EXTRACTOR", 2295, 2775, site=FIRST),
            Goal("SPAWNINGPOOL", 2900, 3300, site=(18.5, 16.5)),
            Goal("LAIR", 3380, 4659, site=HOME),
            Goal("OVERLORDSPEED", 4150, 5110),
            Goal("EXTRACTOR", 6011, 6491, site=SECOND),
        ]
    )
    costs = {
        k: NS(minerals=m, vespene=g)
        for k, m, g in (
            ("EXTRACTOR", 25, 0),
            ("SPAWNINGPOOL", 200, 0),
            ("LAIR", 150, 100),
            ("OVERLORDSPEED", 100, 100),
        )
    }
    plan = {"race": "Zerg", "source_map": "a" * 64, "map_sha256": "b" * 64}
    base = NS(center=HOME, gas=(SECOND, SPARE))
    layout = NS(
        board=NS(bases=[base], gas_access=Mock(return_value=(18, 10))),
        pattern=NS(anchors={0: Anchor("gas", 1, rich=True), 4: Anchor("gas")}),
        sites=NS(home=HOME, tiles={0: FIRST, 4: SECOND}),
        claims={0: set(cells(FIRST, 3)), 4: set(cells(SECOND, 3))},
    )
    worker = NS(
        tag=20,
        type_id="DRONE",
        position=(14, 10),
        is_carrying_resource=False,
        build_gas=Mock(return_value=True),
        stop=Mock(),
    )
    main = NS(position=HOME, is_ready=True)
    ai = NS(
        workers=list(range(18)),
        worker_type="DRONE",
        gas_type="EXTRACTOR",
        rejected=RejectedSites(),
        start_location=HOME,
        minerals=288,
        vespene=0,
        state=NS(game_loop=2080, dead_units=set()),
        vespene_geyser=[well(p) for p in (SPARE, FIRST, SECOND)],
        all_gas_buildings=[],
        townhalls=[main],
        unit_tag_dict={worker.tag: worker},
        unit_tags_received_action=set(),
        mediator=NS(
            get_building_tracker_dict={},
            get_units_from_role=lambda **kw: [worker],
            get_worker_to_mineral_patch_dict={20: 200},
            assign_role=Mock(),
            remove_worker_from_mineral=Mock(),
        ),
    )
    gas = ExtraGas(plan, layout, book.jobs, ROLES)
    emit = Mock()

    def update(busy=False):
        return gas.update(ai, book.jobs, costs, busy, emit)

    return NS(
        ai=ai,
        plan=plan,
        layout=layout,
        book=book,
        gas=gas,
        worker=worker,
        costs=costs,
        update=update,
        emit=emit,
    )


def test_only_zerg_with_rich_source_on_another_map_can_request_help(trial):
    t = trial
    for other in (
        None,
        {"race": "Protoss"},
        {"race": "Terran"},
        {"source_map": t.plan["map_sha256"]},
    ):
        layout = t.layout if other else None
        gas = ExtraGas({**t.plan, **(other or {})}, layout, t.book.jobs, ROLES)
        assert gas.job is None
    t.layout.pattern.anchors[0] = Anchor("gas", 1)
    assert ExtraGas(t.plan, t.layout, t.book.jobs, ROLES).job is None
    t.layout.pattern.anchors[4] = Anchor("gas", rich=True)
    later = ExtraGas(t.plan, t.layout, t.book.jobs, ROLES)
    assert later.job is t.book.jobs[4]
    assert not later.update(t.ai, t.book.jobs, t.costs, False, t.emit)
    t.worker.build_gas.assert_not_called()


@pytest.mark.parametrize(
    "reason",
    [
        "rich target",
        "unknown target",
        "rich spare",
        "hidden",
        "taken",
        "blocked",
        "reserved",
        "rejected",
        "base missing",
        "pending",
        "busy",
        "carrying",
        "already ordered",
        "gas worker",
        "too early",
        "too late",
        "poor",
        "few workers",
        "other order due",
        "enough gas",
    ],
)
def test_an_unavailable_helper_never_stalls_or_claims_a_worker(trial, reason):
    t = trial
    ai = t.ai
    spare, first, _ = ai.vespene_geyser
    match reason:
        case "rich target":
            first.type_id.name = "RICHVESPENEGEYSER"
        case "unknown target":
            first.type_id.name = "OTHER"
        case "rich spare":
            spare.type_id.name = "RICHVESPENEGEYSER"
        case "hidden":
            spare.is_visible = False
        case "taken":
            ai.all_gas_buildings = [NS(position=SPARE)]
        case "blocked":
            t.layout.board.gas_access.return_value = None
        case "reserved":
            t.layout.claims[1] = {(19, 9)}
        case "rejected":
            ai.rejected.until[(ai.gas_type, SPARE)] = 2110
        case "base missing":
            ai.townhalls[0].is_ready = False
        case "pending":
            ai.mediator.get_building_tracker_dict[9] = {}
        case "carrying":
            t.worker.is_carrying_resource = True
        case "already ordered":
            ai.unit_tags_received_action.add(20)
        case "gas worker":
            ai.mediator.get_worker_to_mineral_patch_dict.clear()
        case "too early":
            ai.state.game_loop = 1200
        case "too late":
            ai.state.game_loop = 3000
        case "poor":
            ai.minerals = 74
        case "few workers":
            ai.workers = ai.workers[:15]
        case "other order due":
            ai.state.game_loop = 2250
        case "enough gas":
            ai.vespene = 100
    assert not t.update(busy=reason == "busy")
    assert not t.gas.attempts and not t.book.completed
    t.worker.build_gas.assert_not_called()
    ai.mediator.remove_worker_from_mineral.assert_not_called()
    ai.mediator.assign_role.assert_not_called()


def test_support_spends_once_and_never_credits_either_scheduled_well(trial):
    t = trial
    before = [j.goal for j in t.book.jobs]
    assert t.update()
    t.worker.build_gas.assert_called_once_with(t.ai.vespene_geyser[0], can_afford_check=True)
    t.ai.mediator.remove_worker_from_mineral.assert_called_once_with(worker_tag=20)
    t.ai.mediator.assign_role.assert_called_once_with(tag=20, role=ROLES.CONTROL_GROUP_NINE)
    assert not t.update() and t.gas.worker == 20
    t.ai.unit_tag_dict.clear()
    for job in (t.book.jobs[0], t.book.jobs[-1]):
        job.assign(job.goal.start, 10, job.goal.site)
        for ready in (False, True):
            assert t.gas.owns(NS(tag=20, position=SPARE, is_ready=ready))
            assert job.tag is None and job.started is None
        assert not t.update() and t.gas.worker is None
        for ready, loop in ((False, job.goal.start), (True, job.goal.end)):
            tag = job.index + 100
            assert not t.gas.owns(NS(tag=tag, position=job.goal.site))
            assert t.book.observe(loop, "EXTRACTOR", tag, ready=ready, site=job.goal.site) is job
        assert job.done == job.goal.end
    assert t.book.completed == 2 and [j.goal for j in t.book.jobs] == before
    t.ai.state.dead_units.add(20)
    assert not t.update() and t.gas.attempts == 1


def test_builder_timeout_respects_lead_and_fallback_uses_confirmed_own_gas(trial):
    t = trial
    t.ai.state.game_loop = 2104
    assert not t.update()
    t.ai.state.game_loop = 2350
    job = t.book.jobs[0]
    job.assign(2240, 10, FIRST)
    assert t.book.observe(2295, "EXTRACTOR", 100, ready=False, site=FIRST) is job
    t.ai.vespene_geyser.pop(1)
    assert not t.update()
    mine = NS(position=FIRST, type_id=NS(name="EXTRACTOR"), is_mine=False)
    t.ai.all_gas_buildings.append(mine)
    assert not t.update()
    mine.is_mine = True
    mine.type_id.name = "EXTRACTORRICH"
    assert not t.update()
    mine.type_id.name = "EXTRACTOR"
    assert t.update() and t.gas.site == SPARE


def test_rejected_helper_is_bounded_and_late_foundation_remains_uncredited(trial):
    t = trial
    t.worker.build_gas.return_value = False
    for loop in range(2028, 2160, 4):
        t.ai.state.game_loop = loop
        assert not t.update()
    assert t.gas.attempts == t.worker.build_gas.call_count == 2
    t.ai.mediator.remove_worker_from_mineral.assert_not_called()
    t.ai.mediator.assign_role.assert_not_called()
    assert t.gas.owns(NS(tag=32, position=SPARE))
    assert t.book.completed == 0
    assert "extra_gas_order" in EVENTS
    replay = NS(extra_gas=ExtraGas(t.plan, None, t.book.jobs, ROLES))
    pending_order(
        replay, t.book.jobs, {"event": "extra_gas_order", "loop": 2080, "site": list(SPARE)}, True
    )
    assert replay.extra_gas.owns(NS(tag=32, position=SPARE))


def test_unconfirmed_order_returns_its_worker_and_yields_to_planned_gas(trial):
    t = trial
    assert t.update()
    t.ai.state.game_loop = t.gas.timeout
    assert not t.update() and t.gas.worker is None
    t.worker.stop.assert_called_once_with()
    t.ai.mediator.assign_role.assert_called_with(tag=20, role=ROLES.GATHERING)
    t.ai.state.game_loop = 2240
    assert not t.update() and list(t.book.due(2240)) == [t.book.jobs[0]]
    t.gas.release(t.ai)
    t.worker.stop.assert_called_once_with()
