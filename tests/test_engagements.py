"""An opening is evidence from one player's order, separate from a training target."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_attack_stream import order, selection
from test_browsing import ORIGIN, event, game

from companion.browsing import extract
from companion.browsing.benchmarks import benchmark, explain
from companion.browsing.engagements.detect import result
from companion.browsing.engagements.openers import drop, opener
from companion.browsing.engagements.tracker import Hall, History, Loss, Order, Sample, Side
from companion.browsing.engagements.waves import (
    Wave,
    cancelled_base,
    classify,
    commitments,
    economy,
    interrupted,
    representative,
)
from companion.browsing.openings import Card
from companion.opponents.tracker import LIMIT
from companion.play.session import Opening


def click(frame, tags, *, pid=2, xy=(95, 0), ability="Attack", **details):
    return [
        selection(frame, tags, pid),
        order(frame, ability, pid, location=xy, **details),
    ]


def born(tag, kind, frame=1000, pid=2, **extra):
    return event("UnitBornEvent", frame, tag, pid, kind, **extra)


def death(frame, tag, killer, owner=5, xy=(95, 0)):
    return event(
        "UnitDiedEvent",
        frame,
        tag,
        owner,
        location=xy,
        killing_player_id=7 - owner,
        killing_unit_id=killer,
    )


def push(race="Terran", unit="Marine", support="Medivac", at=7056):
    events = [
        *(born(i, unit) for i in range(600, 609)),
        born(610, support),
        born(611, unit, at),  # Ready on the order loop, but never selected.
        born(620, "Pylon", pid=5),
        death(at + 200, 620, 600),
        death(at + 250, 601, 621, 2),
    ]
    g = game(race, "Protoss", events=events)
    # The simplified starting-economy fixture uses uppercase compiler names.
    # The tracker itself sends the protocol's case-sensitive unit names.
    for v in g.tracker_events:
        if not v.frame and v.unit_type_name != "SCV":
            v.unit_type_name = (
                "CommandCenter" if v.unit_type_name == "COMMANDCENTER" else v.unit_type_name.title()
            )
    g.game_events = [
        *click(at - 220, (600, 601, 602, 603, 610)),
        *click(at - 55, (*range(600, 609), 610), flags=2),
        *click(at, (*range(600, 607), 610)),
        *click(at + 200, (*range(600, 609), 610)),
        *click(at + 210, (*range(600, 609), 610)),
    ]
    return g


@pytest.mark.parametrize(
    "race,unit,support",
    [
        ("Terran", "Marine", "Medivac"),
        ("Zerg", "Zergling", "Overseer"),
        ("Protoss", "Stalker", "Observer"),
    ],
)
def test_one_complete_selection_before_contact_including_support(race, unit, support):
    g = push(race, unit, support)
    a, b = extract.extract(g, ORIGIN)
    e = a.card.engagement
    assert b.card.engagement is None
    assert e.role == "Pressure" and e.opener is None
    assert e.order.counts == ((unit, 7), (support, 1))
    assert e.order.members[0][1] == tuple(range(600, 607))
    assert (e.first, e.order.frame, e.order.index, e.first_loss, e.selected_loss) == (
        6836,
        7056,
        5,
        7256,
        7306,
    )
    assert e.order.ready == 1000 and e.order.total == 8 and e.workers == 12
    assert e.involved_loss == 7256 and e.first_complete == e.first
    assert e.first_counts == ((unit, 4), (support, 1))
    assert benchmark(a).caption == "Order 5:15"
    assert benchmark(a, replay=True) == benchmark(a) == Opening.shared(a.card).point
    assert "First order" in explain(a) and "First loss from this selection" in explain(a)
    assert Card.model_validate_json(a.card.model_dump_json()) == a.card


def test_pending_warp_and_known_hallucination_never_pad_the_group():
    g = push("Protoss", "Stalker", "Adept")
    g.tracker_events = [v for v in g.tracker_events if v.unit_id != 606] + [
        event("UnitInitEvent", 6750, 606, 2, "Stalker"),
        event("UnitDoneEvent", 7055, 606, 2),
        born(777, "Sentry"),
        born(778, "Phoenix", 6800, producer_id=777),
    ]
    g.tracker_events.sort(key=lambda v: v.frame)
    tags = (*range(600, 607), 610, 778)
    g.game_events = [*click(7042, tags), *click(7056, tags)]
    rec = extract.extract(g, ORIGIN)[0]
    e = rec.card.engagement
    assert e.first == 7042 and e.first_pending == (("Stalker", 1),)
    assert e.first_counts == (("Stalker", 6), ("Adept", 1))
    assert e.order.counts == (("Stalker", 7), ("Adept", 1))
    assert e.order.frame == 7056 and e.order.ready == 7055
    assert e.first_complete == e.order.frame and e.complete_counts == e.order.counts
    assert not e.order.pending and "Still in production" in explain(rec)


def test_late_order_has_a_full_replay_time_without_changing_training_steps():
    r = extract.extract(push(at=11500), ORIGIN)[0]
    assert benchmark(r).frame == 11500 > r.card.end == LIMIT
    assert all(v.frame <= LIMIT for v in r.steps)
    assert Opening.shared(r.card).duration == 300
    with pytest.raises(ValueError, match="recorded replay"):
        Card.model_validate({**r.card.model_dump(), "frames": 11499})


def test_invalid_or_foreign_tags_never_turn_into_a_partial_selection():
    g = push()
    for tags in [(600, 601, 602, 620), (600, 601, 602, 9999)]:
        g.game_events = click(7056, tags)
        rec = extract.extract(g, ORIGIN)[0]
        assert not rec.card.engagement and benchmark(rec).label != "Order"


def test_an_independent_raid_precedes_the_army_but_a_lone_detector_cannot():
    g = push("Zerg", "Zergling", "Overseer")
    g.tracker_events.extend(
        [
            born(770, "Overseer"),
            born(771, "Zergling"),
            born(772, "Zergling"),
            born(773, "Probe", pid=5),
            death(5870, 773, 771),
        ]
    )
    g.tracker_events.sort(key=lambda v: v.frame)
    g.game_events = [*click(4000, (770,)), *click(4150, (770,)), *g.game_events]
    assert extract.extract(g, ORIGIN)[0].card.engagement.opener is None
    g.game_events = g.game_events[:4] + click(5700, (771, 772)) + g.game_events[4:]
    e = extract.extract(g, ORIGIN)[0].card.engagement
    assert e.opener.order.counts == (("Zergling", 2),)
    assert e.opener.role == "Harass" and e.order.total == 8


def test_unverified_worker_count_is_rejected_before_order_decode(monkeypatch):
    monkeypatch.setattr(
        extract, "AttackOrders", lambda *a: pytest.fail("decode before verification")
    )
    with pytest.raises(extract.Ineligible):
        extract.extract(game("Terran", "Zerg", workers=(12, 11)), ORIGIN)


def front(race="Terran"):
    return Side(2, race, (0, 0), (100, 0), 15000, [], [(k, 0) for k in range(1, 8)])


def action(tags, *, at=6500, ability="Attack", target=None, xy=(95, 0), **kwargs):
    meta = SimpleNamespace(index=14, ability=ability, target=target, targeted=bool(target))
    return Order(
        meta,
        at,
        xy,
        xy[0] / 100,
        tags,
        {},
        at - 10,
        kwargs.get("alive", {"Marine": 8}),
        5 if target else None,
        "Nexus" if target else "",
    )


def test_front_needs_the_players_own_force_not_an_enemy_army():
    side = front()
    group = [Loss(6630 + i, i, 5, "Zergling", i + 20, (95, 0)) for i in range(6)]
    other = action({20: "Reaper"})
    assert not representative(side, group, SimpleNamespace(order=other, linked=1))
    # A local half of a split army can still be established by the actual casualties.
    army = action({20: "Marine", 21: "Marine", 22: "Marine"})
    assert representative(side, group, SimpleNamespace(order=army, linked=3))


def test_ordered_cancellation_needs_local_corroboration():
    s = front()
    enemy = front("Protoss")
    enemy.pid = 5
    enemy.halls = [Hall(91, 6100, (97, 0), gone=6600, cancelled=True)]
    army = {i: "Marine" for i in range(1, 9)}
    s.orders = [action(army, target=91)]
    assert not cancelled_base(s, enemy)
    s.seen = [(6550, 3, (93, 0))]
    w = cancelled_base(s, enemy)
    assert w.cancelled and w.major and result(s, w).role == "Pressure"
    assert result(s, w).first_loss is None
    assert result(s, w).cancellation == 6600
    enemy.halls[0].cancelled = False
    assert not cancelled_base(s, enemy)


def test_building_and_flying_bases_do_not_inflate_economy():
    s = front()
    s.halls = [
        Hall(1, 0, (0, 0), [(0, False, (0, 0))], ready=0),
        Hall(2, 100, (2, 0), [(100, False, (2, 0))], ready=150),
        Hall(3, 120, (3, 0), [(120, False, (3, 0)), (450, True, None)], ready=400),
        Hall(4, 160, (5, 0), [(160, False, (5, 0))], ready=7000),
    ]
    ctx = economy(s, action({6: "Marine"}, alive={"SCV": 34, "Marine": 8}))
    assert (ctx.sites, ctx.workers, ctx.flying, ctx.building) == (1, 34, 1, 1)
    cmd = SimpleNamespace(
        ability="LandCommandCenter", frame=550, tags=(1, 3), xy=(45, 45), queued=False
    )
    history = History({2: s}, [cmd])
    history.halls = {h.tag: h for h in s.halls}
    assert history.landing(3, 450, 700) == (45, 45)
    s.halls[0].modes.append((515, True, None))
    assert history.landing(3, 450, 700) is None


@pytest.mark.parametrize(
    "race,paused,expected",
    [
        ("Terran", False, True),
        ("Protoss", False, True),
        ("Zerg", False, False),
        ("Zerg", True, True),
    ],
)
def test_economic_context_uses_recent_income_and_droning(race, paused, expected):
    side = front(race)
    side.halls = [Hall(1, 0, (0, 0), [(0, False, (0, 0))], 0)]
    side.workers = [4000 if paused else 6300]
    side.trained = [6320]
    side.samples = [Sample(6400, 42, 1000, 2000)]
    e = economy(side, action({1: "Marine"}))
    assert e.income == 2000 and e.committed is expected
    assert e.stopped is paused
    side.samples = []
    e = economy(side, action({1: "Marine"}))
    assert e.income is None and not e.committed and not e.stopped


@pytest.mark.parametrize(
    "reply,losses,low,incoming,hidden",
    [
        (True, 16, 27, "All-in", True),
        (False, 16, 27, "All-in", False),
        (True, 1, 27, "All-in", False),
        (True, 16, 2000, "All-in", False),
        (True, 16, None, "All-in", False),
        (True, 16, 27, "Attack", False),
    ],
)
def test_only_severe_interruption_hides_a_defender(reply, losses, low, incoming, hidden):
    s = front()
    s.losses = [Loss(6400 + i, i, 2, "SCV", 20, (5, 0)) for i in range(losses)]
    s.samples = [Sample(6370, 42, 400, 2155), Sample(6610, 42 - losses, 400, low)]
    move = action({60: "Marine"}, xy=(7, 0))
    w = Wave("Defense", move, move, economy(s, move), 6400, s.losses, [], [], 1, reply=reply)
    assert interrupted(s, w, SimpleNamespace(role=incoming)) is hidden
    assert w.lost == losses


def test_two_ships_require_matching_passengers_after_unloading():
    s = front()
    cargo = {i: "Marine" for i in range(16)}
    ships = {80: "Medivac", 81: "Medivac"}
    unload = action(
        ships,
        at=6525,
        ability="UnloadTargetMedivac",
        xy=(59, 0),
        alive={"Marine": 16, "Medivac": 2},
    )
    s.loads = [(6153, 80, cargo, 5900), (6157, 81, {i: "Marine" for i in range(8)}, 5900)]
    assert not drop(s, unload, 8000, 30)
    s.orders = [action({**cargo, 15: "Marauder"}, at=6751, xy=(67, 0))]
    assert not drop(s, unload, 8000, 30)
    s.orders = [action(cargo, at=6751, xy=(67, 0))]
    assert not drop(s, unload, 8000, 18)
    proof, load, method = drop(s, unload, 8000, 30)
    assert (proof.ids, load, method) == (cargo | ships, 6157, "Passenger orders")
    confirmed = s.orders
    allied = action(cargo, at=6751, xy=(67, 0), target=80)
    s.orders = [replace(allied, target_owner=s.pid)]
    assert not drop(s, unload, 8000, 30)
    s.orders = confirmed
    s.loads.pop()
    assert not drop(s, unload, 8000, 30)


def test_unload_requires_every_mine_to_be_linked_to_the_actual_transport():
    s = front()
    unload = action(
        {51: "Medivac"},
        at=6906,
        ability="UnloadTargetMedivac",
        alive={"Widow Mine": 3, "Medivac": 1},
    )
    load = action({44: "Widow Mine", 45: "Widow Mine"}, at=5400, ability="RightClick", target=51)
    s.orders = [replace(load, target_owner=2)]
    s.losses = [Loss(6910, 66, 5, "Probe", 44, (96, 0))]
    assert not drop(s, unload, 9000, 44)
    s.losses.append(Loss(6940, 67, 5, "Probe", 45, (96, 0)))
    proof, _, _ = drop(s, unload, 9000, 44)
    assert proof.ids == load.ids | unload.ids
    s.orders.append(replace(unload, frame=6400))
    assert not drop(s, unload, 9000, 44)


@pytest.mark.parametrize(
    "ship,kind,n,allowed",
    [
        ("Medivac", "Marine", 8, True),
        ("Medivac", "Marine", 9, False),
        ("Medivac", "Cyclone", 3, False),
        ("Medivac", "Viking", 1, False),
        ("Medivac", "Stalker", 1, False),
        ("Warp Prism", "Stalker", 4, True),
        ("Warp Prism", "Archon", 3, False),
        ("Warp Prism", "Oracle", 1, False),
        ("Transport Overlord", "Queen", 4, True),
        ("Transport Overlord", "Roach", 5, False),
    ],
)
def test_joint_selection_must_fit_the_actual_ship_even_if_every_tag_is_nearby(
    ship, kind, n, allowed
):
    s = front()
    unload = action({51: ship}, at=6906, ability="UnloadTarget", alive={kind: n, ship: 1})
    group = {51: ship, **{i: kind for i in range(1, n + 1)}}
    s.groups = [(6300, group, 5900)]
    s.seen = [(6910, tag, unload.xy) for tag in group]
    found = drop(s, unload, 7500, 20)
    assert bool(found) is allowed
    if found:
        assert found[0].ids == group


def test_targeting_a_ship_is_better_evidence_than_a_larger_shared_selection():
    s = front()
    unload = action(
        {51: "Medivac"},
        at=6906,
        ability="UnloadTargetMedivac",
        alive={"Widow Mine": 2, "Marine": 1, "Medivac": 1},
    )
    load = action({44: "Widow Mine", 45: "Widow Mine"}, at=5400, ability="RightClick", target=51)
    s.orders = [replace(load, target_owner=s.pid)]
    s.groups = [(5200, {**load.ids, **unload.ids, 46: "Marine"}, 5100)]
    s.seen = [(6910, tag, unload.xy) for tag in (44, 45, 46)]
    proof, _, method = drop(s, unload, 7500, 20)
    assert proof.ids == load.ids | unload.ids
    assert method == "Load target"


def test_one_unusable_summary_does_not_remove_the_other_players_order(monkeypatch):
    from companion.browsing.engagements import detect

    sides = [SimpleNamespace(pid=2), SimpleNamespace(pid=5)]
    monkeypatch.setattr(detect, "read_sides", lambda *_: sides)
    monkeypatch.setattr(detect, "commitments", lambda _: ["first", "second"])

    def summarize(side, wave):
        if side.pid == 2:
            raise ValueError("Incomplete type history")
        return wave

    monkeypatch.setattr(detect, "result", summarize)
    assert detect.detect(None, ORIGIN, {}, None) == {5: "second"}


@pytest.mark.parametrize(
    "victim,killers,expected",
    [("Stalker", 6, "Attack"), ("Probe", 6, "Harass"), ("Stalker", 1, "Harass")],
)
def test_one_sided_damage_needs_military_losses_and_actual_army_participation(
    victim, killers, expected
):
    s = front()
    enemy = Side(5, "Protoss", s.away, s.home, s.end, s.losses, [])
    s.orders = [action({i: "Marine" for i in range(1, 9)})]
    s.losses.extend(Loss(6610 + i, 50 + i, 5, victim, 1 + i % killers, (95, 0)) for i in range(6))
    wave, other = classify((s, enemy), s.losses)
    assert wave.role == expected and other is None


def test_worker_site_and_first_links_belong_to_the_chosen_order():
    s = front()
    enemy = Side(5, "Protoss", s.away, s.home, s.end, s.losses, [])
    enemy.halls = [Hall(90, 6100, (92, 0), gone=6800, cancelled=True)]
    army = {i: "Marine" for i in range(1, 9)}
    s.orders = [action({i: "Marine" for i in range(1, 6)}, at=6300), action(army)]
    s.samples = [Sample(6450, 34, 1450, 1819), Sample(6550, 35, 1550, 1950)]
    s.workers = [6180, 6550]
    s.mules = {31: (6100, 6499), 32: (6300, 6600), 33: (6501, None)}
    s.seen = [(6400, i, (90, 0)) for i in range(1, 5)]
    s.losses.extend(
        [
            Loss(6610, 71, 5, "Pylon", 1, (95, 0)),
            Loss(6620, 2, 2, "Marine", 72, (95, 0)),
        ]
    )
    w, _ = classify((s, enemy), s.losses)
    e = result(s, w)
    assert e.role == "Pressure" and not e.objective_cancelled
    assert e.cancellation == 6800 and e.mules == 1 and e.last_worker == 6180
    assert e.army_minerals == 1450 and e.income == 1819
    assert (e.nearby_sample, e.nearby_units) == (6400, 4)
    assert e.first_loss == e.involved_loss == 6610 and e.selected_loss == 6620
    enemy.halls[0].xy = (56, 0)
    w, _ = classify((s, enemy), s.losses)
    assert result(s, w).cancellation is None


def test_a_successful_skirmish_does_not_replace_a_later_established_defense():
    side = front()
    enemy = Side(5, "Terran", side.away, side.home, side.end, side.losses, [])
    side.orders = [
        action({i: "Reaper" for i in range(1, 4)}, at=4225, alive={"Reaper": 4}),
        action({i: "Marine" for i in range(100, 132)}, at=10135, xy=(5, 0), alive={"Marine": 32}),
    ]
    side.losses.extend(
        [
            Loss(4350, 41, 5, "Marine", 1, (95, 0)),
            Loss(4360, 42, 5, "Cyclone", 2, (95, 0)),
            Loss(4370, 3, 2, "Reaper", 43, (95, 0)),
        ]
    )
    skirmish, _ = classify((side, enemy), side.losses)
    assert skirmish.raid and not skirmish.major
    for i in range(8):
        side.losses.append(Loss(10350 + i * 2, 220 + i, 5, "Marine", 100 + i, (5, 0)))
        side.losses.append(Loss(10351 + i * 2, 120 + i, 2, "Marine", 230 + i, (5, 0)))
    selected, _ = commitments((side, enemy))
    assert selected.role == "Defense" and selected.order is side.orders[1]
    assert result(side, selected).opener.order.counts == (("Reaper", 3),)


def test_decisive_advance_with_no_casualties_can_be_the_first_major_attack():
    side = front()
    enemy = Side(5, "Zerg", side.away, side.home, side.end, side.losses, [])
    squad = {i: "Marine" for i in range(1, 15)}
    squad.update({i: "Hellbat" for i in range(15, 21)})
    side.orders = [action(squad, at=8651, alive={"Marine": 18, "Hellbat": 6})]
    for i, unit in enumerate(["Zergling"] * 13 + ["Queen"] * 5 + ["Drone"] * 3):
        side.losses.append(Loss(8664 + i, 100 + i, 5, unit, i % 14 + 1, (95, 0)))
    attack, _ = commitments((side, enemy))
    assert attack.role == "Attack" and attack.major
    summary = result(side, attack)
    assert summary.selected_loss is None
    assert summary.involved_loss == summary.first_loss == 8664


@pytest.mark.parametrize("both_committed", [True, False])
def test_mutual_army_exchange_outranks_a_worker_raid_only_with_both_forces(both_committed):
    side = front("Protoss")
    enemy = Side(5, "Terran", side.away, side.home, side.end, side.losses, [])
    side.orders = [
        action({1: "Adept", 2: "Adept"}, at=4500, alive={"Adept": 2}),
        action({i: "Zealot" for i in range(10, 37)}, at=11366, alive={"Zealot": 32}),
    ]
    enemy.orders = [
        action(
            {i: "Marine" for i in range(100, 147)},
            at=11444,
            alive={"Marine": 47 if both_committed else 100},
        )
    ]
    side.losses.extend(
        [
            Loss(4600, 801, 5, "SCV", 1, (95, 0)),
            Loss(4601, 802, 5, "SCV", 2, (95, 0)),
            *(Loss(11580 + i, 10 + i, 2, "Zealot", 110 + i, (95, 0)) for i in range(5)),
            *(Loss(11590 + i, 100 + i, 5, "Marine", 20 + i, (95, 0)) for i in range(4)),
        ]
    )
    attack, defense = commitments((side, enemy))
    if both_committed:
        assert attack.role == "Attack" and attack.order is side.orders[1]
        assert defense.role == "Defense" and defense.order is enemy.orders[0]
        assert result(side, attack).opener.order.counts == (("Adept", 2),)
    else:
        assert attack.role == "Harass" and attack.order is side.orders[0]
        assert defense is None


def drop_then_home_fight():
    side = front()
    side.end = 8718
    enemy = Side(5, "Protoss", side.away, side.home, side.end, side.losses, [])
    early = {i: "Hellion" for i in range(1, 5)} | {5: "Medivac"}
    defenders = {
        **dict.fromkeys(range(10, 18), "Marine"),
        **dict.fromkeys(range(20, 23), "Siege Tank"),
        **dict.fromkeys(range(30, 32), "Marauder"),
        5: "Medivac",
    }
    alive = {"SCV": 44, "Marine": 13, "Siege Tank": 3, "Marauder": 2, "Medivac": 1}
    side.samples = [Sample(8310, 44, 1350, 2127)]
    side.groups = [(5251, early, 5057)]
    side.orders = [
        action(early, at=5149, alive={"Hellion": 4, "Medivac": 1}),
        action(
            {5: "Medivac"},
            at=5414,
            ability="UnloadTargetMedivac",
            alive={"Hellion": 4, "Medivac": 1},
        ),
        action(dict(list(defenders.items())[:5]), at=8416, xy=(2, 0), alive=alive),
        action(defenders, at=8464, xy=(2, 0), alive=alive),
        action(defenders | {80: "Marine"}, at=8520, xy=(2, 0), alive=alive),
    ]
    side.losses.extend(
        [
            *(Loss(5460 + i * 7, 100 + i, 5, "Probe", 1 + i % 4, (95, 0)) for i in range(9)),
            Loss(8490, 200, 5, "Dark Templar", 30, (2, 0)),
            *(Loss(8498 + i * 19, 300 + i, 2, "SCV", 201, (6, 0)) for i in range(12)),
        ]
    )
    return side, enemy


def test_last_defense_keeps_the_earlier_hellion_drop_as_opener():
    side, enemy = drop_then_home_fight()
    defense, _ = commitments((side, enemy))
    e = result(side, defense)
    assert e.role == "Defense" and e.final_fight
    assert e.order.frame == 8464 < e.first_loss == e.involved_loss == 8490
    assert e.order.counts == (("Marine", 8), ("Siege Tank", 3), ("Marauder", 2), ("Medivac", 1))
    assert e.order.total == 14 and e.workers_lost == 12 and e.workers_before == 44
    assert e.opener.role == "Drop" and e.opener.order.frame == 5414
    assert e.opener.order.counts == (("Hellion", 4), ("Medivac", 1))
    assert e.opener.load_method == "Joint selection"
    assert e.opener.order.members[-1] == e.order.members[-1]


@pytest.mark.parametrize(
    "reason", ["later", "no link", "minor", "post-contact", "picket", "pending"]
)
def test_a_final_fight_needs_a_real_main_army_before_contact(reason):
    side, enemy = drop_then_home_fight()
    if reason == "later":
        side.end += 1400
    elif reason == "no link":
        side.losses[9] = replace(side.losses[9], killer=500)
    elif reason == "minor":
        side.losses[10:] = side.losses[-2:]
    elif reason == "post-contact":
        side.orders[2:4] = []
    elif reason == "picket":
        side.orders[3].ids = {30: "Marauder", 5: "Medivac"}
    else:
        side.orders[3].pending = {70: "Marine"}
    raid, _ = commitments((side, enemy))
    assert raid.role == "Harass" and raid.order.frame == 5149


def test_a_confirmed_push_takes_priority_over_a_last_defense():
    side, enemy = drop_then_home_fight()
    side.orders.insert(2, action({i: "Marine" for i in range(10, 18)}, at=6900))
    side.losses.insert(9, Loss(7110, 601, 5, "Pylon", 11, (95, 0)))
    push, _ = commitments((side, enemy))
    assert push.role == "Pressure" and push.order.frame == 6900
    assert not result(side, push).final_fight


def split_raid(race="Terran", passenger="Widow Mine", ship="Medivac"):
    side = front(race)
    cargo = dict.fromkeys(range(1, 8), passenger)
    alive = {passenger: 7, ship: 2}

    def load(tags, frame, target):
        order = action(tags, at=frame, ability="RightClick", target=target, xy=(target - 80, 1))
        return replace(order, target_kind=ship, target_owner=side.pid)

    near, far = (94, 41), (95, 0)
    side.orders = [
        load(cargo, 6000, 80),
        load(dict.fromkeys(range(2, 8), passenger), 6010, 81),
        action({81: ship}, at=6900, ability="UnloadTarget", xy=near, alive=alive),
        action({80: ship}, at=7300, ability="UnloadTarget", xy=far, alive=alive),
    ]
    side.losses = [
        *(Loss(6910 + i, 150 + i, 5, "Probe", i, near) for i in range(5, 8)),
        *(Loss(7310 + i, 150 + i, 5, "Probe", i, far) for i in range(1, 4)),
        Loss(7330, 4, side.pid, passenger, 92, far),
    ]
    order = action(dict.fromkeys(range(100, 120), passenger), at=8000)
    return side, SimpleNamespace(role="Attack", first=order, order=order, boundary=8040)


@pytest.mark.parametrize(
    "race,passenger,ship",
    [
        ("Terran", "Widow Mine", "Medivac"),
        ("Protoss", "Stalker", "Warp Prism"),
        ("Zerg", "Roach", "Transport Overlord"),
    ],
)
def test_split_opener_counts_every_passenger_once_and_retains_each_trip(race, passenger, ship):
    side, wave = split_raid(race, passenger, ship)
    early = opener(side, wave)
    assert early.role == "Drop" and early.counts == ((passenger, 7), (ship, 2))
    assert (early.load_frame, early.order.frame) == (6010, 6900)
    assert early.order.members == ((passenger, (5, 6, 7)), (ship, (81,)))
    assert (early.second.load_frame, early.second.order.frame) == (6000, 7300)
    assert early.second.order.members == ((passenger, (1, 2, 3, 4)), (ship, (80,)))
    assert type(early).model_validate_json(early.model_dump_json()) == early


@pytest.mark.parametrize(
    "reason",
    [
        "missing passenger",
        "overlap",
        "different selection",
        "separate loads",
        "pickup",
        "owner",
        "pending",
        "lost early",
        "not enough space",
        "same landing",
        "late landing",
        "unload after push",
        "same size",
        "independent trips",
        "joint unload",
        "early unload",
    ],
)
def test_separate_or_unverified_drops_do_not_combine(reason):
    side, wave = split_raid()
    first, second, near, far = side.orders
    if reason == "missing passenger":
        side.losses.pop()
    elif reason == "overlap":
        side.losses.insert(3, Loss(6950, 202, 5, "Probe", 2, near.xy))
    elif reason == "different selection":
        second.ids[8] = "Widow Mine"
    elif reason == "separate loads":
        second.frame += 60
    elif reason == "pickup":
        second.xy = (30, 0)
    elif reason == "owner":
        second.target_owner = 5
    elif reason == "pending":
        first.pending = {8: "Widow Mine"}
    elif reason == "lost early":
        side.losses.insert(0, Loss(6200, 2, 2, "Widow Mine", 92, (10, 0)))
    elif reason == "not enough space":
        side.losses[0] = replace(side.losses[0], xy=far.xy, frame=7315)
    elif reason == "same landing":
        near.xy = far.xy
        side.losses = [replace(d, xy=far.xy) for d in side.losses]
    elif reason == "late landing":
        far.frame += 400
        side.losses[3:] = [replace(d, frame=d.frame + 400) for d in side.losses[3:]]
    elif reason == "unload after push":
        wave.first = replace(wave.first, frame=7299)
    elif reason == "same size":
        wave.order.ids = dict.fromkeys(range(100, 109), "Marine")
    elif reason == "independent trips":
        first.ids = dict.fromkeys(range(1, 5), "Widow Mine")
        second.ids = dict.fromkeys(range(5, 8), "Widow Mine")
    elif reason == "joint unload":
        near.ids[80] = "Medivac"
    else:
        side.orders.insert(2, replace(far, frame=6680, xy=(4, 1), progress=0.04, ready=6500))
    early = opener(side, wave)
    assert not early or early.second is None


def test_a_last_failed_attack_needs_losses_from_the_actual_selected_force():
    side = front("Zerg")
    side.end = 8000
    enemy = Side(5, "Terran", side.away, side.home, side.end, side.losses, [])
    group = dict.fromkeys(range(1, 46), "Zergling")
    side.orders = [action(group, at=7500, alive={"Zergling": 45})]
    side.losses.extend(Loss(7750 + i * 10, i, 2, "Zergling", 80, (95, 0)) for i in range(1, 15))
    attack, _ = commitments((side, enemy))
    assert attack.final_fight and attack.role == "Attack" and attack.order.ids == group
    side.losses[:] = [replace(d, tag=d.tag + 100) for d in side.losses]
    assert not next(commitments((side, enemy)))


def test_history_recorder_accepts_player_stats_from_build_timelines():
    from companion.replay_timeline import build_timelines

    one, two = front("Terran"), front("Zerg")
    two.pid = 1
    history = History({1: two, 2: one}, [])
    stats = event(
        "PlayerStatsEvent",
        300,
        pid=2,
        workers_active_count=20,
        minerals_used_current_army=150,
        minerals_collection_rate=950,
        minerals_lost_army=0,
        minerals_used_current=1100,
        minerals_lost=50,
    )
    build_timelines(
        history.events([stats]), origin=ORIGIN, players={1, 2}, end=600, recorder=history
    )
    assert one.samples == [Sample(300, 20, 150, 950, 0, 1100, 50)]
    assert two.samples == []
