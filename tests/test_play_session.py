"""Two Play entry points share replay identities without editing the saved selections."""

from dataclasses import replace
from threading import Event as Gate
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QRect, Qt, QTime
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolTip

from companion.browsing.openings import Card, Recording, Step
from companion.browsing.store import BrowseStore
from companion.opponents.sources import ShorterOpening
from companion.opponents.tickets import Ticket
from companion.opponents.tracker import FPS
from companion.play import hud, map_mode, replay_match, screen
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


def test_replay_needs_two_distinct_players_in_same_game():
    a, b = example().sides
    for other in (a, replace(b, origin="b" * 64), replace(b, arena="different")):
        with pytest.raises(ValueError):
            Replay((a, other))


def test_library_and_replay_membership_are_independent(tmp_path, monkeypatch):
    store = BrowseStore(tmp_path)
    game = example()
    store.publish([(game.origin, "local", "", tuple(s.recording for s in game.sides))], 1)
    provider = ReadOnlyTickets(store)
    roster = provider.read()
    assert len(roster.openings) == 2 and list(roster.games) == [game.origin]
    assert not roster.saved_games and not roster.saved
    monkeypatch.setattr(provider, "saved_replays", lambda: (game,))
    roster = provider.read()
    assert roster.saved_games[game.origin] == game and not roster.saved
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
                    page.map_mode.work,
                    page.map_mode.scan,
                )
            )
        ),
    )


def compiled(side, seconds, map_file=None):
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
    provider = ReadOnlyTickets(saved_replays=lambda: (game,))
    monkeypatch.setattr(ReadOnlyTickets, "from_browser", lambda _: provider)
    monkeypatch.setattr(map_mode, "editions", lambda *_: ())
    monkeypatch.setattr(screen.Catalog, "list", lambda _: ([], []))
    monkeypatch.setattr(
        screen.Catalog,
        "resolve",
        lambda _, t: (
            {
                "map_name": t.arena,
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
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=rect.center())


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
    info.setFocus(Qt.TabFocusReason)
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


def test_locating_a_missing_source_and_rejecting_another_game(play, app, monkeypatch, tmp_path):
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
    for name in ("wrong", "right"):
        path = tmp_path / (name + ".SC2Replay")
        monkeypatch.setattr(
            screen.QFileDialog, "getOpenFileName", lambda *_, path=path: (str(path), "")
        )
        play.find_replay.click()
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


def test_direct_file_does_not_save_or_override_sources_and_can_be_reselected(
    play, app, tmp_path, monkeypatch
):
    game = example()
    local = LocalGame(game, Mock())
    path = tmp_path / "direct.SC2Replay"
    opening = Mock(return_value=local)
    monkeypatch.setattr(play.originals, "open", opening)
    monkeypatch.setattr(screen.QFileDialog, "getOpenFileName", lambda *_: (str(path), ""))
    play.replay.open_file.click()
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
    click_replay(play)
    finished(app, play)
    assert play.ready and play.match_spec().human == "Zerg"


def test_invalid_map_file_is_not_accepted_and_cannot_switch_the_replay_map(
    play, app, tmp_path, monkeypatch
):
    seen = []

    def with_map(side, seconds, map_file):
        seen.append(map_file)
        if not map_file:
            raise ValueError("Exact map unavailable. Select the original .SC2Map or .s2ma file.")
        if map_file.name == "wrong.s2ma":
            raise ValueError("That file isn't the map edition in this replay.")
        return compiled(side, seconds)

    monkeypatch.setattr(play.originals, "opponent", with_map)
    click_replay(play)
    finished(app, play)
    assert not play.ready and play.find_map.isVisible()
    for name in ("wrong", "right"):
        path = tmp_path / (name + ".s2ma")
        monkeypatch.setattr(
            screen.QFileDialog, "getOpenFileName", lambda *_, path=path: (str(path), "")
        )
        play.find_map.click()
        finished(app, play)
        if name == "wrong":
            assert not play.ready and play.find_map.isVisible()
    assert play.ready and play.ticket.map_id == example().map_id
    assert seen == [None, tmp_path / "wrong.s2ma", tmp_path / "right.s2ma"]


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


def test_library_link_opens_exact_replay_without_saving_or_changing_roles(play, app, service):
    browser = play.host.browsing
    initial = service.selected, service.active, service.revision, browser.reference, browser.race
    click_replay(play)
    play.replay.sides[1].play.click()
    finished(app, play)
    play.duration_changed(179)
    finished(app, play)
    match = replace(play.state.replay)
    play.replay.library.click()
    app.processEvents()
    dialog = play.host.findChild(screen.LibraryReplay)
    assert dialog.isVisible() and play.host.library_tab.isChecked() and play.isHidden()
    preview = dialog.reference.preview
    assert preview.recording.card.id == match.human.identity
    assert not dialog.reference.favorite.isVisible() and not dialog.reference.options.isVisible()
    preview.track.setValue(1243)
    dialog.players[0].click()
    assert preview.recording.card.id == match.bot.identity and preview.track.value() == 1243
    dialog.back.click()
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
    key = row.data(Qt.UserRole)
    QTest.mouseClick(left.viewport(), Qt.LeftButton, pos=left.visualRect(row).center())
    finished(app, play)
    assert play.state.match.human.key == key and play.match_spec().human == "Protoss"
    assert second.value() == current and play.state.match.bot.identity == game.sides[1].identity
    play.library.search.setText("Extra01")
    assert first.value() == 0 and second.value() == current and left.rows.rowCount() == 1


def test_partial_or_unavailable_browse_index_does_not_replace_direct_replay_sources():
    game = example()
    store = Mock()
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
