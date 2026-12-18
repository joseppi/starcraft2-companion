"""First-wave readiness for verified 12-Drone games and their saved snapshots."""

import sqlite3
from contextlib import closing
from hashlib import sha256
from types import SimpleNamespace

import pytest
from test_browsing import event, game
from test_replay_archive import ORIGIN, RAW, snapshot

from companion.browsing import extract, index
from companion.browsing.archive import CARDS, PAIR
from companion.browsing.attack_orders import AttackOrders
from companion.browsing.benchmarks import benchmark
from companion.browsing.estimates import from_history
from companion.browsing.openings import LOCAL, Estimate
from companion.browsing.plan_card import PlanItem
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import ticket
from companion.browsing.zerg_waves import LOSS_WINDOW, PAUSE, WINDOW
from companion.imports import decode_replay
from companion.opponents.tracker import LIMIT, starting_units
from companion.planning.readiness import ESTIMATED
from companion.planning.reference import GAME5_HASH
from companion.play.roster import prepared_point
from companion.play.session import Opening
from companion.producer_replay import ProducerReplay
from companion.replay_timeline import PlayerTimeline
from companion.service import Service
from tools.replay_references import path_for


def born(kind, at, first, n, pid=2):
    return [event("UnitBornEvent", at, first + i, pid, kind) for i in range(n)]


def killed(at, tag):
    return event("UnitDiedEvent", at, tag, 2, killing_player_id=5)


def attack(at, tags, pid=2):
    player = SimpleNamespace(pid=pid)
    return [
        SimpleNamespace(
            name="SelectionEvent",
            player=player,
            frame=at - 1,
            control_group=10,
            mask_type="ZeroIndices",
            mask_data=[],
            new_unit_ids=list(tags),
        ),
        SimpleNamespace(
            name="TargetPointCommandEvent", player=player, frame=at, ability_name="Attack"
        ),
    ]


def replay(events, commands=(), *, other="Terran"):
    match = game("Zerg", other, workers=(12, 12), events=events)
    for e in match.tracker_events:
        if e.unit_type_name == "DRONE":
            e.unit_type_name = "Drone"
    match.game_events = commands
    return match


def first(events, commands=()):
    return extract.extract(replay(events, commands), ORIGIN)[0].card


def test_roach_wave_uses_final_completion_before_pause_even_with_early_orders():
    # An early attack selection can be followed by several batches of Roaches.
    frames = (6154, 6157, 6159, 6447, 6450, 6502, 6742, 6745, 7022, 7101, 7104, 7107, 7143)
    events = [event("UnitBornEvent", f, 100 + i, 2, "Roach") for i, f in enumerate(frames)]
    events += [killed(8487, 104), killed(8490, 110), *born("Roach", 8543, 130, 6)]
    commands = [
        *attack(6302, range(100, 103)),
        *attack(7075, range(100, 109)),
        *attack(7151, range(100, 113)),
    ]
    card = first(events, commands)
    point = benchmark(card)
    assert point.caption == "Est. ready 5:18.88" and point.counts == (("Roach", 13),)
    assert card.estimate.order_frame == 7151 and "5:19.24" in point.hint
    assert card.army == (("Roach", 6),)
    assert benchmark(first(events)).details == point.details
    assert Opening.shared(card).point == PlanItem.from_card(card).point == point
    assert point.caption in ticket((card,), ()).description
    assert not any(hasattr(e.player, "selection") for e in commands)


@pytest.mark.parametrize("kind,minimum", [("Roach", 3), ("Zergling", 10), ("Mutalisk", 3)])
def test_pause_excludes_later_reinforcements(kind, minimum):
    events = [
        *born(kind, 3600, 40, minimum),
        *born(kind, 3600 + PAUSE, 60, 4),
        *born(kind, 3600 + 2 * PAUSE + 1, 80, 8),
    ]
    point = benchmark(first(events))
    assert (point.frame, point.counts) == (3600 + PAUSE, ((kind, minimum + 4),))


def test_clustered_losses_end_the_wave_at_the_first_loss_but_an_isolated_loss_does_not():
    events = [
        *born("Roach", 5000, 10, 4),
        killed(5100, 10),
        *born("Roach", 5400, 20, 6),
        killed(5500, 11),
        *born("Roach", 5500, 30, 2),
        killed(5500 + LOSS_WINDOW, 12),
        *born("Roach", 5750, 40, 8),
    ]
    point = benchmark(first(events))
    assert (point.frame, point.counts) == (5400, (("Roach", 9),))


@pytest.mark.parametrize("parent,morphed", [("Roach", "Ravager"), ("Zergling", "Baneling")])
def test_late_completed_morph_changes_composition_at_equal_headcount(parent, morphed):
    # Morph after 5:00, outside the initial strategy classifier.
    events = [
        event("UnitInitEvent", 1250, 97, 2, "Hatchery", location=(90, 0)),
        event("UnitDoneEvent", 2800, 97),
        *born(parent, 6400, 20, 10),
        *born(parent, 6700, 40, 6),
    ]
    for i in range(3):
        events += [
            event("UnitTypeChangeEvent", 6800 + i, 20 + i, 2, morphed + "Cocoon"),
            event("UnitTypeChangeEvent", 7000 + i, 20 + i, 2, morphed),
        ]
    point = benchmark(first(events))
    assert (point.frame, point.counts) == (7002, ((parent, 13), (morphed, 3)))


def test_ling_bane_waits_for_morphs_and_excludes_combat_replacements():
    events = [
        *born("Zergling", 3900, 10, 12),
        *(event("UnitTypeChangeEvent", 4100 + i, 10 + i, 2, "BanelingCocoon") for i in range(4)),
        *(event("UnitTypeChangeEvent", 4300 + i, 10 + i, 2, "Baneling") for i in range(4)),
        *born("Zergling", 4550, 30, 6),
        killed(4800, 10),
        killed(4801, 11),
        *born("Zergling", 4900, 50, 16),
    ]
    point = benchmark(first(events))
    assert (point.frame, point.counts) == (4550, (("Zergling", 14), ("Baneling", 4)))


def test_continuous_production_stays_within_first_minute_and_opening_limit():
    for start, expected in [(5300, 5300 + WINDOW), (LIMIT - 330, LIMIT)]:
        events = [*born("Roach", start, 10, 3)]
        for i, at in enumerate(range(start + 300, expected, 300)):
            events += born("Roach", at, 30 + i, 1)
        events += [*born("Roach", expected, 60, 3), *born("Roach", expected + 1, 70, 6)]
        assert benchmark(first(events)).frame == expected


def test_only_a_substantial_complete_attack_selection_can_separate_the_last_reinforcements():
    events = [*born("Roach", 4500, 10, 3), *born("Roach", 4700, 20, 6), *born("Roach", 5000, 30, 3)]
    tags = [10, 11, 12, *range(20, 26)]
    commands = attack(4800, tags)
    assert first(events, commands).estimate == Estimate(
        frame=4700, counts=(("Roach", 9),), order_frame=4800
    )
    for incomplete in (
        attack(4600, [10, 11, 12]),
        attack(4800, tags[:-1]),
        attack(4800, tags, 5),
        [],
    ):
        assert first(events, incomplete).estimate == Estimate(frame=5000, counts=(("Roach", 12),))


def test_no_commands_or_damaged_commands_cannot_drop_a_game():
    events = [*born("Roach", 4500, 10, 3), *born("Roach", 4800, 20, 5)]
    expected = first(events)
    corrupt = attack(4560, [10, 11, 12])
    corrupt.append(SimpleNamespace(name="SelectionEvent", player=corrupt[0].player, frame=4600))
    assert first(events, corrupt) == expected
    assert expected.estimate.counts == (("Roach", 8),)


def test_local_zerg_selections_agree_between_fast_scan_and_full_decode():
    path = path_for(GAME5_HASH)
    if not path.is_file():
        pytest.skip("Optional local ByuN vs Dark replay")
    data = path.read_bytes()
    assert sha256(data).hexdigest() == GAME5_HASH
    fast = decode_replay(data, tracker=ProducerReplay)
    full = decode_replay(data)
    for decoded in (fast, full):
        _, initial = starting_units(decoded)
        assert len(initial[2]["DRONE"]) == 12
    expected = AttackOrders(full, {2}).selections
    assert expected.get(2) and all(t <= LIMIT for t, _ in expected[2])
    assert AttackOrders(fast, {2}).selections == expected
    assert not fast.game_events


def test_reviewed_defensive_and_other_races_do_not_request_attack_selections(monkeypatch):
    def unused(*args):
        pytest.fail("No attack selection needed")

    monkeypatch.setattr(AttackOrders, "together", unused)
    events = [*born("Roach", 4500, 20, 9), *born("Marine", 4600, 40, 4, pid=5)]
    reviewed, terran = extract.extract(replay(events), GAME5_HASH)
    assert benchmark(reviewed).label == "Ready"
    assert benchmark(terran).counts == (("Marine", 4),)
    defensive = first(
        [
            *born("Queen", 3800, 20, 4),
            *born("Zergling", 4500, 40, 6),
            *born("Zergling", 4800, 50, 16),
        ]
    )
    assert benchmark(defensive).counts == (("Zergling", 6), ("Queen", 4))
    pair = extract.extract(
        game("Terran", "Protoss", events=born("Phoenix", 5500, 40, 2, pid=5)), ORIGIN
    )
    assert benchmark(pair[1]).counts == (("Phoenix", 2),)


def test_identical_selection_but_one_unfinished_cocoon_cannot_count_twice():
    events = [
        *born("Roach", 5000, 10, 4),
        event("UnitTypeChangeEvent", 5100, 10, 2, "RavagerCocoon"),
        event("UnitTypeChangeEvent", 5300, 10, 2, "Ravager"),
        event("UnitTypeChangeEvent", 5350, 11, 2, "RavagerCocoon"),
        event("UnitTypeChangeEvent", 5450, 11, 2, "Roach"),
    ]
    assert first(events, attack(5200, range(10, 14))).estimate == Estimate(
        frame=5300, counts=(("Roach", 3), ("Ravager", 1))
    )


def test_mirror_keeps_control_groups_and_movement_commands_separate():
    # Same unit counts and timings. Only player 5 attacks with the original group.
    commands = [*attack(4100, range(10, 18)), *attack(4100, range(50, 58), 5)]
    commands[1].ability_name = "Move"
    match = replay(
        [
            *born("Roach", 4000, 10, 8),
            *born("Roach", 4000, 50, 8, pid=5),
            *born("Roach", 4300, 30, 2),
            *born("Roach", 4300, 70, 2, pid=5),
        ],
        commands,
        other="Zerg",
    )
    left, right = extract.extract(match, ORIGIN)
    assert left.card.estimate == Estimate(frame=4300, counts=(("Roach", 10),))
    assert right.card.estimate == Estimate(frame=4000, counts=(("Roach", 8),), order_frame=4100)


def test_prepared_opening_uses_the_same_batches_without_implying_orders():
    match = replay([*born("Roach", 5100, 10, 3), *born("Roach", 5480, 20, 10)])
    card = extract.extract(match, ORIGIN)[0].card
    plan = {
        "replay_sha256": card.origin,
        "pid": card.pid,
        "style": card.tag,
        "race": card.race,
        "cutoff": LIMIT,
        "goals": [
            {"kind": "ROACH", "count": 3, "start": 4600, "end": 5100},
            {"kind": "ROACH", "count": 10, "start": 4930, "end": 5480},
        ],
    }
    point = prepared_point(plan)
    assert point.details == benchmark(card).details
    assert point.label == ESTIMATED and point.counts == (("Roach", 13),)
    assert "losses are unavailable" in point.hint
    assert prepared_point(plan | {"cutoff": 5400}).counts == (("Roach", 3),)


@pytest.fixture
def old_wave(monkeypatch):
    match = replay(
        [
            *born("Roach", 4500, 10, 3),
            *born("Roach", 4800, 20, 6),
            *born("Roach", 5100, 30, 2),
            killed(5180, 10),
            killed(5240, 11),
            *born("Roach", 5350, 40, 5),
            *born("Marine", 4600, 50, 4, pid=5),
        ],
        attack(4900, [10, 11, 12, *range(20, 26)]),
    )
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **k: match)
    pair = extract.extract(match, ORIGIN)
    previous = Estimate(frame=4500, counts=(("Roach", 3),))
    old = pair[0].model_copy(
        update={"card": pair[0].card.model_copy(update={"estimate": previous})}
    )
    assert pair[0].card.estimate == Estimate(frame=4800, counts=(("Roach", 9),), order_frame=4900)
    return (old, pair[1]), pair, snapshot(match, pair)


def test_saved_wave_recovers_without_file_then_refines_on_rescan(tmp_path, old_wave):
    old, pair, proof = old_wave
    card = old[0].card
    history = proof["timelines"][0]
    restored = from_history(card, old[0].steps, history, waves=True)
    # No orders are present in the timeline. Stop before the pair of deaths.
    assert restored.estimate == Estimate(frame=5100, counts=(("Roach", 11),))
    assert from_history(card, old[0].steps, history | {"pid": 5}, waves=True) == card
    assert from_history(pair[0].card, old[0].steps, history, waves=True) == pair[0].card
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", old)], 4)
    store.save(card.id, timeline=PlayerTimeline.from_dict(history))
    store.edit(card.id, name="My saved wave", favorite=True)
    with store.connect() as db:
        db.execute("PRAGMA user_version=4")
    store = BrowseStore(tmp_path)
    assert list((tmp_path / "backups").glob("races-v4-*.sqlite"))
    assert store.load(card.id, saved=True).card.estimate == restored.estimate
    assert ORIGIN not in store.indexed(index.REVISION)[1]
    source = tmp_path / "replays" / "game.SC2Replay"
    source.parent.mkdir()
    source.write_bytes(RAW)
    assert index.scan(store, tmp_path).added == 2
    assert store.pair(ORIGIN) == pair
    saved = store.load(card.id, saved=True)
    assert saved.card.name == "My saved wave" and saved.card.favorite
    assert saved.steps == old[0].steps and benchmark(saved) == benchmark(pair[0])
    assert index.scan(store, tmp_path).cached == 1


def test_archived_wave_upgrades_using_the_verified_original(tmp_path, old_wave):
    old, pair, proof = old_wave
    path = tmp_path / "library.sqlite"
    service = Service(path)
    try:
        service.replays.save(old, RAW, proof)
        assert service.replays.load(ORIGIN) == pair
    finally:
        service.engine.dispose()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA user_version=12")
        db.execute(
            "UPDATE saved_replays SET cards=?, recordings=?",
            (CARDS.dump_json(tuple(r.card for r in old)), PAIR.dump_json(old)),
        )
    reopened = Service(path)
    try:
        assert list((tmp_path / "backups").glob("library-v12-*.sqlite"))
        assert reopened.replays.load(ORIGIN) == pair
        assert reopened.replays.cards() == [tuple(r.card for r in pair)]
        assert reopened.replays.snapshot(ORIGIN) == proof
        assert reopened.replays.original(ORIGIN) == RAW
    finally:
        reopened.engine.dispose()
