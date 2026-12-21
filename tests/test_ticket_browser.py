"""Navigation and persistence across the match, player and practice surfaces."""

import os
from hashlib import sha256
from itertools import combinations
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from test_attack_stream import order
from test_browsing import event, game
from test_browsing_ui import opened, pair, practice_state
from test_discovery import sample

from companion import sc2_paths
from companion.browsing import extract, index, match_data
from companion.browsing.benchmarks import benchmark, short_title
from companion.browsing.comparison import Comparison, Position
from companion.browsing.details import resolve
from companion.browsing.icons import BrowseArt
from companion.browsing.openings import matches_players, versus
from companion.browsing.practice import candidates
from companion.browsing.replay_controls import CombatTrack
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import Deck, Filters
from companion.imports import replay_path
from companion.maps import DEFAULT, LADDER_MAPS
from companion.planning.reference import GAME5_HASH
from companion.replay_store import PAGE_SIZE
from companion.service import Service
from companion.timeline import Pack


def until(app, predicate):
    deadline = monotonic() + 8
    while not predicate() and monotonic() < deadline:
        app.processEvents()
        sleep(0.007)
    assert predicate()


def selected(app, w, saved, key):
    def ready():
        page = w.collections.get(saved)
        return (
            page
            and page.isVisible()
            and page.ready
            and page.selected
            and page.selected.key == key
            and page.stack.currentWidget() == page.details
            and page.details.item.key == key
            and not page.waiting
        )

    until(app, ready)
    return w.collections[saved]


@pytest.fixture
def local_game(tmp_path, monkeypatch):
    replay = game(
        events=[
            event("UnitInitEvent", 125, 1000, 2, "Barracks"),
            event("UnitDoneEvent", 512, 1000, 2, "Barracks"),
            event("UnitBornEvent", 660, 1001, 2, "Marine"),
            event("UnitBornEvent", 660, 1002, 5, "Zergling"),
        ]
    )
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    path = tmp_path / "local.SC2Replay"
    raw = b"MPQ two players"
    path.write_bytes(raw)
    return path, sha256(raw).hexdigest()


def test_map_upgrade_ticks_identify_player_and_seek_without_snapping_the_middle(app, monkeypatch):
    replay = game(
        events=[
            event("UpgradeCompleteEvent", 4012, pid=2, upgrade_type_name="Stimpack"),
            event("UpgradeCompleteEvent", 4012, pid=2, upgrade_type_name="ShieldWall"),
            event("UpgradeCompleteEvent", 4014, pid=5, upgrade_type_name="ZerglingMovementSpeed"),
        ]
    )
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    match = match_data.decode(b"MPQ synthetic map research")
    track = CombatTrack()
    track.bind(match, ("blue", "red"))
    track.show()
    try:
        for width in (410, 1030):
            track.resize(width, 38)
            app.processEvents()
            x = round(track.x_at(4012))
            for y, frame, text in ((4, 4012, "Stimpack"), (33, 4014, "Metabolic Boost")):
                pos = QPoint(x, y)
                QTest.mouseMove(track, pos)
                assert text in track.toolTip()
                assert ("Combat Shield" in track.toolTip()) == (y == 4)
                QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=pos)
                assert track.value() == frame
            QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=QPoint(x, 19))
            assert track.value() == track.frame_at(x)
    finally:
        track.close()


def test_upgrade_icons_seek_exact_completions_in_crowded_and_zoomed_lanes(
    app, tmp_path, monkeypatch
):
    replay = game(
        "Terran",
        "Protoss",
        events=[
            event("UnitInitEvent", 6719, 1000, 2, "Barracks"),
            event("UnitDoneEvent", 7040, 1000, 2, "Barracks"),
            event("UpgradeCompleteEvent", 6720, pid=2, upgrade_type_name="Stimpack"),
            event("UpgradeCompleteEvent", 6720, pid=2, upgrade_type_name="ShieldWall"),
            event(
                "UpgradeCompleteEvent", 6721, pid=2, upgrade_type_name="TerranInfantryWeaponsLevel1"
            ),
            event("UpgradeCompleteEvent", 11000, pid=5, upgrade_type_name="BlinkTech"),
        ],
    )
    replay.game_events = [order(4032, "ResearchStimpack", name="BasicCommandEvent")]
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    match = match_data.decode(b"MPQ synthetic research")
    panel = Comparison(tmp_path)
    axis = panel.axis
    panel.resize(940, 720)
    panel.show()
    try:
        pack = Pack("")
        panel.load(match, {race: BrowseArt(pack, race) for race in ("Terran", "Protoss")})
        for minutes in (0, 2, 4):
            axis.setValue(6720)
            panel.set_zoom(minutes)
            app.processEvents()
            axis.grab()
            icons = [(r, tip, at) for r, tip, at in axis.hits if at is not None]
            assert len(icons) == (4 if minutes else 5)
            assert all(not a[0].intersects(b[0]) for a, b in combinations(icons, 2))
            for rect, tip, frame in icons:
                assert axis.rect().contains(rect)
                assert ("Started" in tip) == (frame == 6719)
                assert ("Upgrade ready" in tip) == (frame != 6719)
                QTest.mouseMove(axis, rect.center())
                assert axis.toolTip() == tip
                QTest.mouseClick(axis, Qt.MouseButton.LeftButton, pos=rect.center())
                assert axis.value() == frame and all(p.frame == frame for p in panel.live)
            assert any(
                "Stimpack" in tip and "Ordered 3:00" in tip and "Upgrade ready 5:00" in tip
                for _, tip, _ in icons
            )
            assert all("Ordered" not in tip for _, tip, _ in icons if "Stimpack" not in tip)
            assert any("Infantry Weapons Level 1" in tip for _, tip, _ in icons)
            assert any("Blink" in tip for _, tip, _ in icons) == (minutes == 0)
        # A drag starting on an icon must still scrub freely.
        start = next(r.center() for r, tip, _ in icons if "Stimpack" in tip)
        end = axis.tracks()[0].topRight()
        QTest.mousePress(axis, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(axis, end)
        QTest.mouseRelease(axis, Qt.MouseButton.LeftButton, pos=end)
        assert axis.value() == axis.start + axis.span
    finally:
        panel.close()


def test_deck_per_match_per_player_and_both_orientations(service):
    store = BrowseStore(service.folder)
    games = [pair(i, "ZvT") for i in range(PAGE_SIZE + 1)]
    games.extend((pair(500, "PvP"), pair(501, "ZvZ")))
    store.publish(games, index.REVISION)
    deck = Deck.read(store, service.replays, {}, saved=False)
    assert len(deck.replays) == len(games) and len(deck.openings) == 2 * len(games)
    for matchup in "TvZ", "ZvT":
        f = Filters(query="River vs. Moon · queen", matchup=matchup)
        result = deck.search(f, replays=True, focus=games[PAGE_SIZE][0])
        assert result.offset == PAGE_SIZE and result.matches == PAGE_SIZE + 1
        assert len(result.rows) == 1 and len(result.rows[0].sides) == 2
        assert all(side.race in ("Terran", "Zerg") for side in result.rows[0].sides)
    for race, opponent, pid in (("Terran", "Zerg", 2), ("Zerg", "Terran", 1)):
        f = Filters(race=race, opponent=opponent)
        result = deck.search(f, replays=False)
        assert result.matches == PAGE_SIZE + 1 and all(i.card.pid == pid for i in result.rows)
    for race in "Protoss", "Zerg":
        mirror = deck.search(Filters(race=race, opponent=race), replays=False)
        assert [t.card.pid for t in mirror.rows] == [1, 2]
        assert mirror.rows[0].key != mirror.rows[1].key
        assert len(deck.search(Filters(matchup=race[0] + "v" + race[0]), replays=True).rows) == 1
    assert not deck.search(Filters(race="Zerg", opponent="Protoss"), replays=False).matches
    assert not Deck.read(store, service.replays, {}, saved=True).openings
    c = deck.openings[0].card
    assert benchmark(c).counts == c.army and benchmark(c).label == "Produced by"
    assert benchmark(c).frame == min(6720, c.end)
    assert "move-out" in benchmark(c).hint
    assert short_title(c) == c.name


def test_versus_search_uses_names_not_units_and_includes_aliases():
    c = pair(1)[3][0].card.model_copy(
        update={
            "player": "ByuN",
            "opponent": "SKillous",
            "aliases": ("PlayerTwo",),
            "name": "Dark Shrine",
        }
    )
    assert not matches_players(c, versus("ByuN vs Dark"))
    assert matches_players(c, versus("PlayerTwo vs. ByuN · early probe"))
    assert matches_players(c, versus("ByuN vs SKillous"))
    assert matches_players(c, versus("Dark Shrine"))


@pytest.mark.parametrize(
    "value", ["[]", '{"sort":"unknown"}', '{"query":7}', '{"scroll":-1}', "garbled"]
)
def test_malformed_desktop_preferences_reset_just_the_tab(value):
    assert Filters.read(value) == Filters()
    f = Filters(race="Terran", opponent="Zerg", query="Hello", videos=True)
    assert Filters.read(f.dump()) == f


def test_event_filter_lists_available_tournaments_newest_first_on_both_tabs(app, service):
    games = []
    for i, key in enumerate(("local", "ewc24", "hangzhou26", "wcs16", "hsc28", "hsc26", "ewc24")):
        origin, _, _, sides = pair(i, "TvP")
        # A partial collection may have no match dates for an event.
        records = []
        for side in sides:
            card = side.card.model_copy(update={"event": key, "played": ""})
            records.append(side.model_copy(update={"card": card}))
        games.append((origin, key, "", records))
    BrowseStore(service.folder).publish(games, index.REVISION)
    with opened(app, service) as w:
        page = w.show_tickets(False, replays=True)
        until(app, lambda: page.ready)
        picker = page.side.event
        expected = ["", "hsc28", "hangzhou26", "hsc26", "ewc24", "wcs16", "local"]
        assert [picker.itemData(i) for i in range(picker.count())] == expected
        picker.setCurrentIndex(picker.findData("ewc24"))
        assert page.side.list.count() == 2
        page.side.openings.click()
        assert [picker.itemData(i) for i in range(picker.count())] == expected
        assert picker.currentText() == "All events"
        page.side.matches.click()
        assert picker.currentData() == "ewc24"


def test_discover_tabs_keep_distinct_filters_and_follow_player_ids(app, service, local_game):
    path, origin = local_game
    store = BrowseStore(service.folder)
    match_data.import_file(store, path)
    store.publish([pair(19, "TvT"), pair(20, "ZvZ")], index.REVISION)
    before = practice_state(service)
    with opened(app, service) as w:
        w.scan_replays = False
        w.discover_tab.click()
        page = w.collections[False]
        until(app, lambda: page.ready)
        side = page.side
        side.matchup.setCurrentText("TvZ")
        side.query.setText("Beta vs Alpha")
        until(app, lambda: not side.timer.isActive())
        selected(app, w, False, origin)
        assert side.list.count() == 1
        side.openings.click()
        side.opening.setCurrentText("Terran")
        side.opponent.setCurrentText("Zerg")
        assert not side.query.text()
        selected(app, w, False, origin + ":2")
        assert side.list.count() == 1 and page.details.preview.production_tab.isChecked()
        side.matches.click()
        selected(app, w, False, origin)
        assert side.query.text() == "Beta vs Alpha" and side.matchup.currentText() == "TvZ"
        side.openings.click()
        selected(app, w, False, origin + ":2")
        assert side.opening.currentText() == "Terran" and side.opponent.currentText() == "Zerg"
        side.opponent.setCurrentText("Protoss")
        assert not page.selected and page.retry.text() == "Clear filters"
        page.retry.click()
        assert side.list.count() == 6
        w.library_tab.click()
        saved = w.collections[True]
        until(app, lambda: saved.ready)
        assert saved.side.list.count() == 0
        saved.side.matches.click()
        assert saved.retry.text() == "Discover replays"
        saved.retry.click()
        selected(app, w, False, origin)
        assert practice_state(service) == before


def test_open_save_archive_reopen_and_remove_are_independent(app, service, local_game, monkeypatch):
    path, origin = local_game
    raw = path.read_bytes()
    before = practice_state(service)
    with opened(app, service) as w:
        w.scan_replays = False
        w.import_build(str(path))
        page = selected(app, w, False, origin)
        d = page.details
        assert not service.replays.cards()
        assert d.comparison.axis.minutes == 0 and not d.preview.isVisible()
        d.comparison.axis.setValue(5200)
        d.comparison.set_zoom(2)
        d.comparison.forward.click()
        axis = d.comparison.axis
        QTest.keyClick(axis, Qt.Key.Key_Left)
        pos = axis.position()
        assert pos.minutes == 2 and pos.cursor < 5200
        assert [panel.frame for panel in d.comparison.live] == [pos.cursor] * 2
        d.comparison.cards[1].click()
        selected(app, w, False, origin + ":5")
        assert (
            d.preview.production_tab.isChecked() and d.preview.stock_label.text() == "Units alive"
        )
        d.preview.order_tab.click()
        assert d.preview.stack.currentIndex() == 1
        d.command.click()
        lib = selected(app, w, True, origin + ":5")
        assert not service.replays.contains(origin)
        assert lib.side.plan.isVisible()
        assert not lib.side.use.isEnabled()  # This synthetic side only recorded a unit birth.
        assert lib.details.preview.stack.currentIndex() == 0
        lib.details.favorite.click()
        until(app, lambda: lib.details.favorite.text() == "★" and not lib.jobs.tasks)
        lib.details.back.click()
        selected(app, w, False, origin)
        assert axis.position() == pos
        d.command.click()
        selected(app, w, True, origin)
        assert service.replays.original(origin) == raw
        assert lib.details.comparison.axis.position() == pos
        lib.details.comparison.set_zoom(4)
        lib.details.comparison.axis.setValue(6700)
        updated = lib.details.comparison.axis.position()
        w.discover_tab.click()
        selected(app, w, False, origin)
        assert axis.position() == updated
        axis.setValue(7134)
        updated = axis.position()
        d.command.click()
        selected(app, w, True, origin)
        assert lib.details.comparison.axis.position() == updated
        assert not lib.store.library("Terran")
        assert lib.store.library("Zerg")[0].favorite
        lib.details.comparison.cards[0].click()
        selected(app, w, False, origin + ":2")
        d.command.click()
        selected(app, w, True, origin + ":2")
        assert lib.side.plan.isVisible()
        assert practice_state(service) == before
    path.rename(path.with_suffix(".moved"))
    with opened(app, service) as w:
        w.scan_replays = False
        w.show_tickets(True, replays=True, key=origin)
        lib = selected(app, w, True, origin)
        assert lib.details.data.match.end == 12000
        assert len(lib.members) == 3
        monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
        lib.remove()
        until(app, lambda: lib.selected is None and not lib.jobs.tasks)
        assert not service.replays.contains(origin)
        assert len(lib.members) == 2
        lib.side.openings.click()
        until(app, lambda: lib.selected and lib.stack.currentWidget() == lib.details)
        assert (
            lib.details.preview.timeline and lib.details.preview.stock_label.text() == "Units alive"
        )
        assert not lib.details.notice.isVisible()
        assert practice_state(service) == before


def test_review_picker_follows_latest_practice_replay(app, service, local_game, monkeypatch):
    path, origin = local_game
    root = path.parent / "Redirected Documents" / "StarCraft II"
    monkeypatch.setattr(sc2_paths, "documents", lambda: root)
    picker = Mock(return_value=("", ""))
    monkeypatch.setattr("PySide6.QtWidgets.QFileDialog.getOpenFileName", picker)
    with opened(app, service) as w:
        page = w.show_tickets(True, history=True)
        until(app, lambda: page.ready and page.retry.isVisible())
        assert page.retry.text() == "Review a replay"
        page.retry.click()
        picker.assert_called_once_with(w, "Review practice game", "", "SC2 replay (*.SC2Replay)")
        assert page.history and not page.selected

        shared = root / "Replays" / "Multiplayer"
        account = root / "Accounts" / "123" / "2-S2-1-456" / "Replays" / "Multiplayer"
        for folder in (account, shared):
            folder.mkdir(parents=True)
        older = shared / "old.SC2Replay"
        older.touch()
        os.utime(older, (1000, 1000))
        latest = path.rename(account / "game.sc2replay")
        (shared / "unrelated.txt").touch()
        (shared / "folder.SC2Replay").mkdir()
        page.retry.click()
        assert picker.call_args.args[2] == str(account)

        latest = latest.rename(shared / latest.name)
        picker.return_value = (str(latest), "")
        w.import_button.click()
        assert picker.call_args.args[2] == str(shared)
        history = selected(app, w, True, origin)
        assert history.history and history.details.data.match.practice
        assert not service.practice_history.cards()

        w.discover_tab.click()
        picker.return_value = ("", "")
        w.import_button.click()
        assert picker.call_args.args[1:3] == ("Open replay", str(shared))


def test_bad_file_and_lost_source_do_not_save_a_partial_replay(
    app, service, local_game, replay_picker
):
    path, origin = local_game
    store = BrowseStore(service.folder)
    with pytest.raises(ValueError, match="different replay"):
        match_data.import_file(store, path, expected="0" * 64)
    assert not store.counts()
    with opened(app, service) as w:
        w.scan_replays = False
        w.import_build(str(path))
        page = selected(app, w, False, origin)
        path.write_bytes(b"changed")
        page.details.command.click()
        until(app, lambda: page.details.locate.isVisible())
        picker, replay = replay_picker
        page.details.locate.click()
        assert picker.call_args.args[1:3] == ("Locate the original replay", str(replay.parent))
        assert not service.replays.contains(origin)
        assert page.details.command.isEnabled() and page.details.command.text() == "Retry save"
        assert len(service.builds) == 1
        deck = Deck.read(store, service.replays, {}, saved=False)
        result = resolve(store, service.replays, deck.openings[0], saved=False)
        assert result.warning and result.timeline is None and result.recording


def test_only_latest_async_selection_can_replace_details(app, service, local_game, monkeypatch):
    from companion.browsing import collection

    path, origin = local_game
    store = BrowseStore(service.folder)
    match_data.import_file(store, path)
    entered, release, finished = Event(), Event(), Event()
    original = collection.resolve

    def slow(*args, **kwargs):
        if args[2].key.endswith(":2"):
            entered.set()
            release.wait(5)
            finished.set()
            raise ValueError("Stale result")
        return original(*args, **kwargs)

    monkeypatch.setattr(collection, "resolve", slow)
    with opened(app, service) as w:
        w.scan_replays = False
        p = w.show_tickets(False, replays=False, key=origin + ":2")
        try:
            until(app, entered.is_set)
            p.side.list.setCurrentRow(1)
            selected(app, w, False, origin + ":5")
        finally:
            release.set()
        until(app, finished.is_set)
        QTest.qWait(15)
        assert p.details.item.key == origin + ":5" and p.details.isVisible()


def test_matchup_promotion_does_not_change_default_overrides_or_selection(service):
    first = service.selected
    second = service.save(
        service.get(first).model_copy(update={"name": "Second choice"}), select_saved=False
    )
    before = (service.selected, service.active)
    cfg = service.presets.model_copy(deep=True)
    cfg.replace(DEFAULT, "TvZ", [second])
    cfg.replace(DEFAULT, "TvP", [second])
    cfg.replace(LADDER_MAPS[0], "TvZ", [second])
    service.set_presets(cfg)
    service.promote_matchup(first, "TvZ")
    service.promote_matchup(first, "TvZ")
    assert service.presets.entries(DEFAULT, "TvZ") == [first]
    assert service.presets.entries(DEFAULT, "TvP") == [second]
    assert service.presets.entries(LADDER_MAPS[0], "TvZ") == [second]
    assert (service.selected, service.active) == before
    with pytest.raises(ValueError):
        service.promote_matchup(first, "TvP")


@pytest.mark.parametrize("assignment", ["linked", "saved", "unrelated", "empty"])
def test_saved_opening_game_plan_action(app, service, monkeypatch, assignment):
    origin, _, _, (opening, _) = pair(17, "TvZ")
    key = opening.card.id
    BrowseStore(service.folder).save(key, recording=opening)
    service.refresh_plan_library()
    # Two Build Cards point to this side. Only the second is the chosen default.
    build = sample(origin)
    first = service.save(build, select_saved=False)
    second = service.save(build.model_copy(update={"name": "Second copy"}), select_saved=False)
    choices = {"linked": [second], "saved": [key], "unrelated": [service.selected], "empty": []}
    cfg = service.presets.model_copy(deep=True)
    cfg.replace(DEFAULT, "TvZ", choices[assignment])
    cfg.replace(LADDER_MAPS[0], "TvZ", [first])
    service.set_presets(cfg)
    assigned = assignment in ("linked", "saved")
    expected = second if assignment == "linked" else key
    check_game_plan_action(app, service, monkeypatch, opening.card, expected, assigned=assigned)
    assert service.presets.entries(LADDER_MAPS[0], "TvZ") == [first]


@pytest.mark.parametrize("edited", [False, True], ids=["reviewed", "edited"])
@pytest.mark.parametrize(
    "official",
    [
        pytest.param(False, id="synthetic"),
        pytest.param(
            True,
            id="game5",
            marks=pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional Game 5"),
        ),
    ],
)
def test_reviewed_and_recorded_game_plan_action(app, service, monkeypatch, official, edited):
    if official:
        path = Path(os.environ["SC2_TEST_REPLAY"])
        opening = match_data.decode(path.read_bytes(), expected=GAME5_HASH).pair[0]
        build = replay_path(path)[0]
    else:
        # Match the starter's reviewed identity without requiring a replay file.
        _, _, _, (opening, _) = pair(int(GAME5_HASH, 16), "TvZ")
        build = sample(GAME5_HASH)
    card = opening.card
    BrowseStore(service.folder).save(card.id, recording=opening)
    service.refresh_plan_library()
    if edited:
        build.cues[0].at += 1
    recorded = service.save(build, select_saved=False)
    assert (service.selected, recorded) == (1, 2)
    if edited:
        service.promote_matchup(recorded, "TvZ")
    else:
        assert candidates(service, card) == [recorded]
    assert service.presets.entries(DEFAULT, "TvZ") == ([2] if edited else [1])
    expected = card.id if edited else 1
    origins = check_game_plan_action(app, service, monkeypatch, card, expected, assigned=not edited)
    assert origins[recorded] == ("" if edited else card.id)


def check_game_plan_action(app, service, monkeypatch, card, expected, *, assigned):
    key = card.id
    promote = Mock(wraps=service.promote_matchup)
    monkeypatch.setattr(service, "promote_matchup", promote)
    with opened(app, service) as window:
        window.show_tickets(True, replays=False, key=key)
        lib = selected(app, window, True, key)
        button = lib.side.use
        assert button.isVisible() and button.isEnabled()
        assert button.text() == (
            "Open Game Plan  →" if assigned else f"Use {card.player} for TvZ  →"
        )
        button.click()
        until(app, lambda: window.maps and window.maps.isVisible())
        if assigned:
            promote.assert_not_called()
        else:
            promote.assert_called_once_with(key, "TvZ")
        assert window.maps.strategy.selected == (DEFAULT, "TvZ", expected)
        origins = {k: item.origin for k, item in window.maps.records.items()}
        assert origins[expected] == key
        assert service.presets.entries(DEFAULT, "TvZ") == [expected]

    reopened = Service(service.folder / "library.sqlite")
    try:
        assert reopened.presets.entries(DEFAULT, "TvZ") == [expected]
        assert reopened.presets == service.presets
    finally:
        reopened.engine.dispose()
    return origins


@pytest.mark.parametrize("change", ["cue", "first", "assigned"])
def test_stale_saved_opening_game_plan_action(app, service, monkeypatch, change):
    origin, _, _, (opening, _) = pair(18, "TvZ")
    key = opening.card.id
    BrowseStore(service.folder).save(key, recording=opening)
    service.refresh_plan_library()
    build = sample(origin)
    recorded = service.save(build, select_saved=False)
    if change != "assigned":
        service.promote_matchup(recorded, "TvZ")

    with opened(app, service) as window:
        window.show_tickets(True, replays=False, key=key)
        lib = selected(app, window, True, key)
        button = lib.side.use
        use, show = "Use Moon for TvZ  →", "Open Game Plan  →"
        assert button.isVisible() and button.isEnabled()
        assert button.text() == (use if change == "assigned" else show)
        if change == "cue":
            build.cues[0].at += 1
            service.patch(recorded, {"cues": build.model_dump(mode="json")["cues"]})
        else:
            # The first choice can change even when both actions say Open.
            service.promote_matchup(key, "TvZ")
        before = practice_state(service)
        promote = Mock(wraps=service.promote_matchup)
        monkeypatch.setattr(service, "promote_matchup", promote)
        button.click()
        promote.assert_not_called()
        assert practice_state(service) == before
        assert lib.isVisible() and lib.selected.key == key and lib.details.isVisible()
        assert not window.maps or not window.maps.isVisible()
        assert button.isEnabled() and button.text() == (use if change == "cue" else show)
        first = recorded if change == "cue" else key
        assert lib.side.current.toolTip() == service.target(first).name

        button.click()
        until(app, lambda: window.maps and window.maps.isVisible())
        if change == "cue":
            promote.assert_called_once_with(key, "TvZ")
        else:
            promote.assert_not_called()
        assert window.maps.race == "Terran"
        assert window.maps.strategy.selected == (DEFAULT, "TvZ", key)
        assert service.presets.entries(DEFAULT, "TvZ") == [key]


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional user-owned Game 5 reference")
def test_game5_full_window_real_import_both_sides_and_game_plan(app, service):
    path = Path(os.environ["SC2_TEST_REPLAY"])
    assert sha256(path.read_bytes()).hexdigest() == GAME5_HASH
    before = practice_state(service)
    with opened(app, service) as w:
        w.scan_replays = False
        w.guide.enable(False)
        w.resize(1440, 900)
        w.import_build(str(path))
        page = selected(app, w, False, GAME5_HASH)
        d = page.details
        assert d.comparison.axis.position() == Position(8615)
        assert len(d.videos.controls) >= 2 and "ByuN" in d.title.text()
        d.comparison.axis.setValue(9184)
        one, two = d.comparison.live
        assert next(u for u in one.snapshot.units if u.kind == "Marine").lost == 6
        assert next(u for u in two.snapshot.units if u.kind == "Zergling").lost == 17
        # Both views use the exact order loop. The original training goal stays separate.
        for pid, at in ((2, 8615), (1, 8383)):
            assert benchmark(d.comparison.cards[pid - 1].recording, replay=True).frame == at
            d.comparison.cards[pid - 1].click()
            selected(app, w, False, f"{GAME5_HASH}:{pid}")
            assert d.preview.track.value() == at
            d.command.click()
            lib = selected(app, w, True, f"{GAME5_HASH}:{pid}")
            assert lib.details.preview.timeline.id == lib.selected.key
            assert lib.details.preview.track.value() == at
            assert lib.side.plan.isVisible()
            assert practice_state(service) == before
            if pid == 2:
                lib.details.back.click()
                selected(app, w, False, GAME5_HASH)
                assert d.comparison.axis.value() == 9184
        w.set_text_size(120)
        w.resize(1020, 742)
        QTest.qWait(10)
        assert service.presets.entries(DEFAULT, "TvZ") == [service.selected]
        assert lib.side.use.isVisible() and lib.side.use.isEnabled()
        assert lib.side.use.text() == "Open Game Plan  →"
        lib.side.use.click()
        until(app, lambda: w.maps and w.maps.isVisible())
        assert w.maps.strategy.selected == (DEFAULT, "TvZ", service.selected)
        assert service.presets.entries(DEFAULT, "TvZ") == [service.selected]
        assert w.maps.records[service.selected].origin == GAME5_HASH + ":1"
        w.maps.open_details(service.selected)
        selected(app, w, True, GAME5_HASH + ":1")
        w.show_tickets(True, replays=False, key=GAME5_HASH + ":2")
        lib = selected(app, w, True, GAME5_HASH + ":2")
        assert not service.presets.entries(DEFAULT, "ZvT", race="Zerg")
        assert lib.side.use.isEnabled() and lib.side.use.text() == "Use Dark for ZvT  →"
        lib.side.use.click()
        until(app, lambda: w.maps.isVisible() and w.maps.race == "Zerg")
        assert service.presets.entries(DEFAULT, "ZvT") == [GAME5_HASH + ":2"]
        assert service.presets.entries(DEFAULT, "TvZ", race="Terran") == [service.selected]
        assert w.maps.backlog.count() == 1 and w.maps.strategy.selected == (
            DEFAULT,
            "ZvT",
            GAME5_HASH + ":2",
        )
        assert not service.replays.cards()


def test_build_card_hover_shows_timeline_and_replay_card_hover_uses_map(
    app, service, local_game, monkeypatch
):
    from PySide6.QtCore import QPoint

    from companion.sidebar import OpeningCard

    path, origin = local_game
    with opened(app, service) as window:
        window.scan_replays = False
        window.import_build(str(path))
        page = selected(app, window, False, origin)
        page.switch(False)
        until(app, lambda: page.side.list.count() > 0)
        opening_list = page.side.list
        opening_list.folder = service.folder
        item = opening_list.item(0)
        assert item.data(OpeningCard.map_card) is None
        rect = opening_list.visualItemRect(item)
        global_pos = opening_list.viewport().mapToGlobal(rect.center())
        monkeypatch.setattr("companion.browsing.ticket_list.QCursor.pos", lambda: global_pos)
        opening_list.hover_row = 0
        opening_list.show_summary()
        app.processEvents()
        assert opening_list.timeline_hover is not None
        assert opening_list.timeline_hover.isVisible()
        assert opening_list.timeline_hover.stack.currentIndex() == 0
        assert opening_list.map_hover is None
        opening_list.cancel_summary()
        assert not opening_list.timeline_hover.isVisible()

        page.switch(True)
        until(app, lambda: page.side.list.count() > 0)
        replay_item = opening_list.item(0)
        assert replay_item.data(OpeningCard.map_card) is not None
        r_rect = opening_list.visualItemRect(replay_item)
        r_pos = opening_list.viewport().mapToGlobal(
            QPoint(r_rect.center().x(), r_rect.center().y())
        )
        monkeypatch.setattr("companion.browsing.ticket_list.QCursor.pos", lambda: r_pos)
        monkeypatch.setattr("companion.sidebar.QCursor.pos", lambda: r_pos)
        opening_list.hover_row = 0
        opening_list.show_summary()
        app.processEvents()
        assert not opening_list.timeline_hover.isVisible()
        assert opening_list.map_hover is not None
        opening_list.cancel_summary()
