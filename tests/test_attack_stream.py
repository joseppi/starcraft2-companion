"""Selection evidence must be identical across the full and fast replay paths."""

from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sc2reader.decoders import BitPackedDecoder
from sc2reader.readers import GameEventsReader_80669

from companion.browsing import attack_orders
from companion.browsing.attack_orders import ORDER_LIMIT, AttackOrders, Command
from companion.opponents.tracker import LIMIT


def event(name, frame, pid=2, **fields):
    return SimpleNamespace(name=name, frame=frame, player=SimpleNamespace(pid=pid), **fields)


def selection(frame, tags, pid=2, *, group=10, mode="ZeroIndices", mask=()):
    return event(
        "SelectionEvent",
        frame,
        pid,
        control_group=group,
        mask_type=mode,
        mask_data=mask,
        new_unit_ids=tags,
    )


def order(frame, ability="Attack", pid=2, name="TargetPointCommandEvent", **fields):
    return event(name, frame, pid, ability_name=ability, **fields)


def orders(*items, frames=ORDER_LIMIT):
    return AttackOrders(SimpleNamespace(game_events=items, frames=frames), {2, 5})


def test_game_event_index_queue_target_and_one_private_read():
    # Synthetic protocol records. One unmaterialized manager reset, an observer
    # selection, a player selection, a queued attack at (10, 6), a target update.
    wire = bytes.fromhex(
        "00270900000000 0420ac0006000000 0427ac000600010110010002020000000900000007 "
        "04270b000082002e400a00006000800000000000000000 04c718400001008000000000"
    )
    reader = GameEventsReader_80669()
    original = reader.read_selection_bitmask
    archive = SimpleNamespace(read_file=Mock(return_value=wire))
    replay = SimpleNamespace(
        frames=100,
        archive=archive,
        _get_reader=lambda key: reader,
        human={0: SimpleNamespace(pid=8), 7: SimpleNamespace(pid=2)},
        datapack=SimpleNamespace(abilities={1472: SimpleNamespace(name="Attack")}),
        game_events=[order(1)],  # Prefer corrected raw masks even on a full decode.
    )
    recorded = AttackOrders(replay, {2})
    assert not archive.read_file.called
    assert recorded.groups == ((2, 2, (7, 9)),)
    assert recorded.commands == (Command(2, 3, 2, "Attack", (7, 9), (10, 6), None, False, True),)
    assert recorded.selections == {2: [(3, frozenset({7, 9}))]}
    assert recorded.commands is recorded.commands and recorded.groups is recorded.groups
    with pytest.raises(FrozenInstanceError):
        recorded.commands[0].pid = 8
    archive.read_file.assert_called_once()
    assert reader.read_selection_bitmask == original and len(replay.game_events) == 1
    assert reader(wire, SimpleNamespace(opt={"debug": False}))[2].ability_id == 1472
    # Even though the attack decoded, truncated data after it invalidates the read.
    archive.read_file.return_value = wire[:-5]
    broken = AttackOrders(replay, {2})
    assert not broken.commands and not broken.groups and not broken.selections


@pytest.mark.parametrize(
    "offset, length, removed, tail",
    [
        (4, 33, [1, 6, 7, 12, 24, 25, 26, 27, 30], 4),
        (6, 33, [3, 6, 7, 14, 16, 24, 25, 26, 27], 6),
        (4, 49, [1, 6, 7, 12, 24, 25, 26, 27, 30, 33, 39, 40, 45], 0),
        (6, 71, [3, 6, 7, 14, 16, 24, 25, 26, 27, 35, 39, 47, 50, 55, 57, 60, 66, 70], 0),
    ],
)
def test_unaligned_masks_keep_each_32_bit_word_and_the_next_field(offset, length, removed, tail):
    # Selection deltas start the mask at bit 4, control group changes at bit 6.
    data = BitPackedDecoder(bytes.fromhex("c8 21 00 04 8f 22 02 10 92 04 01 29"))
    data.read_bits(offset)
    bits = attack_orders._mask_bits(data, length)
    assert len(bits) == length and [i for i, bit in enumerate(bits) if bit] == removed
    assert data.read_bits(3) == tail


def test_masks_apply_to_sorted_physical_tags_and_recalls_do_not_change_saved_groups():
    first = selection(1, [80, 5, 11, 40])
    read = orders(
        first,
        event("SetControlGroupEvent", 2, control_group=4),
        selection(3, [1], mode="OneIndices", mask=[2]),
        order(4),
        event(
            "GetControlGroupEvent", 5, control_group=4, mask_type="Mask", mask_data=[True, False]
        ),
        order(6),
        event("GetControlGroupEvent", 7, control_group=4, mask_type="None", mask_data=None),
        selection(8, [], mode="ZeroIndices", mask=[1, 3]),
        order(9),
    )
    assert [c.tags for c in read.commands] == [(1, 5, 11, 80), (11, 40, 80), (11, 80)]
    assert read.groups == (
        (2, 1, (5, 11, 40, 80)),
        (2, 3, (1, 5, 11, 80)),
        (2, 5, (11, 40, 80)),
        (2, 7, (5, 11, 40, 80)),
        (2, 8, (11, 80)),
    )
    assert not hasattr(first.player, "selection") and first.new_unit_ids == [80, 5, 11, 40]


def test_steal_uses_the_automatic_removal_once_and_keeps_each_player_separate():
    def recall(group):
        return event(
            "GetControlGroupEvent", 3, control_group=group, mask_type="None", mask_data=None
        )

    read = orders(
        selection(1, [11, 12, 13]),
        selection(1, [4, 5], 5),
        event("SetControlGroupEvent", 1, control_group=1),
        selection(2, [11]),
        event(
            "AddToControlGroupEvent",
            2,
            control_group=2,
            update_type=5,
            mask_type="None",
            mask_data=None,
        ),
        selection(2, [], group=1, mode="OneIndices", mask=[0]),
        recall(1),
        recall(1),
        order(3),
        order(3, pid=5),
        recall(2),
        order(3),
        event("DeleteControlGroupEvent", 3, control_group=2),
        recall(2),
        order(3),
    )
    assert [c.tags for c in read.commands] == [(12, 13), (4, 5), (11,), ()]
    assert read.groups == ((2, 1, (11, 12, 13)), (5, 1, (4, 5)), (2, 3, (12, 13)))


def test_direct_target_and_cancel_orders_preserve_loop_order_ignore_updates_and_unknowns():
    labels = [
        "Attack",
        "AttackMove",
        "RightClick",
        "Move",
        "Patrol",
        "LoadMedivac",
        "UnloadTargetMedivac",
        "UnloadTargetOverlord",
        "UnloadTargetWarpPrism",
        "GravitonBeam",
        "OracleRevelation",
        "LandCommandCenter",
        "LandOrbitalCommand",
    ]
    cancel = ["CancelBuilding", "Cancel", "CancelLast"]
    stream = orders(
        selection(1, [91, 94]),
        order(2, name="UpdateTargetUnitCommandEvent"),
        order(2, name="UpdateTargetPointCommandEvent"),
        order(2, "ResearchAdeptPiercingAttack"),
        *(
            order(
                3,
                a,
                name="TargetUnitCommandEvent",
                target_unit_id=i,
                location=(0, 3, 5),
                flags=i & 2,
            )
            for i, a in enumerate(labels)
        ),
        *(order(4, a, name="BasicCommandEvent") for a in cancel),
    )
    assert [c.ability for c in stream.commands] == labels + cancel
    for i, c in enumerate(stream.commands[: len(labels)]):
        assert c == Command(2, 3, 4 + i, labels[i], (91, 94), (0.0, 3.0), i, True, bool(i & 2))
    assert stream.commands[-1].xy is None and not stream.commands[-1].targeted
    assert len(stream.selections[2]) == 2


def test_two_horizons_and_a_short_recording_use_exact_loop_boundaries():
    stream = orders(
        selection(1, [9, 7]),
        order(LIMIT),
        order(LIMIT + 1),
        order(ORDER_LIMIT),
        selection(ORDER_LIMIT + 1, [13, 14]),
        order(ORDER_LIMIT + 1),
        frames=ORDER_LIMIT + 10,
    )
    assert [c.frame for c in stream.commands] == [LIMIT, LIMIT + 1, ORDER_LIMIT]
    assert stream.groups == ((2, 1, (7, 9)),)
    assert stream.selections == {2: [(LIMIT, frozenset({7, 9}))]}
    assert [c.frame for c in orders(order(2), order(3), frames=2).commands] == [2]


def test_target_reference_and_queue_flag_are_supported_in_in_memory_fixtures():
    command = order(
        3,
        "RightClick",
        name="TargetUnitCommandEvent",
        target=SimpleNamespace(id=32),
        flag={"queued": True},
    )
    read = orders(selection(2, [11]), command)
    assert read.commands == (Command(2, 3, 1, "RightClick", (11,), None, 32, True, True),)


@pytest.mark.parametrize(
    "bad",
    [
        selection(3, [], mode="OneIndices", mask=[-1]),
        selection(3, [], mode="ZeroIndices", mask=[2]),
        selection(3, [], mode="Mask", mask=[False] * 3),
        selection(3, [], mode="unsupported"),
        selection(3, [], group=11),
        selection(3, [0]),
        selection(3, list(range(1, 513))),
        event("SelectionEvent", 3),
        event("ControlGroupEvent", 3),
        order(3, location=(float("nan"), 0)),
    ],
)
def test_damaged_stream_discards_partial_evidence_for_both_sides(bad):
    read = orders(selection(1, [1, 2]), selection(1, [3, 4], 5), order(2), order(2, pid=5), bad)
    assert not read.commands and not read.groups and not read.selections


def test_missing_replay_or_over_budget_is_a_safe_fallback(monkeypatch):
    replay = SimpleNamespace(frames=10, game_events=[selection(1, [5, 9]), order(2)])
    assert not AttackOrders(replay, set()).commands
    replay.tracker_only = True
    assert not AttackOrders(replay, {2}).commands
    replay.tracker_only = False
    monkeypatch.setattr(attack_orders, "_MAX_EVENTS", 1)
    assert not AttackOrders(replay, {2}).groups
    monkeypatch.setattr(attack_orders, "_MAX_EVENTS", 5)
    monkeypatch.setattr(attack_orders, "_MAX_TAGS", 3)
    assert not AttackOrders(replay, {2}).commands
