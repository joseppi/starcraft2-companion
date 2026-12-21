"""Synthetic game-event records packed independently of the replay readers."""

from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock

import mpyq
import pytest
from sc2reader.decoders import BitPackedDecoder
from sc2reader.factories import SC2Factory
from sc2reader.resources import Replay

from companion.browsing import attack_orders
from companion.imports import decode_replay
from companion.opponents.selection import SelectionTracker
from companion.producer_replay import ProducerReplay, birth

GAME_EVENTS = "replay.game.events"
# Remove index 33 by OneIndices, then bit 32 of a 33-bit Mask starting at bit 4.
REMOVALS = bytes.fromhex("0422ac000411010000 0422ac001201000000100000")


def replay(model=ProducerReplay):
    # Register the real version-specific readers without opening an MPQ.
    game = model(BytesIO(), load_level=-1, engine=None, debug=False)
    game.versions = (0, 5)
    game.base_build = game.build = 98745
    game.load_level = 4
    return game


def test_full_decode_applies_one_indices_then_mask_to_the_remaining_tags():
    game = replay()
    game.archive = SimpleNamespace(read_file=Mock(return_value=REMOVALS))
    game._read_data(GAME_EVENTS, game._get_reader(GAME_EVENTS))
    game.load_game_events()
    game.archive.read_file.assert_called_once()
    player = SimpleNamespace(selection={10: list(range(1, 35))}, selection_errors=0)
    tracker = SelectionTracker()
    for event in game.game_events:
        event.player = player
        event.objects = []
        tracker.handleSelectionEvent(event, game)
    # Reading the mask as one integer drops tag 28 and leaves tag 33 selected.
    assert player.selection[10] == list(range(1, 33))
    assert not player.selection_errors


def test_unaligned_masks_preserve_added_tags_and_the_next_control_group_event():
    # A 49-bit selection mask followed by one new unit, then a 71-bit recall mask at bit 6.
    wire = bytes.fromhex(
        "0422ac001a8120280d004405010412020301010000030b 04223d2a07000000100400008000"
    )
    game = replay()
    selection, recall = game._get_reader(GAME_EVENTS)(wire, game)
    assert selection.new_unit_ids == [779]
    assert (recall.name, recall.frame, recall.control_group) == ("GetControlGroupEvent", 2, 3)
    assert len(recall.mask_data) == 71
    assert [i for i, bit in enumerate(recall.mask_data) if bit] == [28, 32, 70]


def test_only_the_private_game_reader_changes():
    stock = replay(Replay)._get_reader(GAME_EVENTS)
    original = stock.read_selection_bitmask
    game = replay()
    reader = game._get_reader(GAME_EVENTS)
    assert reader is not replay()._get_reader(GAME_EVENTS)
    assert type(reader) is type(stock)
    assert stock.read_selection_bitmask == original
    assert game._get_reader("replay.tracker.events").EVENT_DISPATCH[1] is birth


@pytest.mark.parametrize(
    "level, context, reads", [(3, None, 1), (4, None, 2), (4, 1, 2), (4, 0, 1)]
)
def test_reuse_full_decode_only_with_bound_players(level, context, reads, monkeypatch):
    game = replay()
    game.load_level = level
    game.archive = SimpleNamespace(read_file=Mock(return_value=REMOVALS))
    game.human = {2: SimpleNamespace(pid=1)}
    if level == 4:
        game._read_data(GAME_EVENTS, game._get_reader(GAME_EVENTS))
        game.load_game_events()
    if context is not None:
        game.plugin_result = {"ContextLoader": (context, {})}
    if context == 0:
        for event in game.game_events:
            event.player = game.human[event.pid]

    events = list(attack_orders._events(game, {1}, 100))
    assert [(index, pid, e.mask_type) for index, pid, e in events] == [
        (0, 1, "OneIndices"),
        (1, 1, "Mask"),
    ]
    assert game.archive.read_file.call_count == reads
    monkeypatch.setattr(attack_orders, "_MAX_EVENTS", 1)
    with pytest.raises(ValueError, match="Too many"):
        list(attack_orders._events(game, {1}, 100))


def test_longest_mask_keeps_both_endpoints_and_following_field():
    data = BitPackedDecoder(b"\x05\x10" + bytes(61) + b"\x08\x28")
    assert data.read_bits(4) == 5
    mask = replay()._get_reader(GAME_EVENTS).read_selection_bitmask(data, 511)
    assert len(mask) == 511
    assert [i for i, bit in enumerate(mask) if bit] == [0, 510]
    assert data.read_bits(3) == 5


@pytest.mark.parametrize("length", [-1, 512])
def test_invalid_mask_length_is_rejected_before_reading(length):
    data = Mock()
    data.read_bits.side_effect = AssertionError("Invalid length reached the decoder")
    with pytest.raises(ValueError):
        replay()._get_reader(GAME_EVENTS).read_selection_bitmask(data, length)


def test_truncated_mask_rejects_the_replay(monkeypatch):
    archive = SimpleNamespace(block_table=[], read_file=Mock(return_value=REMOVALS[:-5]))
    monkeypatch.setattr(mpyq, "MPQArchive", lambda *args, **kwargs: archive)

    def load(factory, model, stream, **options):
        game = replay(model)
        game.archive = archive
        game._read_data(GAME_EVENTS, game._get_reader(GAME_EVENTS))
        return game

    monkeypatch.setattr(SC2Factory, "load", load)
    with pytest.raises(ValueError, match="Cannot read this replay"):
        decode_replay(b"MPQ test")
    archive.read_file.assert_called_once()
