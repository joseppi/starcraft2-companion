"""An opening has one readiness display across the different selectors."""

import sqlite3
from contextlib import closing

import pytest
from test_browsing import event, game
from test_opening_cards import reviewed_build, tournament_game
from test_replay_archive import ORIGIN, RAW, snapshot

from companion.browsing import extract, index
from companion.browsing.benchmarks import benchmark
from companion.browsing.estimates import EARLY, estimate, from_history
from companion.browsing.openings import LOCAL, Estimate
from companion.browsing.plan_card import PlanItem
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import ticket
from companion.model import Producer, ReplayTrack
from companion.opponents.tracker import LIMIT
from companion.planning.benchmarks import fingerprint
from companion.planning.catalog import opening
from companion.planning.inspection import army_checkpoint
from companion.planning.readiness import ESTIMATED, PRODUCED, PRODUCTION_LIMIT, build_benchmark
from companion.planning.reference import GAME5_HASH
from companion.play.roster import prepared_point
from companion.play.session import Opening
from companion.replay_timeline import PlayerTimeline
from companion.service import Service


@pytest.mark.parametrize(
    "name,cutoff,caption,counts",
    [
        ("3 Rax - Stim +1 (Nicoract)", 314, "Ready 4:57.50", (("Marine", 12), ("Marauder", 6))),
        ("HeroMarine - 2 Ravens", 330, "Ready 5:13.75", (("Raven", 2),)),
        ("BC into Battle Mech", 330, "Ready 5:13.62", (("Battlecruiser", 1),)),
        ("Cloaked Banshee", 315, "Ready 4:26.79", (("Banshee", 1),)),
        ("HeroMarine - Raven Bio", 345, "Ready 5:07.50", (("Raven", 1), ("Siege Tank", 2))),
        ("HeroMarine - 3CC Banshee", 300, "Ready 4:24.24", (("Banshee", 1),)),
    ],
)
def test_reviewed_army_excludes_defenders_and_followups(monkeypatch, name, cutoff, caption, counts):
    build = reviewed_build(monkeypatch, name, cutoff)
    build.name = "My copy"
    info = opening(build)
    record = PlanItem.from_build(42, build, info, {})
    assert (record.summary, record.counts) == (caption, counts)
    side = Opening.library(42, build)
    assert side.point == record.point
    assert (side.army, side.duration) == (counts, cutoff)
    assert "→" not in side.title


def test_reviewed_beats_an_earlier_estimate_and_ignores_practice_length():
    build = tournament_game("3 Rax")
    assert build.track.ready == 5500
    build.cutoff = 240
    side = Opening.library(4, build)
    assert side.duration == 240
    assert side.point.frame == 6664 and side.point.label == "Ready"
    build.origin = ORIGIN
    build.track.signature = fingerprint(build)
    assert Opening.library(4, build).point.frame == 5500
    assert Opening.library(4, build).point.label == ESTIMATED
    build.cues[0].enabled = False
    assert build_benchmark(build, opening(build)) is None


def test_reviewed_matching_uses_player_not_team_or_name():
    _, other = extract.extract(game("Terran", "Terran"), ORIGIN)
    card = other.card.model_copy(
        update={
            "origin": GAME5_HASH,
            "pid": 1,
            "name": "Custom",
            "matchup": "TvZ",
            "estimate": Estimate(frame=5000, counts=(("Marine", 4),)),
        }
    )
    point = benchmark(card)
    assert (point.caption, point.counts) == ("Ready 4:33.53", (("Marine", 16), ("Medivac", 2)))
    assert benchmark(card, replay=True).frame == 6181
    assert benchmark(card.model_copy(update={"pid": 3})).label == ESTIMATED
    assert benchmark(card.model_copy(update={"end": 5700})).label == ESTIMATED
    assert benchmark(card.model_copy(update={"end": 3900})).label == PRODUCED


def unreviewed_game():
    return game(
        "Terran",
        "Protoss",
        events=[
            *(event("UnitBornEvent", 2300 + i, 40 + i, 2, "Marine") for i in range(8)),
            event("UnitDiedEvent", 2307, 40, 2),
            event("UnitBornEvent", 6900, 49, 2, "Marine"),
            event("UnitBornEvent", 3600, 51, 5, "Stalker"),
            event("UnitBornEvent", 4500, 52, 5, "Stalker"),
            event("UnitInitEvent", 5000, 53, 5, "Stalker"),
            event("UnitDoneEvent", 5200, 53),
            event("UpgradeCompleteEvent", 5800, pid=5, upgrade_type_name="BlinkTech"),
        ],
    )


@pytest.fixture
def unreviewed(monkeypatch):
    return recorded_pair(monkeypatch, unreviewed_game())


def recorded_pair(monkeypatch, replay):
    # Match the protocol's case for the full-game timeline.
    for e in replay.tracker_events:
        if e.unit_type_name in {"PROBE", "DRONE"}:
            e.unit_type_name = e.unit_type_name.title()
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: replay)
    pair = extract.extract(replay, ORIGIN)
    return pair, snapshot(replay, pair)


@pytest.fixture
def defensive(monkeypatch):
    replay = game(
        "Zerg",
        "Protoss",
        workers=(12, 12),
        events=[
            *(event("UnitBornEvent", 4000 + i, 40 + i, 2, "Queen") for i in range(4)),
            *(event("UnitBornEvent", 5000, 60 + i, 2, "Zergling") for i in range(6)),
            event("UnitDiedEvent", 5000, 40, 2),
            event("UnitBornEvent", 5600, 80, 2, "Queen"),
            event("UnitBornEvent", 4300, 90, 5, "Adept"),
            event("UnitInitEvent", 4900, 91, 5, "Stalker"),
            event("UnitBornEvent", 5050, 92, 5, "WarpPrism"),
            event("UnitDoneEvent", 5100, 91),
            event("UpgradeCompleteEvent", EARLY + 1, pid=5, upgrade_type_name="BlinkTech"),
        ],
    )
    return recorded_pair(monkeypatch, replay)


def without_estimate(record):
    return record.model_copy(update={"card": record.card.model_copy(update={"estimate": None})})


def test_estimated_completion_uses_survivors_and_upgrade_in_all_selectors(unreviewed):
    pair, data = unreviewed
    assert pair[0].card.army == (("Marine", 8),)  # Eight produced, seven left at five.
    for r, history, frame, counts in zip(
        pair, data["timelines"], (6900, 5800), ((("Marine", 8),), (("Stalker", 3),)), strict=True
    ):
        point = benchmark(r)
        assert (point.label, point.frame, point.counts) == (ESTIMATED, frame, counts)
        assert point.caption in ticket((r.card,), ()).description
        assert PlanItem.from_card(r.card).point == point
        assert Opening.shared(r.card).point == point
        old = without_estimate(r).card
        assert from_history(old, r.steps, history) == r.card
        assert from_history(old, r.steps, history | {"pid": 13}) == old


@pytest.mark.parametrize("third,ready", [(3070, 3400), (3500, 3500)])
def test_completed_morph_counts_one_physical_unit(third, ready):
    replay = game(
        "Zerg",
        "Terran",
        workers=(12, 12),
        events=[
            event("UnitBornEvent", 3000, 770, 2, "Roach"),
            event("UnitBornEvent", 3010, 771, 2, "Roach"),
            event("UnitTypeChangeEvent", 3200, 770, 2, "RavagerCocoon"),
            event("UnitTypeChangeEvent", 3400, 770, 2, "Ravager"),
            event("UnitBornEvent", third, 772, 2, "Roach"),
        ],
    )
    first, _ = extract.extract(replay, ORIGIN)
    assert first.card.army == (("Roach", 3), ("Ravager", 1))
    point = benchmark(first)
    assert (point.label, point.frame) == (ESTIMATED, ready)
    assert point.counts == (("Roach", 2), ("Ravager", 1))


def test_defensive_cards_wait_for_surviving_units_and_warp_in(defensive):
    pair, data = defensive
    zerg, protoss = (benchmark(r) for r in pair)
    assert (zerg.frame, zerg.counts) == (5600, (("Zergling", 6), ("Queen", 4)))
    assert "defensive" in zerg.hint
    assert (protoss.frame, protoss.counts) == (
        5100,
        (("Stalker", 1), ("Adept", 1), ("Warp Prism", 1)),
    )
    assert "positions" in protoss.hint
    for r, history in zip(pair, data["timelines"], strict=True):
        assert r.card.tag == "Standard"
        assert from_history(without_estimate(r).card, r.steps, history) == r.card
        assert PlanItem.from_card(r.card).point == Opening.shared(r.card).point == benchmark(r)
        assert benchmark(r).caption in ticket((r.card,), ()).description


@pytest.mark.parametrize(
    "kind,count,queens,qualifies",
    [
        ("Zergling", 5, 4, False),
        ("Zergling", 11, 3, False),
        ("Zergling", 12, 3, True),
        ("Zergling", 0, 6, True),
        ("Hydralisk", 3, 0, True),
        ("Hydralisk", 2, 0, False),
    ],
)
def test_zerg_defensive_minimums(kind, count, queens, qualifies):
    replay = game(
        "Zerg",
        "Terran",
        workers=(12, 12),
        events=[
            *(event("UnitBornEvent", 5500, 40 + i, 2, "Queen") for i in range(queens)),
            *(event("UnitBornEvent", 5600, 60 + i, 2, kind) for i in range(count)),
        ],
    )
    first, _ = extract.extract(replay, ORIGIN)
    point = benchmark(first)
    assert first.card.tag == "Standard"
    assert point.label == (ESTIMATED if qualifies else PRODUCED)
    if qualifies:
        assert point.frame == (5600 if count else 5500)
        assert dict(point.counts) == {k: n for k, n in [(kind, count), ("Queen", queens)] if n}


@pytest.mark.parametrize(
    "army,qualifies",
    [
        ({"Phoenix": 1}, False),
        ({"Phoenix": 2}, True),
        ({"Void Ray": 1}, True),
        ({"Warp Prism": 2, "Stalker": 1}, False),
        ({"Observer": 1, "Adept": 1}, False),
        ({"Zealot": 1, "Adept": 1, "Observer": 1}, True),
        ({"Stalker": 3}, False),
        ({"Stalker": 2, "Sentry": 2}, False),
        ({"Stalker": 3, "Sentry": 1}, True),
        ({"Stalker": 2, "Adept": 1, "Zealot": 1}, True),
        ({"Colossus": 1}, True),
        ({"Archon": 1}, True),
        ({"Disruptor": 1}, True),
        ({"Carrier": 1}, True),
        ({"Tempest": 1}, True),
    ],
)
def test_protoss_defensive_minimums(army, qualifies):
    units = {kind: ([5500] * n, []) for kind, n in army.items()}
    point = estimate("Protoss", "Eco", units, {})
    assert bool(point) == qualifies
    if qualifies:
        assert dict(point.counts) == army and point.frame == 5500


@pytest.mark.parametrize("tag", ["Pressure", "Proxy", "Timing", "Eco", "Standard"])
def test_late_blink_cannot_hide_a_valid_gateway_group(tag):
    units = {"Stalker": ([3100, 4000, 4550, 5750], [])}
    early = estimate("Protoss", tag, units, {"Blink": EARLY})
    assert (early.frame, early.counts) == (EARLY, (("Stalker", 4),))
    late = estimate("Protoss", tag, units, {"Blink": EARLY + 1})
    assert late == estimate("Protoss", tag, units, {})
    assert late.frame == (5750 if tag in {"Standard", "Eco"} else 4000)


def test_blink_requires_three_surviving_stalkers_when_research_finishes_or_later():
    units = {"Stalker": ([3400, 4010, 4250, 4490, 5700], [4500, 4610, 4710, 6580, 6731])}
    for tag in ("Standard", "Timing"):
        assert estimate("Protoss", tag, units, {"Blink": 6700}) is None
    units["Stalker"][0].extend([6900, 7000, 7300])
    assert estimate("Protoss", "Timing", units, {"Blink": 6700}).frame == 7300


@pytest.mark.parametrize(
    "race,kind,n", [("Terran", "Marine", 4), ("Protoss", "Phoenix", 2), ("Zerg", "Queen", 6)]
)
def test_only_extend_unresolved_openings_through_the_last_loop(race, kind, n):
    for at in (LIMIT, LIMIT + 1):
        replay = game(
            race,
            "Terran",
            workers=(12, 12),
            events=[
                event("UnitBornEvent", 4000, 30, 2, kind),
                *(event("UnitBornEvent", at, 40 + i, 2, kind) for i in range(n - 1)),
            ],
        )
        first, _ = extract.extract(replay, ORIGIN)
        point = benchmark(first)
        if at == LIMIT:
            assert (point.label, point.frame, point.counts) == (ESTIMATED, LIMIT, ((kind, n),))
        else:
            assert (point.label, point.frame) == (PRODUCED, PRODUCTION_LIMIT)


def test_late_tech_cannot_displace_an_existing_estimate_or_change_practice_targets():
    units = {"Marine": ([4100] * 4, []), "Banshee": ([8900], [])}
    assert estimate("Terran", "Standard", units, {}).frame == 4100
    del units["Marine"]
    assert army_checkpoint(units, False) is None
    assert estimate("Terran", "Standard", units, {}).frame == 8900
    groups = {"Adept": ([4100] * 4, []), "Oracle": ([8900], [])}
    assert estimate("Protoss", "Standard", groups, {}).frame == 4100


def test_legacy_replay_can_show_a_late_army_without_extending_practice():
    build = tournament_game("3 Rax")
    build.origin = ORIGIN
    build.cutoff = 300
    build.track = ReplayTrack(
        signature=fingerprint(build),
        pid=1,
        end=LIMIT,
        units={"SCV": ([0] * 12, []), "Banshee": ([8900], [])},
        buildings={"Command Center": ([0], [0], [], [])},
        producers=[Producer(kind="Starport", start=6700, ready=7600, births=[(8900, "Banshee")])],
        target="",
        ready=None,
        tag="",
        opponent="Opponent",
        played="2026-04-04",
    )
    side = Opening.library(1, build)
    assert (side.point.label, side.point.frame, side.army) == (ESTIMATED, 8900, (("Banshee", 1),))
    assert side.point == PlanItem.from_build(1, build, opening(build), {}).point
    assert side.duration == 300 and build.track.ready is None


def test_prepared_gateway_group_and_late_blink_use_the_same_rule():
    plan = {
        "replay_sha256": ORIGIN,
        "pid": 1,
        "cutoff": LIMIT,
        "race": "Protoss",
        "style": "Pressure",
        "goals": [
            {"kind": "STALKER", "start": 4050, "end": 4500, "count": 2},
            {"kind": "BLINKTECH", "start": 5700, "end": EARLY + 1, "count": 1},
        ],
    }
    point = prepared_point(plan)
    assert (point.label, point.frame, point.counts) == (ESTIMATED, 4500, (("Stalker", 2),))
    assert "losses are unavailable" in point.hint


@pytest.mark.parametrize(
    "present,frames,refresh",
    [(0, 30000, True), (1, 30000, True), (2, 30000, False), (2, 12000, True)],
)
def test_discover_refreshes_only_incomplete_v3_pairs_once(
    tmp_path, monkeypatch, present, frames, refresh
):
    # An explicit empty research result is reusable. The short game still needs
    # its independent final-fight check even when both estimates are present.
    replay = unreviewed_game()
    replay.frames = frames
    pair, _ = recorded_pair(monkeypatch, replay)
    assert all(side.card.research == () for side in pair)
    store = BrowseStore(tmp_path)
    folder = tmp_path / "discover" / "files"
    folder.mkdir()
    path = folder / "match.SC2Replay"
    path.write_bytes(RAW)
    with monkeypatch.context() as old:
        old.setattr(index, "REVISION", 3)
        cached = pair[:present] + tuple(map(without_estimate, pair[present:]))
        store.publish(
            [(ORIGIN, LOCAL, "", cached)],
            index.REVISION,
            index.file_stamp(path, path.stat()),
        )
        with store.connect() as db:
            db.execute("PRAGMA user_version=3")
    store = BrowseStore(tmp_path)
    if not refresh:
        monkeypatch.setattr(index, "read_openings", lambda *a, **k: pytest.fail("Redundant decode"))
    assert index.scan(store, tmp_path).added == (2 if refresh else 0)
    assert [store.load(r.card.id) for r in pair] == list(pair)
    assert index.scan(store, tmp_path).cached == 1


@pytest.mark.parametrize("end,expected", [(8700, "5:00"), (2688, "2:00")])
def test_unrecognized_army_uses_cumulative_completions_up_to_five(end, expected):
    replay = game(
        "Terran",
        "Protoss",
        events=[
            event("UnitBornEvent", 1800, 42, 2, "Reaper"),
            event("UnitDiedEvent", 1900, 42, 2),
        ],
    )
    replay.frames = end
    first, _ = extract.extract(replay, ORIGIN)
    assert benchmark(first).caption == f"Produced by {expected}"
    assert PlanItem.from_card(first.card).counts == (("Reaper", 1),)
    assert Opening.shared(first.card).point == benchmark(first)


def test_prepared_opening_uses_completions_even_when_the_source_is_gone():
    plan = {
        "replay_sha256": GAME5_HASH,
        "pid": 1,
        "cutoff": 8000,
        "race": "Terran",
        "style": "Standard",
        "goals": [
            {"kind": "MARINE", "start": 5000, "end": 5500, "count": 3},
            {"kind": "MARINE", "start": 5800, "end": 7000, "count": 1},
        ],
    }
    assert prepared_point(plan).caption == "Ready 4:33.53"
    assert prepared_point(plan | {"cutoff": 5600}).caption == "Ready 4:33.53"
    plan["replay_sha256"] = ORIGIN
    assert (prepared_point(plan).label, prepared_point(plan).frame) == (ESTIMATED, 7000)
    plan["cutoff"] = 6900
    point = prepared_point(plan)
    assert (point.label, point.frame, point.counts) == (
        PRODUCED,
        PRODUCTION_LIMIT,
        (("Marine", 3),),
    )


@pytest.mark.parametrize("version,fixture", [(2, "unreviewed"), (3, "defensive")])
def test_upgrade_saved_card_and_rescan_preserve_names_favorites_and_steps(
    tmp_path, request, version, fixture
):
    pair, data = request.getfixturevalue(fixture)
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", tuple(map(without_estimate, pair)))], version)
    a, b = pair
    store.save(a.card.id, timeline=PlayerTimeline.from_dict(data["timelines"][0]))
    assert store.load(a.card.id, saved=True).card.estimate == a.card.estimate
    store.save(b.card.id)
    for r in pair:
        store.edit(r.card.id, name="Keep this", favorite=True)
    with store.connect() as db:
        db.execute(f"PRAGMA user_version={version}")
        for table in ("saved", "sides"):
            db.execute(f"UPDATE {table} SET card=json_remove(card,'$.estimate')")
    store = BrowseStore(tmp_path)
    assert list((tmp_path / "backups").glob(f"races-v{version}-*.sqlite"))
    assert store.load(a.card.id).card.estimate == a.card.estimate
    assert store.load(a.card.id, saved=True).card.estimate == a.card.estimate
    assert benchmark(store.load(b.card.id, saved=True)).label == PRODUCED
    store.publish([(ORIGIN, LOCAL, "", pair)], index.REVISION)
    for r in pair:
        saved = store.load(r.card.id, saved=True)
        assert (saved.card.name, saved.card.favorite) == ("Keep this", True)
        assert saved.steps == r.steps and benchmark(saved) == benchmark(r)


@pytest.mark.parametrize("version,fixture", [(10, "unreviewed"), (11, "defensive")])
def test_archive_migration_preserves_replay_and_snapshot(tmp_path, request, version, fixture):
    pair, data = request.getfixturevalue(fixture)
    path = tmp_path / "library.sqlite"
    service = Service(path)
    service.replays.save(tuple(map(without_estimate, pair)), RAW, data)
    assert service.replays.load(ORIGIN) == pair
    service.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(f"PRAGMA user_version={version}")
        db.execute("""UPDATE saved_replays SET
            cards=json_remove(cards,'$[0].estimate','$[1].estimate'),
            recordings=json_remove(recordings,'$[0].card.estimate','$[1].card.estimate')""")
    reopened = Service(path)
    try:
        assert list((tmp_path / "backups").glob(f"library-v{version}-*.sqlite"))
        assert reopened.replays.cards() == [tuple(r.card for r in pair)]
        assert reopened.replays.load(ORIGIN) == pair
        assert reopened.replays.original(ORIGIN) == RAW
        assert reopened.replays.snapshot(ORIGIN) == data
    finally:
        reopened.engine.dispose()
