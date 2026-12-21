"""Capacity decisions use our own observed bases, buildings and queues."""

from types import SimpleNamespace as Record

import pytest

from tools.replay_bots.field_economy import expansion_site, growth, mineral_bases, next_facility


def building(kind, x=10, *, ready=True, flying=False, reactor=False):
    return Record(
        type_id=Record(name=kind),
        position=(x, 20),
        is_ready=ready,
        is_flying=flying,
        has_reactor=reactor,
    )


def test_only_distinct_usable_mineral_lines_count_toward_production():
    sites = [(x, 20) for x in range(10, 170, 20)]
    capital = building("ORBITALCOMMAND")
    third = building("COMMANDCENTER", 50)
    ai = Record(
        expansion_locations_list=sites,
        mineral_field=[
            Record(position=(x, 27), is_visible=True, mineral_contents=500) for x, _ in sites
        ],
        townhalls=[
            capital,
            building("ORBITALCOMMAND", 30),
            third,
            building("COMMANDCENTER", 70, ready=False),
            building("ORBITALCOMMANDFLYING", 90, flying=True),
            building("COMMANDCENTER", 118),
            building("COMMANDCENTER", 130),
            building("COMMANDCENTER", 150),
        ],
    )
    ai.mineral_field[-2].mineral_contents = 0
    ai.mineral_field[-1].is_visible = False
    assert mineral_bases(ai) == {sites[0]: capital, sites[1]: ai.townhalls[1], sites[2]: third}
    third.position = (19, 20)
    assert len(mineral_bases(ai)) == 2


@pytest.mark.parametrize("terran", [True, False])
def test_three_bases_need_eight_lines_even_if_earlier_growth_was_slow(terran):
    primary = "BARRACKS" if terran else "GATEWAY"
    structures = [building(primary) for _ in range(5)]
    structures += [building(primary if terran else "WARPGATE") for _ in range(2)]
    assert next_facility(terran, 2, structures) is None
    assert next_facility(terran, 3, structures) == primary
    structures.append(building(primary, ready=False))
    assert next_facility(terran, 3, structures) is None
    assert next_facility(terran, 3, structures * 2) is None


def test_fourth_adds_tank_production_even_with_an_existing_reactor_factory():
    structures = [building("BARRACKS") for _ in range(8)]
    structures.extend([building("FACTORY", reactor=True), building("FACTORY")])
    assert next_facility(True, 3, structures) is None
    assert next_facility(True, 4, structures) == "FACTORY"
    structures.append(building("FACTORY", ready=False))
    assert next_facility(True, 4, structures) is None


def test_existing_second_robotics_facility_satisfies_fourth_base_goal():
    structures = [building("WARPGATE") for _ in range(10)] + [building("ROBOTICSFACILITY")]
    assert next_facility(False, 4, structures) == "ROBOTICSFACILITY"
    structures.append(building("ROBOTICSFACILITY"))
    assert next_facility(False, 4, structures) is None


@pytest.mark.parametrize(
    "halls,lines,workers,target",
    [
        (1, 1, 16, (22, 2)),
        (2, 2, 31, (44, 3)),
        (3, 3, 53, (66, 0)),
        (3, 3, 54, (66, 4)),
        (4, 3, 66, (66, 5)),
        (4, 4, 80, (80, 0)),
        (5, 3, 70, (66, 6)),
        (0, 0, 10, (22, 1)),
    ],
)
def test_growth_replaces_depleted_halls_one_at_a_time(halls, lines, workers, target):
    ai = Record(
        townhalls=[building("NEXUS", x=20 * i) for i in range(halls)], supply_workers=workers
    )
    assert growth(ai, lines) == target


@pytest.mark.parametrize("reason", ["transfer", "flying", "building"])
def test_one_base_in_transit_prevents_a_second_order(reason):
    ai = Record(townhalls=[building("ORBITALCOMMAND") for _ in range(3)], supply_workers=65)
    ai.expansion_transfer = Record(pending=reason == "transfer")
    if reason == "flying":
        ai.townhalls.append(building("ORBITALCOMMANDFLYING", flying=True))
    if reason == "building":
        ai.townhalls.append(building("COMMANDCENTER", ready=False))
    assert growth(ai, 3) == (66, 0)


def test_next_growth_does_not_consume_a_spare_hall_or_send_builders_into_danger():
    sites = [(x, 0) for x in (10, 30, 50, 70, 90, 110, 130, 170)]
    hall = building("COMMANDCENTER")
    hall.position = sites[0]
    ai = Record(
        townhalls=[hall],
        start_location=(0, 0),
        enemy_start_locations=[(300, 0)],
        mineral_field=[Record(position=(x, 6), mineral_contents=500) for x, y in sites if x != 30],
        base_townhall_type="COMMANDCENTER",
        location_is_blocked=lambda med, site: site[0] == 50,
        is_visible=lambda point: True,
        enemy_units=[Record(is_visible=True, position=(90, 5), is_hallucination=False)],
        enemy_structures=[],
    )
    med = Record(
        get_own_expansions=[(site, i) for i, site in enumerate(sites)],
        get_ground_grid=[],
        is_position_safe=lambda grid, position: position[0] != 70,
        can_place_structure=lambda position, structure_type: position[0] != 110,
    )
    assert expansion_site(ai, med) == (130, 0)
    med.get_own_expansions.remove(((130, 0), 6))
    assert expansion_site(ai, med) is None


def test_a_committed_attack_can_replace_a_lost_second_line_but_never_start_a_third():
    ai = Record(townhalls=[building("NEXUS")], supply_workers=34)
    assert growth(ai, 1, limit=2) == (22, 2)
    ai.townhalls.append(building("NEXUS", 30))
    assert growth(ai, 2, limit=2) == (44, 0)
    ai.townhalls.append(building("NEXUS", 50))
    assert growth(ai, 3, limit=2) == (66, 0)


def test_raw_capacity_separates_mining_from_queue_and_warp_cooldown():
    from tools.replay_bots.field_economy import capacity_sample

    raw = Record(
        tag=42,
        pos=Record(x=5.5, y=19.5),
        is_flying=False,
        assigned_harvesters=16,
        ideal_harvesters=14,
        orders=[1, 2],
        add_on_tag=23,
        is_powered=False,
        build_progress=1.0,
    )
    assert capacity_sample(raw, "ORBITALCOMMAND") == {
        "tag": 42,
        "kind": "ORBITALCOMMAND",
        "xy": (5.5, 19.5),
        "workers": 16,
        "ideal": 14,
    }
    assert capacity_sample(raw, "HATCHERY")["ideal"] == 14
    assert capacity_sample(raw, "EXTRACTOR")["workers"] == 16
    assert capacity_sample(raw, "FACTORY")["addon"] == 23
    assert capacity_sample(raw, "BARRACKS")["queued"] == 2
    assert capacity_sample(raw, "ROBOTICSFACILITY")["powered"] is False
    assert "queued" not in capacity_sample(raw, "WARPGATE")
    assert capacity_sample(raw, "MARINE") is None
    raw.build_progress = 0.75
    assert capacity_sample(raw, "STARPORT") is None
    raw.build_progress = 1.0
    raw.is_flying = True
    assert capacity_sample(raw, "COMMANDCENTER") is None


@pytest.mark.parametrize(
    "seconds,halls,lines,workers,bank,next_total",
    [
        (565, 4, 4, 78, 2000, 0),
        (600, 4, 4, 69, 900, 5),
        (600, 4, 4, 59, 900, 0),
        (600, 4, 4, 79, 400, 0),
        (745, 5, 5, 79, 2000, 0),
        (750, 5, 5, 79, 2000, 6),
        (962, 6, 6, 79, 2000, 7),
        (970, 7, 7, 79, 3000, 0),
        (980, 7, 2, 44, 400, 8),
        (1100, 8, 3, 66, 600, 9),
    ],
)
def test_mature_macro_expands_gradually_and_replaces_dry_lines(
    seconds, halls, lines, workers, bank, next_total
):
    ai = Record(
        time=seconds,
        townhalls=[building("NEXUS", 20 * i) for i in range(halls)],
        supply_workers=workers,
        minerals=bank,
    )
    target, total = growth(ai, lines)
    assert total == next_total and target == min(80, 22 * lines)
    assert growth(ai, lines, limit=2)[1] == 0


def test_a_long_game_keeps_the_pending_hall_exclusive():
    ai = Record(
        time=1120,
        supply_workers=80,
        minerals=5000,
        townhalls=[building("NEXUS", x=20 * i) for i in range(6)],
        expansion_transfer=Record(pending=True),
    )
    assert growth(ai, 4) == (80, 0)
    ai.expansion_transfer.pending = False
    ai.townhalls[0].is_ready = False
    assert growth(ai, 4) == (80, 0)
    ai.townhalls[0].is_ready = True
    assert growth(ai, 4) == (80, 7)


def test_scaled_terran_mix_counts_foundations_flights_and_blocked_requests():
    factories = [building("FACTORY", reactor=True), building("FACTORY")]
    structures = [building("BARRACKS") for _ in range(7)] + factories + [building("STARPORT")]

    def choose(*waiting):
        return next_facility(True, 4, structures, scaled=True, waiting=waiting)

    assert choose() == "STARPORT"
    assert choose("STARPORT") == "FACTORY"
    assert choose("STARPORT", "FACTORY") == "BARRACKS"
    structures.extend(
        [
            building("STARPORT", ready=False),
            building("STARPORTFLYING", flying=True),
            building("FACTORY", ready=False),
            building("BARRACKS"),
        ]
    )
    assert not choose()
    assert next_facility(True, 2, structures, scaled=True) is None
    assert next_facility(False, 4, structures, scaled=True) == "GATEWAY"
