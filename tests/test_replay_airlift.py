"""Source and live cargo evidence for follow-up drops, without a game client."""

import asyncio
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock

import pytest

from companion.opponents import waves
from companion.opponents.continuation import TRANSPORT
from companion.opponents.tracker import FPS
from tools.replay_bots.airlift import Drops, Flight, select_cargo


def at(seconds):
    return round(seconds * FPS)


@pytest.mark.parametrize(
    ("race", "passenger"), [("Zerg", "QUEEN"), ("Terran", "MARINE"), ("Protoss", "ZEALOT")]
)
def test_orders_must_be_own_boarding_and_same_carrier_cross_map_unload(
    monkeypatch, race, passenger
):
    game = Record(frames=at(710))
    plan = {"pid": 1, "race": race, "origin": (0, 0), "other": (100, 0), "cutoff": at(300)}

    def unit(tag):
        return Record(id=tag, died_at=None)

    ship, second, stolen, enemy = [unit(i) for i in [3, 4, 5, 6]]
    crew = [unit(10 + i) for i in range(12)]
    other = unit(90)
    roster = [(0, 1, TRANSPORT[race], tag) for tag in [3, 4, 5]]
    roster += [(0, 2, TRANSPORT[race], 6), (0, 2, passenger, 90)]
    roster.extend((at(276), 1, passenger, u.id) for u in crew)
    monkeypatch.setattr(waves, "products", lambda *_: roster)
    commands = []

    def pickup(t, target, units, x=10):
        return Record(
            ability_name="RightClick", frame=at(t), target=target, location=(x, 0, 2)
        ), units

    def unload(t, selected, x=90):
        return Record(ability_name=waves.UNLOAD[race], frame=at(t), location=(x, 0, 0)), [selected]

    def selection(loaded, pid, through):
        assert (loaded, pid, through) == (game, 1, game.frames)
        return commands

    monkeypatch.setattr(waves, "selected_commands", selection)
    commands.extend(
        [
            pickup(280, enemy, crew),
            pickup(281, stolen, [other]),
            pickup(282, ship, crew),
            pickup(284, ship, crew),
            unload(303, enemy),
            unload(304, stolen),
            unload(305, second),
            unload(306, ship),
            unload(308, ship),
            pickup(316, second, crew, x=79),
            unload(335, second),
            pickup(340, ship, crew),
            unload(370, ship, x=20),
            pickup(379, ship, crew),
            unload(381, ship),
            pickup(400, ship, crew),
            unload(525, ship),
            pickup(530, second, [crew[0], other]),
            unload(560, second),
            (Record(frame=at(565)), None),
            pickup(570, ship, crew),
            unload(594, ship),
        ]
    )
    assert waves.transports(game, plan) == [
        [at(282), at(306), {passenger: 8}, "main"],
        [at(530), at(560), {passenger: 1}, "main"],
    ]
    plan["move"] = {"intent": "drop", "loop": at(280)}
    second.died_at = at(555)
    assert not waves.transports(game, plan)


def actor(name, tag, x=5, size=1, space=0, aboard=()):
    unit = Mock(
        type_id=Record(name=name),
        tag=tag,
        position=(x, 5),
        cargo_size=size,
        cargo_left=space,
        passengers_tags=set(aboard),
        order_target=None,
        health_percentage=1.0,
        is_hallucination=False,
    )
    unit.is_using_ability.return_value = False
    return unit


def force_for(group):
    ai = Record(
        unit_tag_dict={u.tag: u for u in group},
        unit_tags_received_action=set(),
        units=Record(ready=group),
        in_pathing_grid=Mock(return_value=True),
        event=Mock(),
    )
    motion = Record(
        home=(0, 0),
        picked=set(),
        landing_route=AsyncMock(return_value=((50, 5), (100, 5))),
        send=Mock(),
    )
    return Record(
        ai=ai,
        motion=motion,
        army=lambda: [u for u in group if u.type_id.name != "QUEEN"],
        director=Record(recovering=False, clock=at(340)),
        committed=set(),
    )


def test_load_uses_real_capacity_and_source_limits_without_taking_a_full_ship():
    ship = actor("WARPPRISM", 3, 6, space=8)
    group = [
        ship,
        actor("WARPPRISM", 2, 4, space=5, aboard=[98]),
        actor("IMMORTAL", 4, 6, size=4),
        actor("ZEALOT", 5, 7, size=2),
        actor("ZEALOT", 6, 8, size=2),
        actor("IMMORTAL", 7, 10, size=4),
    ]
    assert select_cargo(group, "WARPPRISM", {"ZEALOT": 1, "IMMORTAL": 2}, (0, 0)) == (3, {4, 5})
    assert not select_cargo(group, "WARPPRISM", {"STALKER": 8}, (0, 0))
    assert not select_cargo(group[1:], "WARPPRISM", {"IMMORTAL": 2}, (0, 0))


def test_raid_spanning_the_cutoff_can_board_without_advancing_the_economy():
    group = [actor("MEDIVAC", 1, space=8), actor("MARINE", 2), actor("MARINE", 3)]
    force = force_for(group)
    force.director.cutoff = at(300)
    force.director.clock = 0
    force.motion.picked.add(2)
    orders = Drops(
        "Terran",
        [[at(277), at(317), {"MARINE": 8}, "main"], [at(311), at(340), {"MARINE": 8}, "main"]],
    )
    orders.assign(force, at(276), preparing=True)
    assert not orders.active
    orders.assign(force, at(278), preparing=True)
    assert orders.active == [Flight(1, {3}, at(278), "main")]
    assert force.director.clock == 0
    orders.assign(force, at(312), preparing=True)
    assert len(orders.orders) == 1


def test_assignment_respects_recovery_opening_commitments_and_missed_windows():
    group = [
        actor("OVERLORDTRANSPORT", 1, space=8),
        actor("QUEEN", 2, size=4),
        actor("QUEEN", 3, size=4),
        actor("QUEEN", 4, size=4),
        actor("QUEEN", 5, size=4),
    ]
    force = force_for(group)
    force.motion.picked.add(4)
    force.committed.add(2)
    force.ai.unit_tags_received_action.add(3)
    orders = Drops("Zerg", [[at(310), at(348), {"QUEEN": 3}, "natural"]] * 2)
    force.director.recovering = True
    orders.assign(force, at(401))
    assert not orders.active
    force.director.recovering = False
    orders.assign(force, at(402))
    assert orders.active == [Flight(1, {5}, at(402), "natural")]
    force.director.clock = at(399)
    orders.assign(force, at(470))
    assert not orders.orders
    assert len(orders.active) == 1


def test_flight_orders_wait_for_real_passengers_and_release_survivors_after_landing():
    ship, troop = actor("MEDIVAC", 1, space=8), actor("MARINE", 2)
    force = force_for([ship, troop])
    flight = Flight(1, {2}, 0)

    def advance(t):
        return asyncio.run(flight.advance(force, at(t), "load", "unload"))

    force.ai.unit_tags_received_action.update({1, 2})
    assert advance(1)
    ship.assert_not_called()
    force.ai.unit_tags_received_action.clear()
    assert advance(2)
    ship.assert_called_once_with("load", troop)
    troop.smart.assert_called_once_with(ship)
    ship.passengers_tags.add(2)
    force.ai.unit_tag_dict.pop(2)
    assert advance(3)
    force.motion.send.assert_called_once_with(ship, "move", (50, 5))
    ship.position = (50, 5)
    assert advance(6)
    force.motion.send.assert_called_with(ship, "move", (100, 5))
    ship.position = (100, 5)
    assert advance(33)
    ship.assert_called_with("unload", (100, 5))
    assert advance(34) and ship.call_count == 2
    assert not force.committed
    ship.passengers_tags.clear()
    force.ai.unit_tag_dict[2] = troop
    assert not advance(36)
    assert force.committed == {2}
    force.ai.event.assert_called_with("drop_landed", ship=1, troops=1)


def test_lost_ship_empty_rendezvous_and_emergency_unload():
    ship, troop = actor("MEDIVAC", 1, space=8), actor("MARINE", 2)
    force = force_for([ship, troop])
    flight = Flight(1, {2}, 0)

    def advance(t):
        return asyncio.run(flight.advance(force, at(t), "load", "unload"))

    assert not advance(16)
    force.ai.event.assert_called_with("drop_missed", ship=1)
    ship.passengers_tags.add(2)
    ship.health_percentage = 0.25
    force.ai.in_pathing_grid.return_value = False
    assert advance(17)
    ship.assert_not_called()
    assert advance(101)
    force.motion.send.assert_called_with(ship, "move", force.motion.home)
    force.ai.in_pathing_grid.return_value = True
    assert advance(103)
    ship.assert_called_once_with("unload", ship.position)
    del force.ai.unit_tag_dict[1]
    assert not advance(108)
    force.ai.event.assert_called_with("drop_lost", ship=1, aboard=1)
    assert not force.committed


def test_main_drop_uses_a_legal_nearby_plateau_and_only_given_anti_air():
    from math import dist

    from tools.replay_bots.schedule import base_drop

    home, base = (0, 50), (100, 50)

    def inside(p):
        return 0 <= p[0] <= 110 and 0 <= p[1] <= 100

    def legal(p):
        return p[0] < 106

    def height(p):
        return 2 if p[1] >= 42 else 1

    _, target = base_drop(home, base, inside, legal, height, [])
    assert dist(target, base) < 10 and legal(target) and height(target) == 2
    _, alternate = base_drop(home, base, inside, legal, height, [target])
    assert dist(target, alternate) > 9 and height(alternate) == 2
    assert base_drop(home, base, inside, lambda p: False, height, []) is None
    assert base_drop(base, base, inside, legal, height, []) is None
