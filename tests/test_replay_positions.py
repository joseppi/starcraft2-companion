"""Optional bot movement must leave ordinary tracker evidence usable."""

import sqlite3
from dataclasses import replace
from types import SimpleNamespace

import pytest
import test_local_replay
from test_browsing import event
from test_local_replay import ORIGIN, RAW

from companion import replay_positions
from companion.browsing import match_data
from companion.browsing.archive import ReplayArchive, compress_snapshot
from companion.browsing.store import BrowseStore
from companion.play.spectate import keep_match
from companion.replay_field import FieldRecorder
from companion.replay_positions import PositionRecorder
from companion.replay_timeline import build_timelines

PLAYERS = (2, 5)
TAG = (7 << 18) + 1
local = test_local_replay.local


def log(*rows):
    return {"version": 1, "origin": ORIGIN, "samples": list(rows)}


def record(events, positions=None):
    samples = PositionRecorder.load(positions, ORIGIN, PLAYERS, 240)
    recorder = FieldRecorder(samples=samples)
    timelines = build_timelines(events, origin=ORIGIN, players=PLAYERS, end=240, recorder=recorder)
    return recorder.finish(), timelines


def mobile(field, frame):
    scene = field.at(frame)
    marks = field.recorded.on_map(frame, scene.births + scene.sightings)
    assert all(mark.visible(frame) for mark in marks)
    return marks


def test_tracker_lifetimes_bound_samples_across_morph_death_and_reverse_seeks():
    events = [
        event("UnitBornEvent", 12, TAG, 5, "Zergling", location=(3, 5)),
        event("UnitTypeChangeEvent", 52, TAG, 5, "BanelingCocoon"),
        event("UnitTypeChangeEvent", 108, TAG, 5, "Baneling"),
        event("UnitDiedEvent", 156, TAG, killer_pid=2, location=(22, 24)),
    ]
    samples = log(
        [5, TAG, 0, 0, 0],
        [5, TAG, 24, 5, 7],
        [5, TAG, 48, 9, 11],
        [5, TAG, 72, 10, 12],
        [5, TAG, 120, 14, 16],
        [5, TAG, 144, 18, 20],
        [5, TAG, 156, 99, 99],
    )
    ordinary, expected = record(events)
    field, timelines = record(events, samples)
    assert timelines == expected and replace(field, recorded=None) == ordinary
    assert field.battles(240) == ordinary.battles(240)
    for frame in (0, 11, 52, 72, 107, 156, 200):
        assert not mobile(field, frame)
    for frame, name, x in (
        (150, "Baneling", 20),
        (120, "Baneling", 14),
        (108, "Baneling", 14),
        (36, "Zergling", 7),
        (18, "Zergling", 4),
        (120, "Baneling", 14),
    ):
        (mark,) = mobile(field, frame)
        assert (mark.name, mark.owner, mark.tag, mark.x, mark.y) == (name, 5, TAG, x, x + 2)
        assert mark.sampled and mark.estimated == (frame != 120)


@pytest.mark.parametrize("next_sample", [96, 120])
def test_tracker_sighting_fills_a_gap_without_interrupting_a_sampled_path(next_sample):
    events = [
        event("UnitBornEvent", 0, TAG, 2, "Marine", location=(1, 2)),
        event("UnitPositionsEvent", 72, positions=[(7, (7, 3))]),
        event("UnitPositionsEvent", 84, positions=[(7, (10, 6))]),
    ]
    field, _ = record(events, log([2, TAG, 72, 8, 2], [2, TAG, next_sample, 12, 4]))
    (fix,) = mobile(field, 84)
    (contact,) = field.at(84).sightings
    assert contact is field.contacts[-1] and not contact.sampled
    assert (contact.frame, contact.x, contact.y) == (84, 10, 6)
    (direct,) = mobile(field, 72)
    assert direct.sampled and not direct.estimated and (direct.x, direct.y) == (8, 2)
    for frame in (48, 71):
        assert mobile(field, frame) == field.at(frame).births
    if next_sample == 120:
        assert fix.sampled and not fix.estimated and replace(fix, sampled=False) == contact
        assert not mobile(field, 83) and not mobile(field, 85)
    else:
        # A coarser tracker cell must not pull the unit off its path for one tick.
        for frame in (83, 84, 85, 84):
            (estimate,) = mobile(field, frame)
            assert estimate.sampled and estimate.estimated
            progress = (frame - 72) / 24
            assert (estimate.x, estimate.y) == pytest.approx((8 + 4 * progress, 2 + 2 * progress))
    assert mobile(field, next_sample + 25) == field.at(next_sample + 25).sightings


def test_only_the_sampled_owner_and_ready_army_tag_are_overlaid():
    events = [
        event("UnitBornEvent", 0, TAG, 2, "Marine", location=(1, 2)),
        event("UnitBornEvent", 0, TAG + 1, 5, "Roach", location=(3, 4)),
        event("UnitBornEvent", 0, TAG + 2, 2, "SCV", location=(5, 6)),
    ]
    other = log([2, TAG + 1, 24, 9, 9], [2, TAG + 2, 24, 9, 9])
    assert record(events, other)[0].recorded is None
    field, _ = record(events, log([2, TAG, 24, 7, 8], *other["samples"]))
    roach, worker, marine = mobile(field, 24)
    assert (roach, worker) == field.at(24).births[1:]
    assert marine.sampled and (marine.x, marine.y) == (7, 8)


def test_schematic_bounds_include_only_joined_samples_during_the_units_lifetime():
    events = [
        event("UnitBornEvent", 12, TAG, 2, "Marine", location=(60, 80)),
        event("UnitBornEvent", 12, TAG + 1, 5, "Roach", location=(70, 90)),
        event("UnitDiedEvent", 100, TAG),
    ]
    samples = log(
        [2, TAG, 0, 0, 0],  # Before birth.
        [2, TAG, 72, 220, 44],
        [2, TAG, 96, 213, 50],
        [2, TAG, 100, 800, 900],  # The death loop is excluded.
        [5, TAG + 1, 72, 110, 190],
        [5, TAG, 72, 500, 500],  # Wrong owner.
        [2, TAG + 2, 72, 600, 600],  # Never born.
    )
    field, _ = record(events, samples)
    assert field.recorded.bounds == (110, 44, 220, 190)
    assert replace(field, recorded=None).bounds == (48, 68, 82, 102)
    assert field.bounds == (48, 32, 232, 202)
    assert replace(field, births=()).bounds == (98, 32, 232, 202)


def test_invalid_or_mismatched_logs_are_rejected_as_a_whole(monkeypatch):
    monkeypatch.setattr(replay_positions, "MAX_SIDE_POINTS", 2)
    row = [2, TAG, 24, 1, 2]
    valid = log(row)
    for bad in (
        None,
        [],
        log(),
        {**valid, "origin": "0" * 64},
        {**valid, "version": True},
        {**valid, "version": 2},
        {**valid, "extra": "unrelated"},
        log(row, None),
        log(row, row),
        log(row, [2, TAG, 23, 1, 2]),
        log(row, [2, TAG, 48, 1, 2], [2, TAG, 72, 1, 2]),
        log(row, [2, TAG, 48, 1]),
        log(row, [3, TAG, 48, 1, 2]),
        log(row, [5, 2**32, 48, 1, 2]),
        log(row, [2, TAG, 241, 1, 2]),
        log(row, [2, TAG, 48, float("nan"), 2]),
        log(row, [2, TAG, 48, 1, True]),
        log(row, [2, TAG, 48, 1, 1025]),
    ):
        assert PositionRecorder.load(bad, ORIGIN, PLAYERS, 240) is None


def test_practice_history_and_reimport_share_only_matching_samples(local, service):
    positions = log([2, 1003, 408, 11, 12], [2, 1003, 432, 15, 16])
    assert keep_match(service.practice_history, local.path, positions=positions) == ORIGIN
    history = ReplayArchive(service.folder / "library.sqlite", practice=True)
    assert history.original(ORIGIN) == RAW
    assert not service.replays.contains(ORIGIN)
    saved = match_data.load_match(None, history, history.cards()[0][0])
    assert saved.positions == positions and saved.battlefield is None
    preview = match_data.import_file(BrowseStore(service.folder), local.path)
    assert preview.positions is None and preview.battlefield.recorded is None
    for match in (saved, preview):
        ready = match_data.with_battlefield(match, history)
        assert ready.positions == positions and ready.source == match.source
        assert ready.timelines == preview.timelines
        (marine,) = ready.battlefield.recorded.on_map(420, ())
        assert (marine.name, marine.x, marine.y) == ("Marine", 13, 14)

    snapshot = history.snapshot(ORIGIN)
    snapshot["positions"]["samples"][0][3] = None
    with history.connect() as db:
        db.execute("UPDATE practice_history SET snapshot=?", (compress_snapshot(snapshot),))
    damaged = match_data.load_match(None, history, saved.pair[0].card)
    recovered = match_data.with_battlefield(damaged, history)
    assert recovered.battlefield == preview.battlefield and recovered.positions is None
    assert recovered.timelines == saved.timelines and history.original(ORIGIN) == RAW
    with pytest.raises(ValueError, match="Original replay unavailable"):
        match_data.with_battlefield(saved, SimpleNamespace(original=lambda _: None))


def test_missing_or_damaged_optional_archive_preserves_imported_preview(local, service):
    preview = match_data.import_file(BrowseStore(service.folder), local.path)
    positions = log([2, 1003, 408, 11, 12])

    def broken(_):
        raise sqlite3.OperationalError("unavailable")

    def archive(samples=positions, raw=RAW):
        return SimpleNamespace(
            contains=lambda _: True,
            snapshot=lambda _: {"positions": samples},
            original=lambda _: raw,
        )

    unavailable = archive()
    unavailable.original = broken
    for history in (
        None,
        SimpleNamespace(contains=broken),
        SimpleNamespace(contains=lambda _: True, snapshot=broken),
        SimpleNamespace(contains=lambda _: True, snapshot=lambda _: None),
        unavailable,
        archive(None),
        archive({"invalid": True}),
        archive(log([5, 1003, 408, 11, 12])),
        archive(raw=None),
        archive(raw=b"other replay"),
    ):
        assert match_data.with_battlefield(preview, history) is preview
    ordinary = match_data.decode(RAW, positions=positions)
    assert ordinary.battlefield.recorded is None and "positions" not in ordinary.snapshot()
