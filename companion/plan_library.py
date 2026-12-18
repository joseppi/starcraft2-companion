"""Resolve saved participant references to independent, read-only coaching timelines."""

import sqlite3

from .browsing.openings import RACES
from .browsing.store import BrowseStore
from .model import layout


def recorded_timing(recording, speed):
    """Use the same verified construction and research timings as Play."""
    from .play.session import Opening
    from .play.timing import coaching_build

    if recording is None:
        raise ValueError("This opening needs its replay timing data.")
    side = Opening.shared(recording.card, saved=True).recorded(recording)
    build = coaching_build(side)
    layout(build, speed, row_limit=6)
    return build


class PlanLibrary:
    """No Discover search, original replay, or bot preparation on the match path."""

    def __init__(self, folder):
        self.folder = folder
        self.cards = {}
        self.timings = {}
        self.issue = ""
        self.speed = None

    def refresh(self, speed):
        path = self.folder / "discover/races.sqlite"
        if not path.is_file():
            self.cards = {}
            self.timings = {}
            self.issue = ""
            return False

        cards, timings = {}, {}
        missing = 0
        try:
            store = BrowseStore(self.folder)
            for race in RACES:
                for card in store.library(race):
                    if card.practice_match or card.race != race:
                        continue
                    key = card.id
                    cards[key] = card
                    try:
                        if (
                            self.cards.get(key) == card
                            and self.speed == speed
                            and key in self.timings
                        ):
                            build = self.timings[key]
                        else:
                            build = recorded_timing(store.load(key, saved=True), speed)
                    except (ValueError, KeyError):
                        missing += 1
                        continue
                    timings[key] = build
        except (OSError, sqlite3.Error, ValueError):
            self.issue = "Saved replay openings are temporarily unavailable."
            return False
        self.cards, self.timings = cards, timings
        self.speed = speed
        self.issue = (
            "Some saved openings have no usable timing data at this speed." if missing else ""
        )
        return True
