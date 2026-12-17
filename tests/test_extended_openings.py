"""Longer scripts still require the player's own commands and completed units."""

from types import SimpleNamespace as Record

import pytest

from companion.opponents import compiler, tickets, zerg
from tools.replay_bots import schedule


def test_one_mine_can_leave_even_if_a_second_one_is_trained_two_minutes_later():
    plan = {
        "move": {"intent": "drop", "loop": 5480},
        "goals": [
            {"kind": "WIDOWMINE", "end": 4736},
            {"kind": "MEDIVAC", "end": 5360},
            {"kind": "WIDOWMINE", "end": 8320},
        ],
    }
    assert schedule.mine_payload(plan, continuation=True) == 1
    assert schedule.mine_payload(plan, continuation=False) == 2
    plan["move"]["loop"] = 8320
    assert schedule.mine_payload(plan, continuation=True) == 2
    del plan["move"]
    assert schedule.mine_payload(plan, continuation=True) == 2


def test_rally_rejects_an_isolated_side_of_a_mirrored_gateway():
    tiles = [(54.5, 132.5), (54.5, 136.5), (52.5, 136.5)]
    assert schedule.rally_exit(tiles, [0.0, 21.3, 25.0]) == tiles[1]
    assert schedule.rally_exit(tiles, [0.0, 0.0, 0.0]) is None


def test_surviving_army_can_block_the_final_warp_even_with_a_pylon_coming():
    pylon = Record(op="build", kind="PYLON", issued=9225, done=None)
    nexus = Record(op="build", kind="NEXUS", end=9850, done=None)
    warp = Record(op="warp", kind="ZEALOT", start=9748, waiting=True, done=None)
    orders = [pylon] + [warp] * 5

    def need(left, cap=109, loop=9300):
        return schedule.final_supply_gap(orders, "PYLON", left, cap, loop, lambda kind: 2)

    assert need(1)
    assert not need(2)
    assert not need(1, cap=192)
    assert not need(1, loop=9000)
    pylon.issued = None
    assert not need(1)
    pylon.issued = 9225
    orders.append(nexus)
    assert not need(1)


def test_two_delayed_addons_keep_their_order_without_waiting_forever():
    first = Record(op="addon", index=1, start=6624, started=None, done=None)
    second = Record(op="addon", index=2, start=6825)
    orders = [first, second]
    assert schedule.awaiting_construction(second, orders, 7049, continuation=True)
    assert not schedule.awaiting_construction(second, orders, 7049)
    assert not schedule.awaiting_construction(second, orders, 7190, continuation=True)
    first.started = 7089
    assert not schedule.awaiting_construction(second, orders, 7097, continuation=True)


def test_archon_requires_the_order_and_two_completed_uncontested_same_frame_donors():
    def loss(tag):
        return Record(
            frame=1192, name="UnitDiedEvent", unit_id=tag, killer_pid=None, killing_unit_id=None
        )

    game = Record(tracker_events=[loss(1), loss(2), loss(7)])
    goals = [{"kind": "HIGHTEMPLAR", "tag": t, "end": 998} for t in (1, 2, 3)]
    orders = {"ARCHONWARPSELECTION": [Record(frame=989)]}

    def pair():
        return compiler.archon_pair(game, orders, goals, 1000, 1192)

    assert pair() == [1, 2]
    game.tracker_events[0].killer_pid = 2
    with pytest.raises(ValueError):
        pair()
    game.tracker_events[0].killer_pid = None
    game.tracker_events[1].frame = 1193
    with pytest.raises(ValueError):
        pair()
    game.tracker_events[1].frame = 1192
    goals[0]["end"] = 1001
    with pytest.raises(ValueError):
        pair()
    goals[0]["end"] = 998
    orders["ARCHONWARPSELECTION"].clear()
    with pytest.raises(ValueError):
        pair()


def test_archon_ticket_never_consumes_the_same_donor_twice():
    def warp(tag):
        return {
            "op": "warp",
            "kind": "HIGHTEMPLAR",
            "tag": tag,
            "start": 500,
            "end": 580,
            "count": 1,
            "site": [40, 42],
            "producer": 0,
        }

    merge = {
        "op": "merge",
        "kind": "ARCHON",
        "tag": 4,
        "start": 600,
        "end": 792,
        "count": 1,
        "site": None,
        "producer": 1,
        "partner": 2,
    }
    plan = {
        "origin": [25, 30],
        "other": [120, 135],
        "swap": False,
        "opposite_gas": [],
        "race": "Protoss",
        "main": 100,
        "boosts": [],
        "cutoff": 1092,
        "goals": [warp(1), warp(2), warp(3), merge],
    }
    tickets.validate_goals(plan)
    for wrong in [None, True, 0, 1, 7]:
        merge["partner"] = wrong
        with pytest.raises(ValueError):
            tickets.validate_goals(plan)
    merge["partner"] = 2
    plan["goals"].append({**merge, "tag": 5, "start": 800, "end": 992, "partner": 3})
    with pytest.raises(ValueError):
        tickets.validate_goals(plan)


def test_merge_waits_for_exact_live_templars_and_does_not_replace_a_missing_donor():
    job = Record(producer=1, partner=3)

    def unit(t):
        return Record(
            tag=t, is_ready=True, is_hallucination=False, type_id=Record(name="HIGHTEMPLAR")
        )

    actors = {t: unit(t) for t in range(7, 10)}
    links = {1: 8, 2: 7, 3: 9}

    def pair(busy=()):
        return schedule.archon_donors(job, links, actors, busy)

    assert pair() == [actors[8], actors[9]]
    assert not pair({8})
    actors[9].is_hallucination = True
    assert not pair()
    actors[9].is_hallucination = False
    actors[9].is_ready = False
    assert not pair()
    actors.pop(9)
    assert not pair()
    links[3] = 8
    assert not pair()


def test_queued_cruiser_requires_a_confirmed_previous_ship_on_the_same_starport(monkeypatch):
    earlier = {"kind": "BATTLECRUISER", "producer": 3, "start": 2000, "end": 3440}
    second = Record(frame=3275, ability_name="TrainBattlecruiser")
    group = [Record(id=3)]
    monkeypatch.setattr(compiler, "selected_commands", lambda *_: [(second, group)])
    assert compiler.queued_cruiser(None, 1, 3, 3439, [earlier]) == 3440
    assert not compiler.queued_cruiser(None, 1, 3, 3435, [earlier])
    assert not compiler.queued_cruiser(None, 1, 4, 3439, [earlier])
    group[0].id = 6
    assert not compiler.queued_cruiser(None, 1, 3, 3439, [earlier])


def test_late_drone_must_have_an_exact_typed_order_for_the_recorded_tile():
    event = Record(frame=1150, unit_type_name="Hatchery", location=(44, 53))
    command = Record(frame=670, ability_name="BuildHatchery", location=(44.5, 53.5))
    commands = {"BuildHatchery": [command]}

    def locate(extended):
        return zerg.foundation_xy("HATCHERY", event, commands, extended=extended)

    with pytest.raises(ValueError):
        locate(False)
    assert locate(True) == (44.5, 53.5)
    command.location = (43.5, 53.5)
    with pytest.raises(ValueError):
        locate(True)
    command.location = (44.5, 53.5)
    command.ability_name = None
    with pytest.raises(ValueError):
        locate(True)


def test_long_zerg_tech_still_requires_both_economic_and_tech_predecessors():
    chain = [
        "SPAWNINGPOOL",
        "LAIR",
        "HYDRALISKDEN",
        "LURKERDENMP",
        "INFESTATIONPIT",
        "SWARMHOSTMP",
        "HIVE",
        "ULTRALISKCAVERN",
    ]
    orders = [
        zerg.Goal(kind, 100 * i + 1, 100 * i + 41, site=(60.5, 65.5))
        for i, kind in enumerate(chain)
    ]
    zerg.validate(orders)
    for missing in ("LAIR", "HYDRALISKDEN", "INFESTATIONPIT", "HIVE"):
        with pytest.raises(ValueError):
            zerg.validate([g for g in orders if g.kind != missing])
