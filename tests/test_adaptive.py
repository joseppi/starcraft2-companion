"""Adaptive preflight and worker binding. No game, subprocess or live network."""

import json
from contextlib import contextmanager, nullcontext
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from math import dist
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from companion.opponents import starts
from companion.opponents.adaptive import Adaptation, branch, checksum
from companion.opponents.anchors import Blueprint, blueprint
from companion.opponents.atlas import grids, read_terrain
from companion.opponents.sites import Allocator, destinations, estimated_power, pad, shape
from companion.opponents.terrain import Base, Terrain, cells
from companion.opponents.tickets import validate
from companion.opponents.tracker import FPS
from companion.opponents.zerg import Goal
from companion.play import bot_pipe, replay_match
from companion.play.client import RACES, sc
from tools.queenbot_opening import Job
from tools.replay_bots import map_audit
from tools.replay_bots.adapt import Assignment, activate, observed_terrain
from tools.replay_bots.dependencies import replacements
from tools.replay_bots.map_audit import check, inspect_sites
from tools.replay_bots.schedule import Order

HOME, AWAY = (12.5, 12.5), (99.5, 75.5)
NAT, THIRD = (36.5, 14.5), (23.5, 37.5)
ORIGIN, TARGET, CONTROLLER = "a" * 64, "b" * 64, "c" * 64


def resource_arc(pos):
    x, y = pos
    side = -1 if y < 44 else 1
    return Base(
        pos,
        tuple((x + offset - 0.5, y + 7 * side) for offset in range(-6, 9, 2)),
        ((x - 7, y + 3 * side), (x + 7, y + 3 * side)),
    )


@pytest.fixture
def board():
    bases = [HOME, NAT, THIRD, (75.5, 73.5), (88.5, 50.5), AWAY]
    sites = tuple(map(resource_arc, bases))
    w, h = 112, 88
    ground = bytearray([1] * (w * h))
    minerals = tuple(q for b in sites for q in b.minerals)
    gas = tuple(q for b in sites for q in b.gas)
    for p in minerals + gas:
        for x, y in cells(p, 3 if p in gas else 2, 3 if p in gas else 1):
            ground[y * w + x] = 0
    return Terrain(
        w,
        h,
        bytes(ground),
        bytes(ground),
        (128,) * (w * h),
        (HOME, AWAY),
        sites,
        ((24, 13), (87, 74)),
        minerals,
        gas,
    )


def script(race, sites):
    return {
        "race": race,
        "style": "Standard",
        "map_sha256": ORIGIN,
        "map_name": "Source LE",
        "origin": HOME,
        "other": AWAY,
        "goals": [
            {
                "kind": k,
                "site": xy,
                "count": 1,
                "start": i * 420,
                "end": i * 420 + 400,
                **({"op": op[0] if op else "build"} if race != "Zerg" else {}),
            }
            for i, (k, xy, *op) in enumerate(sites, 1)
        ],
    }


def terran():
    return script(
        "Terran",
        [
            ("SUPPLYDEPOT", (23, 12)),
            ("BARRACKS", (22.5, 15.5)),
            ("REFINERY", (5.5, 9.5)),
            ("COMMANDCENTER", (14.5, 19.5)),
            ("FACTORY", (18.5, 19.5)),
            ("BARRACKSREACTOR", (22.5, 15.5), "addon"),
            ("FACTORY", (22.5, 15.5), "land"),
            ("BARRACKS", (18.5, 19.5), "land"),
            ("ORBITALCOMMAND", NAT, "land"),
            ("MARINE", None, "train"),
        ],
    )


def adaptation(plan, board, target=TARGET):
    pattern = blueprint(plan, board)
    layouts = {
        branch(checksum(plan), target, point, CONTROLLER): Allocator(
            plan, pattern, board, point
        ).allocate()
        for point in board.starts
    }
    return Adaptation(checksum(plan), target, "Test LE", CONTROLLER, pattern, layouts)


def test_archive_requires_exact_bytes_and_actual_grids():
    with pytest.raises(ValueError, match="missing"):
        read_terrain(TARGET, None)
    with pytest.raises(ValueError, match="changed"):
        read_terrain(TARGET, b"wrong")
    levels = [128] * 100
    levels[65] = 192
    levels[23] = 136
    paint = bytearray(100)
    paint[42] = 1
    walk, build = grids(10, 10, (1, 1, 9, 9), levels, paint)
    assert walk[23] and not build[23]
    assert not walk[42] and not walk[65] and not walk[64]
    assert walk[34] and build[34] and not build[0]


def test_bases_require_an_accessible_tile_and_connected_starts(board):
    assert board.sides[HOME].ramp == (24, 13)
    for start, side in board.sides.items():
        assert side.home.center == start
        assert side.natural != side.third
        assert board.walkable(side.rally)
        assert all(board.walkable(q) for q in side.route)
    assert board.sides[HOME].natural.center == NAT
    closed = bytearray(board.walk)
    for row in range(board.height):
        closed[row * board.width + 54] = 0
    with pytest.raises(ValueError, match="ground route"):
        replace(board, walk=bytes(closed)).sector(HOME)
    with pytest.raises(ValueError, match="two known"):
        replace(board, starts=(HOME, HOME))
    with pytest.raises(ValueError, match="known spawn"):
        board.sector((0, 0))
    with pytest.raises(ValueError, match="third"):
        replace(board, bases=(board.bases[0], board.bases[1], board.bases[-1])).sector(HOME)
    assert replace(board, ramps=()).sides[HOME].ramp is None


@pytest.mark.parametrize("start", (HOME, AWAY))
def test_lift_at_home_then_land_at_natural_and_share_right_hand_pads(board, start):
    plan = terran()
    a = blueprint(plan, board)
    assert a == Blueprint.load(json.loads(json.dumps(a.payload())))
    assert a.anchors[0].role == "ramp"
    assert a.anchors[3].role == "macro" and a.anchors[8].role == "town"
    assert a.anchors[1].shared is None and a.anchors[5].shared == 1
    alloc = Allocator(plan, a, board, start)
    sites = alloc.allocate()
    side = board.sides[start]
    assert sites.tiles[2] in side.home.gas
    assert sites.tiles[8] == side.natural.center
    assert sites.tiles[3] != sites.tiles[8]
    assert sites.tiles[1] == sites.tiles[5] == sites.tiles[6]
    assert sites.tiles[4] == sites.tiles[7]
    left, right = sites.tiles[1], sites.tiles[4]
    assert set(shape(left, 3, True)).isdisjoint(shape(right, 3, True))
    assert board.flat(pad(right), 2)
    assert alloc.protected.isdisjoint(alloc.used)
    alternate = Allocator(plan, a, board, start, blocked=cells(pad(left), 2)).allocate()
    assert alternate.tiles[1] != left
    assert alternate.tiles[6] == alternate.tiles[1]
    assert pad(alternate.tiles[1])[0] > alternate.tiles[1][0]


def test_gas_can_use_a_different_edge_but_never_a_sealed_geyser(board):
    a, b = board.sides[HOME].home.gas
    walk = bytearray(board.walk)
    landing = board.gas_access(HOME, a)
    walk[board.index(landing)] = 0
    other = replace(board, walk=bytes(walk))
    assert other.trail(HOME, a) and other.gas_access(HOME, a) != landing
    for cell in cells(a, 5):
        walk[board.index(cell)] = 0
    closed = replace(board, walk=bytes(walk))
    assert not closed.trail(HOME, a)
    p = script("Zerg", [("EXTRACTOR", a)])
    pattern = blueprint(p, board)
    assert Allocator(p, pattern, closed, HOME).allocate().tiles[0] == b
    both = script("Zerg", [("EXTRACTOR", a), ("EXTRACTOR", b)])
    with pytest.raises(ValueError, match="gas at the main"):
        Allocator(both, blueprint(both, board), closed, HOME)


def test_full_main_can_move_production_to_a_finished_base_with_addon_space(board):
    p = script("Terran", [("COMMANDCENTER", NAT), ("BARRACKS", (16.5, 20.5))])
    layout = blueprint(p, board)
    blocked = {(x, y) for x in range(34) for y in range(board.height)}
    moved = Allocator(p, layout, board, HOME, blocked=blocked).allocate().tiles[1]
    assert dist(moved, NAT) < dist(moved, HOME)
    assert blocked.isdisjoint(shape(moved, 3, True)) and board.flat(pad(moved), 2)
    p["goals"][0]["end"] = p["goals"][1]["start"] + 20
    with pytest.raises(ValueError, match="No safe site"):
        Allocator(p, layout, board, HOME, blocked=blocked).allocate()


def test_power_has_to_precede_tech_and_warp_tiles(board):
    plan = script(
        "Protoss",
        [
            ("PYLON", (21, 12)),
            ("GATEWAY", (21.5, 15.5)),
            ("CYBERNETICSCORE", (18.5, 12.5)),
            ("STALKER", (20.5, 17.5), "warp"),
        ],
    )
    pattern = blueprint(plan, board)
    for start in board.starts:
        chosen = Allocator(plan, pattern, board, start).allocate()
        for i in (1, 2, 3):
            assert chosen.powered_by[i] == 0
            assert estimated_power(board, chosen.tiles[i], chosen.tiles[0], warp=i == 3)
        assert board.walkable(chosen.tiles[3])
    plan["goals"][0]["end"] += 600
    with pytest.raises(ValueError, match="power"):
        blueprint(plan, board)


def test_zerg_injects_morphs_and_creep_use_their_own_bases(board):
    plan = script(
        "Zerg",
        [
            ("HATCHERY", NAT),
            ("SPAWNINGPOOL", (17.5, 17.5)),
            ("QUEEN", NAT),
            ("LAIR", HOME),
            ("EXTRACTOR", (29.5, 11.5)),
            ("HATCHERY", THIRD),
            ("SPORECRAWLER", (25, 34)),
        ],
    )
    plan["injects"] = [(2200, NAT), (4500, THIRD)]
    original = checksum(plan)
    adopt = adaptation(plan, board)
    key, sites = adopt.for_spawn(AWAY, HOME)
    result = sites.apply(plan, adopt.pattern, adopt.arena, TARGET, key)
    assert result["injects"] == [(2200, sites.bases[1]), (4500, sites.bases[2])]
    assert sites.tiles[2] == sites.tiles[0] and sites.tiles[3] == AWAY
    assert sites.tiles[4] in board.sides[AWAY].natural.gas
    assert dist(sites.tiles[6], sites.tiles[5]) <= 8
    assert checksum(plan) == original and result["map_sha256"] == TARGET
    assert [g["start"] for g in result["goals"]] == [g["start"] for g in plan["goals"]]
    with pytest.raises(ValueError, match="cannot replace"):
        validate(result)


@pytest.mark.parametrize("start", [HOME, AWAY])
def test_source_rich_gas_is_a_session_hint_only_for_zerg(board, start):
    spot = board.sides[HOME].natural.gas[0]
    source = replace(board, rich_geysers=frozenset({spot}))
    plan = script("Zerg", [("HATCHERY", NAT), ("EXTRACTOR", spot)])
    original = checksum(plan)
    pattern = blueprint(plan, source)
    assert pattern.anchors[1].rich and not pattern.anchors[0].rich
    assert not blueprint(plan, board).anchors[1].rich
    session = adaptation(plan, source)
    spec = Adaptation.load(json.loads(json.dumps(session.payload())), plan)
    assignment = Assignment(
        plan, spec, start, board.sides[start].enemy.center, board, lambda *args, **kw: None
    )
    assert assignment.pattern.anchors[1].rich
    assert assignment.plan["goals"][1] == {**plan["goals"][1], "site": assignment.sites.tiles[1]}
    assert checksum(plan) == original
    legacy = pattern.payload()
    legacy["anchors"]["1"].pop("rich")
    assert not Blueprint.load(legacy).anchors[1].rich
    for race, gas in (("Terran", "REFINERY"), ("Protoss", "ASSIMILATOR")):
        other = script(
            race, [("NEXUS" if race == "Protoss" else "COMMANDCENTER", NAT), (gas, spot)]
        )
        assert not blueprint(other, source).anchors[1].rich


def test_no_proxy_unsupported_opening_or_stolen_gas(board):
    for plan in [
        dict(terran(), style="Proxy"),
        dict(terran(), custom=True),
        script("Protoss", [("PYLON", (94, 70)), ("GATEWAY", (96.5, 71.5))]),
        script("Zerg", [("EXTRACTOR", (92.5, 78.5))]),
    ]:
        with pytest.raises(ValueError):
            blueprint(plan, board)
    plan = script("Protoss", [("PYLON", (19, 14)), ("PYLON", (93, 70))])
    assert blueprint(plan, board).shifted == (1,)


def test_layout_cannot_be_reused_across_another_controller_or_spawn(board):
    source = terran()
    value = adaptation(source, board)
    payload = json.loads(json.dumps(value.payload()))
    assert Adaptation.load(payload, source) == value
    assert len(set(value.variants)) == 2
    for change in (
        {"mode": "accurate"},
        {"controller": "d" * 64},
        {"source": "e" * 64},
        {"target": "f" * 64},
    ):
        with pytest.raises(ValueError):
            Adaptation.load({**payload, **change}, source)
    with pytest.raises(ValueError, match="live starts"):
        value.for_spawn((22.5, 22.5), AWAY)
    with pytest.raises(ValueError, match="live starts"):
        value.for_spawn(HOME, HOME)
    with pytest.raises(ValueError, match="source"):
        value.check(dict(source, style="Eco"))
    assert branch(checksum(source), TARGET, HOME, CONTROLLER) != branch(
        checksum(source), TARGET, AWAY, CONTROLLER
    )
    assert branch(checksum(source), TARGET, HOME, CONTROLLER) != branch(
        checksum(source), TARGET, HOME, "d" * 64
    )


def test_adapted_play_rejects_stale_code_and_trial_mode_before_any_launch(
    board, monkeypatch, tmp_path
):
    p = terran()
    spec = adaptation(p, board)
    work = tmp_path / "bot"
    monkeypatch.setattr(replay_match.client, "launch", lambda *a, **k: pytest.fail("launch"))
    monkeypatch.setattr(replay_match.client, "ensure_idle", lambda: pytest.fail("check game"))
    for params in ({"stepped": True}, {"step": replay_match.PLAY_STEP + 1}):
        with (
            pytest.raises(ValueError, match="verification trial"),
            replay_match.worker(work, p, None, None, adaptation=spec, **params),
        ):
            pytest.fail("started a worker")
    assert not work.exists()
    monkeypatch.setattr(replay_match, "check", lambda *a: None)
    monkeypatch.setattr(replay_match.controller, "current", lambda: "d" * 64)
    match = replay_match.ReplayMatch(p, b"target", False, spec)
    with (
        pytest.raises(ValueError, match="controller changed"),
        replay_match.session(match, work, None, None),
    ):
        pytest.fail("opened a session")
    assert not work.exists()


@pytest.mark.parametrize("race", ["Terran", "Protoss", "Zerg"])
def test_adaptive_session_exclusively_routes_the_opponent_and_selected_map(
    board, monkeypatch, tmp_path, race
):
    """Run real setup and cleanup with both process endpoints replaced by local doubles."""
    plan = script(
        race,
        [
            (
                {"Terran": "SUPPLYDEPOT", "Protoss": "PYLON", "Zerg": "HATCHERY"}[race],
                NAT if race == "Zerg" else (21, 12),
            )
        ],
    )
    data = b"selected target map"
    layout = adaptation(plan, board, sha256(data).hexdigest())
    client, queen = replay_match.client, replay_match.queenbot
    monkeypatch.setattr(replay_match, "validate", lambda p: None)
    monkeypatch.setattr(replay_match, "installed", lambda: True)
    monkeypatch.setattr(queen, "PINS", {})
    monkeypatch.setattr(replay_match.controller, "current", lambda: CONTROLLER)
    monkeypatch.setattr(replay_match.ownership, "claim", nullcontext)
    monkeypatch.setattr(client, "shared_settings", nullcontext)
    monkeypatch.setattr(client, "ensure_idle", lambda: None)
    monkeypatch.setattr(client, "locate", lambda: tmp_path / "offline")
    monkeypatch.setattr(client, "verify_binary", lambda exe: None)
    monkeypatch.setattr(queen, "local_ports", lambda: list(range(6)))
    monkeypatch.setattr(queen, "Minimized", Mock())
    monkeypatch.setattr(queen, "relay", Mock())
    spec = replay_match.ReplayMatch(plan, data, False, layout)
    with pytest.raises(ValueError, match="map"):
        replay_match.ReplayMatch(plan, b"wrong map", False, layout)

    raw = BytesIO()
    bot_pipe.write(raw, bot_pipe.READY)
    raw.seek(0)
    process = Mock(stdout=raw)
    process.poll.return_value = None
    slots, closed, env = [], [], []

    @contextmanager
    def launch(args, folder, **kwargs):
        stored = json.loads((folder / "plan.json").read_bytes())
        session = json.loads((folder / "session.json").read_bytes())
        assert checksum(stored) == checksum(plan)
        assert not session["stepped"] and session["step"] == replay_match.PLAY_STEP
        assert Adaptation.load(session["adaptive"], stored) == layout
        env.append(folder)
        yield process

    @contextmanager
    def open_client(exe, folder, port, chosen, done, *, bot=False):
        assert chosen is spec
        slot = 2 if bot else 1
        calls = {}
        game = NS(child=NS(pid=slot), status=sc.in_game, profile=nullcontext, check_keys=Mock())
        slots.append((game, calls))

        def request(name, **kwargs):
            calls[name] = kwargs
            if name == "join_game":
                return NS(player_id=slot)
            if name == "game_info":
                return NS(
                    map_name=layout.arena,
                    options=NS(raw_affects_selection=False),
                    player_info=[
                        NS(player_id=i, type=sc.Participant, race_requested=RACES[r])
                        for i, r in enumerate(("Terran", race), 1)
                    ],
                )
            assert name == "create_game" and slot == 1

        game.request = request
        try:
            yield game
        finally:
            closed.append(slot)

    monkeypatch.setattr(client, "launch", launch)
    monkeypatch.setattr(client, "open_client", open_client)
    with replay_match.session(spec, tmp_path, Mock(), lambda: False) as (human, _):
        (bot, bot_calls), (person, calls) = slots
        assert human is person and human.player == 1 and bot.player == 2
        assert bot_calls["join_game"]["race"] == RACES[race]
        assert calls["join_game"]["race"] == RACES["Terran"]
        create = calls["create_game"]
        assert create["local_map"]["map_data"] == data
        assert create["realtime"] and not create["disable_fog"]
        assert len(create["player_setup"]) == 2
        assert not calls["join_game"]["options"]["raw_affects_selection"]
        assert "feature_layer" not in calls["join_game"]["options"]
        human.check_keys.assert_called_once()
    queen.relay.assert_called_once_with(bot, process)
    process.terminate.assert_called_once()
    process.wait.assert_called_once()
    assert closed == [1, 2] and len(env) == 1 and not env[0].exists()


def fake_ai(board):
    def layer(data):
        return NS(
            width=board.width, height=board.height, data_numpy=NS(tobytes=lambda: bytes(data))
        )

    info = NS(
        pathing_grid=layer(board.walk),
        placement_grid=layer(board.build),
        terrain_height=layer(board.level),
        map_ramps=[NS(top_center=p, upper={p}) for p in board.ramps],
    )
    return NS(
        game_info=info,
        start_location=HOME,
        enemy_start_locations=[AWAY],
        mineral_field=[NS(position=p, name="MineralField") for p in board.minerals],
        vespene_geyser=[NS(position=p) for p in board.geysers],
        expansion_locations_list=[b.center for b in board.bases],
        event=lambda *args, **kw: None,
    )


def test_worker_applies_live_observations_and_follows_reservations(board):
    p = terran()
    target = adaptation(p, board)
    cached = target.for_spawn(HOME, AWAY)[1]
    grid = bytearray(board.build)
    grid[board.index(cached.tiles[1])] = 0
    ai = fake_ai(replace(board, build=bytes(grid)))
    assert not observed_terrain(ai).flat(cached.tiles[1], 3)
    current = activate(ai, p, target.payload())
    assert current.sites.tiles[1] != cached.tiles[1]
    assert current.sites.tiles[6] == current.sites.tiles[1]
    assert not current.allows(1, "BARRACKS", current.sites.tiles[4])
    assert current.allows(6, "FACTORY", current.sites.tiles[1])
    assert current.plan["source_map"] == ORIGIN and current.plan["map_sha256"] == TARGET
    ai.enemy_start_locations.append((3.5, 4.5))
    with pytest.raises(ValueError):
        activate(ai, p, target.payload())


def test_blocked_live_layout_never_fabricates_new_geometry(board):
    p = terran()
    target = adaptation(p, board)
    events = []
    closed = replace(board, build=bytes(len(board.build)))
    current = Assignment(p, target, HOME, AWAY, closed, lambda evt, **kw: events.append(evt))
    assert "adaptive_fallback" in events
    assert current.sites == target.for_spawn(HOME, AWAY)[1]


def test_supply_pylon_leaves_promised_production_space_and_has_powered_backups(board):
    p = script(
        "Protoss",
        [
            ("PYLON", (21, 12)),
            ("GATEWAY", (21.5, 15.5)),
            ("PYLON", (16, 16)),
            ("CYBERNETICSCORE", (22.5, 12.5)),
            ("GATEWAY", (21.5, 8.5)),
        ],
    )
    a = activate(fake_ai(board), p, adaptation(p, board).payload())
    tiles = a.sites.tiles
    for i in [1, 3, 4]:
        assert a.sites.powered_by[i] == 0
        assert a.claims[i].isdisjoint(a.claims[2])
    assert set(cells(HOME, 7)).issubset(a.protected)
    alternatives = list(a.pylon_backups(0, [tiles[2], tiles[0]]))
    assert alternatives[0] == tiles[0]
    assert not a.allows(1, "GATEWAY", (0.5, 1.5))
    assert not a.can_warp(tiles[1])


def test_a_dense_first_pylon_prefers_spare_power_but_does_not_require_it(board):
    p = script(
        "Protoss",
        [
            ("PYLON", (21, 12)),
            ("GATEWAY", (21.5, 15.5)),
            ("CYBERNETICSCORE", (22.5, 12.5)),
            ("TWILIGHTCOUNCIL", (18.5, 16.5)),
            ("GATEWAY", (21.5, 8.5)),
            ("GATEWAY", (23.5, 9.5)),
            ("ROBOTICSFACILITY", (24.5, 12.5)),
        ],
    )
    pattern = blueprint(p, board)
    allocator = Allocator(p, pattern, board, HOME)
    layout = allocator.allocate()
    assert len(allocator.room(layout.tiles[0], [(None, 3), (None, 3)])) == 2
    assert len(allocator.used) == 4 + 6 * 9
    assert set(layout.tiles) == set(range(7))

    # Leave only the exact required footprints and the town halls buildable.
    narrow = bytearray(len(board.build))
    bases = {tile for base in board.bases for tile in cells(base.center, 5)}
    for x, y in allocator.used.keys() | bases:
        narrow[y * board.width + x] = 1
    constrained = replace(board, build=bytes(narrow))
    assert Allocator(p, pattern, constrained, HOME).allocate().tiles == layout.tiles


def test_pylon_denial_moves_unissued_consumers_once_without_changing_production(board):
    p = script(
        "Protoss",
        [
            ("PYLON", (21, 12)),
            ("GATEWAY", (21.5, 15.5)),
            ("GATEWAY", (18.5, 12.5)),
            ("CYBERNETICSCORE", (22.5, 12.5)),
            ("STALKER", (23.5, 15.5), "warp"),
        ],
    )
    saved = checksum(p)
    spec = adaptation(p, board)
    a = activate(fake_ai(board), p, spec.payload())
    before = a.sites
    jobs = [Order(n, **g, producer=0, tag=n) for n, g in enumerate(a.plan["goals"], 1)]
    jobs[1].issued = 100
    assert not a.replan_pylon(0, jobs) and a.sites == before
    jobs[1].issued = None
    assert a.replan_pylon(0, jobs)
    assert a.sites.tiles[0] != before.tiles[0]
    assert not a.replan_pylon(0, jobs)
    assert a.sites.bases == before.bases and saved == checksum(p)
    for i, j in enumerate(jobs):
        assert j.site == a.sites.tiles[i] == a.plan["goals"][i]["site"]
        assert (j.kind, j.start) == (p["goals"][i]["kind"], p["goals"][i]["start"])
        if i:
            assert estimated_power(a.board, j.site, jobs[0].site, warp=j.op == "warp")
    assert len(set.union(*a.claims.values())) == sum(map(len, a.claims.values()))
    assert spec.for_spawn(HOME, AWAY)[1] == before


def test_blocked_expansion_changes_unissued_gas_queens_and_reservations_only(board):
    p = script("Zerg", [("HATCHERY", NAT), ("QUEEN", NAT), ("EXTRACTOR", (29.5, 11.5))])
    p["injects"] = [(2200, NAT)]
    source = checksum(p)
    spec = adaptation(p, board)
    a = activate(fake_ai(board), p, spec.payload())
    jobs = [Job(n, Goal(**g)) for n, g in enumerate(a.plan["goals"], 1)]
    assert not a.blocked_base(0, jobs, 420)
    assert not a.blocked_base(0, jobs, 480)
    assert a.blocked_base(0, jobs, 420 + round(6 * FPS))
    alternate = board.sides[HOME].third
    assert jobs[0].goal.site == jobs[1].goal.site == alternate.center
    assert jobs[2].goal.site in alternate.gas
    assert a.sites.bases[a.pattern.injects[0]] == alternate.center
    assert a.allows(0, "HATCHERY", alternate.center) and not a.allows(0, "HATCHERY", NAT)
    assert not a.blocked_base(0, jobs, 1200)
    assert checksum(p) == source and spec.for_spawn(HOME, AWAY)[1].bases[1] == NAT
    a = activate(fake_ai(board), p, spec.payload())
    jobs[2].issued = 490
    assert not a.blocked_base(0, jobs, 480)
    assert not a.blocked_base(0, jobs, 680)


def test_blocked_orbital_uses_another_base_without_moving_an_earlier_build(board):
    p = terran()
    a = activate(fake_ai(board), p, adaptation(p, board).payload())
    jobs = [Order(n, **g, producer=0, tag=n) for n, g in enumerate(a.plan["goals"], 1)]
    original = jobs[3].site
    jobs[3].issued = 700
    jobs[8].issued = 2990
    assert not a.blocked_base(8, jobs, 3900)
    assert a.blocked_base(8, jobs, 4100)
    assert jobs[8].site == board.sides[HOME].third.center
    assert jobs[3].site == original
    assert not a.blocked_base(3, jobs, 8000)


def test_same_base_relanding_follows_a_blocked_natural_and_reuses_one_claim(board):
    p = script("Terran", [("COMMANDCENTER", NAT), ("COMMANDCENTER", NAT, "land")])
    a = activate(fake_ai(board), p, adaptation(p, board).payload())
    jobs = [Order(n, **g, producer=0, tag=1) for n, g in enumerate(a.plan["goals"], 1)]
    assert a.owner(1) == 0 and list(a.claims) == [0]
    assert not a.blocked_base(0, jobs, 420)
    assert a.blocked_base(0, jobs, 600)
    assert jobs[1].site == jobs[0].site == board.sides[HOME].third.center
    assert a.allows(1, "COMMANDCENTER", jobs[0].site) and list(a.claims) == [0]
    jobs[0].issued = 650
    assert not a.blocked_base(1, jobs, 880)
    assert not a.blocked_base(1, jobs, 1200)
    p["goals"][1]["op"] = "build"
    with pytest.raises(ValueError, match="rebuilds"):
        blueprint(p, board)


@pytest.mark.parametrize("start", [HOME, AWAY])
def test_offline_checks_order_creep_route_and_retries_without_certifying(board, start):
    p = script("Zerg", [("HATCHERY", NAT), ("SPAWNINGPOOL", (13.5, 18.5)), ("QUEEN", NAT)])
    p.update(cutoff=3000, opposite_gas=[])
    spec = adaptation(p, board)
    sample = {"loop": 420, "cap": 14, "supply": 14, "minerals": 0, "gas": 0}
    report = check(
        p, spec, board, start, samples=[sample], prices={"HATCHERY": [300, 0]}, block=True
    )
    assert report["schedule"]["steps"] == 3 and not report["schedule"]["missing"]
    assert report["schedule"]["low_minerals"] == 1
    assert report["blocked_step"] == 2 and report["sites"]["creep"] == 1
    assert report["targets"]["rally"] == board.sides[start].rally
    assert "verified" not in report and "passed" not in report
    other = board.sides[start].enemy.center
    _, sites = spec.for_spawn(start, other)
    conflict = replace(sites, tiles={**sites.tiles, 1: sites.tiles[0]})
    with pytest.raises(ValueError, match="Overlapping reservation"):
        inspect_sites(p, spec.pattern, board, conflict)


def test_attack_visits_natural_once_and_air_stays_in_playable_bounds(board):
    p = terran()
    a = activate(fake_ai(board), p, adaptation(p, board).payload())
    target = destinations(a.board, a.sites)
    assert a.ground_target(HOME) == target.approach
    assert a.ground_target(target.approach) == AWAY
    assert a.ground_target(HOME) == AWAY
    assert all(board.trail(HOME, q) for q in (target.drop, target.regroup, target.rally))
    assert 4 <= dist(target.drop, AWAY) < dist(a.sites.worker_line, AWAY)
    bounded = replace(board, bounds=(5, 4, 102, 82))
    assert bounded.playable((5, 4)) and bounded.playable((101.5, 81.5))
    assert not bounded.playable((102, 82)) and not bounded.playable((5, 3.5))


def test_map_audit_economy_requires_original_bytes_and_two_complete_starts(tmp_path, monkeypatch):
    replay = b"source replay"
    key = sha256(replay).hexdigest()
    file = tmp_path / (key + ".SC2Replay")
    file.write_bytes(b"wrong replay")
    with pytest.raises(ValueError, match="changed source"):
        map_audit.recorded(tmp_path, key, ORIGIN)
    file.write_bytes(replay)
    game = NS(
        map_hash=ORIGIN,
        speed="Faster",
        players=[NS(pid=1, play_race="Terran", team_id=1), NS(pid=2, play_race="Zerg", team_id=2)],
        tracker_events=[],
    )
    monkeypatch.setattr(map_audit, "decode_replay", lambda data: game)
    with pytest.raises(ValueError, match="different map"):
        map_audit.recorded(tmp_path, key, TARGET)
    team = ["SCV"] * 12 + ["COMMANDCENTER"]
    swarm = ["HATCHERY", "OVERLORD"] + ["DRONE"] * 12
    for pid, units in ((1, team), (2, swarm)):
        for i, unit in enumerate(units):
            game.tracker_events.append(
                NS(
                    name="UnitBornEvent",
                    frame=0,
                    control_pid=pid,
                    unit_type_name=unit,
                    unit_id=100 * pid + i,
                )
            )
    missing = game.tracker_events[-4:]
    del game.tracker_events[-4:]
    with pytest.raises(ValueError, match="12-worker"):
        map_audit.recorded(tmp_path, key, ORIGIN)
    game.tracker_events.extend(missing)
    for pid in (1, 2):
        game.tracker_events.append(
            NS(
                name="PlayerStatsEvent",
                frame=12,
                pid=pid,
                food_made=15,
                food_used=12,
                minerals_current=50 * pid,
                vespene_current=0,
            )
        )
    result = map_audit.recorded(tmp_path, key, ORIGIN)
    assert result[1, "Terran"][0]["minerals"] == 50
    assert result[2, "Zerg"][0]["minerals"] == 100


@pytest.mark.parametrize(
    ("structure", "next_kind", "op"),
    [
        ("FACTORY", "SIEGETANK", "train"),
        ("CYBERNETICSCORE", "STALKER", "train"),
        ("GATEWAY", "ZEALOT", "warp"),
        ("ROBOTICSFACILITY", "IMMORTAL", "train"),
    ],
)
def test_lost_last_producer_only_reopens_once_on_confirmed_death(structure, next_kind, op):
    j = Order(1, "build", structure, 100, 300, 11, 0, HOME, issued=90, actual=55, done=320)
    target = Order(2, op, next_kind, 410, 600, 12, 11, None)
    ai = NS(state=NS(dead_units=set()), structures=[], vespene=0)
    seen = set()

    def lost():
        return list(replacements(ai, [j, target], {}, seen, {}))

    assert not lost()
    ai.state.dead_units.add(55)
    ai.structures = [NS(type_id=NS(name=structure))]
    assert not lost()
    ai.structures = []
    assert lost() == [(j, 55)]
    assert not lost()
    target.done = 600
    seen.clear()
    assert not lost()


def test_zerg_reopens_needed_tech_only_and_gas_depends_on_actual_balance():
    jobs = [
        Job(i, Goal(k, 100, 300), tag=i + 10, issued=90, started=100, done=300)
        for i, k in enumerate(("SPAWNINGPOOL", "ROACHWARREN", "EXTRACTOR", "HATCHERY"), 1)
    ]
    target = Job(5, Goal("ROACH", 410, 600))
    ai = NS(state=NS(dead_units={11, 12, 13, 14}), structures=[], vespene=0)
    costs = {"ROACH": NS(vespene=25)}
    seen = set()
    assert list(replacements(ai, [*jobs, target], costs, seen, {})) == [
        (jobs[0], 11),
        (jobs[1], 12),
    ]
    assert not list(replacements(ai, [*jobs, target], costs, seen, {}))
    ai.state.dead_units = {13, 14}
    assert list(replacements(ai, [*jobs, target], costs, set(), {})) == [(jobs[2], 13)]
    ai.vespene = 25
    assert not list(replacements(ai, [*jobs, target], costs, set(), {}))


def test_starts_require_twelve_per_side_distinct_tags_and_correct_source(tmp_path):
    plan = {
        "replay_sha256": ORIGIN,
        "map_sha256": TARGET,
        "release": "a",
        "race": "Zerg",
        "against": "Terran",
        "pid": 2,
    }
    players = [
        [1, "Terran", {"SCV": list(range(1, 13)), "COMMANDCENTER": [13]}],
        [2, "Zerg", {"DRONE": list(range(21, 33)), "HATCHERY": [33], "OVERLORD": [34]}],
    ]
    catalog = NS(cache=tmp_path / "cache", library=tmp_path / "local")
    with pytest.raises(ValueError, match="12-worker"):
        starts.require(catalog, plan)
    path = catalog.library / "starts" / (ORIGIN + ".json")
    path.parent.mkdir(parents=True)

    def save():
        path.write_text(json.dumps([ORIGIN, TARGET, "a", players]), encoding="utf-8")

    save()
    starts.require(catalog, plan)
    for invalid in [
        [],
        list(range(1, 9)),
        list(range(1, 13)),
        [22] * 12,
        [None] + list(range(22, 33)),
    ]:
        players[1][2]["DRONE"] = invalid
        save()
        with pytest.raises(ValueError, match="12-worker"):
            starts.require(catalog, plan)
    players[1][2]["DRONE"] = list(range(21, 33))
    players[0][2]["SCV"].pop()
    save()
    with pytest.raises(ValueError, match="12-worker"):
        starts.require(catalog, plan)
