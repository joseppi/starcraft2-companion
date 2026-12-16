"""Private QueenBot decisions without Ares, a map, a replay or a game client."""

import json
from fractions import Fraction
from types import SimpleNamespace as Stub

import pytest

from tools.queenbot_combat import (
    AirDefense,
    FirstWave,
    GroundApproach,
    bile_aim,
    bile_target,
    ground_target,
    visible,
    world_xy,
)
from tools.queenbot_opening import Job, Opening, validate
from tools.queenbot_replay import FPS, Goal


def unit(tag, kind, xy=(0, 0), **kwargs):
    attrs = {
        "tag": tag,
        "type_id": Stub(name=kind),
        "position": xy,
        "health": 45,
        "health_percentage": 1,
        "radius": 0.5,
        "is_visible": True,
        "is_ready": True,
        "is_cloaked": False,
        "is_revealed": False,
        "is_snapshot": False,
        "is_hallucination": False,
        "is_memory": False,
        "is_structure": False,
        "is_flying": False,
        "can_attack_ground": False,
        "can_attack_air": False,
        "air_range": 0,
    }
    return Stub(**(attrs | kwargs))


def job(index, kind, end=120):
    return Job(index, Goal(kind, end - 30, end), tag=index, done=end)


def test_stale_detour_is_dropped_when_the_push_moves_from_natural_to_main():
    march = GroundApproach()
    start, way, natural, main = (20, 20), (10, 40), (80, 95), (105, 117)
    assert march.advance(0, start, natural, list) == natural
    assert march.advance(100, start, natural, lambda: [way]) == way
    assert march.advance(400, natural, main, list) == main
    assert march.waypoint is None and march.anchor == natural


def test_stalled_ground_attack_routes_around_a_blocker_and_resumes():
    march = GroundApproach()
    goal = (45, 142)
    calls = []

    def path():
        calls.append(True)
        return [(57, 57), (62, 59), (74, 62), (76, 80)]

    for loop, point in [(0, (61, 52)), (46, (57, 57)), (88, (58, 57))]:
        assert march.advance(loop, point, goal, path) == goal
    assert not calls
    assert march.advance(111, (57, 58), goal, path) == (74, 62)
    assert march.advance(149, (66, 59), goal, path) == (74, 62)
    assert march.advance(197, (73, 62), goal, path) == goal
    assert calls == [True]
    assert march.advance(300, (73, 62), goal, list) == goal
    assert march.advance(400, (45, 132), goal, path) == goal
    assert calls == [True]


def test_late_wave_can_finish_crossing_after_production_handoff():
    wave = FirstWave([job(1, "ROACH")])
    assert wave.launch(8230, [unit(1, "ROACH")])
    assert not wave.expired(9334, 7094)
    assert wave.expired(10470, 7094)
    assert not wave.expired(10470, 9000)


def test_evasion_waypoints_are_json_safe_without_losing_subtile_positions():
    # Stand in for the worker's non-native numeric scalars without importing NumPy.
    point = world_xy((Fraction(129), Fraction(239, 2)))
    assert json.loads(json.dumps({"target": point})) == {"target": [129, 119.5]}


def test_confirmed_units_wait_for_ravager_and_group_up_once():
    ledger = Opening([Goal("DRONE", 5, 50)])
    ledger.jobs[0].assign(5, 7)
    ledger.observe(50, "DRONE", 11, ready=True)
    assert ledger.jobs[0].tag == 11
    jobs = [job(n, "ROACH") for n in (1, 2, 3)] + [job(4, "RAVAGER", 240)]
    jobs[-1].tag = 1
    jobs[-1].done = None
    wave = FirstWave(jobs)
    group = [unit(1, "RAVAGER"), unit(2, "ROACH"), unit(3, "ROACH", (24, 0))]
    assert not wave.launch(239, group)
    jobs[-1].done = 240
    assert wave.launch(240, group + [unit(7, "ROACH")])
    wave.advance(242, group, False)
    assert wave.phase == "rally" and wave.tags == {1, 2, 3}
    group[2].position = (3, 2)
    wave.advance(254, group, False)
    assert wave.phase == "push"
    wave.advance(266, group, True)
    wave.advance(278, group, False)
    assert wave.phase == "return"
    assert not wave.launch(295, [unit(8, "ROACH")])
    wave.advance(305, [], False)
    assert wave.phase == "off"


def test_long_replay_launches_the_first_roaches_before_later_bursts():
    jobs = [job(n, "ROACH") for n in range(1, 6)]
    jobs.extend(job(n, "ROACH", 1600) for n in range(6, 12))
    for late in jobs[5:]:
        late.done = late.tag = None
    wave = FirstWave(jobs, dispatch=135, through=200)
    units = [unit(n, "ROACH") for n in range(1, 6)]
    assert not wave.launch(130, units)
    assert wave.launch(140, units)
    assert wave.tags == {1, 2, 3, 4, 5}


def test_preparation_rallies_only_actual_ground_products_close_to_dispatch():
    jobs = [job(1, "ROACH"), job(2, "ROACH"), job(3, "RAVAGER", 1120)]
    jobs[-1].done = None
    wave = FirstWave(jobs, through=1150, dispatch=1100)
    assert not wave.rally_tags(550)
    assert wave.rally_tags(1000) == {1, 2}
    assert not wave.launch(1100, [unit(1, "ROACH"), unit(2, "ROACH")])
    assert not FirstWave(jobs).rally_tags(1100)
    assert not FirstWave([job(4, "MUTALISK")], dispatch=1100).rally_tags(1100)
    jobs[-1].done = 1120
    assert wave.launch(1130, [unit(1, "ROACH"), unit(3, "RAVAGER")])
    assert not wave.rally_tags(1130)


def test_first_roach_wave_leaves_only_the_needed_morph_parents_at_home():
    jobs = [job(n, "ROACH") for n in range(1, 6)]
    morph = job(6, "RAVAGER", 225)
    morph.tag = 1
    morph.done = None
    # One Ravager is in progress at departure. A later one needs an existing
    # Roach, but a newly hatched Roach can supply the last morph.
    jobs += [morph, job(7, "RAVAGER", 340), job(8, "ROACH", 360), job(9, "RAVAGER", 410)]
    for late in jobs[6:]:
        late.done = late.tag = None
    units = [unit(1, "RAVAGER")] + [unit(n, "ROACH", (n, 0)) for n in range(2, 6)]
    wave = FirstWave(jobs, through=200)
    assert not wave.launch(200, units)
    morph.done = 225
    assert wave.launch(225, units, home=(6, 0))
    assert wave.tags == {1, 2, 3, 4}


def test_first_muta_burst_ignores_a_defensive_pair_and_later_units():
    jobs = [job(i, "MUTALISK", 130 + i) for i in range(1, 8)]
    jobs.extend([job(8, "MUTALISK", 500), job(9, "ROACH"), job(10, "ROACH")])
    jobs[7].done = None
    group = [unit(i, "MUTALISK") for i in range(1, 8)]
    wave = FirstWave(jobs)
    assert wave.launch(140, group + [unit(9, "ROACH")])
    wave.advance(141, group, False)
    assert wave.tags == set(range(1, 8)) and wave.phase == "raid"
    wave.advance(155, group[:3], False)
    assert wave.phase == "return"


@pytest.mark.parametrize("reason", ["timeout", "health"])
def test_split_or_wounded_army_disengages(reason):
    wave = FirstWave([job(1, "ROACH"), job(2, "ROACH")])
    group = [unit(1, "ROACH"), unit(2, "ROACH", (25, 2))]
    wave.launch(145, group)
    if reason == "timeout":
        wave.advance(145 + round(26 * FPS), group, False)
    else:
        group[0].health_percentage = 0.08
        wave.advance(150, group, False)
    assert wave.phase == "return"


def test_bile_prefers_stationary_target_and_avoids_friendly_fire_and_stacking():
    caster = unit(1, "RAVAGER")
    worker = unit(4, "SCV", (6, 2))
    base = unit(5, "COMMANDCENTER", (7, -1), radius=2.5, is_structure=True)
    marine = unit(6, "MARINE", (4, -4), can_attack_ground=True)
    enemies = [worker, base, marine]
    assert ground_target((0, 0), enemies) == marine
    assert ground_target((0, 0), [base, worker]) == worker
    assert bile_target(caster, enemies, [caster], []) == base
    ally = unit(7, "ROACH", (6, -1))
    assert bile_target(caster, enemies, [caster, ally], [marine.position]) == worker
    assert bile_target(caster, [base], [caster, ally], []) is None
    assert bile_target(caster, [base], [caster], [base.position]) is None
    base.position = (10, 0)
    assert bile_aim(caster, base) == (8.75, 0)
    assert bile_target(caster, [base], [unit(8, "ROACH", (7, 0))], []) is None
    base.position = (12, 1)
    assert bile_target(caster, [base], [], []) is None


def test_raid_focus_workers_skip_protected_base_and_leave_empty_line():
    wave = FirstWave([job(1, "MUTALISK")])
    group = [unit(1, "MUTALISK")]
    wave.launch(120, group)
    wave.advance(124, group, False)
    workers = [unit(9, "SCV", (1, 2)), unit(10, "SCV", (3, 2), health=5)]
    assert wave.raid_target(130, group, workers, (0, 0)) == (workers[1], None)
    turret = unit(12, "MISSILETURRET", (9, 0), can_attack_air=True, air_range=7)
    assert wave.raid_target(140, group, [*workers, turret], (0, 0)) == (None, turret)
    assert wave.base == 1
    wave.raid_target(200, group, [], (2, 1))
    wave.raid_target(250, group, [], (2, 1))
    assert wave.phase == "return"


def test_anti_air_over_the_destination_redirects_before_entering_range():
    wave = FirstWave([job(1, "MUTALISK")])
    group = [unit(1, "MUTALISK")]
    wave.launch(145, group)
    wave.advance(146, group, False)
    turret = unit(4, "MISSILETURRET", (36, 3), can_attack_air=True, air_range=7)
    assert wave.raid_target(150, group, [turret], (37, 3)) == (None, None)
    assert wave.base == 1
    wave.raid_target(160, group, [turret], (39, 4))
    assert wave.phase == "return"


@pytest.mark.parametrize(
    "change",
    [
        {"is_snapshot": True},
        {"is_hallucination": True},
        {"is_cloaked": True},
        {"is_ready": False},
        {"is_visible": False},
        {"is_memory": True},
    ],
)
def test_hidden_or_ineligible_contacts_are_not_targetable(change):
    assert not visible(unit(1, "VIKINGFIGHTER", **change))
    assert visible(unit(2, "BANSHEE", is_cloaked=True, is_revealed=True))


def test_intercept_near_expansion_no_pursuit_and_sight_expires():
    defense = AirDefense()
    bases = [(0, 0), (50, 20)]
    scout = unit(2, "OVERLORD", (1, 1), is_flying=True)
    cc = unit(3, "COMMANDCENTERFLYING", (9, 1), is_flying=True, is_structure=True)
    ground = unit(7, "MARINE", can_attack_air=True)
    assert defense.observe(1, [scout, cc, ground], set(), bases) is None
    assert not defense.seen
    viking = unit(4, "VIKINGFIGHTER", (65, 19), is_flying=True, can_attack_air=True)
    assert defense.observe(2, [viking], set(), bases) == viking
    assert defense.anchor == bases[1]
    viking.position = (80, 25)
    assert defense.observe(3, [viking], set(), bases) is None
    assert defense.target is None and defense.anchor == bases[1]
    assert defense.observe(4, [], set(), bases) is None and defense.seen
    defense.observe(5, [], {4}, bases)
    assert not defense.seen
    defense.observe(6, [viking], set(), bases)
    defense.observe(6 + round(36 * FPS), [], set(), bases)
    assert not defense.seen


def test_short_lived_death_between_decisions_clears_the_purchase_trigger():
    defense = AirDefense()
    fighter = unit(9, "VIKINGFIGHTER", (16, 1), is_flying=True, can_attack_air=True)
    assert defense.observe(111, [fighter], set(), [(0, 0)]) == fighter
    defense.forget({fighter.tag})
    assert defense.observe(117, [], set(), [(0, 0)]) is None
    assert not defense.seen and not defense.previous and defense.post is None


def test_prepare_for_approach_without_chasing_a_distant_or_departing_fighter():
    defense = AirDefense()
    bases = [(0, 0), (52, 4)]
    fighter = unit(9, "VIKINGFIGHTER", (104, 4), is_flying=True, can_attack_air=True)
    assert defense.observe(100, [fighter], set(), bases) is None
    assert defense.post is None
    fighter.position = (98, 4)
    assert defense.observe(112, [fighter], set(), bases) is None
    assert defense.post == (68, 4) and defense.anchor == (52, 4)
    fighter.position = (75, 4)
    assert defense.observe(140, [fighter], set(), bases) == fighter
    assert defense.post is None
    fighter.position = (80, 4)
    assert defense.observe(146, [fighter], set(), bases) is None
    assert defense.post is None and defense.anchor == (52, 4)


def test_extra_corruptors_require_an_observation_and_spare_resources():
    cost = Stub(minerals=150, vespene=100)
    opening = Stub(book=Stub(jobs=[]), costs={"MUTALISK": Stub(minerals=100, vespene=100)})
    defense = AirDefense()
    budget = {"minerals": 250, "gas": 100, "supply": 4, "larvae": 2, "price": cost, "spire": True}
    assert not defense.can_train(opening, **budget)
    defense.observe(1, [unit(9, "MEDIVAC", is_flying=True)], set(), [(0, 0)])
    for key, value in {
        "spire": False,
        "minerals": 249,
        "gas": 99,
        "supply": 3,
        "larvae": 1,
    }.items():
        assert not defense.can_train(opening, **(budget | {key: value}))
    assert defense.can_train(opening, **budget)
    planned = Job(2, Goal("MUTALISK", 140, 180))
    opening.book.jobs = [planned]
    assert not defense.can_train(opening, **budget)
    planned.assign(140, 7)
    assert not defense.can_train(opening, **budget)
    planned.started = 142
    assert defense.can_train(opening, **budget)
    opening.book.jobs = [Job(3, Goal("CORRUPTOR", 150, 190))]
    assert not defense.can_train(opening, **budget)
    opening.book.jobs = []
    defense.sent = 2
    assert not defense.can_train(opening, **budget)


def test_planned_corruptors_and_bane_speed_have_real_prerequisites():
    pool = Goal("SPAWNINGPOOL", 20, 60, site=(8.5, 9.5))
    lair = Goal("LAIR", 70, 130)
    nest = Goal("BANELINGNEST", 80, 129, site=(14.5, 14.5))
    speed = Goal("CENTRIFICALHOOKS", 180, 320)
    spire = Goal("SPIRE", 185, 257, site=(14, 19))
    air = Goal("CORRUPTOR", 269, 340)
    validate([pool, lair, nest, speed, spire, air])
    with pytest.raises(ValueError, match="LAIR"):
        validate([pool, nest, speed])
    with pytest.raises(ValueError, match="SPIRE"):
        validate([pool, lair, air])
