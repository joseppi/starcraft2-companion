"""Read public release metadata. No file downloads or executable replacement."""

import json
from dataclasses import dataclass
from threading import Thread
from time import time

import httpx
from PySide6.QtCore import QObject, QSettings, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QPlainTextEdit

from .version import REPOSITORY, VERSION, ZIP_NAME, version_tuple
from .widgets import box, button, label, row

ENDPOINT = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DAY = 24 * 60 * 60


@dataclass(frozen=True)
class Release:
    version: str
    notes: str

    @property
    def page(self):
        # Never launch a URL supplied in a response or a user's settings file.
        version_tuple(self.version)
        return f"https://github.com/{REPOSITORY}/releases/tag/v{self.version}"


def latest(*, transport=None):
    with (
        httpx.Client(
            timeout=5,
            follow_redirects=False,
            transport=transport,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"SC2Companion/{VERSION}",
            },
        ) as client,
        client.stream("GET", ENDPOINT) as response,
    ):
        if response.status_code == 404:
            return None
        response.raise_for_status()
        data = bytearray()
        for chunk in response.iter_bytes(65536):
            if len(data) + len(chunk) > 1_000_000:
                raise ValueError("Oversized response.")
            data.extend(chunk)
    result = json.loads(data)
    if not isinstance(result, dict):
        raise TypeError("Expected a release.")
    if result.get("draft") is not False or result.get("prerelease") is not False:
        return None
    tag = result.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("Missing version tag.")
    version_tuple(tag[1:])
    entries = result.get("assets")
    if not isinstance(entries, list) or not all(isinstance(a, dict) for a in entries):
        raise TypeError("Invalid asset list.")
    assets = {a.get("name") for a in entries if a.get("state") == "uploaded"}
    if not {ZIP_NAME, ZIP_NAME + ".sha256"} <= assets:
        raise ValueError("Release assets are incomplete.")
    notes = result.get("body")
    if notes is not None and not isinstance(notes, str):
        raise TypeError("Invalid release notes.")
    return Release(tag[1:], (notes or "")[:4000])


class Updates(QObject):
    finished = Signal(object, str)
    changed = Signal()

    def __init__(self, parent, folder):
        super().__init__(parent)
        self.settings = QSettings(str(folder / "updates.ini"), QSettings.Format.IniFormat)
        self.available = None
        self.busy = False
        self.message = ""
        self.dismissed = False
        self.finished.connect(self.receive)

    @property
    def automatic(self):
        return self.settings.value("automatic", True, type=bool)

    def set_automatic(self, enabled):
        self.settings.setValue("automatic", enabled)
        self.settings.sync()
        self.changed.emit()

    def check(self, manual=False):
        if self.busy or (not manual and not self.automatic):
            return
        now = int(time())
        try:
            last = int(self.settings.value("last_attempt", 0))
        except (ValueError, TypeError):
            last = 0
        if not manual and last > 0 and 0 <= now - last < DAY:
            cached = self.settings.value("available", "")
            try:
                if cached and version_tuple(cached) > version_tuple(VERSION):
                    self.available = Release(cached, str(self.settings.value("notes", ""))[:4000])
                    self.message = f"Version {cached} is available."
                    self.changed.emit()
            except ValueError:
                pass
            return
        self.settings.setValue("last_attempt", str(now))
        self.settings.sync()
        self.dismissed = False
        self.busy = True
        self.message = "Checking GitHub…"
        self.changed.emit()

        def run():
            release = None
            error = ""
            try:
                release = latest()
            except httpx.HTTPStatusError as exc:
                error = (
                    "GitHub limited requests. Try again later."
                    if exc.response.status_code in (403, 429)
                    else "GitHub is unavailable. Try again later."
                )
            except (httpx.HTTPError, OSError):
                error = "Could not reach GitHub. Offline practice is available."
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                error = "Could not verify the latest release."
            try:
                self.finished.emit(release, error)
            except RuntimeError:
                pass  # The window closed while the request was in flight.

        Thread(target=run, daemon=True, name="release-check").start()

    def receive(self, release, error):
        self.busy = False
        if error:
            self.message = error
        else:
            self.available = None
            self.settings.remove("available")
            self.settings.remove("notes")
            if release and version_tuple(release.version) > version_tuple(VERSION):
                self.available = release
                self.settings.setValue("available", release.version)
                self.settings.setValue("notes", release.notes)
                self.message = f"Version {release.version} is available."
            else:
                self.message = "No newer stable release found."
            self.settings.sync()
        self.changed.emit()

    def open_release(self):
        if self.available and not QDesktopServices.openUrl(QUrl(self.available.page)):
            self.message = "Could not open the release. See GitHub Releases."
            self.changed.emit()

    def show_notes(self, parent):
        if not self.available:
            return
        dialog = QDialog(parent)
        dialog.setWindowTitle("What's new")
        dialog.resize(560, 390)
        body = box(dialog, 18, 12)
        body.addWidget(label(f"SC2 Companion {self.available.version}", "title"))
        notes = QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(self.available.notes or "See GitHub for release details.")
        body.addWidget(notes, 1)
        body.addWidget(
            label(
                "Download the Windows ZIP, quit Companion from the tray and extract the "
                "entire folder into a fresh location. Your profile stays on this PC.",
                "hint",
                True,
            )
        )
        body.addLayout(
            row(
                None,
                button("Close", dialog.reject),
                button("Download update", dialog.accept, "primary"),
            )
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.open_release()
        dialog.deleteLater()
