"""An opening has one strategy, a separate earlier action and an observed encounter."""

import pytest
from test_browsing_ui import opened
from test_engagement_tickets import changed, pair
from test_engagements import action, click, drop_then_home_fight, front, push, split_raid
from test_replay_archive import ORIGIN, RAW
from test_ticket_browser import selected

from companion.browsing import extract, index
from companion.browsing.benchmarks import benchmark, short_title
from companion.browsing.engagements.detect import home_fight, investment, mineral_investment, result
from companion.browsing.engagements.evidence import (
    Expansion,
    HomeFight,
    Investment,
    MineralInvestment,
)
from companion.browsing.engagements.openers import opener
from companion.browsing.engagements.presentation import describe
from companion.browsing.engagements.tracker import Hall, Loss, Sample, read_sides
from companion.browsing.engagements.waves import commitments
from companion.browsing.intent import assess
from companion.browsing.openings import LOCAL, Card, Step
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import Deck, Filters
from companion.opponents.tracker import FPS
from companion.play.choices import Tray
from companion.play.roster import ReadOnlyTickets
from companion.play.session import Opening


def at(seconds):
    return round(seconds * FPS)


def example(matchup="TvP", time=320, **changes):
    race, unit, support = {
        "T": ("Terran", "Marine", "Medivac"),
        "P": ("Protoss", "Stalker", "Observer"),
        "Z": ("Zerg", "Zergling", "Overseer"),
    }[matchup[0]]
    first, _ = extract.extract(push(race, unit, support, at(time)), ORIGIN)
    details = Investment(
        through=at(720),
        recent_workers=6,
        following_workers=9,
        next_worker=at(time + 5),
        army_share=0.85,
        output=(4, 5, 6, 6),
    )
    facts = {
        "workers": 38,
        "bases": 2,
        "army_minerals": 1450,
        "income": 1819,
        "last_worker": at(time - 10),
        "investment": details,
    }
    facts.update(changes)
    e = first.card.engagement.model_copy(update=facts)
    return first.card.model_copy(update={"matchup": matchup, "engagement": e, "frames": at(720)})


def with_context(c, **changes):
    e = c.engagement
    v = e.investment.model_copy(update=changes)
    return c.model_copy(update={"engagement": e.model_copy(update={"investment": v})})


def late_cc(seconds):
    return Expansion(frame=at(seconds))


def test_cure_timing_survives_an_earlier_raid_and_delayed_cc():
    card = with_context(
        example(workers=34),
        third=late_cc(487),
        workers_lost_before=4,
        workers_killed=4,
        workers_killed_by_group=4,
        following_workers=10,
    )
    assert card.badge == "Timing" and not assess(card).upgrade
    assert card.engagement.encounter == "Attack"
    assert card.engagement.order.frame == at(320)
    assert "8:07" in describe(card) and "Killed by this selection · 4" in describe(card)
    assert with_context(card, third=late_cc(345)).badge == "Pressure"
    assert with_context(card, workers_lost_before=15).badge != "Timing"
    assert with_context(card, third=None, through=at(361)).badge != "Timing"
    assert with_context(card, third=Expansion(frame=at(487), abandoned=True)).badge != "Timing"
    assert with_context(card, army_share=0.18).badge != "Timing"


def test_identical_third_start_is_late_only_in_the_right_matchup():
    tvp = with_context(example(), third=late_cc(345))
    tvt = tvp.model_copy(update={"matchup": "TvT"})
    assert tvp.badge == "Pressure" and tvt.badge == "Timing"


def test_matching_upgrade_timing_and_fast_economy_take_priority_over_the_same_force():
    timing = with_context(
        example(time=348, workers=40),
        third=late_cc(404),
        upgrades=(("Stimpack", at(304)), ("Combat Shield", at(319))),
    )
    assert timing.badge == "Timing" and assess(timing).upgrade == ("Combat Shield", at(319))
    early = with_context(
        example("TvZ", time=354, workers=54, bases=3),
        third=late_cc(158),
        upgrades=(("Combat Shield", at(330)),),
    )
    assert early.badge == "Macro" and short_title(early).startswith("Fast 3 CC")
    assert with_context(early, workers_killed=24).badge == "Macro"
    assert with_context(timing, workers_killed=16).badge == "Timing"
    assert (
        with_context(timing, third=late_cc(375), upgrades=(("Blink", at(326)),)).badge == "Pressure"
    )


@pytest.mark.parametrize(
    "matchup,upgrade", [("PvT", "Blink"), ("ZvP", "Metabolic Boost"), ("TvT", "Stimpack")]
)
def test_upgrade_has_to_apply_to_the_selected_force_and_precede_the_order(matchup, upgrade):
    # Give Terran an on-time third so delayed expansion cannot independently
    # trigger Timing in the negative upgrade cases.
    card = with_context(example(matchup, time=320), third=late_cc(300))
    assert with_context(card, upgrades=((upgrade, at(310)),)).badge == "Timing"
    assert with_context(card, upgrades=((upgrade, at(321)),)).badge != "Timing"
    assert with_context(card, upgrades=((upgrade, at(210)),)).badge != "Timing"
    assert with_context(card, upgrades=(("Warp Gate research", at(310)),)).badge != "Timing"


def test_zerg_needs_more_than_three_hatcheries_for_a_fast_growth_inference():
    card = with_context(example("ZvT", time=390, bases=3, workers=62), third=late_cc(150))
    assert card.badge == "Pressure"
    assert with_context(card, fourth=late_cc(306)).badge == "Macro"
    assert with_context(card, fourth=late_cc(306), recent_workers=0).badge != "Macro"


def two_base(matchup="TvP", **changes):
    card = example(matchup, time=404, workers=46, last_worker=at(335), **changes)
    facilities = {
        "T": (("Barracks", 5), ("Factory", 1), ("Starport", 1)),
        "P": (("Gateway", 8), ("Robotics Facility", 1)),
        "Z": (),
    }
    return with_context(
        card,
        recent_workers=0,
        next_worker=at(605),
        following_workers=0,
        production=facilities[matchup[0]],
        output=(11, 9, 9, 13),
        minerals=MineralInvestment(start=at(350), end=at(460), army=2550, total=3550),
    )


@pytest.mark.parametrize("matchup", ["TvP", "PvT", "ZvP"])
def test_failed_and_successful_sustained_two_base_attacks_are_all_ins(matchup):
    card = two_base(matchup)
    assert card.badge == "All-in" and card.engagement.investment.workers_killed == 0
    assert with_context(card, workers_killed=27, workers_killed_by_group=20).badge == "All-in"
    assert "72%" in describe(card)
    assert with_context(card, next_worker=None, through=at(451)).badge == "All-in"
    assert with_context(card, next_worker=None, through=at(415)).badge != "All-in"
    assert with_context(card, output=(0, 40, 0, 0)).badge != "All-in"
    assert with_context(card, third=late_cc(412)).badge != "All-in"
    assert with_context(card, next_worker=at(415)).badge != "All-in"
    assert with_context(card, workers_lost_before=11).badge != "All-in"
    assert with_context(card, army_share=0.15).badge != "All-in"
    assert two_base(matchup, role="Defense").badge != "All-in"
    if matchup[0] != "Z":
        assert with_context(card, production=()).badge != "All-in"


def test_a_large_production_snapshot_alone_does_not_make_an_all_in():
    c = two_base()
    v = c.engagement.investment
    lower_share = v.minerals.model_copy(update={"army": 1300})
    assert with_context(c, minerals=lower_share).badge != "All-in"
    assert with_context(c, workers_killed=20, next_worker=at(409)).badge != "All-in"
    assert with_context(c, upgrades=(("Stimpack", at(385)),)).badge == "All-in"
    assert two_base(building=1).badge != "All-in"
    assert two_base(flying=1).badge != "All-in"
    assert with_context(c, through=at(443), next_worker=None).badge == "All-in"


def test_disruption_and_old_records_do_not_invent_an_attack_plan():
    assert example(role="Interrupted").badge == "Interrupted"
    cut = example(role="All-in", last_worker=at(260))
    assert cut.badge == "All-in"
    assert with_context(cut, workers_lost_before=15, first_worker_loss=at(292)).badge == "All-in"
    assert with_context(cut, workers_lost_before=15, first_worker_loss=at(269)).badge == "Unclear"
    assert with_context(example(role="All-in"), workers_lost_before=21).badge == "Unclear"
    assert example(role="Defense").badge == "Unclear"
    card = example(investment=None)
    assert card.badge == "Unclear" and card.opener == "No opener"
    unknown = card.model_copy(update={"engagement": None, "tag": "Timing"})
    assert unknown.badge == "Unclear" and unknown.opener == ""
    assert unknown.model_copy(update={"frames": None}).badge == "Timing"


def test_mineral_investment_credits_losses_excludes_refunds_and_requires_samples_on_both_sides():
    a = Sample(at(270), 45, 1800, 2010, 200, 6800, 200)
    b = Sample(at(380), 45, 1000, 2000, 3000, 7000, 3000)
    value = mineral_investment([a, b], at(320))
    assert (value.army, value.total, value.share) == (2000, 3000, 2 / 3)
    assert mineral_investment([a, b], at(380)) is None
    assert mineral_investment([a, Sample(at(380), 44, 500, 1980)], at(320)) is None
    invalid = Sample(at(380), 45, 1000, 2000, 3000, 5500, 3000)
    assert mineral_investment([a, invalid], at(320)) is None


def test_replay_facts_use_actual_order_boundaries_and_only_own_completed_facilities():
    s = front()
    f = at(300)
    s.halls = [
        Hall(1, 0, (0, 0), ready=0),
        Hall(2, 100, (2, 1), ready=150),
        Hall(3, 250, (3, 1), ready=8000),
    ]
    s.production.update(
        {
            1: ("Factory", 120),
            2: ("Barracks", f),
            3: ("Starport", f + 1),
            4: ("Barracks", 380),
            5: ("Barracks", 580),
        }
    )
    s.completed.update({1: 140, 2: f + 500, 3: f + 780, 4: 780})
    s.destroyed[4] = f - 1
    s.workers = [f - at(60), f, f + 1, f + at(61)]
    s.output = [f + at(n) for n in (-60, -55, -30, -5, 0, 30, 40, 60, 61)]
    s.upgrades = [("Stimpack", f - 10), ("Combat Shield", f + 10)]
    s.losses = [
        Loss(f - 200, 900, 2, "SCV", 4, (1, 1)),
        Loss(f + 200, 901, 5, "Probe", 8, (95, 1)),
        Loss(f + 550, 902, 5, "Probe", 9, (95, 1)),
        Loss(f + at(91), 903, 5, "Probe", 8, (95, 1)),
    ]
    v = investment(s, action({8: "Marine"}, at=f))
    assert v.third.frame == 250 and v.fourth is None
    assert v.upgrades == (("Stimpack", f - 10),)
    assert v.production == (("Barracks", 1), ("Factory", 1))
    assert v.output == (2, 2, 1, 2)
    assert v.recent_workers == v.following_workers == 1 and v.next_worker == f + 1
    assert v.workers_lost_before == 1 and v.first_worker_loss == f - 200
    assert v.workers_killed == 2 and v.workers_killed_by_group == 1


def test_macro_hatch_and_cancelled_third_do_not_invent_a_fourth():
    s = front("Zerg")
    s.minerals = [(center + n, 0) for center in (0, 25, 50, 75) for n in range(1, 8)]
    s.halls = [
        Hall(1, 0, (0, 0), ready=0),
        Hall(2, 100, (25, 0), ready=200),
        Hall(3, 300, (3, 0), ready=400),
        Hall(4, 500, (50, 0), gone=850, cancelled=True),
        Hall(5, 650, (75, 0), ready=1040),
    ]
    v = investment(s, action({8: "Zergling"}))
    assert v.third == Expansion(frame=500, abandoned=True) and v.fourth is None


def macro_defense():
    a, b = pair()
    card = with_context(
        example("TvZ", time=326, role="Defense", workers=49, opener=a.card.engagement.opener),
        third=late_cc(155),
        upgrades=(("Stimpack", at(304)),),
    )
    # Use the same verified participants as the fixture. The old production
    # estimate disagrees with the inferred plan.
    a = changed(a, engagement=card.engagement, tag="Timing", frames=card.frames)
    return a, b


def test_zero_duration_replay_keeps_both_players_without_suggesting_empty_openings(tmp_path):
    records = tuple(
        changed(r, frames=0, end=0, engagement=None, estimate=None, army=()).model_copy(
            update={"steps": ()}
        )
        for r in pair("Pressure")
    )
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", records)], index.REVISION)
    deck = Deck.read(store, None, {}, saved=False)
    assert deck.replays[0].sides == tuple(r.card for r in records)
    assert not deck.openings and not store.counts()
    for r in records:
        assert not store.events(r.card.race)
        assert not store.page(r.card.race, include_defenses=True).matches


def test_badge_filter_and_play_use_only_the_classified_plan(tmp_path):
    a, b = macro_defense()
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", (a, b))], index.REVISION)
    deck = Deck.read(store, None, {}, saved=False)
    assert a.card.badge == "Macro" and a.card.defending
    assert a.card.opener == "Drop"
    assert Card.model_validate_json(a.card.model_dump_json()) == a.card
    assert deck.search(Filters(), replays=False).matches == 1
    assert deck.search(Filters(strategy="Macro"), replays=False).matches == 0
    assert (
        deck.search(Filters(strategy="Timing", include_defenses=True), replays=False).matches == 0
    )
    f = Filters(strategy="Macro", opener="Drop", include_defenses=True)
    assert Filters.read(f.dump()) == f
    assert Filters.read('{"strategy":"Defense"}') == Filters(include_defenses=True)
    assert [t.card for t in deck.search(f, replays=False).rows] == [a.card]
    assert (
        deck.search(Filters(opener="No opener", include_defenses=True), replays=False).matches == 0
    )
    assert deck.search(f, replays=True).rows[0].sides == (a.card, b.card)
    assert store.page("Terran", tag="Timing", include_defenses=True).matches == 0
    assert store.page("Terran", tag="Macro", include_defenses=True, sort="Tag").rows == [a.card]
    assert Opening.shared(a.card).tag == a.card.badge
    assert "Macro" in benchmark(a).hint and "Defense" in benchmark(a).hint


def test_opening_controls_opt_in_without_hiding_explicit_saves_or_a_replay_link(app, service):
    a, b = macro_defense()
    store = BrowseStore(service.folder)
    store.publish([(ORIGIN, LOCAL, "", (a, b))], index.REVISION)
    store.save(a.card.id)
    saved = Deck.read(store, service.replays, {}, saved=True)
    assert saved.search(Filters(), replays=False).rows[0].card == a.card
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.show_tickets(False, replays=False, key=a.card.id)
        view = selected(app, window, False, a.card.id)
        side = view.side
        assert side.defenses.isVisible() and not side.defenses.isChecked()
        assert side.list.currentItem() is None and side.list.count() == 1
        assert side.strategy.findText("Defense") < 0 and side.strategy.findText("Harass") < 0
        side.opener.setCurrentText("Drop")
        assert side.list.count() == 0
        side.defenses.click()
        side.strategy.setCurrentText("Macro")
        assert side.list.count() == 1 and view.selected.card.id == a.card.id
        side.remember()
        loaded = Filters.read(side.settings.value(side.prefix + "players"))
        assert loaded.include_defenses and loaded.strategy == "Macro" and loaded.opener == "Drop"
        side.strategy.setCurrentText("Timing")
        assert side.list.count() == 0
        side.clear.click()
        assert not side.defenses.isChecked() and side.opener.currentIndex() == 0
        assert side.list.count() == 1 and view.selected.key == b.card.id
        window.show_tickets(True, replays=False, key=a.card.id)
        library = selected(app, window, True, a.card.id)
        assert not library.side.defenses.isVisible() and library.side.list.count() == 1


def test_refresh_during_search_keeps_the_latest_text_and_matching_results(app, service):
    a, b = macro_defense()
    store = BrowseStore(service.folder)
    store.publish([(ORIGIN, LOCAL, "", (a, b))], index.REVISION)
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.show_tickets(False, replays=False, key=b.card.id)
        view = selected(app, window, False, b.card.id)
        side = view.side
        assert side.list.count() == 1
        side.query.setText("Macro")
        assert side.timer.isActive()
        # The scan publishes its final deck before the debounce timer fires.
        view.loaded((view.deck, view.members))
        assert side.query.text() == side.state.query == "Macro"
        assert not side.timer.isActive() and side.list.count() == 0
        side.defenses.click()
        assert side.list.count() == 1 and view.selected.key == a.card.id
        side.query.clear()
        view.loaded((view.deck, view.members))
        assert side.state.query == "" and side.list.count() == 2


@pytest.mark.parametrize("opponent", [True, False])
def test_play_shows_defenses_only_on_request_or_in_saved_library(app, opponent):
    a, b = macro_defense()
    one, two = Opening.shared(a.card), Opening.shared(b.card)
    tray = Tray(opponent)
    try:
        tray.bind({one.key: one}, {one.key: one, two.key: two}, None)
        tray.source.setCurrentIndex(1)
        assert tray.filtered == [two.key]
        tray.defenses.click()
        tray.style_filter.setCurrentText("Timing")
        assert not tray.filtered
        tray.style_filter.setCurrentText("Macro")
        assert tray.filtered == [one.key]
        tray.defenses.click()
        assert not tray.filtered
        tray.source.setCurrentIndex(0)
        assert tray.defenses.isHidden() and tray.filtered == [one.key]
    finally:
        tray.deleteLater()


def test_v6_order_upgrade_reuses_exact_selection_and_preserves_saved_edits(tmp_path, monkeypatch):
    folder = tmp_path / "profile"
    path = tmp_path / "earlier.SC2Replay"
    path.write_bytes(RAW)
    game = push()
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **kw: game)
    a, b = extract.extract(game, ORIGIN)
    old = changed(a, engagement=a.card.engagement.model_copy(update={"investment": None}))
    store = BrowseStore(folder)
    store.publish([(ORIGIN, LOCAL, "", (old, b))], 6, sources=[index.source_hint(ORIGIN, path)])
    store.save(a.card.id)
    store.edit(a.card.id, name="Keep my name", favorite=True)
    with store.connect() as db:
        db.execute("PRAGMA user_version=6")
    current = BrowseStore(folder)
    assert [c.id for c in current.pending_saved()] == [a.card.id]
    deck = Deck.read(current, None, {}, saved=False)
    assert deck.openings[0].card.badge == "Unclear"
    assert index.scan(current, folder, published=deck.apply_orders).added == 2
    assert deck.openings[0].card.engagement == a.card.engagement
    assert deck.openings[0].card.badge == "Pressure"
    assert index.scan(current, folder).added == 0
    assert not current.pending_saved()
    updated = current.load(a.card.id, saved=True)
    assert updated.card.name == "Keep my name" and updated.card.favorite
    assert updated.card.engagement == a.card.engagement and updated.steps == a.steps
    other = a.card.engagement.order.model_copy(update={"index": 999})
    different = changed(a, engagement=a.card.engagement.model_copy(update={"order": other}))
    assert not deck.apply_orders((different.card,))


def test_saturation_can_coincide_with_departure_or_end_just_after_the_order():
    card = two_base("PvT")
    e = card.engagement
    order = e.order.frame
    near = card.model_copy(
        update={"engagement": e.model_copy(update={"last_worker": order - at(4)})}
    )
    stopped = with_context(near, recent_workers=2, next_worker=None, through=order + at(160))
    assert stopped.badge == "All-in"
    saturated = with_context(stopped, recent_workers=10)
    assert saturated.badge == "All-in"
    assert with_context(saturated, next_worker=order + at(110)).badge != "All-in"
    assert with_context(saturated, third=late_cc(515)).badge != "All-in"
    assert with_context(saturated, through=order + at(110)).badge != "All-in"
    assert with_context(stopped, minerals=None).badge != "All-in"
    assert with_context(stopped, third=late_cc(470)).badge != "All-in"
    prior = card.model_copy(
        update={"engagement": e.model_copy(update={"last_worker": order - at(118)})}
    )
    restarted = with_context(prior, next_worker=order + at(20), following_workers=3)
    assert restarted.badge == "All-in"
    assert with_context(restarted, following_workers=8).badge != "All-in"


def test_expensive_army_batches_are_measured_against_the_players_own_income():
    card = with_context(two_base("PvP"), output=(3, 3, 2, 7))
    assert card.badge == "All-in"
    # Same volume and share, but far less investment than a minute's income.
    cheaper = card.engagement.investment.minerals.model_copy(update={"army": 700, "total": 900})
    assert with_context(card, minerals=cheaper).badge != "All-in"
    assert with_context(card, output=(0, 0, 4, 7)).badge != "All-in"


@pytest.mark.parametrize("matchup", ["TvP", "PvT", "ZvP"])
def test_match_ending_in_the_first_exchange_preserves_evidence_of_a_prior_cut(matchup):
    card = two_base(matchup)
    order = card.engagement.order.frame
    end = order + at(20)
    card = with_context(
        card,
        through=end,
        next_worker=None,
        output=(9, 10, 0, 0),
        minerals=None,
    ).model_copy(update={"frames": end})
    assert card.badge == "All-in" and "game ended" in describe(card)
    assert with_context(card, workers_killed=21).badge == "All-in"
    # The analysis horizon and the actual end of a game are distinct.
    assert card.model_copy(update={"frames": end + at(40)}).badge != "All-in"
    assert (
        with_context(card, through=order + at(2)).model_copy(update={"frames": order + at(2)}).badge
        != "All-in"
    )
    assert with_context(card, output=(0, 20, 0, 0)).badge != "All-in"
    assert with_context(card, workers_lost_before=8).badge != "All-in"
    assert with_context(card, next_worker=order + at(8)).badge != "All-in"
    assert with_context(card, third=late_cc(410)).badge != "All-in"
    assert with_context(card, army_share=0.65).badge != "All-in"
    no_contact = card.engagement.model_copy(update={"involved_loss": None})
    assert card.model_copy(update={"engagement": no_contact}).badge != "All-in"


def pulling_workers(count, role="Attack"):
    card = example(time=395, workers=38, role=role, last_worker=at(380))
    e = card.engagement
    order = e.order.model_copy(
        update={
            "members": (("Marine", tuple(range(101, 125))), ("SCV", tuple(range(200, 200 + count))))
        }
    )
    card = card.model_copy(update={"engagement": e.model_copy(update={"order": order})})
    return with_context(
        card,
        through=at(434),
        next_worker=None,
        following_workers=0,
        minerals=MineralInvestment(start=at(340), end=at(430), army=1500, total=1600),
        production=(("Barracks", 3), ("Factory", 1), ("Starport", 1)),
        output=(8, 7, 9, 1),
    ).model_copy(update={"frames": at(434)})


def test_large_worker_pull_with_army_spending_is_distinct_from_repairs_or_defense():
    card = pulling_workers(16)
    assert card.badge == "All-in"
    assert "16 of 38 (42%)" in describe(card) and "0 on the first order" in describe(card)
    assert benchmark(card).counts == (("Marine", 24), ("SCV", 16))
    assert with_context(card, workers_killed=21).badge == "All-in"
    assert pulling_workers(5).badge != "All-in"
    assert pulling_workers(8).badge != "All-in"
    assert pulling_workers(16, role="Defense").badge == "Unclear"
    assert with_context(card, minerals=None).badge != "All-in"
    assert with_context(card, army_share=0.25).badge != "All-in"
    lighter = card.engagement.investment.minerals.model_copy(update={"army": 500})
    assert with_context(card, minerals=lighter).badge != "All-in"
    expanding = card.engagement.model_copy(update={"building": 1})
    assert card.model_copy(update={"engagement": expanding}).badge != "All-in"


def test_upgrade_finished_on_the_way_is_separate_from_the_departure_timing():
    card = with_context(
        example(time=422.01, first=at(399.55)),
        upgrades=(
            ("Stimpack", at(391.21)),
            ("Combat Shield", at(398.57)),
            ("Infantry Weapons Level 1", at(404.55)),
        ),
    )
    assert assess(card).upgrade == ("Combat Shield", at(398.57))
    text = describe(card)
    assert "ready for the first order · Stimpack 6:31" in text
    assert "Combat Shield 6:38" in text
    assert "completed during the push · Infantry Weapons Level 1 6:44" in text


@pytest.mark.parametrize(
    "matchup,rank,sites", [("ZvT", "fourth", 4), ("PvT", "third", 3), ("TvP", "third", 3)]
)
def test_abandoned_expansion_must_be_backed_by_established_mining_bases(matchup, rank, sites):
    def plan(bases, workers=75):
        c = example(matchup, time=414, bases=bases, workers=workers)
        return with_context(c, **{rank: Expansion(frame=at(310), abandoned=True)})

    assert plan(sites - 1).badge != "Macro"
    assert plan(sites, workers=49).badge != "Macro"
    recovered = plan(sites)
    assert recovered.badge == "Macro"
    assert "cancelled before completion" in describe(recovered)
    assert f"{sites} bases at mineral lines" in describe(recovered)
    assert "bases at mineral lines" not in describe(plan(sites - 1))


def roach_wave():
    s = front("Zerg")
    s.workers = [at(t) for t in (156, 164, 217, 217, 234, 234, 240, 240, 245, 253, 253, 256)]
    s.output = [at(207)] * 5 + [at(230)] * 3
    order = action({t: "Roach" for t in range(600, 608)}, at=at(233), alive={"Roach": 13})
    v = investment(s, order, contact=at(245))
    card = example(
        "ZvP",
        time=233,
        order=order.selection(),
        role="Attack",
        first_counts=(("Roach", 8),),
        workers=24,
        income=1126,
        army_minerals=950,
        bases=3,
        last_worker=at(217),
        first_loss=at(245),
        involved_loss=at(245),
        investment=v,
    )
    return with_context(card, third=Expansion(frame=at(135)), fourth=Expansion(frame=at(355)))


def test_zerg_can_time_a_committed_wave_without_an_upgrade_or_a_single_kill():
    c = roach_wave()
    v = c.engagement.investment
    gap = v.drone_pause
    assert (gap.start, gap.resumed, gap.army_before) == (at(164), at(217), 5)
    assert gap.drones_before_contact == 6 and gap.reinforcements == 0
    assert c.badge == "Timing" and not c.replay_only and not assess(c).upgrade
    assert "paused for 53s" in describe(c) and "before contact · 6" in describe(c)
    assert with_context(c, workers_killed=13, workers_killed_by_group=13).badge == "Timing"
    assert with_context(c, drone_pause=None, workers_killed=13).badge == "Pressure"
    assert with_context(c, following_workers=1).badge == "Pressure"
    assert with_context(c, army_share=0.25).badge == "Pressure"
    assert with_context(c, workers_lost_before=6).badge == "Pressure"
    for change in ({"drones_before_contact": 0}, {"army_before": 1}, {"start": at(185)}):
        assert with_context(c, drone_pause=gap.model_copy(update=change)).badge == "Pressure"
    assert c.model_copy(update={"matchup": "PvZ"}).badge == "Pressure"


def test_drone_pause_uses_only_preorder_gap_and_first_contact():
    s = front("Zerg")
    s.workers = [at(t) for t in (100, 145, 190, 191, 320)]
    order = action({1: "Roach"}, at=at(200))
    v = investment(s, order, contact=at(191))
    # The long gap after 191 was only nine seconds old at the order.
    gap = v.drone_pause
    assert (gap.start, gap.resumed, gap.drones_before_contact) == (at(145), at(190), 1)
    assert not investment(s, order).drone_pause.drones_before_contact
    s.workers = []
    assert investment(s, order).drone_pause is None
    s.workers = [at(161)]
    assert investment(s, order).drone_pause.resumed is None
    s.race = "Terran"
    assert investment(s, order).drone_pause is None


def test_a_third_hatch_under_construction_can_support_a_sustained_all_in():
    c = roach_wave()
    e = c.engagement
    f = e.order.frame
    s = front("Zerg")
    s.workers = [f - at(60), f + at(125)]
    s.output = [f + at(t) for t in (-40, -10, 20, 42, 87, 118, 121, 127) for _ in range(6)]
    gap = investment(s, action({1: "Roach"}, at=f)).drone_pause
    assert (gap.army_before, gap.reinforcements) == (12, 24)
    e = e.model_copy(update={"building": 1, "bases": 2, "last_worker": gap.start})
    military = MineralInvestment(start=f - at(54), end=f + at(58), army=1600, total=2800)
    full = with_context(
        c.model_copy(update={"engagement": e}),
        drone_pause=gap,
        next_worker=gap.resumed,
        recent_workers=0,
        following_workers=0,
        output=(6, 6, 6, 6),
        third=Expansion(frame=f - at(50)),
        minerals=military,
        upgrades=(("Glial Reconstitution", f - at(17)),),
    )
    assert full.badge == "All-in" and "reinforcements" in describe(full)
    assert "24 through" in describe(full)
    assert (
        with_context(full, drone_pause=gap.model_copy(update={"reinforcements": 0})).badge
        == "Timing"
    )
    assert with_context(full, fourth=Expansion(frame=f + at(20))).badge == "Timing"
    assert with_context(full, minerals=None).badge == "Timing"
    end = f + at(35)
    closing = with_context(
        full,
        through=end,
        drone_pause=gap.model_copy(update={"resumed": None, "reinforcements": 15}),
        next_worker=None,
    )
    assert closing.badge == "Timing"
    assert closing.model_copy(update={"frames": end}).badge == "All-in"


def test_drone_data_refreshes_saved_cards_and_removes_the_old_strategy_from_search(tmp_path):
    a, b = extract.extract(push("Zerg", "Roach", "Overseer", at(233)), ORIGIN)
    c = roach_wave()
    extra = Step(frame=at(181), action="Build", name="Evolution Chamber")
    current = changed(a, frames=c.frames, engagement=c.engagement).model_copy(
        update={"steps": (*a.steps, extra)}
    )
    prior = changed(current, engagement=with_context(c, drone_pause=None).engagement)
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", (prior, b))], 7)
    store.save(prior.card.id)
    with store.connect() as db:
        # The old rules cached a different label than the current rules use
        # while the Drone history is still missing.
        db.execute("UPDATE sides SET search=replace(search,'pressure','macro')")
        for table in ("sides", "saved"):
            db.execute(
                f"UPDATE {table} SET card=json_remove(card,'$.engagement.investment.drone_pause')"
            )
        db.execute("PRAGMA user_version=7")
    store = BrowseStore(tmp_path)
    assert ORIGIN not in store.indexed(index.REVISION)[1]
    assert [r.id for r in store.pending_saved()] == [prior.card.id]
    deck = Deck.read(store, None, {}, saved=False)
    assert deck.search(Filters(query="Pressure"), replays=False).matches == 1
    assert not deck.search(Filters(query="Macro"), replays=False).matches
    assert deck.search(Filters(query="Evolution Chamber"), replays=False).matches == 1
    assert not store.page("Zerg", query="Macro").matches
    assert store.page("Zerg", query="Pressure Evolution Chamber").matches == 1
    store.publish([(ORIGIN, LOCAL, "", (current, b))], index.REVISION)
    deck.apply_orders((current.card, b.card))
    for fresh in (deck, Deck.read(store, None, {}, saved=False)):
        for replays in (False, True):
            assert not fresh.search(Filters(query="Pressure"), replays=replays).matches
            assert not fresh.search(Filters(query="Macro"), replays=replays).matches
            query = Filters(query="Timing Evolution Chamber")
            assert fresh.search(query, replays=replays).matches == 1
        assert fresh.search(Filters(query="Timing"), replays=False).matches == 1
        assert fresh.search(Filters(strategy="Timing"), replays=False).matches == 1
    assert store.load(current.card.id, saved=True).card.badge == "Timing"


def test_worker_only_move_proves_earlier_commitment_without_becoming_a_benchmark():
    g = push()
    workers = tuple(
        event.unit_id
        for event in g.tracker_events
        if event.unit_type_name == "SCV" and not event.frame
    )
    assert len(workers) == 12
    g.game_events[:0] = click(at(265), workers, ability="Move")
    players = extract.verified_players(g)
    sides = {pid: extract.Perspective(player) for pid, player in players.items()}
    sides[2].base, sides[5].base = (0, 0), (100, 0)
    side, _ = read_sides(g, ORIGIN, sides, extract.AttackOrders(g, players))
    assert len(side.worker_orders) == 1
    assert not any(set(workers).intersection(r.ids) for r in side.orders)
    side.samples = [Sample(at(270), 45, 2050, 1791), Sample(at(286), 38, 2100, 391)]
    hits = [Loss(at(275 + i), 300 + i, 2, "SCV", 250, (1, 0)) for i in range(7)]
    group = action({t: "SCV" for t in workers} | {600: "Marine"}, at=at(295))
    assert home_fight(side, group, hits).earlier_pull
    assert not home_fight(
        side, action({workers[0]: "SCV", 600: "Marine"}, at=at(295)), hits
    ).earlier_pull


def counterattack():
    # The first move precedes the raid. The larger attack afterwards adds
    # 18 workers. Seven died at home, and two more finished after the raid.
    card = pulling_workers(18)
    e = card.engagement
    f = e.order.frame
    order = e.order.model_copy(
        update={"members": (("Marine", tuple(range(101, 134))), ("SCV", tuple(range(201, 219))))}
    )
    hold = HomeFight(
        start=f - at(20),
        end=f - at(12),
        lost=7,
        workers_before=45,
        enemy_fighters_lost=1,
        income_before=1791,
        income_low=391,
    )
    e = e.model_copy(
        update={
            "order": order,
            "first": f - at(23),
            "first_counts": (("Marine", 27),),
            "last_worker": f - at(5),
            "workers": 40,
        }
    )
    return with_context(
        card.model_copy(update={"engagement": e, "frames": f + at(92)}),
        through=f + at(92),
        home_fight=hold,
        workers_lost_before=7,
        first_worker_loss=hold.start,
        recent_workers=4,
        upgrades=(("Combat Shield", f - at(24)),),
    )


def test_change_of_plan_after_a_raid_keeps_the_order_but_not_a_learnable_timing():
    c = counterattack()
    e = c.engagement
    v = e.investment
    assert c.badge == "Reactive all-in" and c.replay_only
    assert e.encounter == "Attack" and not c.interrupted and not c.defending
    assert e.order.total == 51 and dict(benchmark(c).counts)["SCV"] == 18
    assert "7 of 45 workers lost" in describe(c)
    assert "18 of 40 (45%)" in describe(c) and "original plan is unclear" in describe(c)
    assert "1,791 to 391" in describe(c)
    assert with_context(c, home_fight=None).badge == "Timing"
    assert not with_context(c, following_workers=9, next_worker=e.order.frame + at(5)).replay_only
    for changes in ({"earlier_pull": True}, {"enemy_fighters_lost": 0}, {"income_low": 1700}):
        hold = v.home_fight.model_copy(update=changes)
        assert not with_context(c, home_fight=hold).replay_only
    stopped = e.model_copy(update={"last_worker": v.home_fight.start - at(30)})
    assert not c.model_copy(update={"engagement": stopped}).replay_only
    assert not with_context(c, workers_lost_before=7, army_share=0.25).replay_only
    assert not with_context(c, third=Expansion(frame=e.order.frame + at(25))).replay_only
    initial_pull = e.model_copy(update={"first_counts": (("Marine", 10), ("SCV", 17))})
    assert not c.model_copy(update={"engagement": initial_pull}).replay_only


@pytest.mark.parametrize("matchup", ["ZvT", "PvP", "TvP"])
def test_without_a_worker_pull_a_new_counterattack_requires_a_severe_prior_loss(matchup):
    c = two_base(matchup)
    e = c.engagement
    f = e.order.frame
    e = e.model_copy(update={"last_worker": f - at(32)})
    prior = counterattack().engagement.investment.home_fight.model_copy(
        update={"start": f - at(40), "end": f - at(25), "lost": 15}
    )
    c = with_context(
        c.model_copy(update={"engagement": e}),
        home_fight=prior,
        first_worker_loss=prior.start,
        workers_lost_before=15,
        recent_workers=2,
    )
    assert c.replay_only and c.badge == "Reactive all-in"
    earlier = e.model_copy(update={"first": f - at(50), "investment": c.engagement.investment})
    assert not c.model_copy(update={"engagement": earlier}).replay_only
    assert not with_context(c, home_fight=prior.model_copy(update={"lost": 6})).replay_only


def test_home_fight_requires_one_mineral_line_and_ignores_distant_attrition():
    s = front()
    f = at(380)
    tags = {i: "SCV" for i in range(1, 17)} | {42: "Marine"}
    order = action(tags, at=f)
    s.samples = [Sample(f - at(24), 45, 2050, 1791), Sample(f - at(6), 38, 2100, 391)]
    s.losses = [Loss(f - at(20 - i), 300 + i, 2, "SCV", 250, (1, 0)) for i in range(7)]
    s.losses.extend(
        [
            Loss(f - at(12), 251, 5, "Adept", 42, (95, 4)),
            Loss(f - at(10), 250, 5, "Stalker", 42, (2, 1)),
        ]
    )
    h = investment(s, order).home_fight
    assert h and (h.lost, h.workers_before, h.enemy_fighters_lost) == (7, 45, 1)
    assert h.income_low == 391 and not h.earlier_pull
    s.orders.append(action(tags, at=f - at(25)))
    assert investment(s, order).home_fight.earlier_pull
    assert not home_fight(s, order, s.losses[:3])
    away = [Loss(f - at(12), i, 2, "SCV", 120, (90, 2)) for i in range(8)]
    assert not home_fight(s, order, away)
    s.samples = []
    assert not home_fight(s, order, s.losses[:7])


def delayed_counterattack():
    # A two-line raid, two more SCVs, then over a minute of army production
    # before the worker pull. The game ends only 35 seconds after the order.
    s = front()
    s.minerals += [(30 + k, 0) for k in range(1, 8)]
    s.halls = [Hall(1, 0, (30, 0), [(0, False, (30, 0))], ready=0)]
    s.losses = [
        Loss(at(t), 300 + i, 2, "SCV", 250, (1, 0) if i < 3 else (30, 0))
        for i, t in enumerate((258, 259, 261, 263, 266, 267, 268, 270))
    ]
    s.losses.extend(
        [
            Loss(at(271), 250, 5, "Adept", 101, (31, 1)),
            Loss(at(272), 251, 5, "Adept", 101, (32, 1)),
        ]
    )
    s.workers = [at(269), at(294), at(295)]
    s.samples = [Sample(at(257), 35, 2050, 1231), Sample(at(271), 30, 2100, 615)]
    f = at(364)
    tags = {i: "Marine" for i in range(101, 133)} | {i: "SCV" for i in range(201, 213)}
    order = action(tags, at=f, alive={"Marine": 32, "SCV": 32})
    s.end = f + at(35)
    s.samples += [
        Sample(at(307), 32, 800, 1420, 0, 3500, 400),
        Sample(at(396), 32, 2450, 985, 0, 5725, 400),
    ]
    s.upgrades = [("Stimpack", at(350))]
    v = investment(s, order)
    card = pulling_workers(12, role="All-in")
    e = card.engagement.model_copy(
        update={
            "order": order.selection(),
            "first": at(349),
            "first_counts": (("Marine", 28),),
            "last_worker": s.workers[-1],
            "workers": 32,
            "first_loss": at(366),
            "involved_loss": at(366),
            "selected_loss": at(368),
            "first_complete": at(349),
            "investment": v,
        }
    )
    return card.model_copy(update={"engagement": e, "frames": s.end})


def test_raid_around_worker_cut_can_precede_the_last_minute_of_the_push():
    c = delayed_counterattack()
    e = c.engagement
    v = e.investment
    hold = v.home_fight
    assert (hold.start, hold.end, hold.lost) == (at(258), at(270), 8)
    assert (hold.enemy_fighters_lost, hold.workers_completed_after) == (2, 2)
    assert v.workers_lost_before == v.recent_workers == v.following_workers == 0
    assert v.first_worker_loss is None
    assert c.badge == "Reactive all-in" and c.replay_only
    assert e.order.total == 44 and dict(e.order.counts)["SCV"] == 12
    assert "8 of 35 workers lost" in describe(c)
    assert "Stimpack suggests a planned timing" in describe(c)
    assert "Workers lost in the minute before" not in describe(c)
    assert "planned timing" not in describe(with_context(c, upgrades=(("Blink", at(350)),)))
    assert with_context(c, home_fight=None).badge == "All-in"
    assert not with_context(c, through=e.order.frame + at(10)).replay_only
    recovered = hold.model_copy(update={"workers_completed_after": 5})
    assert not with_context(c, home_fight=recovered).replay_only
    later = e.model_copy(update={"last_worker": hold.end + at(40)})
    assert not c.model_copy(update={"engagement": later}).replay_only


def test_a_few_losses_at_separate_bases_do_not_add_up_to_a_raid():
    s = front()
    s.halls = [Hall(1, 0, (30, 0), [(0, False, (30, 0))], ready=0)]
    s.minerals += [(30 + k, 0) for k in range(1, 8)]
    s.samples = [Sample(at(257), 35, 2050, 1231), Sample(at(271), 30, 2100, 615)]
    s.losses = [
        Loss(at(258 + i), 300 + i, 2, "SCV", 250, (1, 0) if i < 3 else (30, 0)) for i in range(6)
    ]
    assert investment(s, action({1: "Marine"}, at=at(278))).home_fight is None


@pytest.mark.parametrize("build", [counterattack, delayed_counterattack])
def test_reactive_side_stays_in_replays_and_deliberate_saves_across_upgrade(tmp_path, build):
    a, b = pair()
    c = build()
    current = changed(a, frames=c.frames, engagement=c.engagement)
    prior = changed(current, engagement=with_context(c, home_fight=None).engagement)
    s = BrowseStore(tmp_path)
    s.publish([(ORIGIN, LOCAL, "", (prior, b))], 7)
    s.save(prior.card.id)
    s.edit(prior.card.id, name="Review the counterattack", favorite=True)
    with s.connect() as db:
        for table in ("sides", "saved"):
            db.execute(
                f"UPDATE {table} SET card=json_remove(card,'$.engagement.investment.home_fight')"
            )
        db.execute("PRAGMA user_version=7")
    s = BrowseStore(tmp_path)
    assert [r.id for r in s.pending_saved()] == [prior.card.id]
    assert ORIGIN not in s.indexed(index.REVISION)[1]
    deck = Deck.read(s, None, {}, saved=False)
    assert len(deck.openings) == 2
    s.publish([(ORIGIN, LOCAL, "", (current, b))], index.REVISION)
    deck.apply_orders((current.card, b.card))
    assert [t.key for t in deck.openings] == [b.card.id]
    assert deck.replays[0].sides == (current.card, b.card)
    assert not s.pending_saved()
    assert not s.page("Terran", include_defenses=True).matches and not s.events("Terran")
    assert s.counts() == {b.card.race: 1}
    fresh = Deck.read(s, None, {}, saved=False)
    assert [t.key for t in fresh.openings] == [b.card.id]
    assert fresh.search(Filters(include_defenses=True), replays=False).matches == 1
    saved = s.load(current.card.id, saved=True)
    assert saved.card.badge == "Reactive all-in"
    assert saved.card.name == "Review the counterattack" and saved.card.favorite
    assert saved.steps == a.steps
    other = BrowseStore(tmp_path / "unsaved")
    other.publish([(ORIGIN, LOCAL, "", (current, b))], index.REVISION)
    _, humans, bots, games = ReadOnlyTickets(other).read().merged({}, {}, {}, {}, False)
    assert set(humans) == set(bots) == {b.card.id}
    assert [s.identity for s in games[ORIGIN].sides] == [current.card.id, b.card.id]


def terran_facilities(starport=236):
    return (
        Step(frame=at(47), ready=at(93), action="Build", name="Barracks"),
        Step(frame=at(122), ready=at(165), action="Build", name="Factory"),
        Step(frame=at(starport), ready=at(starport + 36), action="Build", name="Starport"),
    )


def test_terran_third_uses_start_sequence_even_when_clocks_suggest_otherwise():
    card = with_context(example("TvT", time=425, bases=3, workers=56), third=late_cc(265))
    early = card.with_terran_production(terran_facilities(272))
    assert early.badge == "Macro" and short_title(early).startswith("Fast 3 CC")
    assert early.engagement.investment.terran.counts == (1, 1, 0)
    assert "before the first Starport" in describe(early)
    # This Starport finished after the CC start but was already paid for.
    standard = card.with_terran_production(terran_facilities(236))
    assert standard.badge == "Standard" and "1-1-1" in describe(standard)
    assert not short_title(standard).startswith("Fast 3 CC")
    fast_clock = with_context(card, third=late_cc(180)).with_terran_production(
        terran_facilities(169)
    )
    assert fast_clock.badge == "Standard" and not short_title(fast_clock).startswith("Fast 3 CC")
    assert early.engagement.order == standard.engagement.order == card.engagement.order
    assert with_context(standard, recent_workers=0).badge != "Standard"
    assert with_context(standard, workers_lost_before=15).badge != "Standard"
    later = with_context(card, third=late_cc(370), upgrades=(("Stimpack", at(410)),))
    assert later.with_terran_production(terran_facilities()).badge == "Timing"


def test_facility_evidence_excludes_cancellations_flying_buildings_and_ambiguous_starts():
    card = with_context(example("TvT", time=425, bases=3, workers=56), third=late_cc(265))
    rax, factory, port = terran_facilities(300)
    unfinished = Step(frame=at(204), action="Build", name="Starport")
    relocated = Step(frame=at(212), action="Relocate", name="Barracks")
    for steps in [(rax, factory, unfinished), (rax, port), (port,), terran_facilities(265)]:
        assert card.with_terran_production(steps) is card
    steps = (rax, factory, unfinished, relocated, port)
    fast = card.with_terran_production(steps)
    assert fast.engagement.investment.terran.counts == (1, 1, 0)
    assert fast.with_terran_production(steps) is fast
    assert Card.model_validate_json(fast.model_dump_json()) == fast
    more_rax = card.with_terran_production((*steps, rax.model_copy(update={"count": 2})))
    assert more_rax.engagement.investment.terran.counts == (3, 1, 0)
    assert not more_rax.engagement.investment.terran.before_111
    for third in (None, late_cc(424), Expansion(frame=at(200), abandoned=True)):
        other = with_context(card, third=third)
        assert other.with_terran_production(steps) is other


def mixed_army(matchup, seconds, workers, counts, **facts):
    tags = {i: k for i, k in enumerate((k for k, n in counts for _ in range(n)), start=1)}
    group = action(tags, at=at(seconds)).selection()
    card = example(
        matchup,
        time=seconds,
        role="Attack",
        workers=workers,
        bases=3,
        building=1,
        first_counts=group.counts,
        complete_counts=group.counts,
        order=group,
        **facts,
    )
    return card


def test_clem_fast_third_remains_macro_despite_a_standard_follow_up():
    counts = (("Marine", 14), ("Widow Mine", 8), ("Medivac", 5), ("Reaper", 1))
    card = mixed_army("TvZ", 471, 64, counts, last_worker=at(417))
    card = with_context(
        card,
        third=late_cc(159),
        fourth=late_cc(444),
        recent_workers=1,
        next_worker=at(488),
        following_workers=4,
        output=(9, 10, 8, 16),
        minerals=MineralInvestment(start=at(414), end=at(528), army=2750, total=5025),
    ).with_terran_production(terran_facilities(229))
    assert card.badge == "Macro" and "Standard follow-up" in describe(card)
    assert card.engagement.order.counts == counts
    assert "Standard follow-up" not in describe(with_context(card, fourth=None))
    assert with_context(card, recent_workers=5).badge == "Macro"


def test_balanced_standard_needs_positive_evidence_and_does_not_replace_a_timing():
    counts = (
        ("Stalker", 15),
        ("Zealot", 11),
        ("Colossus", 3),
        ("Sentry", 2),
        ("Observer", 2),
        ("Warp Prism", 1),
    )
    card = mixed_army("PvT", 497, 61, counts, last_worker=at(359))
    card = with_context(
        card,
        third=late_cc(222),
        fourth=late_cc(448),
        recent_workers=0,
        following_workers=7,
        output=(3, 11, 10, 3),
        minerals=MineralInvestment(start=at(442), end=at(551), army=3225, total=4625),
    )
    assert card.badge == "Standard" and card.engagement.order.total == 34
    assert "fourth base" in describe(card)
    assert with_context(card, recent_workers=5).badge == "Macro"
    assert with_context(card, upgrades=(("Blink", at(480)),)).badge == "Timing"
    for change in (
        {"fourth": None},
        {"fourth": late_cc(495)},
        {"fourth": Expansion(frame=at(441), abandoned=True)},
        {"minerals": None},
        {"minerals": card.engagement.investment.minerals.model_copy(update={"army": 4410})},
        {"workers_lost_before": 7},
        {"output": (0, 0, 10, 0)},
        {"army_share": 0.21},
    ):
        assert with_context(card, **change).badge == "Unclear"
    support = mixed_army("PvT", 497, 61, (("Stalker", 15), ("Observer", 2)))
    assert (
        support.model_copy(
            update={
                "engagement": support.engagement.model_copy(
                    update={"investment": card.engagement.investment}
                )
            }
        ).badge
        == "Unclear"
    )


def legacy_pair(folder, first, second):
    store = BrowseStore(folder)
    store.publish([(ORIGIN, LOCAL, "", (first, second))], 8)
    store.save(first.card.id)
    store.edit(first.card.id, name="Keep this opening", favorite=True)
    with store.connect() as db:
        db.execute("PRAGMA user_version=8")
    return BrowseStore(folder)


def test_load_evidence_refreshes_in_both_lists_without_changing_the_attack(tmp_path):
    a, b = pair()
    side, wave = split_raid()
    split = opener(side, wave)
    prior = split.model_copy(update={"second": None})
    order = wave.order.selection()
    card = example(
        "TvP",
        time=357,
        role="Attack",
        order=order,
        first=wave.first.frame,
        first_complete=wave.first.frame,
        first_counts=order.counts,
        complete_counts=order.counts,
        opener=prior,
    )
    old = changed(a, frames=card.frames, engagement=card.engagement)
    current = changed(old, engagement=card.engagement.model_copy(update={"opener": split}))
    store = legacy_pair(tmp_path, old, b)
    assert ORIGIN not in store.indexed(index.REVISION)[1]
    assert [r.id for r in store.pending_saved()] == [card.id]
    deck = Deck.read(store, None, {}, saved=False)
    assert not deck.search(Filters(query="split drop"), replays=False).matches
    store.publish([(ORIGIN, LOCAL, "", (current, b))], index.REVISION)
    assert set(deck.apply_orders((current.card,))) == {card.id, ORIGIN}
    assert not deck.apply_orders((old.card,)) and not store.pending_saved()
    for fresh in (deck, Deck.read(store, None, {}, saved=False)):
        for replay in (False, True):
            rows = fresh.search(Filters(query="split drop"), replays=replay).rows
            assert len(rows) == 1
            evidence = rows[0].card.engagement
            assert evidence.order == old.card.engagement.order
            assert evidence.opener.counts == (("Widow Mine", 7), ("Medivac", 2))
            text = rows[0].description
            assert "7 × Widow Mine" in text and "2 × Medivac" in text
            assert "Drop 1" in text and "Drop 2" in text and "inferred" in text
    saved = store.load(card.id, saved=True)
    assert saved.card.engagement == current.card.engagement
    assert saved.steps == a.steps and saved.card.name == "Keep this opening" and saved.card.favorite


def test_a_last_fight_can_replace_a_raid_but_never_a_verified_earlier_attack(tmp_path):
    a, b = pair()
    side, enemy = drop_then_home_fight()
    last = result(side, next(commitments((side, enemy))))
    del side.losses[9:]
    raid = result(side, next(commitments((side, enemy))))
    assert raid.role == "Harass" and last.role == "Defense"
    old = changed(a, frames=side.end, engagement=raid)
    current = changed(old, engagement=last)
    store = legacy_pair(tmp_path, old, b)
    assert ORIGIN not in store.indexed(index.REVISION)[1]
    deck = Deck.read(store, None, {}, saved=False)
    assert store.pending_saved()[0].engagement == raid
    store.publish([(ORIGIN, LOCAL, "", (current, b))], index.REVISION)
    assert set(deck.apply_orders((current.card,))) == {a.card.id, ORIGIN}
    assert not deck.apply_orders((old.card,))
    for fresh in (deck, Deck.read(store, None, {}, saved=False)):
        assert a.card.id not in {t.key for t in fresh.search(Filters(), replays=False).rows}
        assert fresh.replays[0].sides[0].engagement == last
        opt_in = Filters(include_defenses=True, opener="Drop")
        assert fresh.search(opt_in, replays=False).rows[0].card.engagement == last
    saved = store.load(old.card.id, saved=True)
    assert saved.card.engagement == last and saved.card.favorite and saved.steps == a.steps
    earlier = changed(old, engagement=raid.model_copy(update={"role": "Attack"}))
    assert not Deck.read(
        legacy_pair(tmp_path / "earlier", earlier, b), None, {}, saved=False
    ).apply_orders((current.card,))


def test_stored_facility_steps_refresh_strategy_and_search_without_original(tmp_path):
    a, b = pair()
    card = with_context(example(time=425, bases=3, workers=56), third=late_cc(265))
    assert card.badge == "Macro"
    old = changed(a, frames=card.frames, engagement=card.engagement).model_copy(
        update={"steps": terran_facilities(241)}
    )
    store = legacy_pair(tmp_path, old, b)
    assert store.load(card.id, saved=True).card.badge == "Standard"
    assert store.load(card.id, saved=True).card.name == "Keep this opening"
    deck = Deck.read(store, None, {}, saved=False)
    for replay in (False, True):
        assert not deck.search(Filters(query="Macro"), replays=replay).matches
        assert deck.search(Filters(query="Standard Starport"), replays=replay).matches == 1
    assert store.page("Terran", query="Standard Starport").matches == 1
    assert not store.page("Terran", query="Macro").matches
