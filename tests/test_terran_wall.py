"""Ramp defence decisions on synthetic participant observations, without SC2 or Ares."""

from types import SimpleNamespace as Record

import pytest

from companion.opponents.tracker import FPS
from tools.replay_bots.dependencies import dependencies
from tools.replay_bots.terran_wall import RampWall


def depot(tag, site, *, raised=False, ready=True):
    return Record(
        tag=tag,
        position=site,
        type_id=Record(name="SUPPLYDEPOT" if raised else "SUPPLYDEPOTLOWERED"),
        is_ready=ready,
        is_idle=True,
        is_transforming=False,
    )


def enemy(site, name="ZERGLING", **changes):
    unit = Record(
        position=site,
        type_id=Record(name=name),
        is_visible=True,
        is_memory=False,
        is_snapshot=False,
        is_blip=False,
        is_structure=False,
        is_flying=False,
        is_hallucination=False,
        can_be_attacked=True,
        can_attack_ground=True,
    )
    vars(unit).update(changes)
    return unit


@pytest.mark.parametrize("direction", [-1, 1])
def test_close_both_corners_for_one_visible_bane_then_reopen_after_clearance(direction):
    first = (40, 50)
    second = (40 + 3 * direction, 50 + 3 * direction)
    wall = RampWall(Record(corner_depots={first, second}))
    depots = [depot(1, first), depot(2, second), depot(3, (40, 55))]
    # Banelings need not have an ordinary ground weapon. Only one corner is close.
    threat = enemy((40 - 11 * direction, 50), "BANELING", can_attack_ground=False)
    assert wall.orders(100, depots, [threat]) == [(depots[0], True), (depots[1], True)]
    for building in depots[:2]:
        building.type_id.name = "SUPPLYDEPOT"
    assert wall.orders(104, depots, [threat]) == []
    threat.is_memory = True
    clear = 104 + round(4 * FPS)
    assert wall.orders(clear - 1, depots, [threat]) == []
    assert wall.orders(clear, depots, [threat]) == [(depots[0], False), (depots[1], False)]
    assert wall.orders(clear + 4, depots, []) == []


@pytest.mark.parametrize(
    "flags",
    [
        {"is_flying": True},
        {"is_visible": False},
        {"is_memory": True},
        {"is_snapshot": True},
        {"is_blip": True},
        {"is_structure": True},
        {"is_hallucination": True},
        {"can_be_attacked": False},
        {"can_attack_ground": False},
    ],
)
def test_ignore_hidden_or_ineligible_contacts_and_distant_ground_units(flags):
    site = (30, 30)
    wall = RampWall(Record(corner_depots={site, (33, 33)}))
    contacts = [enemy(site, **flags), enemy((70, 70))]
    assert wall.orders(100, [depot(1, site)], contacts) == []
    raised = depot(1, site, raised=True)
    assert wall.orders(104, [raised], []) == [(raised, False)]


def test_blocked_raise_retries_are_per_depot_and_a_rebuild_has_its_own_tag():
    sites = [(10, 10), (13, 13)]
    wall = RampWall(Record(corner_depots=sites))
    blocked = depot(1, sites[0])
    ready = depot(2, sites[1], raised=True)
    enemies = [enemy((15, 15))]
    # Keep one observed Depot down despite repeated requests, at game step four.
    issued = []
    for loop in range(100, 201, 4):
        for building, raise_it in wall.orders(loop, [blocked, ready], enemies):
            assert building is blocked and raise_it
            issued.append(loop)
    assert issued == [100, 124, 148, 172, 196]
    replacement = depot(3, sites[0], ready=False)
    assert wall.orders(204, [replacement, ready], enemies) == []
    replacement.is_ready = True
    assert wall.orders(208, [replacement, ready], enemies) == [(replacement, True)]
    replacement.is_transforming = True
    assert wall.orders(240, [replacement, ready], enemies) == []
    replacement.is_transforming = False
    replacement.is_idle = False
    assert wall.orders(244, [replacement, ready], enemies) == []


@pytest.mark.parametrize("direction", [-1, 1])
def test_match_shifted_wall_corners_but_never_neighboring_supply(direction):
    wall = RampWall(Record(corner_depots={(20, 20), (23, 23)}))
    left = depot(1, (20 + direction, 20 - direction))
    right = depot(2, (23 + direction, 23 - direction))
    extra = depot(3, (20 - 2 * direction, 20 + 2 * direction))
    orders = wall.orders(100, [left, right, extra], [enemy((21, 21))])
    assert orders == [(left, True), (right, True)]


def test_ambiguous_corner_is_skipped_and_an_unfinished_exact_match_keeps_its_place():
    wall = RampWall(Record(corner_depots={(10, 10), (13, 13)}))
    left = depot(1, (9, 10))
    right = depot(2, (11, 10))
    exact = depot(3, (13, 13), ready=False)
    shifted = depot(4, (13, 12))
    enemies = [enemy((10, 10))]
    assert not wall.orders(100, [left, right, shifted, exact], enemies)
    exact.is_ready = True
    assert wall.orders(104, [right, left, shifted, exact], enemies) == [(exact, True)]


@pytest.mark.parametrize("ramp", [None, Record(corner_depots=set())])
def test_missing_geometry_leaves_the_ramp_open(ramp):
    wall = RampWall(ramp)
    raised = depot(1, (10, 10), raised=True)
    lowered = depot(2, (13, 13))
    assert wall.orders(100, [raised, lowered], [enemy((10, 10))]) == [(raised, False)]


def test_wall_commands_leave_barracks_and_its_prerequisite_alone():
    wall = RampWall(Record(corner_depots={(10, 10), (13, 13)}))
    corner = depot(1, (10, 10))
    outside = depot(2, (10, 15), raised=True)
    flying = Record(tag=3, type_id=Record(name="BARRACKSFLYING"), is_ready=True)
    jobs = [Record(kind="BARRACKS", op="build", done=None)]
    assert not dependencies(jobs, [corner], 0, {})
    assert wall.orders(100, [corner, outside, flying], [enemy((13, 13))]) == [
        (corner, True),
        (outside, False),
    ]
    corner.type_id.name = "SUPPLYDEPOT"
    assert not dependencies(jobs, [corner], 0, {})
    assert dependencies(jobs, [], 0, {}) == {"SUPPLYDEPOT"}
