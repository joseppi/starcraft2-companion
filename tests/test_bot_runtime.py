"""Tests for optional experimental bot runtime resolution, verification, and UI badges."""

import hashlib
import io
import json
import zipfile

import httpx
import pytest

from companion.play import bot_runtime
from companion.play.setup import CustomPane, LaunchPanel


def _make_worker_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_runtime_root_prefers_downloaded_profile_worker(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    worker = profile / "bot-worker"
    (worker / "runtime/Scripts").mkdir(parents=True)
    (worker / "runtime/Scripts/python.exe").write_bytes(b"py")
    (worker / "scripts/replay_bots").mkdir(parents=True)
    (worker / "scripts/queenbot_player.py").write_text("print('ok')", encoding="utf-8")
    (worker / "scripts/replay_bots/player.py").write_text("print('ok')", encoding="utf-8")

    monkeypatch.setenv("SC2_COMPANION_HOME", str(profile))
    assert bot_runtime.runtime_root() == worker
    assert bot_runtime.python_executable() == worker / "runtime/Scripts/python.exe"
    assert bot_runtime.worker_script("replay_bots/player.py") == (
        worker / "scripts/replay_bots/player.py"
    )


def test_safe_extract_zip_rejects_traversal(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(_make_worker_zip({"../escape.txt": b"nope"}))
    with pytest.raises(ValueError, match="Unsafe zip entry"):
        bot_runtime.safe_extract_zip(bad, tmp_path / "out")

    abs_zip = tmp_path / "abs.zip"
    abs_zip.write_bytes(_make_worker_zip({"/abs.txt": b"nope"}))
    with pytest.raises(ValueError, match="Unsafe zip entry"):
        bot_runtime.safe_extract_zip(abs_zip, tmp_path / "out2")


def test_install_from_github_verifies_sha256_and_extracts(tmp_path):
    archive = _make_worker_zip(
        {
            "runtime/Scripts/python.exe": b"py",
            "scripts/queenbot_player.py": b"print(1)",
            "scripts/replay_bots/player.py": b"print(2)",
        }
    )
    digest = hashlib.sha256(archive).hexdigest()
    release_payload = json.dumps(
        {
            "assets": [
                {
                    "name": bot_runtime.BOT_ZIP_NAME,
                    "state": "uploaded",
                    "browser_download_url": "https://github.com/joseppi/starcraft2-companion/releases/download/v0.1.0/SC2Companion-BotWorker-Windows-x64.zip",
                },
                {
                    "name": f"{bot_runtime.BOT_ZIP_NAME}.sha256",
                    "state": "uploaded",
                    "browser_download_url": "https://github.com/joseppi/starcraft2-companion/releases/download/v0.1.0/SC2Companion-BotWorker-Windows-x64.zip.sha256",
                },
            ]
        }
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/tags/v0.1.0") or request.url.path.endswith(
            "/releases/latest"
        ):
            return httpx.Response(200, content=release_payload)
        if request.url.path.endswith(".sha256"):
            return httpx.Response(200, content=f"{digest}  {bot_runtime.BOT_ZIP_NAME}\n".encode())
        if request.url.path.endswith(".zip"):
            return httpx.Response(200, content=archive)
        return httpx.Response(404)

    progress_values = []
    bot_runtime.install_from_github(
        tmp_path,
        progress_values.append,
        bot_runtime.Event(),
        transport=httpx.MockTransport(handler),
    )
    assert (tmp_path / "bot-worker/runtime/Scripts/python.exe").is_file()
    assert progress_values[-1] == 100


def test_install_from_github_rejects_checksum_mismatch(tmp_path):
    archive = _make_worker_zip({"runtime/Scripts/python.exe": b"py"})
    bad_digest = "0" * 64
    release_payload = json.dumps(
        {
            "assets": [
                {
                    "name": bot_runtime.BOT_ZIP_NAME,
                    "state": "uploaded",
                    "browser_download_url": "https://github.com/joseppi/starcraft2-companion/releases/download/v0.1.0/SC2Companion-BotWorker-Windows-x64.zip",
                },
                {
                    "name": f"{bot_runtime.BOT_ZIP_NAME}.sha256",
                    "state": "uploaded",
                    "browser_download_url": "https://github.com/joseppi/starcraft2-companion/releases/download/v0.1.0/SC2Companion-BotWorker-Windows-x64.zip.sha256",
                },
            ]
        }
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".sha256"):
            return httpx.Response(
                200, content=f"{bad_digest}  {bot_runtime.BOT_ZIP_NAME}\n".encode()
            )
        if request.url.path.endswith(".zip"):
            return httpx.Response(200, content=archive)
        if "/releases/" in request.url.path:
            return httpx.Response(200, content=release_payload)
        return httpx.Response(404)

    with pytest.raises(ValueError, match="checksum mismatch"):
        bot_runtime.install_from_github(
            tmp_path,
            lambda _: None,
            bot_runtime.Event(),
            transport=httpx.MockTransport(handler),
        )
    assert not (tmp_path / "bot-worker").exists()


def test_experimental_badges_and_banner_toggle(app):
    pane = CustomPane()
    panel = LaunchPanel()
    assert pane.experimental_badge.text() == "EXPERIMENTAL"
    assert panel.watch_badge.text() == "EXPERIMENTAL"
    assert pane.experimental_banner.isHidden()
    pane.bot.setChecked(True)
    assert not pane.experimental_banner.isHidden()
    pane.builtin.setChecked(True)
    assert pane.experimental_banner.isHidden()


def test_download_map_to_profile_saves_verified_s2ma(tmp_path, monkeypatch):
    from companion.opponents.tickets import Catalog

    data = b"MPQ\x1a" + b"map-bytes"
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(
        bot_runtime.map_depot, "archive", lambda key: data if key == digest else b""
    )
    saved = bot_runtime.download_map_to_profile(digest, tmp_path)
    assert saved == tmp_path / "opponents/maps" / f"{digest}.s2ma"
    assert saved.read_bytes() == data
    assert Catalog(tmp_path, tmp_path / "opponents", 98745).map_data(digest) == data
