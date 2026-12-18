import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import TypeAdapter

from companion import discovery
from companion.model import Build, Cue, Producer, ReplayTrack
from companion.planning.benchmarks import fingerprint, milestones
from companion.planning.catalog import army_icons, presentation
from companion.planning.counts import counts_for
from companion.planning.inspection import encounters, milestone
from companion.planning.spec import LOOPS
from companion.replay_store import PAGE_SIZE, ReplayStore, patch_warning
from companion.service import Service
from companion.timeline import Pack
from companion.widgets import Preview
from companion.window import Window


def legacy(path, builds):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(TypeAdapter(list[Build]).dump_json(builds))


def sample(key="one", time=240):
    b = Build(
        name="Banshee · Clem",
        origin=key,
        source="Replay",
        creator=discovery.EVENTS["hsc29"].name,
        player="Clem",
        team=1,
        matchup="TvZ",
        map_name="Rainfall",
        version="5.0.15.95841",
        cues=[Cue(at=17, structure="Supply Depot"), Cue(at=39, structure="Barracks")],
    )
    b.track = ReplayTrack(
        signature=fingerprint(b),
        pid=1,
        end=10000,
        units={"SCV": ([0] * 12, []), "Banshee": ([round(time * LOOPS)], [])},
        buildings={"Command Center": ([0], [0], [], [])},
        target="Banshee",
        ready=round(time * LOOPS),
        tag="Harass",
        opponent="Reynor",
        played="2026-07-05",
    )
    return b


def test_pre_history_databases_keep_recorded_totals_settings_and_ids(tmp_path):
    build = sample()
    path = tmp_path / "library.sqlite"
    svc = Service(path)
    store = ReplayStore(tmp_path / "discover")
    try:
        key = svc.save(build)
        svc.use_default(key)
        store.replace("hsc29", build.creator, [build])
    finally:
        svc.engine.dispose()
    for source, table, column, version in (
        (path, "library", "data", 2),
        (store.path, "timelines", "payload", 5),
    ):
        with closing(sqlite3.connect(source)) as db, db:
            db.execute(f"UPDATE {table} SET {column}=json_remove({column},'$.track.producers')")
            db.execute(f"PRAGMA user_version={version}")
    other = Service(path)
    try:
        assert other.active == other.selected == key
        assert other.presets == svc.presets
        assert other.get(key) == ReplayStore(store.path.parent).load(1) == build
        assert counts_for(other.get(key)).units == build.track.units
        assert not other.get(key).track.producers
        assert len(list((tmp_path / "backups").glob("library-v2-*.sqlite"))) == 1
        assert len(list((tmp_path / "backups").glob("catalog-v5-*.sqlite"))) == 1
    finally:
        other.engine.dispose()


def test_icons_follow_evidence_not_renames_or_workers(service):
    assert army_icons(service.get(1)) == ("Marine", "Medivac")
    b = sample()
    b.name = "Viking"
    b.track.units["Hellion"] = ([1000] * 4, [])
    assert army_icons(b) == ("Hellion", "Banshee")
    b.track.units["Hellion"][1].extend([2000, 3000])
    assert army_icons(b) == ("Banshee",)
    b.track = None
    assert army_icons(b) == ()


def test_legacy_history_discards_stale_results_and_keeps_playhead(app, service, monkeypatch):
    # Control delivery order without network activity or sleeps.
    pending = []
    monkeypatch.setattr(
        "companion.widgets.local_source", lambda folder, build: (build.origin, False)
    )
    monkeypatch.setattr(
        "companion.widgets.Thread",
        lambda target, daemon: SimpleNamespace(start=lambda: pending.append(target)),
    )
    cc = Producer(kind="Command Center", start=0, ready=0, births=[(210, "SCV")])
    monkeypatch.setattr(
        "companion.widgets.local_producers",
        lambda path, *_: [cc] if path == "last" else [],
    )
    pack = Pack("")
    preview = Preview(overview=pack, folder=service.folder)
    preview.show()
    try:
        for key in ("first", "skipped", "last"):
            preview.load(sample(key), pack, service.settings)
            preview.history_delay.stop()
            preview.read_history()
        assert len(pending) == 1
        preview.jump_time(22)
        pending.pop(0)()
        assert len(pending) == 1 and not preview.history.rows
        pending.pop(0)()
        app.processEvents()
        assert preview.canvas.t == 22 and preview.history.rows == [cc]
        assert preview.history.counts == [1] and preview.history.isVisible()
        preview.load(sample("missing"), pack, service.settings)
        preview.history_delay.stop()
        preview.read_history()
        pending.pop(0)()
        app.processEvents()
        assert not preview.history.isVisible() and preview.overview.isVisible()
        assert preview.production.alive["SCV"] == 12
    finally:
        preview.close()


def test_patch_conflicts_are_specific_to_the_opening():
    b = sample()
    b.version = "5.0.13.92174"
    assert not patch_warning(b)
    b.track.units["Cyclone"] = ([1000], [])
    assert "Tech Lab" in patch_warning(b)
    b.version = "5.0.14"
    assert not patch_warning(b)
    b.track.units["Viking"] = ([1000], [])
    assert "Viking" in patch_warning(b)
    b.version = "5.0.17.98745"
    assert not patch_warning(b)
    b.track.units["SCV"] = ([0] * 8 + [100, 200, 300, 400], [])
    assert "8 starting" in patch_warning(b)


def test_legacy_patch_toggle_cannot_reintroduce_an_unverified_start(app, service):
    b = sample()
    b.version = "5.0.16.97425"
    b.track.units["SCV"] = ([0] * 8, [])
    legacy(service.folder / "discover" / "hsc29.json", [b])
    w = Window(service, False)
    try:
        w.show()
        w.show_discover()
        d = w.discover
        assert not d.rows
        d.compatible.click()
        assert not d.current and not d.rows
        d.current = b
        d.save()
        assert "12 verified" in d.warning.text() and len(service.builds) == 1
        d.reset()
        assert not d.rows
    finally:
        w.shutdown()
        w.close()


def test_marker_observed_only_and_edits_detach_track():
    b = Build.model_validate_json(sample().model_dump_json())
    assert not milestones(b)[0].practice_target
    assert "Banshee" not in counts_for(b).units_at(239.99)[0]
    assert counts_for(b).units_at(240)[0]["Banshee"] == 1
    assert presentation(b)[1] == "Harass"
    b.cues[0].at += 1
    assert counts_for(b) is None and not milestones(b) and not presentation(b)[1]


def test_simultaneous_units_not_total_births():
    units = {"Medivac": ([4900], []), "Widow Mine": ([4100, 4700], [4500])}
    cc = {"Command Center": ([0, 2020], [], [], [])}
    assert milestone(units, cc, False)[0] == "Medivac"
    units["Widow Mine"][0].append(5100)
    assert milestone(units, cc, False) == ("2 Mines + Medivac", 5100, "Harass")


def test_contact_rejects_reaper_and_own_cancellation():
    def birth(tag, pid, unit, x):
        return SimpleNamespace(
            name="UnitBornEvent",
            frame=0,
            unit_id=tag,
            unit_type_name=unit,
            control_pid=pid,
            location=(x, 0),
        )

    def kill(frame, tag, owner, killer, x):
        return SimpleNamespace(
            name="UnitDiedEvent",
            frame=frame,
            unit_id=tag,
            killing_player_id=owner,
            killing_unit_id=killer,
            location=(x, 0),
        )

    g = SimpleNamespace(
        tracker_events=[
            birth(1, 1, "CommandCenter", 0),
            birth(2, 2, "Nexus", 100),
            birth(3, 1, "Reaper", 0),
            birth(4, 1, "Marine", 0),
            birth(5, 2, "Probe", 100),
            birth(6, 2, "Probe", 100),
            birth(7, 1, "SCV", 0),
            birth(8, 1, "Bunker", 0),
            kill(2800, 5, 1, 3, 101),
            kill(2900, 8, 1, 8, 2),
            kill(3000, 6, 1, 4, 99),
            kill(3200, 7, 2, 2, 6),
        ]
    )
    assert encounters(g, 1, 3100) == (False, None, 3000)
    assert encounters(g, 1, 3200)[1] == (3200, "SCV lost")


def test_search_and_comparison_skip_wrong_patch_and_disruption(tmp_path):
    games = [sample(str(i), 240 + i) for i in range(6)]
    games[4].version = "older"
    games[5].track.disruption = "SCV lost"
    store = ReplayStore(tmp_path)
    store.replace("hsc29", games[0].creator, games)
    assert "-2.0s" in store.comparison(games[0])
    assert (
        store.page(
            query="Clem Rainfall Banshee", matchup="TvZ", tag="Harass", compatible=False
        ).matches
        == 5
    )
    assert store.page(matchup="TvP", clean=False).matches == 0
    store.replace("hsc29", games[0].creator, games[1:3])
    assert "median" not in store.comparison(games[0])


def test_untrusted_or_unlisted_player_skipped(monkeypatch):
    player = SimpleNamespace(
        is_human=True,
        team=SimpleNamespace(number=1),
        play_race="Terran",
        region="eu",
        toon_id=42,
        name="Clem",
    )
    enemy = SimpleNamespace(is_human=True, team=SimpleNamespace(number=2), play_race="Zerg")
    g = SimpleNamespace(players=[player, enemy], frames=12000)
    monkeypatch.setattr(discovery, "decode_replay", lambda data: g)
    monkeypatch.setattr(discovery, "replay_builds", lambda *_: [sample()])
    event = discovery.EVENTS["hsc29"]
    assert not list(discovery.candidates(b"", event))
    player.toon_id = 3141896
    assert len(list(discovery.candidates(b"", event))) == 1
    player.region = "us"
    assert not list(discovery.candidates(b"", event))
    player.region = "eu"
    enemy.is_human = False
    assert not list(discovery.candidates(b"", event))


def test_sync_pins_download_and_does_not_replace_catalog_on_failure(tmp_path, monkeypatch):
    payload = b"example"
    digest = sha256(payload).hexdigest()
    ev = discovery.Event(sample().creator, {}, {"tournament": digest}, "1 MB")
    monkeypatch.setitem(discovery.EVENTS, "hsc29", ev)
    monkeypatch.setattr(discovery, "candidates", lambda *_: [sample()])

    def fetch(content):
        return discovery.sync(
            tmp_path,
            "hsc29",
            lambda _: None,
            lambda: None,
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=content)),
        )

    assert fetch(payload) == (1, 0)
    assert fetch(b"wrong") == (1, 0)  # uses cached file
    (tmp_path / "files" / digest).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="verified"):
        fetch(b"wrong")
    store = ReplayStore(tmp_path)
    assert store.load(store.page().rows[0].id).origin == "one"


def test_zenodo_only_uses_expected_pack_and_origin():
    archive_name = "2024_05_EWC.zip"

    def api(req):
        assert str(req.url) == discovery.ZENODO
        return httpx.Response(
            200,
            json={
                "files": [
                    {
                        "key": archive_name,
                        "size": 35464055,
                        "links": {"self": "https://example.invalid/"},
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(api)) as client:
        assert (
            discovery.source(client, archive_name, lambda: None)
            == discovery.ZENODO + "/files/" + archive_name + "/content"
        )
        with pytest.raises(ValueError, match="changed"):
            discovery.source(client, "unlisted.zip", lambda: None)


@pytest.fixture
def practice_sources(monkeypatch):
    from companion.browsing.store import BrowseStore

    # These synthetic timing tracks stand in for the practice sides of indexed pairs.
    origins = {"one", "flagged", *(str(i) for i in range(PAGE_SIZE + 1))}
    monkeypatch.setattr(BrowseStore, "verified_origins", lambda self: set(origins))


def test_empty_discover_download_and_filter(app, service, monkeypatch, practice_sources):
    import time

    def sync(folder, key, progress, check):
        check()
        progress("Reading")
        b = sample()
        b.creator = discovery.EVENTS[key].name
        return ReplayStore(folder).replace(key, b.creator, [b], check), 0

    monkeypatch.setattr(discovery, "sync", sync)
    w = Window(service, False)
    try:
        w.show()
        w.show_discover()
        d = w.discover
        assert not d.current and d.fetch.isVisible()
        d.fetch.click()
        deadline = time.monotonic() + 3
        while d.cancel and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.005)
        assert d.current and d.current.player == "Clem"
        d.matchup.setCurrentText("TvP")
        assert not d.current and d.blank.isVisible()
        d.reset()
        assert d.current and d.preview.isVisible()
        assert len(service.builds) == 1
    finally:
        w.shutdown()
        w.close()


def test_dense_replay_can_be_inspected_without_changing_overlay(app, service, practice_sources):
    b = sample()
    b.cues += [
        Cue(at=245 + i * 0.25, structure=kind)
        for i, kind in enumerate(["Refinery", "Factory", "Supply Depot", "Barracks"])
    ]
    b.track.signature = fingerprint(b)
    legacy(service.folder / "discover" / "hsc29.json", [b])
    speed = service.settings.speed
    w = Window(service, False)
    try:
        w.show()
        w.show_discover()
        d = w.discover
        assert d.dense and d.preview.isVisible() and not hasattr(d, "view")
        d.preview.slider.setValue(245000)
        assert d.preview.canvas.t == 245
        assert d.add.text() == "Review opening"
        assert service.settings.speed == speed
    finally:
        w.shutdown()
        w.close()


def test_preview_isolated_and_add_does_not_arm_or_duplicate(app, service, practice_sources):
    b = sample()
    b.cues.append(Cue(at=90, structure="Orbital Command"))
    b.cues.append(Cue(at=100, structure="Reactor", parent="Barracks"))
    b.track.signature = fingerprint(b)
    flagged = sample("flagged")
    flagged.track.disruption = "SCV lost"
    legacy(service.folder / "discover" / "hsc29.json", [b, flagged])
    w = Window(service, False)
    try:
        w.show()
        w.show_discover()
        app.processEvents()
        d = w.discover
        assert d.isVisible() and len(d.rows) == 1
        assert d.preview.production.alive["Banshee"] == 1
        d.preview.recall.click()
        assert d.preview.drill.isVisible()
        assert len(d.preview.cues) == 4 and d.preview.drill.progress.maximum() == 2
        assert set(d.preview.drill.choices.buttons) == {"Supply Depot", "Barracks"}
        for name in ("Supply Depot", "Barracks"):
            d.preview.drill.choices.buttons[name].click()
        assert d.preview.drill.session.finished and len(service.builds) == 1
        d.preview.drill.exit.click()
        d.clean.click()
        assert len(d.rows) == 2
        d.search.setText("absent")
        assert not d.rows and not d.current
        d.reset()
        d.preview.slider.setValue(10000)
        assert d.preview.production.alive == {"SCV": 12}
        assert service.active == service.selected == 1 and len(service.builds) == 1
        d.add.click()
        assert (
            w.library_tab.isChecked()
            and w.collections[True].isVisible()
            and service.active == 1
            and service.selected == 2
        )
        w.show_discover()
        assert w.discover.add.text() == "Open in Library"
        w.discover.add.click()
        assert len(service.builds) == 2
        other = Service(Path(service.folder) / "library.sqlite")
        try:
            assert counts_for(other.get(2)).units_at(240)[0]["Banshee"] == 1
        finally:
            other.engine.dispose()
    finally:
        w.shutdown()
        w.close()


def test_migration_is_atomic_per_event_and_runs_once(tmp_path):
    store = ReplayStore(tmp_path)
    original = sample()
    path = tmp_path / "hsc29.json"
    legacy(path, [original])
    legacy(
        tmp_path / "hsc28.json",
        [original.model_copy(update={"creator": discovery.EVENTS["hsc28"].name}), original],
    )
    assert store.migrate(discovery.EVENTS) == [discovery.EVENTS["hsc28"].name]
    assert store.events() == {"hsc29"}
    assert path.is_file()
    replacement = sample("newer")
    store.replace("hsc29", original.creator, [replacement])
    reopened = ReplayStore(tmp_path)
    reopened.migrate(discovery.EVENTS)
    assert reopened.load(reopened.page().rows[0].id) == replacement


def test_rebuild_rollback_and_concurrent_reader(tmp_path):
    store = ReplayStore(tmp_path)
    b = sample()
    store.replace("hsc29", b.creator, [b, b])
    old = store.page()
    assert old.total == 1

    def interrupted():
        yield sample("next")
        assert store.page() == old
        raise RuntimeError("cancel")

    with pytest.raises(RuntimeError, match="cancel"):
        store.replace("hsc29", b.creator, interrupted())
    assert store.page() == old
    assert store.load(old.rows[0].id) == b


def test_catalog_sort_precedes_paging_and_preserves_filters(service):
    store = ReplayStore(service.folder / "discover")
    games = [sample(str(i), time=240) for i in range(PAGE_SIZE + 2)]
    games[-1].version = "5.0.9.95432"
    games[-2].version = "5.0.14.100000"
    games[-3].version = "5.0.14.97543"
    games[-4].version = "unknown"
    games[-5].track.played = "2024-02-11"
    games[-6].player = "ByuN"
    for game in games:
        game.track.signature = fingerprint(game)
    store.replace("hsc29", games[0].creator, games)

    def page(sort, descending, offset=0, **filters):
        return store.page(
            sort=sort, descending=descending, offset=offset, compatible=False, **filters
        ).rows

    assert [row.version for row in page("Patch", False)[:3]] == [
        "5.0.9.95432",
        "5.0.14.97543",
        "5.0.14.100000",
    ]
    for direction in (False, True):
        first = page("Patch", direction)
        last = page("Patch", direction, PAGE_SIZE)
        assert last[-1].version == "unknown"
        assert len({row.id for row in first + last}) == len(games)
    assert page("Date", False)[0].played == "2024-02-11"
    assert page("Player", False)[0].player == "ByuN"
    assert len(page("Tag", True, query="ByuN")) == 1
    assert not page("Map", False, matchup="TvP")


def test_paging_only_deserializes_selected_replay(app, service, monkeypatch, practice_sources):
    store = ReplayStore(service.folder / "discover")
    games = [sample(str(i)) for i in range(PAGE_SIZE + 1)]
    games[-1].name = "Unique %_ß"
    store.replace("hsc29", games[0].creator, games)
    assert store.page(query="%_SS").matches == 1
    assert store.page(query="clem " * 70).matches == len(games)
    loads = []
    load = ReplayStore.load

    def counted(self, row_id):
        loads.append(row_id)
        return load(self, row_id)

    monkeypatch.setattr(ReplayStore, "load", counted)
    w = Window(service, False)
    try:
        w.show()
        w.show_discover()
        d = w.discover
        assert len(loads) == 1 and d.list.count() == PAGE_SIZE
        d.populate()
        assert len(loads) == 1
        d.next_page.click()
        assert len(loads) == 2 and d.list.count() == 1
        assert d.current.name == games[-1].name
        d.previous.click()
        assert len(loads) == 3 and d.current.origin == "0"
        d.search.setText("unique")
        assert d.current.name == games[-1].name
        assert not d.pager.isVisible()
    finally:
        w.shutdown()
        w.close()
