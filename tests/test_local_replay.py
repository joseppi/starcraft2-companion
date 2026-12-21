"""Local multiplayer tracker recordings without online attributes or a map digest."""

import json
import sqlite3
from hashlib import sha256
from types import SimpleNamespace

import mpyq
import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from sc2reader.factories import SC2Factory
from sc2reader.readers import GameEventsReader_80669
from test_browsing import event, game
from test_browsing_ui import opened, pair, practice_state
from test_ticket_browser import selected, until

from companion.browsing import battlefield, extract, index, match_data
from companion.browsing.benchmarks import benchmark
from companion.browsing.practice import practice_build
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import Deck
from companion.imports import decode_replay, replay_builds
from companion.opponents import sources
from companion.play.roster import ReadOnlyTickets
from companion.practice_replay import TrackerOnlyError
from companion.replay_timeline import Marker, PlayerTimeline, Start
from companion.service import Service

RAW = b"MPQ local multiplayer"
ORIGIN = sha256(RAW).hexdigest()


@pytest.fixture
def local(monkeypatch, tmp_path):
    """Keep the real details decoder and tracker hooks, stub just the archive and wire readers."""
    data = game(
        events=[
            event("UnitInitEvent", 220, 1002, 2, "Barracks"),
            event("UnitDoneEvent", 330, 1002, 2, "Barracks"),
            event("UnitBornEvent", 400, 1003, 2, "Marine"),
            event("UnitInitEvent", 500, 1012, 5, "SpawningPool"),
            event("UnitDoneEvent", 700, 1012, 5, "SpawningPool"),
            event("UnitBornEvent", 750, 1013, 5, "Queen"),
        ]
    )
    data.tracker_events[:0] = [
        event("PlayerSetupEvent", 0, pid=2, type=1, uid=1, sid=1),
        event("PlayerSetupEvent", 0, pid=5, type=1, uid=0, sid=0),
    ]
    data.details = {
        "players": [
            {"team": 1, "name": "Alpha", "race": "Terran", "observe": 0, "control": 2, "result": 1},
            {"team": 0, "name": "Beta", "race": "Zerg", "observe": 0, "control": 2, "result": 2},
        ],
        "game_speed": 4,
        "file_time": 133485408000000000,
        "map_name": data.map_name,
        "cache_handles": [],
    }
    data.slots = [{"team_id": i, "control": 2, "observe": 0, "user_id": i} for i in range(2)]
    data.desc = {
        "game_speed": 4,
        "game_options": {"battle_net": 0},
        "cache_handles": [],
        "has_extension_mod": 0,
        "has_nonBlizzardExtensionMod": 0,
        "is_coop_mode": 0,
    }
    data.meta = {
        "Title": data.map_name,
        "GameVersion": "5.0.13.90000",
        "Players": [
            {"PlayerID": 5, "AssignedRace": "Zerg", "Result": "Loss"},
            {"PlayerID": 2, "AssignedRace": "Terr", "Result": "Win"},
        ],
    }
    data.mods = [b"Liberty", b"Swarm", b"Void", b"VoidMulti"]

    def read(name):
        if name == "replay.game.events":
            return data.wire
        if name == "replay.gamemetadata.json":
            return json.dumps(data.meta).encode() if data.meta else None
        assert name == "replay.details"
        # A structured field 14 containing a list of dependency blobs.
        paths = [b"Mods/" + mod + b".SC2Mod" for mod in data.mods]
        return bytes([5, 2, 28, 0, 2 * len(paths)]) + b"".join(
            bytes([2, 2 * len(path)]) + path for path in paths
        )

    archive = SimpleNamespace(block_table=[], read_file=read)
    monkeypatch.setattr(mpyq, "MPQArchive", lambda *args, **kwargs: archive)

    def load(factory, reader, stream, **options):
        assert stream.read() == RAW and not options["load_map"]
        replay = reader.__new__(reader)
        replay.archive, replay.opt = archive, options
        replay.versions, replay.release_string = [0, 5], "5.0.13.90000"
        replay.frames, replay.events = data.frames, []
        replay.map_hash = ""
        if hasattr(data, "wire"):
            replay._get_reader = lambda key: data.reader
            replay.datapack = SimpleNamespace(
                abilities={1472: SimpleNamespace(name="LandBarracks")}
            )
        replay.raw_data = {
            "replay.details": data.details,
            "replay.initData": {
                "game_description": data.desc,
                "lobby_state": {"slots": data.slots},
            },
            "replay.tracker.events": data.tracker_events,
        }
        replay.load_details()
        assert options["load_level"] == 3 and options["engine"] is None
        replay.load_tracker_events()
        return replay

    monkeypatch.setattr(SC2Factory, "load", load)
    data.path = tmp_path / "replays" / "practice.SC2Replay"
    data.path.parent.mkdir()
    data.path.write_bytes(RAW)
    return data


@pytest.mark.parametrize("case", ["land", "wrong player", "wrong tag", "group", "damaged"])
def test_local_landing_needs_the_selected_building_and_actual_touchdown(local, case):
    # Synthetic peer clock records, selection by user 1 (tracker player 2)
    # at loop 410 and a point command on loop 411. No Battle.net data.
    clock = "00e10600000000 00e10700000000"
    select = "059a21ac00060001011001000101000007ea"
    command = "04210b000082002e400a80006800800000000000000000"
    if case == "wrong player":
        select = select.replace("9a21", "9a20")
        command = command.replace("0421", "0420")
    if case == "wrong tag":
        select = select[:-2] + "eb"
    if case == "group":
        select = "059a21ac0006000101100100020200000009000007ea"
    local.wire = bytes.fromhex(clock + select + command)
    if case == "damaged":
        local.wire += b"\x00\x21"
    local.reader = GameEventsReader_80669()
    dispatch = local.reader.EVENT_DISPATCH.copy()
    events = local.tracker_events
    next(e for e in events if e.frame == 220).location = (38, 37)
    events.extend(
        [
            event("UnitTypeChangeEvent", 405, 1002, 2, "BarracksFlying"),
            event("UnitTypeChangeEvent", 420, 1002, 2, "Barracks"),
            event("UnitTypeChangeEvent", 480, 1002, 2, "BarracksFlying"),
            event("UnitTypeChangeEvent", 495, 1002, 2, "Barracks"),
        ]
    )
    events.sort(key=lambda e: e.frame)
    match = match_data.decode(RAW, practice=True)
    assert len(match.battlefield.relocations) == 2
    prepared = match_data.with_battlefield(match, SimpleNamespace(original=lambda _: RAW))

    def sites(frame):
        return [(s.x, s.y) for s in prepared.battlefield.at(frame).structures if s.tag == 1002]

    expected = [(10.5, 6.5)] if case == "land" else []
    assert sites(404) == [(38.5, 37.5)]
    assert not sites(405) and not sites(411) and not sites(419)
    assert sites(420) == sites(479) == expected
    assert not sites(480) and not sites(495)
    assert sites(420) == expected
    assert prepared.timelines == match.timelines and prepared.motion is None
    assert local.reader.EVENT_DISPATCH == dispatch
    with pytest.raises(TrackerOnlyError):
        decode_replay(RAW)


def test_imported_map_still_opens_when_practice_history_is_busy(local, service):
    preview = match_data.import_file(BrowseStore(service.folder), local.path)

    def busy(_):
        raise sqlite3.OperationalError("database is locked")

    history = SimpleNamespace(contains=busy, original=busy)
    match, terrain, _ = battlefield.prepare(service.folder, preview, history)
    assert match.battlefield is preview.battlefield
    assert terrain is None


@pytest.mark.parametrize("computer", [False, True])
def test_local_match_from_slots_not_names_order_or_filename(local, service, computer):
    if computer:
        local.tracker_events[1].type = 2
        local.tracker_events[1].uid = None
        local.slots[0].update(control=3, user_id=None)
        local.details["players"][1]["control"] = 3
    before = practice_state(service)
    store = BrowseStore(service.folder)
    result = index.scan(store, service.folder)
    assert result.added == 0 and result.skipped["Practice game"] == 1
    assert index.scan(store, service.folder).cached == 1
    assert ORIGIN not in store.verified_origins()
    match = match_data.import_file(store, local.path)
    assert match_data.import_file(store, local.path) == match
    assert not match.map_hash and match.winner == 2 and match.origin == ORIGIN
    assert not store.counts() and not service.practice_history.cards()
    with store.connect() as db:
        assert not db.execute("SELECT origin FROM replay_sources").fetchall()
    assert match.practice and match.source == local.path
    a, b = match.pair
    assert [(r.card.pid, r.card.team, r.card.player) for r in match.pair] == [
        (2, 2, "Alpha"),
        (5, 1, "Beta"),
    ]
    assert a.card.practice_match and b.card.practice_match
    assert (a.steps[0].frame, a.steps[0].ready) == (220, 330)
    assert (b.steps[0].frame, b.steps[0].ready) == (500, 700)
    assert benchmark(a).counts == (("Marine", 1),) and benchmark(b).counts == (("Queen", 1),)
    for recording, timeline in zip(match.pair, match.timelines, strict=True):
        with pytest.raises(ValueError, match="cannot be saved as openings"):
            store.save(recording.card.id, recording=recording, timeline=timeline)
    with pytest.raises(ValueError, match="practice history"):
        store.publish([(ORIGIN, "local", "", match.pair)], index.REVISION)
    with pytest.raises(ValueError, match="separate"):
        match_data.save_match(store, service.replays, match)
    match_data.save_match(store, service.practice_history, match)
    match_data.save_match(store, service.practice_history, match)
    local.path.rename(local.path.with_suffix(".moved"))
    reopened = Service(service.folder / "library.sqlite")
    try:
        assert reopened.practice_history.original(ORIGIN) == RAW
        assert reopened.replays.original(ORIGIN) is None
        assert match_data.load_match(None, reopened.practice_history, a.card) == match
        fresh = BrowseStore(service.folder)
        assert reopened.practice_history.cards() == [(a.card, b.card)]
        assert not reopened.replays.cards()
        for saved in (True, False):
            assert Deck.read(fresh, reopened.replays, {}, saved=saved) == Deck([], [])
        assert (
            Deck.read(fresh, reopened.practice_history, {}, saved=True, history=True).replays[0].key
            == ORIGIN
        )
        roster = ReadOnlyTickets(fresh, archive=reopened.replays).read()
        assert not roster.games and not roster.saved_games and not roster.openings
        assert not roster.issue
        with pytest.raises(ValueError, match="study"):
            practice_build(fresh, reopened.replays, a.card)
        with pytest.raises(TrackerOnlyError, match="Practice history"):
            decode_replay(RAW)
    finally:
        reopened.engine.dispose()
    assert practice_state(service) == before


@pytest.mark.parametrize(
    "change",
    [
        lambda x: setattr(x, "meta", None),
        lambda x: x.meta.update(Title="Another map"),
        lambda x: x.meta.update(GameVersion="different"),
        lambda x: x.meta["Players"].pop(),
        lambda x: x.meta["Players"][0].update(PlayerID=2),
        lambda x: x.meta["Players"][1].update(AssignedRace="Prot"),
        lambda x: x.meta["Players"][0].update(Result="Win"),
        lambda x: x.mods.pop(),
        lambda x: x.desc.update(has_extension_mod=1),
        lambda x: x.desc.update(is_coop_mode=1),
        lambda x: x.desc.update(game_speed=3),
        lambda x: x.details.update(game_speed=3),
        lambda x: x.slots[0].update(observe=1),
        lambda x: x.slots[1].update(team_id=0),
        lambda x: setattr(x.tracker_events[0], "uid", 0),
        lambda x: setattr(x.tracker_events[0], "sid", 0),
        lambda x: x.tracker_events.pop(0),
        lambda x: x.tracker_events.remove(
            next(t for t in x.tracker_events if t.unit_type_name == "DRONE")
        ),
        lambda x: x.tracker_events.remove(
            next(t for t in x.tracker_events if t.unit_type_name == "SCV")
        ),
    ],
)
def test_incomplete_or_conflicting_match_is_not_published(local, tmp_path, change):
    change(local)
    store = BrowseStore(tmp_path)
    with pytest.raises(ValueError):
        match_data.import_file(store, local.path)
    assert not store.counts()


def test_stopped_bot_recording_requires_both_reports_to_agree_and_never_awards_a_win(local):
    for row in local.details["players"]:
        row["result"] = 0
    with pytest.raises(ValueError):
        match_data.decode(RAW, practice=True)
    for player in local.meta["Players"]:
        player["Result"] = "Undecided"
    match = match_data.decode(RAW, practice=True)
    assert match.practice and match.winner is None
    local.meta["Players"][0]["Result"] = "Loss"
    local.details["players"][1]["result"] = 2
    with pytest.raises(ValueError):
        match_data.decode(RAW, practice=True)


@pytest.mark.parametrize("flag", ["practice", "computers"])
def test_ordinary_practice_games_are_also_separate(local, service, monkeypatch, flag):
    replay = game()
    setattr(replay, flag, [replay.players[1]] if flag == "computers" else True)
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    store = BrowseStore(service.folder)
    assert match_data.import_file(store, local.path).practice
    assert index.scan(store, service.folder).added == 0
    assert not store.counts() and not service.practice_history.cards()
    monkeypatch.setattr(sources, "decode_replay", lambda data: replay)
    with pytest.raises(ValueError, match="Practice history"):
        sources.inspect(RAW)
    with pytest.raises(ValueError, match="Practice history"):
        replay_builds(replay, RAW)


def test_private_human_matches_still_qualify_for_study_and_play(monkeypatch):
    replay = game()
    replay.players[0].name = "Bot"
    replay.practice = False
    replay.computers = []
    replay.is_private = True
    replay.map_hash = "b" * 64
    monkeypatch.setattr(sources, "decode_replay", lambda data: replay)
    assert sources.inspect(RAW).digest == ORIGIN
    assert not any(r.card.practice_match for r in extract.extract(replay, ORIGIN))


@pytest.mark.parametrize("drop", [True, False])
@pytest.mark.parametrize("computer", [True, False])
def test_legacy_local_check_preserves_saved_data_and_distinguishes_human_history(
    local, service, monkeypatch, drop, computer
):
    replay = game()
    store = BrowseStore(service.folder)
    original = extract.extract(replay, ORIGIN)
    key = original[0].card.id
    store.publish(
        [(ORIGIN, "local", "", original)],
        index.REVISION,
        stamp=index.file_stamp(local.path, local.path.stat()),
        sources=[index.source_hint(ORIGIN, local.path)],
    )
    store.save(key)
    with store.connect() as db:
        db.execute("UPDATE sides SET card=json_remove(card,'$.practice_match')")
    replay.computers = [replay.players[1]] if computer else []
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    if drop:
        assert match_data.import_file(store, local.path, practice=True).practice
    report = index.scan(store, service.folder)
    assert not report.added
    assert not store.unchecked_local_sources()
    assert index.scan(store, service.folder).cached == 1
    assert bool(store.counts()) != computer
    assert bool(store.library(original[0].card.race)) != computer
    assert store.load(key, saved=True) == original[0]
    assert not service.practice_history.cards()
    assert local.path.read_bytes() == RAW
    with store.connect() as db:
        assert bool(db.execute("SELECT origin FROM replay_sources").fetchall()) != computer


@pytest.mark.parametrize("drop", [True, False])
def test_human_import_uses_visible_history_and_keeps_study_independent(
    app, service, local, monkeypatch, drop
):
    replay = game(events=[event("UnitBornEvent", 125, 1000, 5, "Queen")])
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: replay)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    store = BrowseStore(service.folder)
    before = practice_state(service)
    with opened(app, service) as window:
        window.scan_replays = False
        page = window.show_tickets(True, history=True)
        until(app, lambda: page.ready and page.isVisible() and not page.jobs.tasks)
        if drop:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(local.path))])
            action = QDropEvent(
                QPointF(),
                Qt.DropAction.CopyAction,
                mime,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            window.dropEvent(action)
            assert action.isAccepted()
        else:
            window.import_build(str(local.path))
        page = selected(app, window, True, ORIGIN)
        assert page.history and page.details.data.match.practice
        assert not store.counts() and not service.practice_history.cards()
        assert not any(button.isEnabled() for button in page.details.comparison.cards)
        page.details.command.click()
        until(app, lambda: ORIGIN in page.members and not page.jobs.tasks)
        assert service.practice_history.original(ORIGIN) == RAW
        assert service.replays.original(ORIGIN) is None
        assert not ReadOnlyTickets(store, archive=service.replays).read().games

        # A separate, explicit import elsewhere can still be saved for study.
        window.show_tickets(False, replays=True)
        window.import_build(str(local.path))
        discover = selected(app, window, False, ORIGIN)
        assert not discover.details.data.match.practice
        discover.details.command.click()
        until(app, lambda: service.replays.contains(ORIGIN) and not discover.jobs.tasks)
        study = selected(app, window, True, ORIGIN)
        assert not study.history and not study.details.data.match.practice
        assert all(button.isEnabled() for button in study.details.comparison.cards)
        assert service.practice_history.original(ORIGIN) == service.replays.original(ORIGIN) == RAW
        study.side.history.click()
        until(app, lambda: study.history and not study.jobs.tasks and not study.waiting)
        history = selected(app, window, True, ORIGIN)
        assert history.details.data.match.practice
        assert not any(button.isEnabled() for button in history.details.comparison.cards)
        service.practice_history.remove(ORIGIN)
        assert service.replays.original(ORIGIN) == RAW
        assert practice_state(service) == before


def test_changed_practice_file_cannot_be_kept_from_a_stale_preview(local, service):
    store = BrowseStore(service.folder)
    match = match_data.import_file(store, local.path)
    local.path.write_bytes(RAW + b"changed")
    with pytest.raises(ValueError, match="checksum"):
        match_data.save_match(store, service.practice_history, match)
    assert not service.practice_history.contains(ORIGIN) and not store.counts()


def test_dense_history_can_group_bases_without_losing_timing_or_changing_study():
    markers = tuple(Marker("Hatchery", i + 2, (Start(400 * i, 400 * i + 280),)) for i in range(36))
    timeline = PlayerTimeline(ORIGIN, 5, 15000, (), (), markers)
    assert timeline.markers(0, 15000, width=560) == markers
    grouped = timeline.markers(0, 15000, width=560, group_bases=True)
    assert len(grouped) < len(markers) and grouped[-1].total == 37
    assert [s for group in grouped for s in group.starts] == [m.starts[0] for m in markers]
    assert timeline.markers(0, 1600, width=560, group_bases=True) == markers[:5]


def test_drop_and_keep_attempt_isolated_from_replays_and_openings(app, local, service):
    before = practice_state(service)
    store = BrowseStore(service.folder)
    store.publish([pair(1)], index.REVISION)
    with opened(app, service) as window:
        window.scan_replays = False
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(local.path))])
        drop = QDropEvent(
            QPointF(),
            Qt.DropAction.CopyAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        window.dropEvent(drop)
        assert drop.isAccepted()
        page = selected(app, window, True, ORIGIN)
        assert page.history and page.side.history.isChecked()
        assert not page.side.videos.isVisible() and not page.side.event.isVisible()
        assert "Not saved" in page.details.subtitle.text()
        assert page.details.command.text() == "Keep in history"
        assert not service.practice_history.cards()
        assert not any(b.isEnabled() for b in page.details.comparison.cards)
        assert not page.side.plan.isVisible()
        page.details.command.click()
        until(app, lambda: ORIGIN in page.members and not page.details.command.isVisible())
        assert service.practice_history.original(ORIGIN) == RAW
        assert service.replays.original(ORIGIN) is None
        page.side.matches.click()
        until(app, lambda: page.ready and not page.history and not page.selected)
        assert not page.side.list.count() and page.side.videos.isVisible()
        page.side.openings.click()
        assert not page.side.list.count()
        page.side.history.click()
        selected(app, window, True, ORIGIN)
        window.show_tickets(False, replays=True)
        discover = window.collections[False]
        until(app, lambda: discover.ready and not discover.jobs.tasks)
        assert not discover.side.history.isVisible()
        assert len(discover.deck.replays) == 1 and len(discover.deck.openings) == 2
        assert discover.deck.replays[0].key != ORIGIN
        assert practice_state(service) == before
