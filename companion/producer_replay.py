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
    tracker_only = False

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
