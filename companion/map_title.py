"""Local, opt-in recognition of the map label on SC2's multiplayer loading screen."""

import ctypes as ct
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes as wt
from pathlib import Path
from unicodedata import normalize

import psutil
from PySide6.QtCore import QBuffer, QIODevice, QRect, Qt
from PySide6.QtGui import QGuiApplication

from .ladder import LADDER_MAPS
from .windows import bounds, find_game, user


def identify_map(text):
    """Require one unambiguous, complete ladder title, with or without LE."""

    def key(title):
        return "".join(normalize("NFKC", title).casefold().replace("’", "'").split())

    lines = {key(line) for line in text.splitlines()}
    matches = []
    for name in LADDER_MAPS:
        # Windows OCR can see a vertical stroke in place of an apostrophe
        # or read the Roman numeral III as 111. Never fuzzy-match other letters.
        title = re.escape(key(name.removesuffix(" LE")))
        title = title.replace("'", "['il]?").replace("iii", "[il1]{3}")
        if any(re.fullmatch(title + "(?:le)?", line) for line in lines):
            matches.append(name)
    return matches[0] if len(matches) == 1 else ""


def title_rect(width, height):
    # MultiplayerLoadingPanel.SC2Layout (VersusTeamsPlayerContainerTemplate).
    # At 1200 UI units high, the centered 464-wide map ends at 246 + 464.
    # MapNameLabel starts 60 units below that, at y=770. Leave room for the glow.
    scale = height / 1200
    half = round(256 * scale)
    return QRect(width // 2 - half, round(744 * scale), half * 2, round(100 * scale))


def game_window():
    """A matching window title alone must never opt another application into capture."""
    if QGuiApplication.platformName() != "windows":
        return None
    hwnd = find_game()
    if not hwnd or hwnd != user.GetForegroundWindow():
        return None
    pid = wt.DWORD()
    if not user.GetWindowThreadProcessId(hwnd, ct.byref(pid)):
        return None
    try:
        if psutil.Process(pid.value).name().casefold() in ("sc2_x64.exe", "sc2.exe"):
            return hwnd
    except psutil.Error:
        pass
    return None


def uncovered(hwnd, region, ratio):
    # Qt can include a window over the game. Check the label's center and
    # corners, including when the player has dragged the picker over it.
    origin = wt.POINT()
    if not user.ClientToScreen(hwnd, ct.byref(origin)):
        return False
    for point in (
        region.center(),
        region.topLeft(),
        region.topRight(),
        region.bottomLeft(),
        region.bottomRight(),
    ):
        pixel = wt.POINT(origin.x + round(point.x() * ratio), origin.y + round(point.y() * ratio))
        if user.WindowFromPoint(pixel) != hwnd:
            return False
    return True


def capture_title(hwnd):
    """Grab only the label, in logical client coordinates, on the Qt thread."""
    area = bounds(hwnd, "")
    if not area or area.width() < 420 or area.height() < 400:
        return None
    screen = QGuiApplication.screenAt(area.center())
    rect = wt.RECT()
    if not screen or not user.GetClientRect(hwnd, ct.byref(rect)):
        return None
    ratio = screen.devicePixelRatio()
    # bounds() clips to a display. Don't offset a crop from a clipped window.
    if abs(area.width() * ratio - rect.right) > 1 or abs(area.height() * ratio - rect.bottom) > 1:
        return None
    region = title_rect(area.width(), area.height())
    if (
        not area.contains(region.translated(area.topLeft()))
        or not uncovered(hwnd, region, ratio)
        or hwnd != user.GetForegroundWindow()
    ):
        return None
    shot = screen.grabWindow(hwnd, *region.getRect())
    if shot.isNull() or hwnd != user.GetForegroundWindow():
        return None
    return shot.toImage()


# Windows PowerShell projects WinRT without shipping an OCR model or another
# runtime. The command is constant. Image bytes travel only over a private pipe.
READ_TITLE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Length -eq 1 -and
    $_.GetGenericArguments().Length -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation' + [char]96 + '1'
} | Select-Object -First 1
function Read-Operation($operation, $type) {
    $method.MakeGenericMethod($type).Invoke($null, @($operation)).GetAwaiter().GetResult()
}
$bytes = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($bytes)
$bytes.Position = 0
$stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($bytes)
$decoder = Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Read-Operation $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (!$engine) {
    $language = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Select-Object -First 1
    if (!$language) { exit 1 }
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
}
$result = Read-Operation $engine.RecognizeAsync($bitmap) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
"""


def read_title(image):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.scaledToWidth(800, Qt.TransformationMode.SmoothTransformation).save(buffer, "PNG"):
        return ""
    try:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run(
            [
                str(shell),
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                READ_TITLE,
            ],
            input=bytes(buffer.data()),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, KeyError, subprocess.TimeoutExpired):
        return ""
    return identify_map(result.stdout.decode("utf-8", "replace")) if not result.returncode else ""


class TitleReader:
    """Capture on the GUI thread. The worker knows nothing about the live game."""

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="map-title")
        self.match = self.pending = None

    def close(self):
        self.pending = None
        self.worker.shutdown(wait=False, cancel_futures=True)

    def update(self, service, match, now):
        with service.lock:
            clock = service.clock
            if self.match is not clock.match:
                self.match = clock.match
                self.pending = None
                self.attempts = 0
                self.retry_at = 0
            if (
                not match
                or clock.match is not match
                or clock.loading_screen_at is None
                or clock.manual
                or clock.hidden
                or not match.loading
                or match.eligible is False
                or match.random
                or match.chosen
                or match.dismissed
                or match.arena
                or service.pending_for(match)
                or not service.has_map_plan
                or not service.automatic
                or service.practice_active
            ):
                self.pending = None
                return
            if now - clock.loading_screen_at > 0.25:
                return
            if self.pending is not None:
                if not self.pending.done():
                    return
                arena = self.pending.result()
                self.pending = None
                if arena and self.hwnd == game_window():
                    match.arena = arena
                    return
            # One retry on a new poll for a blank or fading loading screen.
            if self.attempts >= 2 or now < self.retry_at:
                return
            self.retry_at = now + 0.6
            self.hwnd = game_window()
            if self.hwnd:
                self.attempts += 1
                image = capture_title(self.hwnd)
                if image is not None:
                    self.pending = self.worker.submit(read_title, image)
