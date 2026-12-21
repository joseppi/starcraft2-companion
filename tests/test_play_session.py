"""Two Play entry points share replay identities without editing the saved selections."""

from dataclasses import replace
from threading import Event as Gate
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QRect, Qt, QTime
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolTip

from companion.browsing.openings import Card, Recording, Step
from companion.browsing.store import BrowseStore
from companion.map_preview import Preview as MapPreview
from companion.opponents.compiler import UnsupportedOpening
from companion.opponents.sources import ShorterOpening
from companion.opponents.tickets import MapUnavailable, Ticket
from companion.opponents.tracker import FPS
from companion.play import hud, map_mode, replay_match, screen, spectate, watch
from companion.play.map_routes import Leg, Routes
from companion.play.roster import (
    LocalGame,
    MissingReplay,
    Originals,
    ReadOnlyTickets,
    Roster,
    recorded_game,
)
from companion.play.session import Match, Opening, PlaySession, Replay, dark_preset
from companion.play.telemetry import Event, Sample
from companion.play.timing import HOME_BASE, coaching_build, selected_targets
from companion.window import Window


def side(pid, player, race, foe, *, origin="a" * 64, frames=12000):
    card = Card(
        origin=origin,
        pid=pid,
        player=player,
        team=pid,
        opponent="Other",
        matchup=f"{race[0]}v{foe[0]}",
        event="local",
        map_name="Example",
        version="5.0.13.92174",
        played="2024-06-01",
        name=f"Opening · {player}",
        tag="Pressure",
        reviewed=False,
        frames=frames,
        end=min(10080, frames),
        army=(("Marine" if race == "Terran" else "Zealot" if race == "Protoss" else "Queen", 3),),
    )
    base = {"Terran": "Command Center", "Zerg": "Hatchery", "Protoss": "Nexus"}[race]
    record = Recording(
        card=card,
        steps=(
            Step(action="Build", frame=1077, name=base, ready=2410),
            Step(action="Build", frame=5074, name=base, ready=6340),
        ),
    )
    return Opening.shared(card).recorded(record)


def example():
    return Replay(
        (side(2, "First", "Terran", "Zerg"), side(5, "Second", "Zerg", "Terran")), "b" * 64
    )


def replay_archive(game):
    archive = Mock(spec=["cards", "load", "original"])
    archive.cards.return_value = [tuple(s.card for s in game.sides)]
    archive.load.return_value = tuple(s.recording for s in game.sides)
    archive.original.return_value = None
    return archive


def test_roles_change_without_reordering_or_saving():
    game = example()
    state = PlaySession(from_replay=True)
    state.select(game)
    first, second = game.sides
    assert (state.match.human, state.match.bot) == (first, second)
    state.play_as(1)
    state.match.duration(210)
    state.customize()
    assert not state.against_ai and not state.from_replay
    assert state.match == Match(second, first, game.map_id, 210)
    state.match.swap()
    assert state.match == Match(first, second, game.map_id, 300)
    assert state.replay == Match(second, first, game.map_id, 210)
    assert state.game.sides == (first, second)
    state.match.choose_bot(dark_preset())
    assert not state.match.swappable
    with pytest.raises(ValueError):
        state.match.swap()


def test_marked_end_is_not_the_troop_count_or_extraction_horizon():
    first = example().sides[0]
    assert first.duration == 300 and first.maximum == 450
    marked = Opening.shared(first.card, endpoint=275)
    assert marked.duration == 275 and marked.counted_at == round(300 * FPS)
    short = side(1, "Short", "Terran", "Terran", frames=2241)
    assert short.maximum == short.duration == 100
    with pytest.raises(ValueError):
        Match(bot=short).duration(101)
    assert [s.frame for s in first.recording.steps] == [1077, 5074]


def test_zero_duration_study_game_does_not_hide_the_other_play_choices(tmp_path):
    store = BrowseStore(tmp_path)
    game = example()
    empty = "7" * 64
    normal = tuple(s.recording for s in game.sides)
    records = tuple(
        Recording(card=s.card.model_copy(update={"origin": empty, "frames": 0, "end": 0}), steps=())
        for s in game.sides
    )
    store.publish([(empty, "local", "", records), (game.origin, "local", "", normal)], 1)
    store.save(records[0].card.id)
    archive = replay_archive(game)
    archive.cards.return_value.insert(0, tuple(r.card for r in records))
    result = ReadOnlyTickets(store, archive=archive).read()
    assert not result.issue and not result.saved
    assert list(result.games) == list(result.saved_games) == [game.origin]
    assert len(result.openings) == 2
    assert len(store.summaries()) == 4


def test_switching_opponents_can_leave_the_previous_map_outside_the_eligible_pool(monkeypatch):
    ticket = SimpleNamespace(map_id="second", arena="New map", original_only=False)
    catalog = Mock()
    catalog.resolve.return_value = ({"pid": 2}, b"new")
    catalog.map_data.return_value = b"new"
    monkeypatch.setattr(map_mode.controller, "current", lambda: "worker")
    monkeypatch.setattr(map_mode.replay_match, "check", Mock())
    args = (catalog, Mock(), (), ticket, "first", (), None)
    previous = map_mode.prepare(*args)
    assert previous.selected is None and "selected opening" in previous.error
    catalog.map_data.assert_not_called()
    another = map_mode.prepare(*args, another=True)
    assert another.selected.digest == ticket.map_id and not another.error
    catalog.map_data.assert_called_once_with(ticket.map_id)


def test_replay_needs_two_distinct_players_in_same_game():
    a, b = example().sides
    for other in (a, replace(b, origin="b" * 64), replace(b, arena="different")):
        with pytest.raises(ValueError):
            Replay((a, other))


def test_library_and_replay_membership_are_independent(tmp_path):
    store = BrowseStore(tmp_path)
    game = example()
    store.publish([(game.origin, "local", "", tuple(s.recording for s in game.sides))], 1)
    provider = ReadOnlyTickets(store)
    roster = provider.read()
    assert len(roster.openings) == 2 and list(roster.games) == [game.origin]
    assert not roster.saved_games and not roster.saved
    archive = replay_archive(game)
    provider = ReadOnlyTickets(store, archive=archive)
    roster = provider.read()
    pair = roster.saved_games[game.origin].sides
    assert not roster.saved and all(s.archived and not s.saved for s in pair)
    archive.load.assert_not_called()
    archive.original.assert_not_called()
    assert [provider.detail(s).recording for s in pair] == [s.recording for s in game.sides]
    archive.load.assert_called_once_with(game.origin)
    store.save(game.sides[1].key)
    store.edit(game.sides[1].key, name="My opening")
    isolated = provider.read()
    saved = isolated.saved[game.sides[1].key]
    assert provider.detail(saved).title == "My opening"
    assert provider.detail(saved).recording.steps == game.sides[1].recording.steps
    assert isolated.saved_games[game.origin].sides[1].title == "Opening"
    assert store.library("Terran") == []


def test_relocated_replay_has_to_match_hash(tmp_path, monkeypatch):
    originals = Originals(Mock())
    monkeypatch.setattr(
        "companion.play.roster.sources.open_replay", lambda *_: SimpleNamespace(digest="0" * 64)
    )
    with pytest.raises(ValueError, match="different replay"):
        originals.open(tmp_path / "game.SC2Replay", "a" * 64)
    assert not originals.files and not originals.cache


@pytest.mark.parametrize("workers", [(8, 12), (12, 8), (12, 0), (0, 12), (11, 12), (12, 13)])
def test_bad_workers_cannot_supply_either_play_side(workers):
    from companion.opponents.tracker import STARTS

    participants = [
        SimpleNamespace(pid=i, play_race=r, team_id=i) for i, r in enumerate(("Terran", "Zerg"), 1)
    ]
    events = []
    for p, n in zip(participants, workers, strict=True):
        for kind, count in STARTS[p.play_race].items():
            for _ in range(n if count == 12 else count):
                events.append(
                    SimpleNamespace(
                        frame=0,
                        name="UnitBornEvent",
                        control_pid=p.pid,
                        unit_type_name=kind,
                        unit_id=1 + len(events),
                    )
                )
    game = SimpleNamespace(speed="Faster", players=participants, tracker_events=events)
    with pytest.raises(ValueError, match="start"):
        recorded_game(SimpleNamespace(game=game, digest="a" * 64), "local")


def wait_for(app, done):
    deadline = monotonic() + 6
    while not done():
        app.processEvents()
        if monotonic() >= deadline:
            pytest.fail("Play did not complete its background work")
        sleep(0.005)
    app.processEvents()


def finished(app, page):
    wait_for(
        app,
        lambda: (
            not any(
                j.pending
                for j in (
                    page.index_job,
                    page.prepare_job,
                    page.preview_job,
                    page.library_job,
                    page.map_mode.work,
                    page.map_mode.scan,
                )
            )
        ),
    )


def compiled(side, seconds, map_file=None, tickets=None):
    return Ticket(
        key=str(side.pid) * 64,
        race=side.race,
        style=side.tag,
        player=side.player,
        opponent="Other",
        arena=side.arena,
        map_id="b" * 64,
        title=side.title,
        duration=seconds,
        against="Zerg",
        army=side.army,
        status="Experimental",
        proof="",
        root=None,
        checksum="f" * 64,
    )


@pytest.fixture
def play(app, service, monkeypatch, tmp_path):
    game = example()
    monkeypatch.setattr(service, "replays", replay_archive(game), raising=False)
    monkeypatch.setattr(map_mode, "editions", lambda *_: ())
    monkeypatch.setattr(screen.Catalog, "list", lambda _: ([], []))
    monkeypatch.setattr(
        screen.Catalog,
        "resolve",
        lambda _, t: (
            {
                "map_name": t.arena,
                "map_sha256": t.map_id,
                "race": t.race,
                "replay_sha256": game.origin,
                "pid": int(t.key[0]),
            },
            b"map",
        ),
    )
    monkeypatch.setattr(Originals, "opponent", staticmethod(compiled))
    monkeypatch.setattr(screen, "cache_file", lambda name: None)
    monkeypatch.setattr(screen, "locate", lambda: None)
    monkeypatch.setattr(screen, "map_bytes", lambda name: b"built-in map")
    monkeypatch.setattr(screen, "documents", lambda: tmp_path)
    monkeypatch.setattr(screen, "ensure_idle", lambda: None)
    monkeypatch.setattr(screen.Worker, "start", lambda self: None)
    monkeypatch.setattr(replay_match, "check", lambda *_: None)
    win = Window(service, False)
    win.guide.enable(False)
    win.show_play()
    win.resize(1024, 755)
    win.show()
    win.timer.stop()
    page = win.play
    finished(app, page)
    page.replay_tab.click()
    app.processEvents()
    try:
        yield page
    finally:
        if page.worker:
            page.stop()
            page.finished()
        win.shutdown()
        win.close()
        win.deleteLater()
        app.processEvents()


def click_replay(page):
    view = page.replay.list.list
    rect = view.visualRect(view.rows.index(0))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())


def labeled(side, label):
    # Legacy curated cards have an explicit strategy independent of ticket.style.
    card = side.card.model_copy(update={"frames": None, "tag": label})
    recording = side.recording.model_copy(update={"card": card})
    return replace(side, card=card, recording=recording, tag=card.badge)


@pytest.mark.parametrize("badge", ["Macro", "Timing", "All-in", "Standard", "Pressure"])
def test_strategy_uses_the_recorded_participant_and_keeps_production(monkeypatch, badge):
    first, other = example().sides
    bot = labeled(other, badge)
    first = labeled(first, "Pressure" if badge != "Pressure" else "Standard")
    originals = Originals(Mock())
    local = LocalGame(Replay((first, bot)), Mock())
    originals.cache[bot.origin] = local
    monkeypatch.setattr(replay_match, "check", lambda *_: None)
    production = {"production": "recorded"}
    monkeypatch.setattr("companion.opponents.strategy.compile_strategy", lambda *_: production)
    style = "Standard" if badge == "Pressure" else "Pressure"
    plan = {"style": style, "pid": bot.pid, "race": bot.race, "replay_sha256": bot.origin}
    spec = replay_match.ReplayMatch(plan, b"map")
    ticket = replace(compiled(bot, 300), style=style)
    prepared = Opening.prepared(ticket, (bot.origin, bot.pid))
    for selected in (bot, prepared, replace(bot, card=None)):
        match = originals.strategy(selected, Mock(), spec)
        assert match.opening_only is (badge == "Pressure")
        assert match.continuation is production
        assert match.plan == plan and selected.tag in (badge, style)
    assert not spec.opening_only
    originals.cache.clear()
    originals.for_side = Mock(side_effect=MissingReplay(bot, "missing"))
    assert originals.strategy(bot, Mock(), spec).opening_only is (badge == "Pressure")
    assert not originals.strategy(prepared, Mock(), spec).opening_only
    custom = replace(spec, plan={**plan, "custom": True})
    assert originals.strategy(bot, Mock(), custom) is custom


def test_pressure_scope_is_visible_and_clears_after_switch(play, app):
    click_replay(play)
    finished(app, play)
    bot = labeled(play.state.match.bot, "Pressure")
    play.state.match.bot = bot
    play.matchup()
    assert play.panel.verification.text() == "Experimental · Opening only"
    assert "No early raid" in play.panel.verification.toolTip()
    assert f"{bot.player} · Pressure opening only" in play.panel.watch.toolTip()
    play.state.match.bot = labeled(bot, "All-in")
    play.matchup()
    assert play.panel.verification.text() == "Experimental"
    assert "No early raid" not in play.panel.verification.toolTip()


def test_custom_map_guide_tracks_side_switch_and_clears_on_failure(app, play, monkeypatch):
    image = QImage(128, 128, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.black)
    info = MapPreview(image, 128, 128, 2, 0, "100")
    leg = (Leg(100, ((10.5, 10.5), (110.5, 10.5))),)
    routes = Routes((0, 0, 128, 128), leg, leg, leg, leg)
    custom = Mock(return_value=(info, routes))
    monkeypatch.setattr(play.map_reader, "read", custom)
    monkeypatch.setattr(screen, "render", lambda _: info)
    click_replay(play)
    finished(app, play)
    assert play.panel.terrain.guide is None
    custom.assert_not_called()
    play.replay.customize.click()
    finished(app, play)
    guide = play.panel.terrain.guide
    assert guide.isVisible() and play.ready and "Marine" in guide.toolTip()
    before = replace(play.state.match)
    play.panel.expansions.click()
    assert "SCV" in guide.note and play.state.match == before
    play.custom.swap.click()
    finished(app, play)
    assert "Drone" in guide.note and play.ready
    custom.side_effect = ValueError("No map thumbnail")
    play.refresh_map()
    finished(app, play)
    assert play.panel.size_note.text() == "No preview"
    assert not guide.isVisible() and not play.panel.terrain.toolTip()
    assert play.ready and play.start_button.isEnabled()


@pytest.mark.parametrize("custom, swap", [(False, False), (True, False), (True, True)])
def test_watch_uses_both_recordings_without_running_the_hud_or_changing_a_selection(
    app, play, service, custom, swap, monkeypatch
):
    click_replay(play)
    finished(app, play)
    play.play_as(1)
    finished(app, play)
    if custom:
        play.replay.customize.click()
        finished(app, play)
        if swap:
            play.custom.swap.click()
            finished(app, play)
    left, right = ("Second", "First") if custom and not swap else ("First", "Second")
    expected = (5, 2) if custom and not swap else (2, 5)
    selection = replace(play.state.match)
    before = (service.selected, service.active, service.presets.model_dump_json())
    assert play.panel.watch.isEnabled() and play.ready
    gate = Gate()
    calls = []

    def fake(first, second, folder, progress, cancelled, *, record_only, feed, on_clock):
        assert not first.use_hotkeys and not second.use_hotkeys
        assert (first.plan["pid"], second.plan["pid"]) == expected
        assert first.data == second.data == b"map"
        assert not cancelled()
        assert feed is not None
        feed.pid = 482
        feed.bounds = (0, 0, 144, 144)
        progress("Watching match")
        calls.append(record_only)
        assert gate.wait(4)
        return watch.Result(folder / "test.SC2Replay", 1, 362)

    save = Mock(return_value="f" * 64)
    focus = Mock(return_value=True)
    monkeypatch.setattr(spectate, "show_game", focus)
    monkeypatch.setattr(play.host, "isActiveWindow", lambda: True)
    monkeypatch.setattr(Originals, "strategy", lambda self, side, tickets, spec: spec)
    monkeypatch.setattr(watch, "run", fake)
    monkeypatch.setattr(spectate, "keep_match", save)
    monkeypatch.setattr(play.host, "show_tickets", Mock())
    try:
        play.panel.watch.click()
        assert not play.busy and not calls
        assert play.spectator.live.isVisible() and play.spectator.record.isVisible()
        assert play.spectator.live.text() == "Watch live in SC2"
        assert left in play.spectator.note.text()
        play.spectator.dismiss.click()
        assert play.spectator.isHidden() and not play.busy
        play.panel.watch.click()
        play.spectator.live.click()
        wait_for(app, lambda: not play.busy or play.battlefield.isVisible())
        assert play.busy and calls == [False]
        assert play.coach.isHidden() and play.hud.sample is None and service.playing_offline
        assert not play.tabs.isEnabled() and not play.overlay.isEnabled()
        assert play.battlefield.isVisible() and play.battlefield.timer.isActive()
        assert tuple(s.player for s in play.battlefield.camera.sides) == (left, right)
        focus.assert_called_once_with(482)
        assert play.spectator.focus.isVisible()
        play.spectator.focus.click()
        assert focus.call_count == 2 and focus.call_args.args == (482,)
        assert not play.replay.isVisible() and not play.custom.isVisible()
        play.battlefield.more.click()
        assert play.battlefield.camera.zoom > 1
        play.battlefield.fit.click()
        assert play.battlefield.camera.zoom == 1
        play.launch()
        play.launch_watch()
        assert calls == [False]
    finally:
        gate.set()
        wait_for(app, lambda: not play.busy)
    assert not play.battlefield.timer.isActive() and play.battlefield.isHidden()
    assert play.keys.isVisible() and play.overlay.isVisible() and play.tabs.isVisible()
    assert f"{left} won" in play.spectator.note.text()
    assert play.spectator.focus.isHidden() and play.state.match == selection
    assert play.spectator.review.isVisible() and not service.playing_offline
    assert play.panel.watch.isEnabled() and play.start_button.isEnabled()
    assert before == (service.selected, service.active, service.presets.model_dump_json())
    save.assert_called_once()
    assert save.call_args.args[0] is service.practice_history
    play.spectator.review.click()
    play.host.show_tickets.assert_called_once_with(True, replays=True, key="f" * 64, history=True)


def test_recording_is_an_explicit_new_match_after_map_failure(play, app, monkeypatch):
    click_replay(play)
    finished(app, play)
    attempts = []
    gate = Gate()

    def fake(first, second, folder, progress, cancelled, *, record_only, feed, on_clock):
        attempts.append((folder, record_only))
        if not record_only:
            raise watch.ObserverUnavailable("No display.")
        progress("Recording match")
        on_clock(135, 4.62)
        assert feed is None
        assert gate.wait(4)
        assert cancelled()
        return watch.Result(folder / "test.SC2Replay", None, 18, stopped=True)

    monkeypatch.setattr(Originals, "strategy", lambda self, side, tickets, spec: spec)
    monkeypatch.setattr(watch, "run", fake)
    monkeypatch.setattr(spectate, "keep_match", Mock(side_effect=ValueError("No final score")))
    play.launch_watch(record_only=True)
    assert not play.busy
    play.panel.watch.click()
    play.spectator.live.click()
    wait_for(app, lambda: not play.busy)
    assert play.spectator.record.isVisible()
    assert len(attempts) == 1 and not attempts[0][1]
    assert play.start_button.isEnabled() and "No display" in play.spectator.note.text()
    try:
        play.spectator.record.click()
        wait_for(app, lambda: not play.busy or play.stage == "Recording match")
        assert attempts[0][0] != attempts[1][0] and attempts[1][1]
        assert play.spectator.title.text() == "Recording only"
        wait_for(app, lambda: "4.6×" in play.spectator.note.text())
        assert play.battlefield.isHidden() and play.spectator.focus.isHidden()
        assert "2:15" in play.spectator.note.text() and "hidden" in play.spectator.note.text()
        play.spectator.stop.click()
        assert not play.spectator.stop.isEnabled()
    finally:
        gate.set()
        wait_for(app, lambda: not play.busy)
    assert play.spectator.title.text() == "Match stopped"
    assert play.spectator.files.isVisible() and play.spectator.review.isHidden()
    assert "No final score" in play.spectator.note.toolTip()
    assert not play.spectator.record.isVisible()
    play.play_as(1)
    finished(app, play)
    assert play.spectator.isHidden()


def test_unsupported_second_bot_does_not_disable_playing_yourself(play, app, monkeypatch):
    click_replay(play)
    finished(app, play)
    opening = play.state.match.human
    monkeypatch.setattr(play.originals, "opponent", Mock(side_effect=ValueError("No producer")))
    monkeypatch.setattr(watch, "run", Mock(side_effect=AssertionError))
    play.panel.watch.click()
    play.spectator.live.click()
    wait_for(app, lambda: not play.busy)
    assert "No producer" in play.spectator.note.text()
    assert opening.player in play.spectator.note.text()
    assert play.spectator.record.isHidden() and play.start_button.isEnabled()
    watch.run.assert_not_called()
    play.replay.customize.click()
    finished(app, play)
    play.builtin.click()
    finished(app, play)
    assert play.panel.watch.isHidden()


def test_saved_replay_roles_tooltip_customize_and_independent_setup(
    play, app, service, monkeypatch
):
    page = play
    saved = service.selected, service.active, service.revision, service.presets.model_dump_json()
    assert page.replay.list.source.currentText() == "Library"
    assert not page.roster.saved and len(page.roster.saved_games) == 1
    assert page.library.source.currentText() == "Library"
    assert page.enemies.source.currentText() == "All openings"
    page.replay.list.search.setText("first vs second")
    assert page.replay.list.list.rows.rowCount() == 1
    click_replay(page)
    finished(app, page)
    left, right = page.replay.sides
    assert (
        page.ready
        and left.play.isChecked()
        and (left.player.text(), right.player.text()) == ("First", "Second")
    )
    assert page.match_spec().human == "Terran" and page.match_spec().plan["pid"] == 5
    info = page.panel.info
    assert info.toolTip() == (
        "A custom bot designed to reproduce Second’s opening from this replay. "
        "After the opening, it continues playing on its own."
    )
    show = Mock()
    monkeypatch.setattr(QToolTip, "showText", show)
    info.setFocus(Qt.FocusReason.TabFocusReason)
    app.processEvents()
    assert show.call_args.args[1] == info.toolTip()
    right.play.click()
    finished(app, page)
    assert (left.player.text(), right.player.text()) == ("First", "Second")
    assert right.play.isChecked() and not left.play.isChecked()
    assert "First’s opening" in info.toolTip() and "Second’s" not in info.toolTip()
    assert page.state.match.map_id == example().map_id and not page.map_mode.isVisible()
    assert page.match_spec().plan["pid"] == 2 and page.match_spec().human == "Zerg"
    assert ("Hatchery", 2) in page.hud.targets
    page.panel.duration.end.setTime(QTime(0, 4, 3))
    page.panel.duration.end.editingFinished.emit()
    finished(app, page)
    assert page.ticket.duration == 243 and "5:00" in left.production.text()
    page.replay.customize.click()
    finished(app, page)
    assert page.ready and page.custom_tab.isChecked() and page.replays.isChecked()
    assert page.map_mode.currentData() == example().map_id
    assert page.state.custom == page.state.replay and page.state.custom is not page.state.replay
    assert page.state.custom.seconds == 243 and page.replays.toolTip() == info.toolTip()
    page.library.search.setText("first")
    page.enemies.search.setText("second")
    page.library.race.setCurrentText("Zerg")
    page.enemies.style_filter.setCurrentText("Pressure")
    page.custom.swap.click()
    finished(app, page)
    assert page.state.match.human.player == "First" and page.state.match.bot.player == "Second"
    assert page.library.search.text() == "first" and page.enemies.search.text() == "second"
    assert (
        page.library.race.currentText() == "Zerg"
        and page.enemies.style_filter.currentText() == "Pressure"
    )
    page.builtin.click()
    page.race.setCurrentText("Protoss")
    page.level.setCurrentIndex(2)
    spec = page.match_spec()
    assert spec.opponent == "Protoss" and spec.human == "Terran"
    page.replays.click()
    finished(app, page)
    assert page.ticket.player == "Second"
    page.builtin.click()
    assert spec == page.match_spec()
    page.replay_tab.click()
    finished(app, page)
    assert page.state.match.human.player == "Second" and page.state.match.seconds == 243
    assert page.replay.list.search.text() == "first vs second"
    assert saved == (
        service.selected,
        service.active,
        service.revision,
        service.presets.model_dump_json(),
    )


@pytest.mark.parametrize("custom", [False, True])
def test_practice_prepares_only_the_selected_opponent_on_the_game_worker(
    app, play, monkeypatch, custom
):
    click_replay(play)
    finished(app, play)
    if custom:
        play.replay.customize.click()
        finished(app, play)
    bot = play.state.match.bot
    loaded = object()
    resolve = Mock(return_value=SimpleNamespace(loaded=loaded))
    compile_profile = Mock(return_value={"pid": bot.pid})
    monkeypatch.setattr(play.originals, "for_side", resolve)
    monkeypatch.setattr("companion.opponents.strategy.compile_strategy", compile_profile)
    play.start_button.click()
    # The fixture prevents QThread.start. Nothing expensive ran on the UI.
    resolve.assert_not_called()
    spec = play.worker.spec
    assert spec.plan["pid"] == bot.pid and spec.continuation is None
    prepared = play.worker.prepare(spec)
    resolve.assert_called_once_with(bot, play.provider)
    compile_profile.assert_called_once_with(loaded, spec.plan)
    assert prepared == replace(spec, continuation={"pid": bot.pid})
    assert prepared.plan is spec.plan and spec.continuation is None
    # A cached, prepared opening remains playable if its source was removed.
    resolve.side_effect = MissingReplay(bot, "Source missing")
    assert play.worker.prepare(spec) is spec
    compile_profile.assert_called_once()


def test_session_overlay_restart_and_review_preserve_zerg_and_target_loops(play, app, monkeypatch):
    click_replay(play)
    play.replay.sides[1].play.click()
    finished(app, play)
    play.start_button.click()
    assert play.worker.spec.human == "Zerg"
    assert not play.tabs.isEnabled() and play.worker.targets == {"Hatchery"}
    play.accept(
        1, 0, monotonic(), Sample(1301, 55, 0, 19, 22, 16, (Event(1301, "Hatchery", 2, "started"),))
    )
    key = play.row_keys["Hatchery", 2]
    assert play.differences[key].text() == "+10.0s"
    assert play.host.overlay.build is play.hud.build and play.hud.build.player == "Second"
    monkeypatch.setattr(hud, "game_area", lambda pid: QRect(0, 0, 1920, 1080))
    play.host.service.settings.macro_enabled = True
    play.hud.update(Sample(6720, 50, 0, 19, 22, 16, ()), 1.0)
    assert not play.hud.paint(1.0) and not play.host.macro.isVisible()
    assert play.host.service.settings.macro_enabled
    play.retry()
    assert play.worker.retry_requested.is_set() and play.differences[key].text() == "—"
    play.accept(
        2, 0, monotonic(), Sample(1077, 45, 0, 16, 22, 14, (Event(1077, "Hatchery", 2, "started"),))
    )
    assert play.differences[key].text() == "0.0s"
    play.stop()
    play.finished()
    assert play.coach.isVisible() and play.results.isVisible() and play.again.isEnabled()
    play.results.click()
    assert play.replay.isVisible() and play.replay.sides[1].play.isChecked()
    play.results.click()
    play.again.click()
    assert play.worker.spec.human == "Zerg" and play.worker.spec.plan["pid"] == 2


def test_stale_success_and_failure_cannot_restore_an_old_player(play, app, monkeypatch):
    entered, release = Gate(), Gate()
    seen = []

    def slow(side, seconds, *args):
        seen.append((side.player, seconds))
        if len(seen) == 1:
            entered.set()
            assert release.wait(5)
            raise ShorterOpening("Stale suggestion", 123)
        return compiled(side, seconds)

    monkeypatch.setattr(play.originals, "opponent", slow)
    click_replay(play)
    try:
        wait_for(app, entered.is_set)
        play.duration_changed(170)
        play.replay.sides[1].play.click()
        assert not play.ready and not play.start_button.isEnabled()
    finally:
        release.set()
    finished(app, play)
    assert seen == [("Second", 300), ("First", 300)]
    assert play.ready and play.ticket.player == "First"
    assert not play.error and not play.shorten_button.isVisible() and play.shorter is None
    play.duration_changed(400)
    play.custom_tab.click()
    finished(app, play)
    assert play.state.against_ai and play.ticket is None and not play.error


@pytest.mark.parametrize("custom", [True, False])
def test_unavailable_opponent_keeps_human_and_offers_explicit_ai_recovery(
    play, app, monkeypatch, custom
):
    click_replay(play)
    finished(app, play)
    if custom:
        play.replay.customize.click()
        finished(app, play)
    human = play.state.match.human
    bot = play.state.match.bot
    monkeypatch.setattr(
        play.originals,
        "opponent",
        Mock(side_effect=UnsupportedOpening("Cannot verify production.")),
    )
    play.configure()
    finished(app, play)
    assert not play.ready and not play.start_button.isEnabled()
    assert play.use_ai.isVisible() and not play.find_replay.isVisible()
    assert not play.find_map.isVisible() and not play.check_button.isVisible()
    assert play.panel.terrain.isAncestorOf(play.notice)
    assert "Cannot verify production" in play.start_button.accessibleDescription()
    play.indexed(None, "Background index refresh failed.")
    assert play.use_ai.isVisible() and play.problem.text() == "Cannot verify production."
    assert play.state.match.bot == bot and not play.state.against_ai
    play.use_ai.click()
    finished(app, play)
    assert play.state.against_ai and play.state.match.human == human and play.ready
    assert not play.notice.isVisible() and not play.panel.terrain.feedback.count()
    assert not play.start_button.accessibleDescription()


def test_missing_bot_runtime_can_fall_back_without_changing_the_human(play, app, monkeypatch):
    monkeypatch.setattr(
        replay_match, "check", Mock(side_effect=RuntimeError("Practice runtime is missing."))
    )
    click_replay(play)
    finished(app, play)
    human = play.state.match.human
    assert not play.ready and play.use_ai.isVisible()
    assert play.issue_title.text() == "Companion Bot unavailable"
    assert not play.find_map.isVisible() and not play.find_replay.isVisible()
    play.use_ai.click()
    finished(app, play)
    assert play.ready and play.state.against_ai and play.state.match.human == human


def test_ladder_map_removed_after_preview_blocks_launch_and_can_retry(play, app, monkeypatch):
    play.custom_tab.click()
    play.builtin.click()
    finished(app, play)
    assert play.ready
    human = play.state.match.human
    monkeypatch.setattr(screen, "map_bytes", Mock(side_effect=ValueError("Gone")))
    play.start_button.click()
    assert not play.worker and not play.ready and play.check_button.isVisible()
    assert play.arena.currentText() in play.problem.text()
    assert "local SC2 cache" in play.problem.text()
    assert not play.find_map.isVisible() and not play.find_replay.isVisible()
    assert play.panel.terrain.isAncestorOf(play.notice)
    monkeypatch.setattr(screen, "map_bytes", lambda *_: b"recovered")
    play.check_button.click()
    finished(app, play)
    assert play.ready and not play.error and not play.notice.isVisible()
    assert play.state.match.human == human and not play.start_button.toolTip()


def test_custom_tickets_grow_with_logical_resolution_and_restore_at_compact_size(play, app):
    click_replay(play)
    finished(app, play)
    play.replay.customize.click()
    finished(app, play)
    selected = play.state.custom.human, play.state.custom.bot
    sizes = []
    for width, height in ((1440, 900), (2560, 1440), (3840, 2160), (1020, 742)):
        play.host.resize(width, height)
        app.processEvents()
        assert play.ready and (play.state.custom.human, play.state.custom.bot) == selected
        assert play.custom.you.height() == play.custom.enemy.height()
        assert play.start_button.isVisible() and play.start_button.isEnabled()
        sizes.append((play.custom.width(), play.you.army.height(), play.library.list.scale))
    for initial, qhd, uhd, small in zip(*sizes, strict=True):
        assert small <= initial < qhd < uhd


def test_start_failure_unlocks_controls_and_keeps_roles(play, app, monkeypatch):
    click_replay(play)
    finished(app, play)
    human = play.state.match.human
    monkeypatch.setattr(screen.Worker, "start", Mock(side_effect=RuntimeError("SC2 unavailable")))
    play.start_button.click()
    app.processEvents()
    assert not play.worker and not play.host.service.playing_offline
    assert play.problem.text() == "SC2 unavailable"
    assert play.check_button.isVisible() and play.replay_tab.isEnabled()
    assert play.state.match.human == human and play.host.maps_tab.isEnabled()


def test_shorter_requires_acceptance_and_keeps_production_time(play, app, monkeypatch):
    def limited(side, seconds, *args):
        if seconds > 210:
            raise ShorterOpening("A late action cannot be reproduced.", 210)
        return compiled(side, seconds)

    monkeypatch.setattr(play.originals, "opponent", limited)
    click_replay(play)
    finished(app, play)
    assert not play.ready and play.ticket is None
    assert play.shorten_button.isVisible() and play.shorten_button.text() == "Shorten to 3:30"
    assert play.state.match.seconds == 300 and play.panel.duration.end.text() == "5:00"
    play.shorten_button.click()
    finished(app, play)
    assert play.ready and play.ticket.duration == 210 and play.panel.duration.end.text() == "3:30"
    assert "5:00" in play.replay.sides[1].production.text()


def test_locating_a_missing_source_and_rejecting_another_game(
    play, app, monkeypatch, replay_picker
):
    missing = example().sides[1]
    opened = []

    def locate(source, expected, event):
        assert expected == missing.origin and event == missing.event
        opened.append(source)
        if len(opened) == 1:
            raise ValueError("This file is a different replay.")
        return LocalGame(example(), Mock())

    def unavailable(side, seconds, *args):
        if len(opened) < 2:
            raise MissingReplay(side, "Original game unavailable.")
        return compiled(side, seconds)

    monkeypatch.setattr(play.originals, "opponent", unavailable)
    monkeypatch.setattr(play.originals, "open", locate)
    click_replay(play)
    finished(app, play)
    assert not play.ready and play.find_replay.isVisible()
    picker, replay = replay_picker
    for name in ("wrong", "right"):
        path = replay.with_stem(name)
        picker.return_value = (str(path), "")
        play.find_replay.click()
        assert picker.call_args.args[1:3] == ("Locate the original replay", str(replay.parent))
        finished(app, play)
        if name == "wrong":
            assert not play.ready and play.find_replay.isVisible() and not play.direct
    assert play.ready and play.match_spec().plan["pid"] == missing.pid
    assert play.replay.list.source.currentText() == "Library"


def test_recheck_blocks_changed_participant_map_or_duration(play, app, monkeypatch):
    click_replay(play)
    finished(app, play)
    current = play.ticket
    for changed in (replace(current, duration=220), replace(current, map_id="d" * 64)):
        play.ticket = changed
        with pytest.raises(ValueError):
            play.match_spec()
    play.ticket = current
    monkeypatch.setattr(
        play.catalog, "resolve", lambda _: ({"pid": 2, "replay_sha256": example().origin}, b"map")
    )
    play.start_button.click()
    assert play.worker is None and not play.ready and "another replay participant" in play.error


def test_coaching_uses_only_recorded_starts_not_inferred_completion_times():
    opening = side(2, "Self", "Protoss", "Zerg")
    steps = (
        Step(frame=200, name="Pylon", action="Build", supply=14, sample=200),
        Step(frame=500, name="Gateway", action="Build", supply=16, sample=410),
        Step(frame=1300, name="Nexus", action="Build"),
        Step(frame=1700, name="Warp Gate", action="Upgrade"),
        Step(frame=3000, name="Gateway", action="Build", count=2),
        Step(frame=7100, name="Assimilator", action="Build"),
    )
    record = opening.recording.model_copy(update={"steps": steps})
    build = coaching_build(opening.recorded(record))
    _, targets = selected_targets(build)
    assert list(targets) == [
        ("Pylon", 1),
        ("Gateway", 1),
        ("Nexus", 2),
        ("Gateway", 2),
        ("Gateway", 3),
    ]
    assert targets["Pylon", 1][0].supply == 14 and targets["Gateway", 1][0].supply is None
    assert targets["Gateway", 3][1] == 3000


def test_all_nine_pairs_reach_the_driver_with_independent_human_targets(play, app):
    page = play
    page.custom_tab.click()
    page.replays.click()
    for human_race in HOME_BASE:
        for bot_race in HOME_BASE:
            human = side(2, "Self", human_race, bot_race, origin="c" * 64)
            other = side(5, "Opponent", bot_race, human_race)
            page.state.custom = Match(human, other, "b" * 64, 300)
            page.configure()
            finished(app, page)
            assert page.ready, page.error
            page.start_button.click()
            assert page.worker.spec.human == human_race
            assert page.worker.spec.plan["race"] == bot_race
            assert page.hud.build.origin == human.origin
            assert page.hud.targets[HOME_BASE[human_race], 2][1] == 1077
            assert page.worker.targets == {HOME_BASE[human_race]}
            page.stop()
            page.finished()
    assert not page.host.service.playing_offline


def test_missing_dropped_file_explains_how_to_retry_without_showing_paths(
    play, app, tmp_path, monkeypatch, replay_picker
):
    click_replay(play)
    finished(app, play)
    play.host.resize(1020, 742)
    play.host.set_text_size(120)
    app.processEvents()
    play.read_file(tmp_path / "moved.SC2Replay")
    finished(app, play)
    assert play.replace_replay.isVisible() and not play.find_map.isVisible()
    assert "moved or was removed" in play.problem.text()
    assert str(tmp_path) not in play.problem.text()
    for text in (play.issue_title, play.problem):
        assert text.height() >= text.heightForWidth(text.width())
    local = LocalGame(example(), Mock())
    monkeypatch.setattr(play.originals, "open", Mock(return_value=local))
    picker, replay = replay_picker
    picker.return_value = (str(replay), "")
    play.replace_replay.click()
    assert picker.call_args.args[2] == str(replay.parent)
    finished(app, play)
    assert play.ready and not play.error and not play.notice.isVisible()


def test_direct_file_does_not_save_or_override_sources_and_can_be_reselected(
    play, app, replay_picker, monkeypatch
):
    game = example()
    local = LocalGame(game, Mock())
    picker, path = replay_picker
    opening = Mock(return_value=local)
    monkeypatch.setattr(play.originals, "open", opening)
    picker.return_value = (str(path), "")
    play.replay.open_file.click()
    assert picker.call_args.args[1:3] == ("Open replay", str(path.parent))
    assert not play.start_button.isEnabled() and play.replay.empty.isVisible()
    finished(app, play)
    opening.assert_called_once_with(path, "", "")
    assert play.ready and play.state.game.origin == game.origin
    assert play.replay.list.source.currentText() == "All replays"
    assert play.direct == {game.origin: game} and not play.roster.saved
    assert len(play.replay.list.list.entries) == 1
    play.replay.sides[1].play.click()
    finished(app, play)
    opening.side_effect = ValueError("Both players need a verified 12-worker start.")
    play.replay.open_file.click()
    finished(app, play)
    assert not play.ready and "12-worker" in play.error
    assert play.replace_replay.isVisible() and not play.check_button.isVisible()
    assert not play.find_replay.isVisible()
    click_replay(play)
    finished(app, play)
    assert play.ready and play.match_spec().human == "Zerg"


def test_invalid_map_file_is_not_accepted_and_cannot_switch_the_replay_map(
    play, app, tmp_path, monkeypatch, replay_picker
):
    seen = []

    def with_map(side, seconds, map_file, tickets):
        seen.append(map_file)
        if not map_file:
            raise MapUnavailable("The original map is missing.")
        if map_file.name == "wrong.s2ma":
            raise MapUnavailable("That file isn't the map edition in this replay.")
        return compiled(side, seconds)

    monkeypatch.setattr(play.originals, "opponent", with_map)
    click_replay(play)
    finished(app, play)
    assert not play.ready and play.find_map.isVisible()
    picker, _ = replay_picker
    for name in ("wrong", "right"):
        path = tmp_path / (name + ".s2ma")
        picker.return_value = (str(path), "")
        play.find_map.click()
        assert picker.call_args.args[1:3] == ("Original map edition", "")
        finished(app, play)
        if name == "wrong":
            assert not play.ready and play.find_map.isVisible()
    assert play.ready and play.ticket.map_id == example().map_id
    assert seen == [None, tmp_path / "wrong.s2ma", tmp_path / "right.s2ma"]


def test_failure_after_map_verification_does_not_request_the_map_again(
    play, app, monkeypatch, tmp_path
):
    click_replay(play)
    finished(app, play)
    monkeypatch.setattr(
        play.originals, "opponent", Mock(side_effect=ValueError("No compatible production steps."))
    )
    play.configure(map_file=tmp_path / "correct.s2ma")
    finished(app, play)
    assert not play.ready and not play.find_map.isVisible()
    assert play.problem.text() == "No compatible production steps."


def test_cached_cutoffs_share_one_participant_choice_and_two_seats():
    a, b = example().sides
    short, standard, other = (
        compiled(a, 180),
        replace(compiled(a, 300), key="7" * 64),
        compiled(b, 300),
    )
    tickets = {t.key: t for t in (short, standard, other)}
    identities = {t.key: (a.origin, b.pid if t == other else a.pid) for t in tickets.values()}
    saved, players, opponents, games = Roster().merged({}, tickets, identities, {}, False)
    assert not saved
    assert list(players) == list(opponents) == [a.identity, b.identity]
    assert opponents[a.identity].ticket == standard
    assert games[a.origin].sides == tuple(players.values())
    assert games[a.origin].map_id == standard.map_id


def test_legacy_replay_requires_independent_evidence_for_both_sides(service):
    build = service.get(service.selected).model_copy(deep=True)
    a = example().sides[0]
    build = build.model_copy(update={"origin": a.origin, "source": "Replay", "track": None})
    assert not Roster().merged({1: build}, {}, {}, {}, False)[0]
    # A cached identity left over from an expired proof is not evidence.
    legacy = SimpleNamespace(source="Replay", track=SimpleNamespace(pid=a.pid), origin=a.origin)
    old = {compiled(a, 300).key: (a.origin, a.pid)}
    assert not Roster().merged({1: legacy}, {}, old, {}, False)[0]


def test_library_comparison_without_saving_or_changing_roles(play, app, service, monkeypatch):
    from test_browsing import game

    from companion.browsing.match_data import Match as Preview
    from companion.replay_timeline import build_timelines

    browser = play.host.browsing
    initial = service.selected, service.active, service.revision, browser.reference, browser.race
    click_replay(play)
    play.replay.sides[1].play.click()
    finished(app, play)
    play.duration_changed(179)
    finished(app, play)
    match = replace(play.state.replay)
    play.roster.saved_games.clear()
    service.replays.cards.return_value = []
    data = game()
    local = example()
    view = Preview(
        tuple(s.recording for s in local.sides),
        build_timelines(data.tracker_events, origin=local.origin, players=(2, 5), end=data.frames),
    )
    monkeypatch.setattr(play.originals, "preview", lambda *_: view)
    play.replay.library.click()
    wait_for(
        app,
        lambda: True in play.host.collections and play.host.collections[True].details.isVisible(),
    )
    library = play.host.collections[True]
    assert play.host.library_tab.isChecked() and play.isHidden()
    assert library.details.comparison.match is view
    assert library.details.command.text() == "Save replay" and not library.side.list.count()
    assert not library.details.more.isVisible() and not library.members
    library.details.comparison.axis.setValue(11000)
    play.host.play_tab.click()
    finished(app, play)
    assert play.isVisible() and play.replay.isVisible() and play.state.replay == match
    assert not play.roster.saved and play.match_spec().human == "Zerg"
    assert initial == (
        service.selected,
        service.active,
        service.revision,
        browser.reference,
        browser.race,
    )


def test_openings_scroll_independently_while_both_slots_stay_fixed(play, app):
    click_replay(play)
    finished(app, play)
    play.replay.customize.click()
    finished(app, play)
    game = example()
    for i in range(20):
        data = side(2, f"Extra{i:02}", "Protoss", "Terran", origin=f"{i:064x}")
        play.roster.openings[data.identity] = data
    play.bind_lists()
    play.library.source.setCurrentIndex(1)
    play.library.race.setCurrentText("Protoss")
    app.processEvents()
    left, right = play.library.list, play.enemies.list
    first, second = left.verticalScrollBar(), right.verticalScrollBar()
    assert first.isVisible() and second.isVisible() and first.maximum() > 0
    before = play.you.geometry(), play.enemy.geometry(), play.library.search.geometry()
    first.setValue(first.maximum())
    app.processEvents()
    assert second.value() == 0
    second.setValue(2 * right.item_height)
    app.processEvents()
    assert second.value() > 0 and first.value() == first.maximum()
    assert play.state.match.human.identity == game.sides[0].identity
    assert play.state.match.bot.identity == game.sides[1].identity
    assert before == (play.you.geometry(), play.enemy.geometry(), play.library.search.geometry())
    # Choose the last opening without moving the other tray or disturbing its filters.
    current = second.value()
    row = left.rows.index(left.rows.rowCount() - 1)
    key = row.data(Qt.ItemDataRole.UserRole)
    QTest.mouseClick(left.viewport(), Qt.MouseButton.LeftButton, pos=left.visualRect(row).center())
    finished(app, play)
    assert play.state.match.human.key == key and play.match_spec().human == "Protoss"
    assert second.value() == current and play.state.match.bot.identity == game.sides[1].identity
    play.library.search.setText("Extra01")
    assert first.value() == 0 and second.value() == current and left.rows.rowCount() == 1


def test_partial_or_unavailable_browse_index_does_not_replace_direct_replay_sources():
    game = example()
    store = Mock(spec=["library", "page"])
    store.library.return_value = [game.sides[0].card]
    store.page.side_effect = ValueError("An index migration is in progress")
    roster = ReadOnlyTickets(store).read()
    assert roster.issue and not roster.saved
    saved, players, bots, games = roster.merged({}, {}, {}, {game.origin: game}, False)
    assert not saved and games[game.origin] == game
    assert set(players) == set(bots) == {s.identity for s in game.sides}


def test_mixed_sides_or_an_unknown_length_without_a_horizon_are_not_usable():
    a, b = example().sides
    with pytest.raises(ValueError, match="matchup"):
        Replay((a, Opening.shared(b.card.model_copy(update={"team": a.card.team}))))
    with pytest.raises(ValueError, match="matchup"):
        Replay((a, Opening.shared(b.card.model_copy(update={"matchup": "ZvP"}))))
    with pytest.raises(ValueError, match="no opening"):
        Opening.shared(a.card.model_copy(update={"frames": None, "end": 0}))
    early = Opening.shared(a.card.model_copy(update={"frames": None, "end": 2240}))
    assert early.duration == early.maximum == 100


def test_a_map_change_cannot_bypass_missing_human_timing_data(play, app):
    click_replay(play)
    finished(app, play)
    play.replay.customize.click()
    finished(app, play)
    assert play.ready
    invalid = side(6, "Unknown", "Protoss", "Zerg", origin="9" * 64)
    invalid = invalid.recorded(invalid.recording.model_copy(update={"steps": ()}))
    play.state.custom.human = invalid
    play.configure()
    finished(app, play)
    assert not play.ready and not play.start_button.isEnabled() and "construction" in play.error
    play.change_map(example().map_id)
    finished(app, play)
    assert not play.ready and not play.custom.panel.random.isEnabled()
    with pytest.raises(ValueError):
        play.match_spec()
    play.state.custom.human = example().sides[0]
    play.configure()
    finished(app, play)
    assert play.ready and play.match_spec().human == "Terran"


def test_saved_original_is_loaded_lazily_and_reused_for_both_sides(monkeypatch):
    game = example()
    archive = replay_archive(game)
    archive.original.return_value = b"archived replay"
    provider = ReadOnlyTickets(archive=archive)
    replay = provider.read().saved_games[game.origin]
    archive.original.assert_not_called()
    originals = Originals(Mock())
    loaded = SimpleNamespace(digest=game.origin)
    inspect = Mock(return_value=loaded)
    monkeypatch.setattr("companion.play.roster.sources.inspect", inspect)
    monkeypatch.setattr("companion.play.roster.recorded_game", lambda *args: game)
    for side in replay.sides:
        assert originals.for_side(side, provider).loaded is loaded
    archive.original.assert_called_once_with(game.origin)
    inspect.assert_called_once_with(b"archived replay")
    assert not originals.files


def test_indexed_original_is_verified_and_a_bad_match_is_never_cached(monkeypatch):
    from companion.play import shared

    game = example()
    store = Mock()
    provider = ReadOnlyTickets(store, archive=replay_archive(game))
    resolver = Mock(return_value=b"other replay")
    monkeypatch.setattr(shared.index, "original", resolver, raising=False)
    monkeypatch.setattr(
        "companion.play.roster.sources.inspect", lambda data: SimpleNamespace(digest="0" * 64)
    )
    originals = Originals(Mock())
    with pytest.raises(MissingReplay, match="different replay"):
        originals.for_side(game.sides[1], provider)
    resolver.assert_called_once_with(store, game.origin)
    assert not originals.files and not originals.cache
    store.publish.assert_not_called()
    store.save.assert_not_called()


def test_invalid_recording_does_not_offer_to_relocate_an_existing_file(monkeypatch):
    game = example()
    archive = replay_archive(game)
    archive.original.return_value = b"existing, invalid recording"
    reader = Originals(Mock())
    monkeypatch.setattr(
        "companion.play.roster.sources.inspect",
        Mock(side_effect=ValueError("Both players need a verified 12-worker start.")),
    )
    result = reader.prepare(*game.sides, 300, ReadOnlyTickets(archive=archive), None, paired=True)
    assert "12-worker" in result.error and result.missing is None and not result.retry_map
    assert not result.ticket and not reader.cache


def test_index_failure_preserves_a_saved_replay_without_individual_openings():
    game = example()
    store = Mock(spec=["library"])
    store.library.side_effect = ValueError("unreadable index")
    provider = ReadOnlyTickets(store, archive=replay_archive(game))
    roster = provider.read()
    assert roster.issue and not roster.saved
    assert list(roster.saved_games) == [game.origin]
    assert set(roster.openings) == {s.identity for s in game.sides}
    assert [provider.detail(s).recording for s in roster.games[game.origin].sides] == [
        s.recording for s in game.sides
    ]


def test_open_in_library_requests_the_saved_hash_without_saving_openings(play, app, monkeypatch):
    show = Mock()
    monkeypatch.setattr(play.host, "show_tickets", show, raising=False)
    click_replay(play)
    finished(app, play)
    play.replay.sides[1].play.click()
    finished(app, play)
    before = replace(play.state.replay)
    play.replay.library.click()
    show.assert_called_once_with(True, replays=True, key=example().origin)
    assert not play.roster.saved and play.state.replay == before


def test_unsaved_preview_is_local_and_late_results_do_not_navigate(play, app, monkeypatch):
    show = Mock()
    monkeypatch.setattr(play.host, "show_tickets", show, raising=False)
    click_replay(play)
    finished(app, play)
    play.roster.saved_games.clear()
    book = SimpleNamespace(origin=play.state.game.origin)
    started, release = Gate(), Gate()

    def preview(side, tickets):
        assert side.identity == example().sides[0].identity
        started.set()
        assert release.wait(5)
        return book

    monkeypatch.setattr(play.originals, "preview", preview)
    play.replay.library.click()
    try:
        wait_for(app, started.is_set)
        assert not play.replay.library.isEnabled()
        play.replay.sides[1].play.click()
    finally:
        release.set()
    finished(app, play)
    show.assert_not_called()
    assert play.replay.library.isEnabled()
    play.replay.library.click()
    finished(app, play)
    show.assert_called_once_with(True, replays=True, key=book.origin, preview=book)
    assert play.match_spec().human == "Zerg"
    assert not play.roster.saved_games and not play.roster.saved


def test_replay_search_and_scroll_keep_selection_on_the_correct_page(play, app):
    from companion.replay_store import PAGE_SIZE

    tray = play.replay.list
    pair = {}
    for i in range(PAGE_SIZE + 2):
        origin = f"{i:064x}"
        pair[origin] = Replay(
            (
                side(1, f"Blue{i:03}", "Terran", "Zerg", origin=origin),
                side(2, f"Red{i:03}", "Zerg", "Terran", origin=origin),
            )
        )
    tray.bind(pair, pair, play.art)
    app.processEvents()
    assert tray.list.rows.rowCount() == PAGE_SIZE
    assert tray.list.verticalScrollBar().maximum() > 0
    tray.list.verticalScrollBar().setValue(147)
    tray.select(next(reversed(pair)))
    app.processEvents()
    assert tray.page == 1 and tray.list.rows.rowCount() == 2
    assert tray.list.currentIndex().data(Qt.ItemDataRole.UserRole) == next(reversed(pair))
    assert tray.prev.isEnabled() and not tray.next.isEnabled()
    tray.prev.click()
    assert tray.page == 0 and tray.list.verticalScrollBar().value() == 0
    tray.search.setText("red002 vs blue002")
    assert tray.list.rows.rowCount() == 1
    assert tray.list.rows.index(0).data(Qt.ItemDataRole.UserRole) == f"{2:064x}"
    assert not tray.prev.isVisible() and not tray.next.isVisible()


def test_saved_replay_can_open_before_the_opponent_finishes_preparing(play, app, monkeypatch):
    show = Mock()
    monkeypatch.setattr(play.host, "show_tickets", show, raising=False)
    started, release = Gate(), Gate()
    load = play.provider.archive.load

    def slow_load(origin):
        started.set()
        assert release.wait(5)
        return load.return_value

    load.side_effect = slow_load
    try:
        click_replay(play)
        wait_for(app, started.is_set)
        assert not play.ready and not play.start_button.isEnabled()
        assert all(not side.recording for side in play.state.game.sides)
        assert play.replay.library.isEnabled()
        play.replay.library.click()
        show.assert_called_once_with(True, replays=True, key=example().origin)
    finally:
        release.set()
    finished(app, play)
    assert play.ready and play.state.match.human.pid == 2


def test_partial_index_does_not_make_an_unpaired_participant_playable():
    store = Mock(spec=["library", "page"])
    store.library.return_value = []
    first = example().sides[0]

    def page(race, *, offset):
        rows = [first.card] if race == first.race else []
        return SimpleNamespace(rows=rows, matches=len(rows))

    store.page.side_effect = page
    roster = ReadOnlyTickets(store).read()
    assert not roster.games and not roster.openings and not roster.saved
    assert roster.merged({}, {}, {}, {}, False) == ({}, {}, {}, {})


@pytest.mark.parametrize("pid,workers", [(2, 8), (2, 11), (2, 13), (2, None), (5, 12)])
def test_old_practice_import_cannot_contradict_verified_race_or_start(pid, workers):
    game = example()
    roster = Roster(openings={s.identity: s for s in game.sides})
    track = SimpleNamespace(pid=pid, units={} if workers is None else {"SCV": ([0] * workers, [])})
    legacy = SimpleNamespace(source="Replay", track=track, origin=game.origin)
    saved, players, _, _ = roster.merged({1: legacy}, {}, {}, {}, False)
    assert not saved and set(players) == {s.identity for s in game.sides}
