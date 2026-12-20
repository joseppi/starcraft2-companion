"""Tests for replay supply, cumulative losses, and research progress."""

from types import SimpleNamespace

from test_browsing import event

from companion.opponents.tracker import FPS
from companion.replay_battles import Battle, Loss
from companion.replay_field import FieldRecorder
from companion.replay_stats import (
    Economy,
    battle_cost,
    battle_eligible,
    cumulative_losses,
    economy_at,
    extract_research,
    format_res,
    income_arrows,
    supply_at,
    upgrades_at,
)
from companion.replay_timeline import Count, Snapshot, Upgrade, build_timelines


def test_supply_at_counts_workers_army_half_supply_and_cap():
    snap = Snapshot(
        frame=500,
        units=(
            Count("Drone", 16, 0),
            Count("Zergling", 7, 0),  # 3.5 -> int(3.5 + 4) = 7
            Count("Queen", 2, 0),
            Count("Overlord", 3, 0),
        ),
        facilities=(),
    )
    caps = ((0, 14), (400, 22), (800, 30))
    s = supply_at(snap, caps, 500)
    assert s.workers == 16
    assert s.army == 7
    assert s.total == 23
    assert s.cap == 22


def test_cumulative_losses_includes_unlocated_and_is_reversible():
    events = [
        event("UnitBornEvent", 0, 1 << 18, 2, "Marine"),
        event("UnitBornEvent", 0, 2 << 18, 2, "SCV"),
        event("UnitBornEvent", 0, 3 << 18, 5, "Zergling"),
        event("UnitDiedEvent", 100, 1 << 18, killer_pid=5, location=(10, 10)),
        event("UnitDiedEvent", 200, 2 << 18, killer_pid=5, location=None),
        event("UnitDiedEvent", 250, 3 << 18, killer_pid=2, location=(20, 20)),
    ]
    recorder = FieldRecorder()
    build_timelines(events, origin="a" * 64, players=(2, 5), end=400, recorder=recorder)
    field = recorder.finish()
    assert cumulative_losses(field, 2, 99) == ()
    assert cumulative_losses(field, 2, 100) == (("Marine", 1),)
    assert cumulative_losses(field, 2, 250) == (("SCV", 1), ("Marine", 1))
    assert cumulative_losses(field, 5, 250) == (("Zergling", 1),)
    assert cumulative_losses(field, 2, 100) == (("Marine", 1),)


def test_extract_research_and_upgrades_at_collapse_tiers_and_track_progress():
    start_w1 = round(100 * FPS)
    ready_w1 = round(214 * FPS)
    start_w2 = round(220 * FPS)
    ready_w2 = round(356 * FPS)
    start_stim = round(300 * FPS)
    end = round(360 * FPS)

    timeline = SimpleNamespace(
        pid=1,
        end=end,
        upgrades=(
            Upgrade("Infantry Weapons Level 1", ready_w1),
            Upgrade("Infantry Weapons Level 2", ready_w2),
        ),
    )
    game = SimpleNamespace(
        base_build=89165,
        game_events=[
            SimpleNamespace(
                name="BasicCommandEvent",
                frame=start_w1,
                pid=1,
                ability_name="UpgradeTerranInfantryWeapons1",
            ),
            SimpleNamespace(
                name="BasicCommandEvent",
                frame=start_w2,
                pid=1,
                ability_name="UpgradeTerranInfantryWeapons2",
            ),
            SimpleNamespace(
                name="BasicCommandEvent",
                frame=start_stim,
                pid=1,
                ability_name="ResearchStimpack",
            ),
        ],
    )
    spans = extract_research(game, (timeline,))
    mid = upgrades_at(timeline, spans, start_w1 + (ready_w1 - start_w1) // 2)
    assert mid.done == ()
    assert len(mid.active) == 1
    assert mid.active[0][0] == "Infantry Weapons Level 1"
    assert mid.active[0][1] == 1
    assert 0.45 <= mid.active[0][2] <= 0.55

    late = upgrades_at(timeline, spans, end)
    assert late.done == (("Infantry Weapons Level 2", 2),)
    assert len(late.active) == 1
    assert late.active[0][0] == "Stimpack"
    assert late.active[0][1] is None
    assert 0.5 <= late.active[0][2] <= 0.7

    from companion.replay_stats import TECH_COMPLETE_WINDOW

    # Fallback without game commands still estimates in-progress research before completion.
    fallback_spans = extract_research(None, (timeline,))
    fb_mid = upgrades_at(timeline, fallback_spans, ready_w1 - round(20 * FPS))
    assert any(kind == "Infantry Weapons Level 1" for kind, _, _ in fb_mid.active)

    # Non-tiered tech upgrades stay visible for TECH_COMPLETE_WINDOW after completion, then vanish.
    stim_ready = round(250 * FPS)
    tech_tl = SimpleNamespace(
        pid=1,
        end=round(400 * FPS),
        upgrades=(Upgrade("Infantry Weapons Level 1", ready_w1), Upgrade("Stimpack", stim_ready)),
    )
    assert upgrades_at(tech_tl, (), stim_ready).done == (
        ("Infantry Weapons Level 1", 1),
        ("Stimpack", None),
    )
    assert upgrades_at(tech_tl, (), stim_ready + TECH_COMPLETE_WINDOW).done == (
        ("Infantry Weapons Level 1", 1),
        ("Stimpack", None),
    )
    assert upgrades_at(tech_tl, (), stim_ready + TECH_COMPLETE_WINDOW + 1).done == (
        ("Infantry Weapons Level 1", 1),
    )


def test_income_arrows_economy_and_battle_eligibility():
    assert income_arrows(1100, 1000, gas=False) == (-1, 0)
    assert income_arrows(1250, 1000, gas=False) == (0, 1)
    assert income_arrows(1000, 1550, gas=False) == (1, 2)
    assert income_arrows(2000, 1000, gas=False) == (0, 3)
    assert income_arrows(500, 250, gas=True) == (0, 2)

    assert format_res(950) == "950"
    assert format_res(4200) == "4.2k"

    e1 = Economy(100, 50, 800, 200, 0, 0, 40)
    e2 = Economy(300, 150, 1200, 400, 500, 125, 60)
    assert economy_at(((100, e1), (300, e2)), 50) is None
    assert economy_at(((100, e1), (300, e2)), 200) == e1
    assert economy_at(((100, e1), (300, e2)), 300) == e2

    # <= 2 cheap units skipped; >= 3 units, base loss, or >= 300 resources kept.
    small = Battle(1, (Loss(10, 2, "Marine", 0, 0), Loss(12, 5, "Zergling", 1, 0)), 100)
    assert not battle_eligible(small)
    assert battle_cost({"Marine": 2, "Siege Tank": 1}) == (250, 125)
    expensive = Battle(2, (Loss(10, 2, "Battlecruiser", 0, 0),), 100)
    assert battle_eligible(expensive)
    three = Battle(3, tuple(Loss(10 + i, 5, "Zergling", i, 0) for i in range(3)), 100)
    assert battle_eligible(three)
    base_loss = Battle(4, (Loss(10, 5, "Hatchery", 0, 0),), 100)
    assert battle_eligible(base_loss)


def test_browse_art_level3_upgrade_falls_back_to_level2_installed_art():
    from PySide6.QtGui import QImage

    from companion.browsing.icons import BrowseArt
    from companion.timeline import Pack

    lvl2 = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
    lvl2.fill(0xFF336699)
    art = BrowseArt(Pack(""), "Protoss", installed={"Protoss Ground Weapons Level 2": lvl2})
    art.prepare("Protoss Ground Weapons Level 3")
    assert "Protoss Ground Weapons Level 3" not in art.fallbacks
    assert art.pack.images["Protoss Ground Weapons Level 3"] == lvl2
