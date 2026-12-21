"""An open pad must have a body exit and preserve the trip to the field."""

import pytest

from companion.opponents.production_lanes import footprint, passage
from companion.opponents.terrain import cells
from tools.replay_bots.ground_exits import edge
from tools.replay_bots.production_layout import FieldGrid, ProductionLayout, resources, swept

HOME = (9.5, 23.5)
NAT = (24.5, 22.5)
FAR = (116.5, 23.5)
HALLS = [HOME, NAT]
BODIES = [("COMMANDCENTER", hall) for hall in HALLS]


@pytest.fixture
def grid():
    return FieldGrid(bytes([1]) * (128 * 48), 128, 48, set(), HOME, FAR, NAT, [*HALLS, FAR])


def test_exterior_landmarks_do_not_snap_across_an_obstruction(grid):
    layout = ProductionLayout(grid, HALLS, BODIES)
    assert layout.rally[0] == grid.rally
    assert layout.rally[-1] == grid.field
    assert set(layout.approaches) == set(HALLS)
    after = ProductionLayout(grid, HALLS, [*BODIES, ("SUPPLYDEPOT", grid.field)])
    assert not after.parent
    assert after.missing == set(HALLS)
    assert not after.allows("BARRACKS", (14.5, 13.5))


def test_new_construction_cannot_create_a_terrain_shortcut(grid):
    walk = bytearray(grid.walk)
    for y in range(grid.height):
        walk[y * grid.width + 31] = 0
    layout = ProductionLayout(grid, HALLS, BODIES, current=walk)
    assert not layout.approaches
    assert not layout.allows("BARRACKS", (13.5, 14.5), compact=True)


def test_diagonal_sweep_excludes_pending_corner():
    tiles = set(swept([(3, 3), (4, 4)]))
    assert tiles == set(cells((3.5, 3.5), 3))
    assert (2, 4) not in set(passage(3, 3)) | set(passage(4, 4))
    walk = bytearray(64)
    for x, y in set(passage(3, 3)) | set(passage(4, 4)):
        walk[y * 8 + x] = 1
    grid = FieldGrid(walk, 8, 8, set(), (3, 3), None, (4, 4), [])
    assert (4, 4) in grid.flood((3, 3), ())
    assert (4, 4) not in grid.flood((3, 3), (), strict=True)
    assert (4, 4) not in grid.flood((3, 3), {(2, 4)})


def test_pending_pad_and_body_route_survive_compact_fallback(grid):
    layout = ProductionLayout(grid, HALLS, BODIES)
    site = (16.5, 13.5)
    assert layout.allows("FACTORY", site, reserve=True)
    assert not layout.allows("SUPPLYDEPOT", (19, 13), compact=True)
    trail = layout.doors[site]
    assert trail[0] in edge(site)
    assert trail[-1] == grid.field
    assert set(footprint("FACTORY", site)).isdisjoint(swept(trail))
    assert not layout.allows("PYLON", trail[1], compact=True)
    assert not layout.allows("FACTORY", site, compact=True)
    assert not layout.allows("SUPPLYDEPOT", (14, 13))
    assert layout.allows("SUPPLYDEPOT", (14, 13), compact=True)


def test_disconnected_producer_cannot_reserve_a_door(grid):
    walk = bytearray(grid.walk)
    for x in range(32):
        walk[17 * grid.width + x] = 0
    for y in range(18):
        walk[y * grid.width + 31] = 0
    layout = ProductionLayout(grid, HALLS, BODIES, current=walk)
    assert layout.rally and layout.approaches
    for kind in ("BARRACKS", "FACTORY", "GATEWAY", "ROBOTICSFACILITY"):
        assert not layout.allows(kind, (15.5, 10.5), compact=True, reserve=True)
    assert not layout.doors


def test_resource_rectangles_and_supplied_reservations(grid):
    tiles = resources([(12, 12.5)], [(17.5, 10.5)])
    assert tiles == {(11, 12), (12, 12)} | set(cells((17.5, 10.5), 3))
    layout = ProductionLayout(grid, HALLS, BODIES, protected=tiles)
    assert not layout.allows("BARRACKS", (14.5, 11.5), compact=True)
