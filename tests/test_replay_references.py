"""Local-only reference games. CI has no dependency on replay downloads."""

import hashlib
import os
from collections import Counter

import pytest

import companion.imports as companion_imports
from companion.imports import replay
from companion.model import Producer
from companion.planning.counts import counts_for, producers_for, unreplaced_losses
from companion.planning.producer_records import PRODUCTION
from companion.planning.profiles import PROFILES
from companion.planning.recordings import RECORDINGS
from companion.planning.spec import LOOPS
from tools import replay_references as refs

AI_DEMOS = {
    digest
    for digest, _, targets in PROFILES.values()
    if digest and any("AI demonstration" in evidence for _, _, evidence in targets)
}


def test_collect_rejects_unknown_games_and_preserves_existing_files(tmp_path, monkeypatch):
    folder = tmp_path / "source"
    folder.mkdir()
    raw = b"fixture"
    digest = hashlib.sha256(raw).hexdigest()
    monkeypatch.setattr(refs, "PLAYERS", {digest: (1,)})
    (folder / "unknown.SC2Replay").write_bytes(b"other")
    out = tmp_path / "out"
    assert refs.collect([folder], out) == [digest]
    assert not out.exists()
    (folder / "accepted.SC2Replay").write_bytes(raw)
    assert not refs.collect([folder], out)
    target = refs.checked(digest, out)
    assert list(out.iterdir()) == [target] and target.read_bytes() == raw
    target.write_bytes(b"changed")
    with pytest.raises(ValueError, match="changed replay"):
        refs.collect([folder], out)
    assert target.read_bytes() == b"changed"


def test_visual_reference_seed_keeps_only_verified_home_story_cup_pairs(tmp_path):
    if not refs.FOLDER.exists() and "SC2_REFERENCE_REPLAYS" not in os.environ:
        pytest.skip("Optional local games. See docs/references.md.")
    from companion.browsing.store import BrowseStore
    from tools.visual_references import seed_catalog

    seed_catalog(tmp_path)
    store = BrowseStore(tmp_path)
    games = store.verified_origins()
    assert games and refs.RAINFALL not in games
    for digest in games:
        pair = store.pair(digest)
        assert len(pair) == 2 and pair[0].card.event in {"hsc28", "hsc29"}


@pytest.mark.parametrize("digest", refs.PLAYERS, ids=lambda digest: digest[:10])
def test_local_reference_game(digest, monkeypatch):
    if not refs.FOLDER.exists() and "SC2_REFERENCE_REPLAYS" not in os.environ:
        pytest.skip("Optional local games. See docs/references.md.")
    raw = refs.checked(digest).read_bytes()
    if digest == refs.RAINFALL:
        # Keep the original fixture. Its eight-worker start disqualifies both sides.
        with pytest.raises(ValueError, match="Eight-worker start"):
            replay(raw)
        return
    if digest in AI_DEMOS:
        # AI demonstration references test verified tracking while still rejected as openings.
        with pytest.raises(ValueError, match="Practice games are for review only"):
            replay(raw)
        monkeypatch.setattr(companion_imports, "require_opening_source", lambda *_: None)
    builds = replay(raw)
    by_pid = {b.track.pid: b for b in builds if b.track}
    for pid in refs.PLAYERS[digest]:
        b = by_pid[pid]
        track = b.track
        rows = track.producers
        assert rows and rows[0].kind == "Command Center"
        if digest == refs.GAME5_HASH:
            # Original tracker has no creator tags. The separately reviewed
            # reference supplies associations for the same birth frames.
            assert not any(row.births for row in rows)
            goal = 273.527
            visible = sorted(producers_for(b), key=lambda r: r.kind != "Command Center")
            assert [sum(f <= goal * LOOPS for f, _ in r.births) for r in visible] == [
                18,
                4,
                13,
                4,
                0,
                2,
            ]
            expected = Counter(
                (f, unit) for r in visible for f, unit in r.births if f <= goal * LOOPS
            )
            assert expected == Counter(
                (f, unit)
                for unit, (born, _) in track.units.items()
                for f in born
                if unit != "MULE" and 0 < f <= goal * LOOPS
            )
            units = counts_for(b)
            assert "Marine" in unreplaced_losses(units, 9078 / LOOPS)
            assert "Marine" not in unreplaced_losses(units, 9304 / LOOPS)
        elif digest == refs.SITE_DELTA:
            # In one TvT the two players have different loss types.
            lost = [(r.kind, r.ready, r.lost) for r in rows if r.lost]
            if pid == 1:
                assert lost == [("Command Center", None, 3369)]
            else:
                assert lost == [("Barracks", 2246, 6585)]
            assert track.disruption
        else:
            assert rows == [Producer.model_validate(row) for row in PRODUCTION[digest, pid]]
            end, units, buildings = RECORDINGS[digest, pid]
            assert track.end == end
            # The first generation of aggregate references predates MULE tracking.
            actual = track.units.copy()
            if "MULE" not in units:
                actual.pop("MULE", None)
            assert actual == {k: tuple(map(list, v)) for k, v in units.items()}
            assert track.buildings == {k: tuple(map(list, v)) for k, v in buildings.items()}
            if digest.startswith("6931d7e4"):
                assert b.cutoff == 298
                assert track.units["Hellion"][1] == track.units["Hellbat"][0]
                assert "Hellion" not in unreplaced_losses(counts_for(b), 5926 / LOOPS)
                assert "Hellbat" in unreplaced_losses(counts_for(b), 6570 / LOOPS)
            if digest.startswith("26863f8"):
                factory = next(r for r in rows if r.kind == "Factory")
                assert factory.attachments[:3] == [
                    (4078, "Reactor", 3981),
                    (6199, "", None),
                    (6492, "Tech Lab", 4776),
                ]
            if digest.startswith("2e5e67e"):
                assert track.units["Marine"][0] and not any(r.births for r in rows)
                assert not any(r.complete_history for r in rows if r.kind == "Barracks")
