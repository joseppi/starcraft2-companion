"""Local pad repairs must preserve exits and scripted production swaps."""

from types import SimpleNamespace as Record

import pytest

from companion.opponents.production_lanes import ProductionLanes
from tools.replay_bots.production_sites import reactor_partner, swap_reservations
from tools.replay_bots.schedule import (
    Order,
    blocks_landing,
    first_lifts,
    future_pads,
    incoming_pads,
)


def layout():
    build = Record(op="build", tag=1, site=(33.5, 20.5), start=1000)
    land = Record(
        op="land",
        kind="FACTORY",
        producer=2,
        site=(30.5, 20.5),
        target=None,
        start=1240,
        done=None,
    )
    addon = Record(op="addon", site=land.site, start=1430)
    return build, land, addon


def test_reserve_before_worker_travel_even_outside_imminent_window():
    build, land, addon = layout()
    orders = [build, land, addon]
    assert not list(incoming_pads(build, orders, 920))
    assert list(future_pads(build, orders, first_lifts(orders))) == [
        (land.site, 1.5),
        ((33, 20), 1),
    ]
    build.site = (27.5, 20.5)
    assert not blocks_landing(
        build.site, False, list(future_pads(build, orders, first_lifts(orders)))
    )


def test_swaps_vacated_pads_and_unrelated_landings():
    build, land, addon = layout()
    assert list(future_pads(build, [land], {})) == [(land.site, 1.5)]
    orders = [build, land, addon]
    departure = Record(
        op="land",
        producer=1,
        kind="BARRACKS",
        site=(50.5, 50.5),
        target=None,
        start=1210,
        done=None,
    )
    orders.append(departure)
    assert not list(future_pads(build, orders, first_lifts(orders)))
    departure.start = 1400
    assert list(future_pads(build, orders, first_lifts(orders)))
    land.done = 1430
    assert not list(future_pads(build, orders, first_lifts(orders)))
    land.done = None
    build.site = land.site
    assert not list(future_pads(build, orders, first_lifts(orders)))


def test_shared_clearance_requires_real_exits_and_distinct_footprints():
    buildings = [("FACTORY", (10.5, 10.5))]
    site = (16.5, 10.5)
    assert not ProductionLanes(buildings).allows("BARRACKS", site, compact=True)
    lanes = ProductionLanes(buildings, lambda p: 0 <= min(p) and max(p) < 32, (14, 21))
    assert not lanes.allows("BARRACKS", site)
    assert lanes.allows("BARRACKS", site, compact=True)
    assert not lanes.allows("BARRACKS", (14.5, 10.5), compact=True)
    assert not lanes.allows("BARRACKS", (13.5, 20.5), compact=True)
    assert not lanes.allows("SUPPLYDEPOT", (25, 25), compact=True)


@pytest.mark.parametrize("gap", [0, 1, 2])
def test_compact_never_accepts_a_sealed_or_single_tile_exit(gap):
    def board(p):
        return 0 <= p[0] < 32 and 0 <= p[1] < 20 and (p[0] != 16 or 9 <= p[1] < 9 + gap)

    lanes = ProductionLanes([], board, (25, 10))
    assert lanes.allows("BARRACKS", (8.5, 9.5), compact=True) == (gap == 2)


def test_shifted_site_must_clear_distant_future_pad_and_body():
    build, land, addon = layout()
    build.site = (31.5, 23.5)
    future = list(future_pads(build, [land, addon], {}))
    assert not blocks_landing(build.site, False, future)
    # A two-tile diagonal shift now covers the pad, even though the recorded
    # center was clear. A second fallback can collide with the landing itself.
    assert blocks_landing((33.5, 21.5), False, future)
    assert blocks_landing((29.5, 21.5), False, future)
    assert not blocks_landing((35.5, 21.5), False, future)
    assert not blocks_landing((27.5, 20.5), False, future)
    assert blocks_landing((27.5, 20.5), True, future)


def test_shifted_depot_respects_later_swap_and_addon_without_extra_clearance():
    build, land, addon = layout()
    build.kind = "SUPPLYDEPOT"
    build.site = (33, 23)
    orders = [build, land, addon]
    future = list(future_pads(build, orders, first_lifts(orders)))
    assert not list(incoming_pads(build, orders, 900))
    assert blocks_landing((33, 21), False, future, half_size=1)
    assert blocks_landing((32, 22), False, future, half_size=1)
    assert not blocks_landing((35, 21), False, future, half_size=1)

    land.target = (32.5, 20.5)
    moved = list(future_pads(build, orders, first_lifts(orders)))
    assert blocks_landing((35, 21), False, moved, half_size=1)
    assert not blocks_landing((37, 21), False, moved, half_size=1)


def reactor_swap():
    lab_site = (23.5, 20.5)
    site = (20.5, 20.5)
    lab = Order(
        1, "addon", "FACTORYTECHLAB", 100, 200, 8, 1, lab_site, done=200, actual=8, target=lab_site
    )
    factory = Order(2, "land", "FACTORY", 300, 400, 1, 1, site, issued=310, actor=1, target=site)
    barracks = Order(
        3, "land", "BARRACKS", 320, 420, 2, 2, lab_site, issued=305, actor=2, target=lab_site
    )
    reactor = Order(4, "addon", "FACTORYREACTOR", 520, 600, 9, 1, site)
    return [lab, factory, barracks, reactor]


def test_only_the_proven_swap_can_move_the_factory():
    orders = reactor_swap()
    lab, factory, barracks, reactor = orders
    live = {1, 2, 8}
    assert reactor_partner(factory, orders, live) is barracks
    assert reactor_partner(factory, orders, live - {8}) is None
    assert reactor_partner(factory, orders, live - {2}) is None
    assert reactor_partner(factory, orders[:-1], live) is None
    for order, key, value in [
        (reactor, "producer", 19),
        (reactor, "issued", 500),
        (lab, "site", factory.site),
        (lab, "target", (21.5, 10.5)),
        (barracks, "issued", None),
        (barracks, "target", (21.5, 20.5)),
    ]:
        old = getattr(order, key)
        setattr(order, key, value)
        assert reactor_partner(factory, orders, live) is None
        setattr(order, key, old)
    orders.append(Order(5, "land", "STARPORT", 710, 790, 12, 12, factory.site))
    assert reactor_partner(factory, orders, live) is None


def test_pending_starport_inherits_the_moved_lab_in_both_lane_and_pad_checks():
    orders = reactor_swap()
    _, factory, barracks, _ = orders
    source, moved = (20.5, 14.5), (20.5, 16.5)
    lab = Order(
        5,
        "addon",
        "BARRACKSTECHLAB",
        110,
        190,
        20,
        19,
        source,
        issued=110,
        done=190,
        target=moved,
        actual=20,
    )
    land = Order(6, "land", "STARPORT", 700, 780, 17, 17, source)
    orders.extend([lab, land])
    planned, reserved = swap_reservations(factory, barracks, orders, lambda o: False)
    assert ("STARPORT", moved) in planned
    assert (moved, 1.5) in reserved
    assert blocks_landing((18.5, 18.5), True, reserved)
    assert not blocks_landing((18.5, 18.5), True, [(source, 1.5)])
    land.target = (31.5, 14.5)
    planned, reserved = swap_reservations(factory, barracks, orders, lambda o: o is land)
    assert ("STARPORT", land.target) in planned
    assert ((34, 14), 1) in reserved
    land.site = land.target = None
    assert swap_reservations(factory, barracks, orders, lambda o: False) is None
