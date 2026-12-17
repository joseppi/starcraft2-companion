"""Verified forward exits, real available boarders, and losses en route."""

import asyncio
from types import SimpleNamespace as Record
from unittest.mock import AsyncMock, Mock

from companion.opponents import waves
from companion.opponents.tracker import FPS
from tools.replay_bots.tunnels import Tunnels, boarding_party, destination, visible_site


def tick(seconds):
    return round(seconds * FPS)


def test_tunnels_retain_own_completed_forward_exits_and_only_known_boarders(monkeypatch):
    def starts(tag, time, x, pid=1, name="NydusCanal"):
        return Record(
            name="UnitInitEvent",
            control_pid=pid,
            unit_id=tag,
            unit_type_name=name,
            frame=tick(time),
            location=(x, 0, 0),
        )

    def done(tag, time):
        return Record(unit_id=tag, name="UnitDoneEvent", frame=tick(time))

    def board(time, network=1):
        order = Record(frame=tick(time), target=Record(id=network), ability_name="RightClick")
        return order, [Record(id=i, died_at=None) for i in [31, 32, 33, 34, 35, 36]]

    game = Record(
        frames=tick(800),
        tracker_events=[
            starts(1, 200, 8, name="NydusNetwork"),
            done(1, 236),
            starts(2, 240, 85),
            done(2, 254),
            starts(3, 322, 6),
            done(3, 336),
            starts(4, 362, 96, pid=2),
            done(4, 376),
            starts(5, 400, 95),
            starts(6, 425, 60),
            done(6, 439),
            starts(7, 450, 82),
            done(7, 464),
            starts(8, 553, 98),
            done(8, 567),
        ],
    )
    plan = {"pid": 1, "origin": (0, 0), "other": (100, 0), "cutoff": tick(300)}
    roster = [
        (tick(270), 1, "QUEEN", 31),
        (tick(274), 1, "ZERGLING", 32),
        (tick(288), 2, "ZERGLING", 33),
        (tick(382), 1, "OVERSEER", 34),
        (tick(390), 1, "SWARMHOSTMP", 35),
        (tick(440), 1, "ROACH", 36),
    ]
    commands = [
        board(422),
        board(423),
        board(456, network=999),
        (Record(frame=tick(505)), None),
        board(554),
    ]
    monkeypatch.setattr(waves, "selected_commands", lambda *args: commands)
    monkeypatch.setattr(waves, "products", lambda *args: roster)
    assert waves.tunnels(game, plan) == [
        [tick(425), "front", {"QUEEN": 1, "ZERGLING": 1, "SWARMHOSTMP": 1}],
        [tick(450), "natural", {}],
        [tick(553), "main", {}],
    ]
    del game.tracker_events[1]
    assert waves.tunnels(game, plan) == []


class Point(tuple):
    @property
    def rounded(self):
        return self

    def offset(self, delta):
        return Point((self[0] + delta[0], self[1] + delta[1]))


def test_flank_survives_reversed_spawn_without_reusing_old_coordinates():
    home, enemy = Point((0, 0)), Point((100, 0))
    assert waves.tunnel_zone(home, enemy, (61, -36)) == "wide_right"
    assert waves.tunnel_zone(home, enemy, (60, 19)) == "left"
    assert waves.tunnel_zone(home, enemy, (7, 42)) is None
    force = Record(
        ai=Record(in_map_bounds=lambda p: True, in_placement_grid=lambda p: p[1] < 35),
        motion=Record(home=enemy, target=home),
    )
    assert destination(force, "wide_right") == (40, 32)
    assert destination(force, "left") == (40, -20)


def test_no_placement_query_in_the_fog():
    center = Point((18, 19))
    ai = Record(
        in_map_bounds=lambda p: True,
        in_pathing_grid=lambda p: True,
        enemy_units=[],
        enemy_structures=[],
        is_visible=lambda p: False,
        can_place=AsyncMock(return_value=[True]),
    )
    assert asyncio.run(visible_site(ai, 123, center)) is None
    ai.can_place.assert_not_called()
    ai.is_visible = lambda p: p == (18.5, 19.5)
    assert asyncio.run(visible_site(ai, 123, center)) == (18.5, 19.5)
    ai.can_place.assert_awaited_once_with(123, [(18.5, 19.5)])


def test_emergence_uses_only_visible_threats_and_still_commits_if_exposed():
    guard = Record(
        position=(18.5, 18.5),
        is_visible=True,
        is_ready=True,
        can_attack_ground=True,
        is_hallucination=False,
        ground_range=7,
    )
    ai = Record(
        in_map_bounds=lambda p: True,
        in_pathing_grid=lambda p: True,
        enemy_units=[guard],
        enemy_structures=[],
        is_visible=lambda p: p in {(18.5, 19.5), (18.5, 22.5)},
        can_place=AsyncMock(return_value=[True, True]),
    )
    center = Point((18, 19))
    assert asyncio.run(visible_site(ai, 123, center)) == (18.5, 22.5)
    guard.is_visible = False
    assert asyncio.run(visible_site(ai, 123, center)) == (18.5, 19.5)


def owned(kind, tag, x=10):
    return Record(
        tag=tag,
        type_id=Record(name=kind),
        position=(x, 0),
        is_ready=True,
        passengers_tags=set(),
        order_target=None,
        is_hallucination=False,
        smart=Mock(),
    )


def test_party_is_local_bounded_and_matches_the_recording():
    network = owned("NYDUSNETWORK", 3)
    crew = [owned("ROACH", i, i) for i in range(10, 25)] + [
        owned("ZERGLING", 40),
        owned("QUEEN", 41, 90),
    ]
    assert boarding_party(crew, network, {"ROACH": 14}) == set(range(10, 22))
    assert boarding_party(crew, network, {"QUEEN": 1}) == set()


class Units(list):
    @property
    def ready(self):
        return [u for u in self if u.is_ready]


def trip():
    network, worm = owned("NYDUSNETWORK", 1), owned("NYDUSCANAL", 2, 65)
    lings = Units(owned("ZERGLING", i) for i in range(4, 10))
    ai = Record(
        structures=Units([network, worm]),
        units=lings,
        unit_tags_received_action=set(),
        unit_tag_dict={u.tag: u for u in lings},
        combat=Record(stopped=False, wave=Record(phase="out", tags={4})),
        replay_production=Record(reserved_tags={5}),
        state=Record(game_loop=tick(515)),
        unload_container=AsyncMock(),
        event=Mock(),
    )
    force = Record(
        ai=ai,
        director=Record(clock=tick(515)),
        motion=Record(picked={6}),
        committed={7},
        drops=Record(held={8}),
    )
    group = Tunnels([[tick(500), "front", {"ZERGLING": 6}]])
    group.site, group.issued = worm.position, tick(500)
    return group, force, network, worm, lings[-1]


def test_wait_for_real_worm_and_do_not_steal_a_reserved_unit():
    group, force, network, worm, free = trip()
    worm.is_ready = False
    asyncio.run(group.update(force, tick(506)))
    assert not group.held
    worm.is_ready = True
    asyncio.run(group.update(force, tick(515)))
    assert group.held == {free.tag}
    free.smart.assert_called_once_with(network)
    del force.ai.unit_tag_dict[free.tag]
    worm.passengers_tags = {free.tag}
    asyncio.run(group.update(force, tick(519)))
    force.ai.unload_container.assert_awaited_once_with(worm.tag, replay_trip=True)
    worm.passengers_tags.clear()
    force.ai.unit_tag_dict[free.tag] = free
    free.position = worm.position
    asyncio.run(group.update(force, tick(520)))
    assert not group.orders and not group.held
    assert force.committed == {7, free.tag}


def test_walk_from_home_cannot_receive_credit_for_a_tunnel_trip():
    group, force, network, worm, free = trip()
    asyncio.run(group.update(force, tick(515)))
    worm.passengers_tags = {free.tag}
    asyncio.run(group.update(force, tick(516)))
    worm.passengers_tags.clear()
    free.position = network.position
    asyncio.run(group.update(force, tick(517)))
    assert not group.orders and not group.held
    assert force.ai.event.call_args.kwargs["delivered"] == 0
    free.position = worm.position
    asyncio.run(group.update(force, tick(530)))
    assert free.tag not in force.committed


def test_destroyed_exit_releases_cargo_at_home():
    group, force, network, worm, free = trip()
    asyncio.run(group.update(force, tick(515)))
    force.ai.structures.remove(worm)
    network.passengers_tags = {free.tag}
    asyncio.run(group.update(force, tick(516)))
    assert not group.orders and not group.held and group.evacuating
    asyncio.run(group.update(force, tick(517)))
    force.ai.unload_container.assert_awaited_once_with(network.tag)
    network.passengers_tags.clear()
    asyncio.run(group.update(force, tick(525)))
    assert not group.evacuating and free.tag not in force.committed
