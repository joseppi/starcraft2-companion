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
from .dialogs import ImportDialog, Preferences, Review
from .loading_preview import LoadingPreview
from .maps import ALL_MAPS, DEFAULT
from .migrations import preflight
from .model import BYUN, Build, stamp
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
    if isinstance(dialog, Review):
        return (
            dialog.original is None
            or dialog.build != dialog.original
            or dialog.name.text() != dialog.original.name
            or dialog.match.currentText() != dialog.original.matchup
            or dialog.cut.text() != stamp(dialog.original.cutoff)
        )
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
    if isinstance(dialog, ImportDialog):
        return bool(dialog.url.text() or dialog.file.text() or dialog.text.toPlainText())
    return dialog is not None


class ReloadShortcut(QObject):
    """Application-local key handling includes modal editors and excludes the game."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.busy = False

    def eventFilter(self, obj, event):
        if (
            event.type() != QEvent.KeyPress
            or event.key() != Qt.Key_R
            or event.modifiers() != Qt.ControlModifier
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
                QMessageBox.Yes | QMessageBox.Cancel,
                QMessageBox.Cancel,
            )
            != QMessageBox.Yes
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
        if isinstance(dialog, Review) and dialog.key is not None:
            view = "review"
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
    if view == "review":
        window.review(resume_ms=ms)
    elif view == "maps":
        window.show_maps()
    elif view == "discover":
        window.show_discover()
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


def smoke(app, window, api, token, output):
    output.mkdir(exist_ok=True, parents=True)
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
        assert window.service.presets.lists == {ALL_MAPS: {DEFAULT: [1]}}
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
        if os.getenv("SC2_SMOKE_LIVE") == "1":

            def public_build(url):
                response = client.post("/imports/spawning-tool", json={"url": url}, timeout=30)
                (candidate,) = response.raise_for_status().json()
                return Build.model_validate(candidate)

            def signature(build):
                return [(cue.at, cue.label, cue.supply) for cue in build.visible]

            match = public_build(BYUN)
            assert match.player == reference.player and signature(match) == signature(reference)
            url = "https://lotv.spawningtool.com/build/50999/"
            pig = public_build(url)
            playable = public_build(url + "playable/")
            assert pig.creator == "PiG" and len(pig.visible) == 18
            assert signature(pig) == signature(playable) != signature(reference)
        b = (
            client.post("/imports/text", json={"text": "14 0:17 Supply Depot"})
            .raise_for_status()
            .json()[0]
        )
        key = client.post("/builds", json=b).raise_for_status().json()["id"]
        client.delete(f"/builds/{key}").raise_for_status()
        if os.getenv("SC2_TEST_REPLAY"):
            data = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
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
        if app.platformName() == "offscreen":
            # Qt offscreen owns a private clipboard; never touch the desktop clipboard.
            dialog = ImportDialog(window)
            dialog.tabs.setCurrentIndex(2)
            app.clipboard().setText(
                "19\t1:26\tReaper, Orbital Command\n21\u00a02:03 Marine, Supply Depot x2\tNote"
            )
            dialog.text.paste()
            dialog.start()
            deadline = time.monotonic() + 4
            while not hasattr(dialog, "choices") and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.01)
            assert [c.structure for c in dialog.choices[0].visible] == [
                "Orbital Command",
                "Supply Depot",
                "Supply Depot",
            ]
            dialog.deleteLater()
        window.tick()
        window.show()
        if dataset := os.getenv("SC2_SMOKE_DISCOVER"):
            from shutil import copyfile

            folder = window.service.folder / "discover"
            folder.mkdir(exist_ok=True)
            for index in Path(dataset).glob("*.json"):
                copyfile(index, folder / index.name)
            window.discover_tab.click()
            app.processEvents()
            page = window.discover
            assert page.current and page.preview.production.alive
            assert window.grab().save(str(output / "discover.png"))
            page.add.click()
            app.processEvents()
            assert window.library.isVisible() and window.service.active == 1
            added = window.service.selected
            assert added != 1 and window.service.get(added).track
            window.service.delete(added)
            window.tick()
        # A reproducible full library view for the public screenshots, regardless of desktop size.
        window.resize(1280, 1000)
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
        assert maps.isVisible() and window.service.presets.entries(ALL_MAPS, DEFAULT) == [1]
        assert maps.animation.duration() == 350
        maps.finish_transfer()
        for key, build in window.service.builds.items():
            if build.matchup in maps.lists:
                maps.transfer(key, "", build.matchup)
        assert maps.lists["TvZ"].count() and window.service.active == 1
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
        window.library_tab.click()
        assert window.activate.text() == "Using as default"
        window.preview.slider.setValue(123000)
        for widget, name in [
            (window, "library"),
            (Review(window, [window.service.get(1)], 1), "review"),
            (ImportDialog(window), "import"),
            (Preferences(window), "settings"),
        ]:
            widget.show()
            app.processEvents()
            assert widget.grab().save(str(output / (name + ".png")))
            if widget is window:
                canvas = window.preview.canvas
                target = next(rect for cue, rect, _ in canvas.sprites() if cue.at == 119)
                canvas.inspect(canvas.transform().map(target.center()))
                assert "Barracks #1 Reactor" in window.preview.info.text()
                assert window.grab().save(str(output / "rehearsal.png"))
                canvas.clear_hover()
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
            window.show_discover(find_tank=True)
            page = window.discover
            assert page.list.count() == 1 and page.current is None
            page.list.setCurrentRow(0)
            assert page.add.text() == "Add to Library" and "find" not in window.guide.done
            page.add.click()
            assert window.service.active == 1 and "find" in window.guide.done
            assert window.guide.shortcuts["default"].isEnabled()
            window.activate.click()
            assert "default" in window.guide.done and maps.isVisible()
            assert window.service.presets.entries(ALL_MAPS, DEFAULT) == [window.service.selected, 1]
            app.processEvents()
            maps.finish_transfer()
            # Play loads lazily. The portable app excludes the private bot tooling.
            window.show_play()
            assert window.play.builtin.isChecked()
            window.play.replays.click()
            assert window.play.replays.isChecked() and not window.play.start_button.isEnabled()
            assert not window.play.busy
            window.hide()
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
        listener.setSocketOptions(QLocalServer.UserAccessOption)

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
            or QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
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
        if guard.error() == QLockFile.PermissionError:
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
