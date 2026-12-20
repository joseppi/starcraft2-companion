"""Practice selections, import and human-seat isolation with synthetic data."""

from contextlib import contextmanager
from dataclasses import replace
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QTime
from PySide6.QtGui import QDrag, QDragEnterEvent, QDropEvent

from companion.opponents.sources import Replay, Source
from companion.opponents.tickets import Ticket, Trial
from companion.opponents.transfer import Edition
from companion.play import choices, importer, map_mode, queenbot, replay_match, runner, screen
from companion.play.client import common, sc
from companion.play.telemetry import Event, Sample, Tracker, unit_names
from companion.play.timing import selected_targets
from companion.window import Window


def test_private_ports_recover_from_a_udp_range_reserved_by_windows(monkeypatch):
    allocated = set()
    attempts = []
    ephemeral = iter(range(50001, 50100))

    class Endpoint:
        def __init__(self, type=None):
            self.datagram = type == queenbot.socket.SOCK_DGRAM
            self.port = None

        def bind(self, addr):
            host, port = addr
            assert host == "127.0.0.1"
            attempts.append((self.datagram, port))
            if self.datagram and port:
                raise OSError("Unavailable for UDP")
            self.port = port or next(ephemeral)
            assert (self.datagram, self.port) not in allocated
            allocated.add((self.datagram, self.port))

        def getsockname(self):
            return "127.0.0.1", self.port

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            allocated.discard((self.datagram, self.port))

    monkeypatch.setattr(queenbot.socket, "socket", Endpoint)
    assert len(set(queenbot.local_ports())) == 6
    assert attempts.count((True, 0)) == 4 and not allocated


def test_trial_hover_distinguishes_launch_time_from_other_production():
    actual = choices.trial_summary(Trial(33, 6, 0, 3.4, True, 30, 108.84))
    assert "Move +3.4s" in actual
    assert "30/33 finished within 30s" in actual and "108.8s late" in actual
    assert "12.4s early" in choices.trial_summary(Trial(2, 1, 0, 0, False, 2, -12.4))


def ticket(root, n, race, tag, status="Experimental"):
    return Ticket(
        key=str(n) * 64,
        race=race,
        style=tag,
        player=f"Player{n}",
        opponent="Other",
        arena=f"Edition {n}",
        map_id=str(6 + n) * 64,
        title=f"Build {n}",
        duration=128,
        against="Zerg",
        army=(("Zealot", 3),) if race == "Protoss" else (),
        status=status,
        proof="Paired test" if status == "Verified" else "",
        trial=Trial(20, 6, 1.414, 4.1, True) if status == "Verified" else None,
        checkpoint=("Raid", 149) if status == "Verified" else None,
        root=root,
        checksum="f" * 64,
    )


@pytest.fixture
def page(app, service, monkeypatch, tmp_path):
    b = service.get(service.selected).model_copy(deep=True)
    b.name = "Alternate opening"
    b.origin = ""
    b.player = "Another"
    b.cues[0].at += 2
    service.save(b, select_saved=False)
    cards = [
        ticket(tmp_path, 1, "Terran", "Harass", "Verified"),
        ticket(tmp_path, 2, "Protoss", "Proxy"),
        ticket(tmp_path, 3, "Zerg", "Pressure", "Custom"),
    ]
    monkeypatch.setattr(queenbot, "installed", lambda: True)
    monkeypatch.setattr(queenbot, "map_bytes", lambda: b"q")
    monkeypatch.setattr(screen, "map_bytes", lambda name: b"built-in map")
    monkeypatch.setattr(screen, "cache_file", lambda name: None)
    monkeypatch.setattr(screen, "locate", lambda: None)
    monkeypatch.setattr(screen, "documents", lambda: tmp_path)
    monkeypatch.setattr(screen, "ensure_idle", lambda: None)
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    monkeypatch.setattr(screen.Catalog, "list", lambda self: (cards, []))
    monkeypatch.setattr(map_mode, "editions", lambda *_: ())
    monkeypatch.setattr(
        screen.Catalog,
        "resolve",
        lambda self, t: ({"map_name": t.arena, "race": t.race}, t.map_id.encode()),
    )
    monkeypatch.setattr(replay_match, "check", lambda *args: None)
    win = Window(service, False)
    win.show_play()
    win.resize(1060, 900)
    win.show()
    app.processEvents()
    win.timer.stop()
    wait_ui(app, lambda: not win.play.index_job.pending)
    win.play.replays.click()
    wait_ui(app, lambda: not win.play.map_mode.scan.pending)
    app.processEvents()
    try:
        yield win.play
    finally:
        win.shutdown()
        win.close()
        win.deleteLater()
        app.processEvents()


def drop(slot, source, key):
    event = Mock()
    mime = QMimeData()
    mime.setData(source.mime, str(key).encode())
    event.source.return_value = source
    event.mimeData.return_value = mime
    slot.dropEvent(event)
    return event


def test_selected_opponent_shows_cumulative_units_only_during_replay_setup(page):
    keys = list(page.tickets)
    page.pick_ticket(keys[1])
    assert "Production through 2:08" in page.enemy.toolTip()
    assert "3 × Zealot" in page.enemy.toolTip()
    assert "first attack" in page.enemy.toolTip()
    page.builtin.click()
    assert not page.enemy.isVisible() and page.ticket is None
    page.replays.click()
    assert page.enemy.isVisible() and page.ticket.key == keys[1]
    page.pick_ticket(keys[0])
    assert "No army units yet" in page.enemy.toolTip()
    page.pick_build(None)
    assert not page.ready
    page.pick_build(next(iter(page.builds)))
    assert page.ready and "No army units yet" in page.enemy.toolTip()
    page.pick_ticket(None)
    assert page.enemy.empty and not page.ready


def test_slots_support_only_matching_internal_drag_source(page, service, app):
    setup = service.selected, service.active, service.revision
    keys = list(page.tickets)
    builds = list(page.builds)
    page.replays.click()
    page.enemies.search.setText("edition")
    assert not page.start_button.isEnabled() and page.enemy.empty
    drop(page.enemy, page.library.list, builds[1]).ignore.assert_called_once()
    drop(page.enemy, page.enemies.list, "unlisted").ignore.assert_called_once()
    event = drop(page.enemy, page.enemies.list, keys[0])
    event.accept.assert_called_once()
    event.setDropAction.assert_called_once_with(Qt.DropAction.CopyAction)
    assert (
        page.ready and page.ticket.race == "Terran" and page.map_mode.currentText() == "Edition 1"
    )
    assert "Verified" in page.panel.verification.text()
    assert "Raid 2:29" in page.enemy.summary.text()
    assert "Paired test" in page.enemy.summary.fitted()[1]
    assert "20 steps confirmed" in page.enemy.toolTip()
    assert "1.41 tiles" in page.enemy.toolTip()
    assert "Move +4.1s" in page.enemy.accessibleDescription()
    assert "Production through 2:08" in page.enemy.toolTip()
    drop(page.you, page.enemies.list, keys[0]).ignore.assert_called_once()
    drop(page.you, page.library.list, builds[1]).accept.assert_called_once()
    assert page.build.name == "Alternate opening"
    assert page.timeline.build is page.build and page.hud.build is not page.build
    assert page.hud.build.name == page.build.name
    assert next(iter(page.hud.targets.values()))[1] == round(page.build.visible[0].at * 22.4)
    assert page.library.list.rows.rowCount() == 1 and page.enemies.list.rows.rowCount() == 2
    page.you.clear_button.click()
    assert page.you.empty and not page.start_button.isEnabled()
    page.library.list.clicked.emit(page.library.list.rows.index(0))
    assert page.ready and page.player_key == builds[0]
    page.enemies.list.clicked.emit(page.enemies.list.rows.index(0))
    app.processEvents()
    assert page.ticket.race == "Protoss" and page.map_mode.currentText() == "Edition 2"
    assert "Through 2:08" in page.enemy.summary.text()
    assert (
        page.panel.verification.text() == "Experimental" and "Experimental" in page.enemy.toolTip()
    )
    page.enemy.clear_button.click()
    assert not page.ready and page.ticket is None and page.enemy.empty
    assert (service.selected, service.active, service.revision) == setup


def test_check_again_rereads_changed_proofs_and_keeps_a_compatible_choice(page, monkeypatch, app):
    previous = next(iter(page.tickets.values()))
    page.pick_ticket(previous.key)
    assert previous.status == "Verified" and page.ready
    stale = replace(previous, status="Experimental", needs_retest=True)
    original = page.catalog.resolve

    def resolve(ticket):
        if ticket != stale:
            raise ValueError("This ticket changed.")
        return original(ticket)

    monkeypatch.setattr(page.catalog, "resolve", resolve)
    monkeypatch.setattr(page.catalog, "list", lambda: ([stale], []))
    page.launch()
    assert not page.busy and not page.ready and page.check_button.isVisible()
    player = page.player_key
    page.check_button.click()
    wait_ui(app, lambda: not page.index_job.pending)
    assert page.ticket == stale and page.ready
    assert "Experimental" in page.panel.verification.text()
    assert "Needs retest" in page.enemy.summary.text()
    assert page.player_key == player and not page.busy
    assert page.start_button.isEnabled() and not page.check_button.isVisible()


def test_check_again_clears_a_removed_ticket_without_picking_another(page, monkeypatch, app):
    first, second, _ = page.tickets.values()
    page.pick_ticket(first.key)
    monkeypatch.setattr(page.catalog, "resolve", Mock(side_effect=FileNotFoundError("missing")))
    monkeypatch.setattr(page.catalog, "list", lambda: ([second], []))
    page.refresh_map()
    assert not page.ready and page.check_button.isVisible()
    page.check_button.click()
    wait_ui(app, lambda: not page.index_job.pending)
    assert page.ticket is None and page.enemy.empty and not page.ready
    assert list(page.tickets) == [second.key]
    assert page.enemies.list.selected is None


def test_search_prioritizes_the_player_whose_opening_will_be_played(page):
    a, b, _ = page.tickets.values()
    a = replace(a, player="Source", opponent="Example")
    b = replace(b, player="Example", opponent="Source")
    page.tickets = {t.key: t for t in (a, b)}
    page.bind_lists()
    page.enemies.search.setText("example")
    assert page.enemies.list.rows.rowCount() == 2
    assert page.enemies.list.rows.index(0).data(Qt.ItemDataRole.UserRole) == b.key
    page.enemies.search.setText("edition")
    assert page.enemies.list.rows.index(0).data(Qt.ItemDataRole.UserRole) == a.key


def test_warning_names_the_landing_and_lists_later_production_separately(page):
    old = next(iter(page.tickets.values()))
    trial = Trial(
        56,
        14,
        1,
        -1.16,
        False,
        53,
        107.95,
        "Raven",
        ((37, "Factory landing", 107.95), (51, "Cyclone", 31.38), (42, "Cyclone", 30.71)),
    )
    stale = replace(old, trial=trial, needs_retest=True, status="Experimental")
    page.tickets = {stale.key: stale}
    page.bind_lists()
    page.pick_ticket(stale.key)
    assert "Factory landing 108.0s late" in page.message.text()
    assert "Raven -1.2s" in page.message.text()
    assert "#37" in page.enemy.toolTip() and "31.4s late" in page.enemy.toolTip()
    assert "30.7s late" in page.enemy.toolTip()


def test_prior_evidence_and_step_outliers_are_visible_without_disabling_launch(page):
    old = next(iter(page.tickets.values()))
    stale = replace(
        old,
        trial=Trial(33, 6, 0, 3.4, True, 31, 108.84),
        status="Experimental",
        needs_retest=True,
    )
    page.tickets = {stale.key: stale}
    page.bind_lists()
    page.enemies.search.setText("needs retest")
    assert page.enemies.list.rows.rowCount() == 1
    item = page.enemies.list.rows.index(0)
    assert "108.8s late" in item.data(Qt.ItemDataRole.ToolTipRole) and "Experimental" in item.data(
        Qt.ItemDataRole.ToolTipRole
    )
    assert "Needs retest" in item.data(Qt.ItemDataRole.ToolTipRole)
    page.enemies.list.clicked.emit(item)
    assert page.panel.verification.text() == "Experimental"
    assert "Needs retest" in page.enemy.summary.text()
    assert "Earlier controller" in page.enemy.toolTip()
    assert "31/33" in page.enemy.toolTip() and "Verified" not in page.enemy.toolTip()
    assert page.ready and page.start_button.isEnabled()
    assert "108.8s late" in page.message.text() and "Move +3.4s" in page.message.text()
    assert not choices.step_warning(Trial(2, 1, 0, 0, False, 2, 30))
    assert "32.8s early" in choices.step_warning(Trial(2, 1, 0, 0, False, 1, -32.81))
    assert "Milestone" in choices.timing_warning(
        replace(stale, trial=replace(stale.trial, move=False))
    )


def test_copy_drag_round_trip_keeps_cards_and_game_plan(page, service, app, monkeypatch):
    """Exercise the actual card payload and Qt events without opening a native drag loop."""
    snapshot = service.selected, service.active, service.revision, service.presets.model_dump_json()
    copied = []

    class LocalDrag(QDrag):
        def exec(self, action):
            source = self.source()
            slot = page.enemy if source is page.enemies.list else page.you
            assert action == Qt.DropAction.CopyAction and not self.pixmap().isNull()

            class Enter(QDragEnterEvent):
                def source(self):
                    return source

            class Drop(QDropEvent):
                def source(self):
                    return source

            point = slot.rect().center()
            args = (
                action,
                self.mimeData(),
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            enter = Enter(point, *args)
            slot.dragEnterEvent(enter)
            assert enter.isAccepted() and enter.dropAction() == Qt.DropAction.CopyAction
            drop = Drop(QPointF(point), *args)
            slot.dropEvent(drop)
            assert drop.isAccepted() and drop.dropAction() == Qt.DropAction.CopyAction
            copied.append(bytes(self.mimeData().data(source.mime)).decode("ascii"))
            return drop.dropAction()

    monkeypatch.setattr(choices, "QDrag", LocalDrag)
    page.you.clear_button.click()
    page.enemies.search.setText("edition")
    for tray, index in [(page.library, 1), (page.enemies, 0), (page.enemies, 0)]:
        cards = tray.list
        count = cards.rows.rowCount()
        cards.setCurrentIndex(cards.rows.index(index))
        cards.scrollTo(cards.currentIndex())
        key = cards.currentIndex().data(Qt.ItemDataRole.UserRole)
        app.processEvents()
        cards.startDrag(Qt.DropAction.CopyAction)
        assert copied[-1] == str(key) and key in cards.entries
        assert cards.rows.rowCount() in (count, count - 1)
        assert (page.ticket.key if tray is page.enemies else page.player_key) == key
    assert page.ready and page.replays.isChecked() and page.ticket.race == "Protoss"
    assert (
        service.selected,
        service.active,
        service.revision,
        service.presets.model_dump_json(),
    ) == snapshot


def test_live_filtering_keyboard_and_mode_switches_keep_both_choices(page):
    page.race.setCurrentText("Protoss")
    page.level.setCurrentText("Hard")
    arena = page.arena.currentText()
    page.enemies.search.setText("zealot EDITION")
    page.enemies.race.setCurrentText("Protoss")
    page.enemies.style_filter.setCurrentText("Proxy")
    assert page.enemies.list.rows.rowCount() == 1
    page.enemies.list.setCurrentIndex(page.enemies.list.rows.index(0))
    from PySide6.QtTest import QTest

    QTest.keyClick(page.enemies.list, Qt.Key.Key_Return)
    assert page.replays.isChecked() and page.ticket.race == "Protoss"
    page.enemies.style_filter.setCurrentText("Pressure")
    assert page.enemies.list.rows.rowCount() == 0 and page.ready
    page.builtin.click()
    assert (page.race.currentText(), page.level.currentText(), page.arena.currentText()) == (
        "Protoss",
        "Hard",
        arena,
    )
    page.replays.click()
    assert page.ticket.race == "Protoss" and not page.arena.isVisible()
    page.library.search.setText("alternate")
    assert page.library.list.rows.rowCount() == 1
    page.enemies.search.setText("edition")
    page.enemies.race.setCurrentText("Zerg")
    page.enemies.list.clicked.emit(page.enemies.list.rows.index(0))
    assert page.ticket.status == "Custom" and "Custom" in page.panel.verification.text()


def test_launch_uses_selected_exact_map_and_timing_then_unlocks(page, service):
    page.pick_ticket("2" * 64)
    page.pick_build(list(page.builds)[1])
    page.start_button.click()
    assert isinstance(page.worker.spec, replay_match.ReplayMatch)
    assert page.worker.spec.plan["race"] == "Protoss" and page.worker.spec.data == b"8" * 64
    assert not page.worker.spec.use_hotkeys and service.playing_offline
    assert not page.import_button.isEnabled() and not page.you.isEnabled()
    page.pick_ticket("3" * 64)
    assert page.ticket.race == "Protoss"
    (name, num), (_, target) = next(iter(page.hud.targets.items()))
    page.accept(
        1,
        0,
        monotonic(),
        Sample(target + 224, 100, 0, 14, 15, 12, (Event(target + 224, name, num, "started"),)),
    )
    assert page.differences[page.row_keys[name, num]].text() == "+10.0s"
    assert page.table.rowCount() == len(page.hud.targets) == len(page.build.visible)
    ((last, n), (_, at)) = list(page.hud.targets.items())[-1]
    key = page.row_keys[last, n]
    observed = Event(at - 112, last, n, "started")
    page.accept(1, 0, monotonic(), Sample(at - 112, 50, 0, 22, 23, 16, (observed,)))
    assert page.differences[key].text() == "−5.0s"
    assert page.table.cellWidget(page.table.rowCount() - 1, 3) is page.recorded[key]
    assert page.table.cellWidget(page.table.rowCount() - 1, 4) is page.differences[key]
    assert page.hud.sample and page.hud.build.name == "Alternate opening"
    assert page.host.overlay.build is page.hud.build
    page.retry()
    assert page.worker.retry_requested.is_set() and not page.starts
    assert all(value.text() == "—" for value in page.differences.values())
    page.stop()
    assert page.worker.stop_requested.is_set()
    page.finished()
    assert not service.playing_offline and page.import_button.isEnabled()
    assert page.start_button.isEnabled() and page.ticket.race == "Protoss"
    assert page.results.isVisible()
    page.results.click()
    assert page.library.isVisible() and page.enemies.isVisible()


def test_launch_rechecks_edited_or_missing_map_before_start(page, monkeypatch):
    page.pick_ticket("2" * 64)
    monkeypatch.setattr(page.catalog, "resolve", Mock(side_effect=ValueError("Map changed")))
    page.start_button.click()
    assert not page.busy and not page.ready and not page.start_button.isEnabled()
    assert page.error == "Map changed"
    page.builtin.click()
    assert page.ready


def test_generic_targets_track_counts_and_do_not_mutate_saved_build(service):
    build = service.get(service.selected).model_copy(deep=True)
    build.origin = ""
    build.cues[0].at += 0.3
    original = build.model_dump()
    timed, targets = selected_targets(build)
    assert timed is not build and timed.cues[0] is not build.cues[0]
    assert len(targets) == len(build.visible)
    assert targets["Supply Depot", 1][1] == round(build.visible[0].at * 22.4)
    assert ("Command Center", 2) in targets and ("Command Center", 1) not in targets
    assert build.model_dump() == original


def wait_ui(app, ready):
    deadline = monotonic() + 5
    while not ready():
        app.processEvents()
        if monotonic() > deadline:
            pytest.fail("Dialog worker did not report back")
        sleep(0.005)


@pytest.fixture
def alternate_maps(page, monkeypatch):
    maps = (
        Edition("First", "a" * 64, "First", True),
        Edition("Second", "b" * 64, "Second", False),
    )
    monkeypatch.setattr(map_mode, "editions", lambda *_: maps)
    monkeypatch.setattr(map_mode.controller, "current", lambda: "c" * 64)
    monkeypatch.setattr(page.catalog, "map_data", lambda digest: digest.encode())
    monkeypatch.setattr(
        map_mode.Transfers,
        "prepare",
        lambda cache, catalog, ticket, target, revision: SimpleNamespace(
            target=target.digest,
            controller=revision,
            arena=target.name,
            pattern=SimpleNamespace(shifted=()),
        ),
    )
    page.map_mode.reset()
    return maps


def choose_map(page, app, name):
    mode = page.map_mode
    wait_ui(app, lambda: not mode.scan.pending)
    assert mode.findText(name) >= 0
    mode.setCurrentText(name)


def test_selecting_a_different_map_uses_new_bytes_and_never_inherits_a_pass(
    page, app, alternate_maps
):
    modes = page.map_mode
    page.pick_ticket("1" * 64)
    assert not page.adaptive and modes.isVisible() and modes.currentText() == "Edition 1"
    assert "Verified" in page.panel.verification.text()
    choose_map(page, app, "First")
    assert not page.ready and not page.start_button.isEnabled()
    wait_ui(app, lambda: not modes.work.pending)
    assert page.ready and page.adaptive and modes.currentText() == "First"
    assert page.ticket.status == "Verified" and page.panel.verification.text() == "Experimental"
    assert (
        "Verified" not in page.enemy.toolTip()
        and "Verified" not in page.enemies.list.rows.index(0).data(Qt.ItemDataRole.ToolTipRole)
    )
    modes.setCurrentText("Second")
    assert not page.ready and modes.adaptation is None
    wait_ui(app, lambda: not modes.work.pending)
    page.pick_build(list(page.builds)[1])
    wait_ui(app, lambda: not modes.work.pending)
    page.start_button.click()
    spec = page.worker.spec
    assert isinstance(spec, replay_match.ReplayMatch) and spec.adaptation
    assert spec.plan["map_name"] == "Edition 1" and spec.arena == "Second"
    assert spec.data == b"b" * 64 and not modes.isEnabled()
    assert page.worker.targets == frozenset(k[0] for k in page.hud.targets)
    page.stop()
    page.finished()
    assert modes.currentText() == "Second" and modes.isEnabled()
    modes.setCurrentText("Edition 1")
    assert page.ready and not page.adaptive and modes.adaptation is None
    assert (
        "Verified" in page.panel.verification.text() and page.map_mode.currentText() == "Edition 1"
    )
    page.start_button.click()
    assert not page.worker.spec.adaptation and page.worker.spec.data == b"7" * 64
    page.stop()
    page.finished()


def test_only_latest_adaptation_can_enable_launch_even_after_a_drop(page, app, alternate_maps):
    modes = page.map_mode
    page.pick_ticket("1" * 64)
    choose_map(page, app, "First")
    # The first queued Qt result has not been processed yet.
    page.enemies.search.setText("edition")
    drop(page.enemy, page.enemies.list, "2" * 64)
    wait_ui(app, lambda: not modes.work.pending)
    assert not page.ready and modes.adaptation is None
    assert "original map" in page.problem.text()
    page.pick_ticket("3" * 64)
    wait_ui(app, lambda: not modes.work.pending)
    assert not page.ready and page.panel.verification.text() == "Custom"
    assert page.panel.compatibility.text() == "Incompatible map"
    page.pick_ticket("1" * 64)
    modes.setCurrentText("Second")
    page.builtin.click()
    wait_ui(app, lambda: not modes.work.pending)
    assert not page.adaptive and modes.adaptation is None and not modes.isVisible()
    assert page.ready and page.arena.isVisible()
    page.replays.click()
    wait_ui(app, lambda: not modes.work.pending)
    assert modes.adaptation.target == alternate_maps[1].digest
    modes.setCurrentText("First")
    page.enemy.clear_button.click()
    wait_ui(app, lambda: not modes.work.pending)
    assert not page.ready and modes.adaptation is None and not page.ticket
    page.builtin.click()
    assert page.arena.isVisible() and not modes.isVisible()


def test_preview_map_before_ticket_and_recover_proxy_in_one_click(
    page, app, alternate_maps, monkeypatch
):
    preview = Mock()
    monkeypatch.setattr(page, "preview", preview)
    modes = page.map_mode
    page.replays.click()
    page.pick_ticket(None)
    choose_map(page, app, "First")
    wait_ui(app, lambda: not modes.work.pending)
    preview.assert_called_with(b"a" * 64)
    modes.setCurrentText("Second")
    wait_ui(app, lambda: not modes.work.pending)
    preview.assert_called_with(b"b" * 64)
    assert not page.ready and not page.start_button.isEnabled() and not modes.adaptation
    page.pick_ticket("2" * 64)
    wait_ui(app, lambda: not modes.work.pending)
    assert page.original_button.isVisible() and not page.check_button.isVisible()
    assert page.original_button.text() == "Use Edition 2"
    page.original_button.click()
    assert page.ready and not page.adaptive and not page.original_button.isVisible()
    assert page.ticket.key == "2" * 64 and page.map_mode.currentText() == "Edition 2"


def test_random_map_previews_a_different_valid_edition_and_keeps_it_on_retry(
    page, app, alternate_maps, monkeypatch
):
    unavailable = Edition("Missing", "d" * 64, "Missing", False)
    first, second = alternate_maps
    monkeypatch.setattr(map_mode, "editions", lambda *_: (first, unavailable, second))
    monkeypatch.setattr(map_mode, "shuffle", lambda _: None)
    read = page.catalog.map_data

    def available(key):
        if key == unavailable.digest:
            raise ValueError("Missing or damaged map.")
        return read(key)

    monkeypatch.setattr(page.catalog, "map_data", available)
    modes = page.map_mode
    page.pick_ticket("1" * 64)
    choose_map(page, app, "First")
    wait_ui(app, lambda: not modes.work.pending)
    assert modes.currentData() == first.digest
    page.custom.panel.random.click()
    assert not page.start_button.isEnabled() and not page.worker
    wait_ui(app, lambda: not modes.work.pending)
    assert page.ready and modes.currentData() == second.digest
    assert not page.worker and modes.adaptation.target == second.digest
    page.start_button.click()
    before = page.worker.spec
    page.retry()
    assert page.worker.spec == before and before.arena == second.name
    page.stop()
    page.finished()
    assert modes.currentText() == "Second"


def test_refresh_cannot_substitute_an_unrequested_map(page, app, alternate_maps, monkeypatch):
    modes = page.map_mode
    page.pick_ticket("1" * 64)
    choose_map(page, app, "First")
    wait_ui(app, lambda: not modes.work.pending)
    assert modes.currentText() == "First"
    monkeypatch.setattr(map_mode, "editions", lambda *_: alternate_maps[1:])
    page.refresh()
    wait_ui(app, lambda: not page.index_job.pending)
    wait_ui(app, lambda: not modes.work.pending)
    assert "unavailable for the selected opening" in page.error and modes.currentIndex() == -1
    assert not modes.adaptation and not page.start_button.isEnabled()
    choose_map(page, app, "Second")
    wait_ui(app, lambda: not modes.work.pending)
    assert page.ready and modes.adaptation.target == alternate_maps[1].digest


def test_adaptive_missing_maps_and_changed_map_do_not_fall_back_to_source(
    page, app, alternate_maps, monkeypatch
):
    modes = page.map_mode
    page.pick_ticket("1" * 64)
    with monkeypatch.context() as m:
        m.setattr(map_mode, "editions", lambda *_: ())
        page.change_map(alternate_maps[0].digest)
        wait_ui(app, lambda: not modes.work.pending)
        assert not page.ready and (
            "No compatible" in page.error or "unavailable for the selected opening" in page.error
        )
    page.refresh()
    wait_ui(app, lambda: not modes.work.pending)
    assert page.ready and modes.adaptation
    modes.adaptation.target = "f" * 64
    page.launch()
    assert not page.busy and not page.ready and "both starts" in page.error


def test_dialog_import_uses_selected_player_and_cutoff(page, app, monkeypatch):
    rows = [Source("event", "d" * 64, "PvZ", "A", "B", "Arena", True)]
    replay = Replay(
        SimpleNamespace(map_name="Arena", release_string="5.0.14.94137", map_hash="e" * 64),
        "d" * 64,
        ((1, "A", "Protoss"), (2, "B", "Zerg")),
        450,
        ((90, 2, "QUEEN"), (150, 1, "STALKER"), (310, 2, "QUEEN"), (350, 2, "RAVAGER")),
    )
    new = page.tickets["3" * 64]
    make = Mock(return_value=new)
    monkeypatch.setattr(importer, "sources", lambda _: rows)
    monkeypatch.setattr(importer, "open_replay", lambda c, s: replay)
    monkeypatch.setattr(page.catalog, "map_data", lambda digest: b"exact")
    monkeypatch.setattr(importer, "prepare", make)
    page.import_button.click()
    dialog = page.findChild(importer.ImportOpponent)
    wait_ui(app, lambda: not dialog.pending)
    dialog.preview.selectRow(0)
    dialog.open_current()
    wait_ui(app, lambda: not dialog.pending)
    assert dialog.participant.count() == 2 and dialog.end.maximumTime() == QTime(0, 7, 30)
    assert dialog.end.time() == QTime(0, 5)
    assert dialog.scrub.value() == 300 and dialog.scrub.maximum() == 450
    app.processEvents()
    editor = dialog.end.lineEdit()
    assert editor.width() >= editor.fontMetrics().horizontalAdvance("7:30")
    assert dialog.scrub.marks == (150,)
    assert dialog.map_ready.isVisible() and not dialog.choose_map.isVisible()
    assert dialog.army.text() == "1 × Stalker"
    assert not dialog.next_unit.isVisible()
    dialog.participant.setCurrentIndex(1)
    assert dialog.scrub.marks == (90, 350)
    dialog.scrub.setValue(89)
    assert dialog.army.text() == "No army units yet"
    assert dialog.end.time() == QTime(0, 1, 29)
    dialog.scrub.setValue(185)
    assert "Include Ravager" in dialog.next_unit.text()
    assert dialog.army.text() == "1 × Queen"
    dialog.next_unit.click()
    assert dialog.end.time() == QTime(0, 5, 50)
    assert dialog.army.text() == "2 × Queen  ·  1 × Ravager"
    assert not dialog.next_unit.isVisible()
    dialog.end.setTime(QTime(0, 3, 44))
    assert dialog.scrub.value() == 224
    dialog.make.click()
    wait_ui(app, lambda: page.ticket is not None)
    make.assert_called_once_with(page.catalog, replay, 2, 224, None)
    assert page.ticket == new and page.ready and not page.busy


def test_invalid_replay_shows_reason_without_launching(page, app, monkeypatch, replay_picker):
    monkeypatch.setattr(importer, "sources", lambda _: [])
    monkeypatch.setattr(importer, "open_replay", Mock(side_effect=ValueError("Need 12 workers")))
    page.import_button.click()
    dialog = page.findChild(importer.ImportOpponent)
    wait_ui(app, lambda: not dialog.pending)
    picker, replay = replay_picker
    picker.return_value = (str(replay), "")
    dialog.pick_file.click()
    assert picker.call_args.args[1:3] == ("Open local replay", str(replay.parent))
    wait_ui(app, lambda: not dialog.pending)
    assert "Unsupported" in dialog.message.text() and "12 workers" in dialog.message.text()
    assert not page.busy and not dialog.make.isVisible()
    dialog.reject()


def test_dialog_can_shorten_a_blocked_opening_without_silently_preparing_it(page, app, monkeypatch):
    replay = Replay(
        SimpleNamespace(map_name="Arena", release_string="5.0.14.94137", map_hash="e" * 64),
        "d" * 64,
        ((1, "A", "Terran"), (2, "B", "Zerg")),
        450,
        ((60, 1, "MARINE"), (284, 1, "THOR")),
    )
    make = Mock(side_effect=importer.ShorterOpening("Unsupported army unit THOR.", 283))
    monkeypatch.setattr(importer, "sources", lambda _: [])
    monkeypatch.setattr(importer, "open_replay", lambda c, s: replay)
    monkeypatch.setattr(page.catalog, "map_data", lambda digest: b"exact")
    monkeypatch.setattr(importer, "prepare", make)
    page.import_button.click()
    dialog = page.findChild(importer.ImportOpponent)
    wait_ui(app, lambda: not dialog.pending)
    dialog.read("game")
    wait_ui(app, lambda: not dialog.pending)
    dialog.make.click()
    wait_ui(app, lambda: not dialog.pending)
    assert dialog.next_unit.isVisible() and dialog.next_unit.text() == "Shorten to 4:43"
    assert dialog.message.text() == "Unsupported army unit THOR."
    assert dialog.end.time() == QTime(0, 5) and not dialog.make.isEnabled()
    dialog.next_unit.click()
    assert dialog.end.time() == QTime(0, 4, 43)
    assert dialog.scrub.value() == 283
    assert dialog.make.isEnabled() and not dialog.next_unit.isVisible()
    assert "Unsupported" not in dialog.message.text() and dialog.army.text() == "1 × Marine"
    assert make.call_count == 1 and not page.ticket and not page.busy
    dialog.reject()


def test_end_of_match_count_is_not_shown_until_both_clients_close(page):
    page.pick_ticket("2" * 64)
    page.start_button.click()
    page.accept(1, 0, monotonic(), Sample(2240, 100, 0, 12, 15, 12, ()))
    page.worker.collect(replay_match.OpeningResult(3, 5, 2240, 2016))
    assert "3/5" not in page.message.text()
    page.stop()
    assert "3/5" not in page.message.text()
    page.finished()
    assert page.message.text() == "Opponent switched early at 1:30.0 · 3/5 steps complete"


def test_end_of_match_count_reads_only_a_consistent_final_snapshot(tmp_path):
    path = tmp_path / "status.json"
    plan = {"goals": [{}, {}]}
    assert replay_match.opening_result(path, plan) is None
    for data in (
        "{",
        '{"loop":2240,"completed":1,"steps":2,"handoff":2990}',
        '{"loop":2240,"completed":2,"steps":3,"handoff":null}',
        '{"loop":2240,"completed":3,"steps":2,"handoff":2200}',
    ):
        path.write_text(data)
        assert replay_match.opening_result(path, plan) is None
    path.write_text('{"loop":2240,"completed":1,"steps":2,"handoff":null,"minerals":200}')
    last = replay_match.opening_result(path, plan)
    assert last == replay_match.OpeningResult(1, 2, 2240, None)
    assert screen.opening_summary(last) == "Opponent · 1/2 steps observed by 1:40.0"
    path.write_text('{"loop":2240,"completed":2,"steps":2,"handoff":2016}')
    last = replay_match.opening_result(path, plan)
    assert screen.opening_summary(last) == "Opponent · 2/2 steps complete · Normal play from 1:30.0"


def test_stalled_replay_bot_is_detected_by_game_time_without_penalizing_pause(tmp_path):
    log = tmp_path / "status.json"
    watch = replay_match.Progress(log)
    watch.check(5)
    log.write_text('{"loop": 300}')
    watch.check(305)
    for _ in range(500):
        watch.check(305)
    log.write_text('{"loop": 500000}')
    watch.check(600)
    log.write_text("invalid")
    watch.check(1200)
    with pytest.raises(TimeoutError, match="stalled"):
        watch.check(2010)


def test_only_the_opponent_endpoint_accepts_bot_setup():
    game = Mock()
    game.request.return_value.player_id = 2
    replay_match.join(game, "Terran", list(range(6)), controller=False)
    opts = game.request.call_args.kwargs
    assert opts["player_name"] == "Terran" and opts["race"] == common.Terran
    assert not opts["options"]["raw_affects_selection"] and "feature_layer" not in opts["options"]
    replay_match.join(game, "Protoss", list(range(6)), controller=True)
    opts = game.request.call_args.kwargs
    assert opts["race"] == common.Protoss and not opts["options"]["show_cloaked"]
    assert "feature_layer" in opts["options"]
    assert game.player == 2


def test_replay_retry_creates_a_new_opponent_for_each_attempt(monkeypatch, tmp_path):
    monkeypatch.setattr(replay_match, "check", lambda *a: None)
    spec = replay_match.ReplayMatch({"map_name": "Test"}, b"map", False)
    prepared = replace(spec, continuation={"pid": 2})
    prepare = Mock(return_value=prepared)
    worker = runner.Worker(spec, tmp_path, prepare=prepare)
    worker.play = Mock(side_effect=[True, False])
    monkeypatch.setattr(runner, "configuration", dict)
    stages = []

    @contextmanager
    def fresh(*args):
        assert args[0] is prepared
        assert worker.opening_result is None
        stages.append("start")
        yield (len(stages), None)
        args[-1](replay_match.OpeningResult(len(stages), 4, 2240, None))
        stages.append("end")

    monkeypatch.setattr(replay_match, "session", fresh)
    monkeypatch.setattr(queenbot, "session", lambda *a: pytest.fail("wrong preset"))
    worker.run()
    prepare.assert_called_once_with(spec)
    assert stages == ["start", "end", "start", "end"]
    assert worker.play.call_args_list == [call(1, 1, None), call(3, 2, None)]
    assert worker.opening_result == replay_match.OpeningResult(3, 4, 2240, None)


def test_stop_during_preparation_does_not_open_a_game(monkeypatch, tmp_path):
    monkeypatch.setattr(replay_match, "check", lambda *a: None)
    spec = replay_match.ReplayMatch({"map_name": "Test"}, b"map", False)
    configure = Mock()
    connect = Mock()
    monkeypatch.setattr(runner, "configuration", configure)
    monkeypatch.setattr(replay_match, "session", connect)

    def prepare(current):
        worker.stop_requested.set()
        return current

    worker = runner.Worker(spec, tmp_path, prepare=prepare)
    worker.run()
    configure.assert_not_called()
    connect.assert_not_called()


def test_optional_research_uses_local_ids_and_self_progress_only():
    data = sc.ResponseData()
    for i, name in enumerate(
        ("SupplyDepot", "Refinery", "Barracks", "BarracksTechLab", "StarportReactor"), 10
    ):
        data.units.add(unit_id=i, name=name)
    data.upgrades.add(upgrade_id=15, name="ShieldWall", ability_id=730)
    game = Mock()
    game.request.return_value = data
    assert 14 not in unit_names(game)
    names = unit_names(game, targets={"Starport Reactor", "Combat Shield"})
    assert names[14] == "Starport Reactor"
    obs = sc.ResponseObservation(
        observation={
            "game_loop": 800,
            "player_common": {"player_id": 1},
            "raw_data": {
                "units": [
                    {
                        "unit_type": 13,
                        "tag": 100,
                        "owner": 1,
                        "alliance": 1,
                        "display_type": 1,
                        "build_progress": 1,
                        "orders": [{"ability_id": 730, "progress": 0.4}],
                    }
                ]
            },
        }
    )
    tracker = Tracker(1, names)
    assert Event(800, "Combat Shield", 1, "started") in tracker.read(obs).events
    obs.observation.game_loop = 840
    obs.observation.raw_data.player.upgrade_ids.append(15)
    assert Event(840, "Combat Shield", 1, "complete") in tracker.read(obs).events
