"""The v1 Practice history snapshot remains readable with or without bot positions."""

import pytest
import test_local_replay
from test_local_replay import ORIGIN, RAW

from companion.browsing import match_data
from companion.play.spectate import keep_match
from companion.replay_timeline import PlayerTimeline
from companion.service import Service

local = test_local_replay.local


def stored_record(history):
    with history.connect() as db:
        version = db.execute("PRAGMA user_version").fetchone()
        row = db.execute(
            "SELECT cards, recordings, original, snapshot FROM practice_history WHERE origin=?",
            (ORIGIN,),
        ).fetchone()
    return version, row


@pytest.mark.parametrize("sampled", [False, True])
def test_v1_practice_snapshot_reopen_and_duplicate_save(local, service, sampled):
    positions = {"version": 1, "origin": ORIGIN, "samples": [[2, 1003, 408, 11, 12]]}
    original = match_data.decode(RAW, practice=True)
    v1 = {"version": 1, "winner": 2, "timelines": [t.to_dict() for t in original.timelines]}
    if sampled:
        keep_match(service.practice_history, local.path, positions=positions)
    else:
        service.practice_history.save(original.pair, RAW, v1)
    before = stored_record(service.practice_history)

    reopened = Service(service.folder / "library.sqlite")
    try:
        history = reopened.practice_history
        snapshot = history.snapshot(ORIGIN)
        assert snapshot == (v1 | {"positions": positions} if sampled else v1)

        # 684ba13 reads only these v1 fields. Reserializing that match loses the extra log.
        pair = history.load(ORIGIN)
        tracks = tuple(PlayerTimeline.from_dict(t) for t in snapshot["timelines"])
        legacy = match_data.Match(pair, tracks, snapshot.get("winner"))
        assert legacy.snapshot() == v1
        restored = match_data.load_match(None, history, pair[0].card)
        assert restored.battlefield is None  # No silent fallback to decoding the original.
        assert restored.timelines == legacy.timelines == original.timelines
        assert restored.snapshot() == snapshot
        ready = match_data.with_battlefield(restored, history)
        assert (ready.battlefield.recorded is not None) == sampled

        raw = history.original(ORIGIN)
        assert raw == RAW
        assert match_data.decode(raw, practice=True).snapshot() == v1
        # A duplicate save neither strips existing samples nor backfills an older snapshot.
        keep_match(history, local.path, positions=None if sampled else positions)
        assert stored_record(history) == before
    finally:
        reopened.engine.dispose()
