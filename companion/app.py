import hashlib
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

import httpx
from PySide6.QtCore import (
    QEvent,
    QLockFile,
    QObject,
    QProcess,
    QProcessEnvironment,
    QStandardPaths,
    Qt,
    QTimer,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QKeySequenceEdit, QMessageBox

from .api import Server, install_token
from .dialogs import Preferences
from .loading_preview import LoadingPreview
from .maps import DEFAULT
from .migrations import preflight
from .model import Build
from .replay_store import CATALOG_MIGRATIONS, ReplayStore
from .service import LIBRARY_MIGRATIONS, Service
from .session import Poller
from .timeline import enlarged_icon
from .window import Window


def reload_command(executable, frozen):
    """Prefer current project sources when running from the local dist folder."""
    root = executable.parent.parent.parent if frozen else Path(__file__).resolve().parents[1]
    script = root / "launch.pyw"
    python = root / ".venv" / "Scripts" / "pythonw.exe" if frozen else executable
    if frozen and not (
        executable.parent.parent.name == "dist"
        and (root / "pyproject.toml").is_file()
        and script.is_file()
        and python.is_file()
    ):
        return executable, []
    # Report incomplete edits before closing the usable instance.
    for path in (script, *(root / "companion").rglob("*.py")):
        compile(path.read_bytes(), str(path), "exec")
    return python, [str(script)]


def unsaved(dialog):
    if isinstance(dialog, LoadingPreview):
        return False
    if isinstance(dialog, Preferences):
        try:
            return (
                dialog.read_settings() != dialog.host.service.settings
                or dialog.placement_changed()
                or dialog.text_size.currentData() != dialog.original_text_size
                or dialog.auto_updates.isChecked() != dialog.host.updates.automatic
                or dialog.icon_page.automatic.isChecked() != dialog.host.game_icons.automatic
                or dialog.icon_page.upscale.isChecked() != dialog.host.game_icons.upscale
                or dialog.menu_test.isChecked() != dialog.was_enabled
                or dialog.add_starters.isChecked()
                or dialog.show_guide.isChecked() != dialog.host.guide.enabled
                or dialog.reset_guide.isChecked()
            )
        except ValueError:
            return True
    return dialog is not None


class ReloadShortcut(QObject):
    """Application-local key handling includes modal editors and excludes the game."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.busy = False

    def eventFilter(self, obj, event):
        if (
            event.type() != QEvent.Type.KeyPress
            or event.key() != Qt.Key.Key_R
            or event.modifiers() != Qt.KeyboardModifier.ControlModifier
            or isinstance(QApplication.focusWidget(), QKeySequenceEdit)
        ):
            return False
        if not self.busy and not event.isAutoRepeat():
            self.busy = True
            try:
                self.request()
            finally:
                self.busy = False
        return True

    def request(self):
        dialog = QApplication.activeModalWidget()
        state = self.window.service.snapshot()
        warnings = []
        if unsaved(dialog):
            warnings.append("Unsaved edits will be discarded.")
        if self.window.service.playing_offline:
            warnings.append("Reloading will close your local SC2 match.")
        elif state["manual"] or state["status"] in ("In game", "Game paused"):
            warnings.append("Reloading interrupts the current practice session.")
        parent = dialog or self.window
        if (
            warnings
            and QMessageBox.question(
                parent,
                "Reload Companion?",
                " ".join(warnings) + "\n\nReload now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        frozen = getattr(sys, "frozen", False)
        try:
            program, args = reload_command(Path(sys.executable), frozen)
        except (OSError, SyntaxError, ValueError) as exc:
            QMessageBox.warning(parent, "Cannot reload Companion", str(exc))
            return
        view = "library"
        if self.window.maps_tab.isChecked():
            view = "maps"
        elif self.window.discover_tab.isChecked():
            view = "discover"
        elif self.window.play_tab.isChecked():
            view = "play"
        for page in self.window.collections.values():
            if page.isVisible():
                if page.history:
                    view = "practice-history"
                    break
                view = ("saved-" if page.saved else "discover-") + (
                    "replays" if page.replays else "openings"
                )
                break
        ms = getattr(dialog, "preview", self.window.preview).slider.value()
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        if frozen and args:
            for key in ("QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
                env.remove(key)
        app = QApplication.instance()
        process = QProcess(app)
        process.setProcessEnvironment(env)
        process.setProgram(str(program))
        process.setArguments([*args, "--resume", view, str(ms)])
        process.setWorkingDirectory(str(Path(args[0]).parent if args else program.parent))
        app.restart_process = process
        app.exit(0)


def resume(window, view, ms):
    if view == "maps":
        window.show_maps()
    elif view == "discover":
        window.show_discover()
    elif view == "practice-history":
        window.show_tickets(True, history=True)
    elif view in {"discover-replays", "discover-openings", "saved-replays", "saved-openings"}:
        window.show_tickets(view.startswith("saved-"), replays=view.endswith("-replays"))
    elif view == "play":
        window.show_play()
    else:
        window.preview.slider.setValue(ms)


def instance_name(folder):
    digest = hashlib.sha256(str(folder.resolve()).casefold().encode()).hexdigest()[:24]
    return "SC2Companion.V1." + digest


def activate_existing(folder, timeout=3):
    # The first process locks its library before Qt and the API finish starting.
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        peer = QLocalSocket()
        peer.connectToServer(instance_name(folder))
        if peer.waitForConnected(250):
            peer.disconnectFromServer()
            return True
        time.sleep(0.075)
    return False


def icon_folder():
    base = (
        Path(sys.executable).parent
        if getattr(sys, "frozen", False)
        else Path(__file__).resolve().parents[1]
    )
    path = base / "icons.local"
    if (
        not path.is_file()
        and base.parent.name == "dist"
        and (base.parent.parent / "launch.pyw").exists()
    ):
        path = base.parent.parent / "icons.local"
    try:
        return path.read_text(encoding="utf-8-sig").strip() if path.is_file() else ""
    except (OSError, UnicodeError):
        return ""


def smoke_overlay_timing(window, reference, output):
    """Exercise the packaged strip in both modes without launching StarCraft."""
    from .play.hud import PracticeHud
    from .play.telemetry import Sample

    strip = window.overlay
    strip.seek(12)
    depot = strip.next_cue()
    assert depot.structure == "Supply Depot"
    assert strip.highlights.state(depot, strip.t, depot) == "ready"
    strip.seek(18)
    assert strip.next_cue().structure == "Barracks"
    assert strip.highlights.delay(depot, None) is None

    hud = PracticeHud(window, reference)
    hud.begin(None)
    try:
        sample = Sample(400, 110, 0, 14, 15, 14, ())
        hud.update(sample, 0)
        strip.resize(816, 300)
        strip.seek(sample.seconds)
        depot = strip.next_cue()
        assert depot.structure == "Supply Depot"
        assert strip.highlights.delay(depot, depot) == "+0.8s"
        assert strip.grab().save(str(output / "overlay-practice.png"))
    finally:
        hud.reset()


def wait_for_tickets(app, page):
    """Wait for offscreen results, including the debounced first selection, before capture."""
    deadline = time.monotonic() + 10
    while not page.ready or page.jobs.tasks or page.debounce.isActive():
        app.processEvents()
        if time.monotonic() >= deadline:
            raise TimeoutError("Replay tickets did not finish loading.")
        time.sleep(0.01)
    app.processEvents()


def smoke_openings(app, page, match):
    """Game 5 shows ByuN by default and adds Dark when defenses are included."""
    attack, defense = (recording.card for recording in match.pair)
    assert not attack.defending and defense.defending
    side, preview = page.side, page.details.preview
    side.openings.click()
    wait_for_tickets(app, page)
    assert side.defenses.isVisible() and not side.defenses.isChecked()
    assert side.list.count() == 1 and page.selected.key == attack.id
    assert preview.isVisible() and preview.timeline.id == attack.id

    side.defenses.click()
    wait_for_tickets(app, page)
    assert side.defenses.isChecked() and side.list.count() == 2
    shown = set()
    for row in range(side.list.count()):
        side.list.setCurrentRow(row)
        wait_for_tickets(app, page)
        assert preview.isVisible() and preview.track.value() == preview.goal.frame
        assert preview.recording.card.id == preview.timeline.id == page.selected.key
        shown.add(page.selected.key)
    assert shown == {attack.id, defense.id}


def smoke_practice(app, window, output, folder):
    """Render a local Watch Bots recording in the disposable smoke profile."""
    import json

    from . import map_depot
    from .browsing.installed_icons import installation, read_icons
    from .opponents.tickets import bounded
    from .play.spectate import keep_match
    from .play.watch import _replay_map

    service = window.service
    samples = json.loads(bounded(folder / "samples.json", 32 * 1024 * 1024))
    origin = keep_match(
        service.practice_history, folder / "practice_match.SC2Replay", positions=samples
    )
    terrain = folder / "practice_match.SC2Map"
    if terrain.is_file():
        data = bounded(terrain, map_depot.MAX_MAP)
        _replay_map(service.folder / "practice/bot-matches", data)
        map_depot.remember_map(service.folder, origin, hashlib.sha256(data).hexdigest())
    icons = folder / "icons"
    if icons.is_dir():
        window.use_game_icons(str(icons))
        window.browsing.images_ready.emit(read_icons(installation(), lambda: False))
    window.guide.enable(False)
    window.resize(2080, 1040)
    window.show()
    page = window.show_tickets(True, history=True, key=origin)
    wait_for_tickets(app, page)
    page.details.map_button.click()
    wait_for_tickets(app, page)
    replay = page.details.replay_map
    camera = replay.camera
    assert replay.isVisible() and replay.match.origin == origin and camera.field.recorded
    assert not terrain.is_file() or camera.tile is not None
    frame = int(os.getenv("SC2_SMOKE_FRAME", "0"))
    if not 0 <= frame <= replay.axis.maximum():
        raise ValueError("SC2_SMOKE_FRAME is outside the replay.")
    replay.scrub(frame)
    assert camera.frame == frame
    app.processEvents()
    assert replay.stage.grab().save(str(output / "practice.png"))
    marks = [*camera.scene.structures, *(m for m in camera.mobile if m.sampled)]
    rows = [[m.owner, m.tag, m.name, m.x, m.y, m.estimated] for m in marks]
    (output / "practice.json").write_text(json.dumps(rows), encoding="utf-8")
    window.hide()


def smoke(app, window, api, token, output):
    output.mkdir(exist_ok=True, parents=True)
    window.scan_replays = False  # Never read a developer's replay collection during smoke.
    # Rendering the desktop can outlast the API's one-second keep-alive on Windows.
    with httpx.Client(
        base_url=f"http://127.0.0.1:{api.port}",
        trust_env=False,
        limits=httpx.Limits(max_keepalive_connections=0),
    ) as client:
        assert client.get("/session").status_code == 401
        client.headers.update({"Authorization": "Bearer " + token})
        builds = client.get("/builds").raise_for_status().json()
        assert len(builds) == 1 and len(builds[0]["cues"]) == 21
        assert window.service.selected == window.service.active == 1
        assert window.service.presets.lists == {DEFAULT: {"TvZ": [1]}}
        if not os.getenv("SC2_SMOKE_DISCOVER"):
            assert ReplayStore(window.service.folder / "discover").page().total == 1169
        assert not window.updates.busy
        assert not window.game_icons.busy
        # Exercise the frozen Pillow runtime without downloading any game artwork.
        sample = enlarged_icon(2, 1, bytes.fromhex("ff0000ff 00000000"))
        assert sample.width() == 8 and sample.height() == 4 and sample.hasAlphaChannel()
        reference = window.service.get(1)
        if os.getenv("SC2_SMOKE_ICONS") == "1":
            assert not window.pack.warning(reference), "Missing reference icons"
        for retired in ("/imports/text", "/imports/spawning-tool"):
            assert client.post(retired, json={}).status_code == 410
        # The existing starter remains editable, but its sheet is not a new import.
        assert client.post("/builds", json=reference.model_dump(mode="json")).status_code == 422
        match = None
        if os.getenv("SC2_TEST_REPLAY"):
            from .browsing.match_data import import_file

            source = Path(os.environ["SC2_TEST_REPLAY"])
            data = source.read_bytes()
            r = client.post(
                "/imports/replay",
                content=data,
                headers={"Content-Type": "application/octet-stream"},
                timeout=30,
            )
            (candidate,) = r.raise_for_status().json()
            replay = Build.model_validate(candidate)
            assert replay.player == reference.player and replay.cutoff == 275
            assert [c.label for c in replay.visible] == [c.label for c in reference.visible]
            assert replay.visible[3].at == 1949 / 22.4
            key = client.post("/builds", json=candidate).raise_for_status().json()["id"]
            assert window.service.selected == window.service.active == 1
            client.delete(f"/builds/{key}").raise_for_status()
            match = import_file(window.browsing.store, source)
            assert match.origin == replay.origin and len(match.pair) == 2
        window.tick()
        window.show()
        if dataset := os.getenv("SC2_SMOKE_DISCOVER"):
            from shutil import copyfile

            folder = window.service.folder / "discover"
            folder.mkdir(exist_ok=True)
            for index in Path(dataset).glob("*.json"):
                copyfile(index, folder / index.name)
            window.show_discover()
            app.processEvents()
            page = window.discover
            assert page.current and page.preview.production.alive
            assert window.grab().save(str(output / "discover.png"))
            # Legacy single-side JSON can still be inspected. It cannot certify a match.
            assert len(window.service.builds) == 1 and not window.service.replays.cards()
            window.show_library()
        # A reproducible full library view for the public screenshots, regardless of desktop size.
        window.resize(1280, 1000)
        window.hide_tickets()
        window.library.show()
        window.empty.hide()
        window.detail.show()
        window.preview.load(reference, window.pack, window.service.settings)
        app.processEvents()
        assert window.guide.panel.isVisible() and window.guide.enabled
        window.goal.click()
        assert window.preview.production.alive["Marine"] == 16
        assert window.preview.production.alive["Medivac"] == 2
        assert window.preview.history.counts == [18, 4, 13, 4, 0, 2]
        assert window.grab().save(str(output / "benchmark.png"))
        window.preview.recall.click()
        app.processEvents()
        drill = window.preview.drill
        assert drill.isVisible() and not window.preview.splitter.isVisible()
        assert drill.progress.maximum() == 15 and len(window.preview.cues) == 21
        assert window.grab().save(str(output / "recall.png"))
        drill.choices.buttons["Barracks"].click()
        for cue in reference.visible:
            if cue.structure in ("Tech Lab", "Reactor", "Orbital Command"):
                assert cue.label not in drill.choices.buttons
            else:
                drill.choices.buttons[cue.label].click()
        assert drill.session.finished and set(drill.session.misses) == {0}
        assert "drill" in window.guide.done
        drill.exit.click()
        app.processEvents()
        assert window.preview.slider.value() == 273527
        window.activate.click()
        app.processEvents()
        maps = window.maps
        assert maps.isVisible() and window.service.presets.entries(DEFAULT, "TvZ") == [1]
        for key, build in window.service.builds.items():
            if build.matchup in maps.groups[1:]:
                maps.assign(DEFAULT, build.matchup, key)
        assert window.service.presets.entries(DEFAULT, "TvZ") and window.service.active == 1
        assert window.grab().save(str(output / "maps.png"))
        window.play_tab.click()
        app.processEvents()
        assert window.play.isVisible() and not window.play.busy
        assert window.play.build.visible == reference.visible
        window.maps_tab.click()
        preview_settings = Preferences(window)
        preview_settings.show()
        preview_settings.sections.setCurrentRow(2)
        preview_settings.test_loading.click()
        app.processEvents()
        picker = window.match_overlay.preview
        assert picker.isVisible() and picker.list.count() == 1
        assert "picker" in window.guide.done
        assert window.match_overlay.scene.sample.name == reference.name
        scene = window.match_overlay.scene
        assert (
            scene.isVisible() and scene.isFullScreen() and scene.rect().contains(picker.geometry())
        )
        assert picker.gizmo.outline.isVisible() and scene.picture.geometry() == scene.rect()
        assert scene.grab().save(str(output / "loading-preview.png"))
        assert picker.grab().save(str(output / "picker.png"))
        picker.dismiss.click()
        preview_settings.reject()
        window.preview.slider.setValue(123000)
        canvas = window.preview.canvas
        target = next(rect for cue, rect, _ in canvas.sprites() if cue.at == 119)
        canvas.inspect(canvas.transform().map(target.center()))
        assert "Barracks #1 Reactor" in window.preview.info.text()
        assert window.grab().save(str(output / "rehearsal.png"))
        canvas.clear_hover()
        window.show_library()
        app.processEvents()
        for widget, name in [
            (window, "library"),
            (Preferences(window), "settings"),
        ]:
            widget.show()
            app.processEvents()
            assert widget.grab().save(str(output / (name + ".png")))
            if isinstance(widget, Preferences):
                before = window.service.snapshot()
                widget.test.click()
                app.processEvents()
                assert window.overlay.isVisible() and 123 <= window.overlay.t < 143
                widget.fields["scale"].setValue(1.25)
                assert window.trial.draft.scale == 1.25 and window.service.settings.scale == 1
                editor = widget.backdrop
                assert editor.strip.outline.isVisible()
                assert editor.strip.geometry().translated(editor.pos()) == window.overlay.geometry()
                assert widget.grab().save(str(output / "test-overlay.png"))
                widget.sections.setCurrentRow(1)
                widget.test_macro.click()
                app.processEvents()
                assert window.macro.isVisible() and not window.overlay.isVisible()
                assert widget.backdrop.strip.outline.isVisible()
                assert (
                    widget.backdrop.strip.geometry().translated(widget.backdrop.pos())
                    == window.macro.geometry()
                )
                assert window.macro.grab().save(str(output / "macro-cycle.png"))
                widget.reject()
                assert not window.overlay.isVisible() and window.trial is None
                assert window.service.snapshot() == before
            widget.hide()
        window.control("start")
        app.processEvents()
        assert window.overlay.isVisible()
        window.control("companion")
        app.processEvents()
        assert window.overlay.isVisible() and not window.macro.isVisible()
        for size, t, name in [
            ((408, 150), 123, "overlay"),
            ((816, 300), 259, "overlay-4k"),
            ((816, 300), 110, "overlay-example"),
        ]:
            window.overlay.resize(*size)
            window.overlay.seek(t)
            assert window.overlay.grab().save(str(output / (name + ".png")))
        window.control("toggle")
        assert client.get("/session").json()["status"] == "Paused"
        smoke_overlay_timing(window, reference, output)
        if not dataset:
            window.control("auto")
            window.show()
            app.processEvents()
            discover = window.show_tickets(False, replays=True, preview=match)
            wait_for_tickets(app, discover)
            assert discover.isVisible() and window.import_button.isVisible()
            if match:
                assert discover.details.item.key == match.origin
                assert discover.details.comparison.isVisible()
            else:
                assert not discover.side.list.count() and discover.retry.isVisible()
            assert window.grab().save(str(output / "import.png"))
            if match:
                smoke_openings(app, discover, match)
            saved = window.show_tickets(True, replays=True)
            wait_for_tickets(app, saved)
            assert saved.isVisible() and not window.service.replays.cards()
            assert window.service.selected == window.service.active == 1
            assert window.service.presets.entries(DEFAULT, "TvZ") == [1]
            # Play loads lazily. The portable app excludes the private bot tooling.
            window.show_play()
            assert window.play.builtin.isChecked()
            window.play.replays.click()
            assert window.play.replays.isChecked() and not window.play.start_button.isEnabled()
            assert not window.play.busy
            window.hide()
    if practice := os.getenv("SC2_SMOKE_PRACTICE"):
        smoke_practice(app, window, output, Path(practice))
    (output / "result.txt").write_text("PASS")


def open_profile(folder, *, preload=True):
    """Check both schemas before changing either database."""
    folder.mkdir(exist_ok=True, parents=True)
    library = folder / "library.sqlite"
    discover = folder / "discover"
    preflight(library, len(LIBRARY_MIGRATIONS))
    preflight(discover / "catalog.sqlite", len(CATALOG_MIGRATIONS))

    def prepare_discover():
        ReplayStore(discover).install_bundled()

    return Service(library, icon_folder(), on_create=prepare_discover if preload else None)


def run(app, folder, output=None):
    # A legacy catalog supplied for the smoke test must be exercised on its own.
    service = open_profile(folder, preload=not (output and os.getenv("SC2_SMOKE_DISCOVER")))
    window = Window(service, native=output is None)
    poller = Poller(service)
    api = None
    port_path = folder / "api.port"
    try:
        try:
            token = install_token(folder)
            api = Server(service, token)
            port_path.write_text(str(api.port))
        except Exception:
            if output:
                raise
            window.api_issue = "Local API unavailable. Desktop practice is still available."
            window.refresh()
        if output:
            smoke(app, window, api, token, output)
            return 0
        listener = QLocalServer()
        listener.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

        def restore():
            socket = listener.nextPendingConnection()
            if socket:
                socket.close()
                socket.deleteLater()
            window.restore()

        listener.newConnection.connect(restore)
        if not listener.listen(instance_name(folder)):
            raise RuntimeError("Cannot register the application instance.")
        poller.start()
        shortcut = ReloadShortcut(window)
        app.installEventFilter(shortcut)
        window.show()
        QTimer.singleShot(0, window.updates.check)
        QTimer.singleShot(0, window.game_icons.check)
        if len(sys.argv) == 4 and sys.argv[1] == "--resume":
            ms = int(sys.argv[3])
            QTimer.singleShot(0, lambda: resume(window, sys.argv[2], ms))
        result = app.exec()
        app.removeEventFilter(shortcut)
        listener.close()
        return result
    finally:
        window.shutdown()
        if output:
            # A failed smoke check can leave the offscreen window visible.
            window.close()
            window.deleteLater()
        poller.stop_event.set()
        if poller.is_alive():
            poller.join(2)
        if api:
            api.close()
        port_path.unlink(missing_ok=True)
        service.engine.dispose()


def main():
    output = None
    if len(sys.argv) == 3 and sys.argv[1] == "--smoke":
        output = Path(sys.argv[2]).resolve()
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("SC2 Companion")
    app.restart_process = None
    app.setStyle("Fusion")
    try:
        if output:
            with tempfile.TemporaryDirectory() as temp:
                return run(app, Path(temp), output)
        folder = Path(
            os.environ.get("SC2_COMPANION_HOME")
            or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)
        )
        if not folder.is_absolute():
            raise ValueError("Choose an absolute SC2_COMPANION_HOME folder.")
        folder.mkdir(exist_ok=True, parents=True)
        guard = QLockFile(str(folder / "instance.lock"))
        guard.setStaleLockTime(0)
        if guard.tryLock(0):
            try:
                result = run(app, folder)
            finally:
                guard.unlock()
            if app.restart_process and not app.restart_process.startDetached():
                raise RuntimeError(
                    f"Could not reload Companion. {app.restart_process.errorString()}"
                )
            return result
        if guard.error() == QLockFile.LockError.PermissionError:
            raise PermissionError(
                "The data folder is read-only. Choose a writable SC2_COMPANION_HOME folder."
            )
        if activate_existing(folder):
            return 0
        raise RuntimeError(
            "The library is busy. Check the system tray for SC2 Companion or wait a few seconds and reopen it."
        )
    except Exception as exc:  # noqa: BLE001 - windowed entry point has no stderr
        if output:
            output.mkdir(exist_ok=True, parents=True)
            (output / "result.txt").write_text(traceback.format_exc(), encoding="utf8")
        else:
            QMessageBox.critical(None, "SC2 Companion", f"Startup failed. {exc}")
        return 1
