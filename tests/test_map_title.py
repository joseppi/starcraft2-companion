"""Screen recognition must never keep reading when SC2 leaves loading."""

import subprocess
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QImage
from test_maps import LOADING, MAP, report

from companion import map_title
from companion.ladder import LADDER_MAPS
from companion.maps import DEFAULT


@pytest.mark.parametrize("name", LADDER_MAPS)
def test_whole_title_only(name):
    assert map_title.identify_map(name) == name
    assert map_title.identify_map(name.upper().replace("'", "’").replace(" ", "   ")) == name
    assert map_title.identify_map(name.removesuffix(" LE")) == name
    assert not map_title.identify_map(f"{name} remake")
    assert not map_title.identify_map(f"Try playing {name}")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "At Eternity's",
        "Old Sun",
        "Sanctuary II LE",
        "King Sejong Station LE",
        "Blackrock LE\r\nRainfall LE",
        "Washou LE",
        "BlackrockLE2",
        "Rainfall LE – TEST",
    ],
)
def test_ambiguous_partial_and_unknown_titles_are_ignored(text):
    assert map_title.identify_map(text) == ""


def test_observed_stroke_substitutions_are_limited_to_their_positions():
    assert map_title.identify_map("At Eternityls Edge LE") == "At Eternity's Edge LE"
    assert map_title.identify_map("AT ETERNITYIS EDGE LE") == "At Eternity's Edge LE"
    assert map_title.identify_map("SANCTUARY 111 LE") == "Sanctuary III LE"
    assert not map_title.identify_map("Rainfa11 LE")


@pytest.mark.parametrize(
    "size", [(1024, 768), (1280, 720), (1920, 1080), (3440, 1440), (3840, 2160)]
)
def test_grab_only_covers_the_centered_label_below_the_map(size):
    width, height = size
    region = map_title.title_rect(width, height)
    units = height / 1200
    assert abs(region.center().x() - width / 2) <= 1
    assert 710 * units < region.top() < 770 * units
    assert 815 * units < region.bottom() < 855 * units
    assert 464 * units < region.width() < 550 * units


def test_capture_respects_client_dpi_focus_and_clipping(app, monkeypatch):
    area = QRect(-1280, 0, 1280, 720)
    screen = Mock()
    screen.devicePixelRatio.return_value = 1.5
    screen.grabWindow.return_value.isNull.return_value = False
    monkeypatch.setattr(map_title, "bounds", lambda *_: area)
    monkeypatch.setattr(map_title, "QGuiApplication", SimpleNamespace(screenAt=lambda _: screen))

    def dimensions(hwnd, rect):
        rect._obj.right, rect._obj.bottom = 1920, 1080
        return True

    user = Mock()
    user.GetClientRect.side_effect = dimensions
    user.GetForegroundWindow.return_value = 37
    user.WindowFromPoint.return_value = 37
    monkeypatch.setattr(map_title, "user", user)
    assert map_title.capture_title(37) is screen.grabWindow.return_value.toImage.return_value
    screen.grabWindow.assert_called_once_with(37, *map_title.title_rect(1280, 720).getRect())
    user.WindowFromPoint.return_value = 55
    assert map_title.capture_title(37) is None
    assert screen.grabWindow.call_count == 1
    user.WindowFromPoint.return_value = 37
    user.GetForegroundWindow.side_effect = [37, 89]
    assert map_title.capture_title(37) is None
    screen.grabWindow.reset_mock()
    area.setWidth(1000)
    assert map_title.capture_title(37) is None
    screen.grabWindow.assert_not_called()


def test_foreground_must_be_the_real_game_process(monkeypatch):
    user = Mock()
    user.GetForegroundWindow.return_value = 37
    monkeypatch.setattr(map_title, "user", user)
    monkeypatch.setattr(map_title, "find_game", lambda: 37)
    monkeypatch.setattr(
        map_title, "QGuiApplication", SimpleNamespace(platformName=lambda: "windows")
    )
    process = Mock()
    monkeypatch.setattr(map_title.psutil, "Process", process)
    process.return_value.name.return_value = "editor.exe"
    assert not map_title.game_window()
    process.return_value.name.return_value = "SC2_x64.exe"
    assert map_title.game_window() == 37
    process.side_effect = map_title.psutil.NoSuchProcess(1)
    assert not map_title.game_window()
    process.reset_mock()
    user.GetForegroundWindow.return_value = 12
    assert not map_title.game_window()
    process.assert_not_called()


def test_windows_ocr_uses_hidden_process_and_in_memory_input(monkeypatch):
    image = QImage(512, 100, QImage.Format.Format_RGB32)
    image.fill(0)
    run = Mock(return_value=SimpleNamespace(stdout=MAP.encode(), returncode=0))
    monkeypatch.setattr(subprocess, "run", run)
    assert map_title.read_title(image) == MAP
    args, kwargs = run.call_args
    assert args[0][-1] == map_title.READ_TITLE
    assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW and kwargs["timeout"] <= 3
    assert kwargs["input"].startswith(b"\x89PNG")
    run.return_value.returncode = 1
    assert not map_title.read_title(image)
    for failure in (OSError(), subprocess.TimeoutExpired("powershell", 3)):
        run.side_effect = failure
        assert not map_title.read_title(image)


@pytest.fixture
def reader(service, monkeypatch):
    cfg = service.presets.model_copy(deep=True)
    cfg.replace(MAP, "TvZ", [1])
    service.set_presets(cfg)
    service.configure(service.settings.model_copy(update={"detect_loading_map": True}))
    monkeypatch.setattr(map_title, "game_window", Mock(return_value=19))
    monkeypatch.setattr(map_title, "capture_title", Mock(return_value=object()))
    reader = map_title.TitleReader()
    monkeypatch.setattr(reader.worker, "submit", Mock(side_effect=lambda *_: Future()))
    yield reader
    reader.close()


def test_only_actual_fresh_loading_reports_allow_capture(service, reader):
    for t, screens, races, replay in (
        (0, (), ("Terr", "Zerg"), False),
        (1, (), ("Terr", "Zerg"), False),
        (0, [*LOADING, "Options"], ("Terr", "Zerg"), False),
        (60, LOADING, ("Terr", "Zerg"), False),
        (0, LOADING, ("Terr", "Zerg"), True),
        (0, LOADING, ("Terr", "Zerg", "Prot"), False),
        (0, LOADING, ("Terr", "Rand"), False),
    ):
        report(service, t, races, screens, replay=replay)
        reader.update(service, service.clock.match, 1)
        report(service, 0, (), ["ScreenBackgroundSC2/Menu"])
    report(service, 0, screens=LOADING)
    reader.update(service, service.clock.match, 1.5)
    service.clock.fail(1.6)
    reader.update(service, service.clock.match, 1.6)
    map_title.capture_title.assert_not_called()
    report(service, 0, screens=LOADING, now=2)
    reader.update(service, service.clock.match, 2)
    map_title.capture_title.assert_called_once_with(19)


def test_stale_poll_cannot_apply_result_until_loading_is_confirmed(service, reader):
    report(service, 0, screens=LOADING)
    match = service.clock.match
    reader.update(service, match, 1)
    reader.pending.set_result(MAP)
    reader.update(service, match, 1.6)
    assert not match.arena
    report(service, 0, screens=LOADING, now=1.7)
    reader.update(service, match, 1.71)
    assert match.arena == MAP
    map_title.capture_title.assert_called_once()


@pytest.mark.parametrize(
    "stop",
    [
        "game",
        "cancel",
        "new_match",
        "disconnect",
        "inferred",
        "queued",
        "chosen",
        "disabled",
        "hidden",
        "manual",
        "practice",
        "focus",
        "no_plan",
        "disarmed",
    ],
)
def test_late_ocr_cannot_cross_match_or_override_a_choice(service, reader, stop):
    report(service, 0, screens=LOADING)
    match = service.clock.match
    reader.update(service, match, 1)
    job = reader.pending
    if stop == "game":
        report(service, 1)
    elif stop in ("cancel", "new_match"):
        report(service, 0, (), ["ScreenBackgroundSC2/Menu"])
        if stop == "new_match":
            report(service, 0, screens=LOADING)
    elif stop == "disconnect":
        service.clock.fail(1.1)
    elif stop == "inferred":
        report(service, 0)
    elif stop == "queued":
        service.use_next_game(1)
    elif stop == "chosen":
        assert service.pick(match, 1)
    elif stop == "disabled":
        service.configure(service.settings.model_copy(update={"detect_loading_map": False}))
    elif stop == "hidden":
        service.control("visibility")
    elif stop == "manual":
        service.control("start", 1)
    elif stop == "practice":
        service.playing_offline = True
    elif stop == "focus":
        map_title.game_window.return_value = None
    elif stop == "no_plan":
        cfg = service.presets.model_copy(deep=True)
        cfg.replace(MAP, "TvZ", [])
        assert cfg.lists.keys() == {DEFAULT}
        service.set_presets(cfg)
    elif stop == "disarmed":
        service.control("disarm")
    job.set_result(MAP)
    reader.update(service, match, 1.2)
    assert not match.arena and (not service.clock.match or not service.clock.match.arena)
    map_title.capture_title.assert_called_once()


def test_one_retry_for_fade_in_then_stop(service, reader):
    report(service, 0, (), LOADING)
    match = service.clock.match
    reader.update(service, match, 1)
    reader.pending.set_result("")
    reader.update(service, match, 1.1)
    reader.update(service, match, 2)
    map_title.capture_title.assert_called_once()
    for t in (2, 3, 4, 5):
        report(service, 0, screens=LOADING, now=t)
        reader.update(service, match, t)
        if reader.pending:
            reader.pending.set_result("")
    assert map_title.capture_title.call_count == 2 and not match.arena
