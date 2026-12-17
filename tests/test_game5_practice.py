"""Offline compatibility of the reviewed replay and its unchanged map edition."""

import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace as Record
from unittest.mock import Mock

import pytest

from companion.opponents import game5, sources, tickets
from companion.opponents.compiler import EmptyOpening, UnsupportedOpening, require_support
from companion.planning.reference import GAME5_HASH
from companion.play import queenbot, replay_match
from companion.play.client import SUPPORTED_BUILD
from companion.play.roster import Catalog


def test_only_the_reviewed_replay_and_original_map_can_use_the_old_tracker():
    arena = queenbot.MAP_HASH
    replay = Record(map_hash=arena, release_string=game5.PATCH)
    require_support(replay, GAME5_HASH)
    for digest, source in ((GAME5_HASH, "0" * 64), ("1" * 64, arena)):
        replay.map_hash = source
        with pytest.raises(UnsupportedOpening, match="Built-in AI"):
            require_support(replay, digest)
        with pytest.raises(ValueError, match="reviewed replay"):
            game5.recover(replay, digest, 2)


def test_studying_an_unknown_patch_is_independent_of_bot_support(monkeypatch, tmp_path):
    replay = Record(map_hash="f" * 64, release_string="unknown", frames=7200)
    monkeypatch.setattr(sources, "decode_replay", lambda data: replay)
    monkeypatch.setattr(sources, "products", lambda *_: ())
    monkeypatch.setattr(
        sources,
        "participants",
        lambda _: {
            1: Record(pid=1, name="First", play_race="Terran"),
            2: Record(pid=2, name="Second", play_race="Zerg"),
        },
    )
    loaded = sources.inspect(b"study only")
    assert loaded.players[0] == (1, "First", "Terran")
    catalog = Mock()
    with pytest.raises(UnsupportedOpening, match="Built-in AI"):
        sources.prepare(catalog, loaded, 2, 300)
    catalog.map_data.assert_not_called()
    replay.release_string = game5.PATCH
    replay.map_hash = queenbot.MAP_HASH
    verified = sources.Replay(replay, GAME5_HASH, loaded.players, loaded.maximum, ())
    bad_map = tmp_path / "different.SC2Map"
    with pytest.raises(tickets.MapUnavailable, match="Cannot read"):
        sources.prepare(catalog, verified, 2, 300, bad_map)
    bad_map.write_bytes(b"other edition")
    with pytest.raises(tickets.MapUnavailable, match="map edition"):
        sources.prepare(catalog, verified, 2, 300, bad_map)


def test_old_eggs_need_exact_lifetime_terminal_change_owner_and_noncombat_removal():
    def event(name, frame, kind="", **kwargs):
        return Record(name=name, frame=frame, unit_id=7, unit_type_name=kind, **kwargs)

    events = [
        event("UnitBornEvent", 1, "Larva", control_pid=2),
        event("UnitTypeChangeEvent", 10, "Egg"),
        event("UnitTypeChangeEvent", 394, "Larva"),
        event("UnitDiedEvent", 394, killer_pid=None),
    ]
    assert list(game5.zerg(events)[394, "ZERGLING"]) == [7, 7]
    assert not game5.zerg([*events[:2], events[3]])
    events[3].killer_pid = 1
    assert not game5.zerg(events)
    events[3].killer_pid = None
    events[1].frame += 1
    assert not game5.zerg(events)
    events[1].frame -= 1
    events[0].control_pid = 1
    assert not game5.zerg(events)


def test_only_exact_arena_can_fall_back_to_the_installed_map(tmp_path, monkeypatch):
    catalog = Catalog(tmp_path, tmp_path / "empty", SUPPORTED_BUILD)
    monkeypatch.setattr(tickets, "cached_archive", lambda _: None)
    monkeypatch.setattr(queenbot, "installed", lambda: True)
    read = Mock(side_effect=RuntimeError("Changed file"))
    monkeypatch.setattr(queenbot, "map_bytes", read)
    with pytest.raises(ValueError, match="Exact map unavailable"):
        catalog.map_data("1" * 64)
    read.assert_not_called()
    with pytest.raises(ValueError, match="King Sejong Station"):
        catalog.map_data(queenbot.MAP_HASH)
    read.assert_called_once_with()


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional owned Game 5 reference")
def test_game5_practice_prepares_both_sides_without_mutating_the_recording(tmp_path):
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    assert sha256(raw).hexdigest() == GAME5_HASH
    loaded = sources.inspect(raw)
    assert loaded.players == ((1, "ByuN", "Terran"), (2, "Dark", "Zerg"))
    assert loaded.game.release_string == game5.PATCH and loaded.game.map_hash == queenbot.MAP_HASH
    original = [getattr(e, "producer_id", None) for e in loaded.game.tracker_events]
    commands = [getattr(e, "ability_name", "") for e in loaded.game.game_events]
    if not replay_match.installed():
        pytest.skip("Optional local practice runtime and verified King Sejong map")
    catalog = Catalog(tmp_path, tmp_path / "empty", SUPPORTED_BUILD)
    for pid in (1, 2):
        with pytest.raises(EmptyOpening, match="longer opening"):
            sources.prepare(catalog, loaded, pid, 12)
    for pid, seconds, jobs in ((2, 300, 70), (1, 300, 72), (2, 450, 158), (1, 450, 129)):
        ticket = sources.prepare(catalog, loaded, pid, seconds)
        plan, arena = catalog.resolve(ticket)
        spec = replay_match.ReplayMatch(plan, arena, human=plan["against"])
        assert spec.plan["pid"] == pid and len(plan["goals"]) == jobs
        assert plan["release"] == game5.PATCH and plan["replay_sha256"] == GAME5_HASH
        assert ticket.status == "Experimental" and ticket.duration == seconds
        counts = Counter()
        for goal in plan["goals"]:
            counts[goal["kind"]] += goal["count"]
        if pid == 2 and seconds == 300:
            assert (counts["ZERGLING"], counts["QUEEN"]) == (18, 5)
        if pid == 2 and seconds == 450:
            born = [
                e.frame
                for e in loaded.game.tracker_events
                if e.name == "UnitBornEvent"
                and e.control_pid == pid
                and e.unit_type_name == "Baneling"
                and e.frame <= plan["cutoff"]
            ]
            assert [g["end"] for g in plan["goals"] if g["kind"] == "BANELING"] == born
            assert counts["BANELING"] == 17
        if pid == 1 and seconds == 300:
            assert (counts["MARINE"], counts["MEDIVAC"]) == (19, 2)
            assert len({g["producer"] for g in plan["goals"] if g["kind"] == "MARINE"}) == 2
        with pytest.raises(ValueError):
            tickets.validate({**plan, "replay_sha256": "0" * 64})
        with pytest.raises(ValueError):
            tickets.validate({**plan, "map_sha256": "1" * 64})
    assert original == [getattr(e, "producer_id", None) for e in loaded.game.tracker_events]
    assert commands == [getattr(e, "ability_name", "") for e in loaded.game.game_events]
