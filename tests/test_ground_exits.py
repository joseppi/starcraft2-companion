"""Ground exits during a reviewed Protoss opening, without a game client."""

from types import SimpleNamespace as Record

from test_zerg_squads import Tile

from tools.replay_bots.ground_exits import GroundExits


def arena(gap=4):
    # A cliff splits the natural and midfield. A building at its lower end
    # leaves gap - 3 tiles, enough for a point but not necessarily an army.
    width, height = 60, 32
    walk = bytearray(b"\x01" * width * height)
    for y in range(height):
        if not 10 <= y < 10 + gap:
            walk[y * width + 24] = 0
    grid = Record(width=width, height=height, data_numpy=Record(tobytes=lambda: bytes(walk)))
    return Record(
        state=Record(game_loop=1, upgrades=[]),
        game_info=Record(
            pathing_grid=grid, map_center=Tile((54, 17)), start_locations=[Tile((54, 17))]
        ),
        mediator=Record(get_own_nat=Tile((15.5, 12.5)), get_building_tracker_dict={}),
        structures=[],
        start_location=Tile((7.5, 13.5)),
    )


def test_candidate_must_leave_two_tiles_from_natural_through_the_wall():
    site = Tile((24.5, 11.5))
    assert not GroundExits(arena()).allows("CYBERNETICSCORE", site)
    exits = GroundExits(arena(5))
    assert exits.allows("CYBERNETICSCORE", site)
    assert exits.rally()[0] > 24


def test_pending_worker_and_foundation_change_access_even_within_one_frame():
    ai = arena(7)
    exits = GroundExits(ai)
    upper = Tile((24.5, 15.5))
    lower = Tile((24.5, 11.5))
    assert exits.allows("GATEWAY", upper)
    ai.mediator.get_building_tracker_dict[9] = {
        "id": Record(name="GATEWAY"),
        "target": Record(position=lower),
    }
    assert not exits.allows("GATEWAY", upper)
    assert exits.allows("GATEWAY", lower)
    ai.mediator.get_building_tracker_dict.clear()
    ai.structures.append(Record(type_id=Record(name="GATEWAY"), position=lower))
    assert not exits.allows("GATEWAY", upper)
    ai.structures.clear()
    assert exits.allows("GATEWAY", upper)


def test_production_and_warp_tiles_need_an_exit_even_when_the_natural_has_one():
    ai = arena(1)
    ai.mediator.get_own_nat = Tile((34, 15))
    exits = GroundExits(ai)
    assert exits.rally() is not None
    assert not exits.reachable((10, 15))
    assert exits.reachable((36, 15))
    assert not exits.allows("ROBOTICSFACILITY", (15.5, 10.5))
    assert exits.allows("ROBOTICSFACILITY", (38.5, 19.5))
    assert not exits.allows("GATEWAY", (15.5, 10.5))
    ai.state.upgrades.append(Record(name="WARPGATERESEARCH"))
    assert exits.allows("GATEWAY", (15.5, 10.5))
    assert not exits.reachable((15.5, 10.5))


def test_cutting_off_an_existing_producer_is_not_a_legal_candidate():
    ai = arena()
    ai.mediator.get_own_nat = Tile((37, 14))
    ai.structures.append(Record(type_id=Record(name="GATEWAY"), position=Tile((8.5, 18.5))))
    assert not GroundExits(ai).allows("CYBERNETICSCORE", (24.5, 11.5))


def test_blocked_natural_never_reports_a_reachable_exterior_rally():
    exits = GroundExits(arena(1))
    assert exits.rally() is None
    assert not exits.reachable((13.5, 14.5))


def test_gateway_must_preserve_an_open_main_even_if_it_can_spawn_outside():
    ai = arena()
    ai.mediator.get_own_nat = Tile((32, 14))
    exits = GroundExits(ai)
    assert exits.rally() is not None
    assert not exits.allows("GATEWAY", (24.5, 11.5))
    assert exits.allows("GATEWAY", (20.5, 14.5))


def test_diagonal_terrain_survives_but_placements_cannot_create_a_corner_cut():
    ai = arena()
    grid = ai.game_info.pathing_grid
    field = bytearray(grid.width * grid.height)
    # Two basins touch along a diagonal ramp, like the recorded main bases.
    for y in range(grid.height):
        for x in range(grid.width):
            field[y * grid.width + x] = (x <= 21 and y <= 15) or (x >= 21 and y >= 15)
    grid.data_numpy.tobytes = lambda: bytes(field)
    ai.mediator.get_own_nat = Tile((36, 18))
    exits = GroundExits(ai)
    assert exits.reachable(ai.start_location)
    assert not exits.allows("GATEWAY", (22.5, 16.5))
    assert exits.allows("ROBOTICSFACILITY", (15.5, 10.5))
    field[15 * grid.width + 21] = 0
    assert not exits.reachable(ai.start_location)
    # A wider starting corridor cannot be reduced to the diagonal alone.
    field[15 * grid.width + 21] = field[16 * grid.width + 20] = 1
    wider = GroundExits(ai)
    assert wider.reachable(ai.start_location)
    assert not wider.allows("PYLON", (20, 17))


def test_macro_warp_requires_current_power_sight_and_safe_ground():
    ai = arena()
    exits = GroundExits(ai)
    point = Tile((44.5, 23.5))
    ai.units = []
    ai.state.psionic_matrix = Record(covers=lambda p: p == point)
    ai.in_map_bounds = lambda p: True
    ai.is_visible = lambda p: False
    ai.mediator.get_ground_grid = object()
    danger = ai.mediator.get_ground_grid
    exits.prepare_warps()
    ai.mediator.get_ground_grid = object()
    ai.mediator.is_position_safe = lambda grid, position: grid is danger
    assert not exits.reserve_warp(point)
    ai.is_visible = lambda p: True
    assert not exits.reserve_warp(Tile((41.5, 23.5)))
    ai.mediator.is_position_safe = lambda **kwargs: False
    assert not exits.reserve_warp(point)
    ai.mediator.is_position_safe = lambda grid, position: grid is danger
    assert exits.reserve_warp(point)
    assert not exits.reserve_warp(point)
    ai.state.game_loop += 4
    assert not exits.reserve_warp(point)
    ai.mediator.is_position_safe = lambda **kwargs: True
    exits.prepare_warps()
    assert exits.reserve_warp(point)


def test_macro_warp_keeps_exit_and_pending_footprints_clear():
    ai = arena()
    exits = GroundExits(ai)
    ai.in_map_bounds = ai.is_visible = lambda p: True
    ai.state.psionic_matrix = Record(covers=lambda p: True)
    ai.mediator.get_ground_grid = object()
    ai.mediator.is_position_safe = lambda **kwargs: True
    ai.units = []
    exits.prepare_warps()
    exits.refresh()
    row = min(y for x, y in exits.protected if x == 24)
    assert not exits.reserve_warp(Tile((24.5, row + 0.5)))
    point = Tile((44.5, 23.5))
    ai.mediator.get_building_tracker_dict[1] = {
        "id": Record(name="PYLON"),
        "target": Record(position=Tile((46, 24))),
    }
    assert exits.reachable(point)
    assert not exits.reserve_warp(point)
    ai.mediator.get_building_tracker_dict.clear()
    ai.units = [Record(position=point, radius=0.625, is_flying=False)]
    assert not exits.reserve_warp(point)
    ai.units.clear()
    assert exits.reserve_warp(point)
    assert not exits.reserve_warp(Tile((45.5, 23.5)))
    assert exits.reserve_warp(Tile((46.5, 23.5)))


def test_isolated_center_uses_connected_field_and_caches_flood(monkeypatch):
    from tools.replay_bots import ground_exits

    ai = arena()
    grid = ai.game_info.pathing_grid
    walk = bytearray(grid.data_numpy.tobytes())
    grid.data_numpy.tobytes = lambda: bytes(walk)
    ai.game_info.map_center = Tile((36, 24))
    for y in range(20, 29):
        for x in range(32, 41):
            if x in (32, 40) or y in (20, 28):
                walk[y * grid.width + x] = 0

    exits = GroundExits(ai)
    assert exits.reachable((45, 12))
    assert not exits.reachable(ai.game_info.map_center)
    assert exits.rally() is not None
    original = ground_exits.routes
    calls = []

    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(ground_exits, "routes", counted)
    for _ in range(32):
        assert exits.reachable((45, 12))
    assert not calls
    for y in range(10, 14):
        walk[y * grid.width + 24] = 0
    assert not exits.reachable((45, 12))
    assert exits.rally() is None
    assert not exits.allows("ROBOTICSFACILITY", (45.5, 12.5))
    for y in range(10, 14):
        walk[y * grid.width + 24] = 1
    assert exits.reachable((45, 12))


def test_unresolved_field_does_not_authorize_an_island():
    ai = arena()
    ai.game_info.start_locations = []
    exits = GroundExits(ai)
    assert not exits.reachable((45, 12))
    assert exits.rally() is None


def test_pending_on_fixed_field_cannot_move_the_exit_reference():
    ai = arena()
    exits = GroundExits(ai)
    exits.refresh()
    field = exits.field
    assert exits.reachable(field)
    ai.mediator.get_building_tracker_dict[9] = {
        "id": Record(name="PYLON"),
        "target": Record(position=field),
    }
    assert not exits.reachable((45, 12))
    assert exits.field == field
    ai.mediator.get_building_tracker_dict.clear()
    assert exits.reachable(field)
