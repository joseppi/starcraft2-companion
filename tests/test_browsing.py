"""Synthetic tracker, verified-local cache and saved opening regression coverage."""

import io
from datetime import datetime
from hashlib import sha256
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from test_attack_stream import order

from companion import discovery
from companion.browsing import index
from companion.browsing.extract import Ineligible, extract, read_openings, tracker_reader
from companion.browsing.openings import LOCAL, RACES
from companion.browsing.store import BrowseStore
from companion.opponents.tracker import STARTS
from companion.planning.reference import GAME5_HASH
from companion.play.session import Opening
from companion.play.timing import coaching_build, selected_targets
from companion.replay_store import PAGE_SIZE
from tools.replay_references import path_for

ORIGIN = "a" * 64


def event(name, frame, tag=None, pid=None, kind="", **extra):
    return SimpleNamespace(
        name=name, frame=frame, unit_id=tag, unit_type_name=kind, control_pid=pid, pid=pid, **extra
    )


def game(left="Terran", right="Zerg", *, events=(), workers=(12, 12)):
    players = []
    tracker = []
    # Distinct team numbers in reverse order. PID, not team number or
    # position in a roster, identifies the participant.
    for i, race in enumerate((left, right)):
        pid = (2, 5)[i]
        players.append(
            SimpleNamespace(
                name=("Alpha", "Beta")[i],
                play_race=race,
                pick_race="Random",
                pid=pid,
                region="eu",
                toon_id=pid * 10,
                team_id=2 - i,
            )
        )
        tag = pid * 100
        for kind, n in STARTS[race].items():
            for _ in range(workers[i] if n == 12 else n):
                tag += 1
                tracker.append(event("UnitBornEvent", 0, tag, pid, kind, location=(100 * i, 0)))
    tracker.extend(events)
    return SimpleNamespace(
        speed="Faster",
        frames=12000,
        players=players,
        tracker_events=sorted(tracker, key=lambda e: e.frame),
        date=datetime(2024, 2, 1),
        release_string="old recording",
        map_name="Early Map",
    )


@pytest.mark.parametrize("left", RACES)
@pytest.mark.parametrize("right", RACES)
def test_both_perspectives_including_mirrors(left, right, monkeypatch):
    replay = game(left, right)
    monkeypatch.setitem(
        discovery.EVENTS, "cup", discovery.Event("Summer Cup", {20: "Known"}, {}, "0 MB")
    )
    a, b = extract(replay, ORIGIN, "cup")
    assert a.card.matchup == f"{left[0]}v{right[0]}"
    assert b.card.matchup == f"{right[0]}v{left[0]}"
    assert a.card.player == b.card.opponent == "Known"
    assert b.card.player == a.card.opponent == "Beta"
    assert a.card.id == f"{ORIGIN}:2" and b.card.id == f"{ORIGIN}:5"
    assert not a.steps and not b.steps and not a.card.tag
    assert a.card.team == 2 and b.card.team == 1
    replay.players[0].region = "us"
    assert extract(replay, ORIGIN, "cup")[0].card.player == "Alpha"


@pytest.mark.parametrize("counts", [(8, 12), (12, 8), (8, 8), (13, 12), (12, 11), (0, 12), (12, 0)])
def test_bad_start_excludes_the_whole_game(counts):
    replay = game("Zerg", "Terran", workers=counts)
    replay.tracker_events.append(event("UnitBornEvent", 1, 1000, 2, "Drone"))
    with pytest.raises(Ineligible):
        extract(replay, ORIGIN)


def test_require_distinct_workers_and_opposing_players():
    replay = game()
    replay.tracker_events[0].unit_id = replay.tracker_events[1].unit_id
    with pytest.raises(Ineligible):
        extract(replay, ORIGIN)
    replay = game()
    replay.tracker_events[0].unit_id = 501
    with pytest.raises(Ineligible):
        extract(replay, ORIGIN)
    replay = game()
    replay.players[1].team_id = 2
    with pytest.raises(Ineligible, match="1v1"):
        extract(replay, ORIGIN)
    replay = game()
    replay.players[1].play_race = "Random"
    with pytest.raises(Ineligible):
        extract(replay, ORIGIN)


def test_localized_play_race_still_requires_verified_drone_tags():
    from companion.opponents.tracker import participants

    for number in (12, 8):
        replay = game("Zerg", "Zerg", workers=(12, number))
        replay.players[1].play_race = "Зерги"
        if number == 12:
            assert participants(replay)[replay.players[1].pid].play_race == "Zerg"
            assert extract(replay, ORIGIN)[1].card.matchup == "ZvZ"
            assert replay.players[1].play_race == "Зерги"
        else:
            with pytest.raises(ValueError, match="12-worker"):
                participants(replay)
            with pytest.raises(Ineligible):
                extract(replay, ORIGIN)


def test_current_and_reviewed_aliases_keep_the_replay_name_searchable(monkeypatch):
    replay = game("Protoss", "Zerg")
    monkeypatch.setitem(
        discovery.EVENTS, "known", discovery.Event("Known cup", {20: "Local alias"}, {}, "0 MB")
    )
    a, b = extract(replay, ORIGIN)
    assert a.card.player == b.card.opponent == "Local alias"
    assert "alpha" in a.card.search and "alpha" in b.card.search
    monkeypatch.setitem(
        discovery.EVENTS, "other", discovery.Event("Other", {20: "Ambiguous"}, {}, "0 MB")
    )
    assert extract(replay, ORIGIN)[0].card.player == "Alpha"
    assert extract(replay, ORIGIN, "known")[0].card.player == "Local alias"


@pytest.mark.parametrize(
    ("kind", "at", "n", "expected"),
    [
        ("Mutalisk", 8500, 3, "Harass"),
        ("Mutalisk", 8900, 3, ""),
        ("Zergling", 4000, 10, "Pressure"),
        ("Zergling", 4800, 10, "Standard"),
        ("Baneling", 4500, 2, "Timing"),
        ("Roach", 3000, 2, "Standard"),
    ],
)
def test_strategy_counts_only_the_player_and_its_early_products(kind, at, n, expected):
    events = [event("UnitBornEvent", at, 40 + i, 2, kind) for i in range(n)]
    events += [
        event("UnitInitEvent", 750, 62, 5, "Gateway", location=(10, 0)),
        event("UnitDoneEvent", 1400, 62),
    ]
    a, b = extract(game("Zerg", "Protoss", events=events), ORIGIN)
    assert a.card.tag == expected and b.card.tag == "Proxy"
    assert a.production(at)[kind] == n


@pytest.mark.parametrize(
    ("third", "complete", "expected"),
    [(4032, True, "Timing"), (4033, True, "Standard"), (3800, False, "Standard")],
)
def test_early_barracks_timing_needs_three_confirmed_starts(third, complete, expected):
    events = []
    for tag, at in enumerate((850, 1070, third), 30):
        events.append(event("UnitInitEvent", at, tag, 2, "Barracks", location=(4, 9)))
        if complete or tag != 32:
            events.append(event("UnitDoneEvent", at + 1040, tag))
    events.append(event("UnitBornEvent", 2850, 70, 2, "Reaper"))
    terran, other = extract(game(events=events), ORIGIN)
    assert terran.card.tag == expected and not other.card.tag


@pytest.mark.parametrize(
    ("first", "at", "terran_tag", "protoss_tag"),
    [
        ("Liberator", 6720, "Harass", "Harass"),
        ("VikingFighter", 6721, "Standard", "Standard"),
        ("Banshee", 6870, "Harass", "Standard"),
    ],
)
def test_standard_fallback_uses_early_air_order_and_completed_dark_templar(
    first, at, terran_tag, protoss_tag
):
    events = [
        event("UnitBornEvent", 5500, 51, 2, first),
        event("UnitBornEvent", 6010, 52, 2, "Liberator"),
        event("UnitBornEvent", 6130, 58, 5, "DarkTemplar"),
        event("UnitBornEvent", at, 59, 5, "DarkTemplar"),
    ]
    terran, protoss = extract(game("Terran", "Protoss", events=events), ORIGIN)
    assert (terran.card.tag, protoss.card.tag) == (terran_tag, protoss_tag)


def test_addons_flights_and_cancelled_orders_do_not_become_extra_buildings():
    replay = game(
        events=[
            event("UnitInitEvent", 200, 1, 2, "CommandCenter", location=(10, 0)),
            event("UnitDiedEvent", 450, 1),
            event("UnitInitEvent", 900, 2, 2, "Barracks", location=(90, 5)),
            event("UnitDoneEvent", 1400, 2),
            event("UnitInitEvent", 1410, 3, 2, "BarracksReactor"),
            event("UnitDoneEvent", 1900, 3),
            event("UnitTypeChangeEvent", 2040, 2, None, "BarracksFlying"),
            event("UnitTypeChangeEvent", 2040, 3, None, "Reactor"),
            event("UnitTypeChangeEvent", 2500, 2, None, "Barracks"),
            event("UnitTypeChangeEvent", 2520, 3, None, "FactoryReactor"),
            event("UnitInitEvent", 9870, 4, 2, "SupplyDepot"),
            event("UnitDoneEvent", 10350, 4),
            event("UnitInitEvent", 10800, 8, 2, "Refinery"),
            event("UnitDoneEvent", 11000, 8),
        ]
    )
    a, b = extract(replay, ORIGIN)
    assert a.card.tag == "Proxy" and not b.card.tag
    assert a.card.name.startswith("1-0-0")
    assert [(s.frame, s.name, s.action, s.ready) for s in a.steps] == [
        (900, "Barracks", "Build", 1400),
        (1410, "Barracks Reactor", "Build", 1900),
        (2040, "Barracks", "Relocate", 2500),
        (2520, "Factory Reactor", "Attach", None),
        (9870, "Supply Depot", "Build", 10350),
    ]


def test_gateways_warp_ins_research_simultaneous_units_and_hallucinations():
    replay = game(
        "Protoss",
        "Protoss",
        events=[
            event("UnitInitEvent", 200, 1, 2, "Gateway"),
            event("UnitDoneEvent", 600, 1),
            event("UnitBornEvent", 800, 2, 2, "Sentry"),
            event("UnitBornEvent", 900, 3, 2, "Phoenix", producer_id=2),
            event("UnitTypeChangeEvent", 1020, 1, None, "WarpGate"),
            event("UpgradeCompleteEvent", 1020, pid=2, upgrade_type_name="WarpGateResearch"),
            event("UpgradeCompleteEvent", 1020, pid=2, upgrade_type_name="SprayProtoss"),
            event("UnitInitEvent", 1040, 4, 2, "Stalker"),
            event("UnitInitEvent", 1040, 5, 2, "Stalker"),
            event("UnitInitEvent", 1040, 6, 2, "Stalker"),
            event("UnitDoneEvent", 1100, 5),
            event("UnitDoneEvent", 1100, 4),
            event("UnitDoneEvent", 1100, 4),
            event("UnitDiedEvent", 1101, 6),
            event("UnitDiedEvent", 1300, 5),
            event("UnitBornEvent", 2100, 7, 5, "Oracle"),
            event("UnitBornEvent", 2100, 7, 5, "Oracle"),
            event("UnitInitEvent", 2200, 8, 2, "Archon"),
            event("UnitDoneEvent", 2400, 8),
            event("UpgradeCompleteEvent", 2800, pid=2, upgrade_type_name="BlinkTech"),
        ],
    )
    a, b = extract(replay, ORIGIN)
    assert a.card.tag == "Timing" and b.card.tag == "Harass"
    assert a.production(1000) == {"Sentry": 1}
    assert a.production(3000) == {"Sentry": 1, "Stalker": 2, "Archon": 1}
    assert b.production(3000) == {"Oracle": 1}
    assert [(s.action, s.name) for s in a.steps if s.frame == 1020] == [
        ("Morph", "Warp Gate"),
        ("Upgrade", "Warp Gate research"),
    ]
    assert [s.count for s in a.steps if s.name == "Stalker"] == [2]


def test_zerg_morphs_overlords_and_unambiguous_food_only():
    replay = game(
        "Zerg",
        "Zerg",
        events=[
            event("UnitBornEvent", 25, 1, 2, "Larva"),
            event("UnitTypeChangeEvent", 60, 1, None, "Egg"),
            event("PlayerStatsEvent", 60, pid=2, food_used=13),
            event("UnitBornEvent", 220, 2, 2, "Overlord", producer_id=1),
            event("UnitInitEvent", 400, 3, 2, "Hatchery"),
            event("UnitDoneEvent", 1000, 3),
            event("UnitInitEvent", 470, 4, 2, "ExtractorRich"),
            event("UnitDoneEvent", 730, 4),
            event("UnitTypeChangeEvent", 1300, 3, None, "Lair"),
            event("UnitBornEvent", 1400, 5, 2, "Roach"),
            event("UnitTypeChangeEvent", 1500, 5, None, "RavagerCocoon"),
            event("UnitTypeChangeEvent", 1600, 5, None, "Roach"),
            event("UnitTypeChangeEvent", 1700, 5, None, "RavagerCocoon"),
            event("UnitTypeChangeEvent", 1900, 5, None, "Ravager"),
            event("UnitTypeChangeEvent", 2000, 2, None, "OverlordCocoon"),
            event("UnitTypeChangeEvent", 2400, 2, None, "Overseer"),
            event("UpgradeCompleteEvent", 2400, pid=2, upgrade_type_name="zerglingmovementspeed"),
            event("UnitBornEvent", 2500, 6, 2, "Drone"),
            event("UnitBornEvent", 3000, 7, 5, "Overlord"),
            event("UnitInitEvent", 3100, 8, 5, "Hatchery"),
            event("UnitDoneEvent", 4300, 8),
            event("UnitInitEvent", 3300, 9, 5, "Hatchery"),
            event("UnitDoneEvent", 4700, 9),
        ],
    )
    a, b = extract(replay, ORIGIN)
    assert a.card.tag == "Pressure" and b.card.tag == "Eco"
    assert [s.name for s in a.steps] == [
        "Overlord",
        "Hatchery",
        "Extractor",
        "Lair",
        "Roach",
        "Ravager",
        "Overseer",
        "Metabolic Boost",
    ]
    assert a.steps[0].frame == 60 and a.steps[0].ready == 220 and a.steps[0].supply == 13
    assert a.steps[1].supply is None
    assert b.steps[0].name == "Overlord" and b.steps[0].frame == 3000 and b.steps[0].ready is None
    assert a.production(2400) == {"Roach": 1, "Ravager": 1, "Overseer": 1}


def test_verified_archives_cache_duplicate_imports_and_resume(tmp_path, monkeypatch):
    folder = tmp_path / "discover/files"
    folder.mkdir(parents=True)
    pack = io.BytesIO()
    with ZipFile(pack, "w") as z:
        for i in range(4):
            z.writestr(f"../{i}.SC2Replay", str(i).encode())
        z.writestr("ignore.txt", "0")
    payload = pack.getvalue()
    digest = sha256(payload).hexdigest()
    monkeypatch.setitem(
        discovery.EVENTS, "cup", discovery.Event("Summer Cup", {}, {"doc": digest}, "1 MB", True)
    )
    (folder / digest).write_bytes(payload)
    (folder / "unknown.zip").write_bytes(b"not on manifest")
    (folder / ("e" * 64)).write_bytes(payload)
    (folder / "local.SC2Replay").write_bytes(b"1")
    store = BrowseStore(tmp_path)
    seen = []

    def read(data, origin, event, *, reader):
        seen.append(data)
        return extract(game("Zerg", "Zerg", workers=(12, 8 if data == b"0" else 12)), origin, event)

    monkeypatch.setattr(index, "read_openings", read)
    partial = index.scan(store, tmp_path, cancelled=lambda: len(seen) >= 2)
    assert partial.cancelled and store.counts() == {"Zerg": 2}
    assert partial.skipped["Eight-worker start"] == 1
    report = index.scan(store, tmp_path)
    assert report.skipped == {"Checksum mismatch": 1, "Unverified tournament file": 1}
    assert store.counts() == {"Zerg": 6}
    assert (
        store.page("Zerg", event="cup", matchup="ZvZ", query="Summer alpha Early Map").matches == 6
    )
    assert store.page("Protoss").total == 0
    assert seen == [b"0", b"1", b"2", b"3"]
    assert not (tmp_path / "0.SC2Replay").exists()
    assert index.scan(store, tmp_path).cached == 2
    assert len(seen) == 4


def test_atomic_index_and_saved_timeline_survive_reindex_and_restart(tmp_path):
    store = BrowseStore(tmp_path)
    pair = extract(game(events=[event("UnitBornEvent", 2000, 1, 5, "Queen")]), ORIGIN)
    store.publish([(ORIGIN, LOCAL, "", pair)], 1)
    with pytest.raises(ValueError):
        store.publish([(ORIGIN, LOCAL, "", pair[:1])], 1)
    with pytest.raises(ValueError):
        store.publish([(ORIGIN, LOCAL, "Other or unverified start", pair)], 1)
    with pytest.raises(ValueError):
        store.publish([(ORIGIN, LOCAL, "", pair), (ORIGIN, "wrong", "", pair)], 1)
    assert store.counts() == {"Terran": 1, "Zerg": 1}
    key = pair[1].card.id
    store.save(key)
    store.edit(key, name="Custom name", favorite=True)
    store.save(key)
    store.publish([(ORIGIN, LOCAL, "", extract(game(), ORIGIN))], 2)
    other = BrowseStore(tmp_path)
    assert other.library("Terran") == []
    saved = other.load(key, saved=True)
    assert saved.card.favorite and saved.card.name == "Custom name" and saved.steps == pair[1].steps
    assert not other.load(key).steps and not other.load(key).card.favorite
    other.remove(key)
    assert not store.library("Zerg") and store.load(key).card.id == key
    with store.connect() as db:
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("PRAGMA quick_check").fetchone() == ("ok",)


def test_loose_replay_then_verified_tournament_enriches_both_sides_without_duplicates(
    tmp_path, monkeypatch
):
    source = b"MPQ standalone example"
    origin = sha256(source).hexdigest()
    home = tmp_path / "profile"
    project = tmp_path / "project"
    folder = home / "discover/files"
    folder.mkdir(parents=True)
    (folder / origin).write_bytes(source)
    tournament = project / "replays/tournaments"
    tournament.mkdir(parents=True)
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("a.SC2Replay", source)
    payload = data.getvalue()
    monkeypatch.setitem(
        discovery.EVENTS,
        "cup",
        discovery.Event(
            "Autumn Cup", {20: "Known"}, {"doc": sha256(payload).hexdigest()}, "1 MB", True
        ),
    )
    (tournament / "verified.zip").write_bytes(payload)
    (tournament / "verified-copy.zip").write_bytes(payload)
    trials = project / "local/replay-opponents/recordings"
    trials.mkdir(parents=True)
    (trials / "peer.SC2Replay").write_bytes(b"synthetic trial")
    # Neither a generated trial nor a nested untrusted file is a source.
    (folder / "nested").mkdir()
    (folder / "nested" / "game.SC2Replay").write_bytes(b"nested")
    store = BrowseStore(home)

    def read(data, sha, event, *, reader):
        assert data == source and sha == origin
        return extract(game("Protoss", "Zerg"), sha, event)

    monkeypatch.setattr(index, "read_openings", read)
    report = index.scan(store, home, project=project)
    assert report.files == 3 and report.added == 2 and report.duplicates == 2
    assert store.counts() == {"Protoss": 1, "Zerg": 1}
    assert store.page("Protoss", query="Known Autumn Alpha").matches == 1
    assert store.page("Zerg", event="cup").rows[0].opponent == "Known"
    assert index.scan(store, home, project=project).cached == 3
    assert (folder / origin).read_bytes() == source and (
        tournament / "verified.zip"
    ).read_bytes() == payload


def test_exclusion_is_persisted_without_counting_either_player(tmp_path):
    store = BrowseStore(tmp_path)
    pair = extract(game("Zerg", "Terran"), ORIGIN)
    store.publish([(ORIGIN, LOCAL, "", pair)], 1)
    store.save(pair[0].card.id)
    store.publish([(ORIGIN, LOCAL, "Other or unverified start", ())], 2)
    assert not store.counts() and not store.events("Zerg")
    assert not store.page("Terran").total and not store.page("Zerg").total
    assert not store.library("Zerg")
    assert store.load(pair[0].card.id, saved=True) == pair[0]
    assert not store.indexed(1)[1] and store.indexed(2)[1] == {ORIGIN: LOCAL}


def test_sort_and_filter_before_pagination(tmp_path):
    store = BrowseStore(tmp_path)
    rows = []
    for i in range(PAGE_SIZE + 2):
        sha = f"{i:064x}"
        replay = game("Zerg", "Protoss")
        replay.players[0].name = f"Zed {PAGE_SIZE + 1 - i:03d}"
        rows.append((sha, LOCAL, "", extract(replay, sha)))
    store.publish(rows, 1)
    page = store.page("Zerg", sort="Player")
    assert page.matches == PAGE_SIZE + 2 and page.rows[0].player == "Zed 000"
    assert len(store.page("Zerg", sort="Player", offset=PAGE_SIZE).rows) == 2
    last = store.page("Zerg", sort="Player", focus=f"{0:064x}:2")
    assert last.offset == PAGE_SIZE and last.rows[-1].id == f"{0:064x}:2"
    assert store.page("Zerg", sort="Player", offset=PAGE_SIZE, query="early 000").offset == 0
    assert store.page("Zerg", query="Zed 001").matches == 1
    assert store.page("Zerg", vod_origins=[rows[0][0]]).matches == 1
    assert store.page("Zerg", tag="Proxy").matches == 0
    assert store.page("Protoss", query="Zed 001", matchup="PvZ").matches == 1


def test_installed_application_never_guesses_a_project_outside_the_checkout(tmp_path, monkeypatch):
    executable = tmp_path / "dist/SC2Companion/SC2Companion.exe"
    monkeypatch.setattr(index.sys, "frozen", True, raising=False)
    monkeypatch.setattr(index.sys, "executable", str(executable))
    assert index.project_root() is None
    (tmp_path / "launch.pyw").touch()
    assert index.project_root() == tmp_path
    monkeypatch.setattr(index.sys, "executable", str(tmp_path / "apps/Companion/app.exe"))
    assert index.project_root() is None


def test_only_confirmed_direct_research_orders_become_practice_cues():
    replay = game(
        "Protoss",
        "Zerg",
        events=[
            event("UnitInitEvent", 120, 600, 2, "Pylon"),
            event("UnitDoneEvent", 520, 600),
            event("UnitInitEvent", 800, 601, 2, "Gateway"),
            event("UnitDoneEvent", 1400, 601),
            event("UpgradeCompleteEvent", 1100, pid=2, upgrade_type_name="WarpGateResearch"),
            event("UpgradeCompleteEvent", 1400, pid=5, upgrade_type_name="ZerglingMovementSpeed"),
            event("UpgradeCompleteEvent", 1500, pid=2, upgrade_type_name="BlinkTech"),
            event("UpgradeCompleteEvent", 1700, pid=2, upgrade_type_name="Charge"),
            event(
                "UpgradeCompleteEvent", 1800, pid=2, upgrade_type_name="ProtossGroundWeaponsLevel1"
            ),
            event("UpgradeCompleteEvent", 11000, pid=2, upgrade_type_name="ProtossShieldsLevel1"),
            event("UpgradeCompleteEvent", 11500, pid=5, upgrade_type_name="ZergMeleeWeaponsLevel1"),
        ],
    )
    replay.game_events = [
        order(330, "ResearchWarpGate", name="BasicCommandEvent"),
        order(331, "ResearchWarpGate", name="UpdateTargetUnitCommandEvent"),
        order(440, "ResearchMetabolicBoost", pid=5, name="BasicCommandEvent"),
        order(490, "ResearchBlink", name="BasicCommandEvent", flags=2),  # queued
        order(500, "ResearchCharge", pid=5, name="BasicCommandEvent"),  # wrong player
        order(530, "ResearchPsiStorm", name="BasicCommandEvent"),  # never finished
        order(800, "UpgradeGroundWeapons1", name="BasicCommandEvent"),
        order(8500, "UpgradeShields1", name="BasicCommandEvent"),
        order(9000, "EvolveMeleeAttacks1", pid=5, name="BasicCommandEvent"),
        order(10100, "UpgradeShields1", name="BasicCommandEvent"),  # retry outside the opening
    ]
    left, right = extract(replay, ORIGIN)
    assert [(o.frame, o.name) for o in left.card.research] == [
        (330, "Warp Gate research"),
        (800, "Protoss Ground Weapons Level 1"),
    ]
    assert [(o.frame, o.ready) for o in right.card.research] == [(440, 1400), (9000, 11500)]
    _, targets = selected_targets(coaching_build(Opening.shared(left.card).recorded(left)))
    assert [t for _, t in targets.values()] == [120, 330, 800, 800]
    assert list(targets)[-2:] == [("Protoss Ground Weapons Level 1", 1), ("Gateway", 1)]
    assert targets["Warp Gate research", 1][0].supply is None
    assert any(step.name == "Blink" and step.frame == 1500 for step in left.steps)
    replay.tracker_only = True
    assert all(not rec.card.research for rec in extract(replay, ORIGIN))


def test_game_five_positions_and_timings_when_locally_available():
    path = path_for(GAME5_HASH)
    if not path.is_file():
        pytest.skip("Optional local ByuN vs Dark replay")
    data = path.read_bytes()
    assert sha256(data).hexdigest() == GAME5_HASH
    byun, dark = read_openings(data, GAME5_HASH)
    assert byun.card.name == "ByuN · 2-1-1 vs Dark" and byun.card.tag == "Timing"
    assert byun.card.creator == dark.card.creator == "WCS Global Finals · 2016"
    assert dark.card.player == "Dark" and dark.card.matchup == "ZvT" and not dark.card.reviewed
    assert [(s.frame, s.name) for s in byun.steps[:3]] == [
        (382, "Supply Depot"),
        (895, "Barracks"),
        (988, "Refinery"),
    ]
    assert [(s.frame, s.name) for s in dark.steps[:4]] == [
        (674, "Overlord"),
        (997, "Extractor"),
        (1115, "Spawning Pool"),
        (1766, "Hatchery"),
    ]
    assert byun.production(6127)["Medivac"] == 2
    assert any(s.frame == 4153 and s.name == "Metabolic Boost" for s in dark.steps)
    assert [(r.name, r.frame, r.ready) for r in byun.card.research] == [
        ("Stimpack", 3984, 6704),
        ("Infantry Weapons Level 1", 6273, 8833),
        ("Combat Shield", 6913, 8673),
        ("Infantry Armor Level 1", 8720, 11392),
    ]
    assert [(r.frame, r.ready) for r in dark.card.research] == [
        (2393, 4153),
        (3719, 4721),
        (6208, 8768),
        (6376, 8936),
    ]
    for recording in (byun, dark):
        for duration in (300, 450):
            side = Opening.shared(recording.card, endpoint=duration).recorded(recording)
            _, targets = selected_targets(coaching_build(side))
            for research in recording.card.research:
                actual = [at for (name, _), (_, at) in targets.items() if name == research.name]
                assert actual == ([research.frame] if research.frame < 22.4 * duration else [])

    calls = 0

    def stopping():
        nonlocal calls
        calls += 1
        return True

    # A stop during decoding must not turn a good replay into a cached error.
    reader = tracker_reader(stopping)
    assert read_openings(data, GAME5_HASH, reader=reader) == (byun, dark)
    assert calls > 2
    before = calls
    assert read_openings(data, GAME5_HASH) == (byun, dark)
    assert calls == before
