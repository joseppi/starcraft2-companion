"""ByuN opening observations, using only synthetic SC2 protocol messages."""

from unittest.mock import Mock

import pytest
from s2clientprotocol import raw_pb2 as raw
from s2clientprotocol import sc2api_pb2 as sc

from companion.play.telemetry import Event, Sample, Tracker, unit_names

BASE = {19: "SupplyDepot", 20: "Refinery", 21: "Barracks"}
TYPES = {
    **BASE,
    18: "CommandCenter",
    36: "CommandCenterFlying",
    130: "PlanetaryFortress",
    132: "OrbitalCommand",
    134: "OrbitalCommandFlying",
    22: "EngineeringBay",
    27: "Factory",
    28: "Starport",
    43: "FactoryFlying",
    44: "StarportFlying",
    37: "BarracksTechLab",
    38: "BarracksReactor",
    39: "FactoryTechLab",
    40: "FactoryReactor",
    42: "StarportReactor",
}


def catalog(types=TYPES, tech=True):
    data = sc.ResponseData()
    for uid, name in types.items():
        unit = data.units.add(unit_id=uid, name=name)
        if tech and name == "OrbitalCommand":
            unit.ability_id = 1516
    if tech:
        data.upgrades.add(upgrade_id=15, name="Stimpack", ability_id=730)
    game = Mock()
    game.request.return_value = data
    names = unit_names(game)
    game.request.assert_called_once_with("data", unit_type_id=True, upgrade_id=True)
    return names


@pytest.mark.parametrize(
    ("race", "types", "expected"),
    [
        (
            "Terran",
            {
                "SupplyDepot": 100,
                "Refinery": 75,
                "Barracks": 150,
                "CommandCenter": 400,
                "OrbitalCommand": 550,
                "PlanetaryFortress": 550,
                "BarracksTechLab": 50,
                "BarracksFlying": 300,
            },
            {
                "Supply Depot": 100,
                "Refinery": 75,
                "Barracks": 150,
                "Command Center": 400,
                "Orbital Command": 150,
                "Planetary Fortress": 150,
                "Barracks Tech Lab": 50,
                "Stimpack": 100,
            },
        ),
        (
            "Zerg",
            {
                "Drone": 50,
                "Hatchery": 325,
                "Lair": 475,
                "Extractor": 75,
                "SpawningPool": 250,
                "Overlord": 100,
                "NydusCanal": 75,
            },
            {
                "Hatchery": 275,
                "Extractor": 25,
                "Spawning Pool": 200,
                "Overlord": 100,
                "Nydus Worm": 75,
            },
        ),
        (
            "Protoss",
            {"Nexus": 400, "Pylon": 100, "Gateway": 150, "WarpGate": 500},
            {"Nexus": 400, "Pylon": 100, "Gateway": 150},
        ),
    ],
)
def test_practice_uses_the_minerals_paid_at_construction_start(race, types, expected):
    data = sc.ResponseData()
    for uid, (name, cost) in enumerate(types.items(), 1):
        data.units.add(unit_id=uid, name=name, mineral_cost=cost, available=True)
    data.upgrades.add(upgrade_id=15, name="Stimpack", ability_id=730, mineral_cost=100)
    game = Mock()
    game.request.return_value = data
    names = unit_names(game, race=race, targets=expected)
    tracker = Tracker(1, names)
    assert dict(tracker.read(frame(10)).mineral_costs) == expected
    assert tracker.read(frame(20)).mineral_costs is names.mineral_costs
    game.request.assert_called_once_with("data", unit_type_id=True, upgrade_id=True)


def unit(tag, kind, progress=1, orders=(), **kw):
    return raw.Unit(
        tag=tag,
        unit_type=kind,
        owner=1,
        alliance=raw.Self,
        display_type=raw.Visible,
        build_progress=progress,
        orders=[{"ability_id": ability, "progress": done} for ability, done in orders],
        **kw,
    )


def frame(loop, *units, dead=(), upgrades=()):
    return sc.ResponseObservation(
        observation={
            "game_loop": loop,
            "player_common": {"player_id": 1},
            "raw_data": {
                "units": units,
                "event": {"dead_units": dead},
                "player": {"upgrade_ids": upgrades},
            },
        }
    )


@pytest.fixture
def tracker():
    return Tracker(1, catalog())


def test_capabilities_come_from_the_match_and_reset_with_a_new_tracker(tracker):
    expected = frozenset({"Supply Depot", "Refinery", "Barracks"})
    assert Sample(1, 0, 0, 0, 0, 0, ()).tracked == expected
    assert Tracker(1, catalog(BASE)).read(frame(1)).tracked == expected
    without_tech = Tracker(1, catalog(tech=False)).read(frame(1))
    assert "Orbital Command" not in without_tech.tracked
    assert "Stimpack" not in without_tech.tracked
    assert tracker.read(frame(1)).tracked == expected | {
        "Command Center",
        "Factory",
        "Starport",
        "Engineering Bay",
        "Barracks Tech Lab",
        "Barracks Reactor",
        "Factory Tech Lab",
        "Factory Reactor",
        "Orbital Command",
        "Stimpack",
    }
    with pytest.raises(RuntimeError, match="required Terran"):
        catalog({19: "SupplyDepot"})


def test_home_reserves_number_one_even_if_expansion_seen_first(tracker):
    assert tracker.read(frame(2232, unit(2, 18, 0.1), unit(1, 18))).events == (
        Event(2232, "Command Center", 2, "started"),
        Event(2232, "Command Center", 1, "present"),
    )
    assert tracker.read(frame(3832, unit(1, 36), unit(2, 18))).events == (
        Event(3832, "Command Center", 2, "complete"),
    )
    assert not tracker.read(frame(3900, unit(2, 130), unit(1, 18))).events
    assert tracker.read(frame(7963, unit(3, 18, 0.2))).events == (
        Event(7963, "Command Center", 3, "started"),
    )


def test_flying_alias_does_not_establish_a_start_or_foundation_capability():
    names = catalog({**BASE, 43: "FactoryFlying", 134: "OrbitalCommandFlying"})
    sample = Tracker(1, names).read(frame(42, unit(1, 43, 0.2), unit(2, 134, 0.4)))
    assert sample.tracked == frozenset({"Supply Depot", "Barracks", "Refinery"})
    assert [e.state for e in sample.events] == ["present", "present", "present"]


def test_orbital_type_can_prove_a_morph_even_without_ability_metadata():
    observer = Tracker(1, catalog(tech=False))
    home = observer.read(frame(0, unit(1, 18)))
    assert "Orbital Command" not in home.tracked
    assert not observer.read(frame(10, unit(1, 18, orders=[(1516, 0.2)]))).events
    morph = observer.read(frame(11, unit(1, 132, 0.3)))
    assert "Orbital Command" in morph.tracked
    assert morph.events == (Event(11, "Orbital Command", 1, "started"),)
    assert observer.read(frame(12, dead=[1])).events == (
        Event(12, "Orbital Command", 1, "interrupted"),
        Event(12, "Command Center", 1, "lost"),
    )


@pytest.mark.parametrize(
    "kind, name, loop, alternate",
    [(27, "Factory", 3233, 43), (28, "Starport", 4383, 44), (22, "Engineering Bay", 5640, 22)],
)
def test_new_foundations_are_timed_once_by_tag(tracker, kind, name, loop, alternate):
    start = frame(loop, unit(10, kind, 0.001))
    assert tracker.read(start).events == (Event(loop, name, 1, "started"),)
    assert not tracker.read(start).events
    assert tracker.read(frame(loop + 960, unit(10, kind))).events == (
        Event(loop + 960, name, 1, "complete"),
    )
    assert not tracker.read(frame(loop + 970, unit(10, alternate))).events
    assert not tracker.read(frame(loop + 980, unit(10, kind))).events


def test_orbital_uses_progress_not_a_queued_order_or_a_completed_morph(tracker):
    tracker.read(frame(0, unit(1, 18)))
    assert not tracker.read(frame(100, unit(1, 18, orders=[(1516, 0)]))).events
    assert not tracker.read(frame(200, unit(1, 18, orders=[(524, 0.5), (1516, 0.2)]))).events
    assert tracker.read(frame(1949, unit(1, 18, orders=[(1516, 0.01)]))).events == (
        Event(1949, "Orbital Command", 1, "started"),
    )
    assert not tracker.read(frame(2000, unit(1, 18, orders=[(1516, 0.2)]))).events
    assert tracker.read(frame(2508, unit(1, 132))).events == (
        Event(2508, "Orbital Command", 1, "complete"),
    )
    assert not tracker.read(frame(2510, unit(1, 134))).events
    tracker.read(frame(3832, unit(2, 18)))
    assert tracker.read(frame(3843, unit(2, 18, orders=[(1516, 0.01)]))).events == (
        Event(3843, "Orbital Command", 2, "started"),
    )
    assert Tracker(1, catalog()).read(frame(3000, unit(1, 132))).events == (
        Event(3000, "Command Center", 1, "present"),
        Event(3000, "Orbital Command", 1, "present"),
    )


def test_active_orbital_morph_can_omit_progress_on_the_retail_client(tracker):
    tracker.read(frame(0, unit(1, 18)))
    base = unit(1, 18)
    base.orders.add(ability_id=1516)
    assert not tracker.read(frame(100, base)).events
    base.is_active = True
    base.orders[0].progress = 0
    assert not tracker.read(frame(104, base)).events
    base.orders[0].ClearField("progress")
    assert tracker.read(frame(108, base)).events == (Event(108, "Orbital Command", 1, "started"),)
    assert not tracker.read(frame(112, base)).events
    assert tracker.read(frame(668, unit(1, 132))).events == (
        Event(668, "Orbital Command", 1, "complete"),
    )


@pytest.mark.parametrize(
    "race,home,producer,raw_name,label",
    [
        (
            "Terran",
            "CommandCenter",
            "EngineeringBay",
            "TerranInfantryWeaponsLevel1",
            "Infantry Weapons Level 1",
        ),
        ("Protoss", "Nexus", "CyberneticsCore", "WarpGateResearch", "Warp Gate research"),
        ("Protoss", "Nexus", "Forge", "ProtossGroundArmorsLevel2", "Protoss Ground Armor Level 2"),
        ("Zerg", "Hatchery", "SpawningPool", "ZerglingMovementSpeed", "Metabolic Boost"),
        ("Zerg", "Hatchery", "Lair", "overlordspeed", "Pneumatized Carapace"),
    ],
)
def test_replay_research_uses_own_active_orders_and_completion_ids(
    race, home, producer, raw_name, label
):
    data = sc.ResponseData()
    for uid, name in {**BASE, 101: home, 102: producer}.items():
        data.units.add(unit_id=uid, name=name)
    data.upgrades.add(upgrade_id=103, name=raw_name, ability_id=104, mineral_cost=125)
    game = Mock()
    game.request.return_value = data
    names = unit_names(game, race=race, targets=(label,))
    assert (label, 125) in names.mineral_costs
    tracker = Tracker(1, names)
    assert label in tracker.tracked
    tracker.read(frame(1, unit(1, 101), unit(2, 102)))
    active = unit(2, 102, orders=[(104, 0.1)])
    active.owner = 2
    assert not tracker.read(frame(2, active)).events
    assert not tracker.read(frame(3, unit(2, 102, orders=[(103, 0.5), (104, 0.1)]))).events
    assert not tracker.read(frame(4, unit(2, 102, orders=[(104, 0)]))).events
    active.owner = 1
    assert tracker.read(frame(5, active)).events == (Event(5, label, 1, "started"),)
    assert tracker.read(frame(6, upgrades=[103])).events == (Event(6, label, 1, "complete"),)
    assert not tracker.read(frame(7, upgrades=[103])).events
    assert not unit_names(game, race=race).research


def test_stim_requires_active_research_on_own_completed_barracks_lab(tracker):
    tracker.read(frame(1, unit(1, 37), unit(2, 39)))
    assert not tracker.read(frame(2, unit(1, 37, orders=[(731, 0.8), (730, 0.2)]))).events
    assert not tracker.read(frame(3, unit(1, 37, orders=[(730, 0)]))).events
    assert not tracker.read(frame(4, unit(2, 39, orders=[(730, 0.5)]))).events
    active = unit(1, 37, orders=[(730, 0.02)])
    assert tracker.read(frame(3984, active)).events == (Event(3984, "Stimpack", 1, "started"),)
    assert not tracker.read(frame(3990, active)).events
    assert tracker.read(frame(6704, upgrades=[15])).events == (
        Event(6704, "Stimpack", 1, "complete"),
    )
    assert not tracker.read(frame(6705, active, upgrades=[15])).events
    assert Tracker(1, catalog()).read(frame(7200, upgrades=[15])).events == (
        Event(7200, "Stimpack", 1, "present"),
    )


def test_addons_keep_their_first_producer_through_detach_and_transfer(tracker):
    for kind, name, loop in [
        (38, "Barracks Reactor", 2667),
        (37, "Barracks Tech Lab", 3529),
        (40, "Factory Reactor", 4478),
        (39, "Factory Tech Lab", 5822),
    ]:
        assert tracker.read(frame(loop, unit(kind, kind, 0.02))).events == (
            Event(loop, name, 1, "started"),
        )
        assert tracker.read(frame(loop + 1, unit(kind, kind))).events == (
            Event(loop + 1, name, 1, "complete"),
        )
    assert not tracker.read(frame(5900, unit(40, 6), unit(37, 5))).events
    assert not tracker.read(frame(5910, unit(40, 42), unit(37, 39))).events
    assert tracker.read(frame(6000, unit(7, 39, 0.2))).events == (
        Event(6000, "Factory Tech Lab", 2, "started"),
    )


def test_new_types_ignore_foreign_hidden_or_ambiguous_units(tracker):
    foreign = unit(3, 37, orders=[(730, 0.5)])
    foreign.owner = 2
    hidden = unit(4, 18, orders=[(1516, 0.5)])
    hidden.display_type = raw.Hidden
    incomplete = unit(5, 28)
    incomplete.ClearField("build_progress")
    ghost = unit(6, 27, 0.2, is_hallucination=True)
    assert not tracker.read(frame(30, foreign, hidden, incomplete, ghost, unit(7, 27, -1))).events
