"""Decode creator tags and selection masks on replay-local sc2reader instances."""

from sc2reader.events.tracker import UnitBornEvent
from sc2reader.readers import TrackerEventsReader
from sc2reader.resources import Replay

MAX_SELECTION = 511  # Nine-bit length in the game event stream.


def read_selection_bitmask(data, length):
    """SC2 packs removal bits in words of up to 32 bits, low bit first per byte."""
    if not 0 <= length <= MAX_SELECTION:
        raise ValueError("Invalid mask length")
    mask = []
    while length:
        width = min(length, 32)
        word = data.read_bits(width)
        length -= width
        while width:
            bits = min(8, width)
            width -= bits
            mask.extend(bool(word & (1 << (width + bit))) for bit in range(bits))
    return mask


def birth(frame, data, build):
    event = UnitBornEvent(frame, data, build)
    # LotV UnitBorn stores the creator's index and recycle counter after x/y.
    # Older trackers omit both. Never associate by guessed distance to a building.
    index, recycle = data.get(7), data.get(8)
    if isinstance(index, int) and isinstance(recycle, int):
        event.producer_id = (index << 18) | recycle
    return event


class ProducerReplay(Replay):
    tracker_only = False

    def _get_reader(self, data_file):
        reader = super()._get_reader(data_file)
        if data_file == "replay.game.events":
            # Each Replay registers its own build-specific reader. sc2reader
            # 1.9 reads a long mask as one integer, shifting removal indices.
            reader.read_selection_bitmask = read_selection_bitmask
        return reader

    def load_details(self):
        details = self.raw_data.get("replay.details")
        if (
            details
            and details["cache_handles"] == []
            and "replay.attributes.events" not in self.raw_data
        ):
            from .practice_replay import load_local_details

            load_local_details(self, details)
            return
        super().load_details()

    def load_tracker_events(self):
        super().load_tracker_events()
        if self.tracker_only:
            from .practice_replay import load_local_players

            load_local_players(self)

    def register_default_readers(self):
        super().register_default_readers()
        tracker = self.tracker_reader()
        tracker.EVENT_DISPATCH[1] = birth
        self.register_reader("replay.tracker.events", tracker)

    def tracker_reader(self):
        return TrackerEventsReader()
