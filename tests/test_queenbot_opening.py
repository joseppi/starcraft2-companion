"""Synthetic tracker and participant observations. No installed game or bot required."""

from collections import Counter
from types import SimpleNamespace as Stub
from xml.etree import ElementTree

import pytest

from tools.queenbot_opening import (
    Opening,
    baneling_ability,
    fallback_sites,
    hold_defense_site,
    leaves_exit,
    orient,
)
from tools.queenbot_placement import tower_sites
from tools.queenbot_plan import compile_plan, layout
from tools.queenbot_replay import Goal, compile_opening, link_eggs


def test_baneling_morph_uses_live_ability_name_and_availability():
    links = {80: "MorphZerglingToBaneling", 4121: "Unrelated", 4124: "MorphToBaneling"}
    assert baneling_ability([4, 16, 4121, 4124], links) == 4124
    assert baneling_ability([4, 80], links) == 80
    assert baneling_ability([4, 4121], links) is None
    assert baneling_ability([4124], {4124: "BurrowBanelingDown"}) is None


@pytest.mark.parametrize("kind", ["SPINECRAWLER", "SPORECRAWLER"])
def test_tower_waits_briefly_for_a_local_footprint_in_a_busy_mineral_line(kind):
    goal = Goal(kind, 3091, 3891, site=(46, 159))
    assert hold_defense_site(goal, (41, 160), 3025)
    assert hold_defense_site(goal, (41, 160), 3135)
    assert not hold_defense_site(goal, (41, 160), 3136)
    assert not hold_defense_site(goal, (43, 159), 3025)
    assert not hold_defense_site(goal, goal.site, 3025)
    tech = Goal("SPAWNINGPOOL", 3091, 3891, site=(46.5, 159.5))
    assert not hold_defense_site(tech, (41.5, 160.5), 3025)


def test_blocked_spine_has_local_options_without_entering_another_mining_lane():
    # Site Delta. The older tech-building search shifted this defense 5.1 tiles.
    base = (50.5, 157.5)
    minerals = [
        (45, 162.5),
        (44, 157.5),
        (51, 163.5),
        (50, 164.5),
        (44, 159.5),
        (48, 163.5),
        (43, 158.5),
        (44, 161.5),
    ]
    geysers = [(54.5, 164.5), (43.5, 154.5)]
    options = tower_sites((46, 159), [base], minerals, geysers)
    assert options == [(46, 160), (47, 159), (46, 161)]
    # The equally close tile below the original encroaches on a clear gas route.
    assert (46, 158) in tower_sites((46, 159), [base], minerals, [])


def test_tower_alternatives_obey_footprints_and_the_three_tile_circle():
    site = (15, 20)
    base = (20.5, 20.5)
    choices = tower_sites(site, [base], [], [])
    assert site not in choices
    assert (12, 20) in choices and (12, 21) not in choices
    assert (17, 20) in choices and (18, 20) not in choices
    assert (14, 20) not in tower_sites(site, [base], [(13, 20.5)], [])
    assert (15, 21) not in tower_sites(site, [base], [], [(13.5, 22.5)])


def test_blocked_site_between_bases_prefers_nearby_alternative_across_the_boundary():
    bases = [(12.5, 10.5), (42.5, 10.5)]
    site = (26.5, 10.5)
    alternatives = fallback_sites(site, bases, (60, 60), [], even=False)
    # Only the second base supplies the closer of these two legal positions.
    legal = {(22.5, 10.5), (28.5, 10.5)}
    assert next(p for p in alternatives if p in legal) == (28.5, 10.5)
    assert site not in alternatives and len(set(alternatives)) == len(alternatives)
    even = fallback_sites((26, 10), bases, (60, 60), [], even=True)
    assert even and all(x == int(x) and y == int(y) for x, y in even)


@pytest.mark.parametrize(("site", "size"), [((12.5, 6.5), 3), ((12, 6), 2)])
def test_wall_check_preserves_pathing_and_checks_actual_footprint(site, size):
    grid = {(x, 5): 1 for x in range(10, 16)}

    def exit_open(candidate):
        return all(candidate[x, 5] == 1 for x in range(10, 16))

    assert not leaves_exit(grid, site, size, exit_open)
    assert leaves_exit(grid, (site[0], site[1] + 1), size, exit_open)
    assert len(grid) == 6 and exit_open(grid)


def test_early_hatchery_and_worker_retry_preserve_close_foundation_order():
    opening = Opening(
        [
            Goal("EXTRACTOR", 1000, 1480, site=(12.5, 15.5)),
            Goal("HATCHERY", 1030, 2630, site=(36.5, 20.5)),
            Goal("DRONE", 1040, 1312),
        ]
    )
    gas, hatch, worker = opening.jobs
    assert not list(opening.due(830))
    assert list(opening.due(935)) == [gas]
    gas.assign(935, 42, gas.goal.site)
    gas.release(980)
    assert list(opening.due(982)) == [worker]
    assert list(opening.due(994)) == [gas, worker]
    # A persistently unavailable site must not block other construction.
    assert list(opening.due(1120)) == [gas, hatch, worker]


def event(name, frame, **values):
    return Stub(name=name, frame=frame, **values)


def unit(tag, kind, frame=0, xy=(0, 0), init=False, **values):
    return event(
        "UnitInitEvent" if init else "UnitBornEvent",
        frame,
        control_pid=2,
        unit_id=tag,
        unit_type_name=kind,
        location=xy,
        **values,
    )


def fixture():
    z = Stub(pid=2, play_race="Zerg", team_id=2)
    t = Stub(pid=1, play_race="Terran", team_id=1)
    history = [unit(n, "Drone") for n in range(1, 13)]
    history.extend(
        [
            unit(13, "Hatchery", xy=(20, 20)),
            unit(14, "Overlord"),
            unit(15, "Larva"),
            *(
                event("UnitBornEvent", 0, control_pid=1, unit_id=i, unit_type_name=kind)
                for i, kind in enumerate(["CommandCenter"] + ["SCV"] * 12, 200)
            ),
            unit(16, "Extractor", 200, (22, 26), True),
            event("UnitDiedEvent", 230, unit_id=16),
            unit(17, "SpawningPool", 540, (17, 14), True),
            event("UnitDoneEvent", 1580, unit_id=17),
            event("UnitTypeChangeEvent", 1600, unit_id=15, unit_type_name="Egg"),
            unit(19, "Zergling", 1984, producer_id=15),
            unit(20, "Zergling", 1984, producer_id=15),
            unit(21, "EvolutionChamber", 2200, (24, 19), True),
            unit(22, "EvolutionChamber", 2202, (24, 22), True),
            event("UnitDoneEvent", 2760, unit_id=21),
            event("UnitDoneEvent", 2762, unit_id=22),
        ]
    )
    commands = [
        event(
            "TargetPointCommandEvent",
            500,
            ability_name="BuildSpawningPool",
            player=z,
            location=(17.5, 14.5, 0),
        ),
        event(
            "TargetPointCommandEvent",
            2184,
            ability_name="BuildEvolutionChamber",
            player=z,
            location=(24.5, 22.5, 0),
        ),
        event(
            "TargetPointCommandEvent",
            2186,
            ability_name="BuildBarracks",
            player=t,
            location=(24.5, 19.5, 0),
        ),
        event(
            "UpdateTargetPointCommandEvent",
            2188,
            ability_name="RightClick",
            player=z,
            location=(24.5, 19.5, 0),
        ),
    ]
    return Stub(
        players=[t, z],
        release_string="5.0.14.94137",
        speed="Faster",
        frames=5000,
        tracker_events=history,
        game_events=commands,
        map_hash="test",
    )


def test_only_confirmed_production_in_tracker_order():
    result = compile_opening(fixture(), 100)
    assert result["origin"] == (20.5, 20.5)
    assert result["excluded"] == {"EXTRACTOR": 1}
    goals = [Goal(**g) for g in result["goals"]]
    assert goals == [
        Goal("SPAWNINGPOOL", 540, 1580, site=(17.5, 14.5)),
        Goal("ZERGLING", 1600, 1984, 2),
        Goal("EVOLUTIONCHAMBER", 2200, 2760, site=(24.5, 19.5)),
        Goal("EVOLUTIONCHAMBER", 2202, 2762, site=(24.5, 22.5)),
    ]
    Opening(goals)


def test_wrong_player_and_recycled_tags_cannot_confirm_goals():
    r = fixture()
    r.game_events[0].player = r.players[0]
    with pytest.raises(ValueError, match="matching placement"):
        compile_opening(r, 100)
    with pytest.raises(ValueError, match="Egg"):
        list(link_eggs({123: 20}, {124: Counter({("ZERGLING", 450): 2})}))
    with pytest.raises(ValueError, match="Egg"):
        list(link_eggs({123: 20}, {123: Counter({("ZERGLING", 450): 1})}))


def test_unverified_patch_or_economy_is_rejected():
    r = fixture()
    r.release_string = "5.0.16.0"
    with pytest.raises(ValueError, match="patch"):
        compile_opening(r, 100)
    r = fixture()
    del r.tracker_events[:4]
    with pytest.raises(ValueError, match="economy"):
        compile_opening(r, 100)


@pytest.mark.parametrize("workers", [0, 6, 8, 11, 13])
def test_only_distinct_frame_zero_drones_can_qualify(workers):
    r = fixture()
    r.tracker_events[:12] = [unit(n, "Drone") for n in range(1, workers + 1)]
    if workers == 8:
        r.tracker_events[:0] = [unit(n, "Drone") for n in range(1, 5)]
    r.tracker_events.extend(unit(n, "Drone", 1) for n in range(100, 104))
    r.tracker_events.sort(key=lambda e: e.frame)
    with pytest.raises(ValueError, match="12 starting Drones"):
        compile_opening(r, 100)


def test_original_queenbot_compiler_checks_the_other_side_too():
    replay = fixture()
    replay.tracker_events = [
        e for e in replay.tracker_events if getattr(e, "unit_type_name", "") != "SCV"
    ]
    with pytest.raises(ValueError, match="12-worker"):
        compile_opening(replay, 100)


def test_named_repeated_build_target_does_not_depend_on_an_inferred_right_click():
    r = fixture()
    r.release_string = "5.0.14.93272"
    r.game_events[1].frame = 2100
    r.game_events[-1].ability_name = "BuildEvolutionChamber"
    assert compile_opening(r, 130)["goals"][-2]["site"] == (24.5, 19.5)


def test_opposite_spawn_gas_and_reflected_expansions():
    plan = {
        "origin": [10.5, 12.5],
        "other": [120.5, 90.5],
        "swap": True,
        "opposite_gas": [[[20.5, 25.5], [106.5, 81.5]]],
        "goals": [
            {"kind": "HATCHERY", "start": 950, "end": 2550, "site": [18.5, 30.5]},
            {"kind": "EXTRACTOR", "start": 2700, "end": 3180, "site": [20.5, 25.5]},
        ],
    }
    same = orient(plan, plan["origin"])
    assert [g.site for g in same] == [(18.5, 30.5), (20.5, 25.5)]
    other = orient(plan, plan["other"], [(102.5, 83.5)])
    assert [g.site for g in other] == [(102.5, 83.5), (106.5, 81.5)]
    plan["swap"] = False
    assert orient(plan, plan["other"])[0].site == (112.5, 72.5)
    with pytest.raises(ValueError, match="spawn"):
        orient(plan, (11, 11))


def test_morph_needs_a_distinct_parent():
    goals = [
        Goal("SPAWNINGPOOL", 100, 1100, site=(8.5, 9.5)),
        Goal("ROACHWARREN", 1120, 1990, site=(10.5, 15.5)),
        Goal("ROACH", 2000, 2350),
        Goal("RAVAGER", 2351, 2600),
    ]
    Opening(goals)
    with pytest.raises(ValueError, match="morph source"):
        Opening([*goals, Goal("RAVAGER", 2352, 2601)])


@pytest.mark.parametrize(("reflected", "gas"), [(False, (86.5, 75.5)), (True, (75.5, 86.5))])
def test_infer_layout_from_neutral_geysers(reflected, gas):
    objects = ElementTree.fromstring(f"""
        <Objects>
            <ObjectPoint Type="StartLoc" Position="10.5,10.5,0" />
            <ObjectPoint Type="StartLoc" Position="90.5,90.5,0" />
            <ObjectUnit UnitType="SpacePlatformGeyser" Position="14.5,25.5,0" />
            <ObjectUnit UnitType="VespeneGeyser" Position="{gas[0]},{gas[1]},0" />
        </Objects>
    """)
    entry = {"origin": (10.5, 10.5), "goals": [{"kind": "EXTRACTOR", "site": (14.5, 25.5)}]}
    geometry = layout(entry, objects)
    assert geometry["swap"] is reflected
    assert geometry["opposite_gas"] == [((14.5, 25.5), gas)]
    entry["goals"] *= 2
    with pytest.raises(ValueError, match="distinct"):
        layout(entry, objects)


def test_archive_must_match_the_replay_before_reading_map_data(monkeypatch):
    monkeypatch.setattr("tools.queenbot_plan.decode_replay", lambda _: fixture())
    with pytest.raises(ValueError, match="map edition"):
        compile_plan(b"replay", 100, b"wrong version")


def test_pair_needs_both_tags_and_structure_uses_its_own_tag():
    opening = Opening([Goal("SPAWNINGPOOL", 20, 42, site=(10.5, 8.5)), Goal("ZERGLING", 54, 80, 2)])
    pool, pair = opening.jobs
    pool.assign(5, 3, (10.5, 8.5))
    opening.observe(20, pool.kind, 5, ready=False, site=(10.5, 8.5))
    opening.observe(42, pool.kind, 6, ready=True)
    assert pool.done is None
    opening.observe(42, pool.kind, 5, ready=True)
    pair.assign(54, 4)
    for _ in range(3):
        opening.observe(80, pair.kind, 7, ready=True)
    assert not opening.complete and pair.amount == 1
    opening.observe(81, pair.kind, 8, ready=True)
    assert opening.complete


def test_supply_recovery_and_dropped_worker_jobs():
    opening = Opening(
        [Goal("DRONE", 5, 15), Goal("OVERLORD", 600, 1000), Goal("DRONE", 1200, 1480)]
    )
    drone, overlord, _ = opening.jobs
    assert list(opening.due(10)) == [drone]
    assert list(opening.due(10, supply_blocked=True)) == [overlord, drone]
    overlord.assign(10, 8)
    assert list(opening.due(11, supply_blocked=True)) == [drone]
    drone.assign(15, 9)
    drone.release(44)
    assert not list(opening.due(55))
    assert list(opening.due(56)) == [drone]
    assert opening.blocked(1700) and not opening.complete


def test_surviving_units_need_extra_supply_only_after_planned_overlords():
    opening = Opening(
        [
            Goal("OVERLORD", 20, 420),
            Goal("DRONE", 460, 732),
            Goal("DRONE", 520, 792),
        ]
    )
    overlord, first, _ = opening.jobs
    assert not opening.needs_extra_overlord(0, 14)
    overlord.assign(20, 6)
    assert not opening.needs_extra_overlord(0, 14)
    opening.observe(420, "OVERLORD", 7, ready=True)
    assert opening.needs_extra_overlord(1, 22)
    assert not opening.needs_extra_overlord(2, 22)
    assert not opening.needs_extra_overlord(0, 200)
    assert opening.observe(900, "OVERLORD", 8, ready=True) is None
    assert opening.completed == 1
    first.assign(950, 30)
    assert not opening.needs_extra_overlord(1, 30)


def test_pending_foundations_can_clear_a_supply_block():
    opening = Opening(
        [
            Goal("HATCHERY", 200, 1800, site=(10.5, 15.5)),
            Goal("DRONE", 220, 492),
            Goal("DRONE", 230, 502),
        ]
    )
    hatch = opening.jobs[0]
    assert not opening.needs_extra_overlord(0, 14)
    hatch.assign(60, 42, hatch.goal.site)
    opening.observe(200, "HATCHERY", 12, ready=False, site=hatch.goal.site)
    assert not opening.needs_extra_overlord(0, 14)
    opening.observe(1800, "HATCHERY", 12, ready=True)
    assert opening.needs_extra_overlord(0, 20)
    gas = Opening([Goal("EXTRACTOR", 120, 600, site=(4.5, 7.5)), Goal("DRONE", 140, 412)])
    assert not gas.needs_extra_overlord(0, 14)


def test_sibling_larva_can_take_an_order_without_a_duplicate_retry():
    opening = Opening([Goal("DRONE", 2, 274), Goal("DRONE", 146, 418)])
    first, second = opening.jobs
    first.assign(2, 11)
    assert opening.claim_egg(4, "DRONE", 12) is first
    assert first.started == 4 and first.actor == 12 and first.done is None
    second.assign(146, 11)
    assert opening.claim_egg(148, "DRONE", 12) is None
    assert opening.claim_egg(148, "OVERLORD", 14) is None
    assert opening.claim_egg(148, "DRONE", 11) is second
    opening.observe(274, "DRONE", 40, ready=True)
    opening.observe(418, "DRONE", 41, ready=True)
    assert opening.complete


def test_cancelled_and_completed_morph_on_same_source():
    r = fixture()
    r.tracker_events.extend(
        [
            event("UnitTypeChangeEvent", 2800, unit_id=19, unit_type_name="BanelingCocoon"),
            event("UnitTypeChangeEvent", 2820, unit_id=19, unit_type_name="Zergling"),
            event("UnitTypeChangeEvent", 2870, unit_id=19, unit_type_name="BanelingCocoon"),
            event("UnitTypeChangeEvent", 3190, unit_id=19, unit_type_name="Baneling"),
        ]
    )
    goals = compile_opening(r, 150)["goals"]
    assert [g["start"] for g in goals if g["kind"] == "BANELING"] == [2870]
