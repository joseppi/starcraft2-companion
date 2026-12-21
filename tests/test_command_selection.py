"""Synthetic replay selections through the compiler and Replay Map event handlers."""

from types import SimpleNamespace

import pytest
from sc2reader.data import Unit

from companion.opponents.moves import recorded_move, selected_commands
from companion.replay_motion import orders
from tools.drop_benchmark import first_drop
from tools.inspect_benchmarks import extract


def replay(*events):
    player = SimpleNamespace(pid=1)
    for frame, event in enumerate(events, 1):
        event.frame = frame
        event.player = player
    return SimpleNamespace(entities=[player], game_events=events)


def select(*tags, mode="None", data=None):
    return SimpleNamespace(
        name="SelectionEvent",
        control_group=10,
        mask_type=mode,
        mask_data=data,
        objects=[Unit(tag) for tag in tags],
    )


def group(name, mode="None", data=None):
    return SimpleNamespace(name=name, control_group=2, mask_type=mode, mask_data=data)


def move():
    return SimpleNamespace(
        name="TargetPointCommandEvent", ability_name="Move", flag={}, location=(10, 20)
    )


def selections(game):
    return [
        None if units is None else [unit.id for unit in units]
        for _, units in selected_commands(game, 1, len(game.game_events))
    ]


@pytest.mark.parametrize(
    "mode, data, expected",
    [
        ("None", None, [11, 22, 33, 44]),
        ("Mask", [False, True], [11, 33, 44]),
        ("ZeroIndices", [1], [22, 44]),
        ("OneIndices", [1], [11, 33, 44]),
        ("OneIndices", [2, 0, 2], [22, 44]),
    ],
)
def test_selection_mask_is_applied_before_adding_units(mode, data, expected):
    game = replay(select(11, 22, 33), select(44, mode=mode, data=data), move())
    assert selections(game) == [expected]
    assert not hasattr(game.entities[0], "selection")


def test_control_group_add_updates_members_but_filtered_recall_preserves_them():
    game = replay(
        select(11, 22, 33),
        group("SetControlGroupEvent"),
        select(44, mode="ZeroIndices", data=[]),
        group("AddToControlGroupEvent", "OneIndices", [1]),
        group("GetControlGroupEvent", "OneIndices", [0]),
        move(),
        group("GetControlGroupEvent"),
        move(),
        group("DeleteControlGroupEvent"),
        group("GetControlGroupEvent"),
        move(),
    )
    assert selections(game) == [[33, 44], [11, 33, 44], []]


def test_replay_motion_ignores_deselected_units():
    game = replay(select(11, 22, 33), select(44, mode="OneIndices", data=[1]), move())
    owners = {1: {11: 10, 22: 10, 33: 10, 44: 10}}
    assert set(orders(game, owners, set())) == {11, 33, 44}


def test_recorded_move_waits_for_six_selected_zerglings():
    initial = select(11, 22, 33, 44, 55, 66)
    reinforcement = select(77)
    game = replay(initial, select(mode="OneIndices", data=[1]), move(), reinforcement, move())
    for unit in initial.objects + reinforcement.objects:
        unit.owner = game.entities[0]
        unit.type_history[0] = SimpleNamespace(name="Zergling")
    plan = {
        "style": "Pressure",
        "race": "Zerg",
        "pid": 1,
        "origin": (0, 0),
        "other": (10, 20),
        "cutoff": 5,
        "goals": [{"kind": "ZERGLING", "count": 7, "end": 1}],
    }
    assert recorded_move(game, plan) == {
        "intent": "speed",
        "loop": 5,
        "group": 6,
        "ability": "Move",
    }


@pytest.mark.parametrize("data", [[-1], [3], [True], [1.0], ["1"], [None], [[]], None])
def test_bad_removal_marks_selection_unreliable_until_motion_resets(data):
    game = replay(
        select(11, 22, 33),
        select(mode="OneIndices", data=data),
        move(),
        select(44, mode="ZeroIndices", data=[]),
        move(),
    )
    assert selections(game) == [None, None]
    owners = {1: {11: 10, 22: 10, 33: 10, 44: 10}}
    assert set(orders(game, owners, set())) == {44}


@pytest.mark.parametrize("damage", ["SelectionEvent", "AddToControlGroupEvent"])
def test_resetting_active_selection_cannot_repair_a_damaged_saved_group(damage):
    bad = group(damage, "OneIndices", [1])
    bad.objects = []
    game = replay(
        select(11),
        group("SetControlGroupEvent"),
        select(22, mode="ZeroIndices", data=[]),
        bad,
        move(),
        select(33, mode="ZeroIndices", data=[]),
        move(),
        group("GetControlGroupEvent"),
        move(),
        select(44, mode="ZeroIndices", data=[]),
        group("SetControlGroupEvent"),
        select(55, mode="ZeroIndices", data=[]),
        group("GetControlGroupEvent"),
        move(),
    )
    assert selections(game) == [None] * 4
    owners = {1: dict.fromkeys((11, 22, 33, 44, 55), 20)}
    commands = orders(game, owners, set())
    assert {tag: [order.frame for order in rows] for tag, rows in commands.items()} == {
        33: [7],
        44: [14],
    }


def test_group_copied_from_bad_selection_recovers_only_after_a_clean_rebuild():
    game = replay(
        select(11),
        select(mode="OneIndices", data=[4]),
        group("SetControlGroupEvent"),
        select(22, mode="ZeroIndices", data=[]),
        group("AddToControlGroupEvent"),
        group("GetControlGroupEvent"),
        move(),
        group("DeleteControlGroupEvent"),
        select(33, mode="ZeroIndices", data=[]),
        group("AddToControlGroupEvent"),
        select(44, mode="ZeroIndices", data=[]),
        group("GetControlGroupEvent"),
        move(),
    )
    owners = {1: dict.fromkeys((11, 22, 33, 44), 20)}
    assert set(orders(game, owners, set())) == {33}


def marine_drop(*reselected, slot=1):
    def birth(tag, kind, owner=1):
        return SimpleNamespace(
            name="UnitBornEvent",
            unit_id=tag,
            unit_type_name=kind,
            control_pid=owner,
            frame=0,
            location=(0, 0) if owner == 1 else (100, 100),
        )

    load = move()
    load.name, load.target = "TargetUnitCommandEvent", Unit(22)
    flight, unload, attack = move(), move(), move()
    flight.location = unload.location = attack.location = (90, 90)
    unload.ability_name = "UnloadTargetMedivac"
    attack.ability_name = "Attack"
    game = replay(
        select(11, 22),
        select(mode="OneIndices", data=[1]),
        group("SetControlGroupEvent"),
        select(12),
        load,
        select(22, mode="ZeroIndices", data=[]),
        flight,
        unload,
        group("DeleteControlGroupEvent"),
        select(*reselected, mode="ZeroIndices", data=[]),
        group("AddToControlGroupEvent"),
        group("GetControlGroupEvent"),
        attack,
    )
    for event in game.game_events:
        event.pid = slot
    game.events = [
        birth(1, "CommandCenter"),
        birth(2, "Hatchery", 2),
        birth(11, "Marine"),
        birth(12, "Marine"),
        birth(22, "Medivac"),
        *game.game_events,
    ]
    return game


def test_deleted_control_group_cannot_prove_a_drop_with_a_missing_marine():
    game = marine_drop(12)
    assert selections(game) == [[11, 12], [22], [22], [12]]
    with pytest.raises(ValueError, match="No matching load"):
        first_drop(game, 1)


def test_inspector_keeps_only_the_marine_added_after_group_deletion():
    # The inspector numbers our own units from zero, including the Command Center.
    assert extract(marine_drop(12), 1)["orders"][-1][1] == [2]


def test_drop_follows_the_participant_when_observers_shift_lobby_slots():
    game = marine_drop(11, 12, slot=3)
    assert selections(game)[-1] == [11, 12]
    assert first_drop(game, 1).marines == 2
