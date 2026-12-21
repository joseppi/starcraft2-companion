"""Ground exits for freely placed Terran production and its future add-ons."""

from types import SimpleNamespace

import pytest
from test_replay_production import Match, Point

from companion.opponents.production_lanes import ProductionLanes, footprint
from tools.replay_bots.production_sites import arriving_builder, terran_lanes


@pytest.mark.parametrize("kind", ["BARRACKS", "FACTORY", "STARPORT"])
def test_room_for_future_addon_and_two_tiles_between_facilities(kind):
    layout = ProductionLanes([("FACTORY", (10.5, 10.5))])
    assert not layout.allows(kind, (16.5, 10.5))
    assert not layout.allows(kind, (10.5, 14.5))
    assert layout.allows(kind, (17.5, 10.5))
    assert layout.allows(kind, (10.5, 15.5))
    assert not layout.allows("ENGINEERINGBAY", (15.5, 10.5))


def test_do_not_seal_existing_exit_or_accept_a_one_tile_choke():
    site = (8.5, 9.5)

    def board(gap):
        return lambda p: 0 <= p[0] < 32 and 0 <= p[1] < 20 and (p[0] != 16 or 9 <= p[1] < 9 + gap)

    for gap in (0, 1, 2):
        lanes = ProductionLanes([], board(gap), (25, 10))
        assert lanes.allows("FACTORY", site) == (gap == 2)
    lanes = ProductionLanes([("FACTORY", site)], board(2), (25, 10))
    assert not lanes.allows("SUPPLYDEPOT", (17, 10))
    assert lanes.allows("SUPPLYDEPOT", (17, 16))
    assert set(lanes.route(site)).isdisjoint(footprint("FACTORY", site))


def test_assigned_foundations_count_but_departed_producers_do_not():
    ai = Match()
    first = Point((31.5, 20.5))
    other = Point((37.5, 20.5))
    ai.add("FACTORYFLYING", position=first, is_flying=True)
    assert terran_lanes(ai).allows("BARRACKS", other)
    ai.mediator.get_building_tracker_dict[9] = {"id": ai.U.FACTORY, "target": first}
    assert not terran_lanes(ai).allows("BARRACKS", other)
    ai.mediator.request_building_placement = lambda **kw: other
    chosen = next(ai.production.sites.candidates("BARRACKS", None, False))
    assert chosen != other and terran_lanes(ai).allows("BARRACKS", chosen)


@pytest.mark.parametrize("kind", ["SUPPLYDEPOT", "BARRACKS"])
def test_arriving_builder_can_revalidate_only_its_own_reservation(kind):
    ai = Match()
    site = Point((31, 31) if kind == "SUPPLYDEPOT" else (31.5, 31.5))
    scv = ai.add("SCV", structure=False, position=site)
    jobs = ai.mediator.get_building_tracker_dict
    jobs[scv.tag] = {"id": ai.U[kind], "target": site}

    def recheck(point=site, building=kind):
        tag = arriving_builder(ai, ai.U[building], point)
        return terran_lanes(ai, arriving=tag).allows(building, point)

    assert not terran_lanes(ai).allows(kind, site)
    assert recheck()
    assert not recheck(Point(tuple(site)))
    assert not recheck(building="FACTORY")
    scv.position = Point((28, 31))
    assert not recheck()
    scv.position = site
    jobs[999] = dict(jobs[scv.tag])
    assert not recheck()
    del jobs[999]
    ai.add(kind, position=site, is_ready=False)
    assert not recheck()


def test_builder_recheck_keeps_another_producers_addon_and_exit_clear():
    ai = Match()
    site = Point((31, 31))
    scv = ai.add("SCV", structure=False, position=site)
    jobs = ai.mediator.get_building_tracker_dict
    jobs[scv.tag] = {"id": ai.U.SUPPLYDEPOT, "target": site}
    jobs[999] = {"id": ai.U.BARRACKS, "target": Point((28.5, 31.5))}
    tag = arriving_builder(ai, ai.U.SUPPLYDEPOT, site)
    assert tag == scv.tag
    lanes = terran_lanes(ai, arriving=tag)
    assert not lanes.allows("SUPPLYDEPOT", site)


def test_fallbacks_and_same_frame_retarget_do_not_reuse_an_old_arrival():
    ai = Match()
    site = Point((31, 31))
    scv = ai.add("SCV", structure=False, position=site)
    jobs = ai.mediator.get_building_tracker_dict
    jobs[scv.tag] = {"id": ai.U.SUPPLYDEPOT, "target": site}
    assert arriving_builder(ai, ai.U.SUPPLYDEPOT, site) == scv.tag
    replacement = Point((32, 31))
    assert arriving_builder(ai, ai.U.SUPPLYDEPOT, replacement) is None
    jobs[scv.tag]["target"] = replacement
    assert arriving_builder(ai, ai.U.SUPPLYDEPOT, site) is None
    assert arriving_builder(ai, ai.U.SUPPLYDEPOT, replacement) == scv.tag


def test_use_connected_rally_even_when_diagonal_ramp_center_is_isolated():
    class Grid:
        width = height = 48

        def __getitem__(self, point):
            x, y = point
            return x < 31 or (x in (34, 35) and y in (34, 35))

    ai = Match()
    ai.game_info = SimpleNamespace(pathing_grid=Grid())
    ai.adaptive = SimpleNamespace(sites=SimpleNamespace(ramp=(35, 35), rally=(25, 26)))
    layout = terran_lanes(ai)
    assert not layout.allows("FACTORY", (13.5, 25.5))  # too close to the Command Center
    assert layout.allows("FACTORY", (12.5, 25.5))
