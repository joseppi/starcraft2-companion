import os
from pathlib import Path
from unittest.mock import Mock

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
from PySide6.QtWidgets import QApplication, QFileDialog

from companion.service import Service


@pytest.fixture(scope="session")
def app():
    return QApplication([])


@pytest.fixture
def service(tmp_path):
    s = Service(tmp_path / "library.sqlite")
    yield s
    s.engine.dispose()


@pytest.fixture
def replay_picker(tmp_path, monkeypatch):
    """Keep picker tests out of the signed-in player's actual Documents folder."""
    root = tmp_path / "Documents" / "StarCraft II"
    replay = root / "Accounts/123/2-S2-1-456/Replays/Multiplayer/game.SC2Replay"
    replay.parent.mkdir(parents=True)
    replay.write_bytes(b"account game")
    os.utime(replay, (1000, 1000))
    shared = root / "Replays/Multiplayer/offline.SC2Replay"
    shared.parent.mkdir(parents=True)
    shared.touch()
    monkeypatch.setattr("companion.sc2_paths.documents", lambda: root)
    monkeypatch.setattr(
        "companion.sc2_paths._played_at", lambda path, account, stamp: 1000 if path == replay else 0
    )
    picker = Mock(return_value=("", ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", picker)
    return picker, replay
