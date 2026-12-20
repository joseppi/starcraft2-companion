from threading import Event, get_ident
from time import monotonic, sleep

import httpx
import pytest
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QPushButton

from companion import updates
from companion.app import unsaved
from companion.dialogs import Preferences
from companion.updates import DAY, ENDPOINT, Release, Updates, latest
from companion.version import REPOSITORY, VERSION, ZIP_NAME, version_tuple
from companion.window import Window


def payload(**changes):
    return {
        "draft": False,
        "prerelease": False,
        "tag_name": "v1.10.0",
        "body": "Improved preview.",
        "html_url": "https://example.invalid/ignore",
        "assets": [{"name": n, "state": "uploaded"} for n in (ZIP_NAME, ZIP_NAME + ".sha256")],
    } | changes


def wait_for_check(app, updater):
    end = monotonic() + 3
    while updater.busy and monotonic() < end:
        app.processEvents()
        sleep(0.005)
    assert not updater.busy


def test_only_public_metadata_is_requested_and_download_is_a_fixed_url(monkeypatch, app, tmp_path):
    def respond(request):
        assert request.method == "GET"
        assert str(request.url) == ENDPOINT
        assert request.content == b""
        assert "authorization" not in request.headers
        assert "cookie" not in request.headers
        assert request.headers["user-agent"] == f"SC2Companion/{VERSION}"
        return httpx.Response(200, json=payload())

    release = latest(transport=httpx.MockTransport(respond))
    assert release == Release("1.10.0", "Improved preview.")
    opened = []
    monkeypatch.setattr(updates.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)
    updater = Updates(None, tmp_path)
    updater.receive(release, "")
    assert not opened
    updater.open_release()
    assert [url.toString() for url in opened] == [
        f"https://github.com/{REPOSITORY}/releases/tag/v1.10.0"
    ]
    with pytest.raises(ValueError):
        _ = Release("1.2.3/../../other", "").page


def test_release_notes_are_bounded_plain_text_and_require_an_explicit_action(
    app, tmp_path, monkeypatch
):
    content = "<a href='https://example.invalid'>Link</a>\n" * 1000
    response = httpx.Response(200, json=payload(body=content))
    available = latest(transport=httpx.MockTransport(lambda _: response))
    assert available.notes == content[:4000]
    updater = Updates(None, tmp_path)
    updater.receive(available, "")
    opened = []
    monkeypatch.setattr(updates.QDesktopServices, "openUrl", lambda url: opened.append(url) or True)

    def show(dialog):
        body = dialog.findChild(QPlainTextEdit)
        assert body.isReadOnly() and body.toPlainText() == content[:4000]
        assert dialog.height() <= 400
        return result

    monkeypatch.setattr(QDialog, "exec", show)
    result = QDialog.DialogCode.Rejected
    updater.show_notes(None)
    assert not opened
    result = QDialog.DialogCode.Accepted
    updater.show_notes(None)
    assert [url.toString() for url in opened] == [available.page]


@pytest.mark.parametrize("changes", [{"draft": True}, {"prerelease": True}])
def test_unpublished_versions_are_ignored(changes):
    def respond(request):
        return httpx.Response(200, json=payload(**changes))

    assert latest(transport=httpx.MockTransport(respond)) is None


@pytest.mark.parametrize(
    "data",
    [
        [],
        payload(tag_name="v1.2.3-rc.2"),
        payload(tag_name="v1.2.3/path"),
        payload(tag_name="9.9.9"),
        payload(body={"html": ""}),
        payload(assets=[]),
        payload(assets=[None]),
        payload(assets=[{"name": ZIP_NAME, "state": "uploaded"}]),
        payload(assets=[{"name": n, "state": "new"} for n in (ZIP_NAME, ZIP_NAME + ".sha256")]),
    ],
)
def test_incomplete_or_invalid_releases_cannot_offer_a_download(data):
    with pytest.raises((ValueError, TypeError)):
        latest(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=data)))


def test_checks_are_off_thread_throttled_and_optional(app, tmp_path, monkeypatch):
    calls = []
    gate = Event()
    clock = [DAY * 100]
    fresh = Release("1.10.0", "Faster browsing")

    def get():
        calls.append(get_ident())
        gate.wait(2)
        return fresh

    monkeypatch.setattr(updates, "latest", get)
    monkeypatch.setattr(updates, "time", lambda: clock[0])
    monkeypatch.setattr(updates, "VERSION", "1.9.0")
    update = Updates(None, tmp_path)
    assert update.automatic
    update.check()
    assert update.busy
    update.check(manual=True)  # Already running.
    assert not update.available
    gate.set()
    wait_for_check(app, update)
    assert len(calls) == 1 and calls[0] != get_ident()
    assert update.available == fresh

    clock[0] += DAY - 1
    reopened = Updates(None, tmp_path)
    reopened.check()
    assert not reopened.busy and reopened.available == fresh and len(calls) == 1
    clock[0] += 1
    reopened.check()
    wait_for_check(app, reopened)
    assert len(calls) == 2

    reopened.set_automatic(False)
    clock[0] += DAY
    disabled = Updates(None, tmp_path)
    assert not disabled.automatic
    disabled.check()
    assert not disabled.busy and not disabled.available
    disabled.check(manual=True)
    wait_for_check(app, disabled)
    assert len(calls) == 3 and disabled.available == fresh

    disabled.set_automatic(True)
    monkeypatch.setattr(updates, "VERSION", "1.10.0")
    upgraded = Updates(None, tmp_path)
    upgraded.check()
    assert not upgraded.available and not upgraded.busy
    upgraded.receive(Release("1.9.0", ""), "")
    assert not upgraded.available
    assert version_tuple("1.10.0") > version_tuple("1.9.0")


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.ReadTimeout("offline"), "Offline"),
        (httpx.Response(404), "No newer"),
        (httpx.Response(403), "limited"),
        (httpx.Response(429), "limited"),
        (httpx.Response(500), "unavailable"),
        (httpx.Response(200, content=b"{"), "verify"),
        (httpx.Response(200, content=b"x" * 1_000_001), "verify"),
    ],
)
def test_failed_checks_are_also_throttled(app, tmp_path, monkeypatch, response, message):
    def respond(request):
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(updates, "latest", lambda: latest(transport=httpx.MockTransport(respond)))
    updater = Updates(None, tmp_path)
    updater.check()
    wait_for_check(app, updater)
    assert not updater.available and message in updater.message
    updater.check()
    assert not updater.busy


def test_banner_waits_for_practice_and_respects_later(app, service):
    window = Window(service, False)
    try:
        window.show()
        window.resize(900, 680)
        window.control("start")
        window.updates.receive(Release("9.0.0", "News"), "")
        app.processEvents()
        assert not window.update_bar.isVisible()
        window.control("toggle")
        assert not window.update_bar.isVisible()
        window.control("auto")
        app.processEvents()
        assert window.update_bar.isVisible()
        controls = {b.text(): b for b in window.update_bar.findChildren(QPushButton)}
        assert set(controls) == {"What's new", "Download update", "Later"}
        assert all(window.update_bar.rect().contains(b.geometry()) for b in controls.values())
        for status in ("In game", "Game paused"):
            service.clock.status = status
            window.tick()
            assert not window.update_bar.isVisible()
        service.clock.status = "Waiting for SC2"
        window.tick()
        assert window.update_bar.isVisible()
        controls["Later"].click()
        window.tick()
        assert not window.update_bar.isVisible()

        dialog = Preferences(window)
        dialog.tabs.setCurrentIndex(3)
        dialog.show()
        app.processEvents()
        assert dialog.download_update.isVisible()
        assert not unsaved(dialog)
        dialog.auto_updates.setChecked(False)
        assert unsaved(dialog)
        dialog.apply()
        assert not Updates(None, service.folder).automatic
        assert window.updates.available and window.update_bar.isHidden()
        assert window.service.active == 1
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()
