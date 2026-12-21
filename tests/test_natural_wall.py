"""Private natural-wall decisions from synthetic observations, without a game worker."""

from types import SimpleNamespace as Record

import pytest
from test_terran_wall import depot, enemy

from tools.replay_bots.dependencies import dependencies
from tools.replay_bots.terran_wall import NaturalWall, RampWall


@pytest.mark.parametrize(
    "own, opposite, approach, site, direction",
    [
        ((20, 30), (100, 90), (29.6, 37.2), (34, 38), 1),
        ((100, 90), (20, 30), (90.4, 82.8), (86, 82), -1),
    ],
)
def test_project_from_either_natural_but_measure_threats_from_the_depot(
    own, opposite, approach, site, direction
):
    wall = NaturalWall(own, opposite)
    assert wall.approach == pytest.approx(approach)
    gate = depot(7, site)
    buildings = [depot(2, own), gate]
    x, y = site
    bane = enemy((x + direction * 12.01, y), "BANELING", can_attack_ground=False)
    assert not wall.orders(80, buildings, [bane])
    assert wall.sites == (site,) and wall.wall_tags == {gate.tag}
    bane.position = (x + direction * 12, y)
    bane.is_memory = True
    assert not wall.orders(84, buildings, [bane])
    bane.is_memory = False
    assert wall.orders(88, buildings[::-1], [bane]) == [(gate, True)]


@pytest.mark.parametrize(
    "anchors",
    [
        (None, (80, 20)),
        ((20, 20), None),
        ((20, 20), (20, 20)),
        ((20, 20), (80,)),
        ((20, 20), (float("nan"), 20)),
    ],
)
def test_invalid_naturals_leave_ordinary_lowering_intact(anchors):
    wall = NaturalWall(*anchors)
    raised = depot(1, (32, 20), raised=True)
    other = depot(2, (33, 20))
    assert wall.approach is None
    assert wall.orders(100, [raised, other], [enemy(raised.position)]) == [(raised, False)]
    assert not wall.wall_tags


def test_select_only_one_ready_depot_and_recheck_after_loss_or_rebuild():
    wall = NaturalWall((20, 20), (80, 20))
    edge = depot(8, (38, 20))
    exact = depot(2, (32, 20), ready=False)
    outside = depot(3, (38.01, 20))
    contacts = [enemy(exact.position)]
    assert not wall.orders(80, [outside, exact], contacts)
    assert not wall.wall_tags
    assert wall.orders(84, [outside, exact, edge], contacts) == [(edge, True)]
    exact.is_ready = True
    # Even an exact match cannot resolve two ready candidates inside the circle.
    assert not wall.orders(88, [edge, exact], contacts)
    assert not wall.wall_tags and not wall.sites
    assert not wall.orders(92, [], contacts)
    replacement = depot(9, edge.position)
    assert wall.orders(96, [replacement], contacts) == [(replacement, True)]
    assert wall.wall_tags == {replacement.tag}


def test_report_observed_transitions_only_and_do_not_transfer_the_hold():
    events = []

    def emit(event, **details):
        assert event == "natural_wall"
        events.append((details["tag"], details["site"], details["raised"]))

    wall = NaturalWall((20, 20), (80, 20), emit=emit)
    site = (33, 22)
    gate = depot(7, site)
    assert wall.orders(100, [gate], [enemy(site)]) == [(gate, True)]
    assert not wall.orders(104, [gate], [])
    assert events == [(7, site, False)]
    gate.type_id.name = "SUPPLYDEPOT"
    assert not wall.orders(108, [gate], [])
    assert not wall.orders(112, [], [])
    assert not wall.orders(116, [], [])
    assert not wall.orders(120, [depot(8, site)], [])
    assert events[1:] == [(7, site, True), (None, None, None), (8, site, False)]


def test_busy_and_blocked_depot_retries_then_reopens_after_last_visible_contact():
    wall = NaturalWall((20, 20), (80, 20))
    gate = depot(1, (32, 20))
    threat = enemy((35, 20))
    gate.is_idle = False
    assert not wall.orders(92, [gate], [threat])
    gate.is_idle = True
    gate.is_transforming = True
    assert not wall.orders(96, [gate], [threat])
    gate.is_transforming = False
    issued = []
    for loop in range(100, 221, 4):
        threat.is_visible = loop <= 124
        issued.extend((loop, order) for order in wall.orders(loop, [gate], [threat]))
        if loop == 124:
            # The first raise was blocked. Only the retry took effect.
            gate.type_id.name = "SUPPLYDEPOT"
    assert issued == [(100, (gate, True)), (124, (gate, True)), (216, (gate, False))]


def test_natural_and_ramp_choose_different_depots_and_leave_swap_prerequisites_intact():
    natural = NaturalWall((20, 20), (80, 20))
    gate = depot(1, (32, 20))
    corners = [depot(2, (24, 16)), depot(3, (24, 19))]
    ramp = RampWall(Record(corner_depots={d.position for d in corners}))
    flying = [
        Record(tag=i, type_id=Record(name=kind), is_ready=True, position=gate.position)
        for i, kind in enumerate(("BARRACKSFLYING", "FACTORYFLYING"), 4)
    ]
    buildings = [gate, *corners, *flying]
    contacts = [enemy((28, 20))]
    assert natural.orders(100, buildings, contacts) == [(gate, True)]
    assert ramp.orders(100, buildings, contacts) == [(d, True) for d in corners]
    jobs = [Record(kind=k, op="build", done=None) for k in ("BARRACKS", "FACTORY", "STARPORT")]
    assert not dependencies(jobs, [gate, *flying], 0, {})
    gate.type_id.name = "SUPPLYDEPOT"
    assert not dependencies(jobs, [gate, *flying], 0, {})
    assert dependencies(jobs, flying, 0, {}) == {"SUPPLYDEPOT"}
