"""Production choices in the marked Terran economy."""

from collections import Counter

import pytest

from tools.replay_bots.reviewed_army import addon_goal, terran_choices


@pytest.mark.parametrize(
    ("producer", "total", "labs", "reactors", "expected"),
    [
        ("BARRACKS", 3, 0, 2, "TECHLAB"),
        ("BARRACKS", 5, 1, 1, "REACTOR"),
        ("BARRACKS", 8, 1, 5, "TECHLAB"),
        ("BARRACKS", 8, 2, 6, None),
        ("FACTORY", 3, 1, 1, "TECHLAB"),
        ("FACTORY", 3, 2, 0, "REACTOR"),
        ("FACTORY", 3, 2, 1, None),
        ("STARPORT", 3, 0, 0, "REACTOR"),
        ("STARPORT", 3, 0, 1, None),
    ],
)
def test_addon_distribution(producer, total, labs, reactors, expected):
    assert addon_goal(producer, total, labs, reactors) == expected


def test_reactor_factory_keeps_training_beside_tank_lab():
    counts = Counter(SIEGETANK=4, HELLION=9)
    assert terran_choices("FACTORY", True, counts, 0) == ("SIEGETANK",)
    assert terran_choices("FACTORY", False, counts, 0) == ("HELLION",)
    counts["HELLION"] += 1
    assert not terran_choices("FACTORY", False, counts, 0)


def test_support_caps_include_pending_and_do_not_displace_marines():
    counts = Counter(MARINE=50, MEDIVAC=7)
    assert terran_choices("STARPORT", False, counts, 0) == ["MEDIVAC"]
    counts["MEDIVAC"] += 1
    assert not terran_choices("STARPORT", False, counts, 0)
    assert terran_choices("STARPORT", False, counts, 3) == ["VIKINGFIGHTER"]
    counts["VIKINGFIGHTER"] = 4
    assert not terran_choices("STARPORT", False, counts, 3)
    assert terran_choices("BARRACKS", True, counts, 0) == ("MARAUDER", "MARINE")
    assert terran_choices("BARRACKS", False, counts, 0) == ("MARINE",)


@pytest.mark.parametrize(
    ("needed", "room", "upgrade", "expected"),
    [
        (2, 8, True, [(4, "SCV"), (5, "SCV")]),
        (3, 1, True, [(4, "SCV"), (5, "ORBITALCOMMAND")]),
        (1, 0, False, []),
        (0, 0, True, [(5, "ORBITALCOMMAND")]),
        (-2, 0, True, [(5, "ORBITALCOMMAND")]),
    ],
)
def test_hall_orders_only_use_unclaimed_grounded_sites(needed, room, upgrade, expected):
    from types import SimpleNamespace as Unit

    from tools.replay_bots.reviewed_army import hall_orders

    def hall(tag, name="COMMANDCENTER", *, flying=False):
        return Unit(tag=tag, type_id=Unit(name=name), is_flying=flying)

    halls = [hall(1), hall(2, flying=True), hall(5), hall(4, "ORBITALCOMMAND")]
    orders = hall_orders(halls, {1}, needed, room, upgrade)
    assert [(actor.tag, goal) for actor, goal in orders] == expected
