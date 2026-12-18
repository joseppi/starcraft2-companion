"""Resolve and optionally download the isolated experimental bot worker runtime."""

import hashlib
import os
import shutil
import sys
import zipfile
from pathlib import Path
from threading import Event, Thread
from urllib.parse import urlparse

import httpx
from PySide6.QtCore import QObject, Signal

from companion import map_depot
from companion.version import REPOSITORY, VERSION

BOT_ZIP_NAME = "SC2Companion-BotWorker-Windows-x64.zip"
BOT_FOLDER_NAME = "bot-worker"
EXPERIMENTAL_DISCLAIMER = (
    "Experimental side project — Zerg bot is furthest along; "
    "Terran & Protoss bots are very early and not meant to challenge Diamond+."
)
ALLOWED_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
MAX_SHA256_BYTES = 4096
MAX_ZIP_BYTES = 512 * 1024 * 1024

PROJECT = (
    Path(sys.executable).resolve().parents[2]
    if getattr(sys, "frozen", False) and Path(sys.executable).parent.parent.name == "dist"
    else Path(__file__).resolve().parents[2]
)


def profile_dir(explicit=None):
    if explicit is not None:
        return Path(explicit)
    env_home = os.environ.get("SC2_COMPANION_HOME", "").strip()
    if env_home:
        return Path(env_home)
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
    return Path(local_app) / "SC2 Companion"


def _has_worker(root, script_dir):
    return (root / "runtime/Scripts/python.exe").is_file() and (
        script_dir / "queenbot_player.py"
    ).is_file()


def runtime_root(explicit_profile=None):
    """Return the active bot worker root (<profile>/bot-worker or dev local/queenbot/worker)."""
    downloaded = profile_dir(explicit_profile) / BOT_FOLDER_NAME
    if _has_worker(downloaded, downloaded / "scripts"):
        return downloaded
    dev = PROJECT / "local/queenbot/worker"
    if _has_worker(dev, PROJECT / "tools"):
        return dev
    return None


def python_executable(explicit_profile=None):
    root = runtime_root(explicit_profile)
    if root is None:
        return PROJECT / "local/queenbot/worker/runtime/Scripts/python.exe"
    return root / "runtime/Scripts/python.exe"


def worker_script(relative, explicit_profile=None):
    root = runtime_root(explicit_profile)
    downloaded = profile_dir(explicit_profile) / BOT_FOLDER_NAME
    if root is not None and root == downloaded:
        return downloaded / "scripts" / relative
    return PROJECT / "tools" / relative


def _validate_https_url(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError(f"Untrusted download URL: {url}")
    return url


def safe_extract_zip(zip_path, target_dir):
    """Extract zip_path into target_dir while rejecting any path traversal entries."""
    target = Path(target_dir).resolve()
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as archive:
        for info in archive.infolist():
            name = info.filename
            if name.startswith(("/", "\\")):
                raise ValueError(f"Unsafe zip entry path: {name}")
            parts = Path(name).parts
            if ".." in parts or (parts and ":" in parts[0]):
                raise ValueError(f"Unsafe zip entry path: {name}")
            dest = (target / name).resolve()
            if dest != target and target not in dest.parents:
                raise ValueError(f"Zip entry escapes target directory: {name}")
        archive.extractall(target)


def _fetch_release_assets(client):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"SC2Companion/{VERSION}",
    }
    for endpoint in (
        f"https://api.github.com/repos/{REPOSITORY}/releases/tags/v{VERSION}",
        f"https://api.github.com/repos/{REPOSITORY}/releases/latest",
    ):
        resp = client.get(endpoint, headers=headers)
        if resp.status_code == 404:
            continue
        resp.raise_for_status()
        data = resp.json()
        assets = {
            a.get("name"): a.get("browser_download_url")
            for a in (data.get("assets") or [])
            if isinstance(a, dict) and a.get("state") == "uploaded"
        }
        zip_url = assets.get(BOT_ZIP_NAME)
        sha_url = assets.get(f"{BOT_ZIP_NAME}.sha256")
        if zip_url and sha_url:
            return _validate_https_url(zip_url), _validate_https_url(sha_url)
    raise RuntimeError(f"{BOT_ZIP_NAME} is not published on the current GitHub release yet.")


def _download_bytes(client, url, max_bytes, cancelled):
    _validate_https_url(url)
    data = bytearray()
    with client.stream("GET", url, follow_redirects=True) as resp:
        _validate_https_url(str(resp.url))
        resp.raise_for_status()
        for chunk in resp.iter_bytes(65536):
            if cancelled.is_set():
                raise RuntimeError("Download cancelled.")
            if len(data) + len(chunk) > max_bytes:
                raise ValueError("Downloaded checksum file is too large.")
            data.extend(chunk)
    return bytes(data)


def _download_file(client, url, dest, max_bytes, progress, cancelled):
    _validate_https_url(url)
    digest = hashlib.sha256()
    written = 0
    with client.stream("GET", url, follow_redirects=True) as resp:
        _validate_https_url(str(resp.url))
        resp.raise_for_status()
        total = int(resp.headers.get("content-length") or 0)
        with open(dest, "wb") as handle:
            for chunk in resp.iter_bytes(65536):
                if cancelled.is_set():
                    raise RuntimeError("Download cancelled.")
                written += len(chunk)
                if written > max_bytes:
                    raise ValueError("Bot runtime archive exceeds size limit.")
                handle.write(chunk)
                digest.update(chunk)
                if total > 0:
                    progress(min(95, max(1, int(written * 95 / total))))
    return digest.hexdigest()


def install_from_github(profile_folder, progress, cancelled, *, transport=None):
    """Download, verify SHA-256, and extract the optional experimental bot runtime."""
    folder = Path(profile_folder)
    staging = folder / f"{BOT_FOLDER_NAME}.staging"
    target = folder / BOT_FOLDER_NAME
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.Client(timeout=30, follow_redirects=True, transport=transport) as client:
            zip_url, sha_url = _fetch_release_assets(client)
            raw_sha = _download_bytes(client, sha_url, MAX_SHA256_BYTES, cancelled)
            expected = raw_sha.decode("utf-8").strip().split()[0].lower()
            if len(expected) != 64:
                raise ValueError("Invalid SHA-256 checksum file.")
            zip_path = staging / BOT_ZIP_NAME
            actual = _download_file(client, zip_url, zip_path, MAX_ZIP_BYTES, progress, cancelled)
            if actual.lower() != expected:
                raise ValueError("Bot runtime checksum mismatch. Download aborted.")
        progress(97)
        extracted = staging / "extracted"
        safe_extract_zip(zip_path, extracted)
        if not (extracted / "runtime/Scripts/python.exe").is_file():
            raise ValueError("Downloaded archive is missing runtime/Scripts/python.exe.")
        backup = folder / f"{BOT_FOLDER_NAME}.old"
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        if target.exists():
            target.rename(backup)
        extracted.rename(target)
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        progress(100)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


class BotRuntimeDownloader(QObject):
    progress = Signal(int)
    finished = Signal(str)
    changed = Signal()

    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder = Path(folder)
        self.busy = False
        self.message = ""
        self.cancelled = Event()
        self.progress.connect(self._on_progress)
        self.finished.connect(self._on_finished)

    def _on_progress(self, pct):
        self.message = f"Downloading experimental bot runtime… {pct}%"
        self.changed.emit()

    def _on_finished(self, error):
        self.busy = False
        self.message = error or "Experimental bot runtime ready."
        self.changed.emit()

    def cancel(self):
        self.cancelled.set()

    def start(self, *, transport=None):
        if self.busy:
            return
        self.busy = True
        self.cancelled.clear()
        self.message = "Checking GitHub release for bot runtime…"
        self.changed.emit()

        def run():
            error = ""
            try:
                install_from_github(
                    self.folder, self.progress.emit, self.cancelled, transport=transport
                )
            except (httpx.HTTPError, OSError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
                error = str(exc) or "Could not download the experimental bot runtime."
            self.finished.emit(error)

        Thread(target=run, daemon=True, name="bot-runtime-download").start()


def download_map_to_profile(digest: str, profile_folder) -> Path:
    """Download a verified .s2ma map from Blizzard's depot into <profile>/opponents/maps/."""
    if not map_depot.DIGEST.fullmatch(digest):
        raise ValueError("Invalid map hash.")
    data = map_depot.archive(digest)
    dest_dir = Path(profile_folder) / "opponents/maps"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{digest}.s2ma"
    tmp = dest_dir / f"{digest}.s2ma.tmp"
    tmp.write_bytes(data)
    tmp.replace(dest)
    return dest


class MapDownloader(QObject):
    finished = Signal(str, str)

    def __init__(self, parent, folder):
        super().__init__(parent)
        self.folder = Path(folder)
        self.busy = False

    def start(self, digest: str):
        if self.busy:
            return
        self.busy = True

        def run():
            saved, error = "", ""
            try:
                saved = str(download_map_to_profile(digest, self.folder))
            except (httpx.HTTPError, OSError, ValueError, RuntimeError) as exc:
                error = str(exc) or "Could not download map from Blizzard depot."
            self.busy = False
            self.finished.emit(saved, error)

        Thread(target=run, daemon=True, name="map-depot-download").start()
