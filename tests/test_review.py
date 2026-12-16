import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from companion.dialogs import Review
from companion.imports import paste
from companion.model import seed
from companion.planning.review import reorder
from companion.service import Service
from companion.window import Window


def test_review_read_only_drag_and_resize(app, service):
    w = Window(service, False)
    original = service.get(1)
    dlg = Review(w, [original], 1)
    dlg.show()
    app.processEvents()
    table = dlg.table
    canvas = dlg.preview.canvas
    widths = table.width(), table.columnWidth(3)
    before = canvas.width()
    dlg.resize(dlg.width() + 520, dlg.height())
    app.processEvents()
    assert (table.width(), table.columnWidth(3)) == widths
    assert canvas.width() == before + 520
    assert canvas.geometry().bottom() < dlg.preview.lower.y()
    assert dlg.preview.history.isVisible()
    assert not table.horizontalScrollBar().maximum()

    def drag(src, dest):
        a, b = [table.visualItemRect(table.item(i, 3)).center() for i in (src, dest)]
        QTest.mousePress(table.viewport(), Qt.LeftButton, pos=a)
        QTest.mouseMove(table.viewport(), b)
        QTest.mouseRelease(table.viewport(), Qt.LeftButton, pos=b)
        app.processEvents()

    drag(1, 0)
    drag(5, 4)
    QTest.keyClick(table, Qt.Key_Down, Qt.ControlModifier)
    assert dlg.build == original and service.get(1) == original
    dlg.reject()
    w.shutdown()


def test_reorder_import_preserves_inactive_rows_and_parent():
    build = paste(
        "0:17 Supply Depot\n0:39 Barracks\n0:44 Refinery\n1:08 Supply Depot\n"
        "1:30 Barracks Reactor\n1:50 Command Center\n5:30 Bunker"
    )[0]
    build.cues[3].enabled = False
    build.cutoff = 240
    previous = build.model_copy(deep=True)
    cues, index = reorder(build, 2, 1)
    assert build == previous and index == 1
    assert cues[-1] == build.cues[-1] and build.cues[3] in cues
    assert cues[4].label == "Barracks Reactor"
    assert cues[4].at > cues[2].at + 46
    with pytest.raises(ValueError, match="enabled"):
        reorder(build, 3, 1)


def test_paste_alignment():
    b = paste(
        "19\t1:26\tReaper,\tOrbital Command\tqueue workers\n21  2:03  Supply   Depot\n1:11  2x Barracks - then Factory, Starport\n2:18 Refinery    notes"
    )[0]
    assert [c.label for c in b.visible] == [
        "Barracks",
        "Barracks",
        "Orbital Command",
        "Supply Depot",
        "Refinery",
    ]
    assert [c.order for c in b.visible] == [2, 3, 0, 1, 4]


def test_duplicates(app, service):
    window = Window(service, False)

    def duplicate(role):
        dlg = Review(window, [seed()])
        dlg.cut.setText("2:30")

        def respond():
            msg = QApplication.activeModalWidget()
            for b in msg.buttons():
                if msg.buttonRole(b) == role:
                    b.click()
                    return
            msg.reject()

        QTimer.singleShot(0, respond)
        dlg.persist()
        dlg.close()

    duplicate(QMessageBox.RejectRole)
    assert len(service.builds) == 1 and service.get(1).cutoff == 275
    duplicate(QMessageBox.AcceptRole)
    duplicate(QMessageBox.AcceptRole)
    assert len({b.name for b in service.builds.values()}) == 3 and service.active == 1
    duplicate(QMessageBox.DestructiveRole)
    assert service.get(1).cutoff == 150 and len(service.builds) == 3
    window.shutdown()


def test_same_title_edit_stays_on_its_saved_id(app, service, monkeypatch):
    a = service.save(paste("0:40 Barracks\n1:40 Barracks Reactor")[0], activate=True)
    b = service.save(paste("0:17 Supply Depot\n0:44 Refinery")[0])
    assert (a, b) == (2, 3)
    active = service.get(a).model_dump()
    edited = service.get(b).model_dump()
    w = Window(service, False)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: pytest.fail("Unexpected replacement"))
    dlg = Review(w, [service.get(b)], b)
    dlg.cut.setText("2:01")
    assert "only this opening" in dlg.alert.text()
    dlg.persist()
    assert dlg.result() == dlg.DialogCode.Accepted
    w.shutdown()

    reopened = Service(service.folder / "library.sqlite")
    try:
        assert (reopened.active, reopened.selected) == (a, b)
        assert reopened.get(a).model_dump() == active
        assert reopened.get(b).model_dump() == edited | {"cutoff": 121}
    finally:
        reopened.engine.dispose()


def test_conflicting_rename_offers_copy_and_protects_saved_records(app, service):
    w = Window(service, False)
    key = service.save(paste("0:17 Supply Depot")[0])
    prev = service.get(key)
    name = service.get(1).name
    dlg = Review(w, [prev], key)
    dlg.name.setText(f"  {name.upper()}  ")
    assert not dlg.save.isEnabled() and not dlg.activate.isEnabled()
    assert dlg.copy.isEnabled() and "save a copy" in dlg.alert.text()
    with pytest.raises(ValueError, match="different name"):
        service.patch(key, {"name": name})
    dlg.persist(as_copy=True)
    assert service.get(key) is prev and service.active == 1
    assert service.selected not in (1, key)
    assert service.get(service.selected).name == name.upper() + " (copy)"
    w.shutdown()


def test_ambiguous_import_never_offers_arbitrary_replacement(app, service, monkeypatch):
    w = Window(service, False)
    service.save(seed())
    before = dict(service.builds)
    dlg = Review(w, [seed()])
    dlg.cut.setText("2:00")

    def copy_only(box):
        assert box.text().startswith("2 saved openings")
        assert all(box.buttonRole(btn) != QMessageBox.DestructiveRole for btn in box.buttons())
        assert box.defaultButton().text() == "Save copy"
        box.defaultButton().click()

    monkeypatch.setattr(QMessageBox, "exec", copy_only)
    dlg.persist()
    assert len(service.builds) == 3 and service.get(3).cutoff == 120
    assert all(service.get(i) is old for i, old in before.items())
    w.shutdown()


def test_changed_target_during_import_prompt_cannot_be_replaced(app, service, monkeypatch):
    w = Window(service, False)
    dlg = Review(w, [seed()])
    dlg.cut.setText("2:01")

    def replace_stale(box):
        assert "Active opening" in box.informativeText()
        service.patch(1, {"favorite": True})
        next(
            btn for btn in box.buttons() if box.buttonRole(btn) == QMessageBox.DestructiveRole
        ).click()

    monkeypatch.setattr(QMessageBox, "exec", replace_stale)
    dlg.persist()
    assert "changed" in dlg.alert.text()
    assert service.get(1).favorite and service.get(1).cutoff == 275
    w.shutdown()


def test_bad_manual_id_does_not_break_practice(service):
    service.control("start")
    with pytest.raises(KeyError):
        service.control("start", 99)
    assert service.snapshot()["id"] == 1 and service.snapshot()["manual"]


def test_no_source_mutation_on_cancel(app, service):
    w = Window(service, False)
    dlg = Review(w, [service.get(1)], 1)
    dlg.cut.setText("1:00")
    dlg.reject()
    assert service.get(1).cutoff == 275
    w.shutdown()


def test_cutoff_and_changed_review(app, service):
    w = Window(service, False)
    dlg = Review(w, [service.get(1)], 1)
    dlg.cut.setText("999:59")
    assert not dlg.save.isEnabled()
    dlg.persist()
    assert service.get(1).cutoff == 275
    dlg.cut.setText("5:00")
    service.patch(1, {"name": "Changed via API"})
    dlg.persist()
    assert "changed" in dlg.alert.text()
    assert service.get(1).name == "Changed via API"
    dlg.reject()
    w.shutdown()


def test_same_title_different_players(app, service):
    w = Window(service, False)
    b = seed()
    b.player = "Second"
    dlg = Review(w, [b])
    dlg.save.click()
    assert service.selected != 1 and service.get(1).player == "ByuN"
    assert service.get(service.selected).player == "Second"
    w.shutdown()


def test_edit_timeline_copy(app, service):
    w = Window(service, False)
    dlg = Review(w, [service.get(1)], 1)
    original = service.get(1).model_dump()
    dlg.show()

    def change():
        editor = QApplication.activeModalWidget()
        editor.time.setText("0:65")
        editor.accept()
        assert editor.error.text()
        editor.time.setText("0:50.25")
        editor.action.setCurrentText("Factory Reactor")
        editor.identifier.setText("#2")
        editor.supply.setText("19")
        editor.accept()

    dlg.table.selectRow(0)
    QTimer.singleShot(0, change)
    dlg.edit.click()
    cue = dlg.build.cues[2]
    assert (cue.at, cue.label, cue.supply) == (50.25, "Factory #2 Reactor", 19)
    assert dlg.preview.canvas.t == 50.25
    dlg.remove.click()
    assert len(dlg.build.cues) == 20

    def add():
        editor = QApplication.activeModalWidget()
        editor.action.setCurrentText("Combat Shield")
        editor.time.setText("3:30")
        editor.accept()

    QTimer.singleShot(0, add)
    dlg.add.click()
    assert dlg.preview.canvas.t == 210
    dlg.copy.click()
    assert service.get(1).model_dump() == original and service.active == 1
    assert service.selected != 1
    copy = service.get(service.selected)
    assert copy.name.endswith("(copy)")
    assert any(c.at == 210 and c.label == "Combat Shield" for c in copy.visible)
    w.shutdown()


def test_save_edit_preserves_frames_and_removal(app, service, tmp_path):
    from companion.dialogs import CueEditor
    from companion.service import Service

    w = Window(service, False)
    dlg = Review(w, [service.get(1)], 1)
    cue = dlg.build.cues[3].model_copy(update={"at": 1949 / 22.4})
    editor = CueEditor(dlg, cue, 0)
    editor.supply.setText("20")
    editor.accept()
    assert editor.cue.at == cue.at
    dlg.table.selectRow(12)
    dlg.remove.click()
    dlg.save.click()
    reopened = Service(tmp_path / "library.sqlite")
    assert all(c.structure != "Stimpack" for c in reopened.get(1).cues)
    reopened.engine.dispose()
    w.shutdown()
