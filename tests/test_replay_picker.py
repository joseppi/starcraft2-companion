"""Choosing a starting folder is independent of importing a replay."""

import os
from pathlib import Path
from stat import FILE_ATTRIBUTE_OFFLINE
from threading import Event, get_ident
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QProgressDialog, QPushButton

from companion import sc2_paths, widgets


def player(uid, team, *, control=2, observe=0, region=2, realm=1):
    return {
        "bnet": {"region": region, "subregion": realm, "uid": uid},
        "control": control,
        "observe": observe,
        "team": team,
    }


@pytest.fixture
def library(tmp_path, monkeypatch):
    root = tmp_path / "Documents/StarCraft II"
    monkeypatch.setattr(sc2_paths, "documents", lambda: root)
    metadata = {}

    def save(account, name, modified, played, *players, multiplayer=True):
        base = root / f"Accounts/123/2-S2-1-{account}" if account else root
        folder = base / ("Replays/Multiplayer" if multiplayer else "Replays")
        path = folder / f"{name}.SC2Replay"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MPQ placeholder")
        os.utime(path, (modified, modified))
        metadata[path] = {"file_time": played, "players": players}
        return path

    reader = Mock(side_effect=metadata.__getitem__)
    monkeypatch.setattr(sc2_paths, "_read_details", reader)
    return save, reader


def test_replay_directory_follows_current_windows_documents(tmp_path, monkeypatch):
    def get_folder(window, folder, token, flags, result):
        assert folder == 5 and token is None  # Current user's Documents
        result.value = str(documents)
        return 0

    monkeypatch.setattr("ctypes.windll.shell32.SHGetFolderPathW", get_folder)
    for documents in (tmp_path / "Player A/Documents", tmp_path / "Player B/OneDrive/Documents"):
        folder = documents / "StarCraft II/Replays/Multiplayer"
        folder.mkdir(parents=True)
        assert sc2_paths.replay_directory() == ""
        (folder / "match.SC2Replay").touch()
        assert sc2_paths.replay_directory() == str(folder)


def test_review_picker_skips_unreadable_folders(tmp_path, monkeypatch):
    root = tmp_path / "StarCraft II"
    locked = root / "Accounts/123/2-S2-1-456/Replays/Multiplayer"
    locked.mkdir(parents=True)
    (locked / "inaccessible.SC2Replay").touch()
    monkeypatch.setattr(sc2_paths, "documents", lambda: root)
    scandir = os.scandir

    def list_readable(folder):
        if folder == locked:
            raise PermissionError
        return scandir(folder)

    monkeypatch.setattr(os, "scandir", list_readable)
    assert sc2_paths.replay_directory() == ""
    other = root / "Accounts/234/1-S2-1-567/Replays"
    other.mkdir(parents=True)
    (other / "saved.SC2Replay").touch()
    assert sc2_paths.replay_directory() == str(other)


def test_newest_played_game_beats_recently_copied_replay_and_newer_bot_games(library):
    save, reader = library
    me, foe = player(10, 0), player(99, 1)
    shared = save(None, "offline", 600, 600, me, foe)
    save(20, "local practice", 500, 500, player(20, 0), player(0, 1, control=3))
    save(20, "copied", 400, 100, player(20, 0), foe)
    save(10, "watched", 350, 350, player(11, 0), foe)
    save(10, "older", 300, 200, me, foe)
    latest = save(20, "latest", 150, 300, player(20, 1), player(88, 0))
    assert sc2_paths.replay_directory() == str(latest.parent)
    assert shared not in [call.args[0] for call in reader.call_args_list]


def test_multiplayer_autosave_wins_a_tie_with_a_manually_saved_copy(library):
    save, _ = library
    me, foe = player(10, 0), player(99, 1)
    original = save(10, "autosave", 100, 100, me, foe)
    save(10, "renamed copy", 500, 100, me, foe, multiplayer=False)
    assert sc2_paths.replay_directory() == str(original.parent)
    newer = save(10, "later match", 300, 200, me, foe, multiplayer=False)
    assert sc2_paths.replay_directory() == str(newer.parent)


@pytest.mark.parametrize(
    "players",
    [
        (player(10, 0), player(20, 1, control=3)),
        (player(10, 0, control=3), player(20, 1)),
        (player(10, 0), player(20, 0), player(0, 1, control=3)),
        (player(10, 0, observe=1), player(20, 0), player(30, 1)),
        (player(10, 0), player(20, 1, observe=2)),
        (player(10, 0, realm=2), player(20, 1)),
        (player(10, 0, region=1), player(20, 1)),
        (player(10, 0), player(10, 1)),
        (player(10, 0), player(0, 1)),
    ],
)
def test_needs_the_local_account_and_a_distinct_opposing_human(library, players):
    save, _ = library
    fallback = save(None, "fallback", 500, 500)
    save(10, "other", 400, 400, *players)
    assert sc2_paths.replay_directory() == str(fallback.parent)


def test_team_matches_count_and_spectators_do_not(library):
    save, _ = library
    save(None, "offline", 500, 500)
    players = [player(1, 0), player(10, 0), player(20, 1), player(30, 1), player(40, 0, observe=1)]
    match = save(10, "teams", 100, 100, *players)
    assert sc2_paths.replay_directory() == str(match.parent)


def test_malformed_or_unreadable_metadata_does_not_hide_an_older_game(library):
    save, reader = library
    fallback = save(None, "newest", 500, 500)
    bad = save(20, "broken", 400, 400)
    save(20, "missing time", 350, None, player(20, 0), player(30, 1))
    good = save(10, "older", 300, 300, player(10, 0), player(20, 1))
    read = reader.side_effect

    def fail_one(path):
        if path == bad:
            raise PermissionError
        return read(path)

    reader.side_effect = fail_one
    assert sc2_paths.replay_directory() == str(good.parent)
    good.unlink()
    assert sc2_paths.replay_directory() == str(fallback.parent)


def test_damaged_and_oversized_archive_headers_leave_the_file_fallback_available(
    tmp_path, monkeypatch
):
    root = tmp_path / "Documents/StarCraft II"
    monkeypatch.setattr(sc2_paths, "documents", lambda: root)
    account = root / "Accounts/123/2-S2-1-456/Replays/Multiplayer"
    account.mkdir(parents=True)
    broken = account / "broken.SC2Replay"
    broken.write_bytes(b"partial")
    oversized = account / "oversized.SC2Replay"
    oversized.write_bytes(
        b"MPQ\x1b" + bytes(8) + (sc2_paths.MAX_METADATA + 1).to_bytes(4, "little")
    )
    with pytest.raises(ValueError, match="metadata size"):
        sc2_paths._read_details(oversized)
    fallback = root / "Replays"
    fallback.mkdir()
    (fallback / "newest.SC2Replay").touch()
    for path in (broken, oversized):
        os.utime(path, (100, 100))
    assert sc2_paths.replay_directory() == str(fallback)


def test_unchanged_files_reuse_metadata_but_new_matches_and_edits_count(library):
    save, reader = library
    fallback = save(None, "offline", 500, 500)
    account = save(10, "game", 200, 200, player(10, 0), player(20, 1))
    save(10, "earlier", 100, 100, player(10, 0), player(20, 1, control=3))
    assert sc2_paths.replay_directory() == str(account.parent)
    assert sc2_paths.replay_directory() == str(account.parent)
    reader.assert_called_once_with(account)
    save(10, "game", 300, 300, player(10, 0), player(20, 1, control=3))
    assert sc2_paths.replay_directory() == str(fallback.parent)
    other = save(20, "later", 400, 400, player(20, 1), player(99, 0))
    assert sc2_paths.replay_directory() == str(other.parent)


def test_no_metadata_read_when_a_single_folder_is_the_only_possible_result(library):
    save, reader = library
    path = save(10, "only", 100, 100, player(10, 0), player(20, 1))
    assert sc2_paths.replay_directory() == str(path.parent)
    reader.assert_not_called()


def test_cloud_only_replay_can_locate_a_folder_without_downloading_the_file(library, monkeypatch):
    save, reader = library
    placeholder = save(10, "online only", 500, 500, player(10, 0), player(99, 1))
    local = save(20, "local", 100, 100, player(20, 0), player(99, 1))
    replays = sc2_paths._replays
    offline = SimpleNamespace(
        st_size=100,
        st_mtime_ns=placeholder.stat().st_mtime_ns,
        st_file_attributes=FILE_ATTRIBUTE_OFFLINE,
    )

    def cloud_replays(folder):
        if folder == placeholder.parent:
            yield placeholder.name, offline
        else:
            yield from replays(folder)

    monkeypatch.setattr(sc2_paths, "_replays", cloud_replays)
    assert sc2_paths.replay_directory() == str(local.parent)
    local.unlink()
    assert sc2_paths.replay_directory() == str(placeholder.parent)
    reader.assert_called_once_with(local)


@pytest.mark.parametrize("skip", [False, True])
def test_slow_search_allows_browsing_before_a_blocked_read_returns(app, monkeypatch, library, skip):
    save, reader = library
    fallback = save(None, "shared", 500, 500)
    replay = save(10, "personal", 100, 100, player(10, 0), player(20, 1))
    main_thread = get_ident()
    release, finished = Event(), Event()
    seen, background = [], []
    read = reader.side_effect

    def blocked_read(path):
        background.append(get_ident() != main_thread)
        release.wait(4)
        finished.set()
        return read(path)

    def picker(parent, title, folder, pattern):
        seen.append((folder, finished.is_set()))
        release.set()
        return "", ""

    def respond():
        progress = app.activeModalWidget()
        if isinstance(progress, QProgressDialog):
            timer.stop()
            if skip:
                progress.findChild(QPushButton).click()
            else:
                release.set()

    reader.side_effect = blocked_read
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", picker)
    timer = QTimer(interval=20)
    timer.timeout.connect(respond)
    timer.start()
    try:
        assert widgets.choose_replay(None) == ""
        assert background == [True]
        assert seen == [(str(fallback.parent if skip else replay.parent), not skip)]
    finally:
        timer.stop()
        release.set()
        assert finished.wait(1)


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional ByuN vs Dark reference")
def test_reference_metadata_identifies_both_participants():
    path = Path(os.environ["SC2_TEST_REPLAY"])
    details = sc2_paths._read_details(path)
    assert len(details["players"]) == 2
    for participant in details["players"]:
        account = participant["bnet"]
        handle = f"{account['region']}-S2-{account['subregion']}-{account['uid']}"
        assert sc2_paths._human_game_time(details, handle) == details["file_time"] > 0
    assert not sc2_paths._human_game_time(details, "2-S2-1-123456789")
