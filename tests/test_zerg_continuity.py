"""Synthetic Zerg decisions. No installed game, worker or replay required."""

import asyncio
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock

import pytest

from tools.queenbot_opening import SUPPLY
from tools.replay_bots.continuity import (
    Recovery,
    choose_larva,
    expansion_limit,
    ling_bane_macro,
    macro_bane,
    missing_tech,
    queen_room,
    reserved_tags,
    spend_on_army,
    trained_units,
)

POOL = "SPAWNINGPOOL"
WARREN = "ROACHWARREN"
NEST = "BANELINGNEST"
DEN = "HYDRALISKDEN"


@pytest.mark.parametrize(
    "ready, expected",
    [
        (set(), []),
        ({POOL}, ["ZERGLING"]),
        ({POOL, NEST}, ["ZERGLING"]),
        ({POOL, WARREN}, ["ROACH", "ZERGLING"]),
        ({POOL, WARREN, DEN}, ["HYDRALISK", "ROACH", "ZERGLING"]),
        ({POOL, "SPIRE"}, ["MUTALISK", "ZERGLING"]),
        ({WARREN}, ["ROACH"]),
    ],
)
def test_follow_up_depends_on_actual_unlocked_tech(ready, expected):
    assert trained_units(ready, {"ROACH": 7, "HYDRALISK": 2}) == expected


def test_only_reviewed_zvt_macro_with_a_ling_core_adds_banes():
    plan = {
        "race": "Zerg",
        "against": "Terran",
        "goals": [{"kind": t} for t in (POOL, "ZERGLING", "HATCHERY", "QUEEN")],
    }
    assert ling_bane_macro(plan, "Macro")
    for mode in (None, "Pressure", "All-in", "Standard", "Timing"):
        assert not ling_bane_macro(plan, mode)
    assert not ling_bane_macro(dict(plan, against="Zerg"), "Macro")
    assert not ling_bane_macro(dict(plan, race="Terran"), "Macro")
    assert not ling_bane_macro(dict(plan, goals=plan["goals"][2:]), "Macro")
    for tech in (WARREN, DEN, "SPIRE", "NYDUSNETWORK"):
        assert not ling_bane_macro(dict(plan, goals=plan["goals"] + [{"kind": tech}]), "Macro")


@pytest.mark.parametrize(
    ("lings", "banes", "expected"),
    [(5, 0, False), (48, 11, True), (48, 12, False), (150, 16, False)],
)
def test_macro_banes_respect_the_escort_and_resource_reserve(lings, banes, expected):
    assert macro_bane(lings, banes, 350, 125) is expected
    assert not macro_bane(lings, banes, 174, 125)
    assert not macro_bane(lings, banes, 350, 74)


def test_unlocked_nest_needs_lings_even_on_a_gas_rich_opening():
    ready = {POOL, NEST, WARREN}
    assert trained_units(ready, {"ROACH": 5}) == ["ZERGLING", "ROACH"]
    for stock in ({"ZERGLING": 6}, {"BANELING": 1}, {"BANELINGCOCOON": 1}):
        assert trained_units(ready, stock) == ["ROACH", "ZERGLING"]


@pytest.mark.parametrize(
    "minerals, gas, room, expected",
    [
        (75, 25, 2, "ROACH"),
        (50, 25, 2, None),
        (50, 0, 1, "ZERGLING"),
        (100, 25, 1, "ZERGLING"),
        (100, 24, 2, "ZERGLING"),
        (49, 100, 8, None),
        (2000, 500, 0, None),
        (2000, 500, 0.5, None),
    ],
)
def test_afford_a_whole_egg_after_reserved_costs(minerals, gas, room, expected):
    prices = {
        "ROACH": Record(minerals=75, vespene=25),
        "ZERGLING": Record(minerals=50, vespene=0),
    }
    options = trained_units({POOL, WARREN}, {})
    assert choose_larva(options, prices.get, SUPPLY, minerals, gas, room) == expected


def test_restore_observed_tech_only_once_in_prerequisite_order():
    recovery = Recovery()
    assert missing_tech(recovery.seen, set(), set()) == POOL
    assert missing_tech(recovery.seen, {POOL}, set()) is None
    recovery.observe({POOL, WARREN, NEST, DEN, "LAIR", "HATCHERY"})
    recovery.observe(set())
    assert missing_tech(recovery.seen, set(), {POOL}) is None
    assert missing_tech(recovery.seen, {POOL}, set()) == WARREN
    assert missing_tech(recovery.seen, {POOL}, {WARREN}) == NEST
    assert missing_tech(recovery.seen, {POOL, WARREN, NEST}, set()) is None
    for lair in ("LAIR", "HIVE"):
        ready = {POOL, WARREN, NEST, lair}
        assert missing_tech(recovery.seen, ready, set()) == DEN
        assert missing_tech(recovery.seen, ready, {DEN}) is None
        assert missing_tech(recovery.seen, ready | {DEN}, set()) is None


def test_support_limits_include_in_flight_queens_and_exhausted_bases():
    assert not queen_room(0, 0, 0)
    assert queen_room(2, 4, 0) == 1
    assert not queen_room(2, 4, 1)
    assert not queen_room(5, 0, 2)
    assert queen_room(6, 2, 0) == 2
    assert not queen_room(20, 10, 0)
    assert not queen_room(2, 12, 0)
    assert expansion_limit(35, 0) == 3
    assert expansion_limit(35, 1) == 4
    assert expansion_limit(70, 27) == 8


def test_save_for_workers_and_an_expansion_without_permanently_starving_the_army():
    assert not spend_on_army(8, 2, 4000, 0, False)
    assert not spend_on_army(20, 2, 150, 0, True)
    assert spend_on_army(20, 2, 150, 2, True)
    assert not spend_on_army(40, 2, 299, 2, True)
    assert spend_on_army(40, 2, 350, 2, True)
    assert spend_on_army(22, 1, 150, 0, False)
    assert spend_on_army(40, 2, 299, 0, False)


def test_follow_up_never_takes_control_of_the_recorded_wave():
    wave = Record(phase="waiting", jobs=[Record(tag=1, done=23), Record(tag=2, done=None)])
    combat = Record(stopped=False, wave=wave)
    assert reserved_tags(combat) == {1}
    wave.tags = {1, 2}
    for phase in ("rally", "push", "raid", "return"):
        wave.phase = phase
        assert reserved_tags(combat) == {1, 2}
    wave.phase = "off"
    assert not reserved_tags(combat)
    combat.stopped = True
    wave.phase = "return"
    assert not reserved_tags(combat)


class Position(tuple):
    def towards(self, center, distance):
        return Position((self[0] + distance, self[1]))


@pytest.fixture
def ai():
    home = Position((8, 8))
    remote = Position((36, 22))
    worker = Record(tag=7)
    return Record(
        state=Record(game_loop=100),
        can_afford=Mock(return_value=True),
        start_location=home,
        workers=[worker, Record(tag=8)],
        townhalls=Record(ready=[Record(position=home), Record(position=remote)]),
        game_info=Record(map_center=(50, 50)),
        find_placement=AsyncMock(side_effect=lambda kind, near, **kwargs: near),
        has_creep=Mock(return_value=True),
        unit_tags_received_action=set(),
        mediator=Record(
            get_ground_grid=object(),
            select_worker=Mock(return_value=worker),
            is_position_safe=Mock(return_value=True),
            build_with_specific_worker=Mock(return_value=True),
        ),
    )


def test_dangerous_base_uses_safe_alternative_and_logs_only_an_accepted_request(ai):
    recovery = Recovery()
    emit = Mock()
    kind = Record(name=POOL)
    ai.mediator.is_position_safe.side_effect = lambda *, grid, position: position[0] > 25
    assert asyncio.run(recovery.place(ai, kind, emit))
    emit.assert_called_once_with("restore_tech", kind=POOL, actor=7, site=(42, 22))
    assert not recovery.seen
    assert not asyncio.run(recovery.place(ai, kind, emit))
    ai.mediator.build_with_specific_worker.assert_called_once()


def test_blocked_hatchery_tiles_do_not_exclude_a_safe_buildable_site(ai):
    recovery = Recovery()
    occupied = {hall.position for hall in ai.townhalls.ready}
    safe = ai.mediator.is_position_safe
    safe.side_effect = lambda *, grid, position: position not in occupied
    assert asyncio.run(recovery.place(ai, Record(name=POOL), Mock()))
    assert all(call.kwargs["position"] not in occupied for call in safe.call_args_list)


@pytest.mark.parametrize(
    "reason", ["cost", "unsafe", "placement", "creep", "busy", "refused", "last"]
)
def test_failed_rebuild_can_retry_but_never_reports_production(ai, reason):
    recovery = Recovery()
    emit = Mock()
    kind = Record(name=POOL)
    if reason == "cost":
        ai.can_afford.return_value = False
    elif reason == "unsafe":
        ai.mediator.is_position_safe.return_value = False
    elif reason == "placement":
        ai.find_placement.side_effect = lambda *a, **k: None
    elif reason == "creep":
        ai.has_creep.return_value = False
    elif reason == "busy":
        ai.unit_tags_received_action.add(7)
    elif reason == "refused":
        ai.mediator.build_with_specific_worker.return_value = False
    elif reason == "last":
        ai.workers.pop()
    assert not asyncio.run(recovery.place(ai, kind, emit))
    assert not recovery.seen
    emit.assert_not_called()
    if reason == "refused":
        ai.mediator.build_with_specific_worker.return_value = True
        ai.state.game_loop += 60
        assert asyncio.run(recovery.place(ai, kind, emit))
