import os
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
from PySide6.QtWidgets import QApplication

from companion.service import Service


@pytest.fixture(scope="session")
def app():
    return QApplication([])


@pytest.fixture
def service(tmp_path):
    s = Service(tmp_path / "library.sqlite")
    yield s
    s.engine.dispose()
