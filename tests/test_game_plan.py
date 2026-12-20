"""Game Plan, Strategy, and the lifetime of an explicitly chosen next opening."""

import json
import sqlite3
from contextlib import closing

import pytest
from PySide6.QtCore import QMimeData, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage, QPainter
from PySide6.QtTest import QTest
from test_browsing import event, game
from test_browsing_ui import opened
from test_maps import LOADING, click, report

from companion import ladder
from companion.browsing import ticket_art
from companion.browsing.extract import extract
from companion.browsing.store import BrowseStore
from companion.map_board import MapBoard
from companion.map_preview import Preview
from companion.maps import ALL_MAPS, DEFAULT, LADDER_MAPS, Presets, groups_for, matchup
from companion.maps_ui import MIME
from companion.service import Service
from companion.starters import starter_openings

MAP = "Rorschach LE"
RETIRED = "King Sejong Station LE"


@pytest.fixture
def plan(service, monkeypatch):
    monkeypatch.setattr("companion.strategy_ui.thumbnail", lambda *_: None)
    for name in ("Matchup", "Second", "Strategy", "Backup"):
        service.save(service.get(1).model_copy(update={"name": name}), select_saved=False)
    cfg = Presets()
    cfg.replace(DEFAULT, "TvP", [2])
    cfg.replace(DEFAULT, "TvZ", [5])
    cfg.replace(DEFAULT, "TvT", [3])
    cfg.replace(MAP, "TvZ", [4])
    service.set_presets(cfg)
    return service


def saved_pair(service, number=1, *, save=True):
    # Go through the regular worker-count verifier for both sides.
    replay = game(
        "Zerg",
        "Protoss",
        workers=(12, 12),
        events=[
            event("UnitInitEvent", 125, 1000, 2, "SpawningPool"),
            event("UnitInitEvent", 260, 1001, 5, "Pylon"),
            event("UnitDoneEvent", 500, 1001, 5, "Pylon"),
            event("UnitDoneEvent", 512, 1000, 2, "SpawningPool"),
            event("UnitBornEvent", 710, 1002, 2, "Zergling"),
            event("UnitBornEvent", 720, 1003, 5, "Adept"),
        ],
    )
    pair = extract(replay, f"{number:064x}")
    store = BrowseStore(service.folder)
    if save:
        for recording in pair:
            store.save(recording.card.id, recording=recording)
    else:
        store.publish([(pair[0].card.origin, pair[0].card.event, "", pair)], 1)
    return tuple(r.card.id for r in pair)


def keys(view):
    return [view.item(i).data(Qt.ItemDataRole.UserRole) for i in range(view.count())]


def test_pool_only_and_no_performance_or_cache_bias(monkeypatch):
    assert set(ladder.LADDER) == set(ladder.POOL) == set(LADDER_MAPS)
    assert len(set(ladder.LADDER.values())) == len(LADDER_MAPS) == 9
    assert RETIRED not in LADDER_MAPS
    assert ladder.characteristics(MAP) == ("Long", "Short", "Long", "Short")
    assert ladder.characteristics("Fear and Faith LE")[:2] == ("Varies", "Varies")
    assert ladder.characteristics("Lockdown LE")[2] == "Typical"
    for name in LADDER_MAPS:
        assert len(ladder.characteristics(name)) == 4
        assert set(ladder.characteristics(name)) <= {"Long", "Short", "Typical", "Varies"}

    # Same raw distance, different live pool. A four-start map still only votes once.
    def pool(lengths):
        return {
            n: ladder.Edition(str(n), (value,) * (6 if n == 1 else 1), (), (), ())
            for n, value in enumerate(lengths)
        }

    monkeypatch.setattr(ladder, "POOL", pool([1, 2, 3, 4, 5, 6]))
    assert ladder.distance_label("ground", (5,)) == "Long"
    monkeypatch.setattr(ladder, "POOL", pool([4, 5, 6, 7, 8, 9]))
    assert ladder.distance_label("ground", (5,)) == "Short"
    assert ladder.relative((5,), (4, 5, 5, 7, 8, 9)) == "Typical"
    assert ladder.relative((5, 8), (4, 5, 6, 7, 8, 9)) == "Varies"


def test_strategy_default_and_map_inheritance(plan):
    cfg = plan.presets.model_copy(deep=True)
    assert cfg.choices(DEFAULT, "TvZ") == [5]
    assert cfg.choices(DEFAULT, "TvP") == [2]
    assert cfg.choices(DEFAULT, DEFAULT) == [2, 5, 3]
    assert cfg.entries(MAP, "TvZ") == [4] and cfg.choices(MAP, "TvZ") == [4, 5]
    for name in LADDER_MAPS:
        assert cfg.choices(name, "TvZ")[-1] == 5
        assert cfg.choices(name, "TvP") == [2] and cfg.choices(name, "TvT") == [3]
    cfg.replace(DEFAULT, "TvZ", [4])
    assert all(cfg.choices(name, "TvZ") == [4] for name in LADDER_MAPS)
    assert cfg.entries(LADDER_MAPS[0], "TvZ") == []
    cfg.replace(DEFAULT, "TvZ", [])
    assert cfg.choices(MAP, "TvZ") == [4] and cfg.choices(LADDER_MAPS[0], "TvZ") == []
    for arena, group, invalid in (
        (MAP, "TvZ", [4, 5]),
        (DEFAULT, DEFAULT, [4]),
        (ALL_MAPS, "TvZ", [4]),
        (RETIRED, "TvZ", [5]),
        (MAP, "PvT", [1]),
    ):
        with pytest.raises(ValueError):
            cfg.replace(arena, group, invalid)
    with pytest.raises(ValueError):
        plan.use_next_game(4, RETIRED, "TvZ")
    with pytest.raises(ValueError):
        plan.use_next_game(2, MAP, "TvZ")
    assert plan.next_game is None


def test_detected_map_override_first_then_default_without_rewriting_any_plan(plan):
    original = plan.presets.model_dump()
    report(plan, 0, screens=LOADING, arena=MAP)
    match = plan.clock.match
    assert not match.arena  # Ignore untrusted map fields on /game.
    match.arena = MAP
    assert plan.opening_choices(match) == [5]
    plan.configure(plan.settings.model_copy(update={"detect_loading_map": True}))
    assert plan.opening_choices(match) == [4, 5]
    assert plan.snapshot()["id"] == 4
    # A backup shared across all maps cannot replace a missing map assignment.
    for other in (RETIRED, "Blackrock LE", ""):
        match.arena = other
        assert plan.opening_choices(match) == [5]
    match.arena = MAP
    assert report(plan, 0, ("Terr", "Prot"), LOADING)["id"] == 2
    assert report(plan, 1, ("Terr", "Zerg"))["id"] == 4
    assert plan.presets.model_dump() == original and plan.active == 1
    plan.configure(plan.settings.model_copy(update={"detect_loading_map": False}))
    assert report(plan, 8)["id"] == 4
    assert report(plan, 0, screens=LOADING)["id"] == 5 and not plan.clock.match.arena


def test_detected_title_waits_for_players_and_respects_explicit_choices(plan):
    plan.configure(plan.settings.model_copy(update={"detect_loading_map": True}))
    assert report(plan, 0, (), LOADING)["id"] == 2
    plan.clock.match.arena = MAP
    assert report(plan, 1, ("Terr",))["id"] == 2
    assert report(plan, 2, ("Zerg", "Terr"))["id"] == 4
    for races in (("Terr", "Rand"), ("Terr", "Zerg", "Terr")):
        report(plan, 0, races, LOADING)
        plan.clock.match.arena = MAP
        assert report(plan, 1, races)["id"] == 2
    report(plan, 0, screens=LOADING)
    plan.clock.match.arena = MAP
    plan.use_next_game(3)
    assert plan.opening_choices(plan.clock.match) == [3]
    assert report(plan, 1)["id"] == 3 and not plan.next_game
    assert report(plan, 0, screens=LOADING)["id"] == 5
    plan.clock.match.arena = MAP
    assert plan.pick(plan.clock.match, 5)
    assert report(plan, 1)["id"] == 5
    assert report(plan, 0, screens=LOADING)["id"] == 5


def test_strategy_only_automatic_practice_for_saved_recordings(plan):
    zerg, protoss = saved_pair(plan)
    plan.refresh_plan_library()
    for race, key in (("Zerg", zerg), ("Protoss", protoss)):
        plan.control("disarm")
        plan.set_race(race)
        cfg = plan.presets.model_copy(deep=True)
        cfg.replace(MAP, plan.target(key).matchup, [key])
        plan.set_presets(cfg)
        plan.configure(plan.settings.model_copy(update={"detect_loading_map": True}))
        plan.enable_practice(0)
        assert plan.automatic and plan.picker_enabled and plan.monitoring
        assert report(plan, 0, ("Prot", "Zerg"), LOADING)["id"] == 0
        plan.clock.match.arena = MAP
        assert report(plan, 1, ("Prot", "Zerg"))["opening"] == key
        assert "opening" not in report(plan, 0, ("Prot", "Zerg"), LOADING)


def test_v9_preserves_priority_and_original_backup(plan):
    path = plan.folder / "library.sqlite"
    old = {
        "enabled": True,
        "lists": {
            ALL_MAPS: {DEFAULT: [1, 3], "TvZ": [2, 1]},
            MAP: {"TvZ": [999, 4, 5], DEFAULT: [3, 5]},
            RETIRED: {"TvP": [3]},
        },
    }
    plan.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=9")
        db.execute("UPDATE prefs SET value=? WHERE name='map_presets'", (json.dumps(old),))
    for _ in range(2):
        reopened = Service(path)
        try:
            cfg = reopened.presets
            assert cfg.enabled and cfg.race == "Terran"
            assert cfg.entries(ALL_MAPS, "TvZ") == [2, 1]
            assert not cfg.choices(ALL_MAPS, "TvZ")
            assert cfg.choices(MAP, "TvZ") == [4]
            assert not cfg.choices(MAP, "TvP")
            assert cfg.entries(RETIRED, "TvP") == [3] and not cfg.choices(RETIRED, "TvP")
            assert len(reopened.builds) == 5
        finally:
            reopened.engine.dispose()
    (backup,) = (plan.folder / "backups").glob("library-v9-*.sqlite")
    with closing(sqlite3.connect(backup)) as db:
        raw = db.execute("SELECT value FROM prefs WHERE name='map_presets'").fetchone()[0]
        assert json.loads(raw) == old


@pytest.mark.parametrize("loading", [False, True])
def test_one_match_snapshot_survives_aborts_preview_and_short_loading(plan, loading):
    before = plan.presets.model_dump()
    plan.use_next_game(5, MAP, "TvZ")
    queued = plan.next_game
    assert queued.keys == (5, 4)
    assert report(plan, 0, screens=LOADING)["id"] == 5
    match = plan.clock.match
    assert not plan.pick(match, 1)
    assert plan.opening_choices(match) == [5, 4]
    report(plan, 0, screens=["ScreenBackgroundSC2/"])
    assert plan.clock.match is None and plan.next_game == queued
    report(plan, 8, replay=True)
    assert plan.next_game == queued
    plan.control("start", 1)
    report(plan, 1)
    assert plan.snapshot()["id"] == 1 and plan.next_game == queued
    plan.control("auto")
    report(plan, 1, ("Terr", "Zerg", "Terr"))
    assert plan.next_game == queued
    report(plan, 1, screens=["ScreenScore/Score"])
    plan.clock.update(
        {
            "players": [{"race": "Terr", "isObserver": True}, {"race": "Zerg"}],
            "displayTime": 1,
            "isReplay": False,
        },
        {"activeScreens": []},
        2,
    )
    assert plan.next_game == queued and plan.snapshot()["id"] != 5
    report(plan, 2, screens=["ScreenScore/Score"])
    if loading:
        assert report(plan, 0, screens=LOADING)["id"] == 5
        assert plan.next_game == queued
    assert report(plan, 1)["id"] == 5
    assert plan.next_game is None
    assert report(plan, 8)["id"] == 5 and not plan.pick(match, 4)
    assert report(plan, 0, screens=LOADING)["id"] == 5
    assert plan.presets.model_dump() == before and plan.active == 1


def test_unarmed_one_shot_cancellation_removal_and_restart(plan):
    plan.control("disarm")
    assert not plan.monitoring
    plan.use_next_game(4)
    assert plan.monitoring and plan.picker_enabled
    assert report(plan, 1)["id"] == 4 and plan.next_game is None
    assert report(plan, 0, screens=LOADING)["id"] == 0
    assert not plan.monitoring and not plan.automatic
    plan.use_next_game(5, MAP, "TvZ")
    plan.cancel_next_game()
    assert not plan.next_game
    plan.use_next_game(4)
    plan.set_race("Zerg")
    assert not plan.next_game
    plan.set_race("Terran")
    plan.use_next_game(4)
    plan.delete(4)
    assert not plan.next_game
    plan.use_next_game(5, MAP, "TvZ")
    reopened = Service(plan.folder / "library.sqlite")
    try:
        assert reopened.presets == plan.presets and not reopened.next_game
        assert not reopened.monitoring
    finally:
        reopened.engine.dispose()
    plan.control("disarm")
    assert not plan.next_game


@pytest.mark.parametrize(
    ("race", "opponent", "group"),
    [
        ("Terran", "Prot", "TvP"),
        ("Zerg", "Prot", "ZvP"),
        ("Protoss", "Zerg", "PvZ"),
        ("Zerg", "Zerg", "ZvZ"),
        ("Protoss", "Prot", "PvP"),
        ("Zerg", "Terr", "ZvT"),
        ("Protoss", "Terr", "PvT"),
    ],
)
def test_matchup_uses_configured_perspective_in_both_orders(race, opponent, group):
    pair = [{"race": opponent}, {"race": race}]
    assert matchup(pair, race) == matchup(pair[::-1], race) == group
    assert matchup([{"race": "Random"}, pair[1]], race) == DEFAULT
    assert group in groups_for(race)


def test_saved_openings_and_races_are_independent_across_restart(plan):
    zerg, protoss = saved_pair(plan)
    unsaved = saved_pair(plan, 2, save=False)
    plan.refresh_plan_library()
    assert set(plan.plan_library.timings) == {zerg, protoss}
    assert all(key not in plan.plan_library.cards for key in unsaved)
    terran = plan.presets.lists
    for race, key, wrong in (("Zerg", zerg, protoss), ("Protoss", protoss, zerg)):
        plan.set_race(race)
        assert not plan.presets.lists
        assert plan.target(key).race == race
        with pytest.raises(ValueError):
            plan.use_next_game(wrong)
        with pytest.raises(ValueError):
            plan.use_next_game(1)
        group = plan.target(key).matchup
        plan.promote_matchup(key, group)
        cfg = plan.presets.model_copy(deep=True)
        cfg.replace(DEFAULT, group, [key])
        cfg.replace(MAP, group, [key])
        plan.set_presets(cfg)
        assert plan.presets.choices(MAP, group) == [key]
    assert plan.presets.by_race["Terran"] == terran
    restarted = Service(plan.folder / "library.sqlite")
    try:
        assert restarted.presets.race == "Protoss"
        assert restarted.presets == plan.presets
        assert report(restarted, 1, ("Zerg", "Prot"))["opening"] == protoss
        restarted.set_race("Zerg")
        assert report(restarted, 3, ("Prot", "Zerg"))["opening"] == protoss
        assert report(restarted, 0, ("Prot", "Zerg"), LOADING)["opening"] == zerg
        assert restarted.clock.match.group == "ZvP"
        store = BrowseStore(plan.folder)
        store.edit(zerg, name="New title")
        restarted.refresh_plan_library()
        assert restarted.plan_library.cards[zerg].name == "New title"
        restarted.use_next_game(zerg, MAP, "ZvP")
        store.remove(zerg)
        restarted.refresh_plan_library()
        assert restarted.next_game is None and not restarted.presets.lists
        assert restarted.presets.by_race["Terran"] == terran
        assert restarted.presets.entries(DEFAULT, "PvZ", race="Protoss") == [protoss]
    finally:
        restarted.engine.dispose()


def test_picker_and_overlay_work_from_saved_steps_for_each_race(app, plan):
    zerg, protoss = saved_pair(plan)
    backup, other = saved_pair(plan, 2)
    with opened(app, plan) as w:
        w.timer.stop()
        w.guide.enable(False)
        w.resize(1540, 920)
        w.match_overlay.game_area = lambda: QRect(0, 0, 1920, 1080)
        w.show_maps()
        page = w.maps
        for race, key, second, group in (
            ("Zerg", zerg, backup, "ZvP"),
            ("Protoss", protoss, other, "PvZ"),
        ):
            page.race_picker.setCurrentText(race)
            assert set(keys(page.backlog)) == {key, second}
            page.assign(DEFAULT, group, second)
            page.assign(MAP, group, key)
            page.strategy.select(MAP, group, second)
            page.next_button.click()
            assert plan.next_game.keys == (second, key) and page.banner.isVisible()
            assert report(plan, 0, (), LOADING)["opening"] == second
            w.tick()
            app.processEvents()
            picker = w.match_overlay.picker
            assert picker.isVisible() and keys(picker.list) == [second, key]
            assert picker.context.isVisible() and group in picker.context.text()
            click(picker.list, 1)
            assert report(plan, 1, ("Zerg", "Prot"))["opening"] == key
            w.tick()
            assert not page.banner.isVisible() and w.current_plan[1] == key
            assert w.overlay.isVisible() and not w.macro.isVisible()
            report(plan, 0, ("Prot", "Zerg"), LOADING)
            w.tick()
            assert keys(picker.list) == [second]
            assert picker.buttons[group].isChecked() and picker.buttons[group].isVisible()
            assert not picker.context.isVisible()
            report(plan, 0, (), ["ScreenBackgroundSC2/"])
            w.tick()
        page.race_picker.setCurrentText("Terran")
        assert set(keys(page.backlog)) == set(plan.builds)
        assert page.strategy.slots[DEFAULT, 1].primary == 5


def test_strategy_drag_drop_and_inherited_delete_rules(app, plan):
    with opened(app, plan) as w:
        w.timer.stop()
        w.guide.enable(False)
        w.resize(1720, 1040)
        w.show_maps()
        page = w.maps
        board = page.strategy
        app.processEvents()
        assert tuple(board.maps) == LADDER_MAPS
        assert len(board.slots) == 3 * (len(LADDER_MAPS) + 1)
        cell = board.slots[MAP, 1]
        assert cell.primary == 4 and cell.backup == 5
        mime = QMimeData()
        mime.setData(MIME, b"2")
        for cls in (QDragEnterEvent, QDropEvent):

            class Drop(cls):
                def source(self):
                    return page.backlog

            event = Drop(
                QPoint(9, 9),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            if cls is QDragEnterEvent:
                cell.dragEnterEvent(event)
            else:
                cell.dropEvent(event)
            assert event.isAccepted()
        assert cell.primary == 2 and cell.backup == 5
        QTest.mouseClick(cell, Qt.MouseButton.LeftButton, pos=QPoint(26, 3 * cell.height() // 4))
        assert board.selected == (MAP, "TvZ", 5)
        page.next_button.click()
        assert plan.next_game.keys == (5, 2)
        assert page.banner.isVisible()
        page.cancel_next_game()
        assert not plan.next_game and not page.banner.isVisible()
        QTest.keyClick(cell, Qt.Key.Key_Delete)
        assert cell.primary is None and cell.backup == 5
        assert board.slots[DEFAULT, 1].primary == 5
        QTest.keyClick(cell, Qt.Key.Key_Return)
        assert board.selected == (MAP, "TvZ", 5)
        page.next_button.click()
        assert plan.next_game.keys == (5,)
        board.slots[DEFAULT, 1].assign(None)
        assert not any(board.slots[name, 1].backup for name in LADDER_MAPS)
        assert plan.next_game.keys == (5,)  # Explicitly queued choices are frozen.
        page.race_picker.setCurrentText("Protoss")
        assert not plan.next_game and not page.banner.isVisible()


def test_strategy_draws_reviewed_forces_and_picks_the_clicked_card(app, service, monkeypatch):
    backup = service.save(next(b for b in starter_openings() if b.matchup == "TvZ"))
    cfg = Presets()
    cfg.replace(DEFAULT, "TvZ", [backup])
    cfg.replace(MAP, "TvZ", [1])
    service.set_presets(cfg)
    with opened(app, service) as w:
        w.guide.enable(False)
        w.resize(1640, 1000)
        w.show_maps()
        page = w.maps
        board = page.strategy
        board.select(MAP, "TvZ", 1)
        for _ in range(4):
            app.processEvents()
        cell = board.slots[MAP, 1]
        assert page.records[1].counts == (("Marine", 16), ("Medivac", 2))
        assert "Ready 4:33.53" in cell.toolTip() and "16 × Marine" in cell.accessibleName()
        assert "19 × Marine" not in cell.toolTip()
        assert any(
            "Ready 4:33.53" in page.backlog.item(i).toolTip() for i in range(page.backlog.count())
        )
        painted = []
        original = ticket_art.paint_icon

        def capture(painter, art, rect, name, count):
            painted.append((name, count, QRect(rect)))
            original(painter, art, rect, name, count)

        monkeypatch.setattr(ticket_art, "paint_icon", capture)

        def check_cards(slot, *keys):
            painted.clear()
            slot.render(QImage(slot.size(), QImage.Format.Format_RGB32))
            expected = [entry for key in keys for entry in page.records[key].counts]
            assert [(name, count) for name, count, _ in painted] == expected
            bounds = [box for _, _, box in painted]
            for i, box in enumerate(bounds):
                assert slot.rect().contains(box) and box.width() >= 20
                assert not box.intersects(slot.menu_rect())
                assert all(not box.intersects(other) for other in bounds[:i])
            return bounds

        check_cards(board.slots[DEFAULT, 1], backup)
        check_cards(board.slots[LADDER_MAPS[0], 1], backup)
        boxes = check_cards(cell, 1, backup)
        for key, box in ((backup, boxes[-1]), (1, boxes[1])):
            QTest.mouseClick(cell, Qt.MouseButton.LeftButton, pos=box.center())
            assert board.selected == (MAP, "TvZ", key)
        w.resize(900, 680)
        w.set_text_size(120)
        for _ in range(4):
            app.processEvents()
        check_cards(cell, 1, backup)
        page.assign(MAP, "TvZ", backup)
        check_cards(cell, backup)


def test_terrain_fills_the_row_behind_outlined_title_and_traits(app, plan, monkeypatch):
    monkeypatch.setattr("companion.strategy_ui.thumbnail", lambda *_: None)
    with opened(app, plan) as w:
        w.guide.enable(False)
        w.resize(1720, 990)
        w.show_maps()
        board = w.maps.strategy
        for _ in range(4):
            app.processEvents()
        cell = board.maps[LADDER_MAPS[0]]
        image = QImage(400, 800, QImage.Format.Format_RGB32)
        image.fill(Qt.GlobalColor.red)
        terrain = QColor("#54d491")
        with QPainter(image) as painter:
            painter.fillRect(0, 200, 400, 400, terrain)
        cell.image = image
        pixels = QImage(cell.size(), QImage.Format.Format_RGB32)
        cell.render(pixels)
        banner = cell.banner_rect()
        assert banner.width() == board.table.columnWidth(0) == pixels.width()
        # A stretched map would expose the red margins. The shaded comparison
        # area still shows green terrain all the way down to the row divider.
        for x in (0, banner.width() // 2, banner.width() - 1):
            assert pixels.pixelColor(x, 4) == terrain
        for x in (0, pixels.width() - 1):
            bottom = pixels.pixelColor(x, pixels.height() - 3)
            assert bottom.green() > bottom.blue() > bottom.red()

        def check_outlined(left, right, top, bottom):
            lightness = [
                pixels.pixelColor(x, y).lightness()
                for x in range(left, right)
                for y in range(top, bottom)
            ]
            assert min(lightness) < 30 and max(lightness) > 170

        check_outlined(5, 120, banner.height() // 2, banner.height())
        assert board.metric_cols == 2
        width = pixels.width() // 2
        height = (pixels.height() - banner.height()) // 2
        for col in range(2):
            for row in range(2):
                top = banner.height() + row * height
                left, right = col * width, (col + 1) * width
                check_outlined(left, left + 40, top, top + height)
                check_outlined(right - 40, right, top, top + height)


def test_strategy_banner_opens_the_uncropped_map_without_changing_selection(
    app, service, monkeypatch
):
    preview = Preview(QImage(160, 80, QImage.Format.Format_RGB32), 160, 80, 2, 0, "120")
    preview.image.fill(Qt.GlobalColor.black)
    monkeypatch.setattr("companion.strategy_ui.thumbnail", lambda *_: None)
    with opened(app, service) as window:
        window.guide.enable(False)
        window.show_maps()
        app.processEvents()
        strategy = window.maps.strategy
        selected = strategy.selected
        scroll = strategy.table.verticalScrollBar()
        scroll.setValue(scroll.maximum())
        cell = list(strategy.maps.values())[-1]
        app.processEvents()
        thumbnail = cell.banner_rect().center()
        QTest.mouseClick(cell, Qt.MouseButton.LeftButton, pos=thumbnail)
        cell.loaded(preview)
        QTest.mouseClick(cell, Qt.MouseButton.LeftButton, pos=cell.rect().bottomRight())
        QTest.mouseClick(cell, Qt.MouseButton.RightButton, pos=thumbnail)
        assert not window.findChild(MapBoard)
        before = scroll.value()
        QTest.mouseClick(cell, Qt.MouseButton.LeftButton, pos=thumbnail)
        board = window.findChild(MapBoard)
        assert board.camera.tile == preview.image and board.isVisible()
        board.done.click()
        assert strategy.selected == selected and scroll.value() == before


def test_strategy_retries_missing_terrain_without_reloading_other_maps(app, plan, monkeypatch):
    preview = Preview(QImage(100, 100, QImage.Format.Format_RGB32), 100, 100, 2, 0, "100")
    preview.image.fill(Qt.GlobalColor.black)
    calls = []

    from companion.browsing.jobs import Jobs

    original = Jobs.submit

    def submit(self, name, operation, done, failed):
        if name not in LADDER_MAPS:
            return original(self, name, operation, done, failed)
        if name == MAP and name not in calls:
            failed(OSError("offline"))
        else:
            done(preview)
        calls.append(name)

    monkeypatch.setattr("companion.strategy_ui.Jobs.submit", submit)
    with opened(app, plan) as w:
        w.show_maps()
        board = w.maps.strategy
        app.processEvents()
        cell = board.maps[MAP]
        assert calls == list(LADDER_MAPS)
        assert cell.image is None and cell.map_rect().isEmpty()
        assert cell.values == ("Long", "Short", "Long", "Short")
        assert board.slots[MAP, 1].primary == 4
        w.show_library()
        w.show_maps()
        app.processEvents()
        assert calls == [*LADDER_MAPS, MAP]
        assert cell.image is preview.image and cell.map_rect() == cell.banner_rect()
        assert cell.hitButton(cell.banner_rect().bottomRight())
        assert not cell.hitButton(cell.rect().bottomRight())


def test_responsive_map_board_preserves_matchup_pinned_defaults_and_sizes(app, plan):
    with opened(app, plan) as w:
        w.guide.enable(False)
        w.resize(1720, 990)
        w.show_maps()
        p = w.maps
        board = p.strategy
        app.processEvents()
        board.select(MAP, "TvZ", 4)
        assert not board.compact
        handle = board.split.handle(1)
        initial = board.split.sizes()[0]
        QTest.keyClick(handle, Qt.Key.Key_Right)
        assert board.split.sizes()[0] > initial
        stored = board.split.sizes()[0]
        for width, height, percent in [
            (900, 680, 100),
            (1020, 742, 120),
            (1366, 768, 100),
            (3000, 1600, 120),
        ]:
            w.resize(width, height)
            w.set_text_size(percent)
            # Flush both the header's geometry change and the table layout
            # it posts. A single paint can exceed a fixed wait on Windows.
            for _ in range(4):
                app.processEvents()
            assert board.selected == (MAP, "TvZ", 4)
            assert board.table.horizontalScrollBar().maximum() == 0
            assert not board.table.isColumnHidden(2)
            if width <= 1020:
                assert board.compact and board.matchups.button(1).isChecked()
                assert board.table.isColumnHidden(1) and board.table.isColumnHidden(3)
            cell = board.maps[MAP]
            assert cell.banner_rect().height() >= round(84 * board.scale)
            assert cell.banner_rect().width() == board.table.columnWidth(0)
            assert cell.height() - cell.banner_rect().height() >= round(
                (56 if board.metric_cols == 2 else 100) * board.scale
            )
            assert board.maps[MAP].values == ("Long", "Short", "Long", "Short")
            assert "tiles" not in board.maps[MAP].toolTip()
            bar = board.table.verticalScrollBar()
            before = board.defaults[2].mapTo(board, QPoint())
            bar.setValue(bar.maximum())
            app.processEvents()
            assert board.defaults[2].isVisible()
            assert board.defaults[2].mapTo(board, QPoint()) == before
            assert abs(board.slots[MAP, 1].mapTo(board, QPoint()).x() - before.x()) <= 7
        w.set_text_size(100)
        w.resize(1720, 990)
        for _ in range(4):
            app.processEvents()
        assert abs(board.split.sizes()[0] - stored) <= 1
        QTest.keyClick(handle, Qt.Key.Key_Home)
        assert abs(board.split.sizes()[0] - initial) <= 1


def test_partial_roster_waits_for_confirmed_one_v_one(plan):
    plan.use_next_game(4, MAP, "TvZ")
    assert report(plan, 0, screens=LOADING)["id"] == 4
    assert plan.pick(plan.clock.match, 5)
    assert report(plan, 1, ("Terr",))["id"] == 5
    assert plan.next_game and plan.clock.match.awaiting_players
    assert report(plan, 2)["id"] == 5
    assert not plan.next_game and not plan.clock.match.awaiting_players
    assert report(plan, 0, screens=LOADING)["id"] == 5


def test_pending_shortcut_can_pick_backup_without_auto_or_loading_report(app, plan):
    plan.control("disarm")
    plan.use_next_game(4, MAP, "TvZ")
    with opened(app, plan) as w:
        w.timer.stop()
        w.match_overlay.game_area = lambda: QRect(0, 0, 1920, 1080)
        w.control("companion")
        picker = w.match_overlay.picker
        assert picker.isVisible() and keys(picker.list) == [4, 5]
        click(picker.list, 1)
        assert not picker.isVisible() and plan.next_game
        report(plan, 1)
        w.tick()
        assert plan.snapshot()["id"] == 5 and not plan.next_game
        assert report(plan, 0, screens=LOADING)["id"] == 0


def test_no_terran_fallback_for_unassigned_race_and_no_maps_in_picker(app, plan):
    zerg, _ = saved_pair(plan)
    with opened(app, plan) as w:
        w.timer.stop()
        w.show_maps()
        page = w.maps
        page.race_picker.setCurrentText("Zerg")
        assert not plan.automatic and not page.action.isEnabled()
        assert report(plan, 1, ("Zerg", "Terr"))["id"] == 0
        page.assign(DEFAULT, "ZvP", zerg)
        assert plan.automatic
        report(plan, 0, (), LOADING)
        w.tick()
        picker = w.match_overlay.picker
        assert picker.isVisible() and keys(picker.list) == [zerg]
        assert picker.buttons[DEFAULT].isChecked()
        picker.buttons["ZvP"].click()
        assert keys(picker.list) == [zerg]
        assert report(plan, 1, ("Zerg", "Prot"))["opening"] == zerg
        page.action.click()
        assert not plan.automatic and not plan.monitoring
        page.action.click()
        assert plan.automatic and plan.picker_enabled
        assert report(plan, 1, ("Zerg", "Prot"))["opening"] == zerg
        plan.control("disarm")
        plan.choose(1, activate=True)
        assert plan.presets.race == "Terran" and plan.automatic


def test_legacy_activation_rearms_strategy_without_touching_lists(plan):
    plan.set_race("Protoss")
    plan.control("disarm")
    plan.save(plan.get(1).model_copy(update={"name": "Copy"}), activate=True)
    assert plan.automatic and plan.presets.race == "Terran"
    assert report(plan, 0, screens=LOADING)["id"] == 5
    assert plan.presets.choices(MAP, "TvZ") == [4, 5]


def test_broken_saved_store_keeps_plan_for_recovery(plan):
    zerg, _ = saved_pair(plan)
    plan.refresh_plan_library()
    plan.promote_matchup(zerg, "ZvP")
    path = plan.folder / "library.sqlite"
    saved = BrowseStore(plan.folder).path
    plan.engine.dispose()
    backup = saved.with_suffix(".offline")
    saved.rename(backup)
    saved.write_bytes(b"not a database")
    reopened = Service(path)
    try:
        assert reopened.presets.entries(DEFAULT, "ZvP") == [zerg]
        assert reopened.plan_library.issue
        assert not report(reopened, 1, ("Zerg", "Prot"))["visible"]
        backup.replace(saved)
        reopened.refresh_plan_library()
        assert not reopened.plan_library.issue
        assert report(reopened, 0, ("Zerg", "Prot"), LOADING)["opening"] == zerg
    finally:
        reopened.engine.dispose()


def test_legacy_all_maps_ignored_and_random_shows_three_defaults(plan):
    raw = plan.presets.model_dump()
    raw["by_race"]["Terran"][ALL_MAPS] = {"TvZ": [1], DEFAULT: [1]}
    loaded = Presets.model_validate(raw).clean(plan.builds)
    assert loaded.entries(ALL_MAPS, "TvZ") == [1]
    assert loaded.choices(ALL_MAPS, "TvZ") == []
    plan.set_presets(loaded)
    assert plan.opening_choices(
        plan.clock.match or report(plan, 0, ("Terr", "Random"), LOADING) and plan.clock.match
    ) == [2, 5, 3]
    plan.clock.match.arena = ""
    assert plan.opening_choices(plan.clock.match) == [2, 5, 3]
    plan.clock.match.group = "TvZ"
    plan.clock.match.random = False
    assert plan.opening_choices(plan.clock.match) == [5]


def test_game_plan_hover_shows_opening_timeline_popup(app, plan, monkeypatch):
    zerg, _ = saved_pair(plan)
    backup, _ = saved_pair(plan, 2)
    plan.refresh_plan_library()
    with opened(app, plan) as w:
        w.timer.stop()
        w.guide.enable(False)
        w.resize(1540, 920)
        w.show_maps()
        page = w.maps
        page.race_picker.setCurrentText("Zerg")
        page.assign(DEFAULT, "ZvP", backup)
        page.assign(MAP, "ZvP", zerg)
        app.processEvents()

        item = page.backlog.item(0)
        item_key = item.data(Qt.ItemDataRole.UserRole)
        item_rect = page.backlog.visualItemRect(item)
        global_pos = page.backlog.viewport().mapToGlobal(item_rect.center())
        monkeypatch.setattr("companion.maps_ui.QCursor.pos", lambda: global_pos)
        page.backlog.hover_row = 0
        page.backlog.show_summary()
        app.processEvents()

        hover = page.timeline_hover
        assert hover.isVisible() and hover.current_key == item_key
        assert hover.width() >= 760
        assert hover.stack.currentIndex() == 0
        assert not hover.track.interactive
        assert hover.track.maximum() > 0 and len(hover.track.groups) > 0
        hover.track.render(QImage(hover.track.size(), QImage.Format.Format_RGB32))

        page.backlog.cancel_summary()
        assert not hover.isVisible()

        cell = page.strategy.slots[MAP, 0]
        assert cell.primary == zerg and cell.backup == backup
        _, bottom = cell.choice_rects()
        cell_center = cell.mapToGlobal(cell.rect().center())
        monkeypatch.setattr("companion.strategy_ui.QCursor.pos", lambda: cell_center)
        cell._hover_key = cell._hovered_key(QPoint(20, 20))
        assert cell._hover_key == zerg
        cell._show_hover()
        app.processEvents()
        assert hover.isVisible() and hover.current_key == zerg

        cell._hover_key = cell._hovered_key(QPoint(20, bottom.center().y()))
        assert cell._hover_key == backup
        cell._show_hover()
        app.processEvents()
        assert hover.isVisible() and hover.current_key == backup

        cell._cancel_hover()
        assert not hover.isVisible()
