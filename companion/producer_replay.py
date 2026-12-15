"""Preserve creator tags on the normal sc2reader events without patching global readers."""

from sc2reader.events.tracker import UnitBornEvent
from sc2reader.readers import TrackerEventsReader
from sc2reader.resources import Replay


def birth(frame, data, build):
    event = UnitBornEvent(frame, data, build)
    # LotV UnitBorn stores the creator's index and recycle counter after x/y.
    # Older trackers omit both. Never associate by guessed distance to a building.
    index, recycle = data.get(7), data.get(8)
    if isinstance(index, int) and isinstance(recycle, int):
        event.producer_id = (index << 18) | recycle
    return event


class ProducerReplay(Replay):
    def register_default_readers(self):
        super().register_default_readers()
        tracker = TrackerEventsReader()
        tracker.EVENT_DISPATCH[1] = birth
        self.register_reader("replay.tracker.events", tracker)
