"""Optional, local Windows OCR for the centre of the game's loading screen."""

import ctypes as ct
import os
import subprocess
from ctypes import wintypes as wt
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication

from .maps import identify_map
from .windows import user

# Windows PowerShell ships with the WinRT projection. Use a constant script, a
# binary stdin pipe and no files. The helper has no network or disk output.
READ_TITLE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Storage.Streams, ContentType=WindowsRuntime]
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
$stream = [Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$writer = [Windows.Storage.Streams.DataWriter]::new($stream)
$writer.WriteBytes($bytes.ToArray())
$null = Read-Operation $writer.StoreAsync() ([uint32])
$null = $writer.DetachStream()
$stream.Seek(0)
$decoder = Read-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Read-Operation $decoder.GetSoftwareBitmapAsync() ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (!$engine) {
    $language = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | Select-Object -First 1
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
}
$result = Read-Operation $engine.RecognizeAsync($bitmap) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
foreach ($line in $result.Lines) { [Console]::WriteLine($line.Text) }
"""


def read_title(png):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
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
            input=png,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=5,
            check=False,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode == 0:
            return identify_map(result.stdout.decode("utf-8", "replace"))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return ""


def game_process(hwnd):
    # A window title alone must never suffice to opt a different application into OCR.
    kernel = ct.windll.kernel32
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(pid))
    kernel.OpenProcess.restype = wt.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        size = wt.DWORD(1024)
        buf = ct.create_unicode_buffer(size.value)
        if kernel.QueryFullProcessImageNameW(wt.HANDLE(handle), 0, buf, ct.byref(size)):
            return Path(buf.value).name.lower() in ("sc2_x64.exe", "sc2.exe")
        return False
    finally:
        kernel.CloseHandle(wt.HANDLE(handle))


def request_title(service, match, hwnd, bounds):
    if (
        QGuiApplication.platformName() != "windows"
        or not game_process(hwnd)
        or user.GetForegroundWindow() != hwnd
    ):
        return
    screen = QGuiApplication.screenAt(bounds.center())
    if not screen:
        return
    with service.lock:
        if (
            service.clock.match is not match
            or not service.presets.read_title
            or not service.presets.enabled
            or not service.active
            or not match.screen_loading
            or not match.loading
            or match.manual_map
            or match.arena
        ):
            return
        w = bounds.width()
        capture = screen.grabWindow(hwnd, w // 4, 0, w // 2, bounds.height())
    if capture.isNull() or user.GetForegroundWindow() != hwnd:
        return
    if capture.height() > 1440:
        capture = capture.scaledToHeight(1440, Qt.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    if not capture.save(buffer, "PNG"):
        return
    data = bytes(buffer.data())

    def work():
        arena = read_title(data)
        with service.lock:
            if (
                arena
                and service.clock.match is match
                and match.loading
                and not match.manual_map
                and not match.arena
                and service.presets.read_title
                and service.presets.enabled
            ):
                match.arena = arena

    Thread(target=work, daemon=True).start()
