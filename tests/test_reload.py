import pytest
from PySide6.QtCore import QLockFile, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from companion.app import ReloadShortcut, reload_command, resume, unsaved
from companion.dialogs import Review
from companion.window import Window


def test_restart_unlocks_before_launch(monkeypatch, tmp_path):
    from unittest.mock import Mock

    import companion.app as entry

    application = Mock()
    process = Mock()
    guard = QLockFile(str(tmp_path / "instance.lock"))
    process.startDetached.side_effect = lambda: guard.tryLock(0)

    def run(app, folder):
        assert not guard.tryLock(0)
        app.restart_process = process
        return 0

    monkeypatch.setenv("SC2_COMPANION_HOME", str(tmp_path))
    monkeypatch.setattr(entry, "QApplication", lambda _: application)
    monkeypatch.setattr(entry, "run", run)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: pytest.fail(args[-1]))
    try:
        assert entry.main() == 0
        process.startDetached.assert_called_once()
        assert guard.isLocked()
    finally:
        guard.unlock()


def test_reload_target(tmp_path):
    exe = tmp_path / "dist/SC2Companion/SC2Companion.exe"
    assert reload_command(exe, True) == (exe, [])
    python = tmp_path / ".venv/Scripts/pythonw.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    (tmp_path / "pyproject.toml").touch()
    script = tmp_path / "launch.pyw"
    script.touch()
    assert reload_command(exe, True) == (python, [str(script)])
    script.write_text("invalid(")
    with pytest.raises(SyntaxError):
        reload_command(exe, True)


@pytest.mark.parametrize(
    "view",
    [
        "library",
        "review",
        "maps",
        "discover",
        "play",
        "discover-replays",
        "discover-openings",
        "saved-replays",
        "saved-openings",
        "practice-history",
    ],
)
def test_reload_during_preview(app, service, view, monkeypatch):
    window = Window(service, False)
    window.scan_replays = False
    window.show()
    shortcut = ReloadShortcut(window)
    app.installEventFilter(shortcut)
    monkeypatch.setattr(app, "restart_process", None, raising=False)
    exits = []
    monkeypatch.setattr(app, "exit", exits.append)

    def trigger():
        target = app.activeModalWidget() or window
        focus = target.search if target is window else target.preview.slider
        QTest.keyClick(focus, Qt.Key_R, Qt.ControlModifier | Qt.ShiftModifier)
        QTest.keyClick(focus, Qt.Key_R, Qt.ControlModifier)
        if target is not window:
            target.reject()

    try:
        if view != "review":
            window.preview.slider.setValue(27600)
            resume(window, view, 27600)
            trigger()
        else:
            QTimer.singleShot(0, trigger)
            resume(window, view, 27600)
        assert exits == [0]
        assert app.restart_process.arguments()[-3:] == ["--resume", view, "27600"]
    finally:
        app.removeEventFilter(shortcut)
        window.shutdown()
        window.close()


def test_cancel_reload_keeps_edits(app, service, monkeypatch):
    window = Window(service, False)
    shortcut = ReloadShortcut(window)
    app.installEventFilter(shortcut)
    monkeypatch.setattr(app, "restart_process", None, raising=False)
    prompts = []

    def cancel(*args):
        prompts.append(args[2])
        return QMessageBox.Cancel

    monkeypatch.setattr(QMessageBox, "question", cancel)
    try:
        for key in (1, None):
            dialog = Review(window, [service.get(1)], key)
            assert unsaved(dialog) == (key is None)
            field = dialog.name
            field.setText("Unsaved")
            dialog.setModal(True)
            dialog.show()
            app.processEvents()
            QTest.keyClick(field, Qt.Key_R, Qt.ControlModifier)
            assert field.text() == "Unsaved" and dialog.isVisible()
            dialog.reject()
        assert len(prompts) == 2 and app.restart_process is None
    finally:
        app.removeEventFilter(shortcut)
        window.shutdown()
