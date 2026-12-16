import hashlib
import os
import struct
import time
import zlib
from pathlib import Path
from threading import Event

import httpx
import pytest
from PySide6.QtCore import QEvent
from PySide6.QtGui import QColor, QImage

from companion import imports, sc2_icons
from companion.app import unsaved
from companion.dialogs import Preferences
from companion.model import STRUCTURES, seed
from companion.timeline import Pack, enlarged_icon
from companion.window import Window


def texture():
    # Solid red DXT5, no third-party art.
    header = bytearray(128)
    header[84:88] = b"DXT5"
    block = struct.pack("<BB6sHHI", 255, 0, bytes(6), 0xF800, 0, 0)
    chunk = b"Z" + zlib.compress(header + block * 361)
    return b"BLTE" + struct.pack(">III", 36, 0, len(chunk)) + bytes(20) + chunk


@pytest.fixture
def archive(monkeypatch):
    data = texture()
    entry = ("abcd", 42, len(data), hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(sc2_icons, "ICONS", {"Barracks": entry})
    requests = []

    def serve(request):
        requests.append(request)
        span = f"42-{41 + len(data)}"
        assert request.headers["range"] == "bytes=" + span
        assert request.url.host == "eu.cdn.blizzard.com"
        return httpx.Response(
            206, headers={"Content-Range": f"bytes {span}/9999"}, stream=httpx.ByteStream(data)
        )

    original = httpx.Client
    monkeypatch.setattr(
        sc2_icons.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(serve), **kw)
    )
    return requests


def test_catalog():
    assert set(STRUCTURES) <= sc2_icons.ICONS.keys()
    assert len(sc2_icons.ICONS) == 35
    for archive, offset, length, digest in sc2_icons.ICONS.values():
        assert len(bytes.fromhex(archive)) == 16 and len(bytes.fromhex(digest)) == 32
        assert offset >= 0 and 0 < length < 10000


def test_repair_and_refresh(tmp_path, archive):
    def check(refresh=False):
        sc2_icons.download(tmp_path, lambda i: None, Event(), refresh)

    check()
    png = tmp_path / "barracks.png"
    assert QImage(str(png)).pixelColor(75, 75).name() == "#ff0000"
    # Comparing different QImage formats must not replace a healthy file.
    os.utime(png, (1_500_000_000, 1_500_000_000))
    check()
    assert png.stat().st_mtime == 1_500_000_000
    png.write_bytes(b"bad")
    check()
    assert not QImage(str(png)).isNull()
    assert len(archive) == 1
    next(tmp_path.glob("*.blte")).write_bytes(bytes(len(texture())))
    check()
    assert len(archive) == 2
    check(True)
    assert len(archive) == 3


def test_alpha_safe_enlargement():
    # Fully transparent green next to opaque red must not bleed into the red edge.
    image = enlarged_icon(2, 1, bytes.fromhex("ff0000ff 00ff0000"))
    assert (image.width(), image.height()) == (8, 4)
    colors = [image.pixelColor(x, 2) for x in range(8)]
    assert colors[0].alpha() == 255 and colors[-1].alpha() == 0
    assert any(0 < c.alpha() < 255 for c in colors)
    assert all(c.green() == 0 and c.red() == 255 for c in colors if c.alpha())


def test_large_strip_preserves_layout_and_originals(app, service, archive):
    w = Window(service, False)
    game = w.game_icons
    try:
        game.check()
        settle(app, game)
        path = game.folder / "barracks.png"
        original = path.read_bytes()
        pack = w.pack
        assert pack.display_image("Barracks", 76).width() == 76
        assert pack.display_image("Barracks", 77).width() == 304
        assert "Supply Depot" not in pack.large
        again = game.pack(str(game.folder))
        assert again.large["Barracks"].cacheKey() == pack.large["Barracks"].cacheKey()
        (service.folder / "barracks.png").write_bytes(original)
        assert not game.pack(str(service.folder)).large

        def sprite(pack):
            w.overlay.load(seed(), pack, service.settings)
            w.overlay.resize(816, 300)
            w.overlay.seek(110)
            return next((box, img) for c, box, img in w.overlay.sprites() if c.at == 110)

        rect, enhanced = sprite(pack)
        native_rect, native = sprite(game.pack(str(game.folder), upscale=False))
        assert rect == native_rect and enhanced.width() == native.width() * 4
        dialog = Preferences(w)
        page = dialog.icon_page
        app.sendEvent(page.tiles["Marine"], QEvent(QEvent.Enter))
        assert page.sample.accessibleName() == "Marine"
        assert not unsaved(dialog)
        page.upscale.click()
        assert unsaved(dialog) and not dialog.test_pack.large
        dialog.reject()
        assert game.upscale and w.pack.large
        dialog = Preferences(w)
        dialog.icon_page.upscale.click()
        dialog.apply()
        assert not game.upscale and not w.pack.large
        assert path.read_bytes() == original and len(archive) == 1
    finally:
        w.shutdown()
        w.close()


def test_repair_updates_preview_in_place_without_network(app, service, archive):
    w = Window(service, False)
    try:
        game = w.game_icons
        game.check()
        settle(app, game)
        path = game.folder / "barracks.png"
        bad = QImage(76, 76, QImage.Format_ARGB32)
        bad.fill(QColor("blue"))
        assert bad.save(str(path))
        dialog = Preferences(w)
        assert dialog.test_pack.large["Barracks"].pixelColor(1, 1) == QColor("blue")
        dialog.icon_page.check.click()
        assert not dialog.apply_button.isEnabled()
        settle(app, game)
        assert dialog.apply_button.isEnabled()
        assert dialog.test_pack.large["Barracks"].pixelColor(1, 1) == QColor("red")
        assert len(archive) == 1
        dialog.apply()
    finally:
        w.shutdown()
        w.close()


@pytest.mark.parametrize(
    "status,span,data",
    [(200, "0-2", b"abc"), (206, "1-3", b"abc"), (206, "0-2", b"def"), (206, "0-2", b"abcd")],
)
def test_bad_range_or_hash(status, span, data):
    def reply(request):
        return httpx.Response(
            status, headers={"Content-Range": f"bytes {span}/100"}, stream=httpx.ByteStream(data)
        )

    with httpx.Client(transport=httpx.MockTransport(reply)) as client, pytest.raises(ValueError):
        sc2_icons.fetch(client, "abcd", 0, 3, hashlib.sha256(b"abc").hexdigest())


def settle(app, game):
    deadline = time.monotonic() + 5
    while game.busy and time.monotonic() < deadline:
        time.sleep(0.01)
        app.processEvents()
    assert not game.busy


def test_auto_manual_and_opt_out(app, service, archive):
    w = Window(service, False)
    game = w.game_icons
    try:
        game.check()
        game.check()
        settle(app, game)
        assert len(archive) == 1 and w.pack.custom == {"Barracks"}
        assert Path(service.settings.icons) == game.folder
        game.check()
        assert not game.busy
        dialog = Preferences(w)
        dialog.icon_page.built_in()
        dialog.apply()
        game.check()
        assert not game.busy and not w.pack.custom and not game.automatic
        dialog = Preferences(w)
        dialog.icon_page.check.click()
        settle(app, game)
        dialog.refresh()
        assert dialog.test_pack.custom == {"Barracks"} and not w.pack.custom
        assert len(archive) == 1
        dialog.icon_page.refresh.click()
        settle(app, game)
        assert len(archive) == 2
        dialog.reject()
        assert not service.settings.icons
        game.set_automatic(True)
        w.pack = Pack(str(game.folder))
        w.pack.folder = "personal-pack"
        game.check()
        assert not game.busy
    finally:
        w.shutdown()
        w.close()


def test_offline_keeps_bundled_pack(app, service, monkeypatch):
    def offline(*args):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(sc2_icons, "fetch", offline)
    w = Window(service, False)
    try:
        w.game_icons.check()
        settle(app, w.game_icons)
        assert not w.pack.custom and not service.settings.icons
        assert "unavailable" in w.game_icons.message
    finally:
        w.shutdown()
        w.close()


def test_spawning_cache_is_bounded_in_time_and_edits_are_private(monkeypatch):
    calls = []

    def fetch(url, transport):
        calls.append(url)
        return [seed()]

    monkeypatch.setattr(imports, "_fetch_page", fetch)
    monkeypatch.setattr(imports, "time", type("Clock", (), {"monotonic": lambda: 30}))
    url = "https://lotv.spawningtool.com/build/777888/"
    first = imports.fetch(url)[0]
    second = imports.fetch(url + "#order")[0]
    assert first == second and first is not second and calls == [url]
    monkeypatch.setattr(imports, "time", type("Clock", (), {"monotonic": lambda: 331}))
    imports.fetch(url)
    assert calls == [url, url]
    imports._recent_page.cache_clear()
