"""Synthetic late Macro observations. No private worker or recordings required."""

from types import SimpleNamespace as Record

import pytest

from tools.replay_bots.zerg_growth import Growth, active, next_site


def economy(lines=(8, 8, 8, 8, 8)):
    halls = [Record(position=(20 * i, 0)) for i in range(len(lines))]
    return Record(
        time=900,
        motion=Record(
            groups=Record(strategy="Macro"),
            ling_bane_macro=True,
            ling_roach=False,
            all_in=False,
            committed_swarm=None,
        ),
        director=None,
        opening=Record(end_reason="complete"),
        build_order_runner=Record(build_completed=True),
        supply_workers=70,
        supply_army=80,
        supply_left=30,
        minerals=1500,
        larva=[],
        townhalls=halls,
        gas_buildings=[Record(is_ready=True, vespene_contents=500) for _ in range(3)],
        mineral_field=[
            Record(position=h.position, is_visible=True, is_snapshot=False, mineral_contents=250)
            for h, n in zip(halls, lines, strict=True)
            for _ in range(n)
        ],
        enemy_units=[],
        enemy_structures=[],
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("time", 539),
        ("director", True),
        ("opening.end_reason", None),
        ("build_order_runner.build_completed", False),
        ("motion.groups.strategy", "Pressure"),
        ("motion.ling_bane_macro", False),
        ("motion.all_in", True),
        ("motion.committed_swarm", True),
        ("motion.ling_roach", True),
    ],
)
def test_ownership(key, value):
    ai = economy()
    assert active(ai)
    obj = ai
    for part in key.split(".")[:-1]:
        obj = getattr(obj, part)
    setattr(obj, key.split(".")[-1], value)
    assert not active(ai)


def test_shortage_has_to_persist_and_has_a_ceiling():
    ai = economy()
    growth = Growth()
    for seconds, larvae, bases in [(0, 0, 5), (7, 2, 5), (8, 1, 5), (16, 0, 6)]:
        ai.time = 900 + seconds
        ai.larva = [None] * larvae
        growth.observe(ai)
        assert growth.targets(ai, ai.townhalls) == (80, bases)
    ai = economy((8,) * 6)
    ai.time = 1200
    assert growth.targets(ai, ai.townhalls) == (80, 6)


def test_replace_before_last_patch_and_count_only_usable_capacity():
    ai = economy((2, 6, 6, 8, 8))
    growth = Growth()
    assert growth.targets(ai, ai.townhalls) == (69, 6)
    ai.gas_buildings[0].vespene_contents = 0
    ai.mineral_field[0].is_snapshot = True
    ai.mineral_field[1].mineral_contents = 0
    assert growth.targets(ai, ai.townhalls) == (62, 6)
    assert growth.targets(ai, ai.townhalls[:-1])[1] == 4


@pytest.mark.parametrize("key,value", [("minerals", 499), ("supply_army", 23)])
def test_protect_reinforcements(key, value):
    ai = economy((0, 2, 6, 8, 8))
    setattr(ai, key, value)
    assert Growth().targets(ai, ai.townhalls)[1] == 5
    ai = economy((0, 0, 0, 0, 0, 0, 8, 8))
    assert Growth().targets(ai, ai.townhalls)[1] == 8


def enemy(name, **changes):
    attrs = {
        "type_id": Record(name=name),
        "is_visible": True,
        "is_memory": False,
        "is_snapshot": False,
        "is_hallucination": False,
    }
    return Record(**(attrs | changes))


@pytest.mark.parametrize("flag", ["is_memory", "is_snapshot", "is_hallucination", "is_visible"])
def test_observation_expires_and_tanks_limit_ranged_support(flag):
    ai = economy()
    growth = Growth()
    ai.enemy_units = [enemy("MARINE", **{flag: flag != "is_visible"})] * 8
    growth.observe(ai)
    assert not growth.hydras(ai)
    ai.enemy_units = [enemy("MARINE")] * 6
    growth.observe(ai)
    assert growth.hydras(ai) == 12
    ai.enemy_units = [enemy("SIEGETANKSIEGED")]
    growth.observe(ai)
    assert growth.hydras(ai) == 6
    ai.time += 60
    assert growth.hydras(ai) == 0


@pytest.mark.parametrize("direction", [1, -1])
def test_site_skips_thin_hostile_blocked_and_enemy_side(direction):
    ai = economy((1, 8, 8, 8, 8))
    ai.townhalls = []
    ai.start_location = (0, 0)
    ai.enemy_start_locations = [(direction * 144, 0)]
    for m in ai.mineral_field:
        m.position = (direction * m.position[0], 0)
    sites = [(direction * i, 0) for i in (0, 20, 40, 80, 60)]
    ai.is_visible = lambda p: True
    ai.enemy_units = [Record(is_visible=True, is_hallucination=False, position=sites[1])]
    ai.base_townhall_type = "HATCHERY"
    ai.location_is_blocked = lambda mediator, p: p == sites[2]
    med = Record(
        get_own_expansions=[(p, 0) for p in sites],
        get_ground_grid=None,
        is_position_safe=lambda **kw: True,
        can_place_structure=lambda **kw: True,
    )
    assert next_site(ai, med) == sites[-1]
    ai.expansion_retry = {sites[-1]: 901}
    assert next_site(ai, med) is None
