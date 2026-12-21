"""Synthetic plan and observation checks for the private natural attack."""

import json
from math import dist
from types import SimpleNamespace as Record

import pytest
import test_zerg_squads
from test_zerg_squads import Tile, lings, orders, unit

from companion.opponents.tracker import FPS
from tools.replay_bots import offline, trial, verify
from tools.replay_bots.ling_bane import committed_build
from tools.replay_bots.natural_bust import MorphDonors, NaturalBust, natural_wave
from tools.replay_bots.player import natural_bust_enabled

squad = test_zerg_squads.squad


def test_unfinished_morph_keeps_its_donor_until_release_even_with_an_old_move_order():
    donors = MorphDonors()
    pool = lings(3)
    held = Record(kind="BANELING", actor=pool[0].tag, issued=100, started=None, done=None)
    jobs = [held, Record(kind="BANELING", actor=pool[1].tag, done=90)]
    assert donors.candidates(pool, jobs, 148) == pool[1:]
    held.started = 149
    assert donors.candidates(pool, jobs, 390) == pool[1:]
    held.actor = held.started = held.issued = None
    assert donors.candidates(pool, jobs, 450) == pool


def test_unavailable_ling_yields_to_fresh_donors_instead_of_blocking_the_wave():
    donors = MorphDonors()
    pool = lings(7)
    assert donors.reject(pool[0].tag, 100) == 122
    assert donors.candidates(pool, [], 124) == pool[1:]
    assert donors.candidates(pool, [], 340) == pool[1:]


def test_widespread_denial_slows_ability_checks_and_exhaustion_waits_before_reuse():
    donors = MorphDonors()
    pool = lings(5)
    now = 100
    for i, ling in enumerate(pool):
        assert donors.candidates(pool, [], now) == pool[i:]
        retry = donors.reject(ling.tag, now)
        assert retry - now == (22 if i < 3 else round(4 * FPS))
        now = retry
    assert donors.candidates(pool, [], now - 1) == []
    assert donors.candidates(pool, [], now) == pool


def job(kind, start, end, count=1):
    return {"kind": kind, "start": round(start * FPS), "end": round(end * FPS), "count": count}


@pytest.fixture
def plan():
    return {
        "race": "Zerg",
        "against": "Terran",
        "style": "Timing",
        "move": {"intent": "speed", "group": 16, "loop": round(221 * FPS)},
        "cutoff": round(270 * FPS),
        "goals": [
            job("HATCHERY", 42, 113),
            job("ZERGLING", 105, 122, 4),
            job("ZERGLINGMOVEMENTSPEED", 115, 194),
            job("DRONE", 165, 177),
            job("BANELINGNEST", 173, 216),
            job("ZERGLING", 195, 212, 28),
            job("BANELING", 220, 234, 7),
            job("BANELING", 229, 243),
            job("ZERGLING", 225, 242, 8),
        ],
    }


def test_wave_counts_completed_lings_less_donors_including_morphs_in_progress(plan):
    assert not committed_build(plan)
    wave = natural_wave(plan)
    assert (wave.start, wave.ready) == (round(220 * FPS), round(234 * FPS))
    assert (wave.size, wave.escort) == (7, 24)
    plan["goals"].append(job("ZERGLING", 197, 214, 4))
    assert natural_wave(plan).escort == 24
    plan["goals"].append(job("HATCHERY", 100, 171))
    assert natural_wave(plan).size == 7


@pytest.mark.parametrize("group", [19, 20])
def test_offline_audit_keeps_recorded_selection_and_default_controller_separate(plan, group):
    plan["move"]["group"] = group
    result = offline.zerg_attack(plan)
    assert result["selection"] == group
    assert result["controller"] == "GroundSquad"
    assert result["natural_bust_eligible"]
    assert result["ling_births"] == 40
    assert result["bane_morphs"] == 8
    assert not offline.zerg_attack(dict(plan, style="Pressure"))["natural_bust_eligible"]


def test_offline_first_wave_reports_jobs_and_future_morph_reservations(plan):
    plan.update(origin=[1, 1], other=[90, 90], opposite_gas=[], style="Pressure")
    plan["move"] = {"intent": "roach", "group": 4, "loop": round(220 * FPS)}
    plan["goals"] = [
        dict(job("SPAWNINGPOOL", 10, 52), site=[10, 10]),
        dict(job("ROACHWARREN", 90, 130), site=[15, 15]),
        *(job("ROACH", 170, 190) for _ in range(4)),
        job("RAVAGER", 200, 212),
        job("RAVAGER", 230, 242),
    ]
    report = offline.zerg_attack(plan)
    assert report["controller"] == "FirstWave"
    assert report["wave_jobs"] == {"ROACH": 4, "RAVAGER": 1}
    assert report["reserved_roaches"] == 1
    assert not report["natural_bust_eligible"]
    assert offline.zerg_attack(dict(plan, style="Proxy"))["controller"] is None


@pytest.mark.parametrize("slot", [1, 2])
def test_trial_marks_only_the_requested_worker_and_cannot_certify_either_side(tmp_path, plan, slot):
    plans = [plan, {"race": "Terran", "against": "Zerg"}]
    if slot == 2:
        plans.reverse()
    session = {"stepped": True}
    for enabled in (False, True):
        root = tmp_path / str(enabled)
        attacker = trial.natural_attacker(plans, 0, None, enabled)
        result = {}
        trial.write_inputs(root, plans, None, result, attacker)
        assert result == ({"natural_bust": slot} if enabled else {})
        for i, opening in enumerate(plans, 1):
            folder = root / str(i)
            assert json.loads((folder / "plan.json").read_bytes()) == opening
            assert natural_bust_enabled(folder, session, opening) == (enabled and i == slot)
            assert not natural_bust_enabled(folder, {"stepped": False}, opening)
            assert not natural_bust_enabled(folder, dict(session, continuation={}), opening)
    for record in ({}, result):
        trial.write(root / "result.json", record)
        for seat in (1, 2):
            with pytest.raises(ValueError, match="natural-bust"):
                verify.install(root, seat, tmp_path, tmp_path)
        if not record:
            (root / str(slot) / trial.NATURAL_BUST_TRIAL).unlink()


def test_trial_fails_closed_for_incomplete_or_incompatible_openings(plan):
    pair = [plan, {"race": "Terran"}]
    for openings, passive, through in (
        (pair, 1, None),
        (pair, 2, None),
        (pair, 0, 360),
        ([plan, {"race": "Protoss"}], 0, None),
        ([dict(plan, cutoff=round(240 * FPS)), pair[1]], 0, None),
    ):
        with pytest.raises(ValueError, match="active TvZ"):
            trial.natural_attacker(openings, passive, through, True)
        assert trial.natural_attacker(openings, passive, through, False) is None


@pytest.mark.parametrize("kind", ["BANELINGNEST", "ZERGLINGMOVEMENTSPEED", "ZERGLING"])
def test_requires_ready_tech_and_enough_hatched_donors(plan, kind):
    for goal in plan["goals"]:
        if goal["kind"] == kind:
            goal["end"] = round((221 if kind == "ZERGLING" else 237) * FPS)
    assert natural_wave(plan) is None


def test_earlier_six_bane_ramp_build_stays_separate(plan):
    plan["move"]["loop"] = round(190 * FPS)
    plan["goals"] = [
        job("HATCHERY", 41, 112),
        job("DRONE", 90, 102, 8),
        job("ZERGLINGMOVEMENTSPEED", 115, 194),
        job("BANELINGNEST", 144, 187),
        job("ZERGLING", 160, 177, 24),
        job("BANELING", 190, 204, 6),
        job("BANELING", 200, 214),
        job("ZERGLING", 198, 215, 8),
    ]
    assert committed_build(plan)
    assert natural_wave(plan) is None


@pytest.mark.parametrize(
    "change",
    [
        {"race": "Terran"},
        {"against": "Protoss"},
        {"style": "Pressure"},
        {"move": None},
        {"move": {"intent": "speed", "group": 20}},
        {"move": {"intent": "speed", "group": 15, "loop": round(220 * FPS)}},
        {"move": {"intent": "roach", "group": 20, "loop": round(220 * FPS)}},
        {"move": {"intent": "speed", "group": 20, "loop": round(227 * FPS)}},
        {"move": {"intent": "speed", "group": 20, "loop": round(213 * FPS)}},
        {"cutoff": round(269 * FPS)},
    ],
)
def test_rejects_other_matchups_moves_and_short_plans(plan, change):
    assert natural_wave(dict(plan, **change)) is None


@pytest.mark.parametrize(
    "kind",
    ["HATCHERY", "ZERGLINGMOVEMENTSPEED", "BANELINGNEST", "DRONE", "BANELING", "ZERGLING"],
)
def test_requires_each_prerequisite_and_both_follow_ups(plan, kind):
    goals = plan["goals"]
    goals.remove(next(g for g in reversed(goals) if g["kind"] == kind))
    assert natural_wave(plan) is None


@pytest.mark.parametrize(
    "extra",
    [job("DRONE", 200, 212), job("HATCHERY", 120, 191, 2), job("LAIR", 170, 227)],
)
def test_rejects_late_economy_and_advanced_tech(plan, extra):
    plan["goals"].append(extra)
    assert natural_wave(plan) is None


def test_needs_drone_production_after_first_lings_and_eight_replacements(plan):
    goals = plan["goals"]
    drone = next(g for g in goals if g["kind"] == "DRONE")
    drone.update(job("DRONE", 90, 102))
    assert natural_wave(plan) is None
    goals.append(job("DRONE", 140, 152))
    assert natural_wave(plan) is not None
    latest = max((g for g in goals if g["kind"] == "ZERGLING"), key=lambda g: g["end"])
    latest["count"] = 6
    assert natural_wave(plan) is None


def test_first_second_includes_staggered_morphs_but_excludes_late_banes(plan):
    goals = plan["goals"]
    first = next(g for g in goals if g["kind"] == "BANELING")
    first["count"] = 5
    goals.append(job("BANELING", 220.5, 234.5, 2))
    wave = natural_wave(plan)
    assert (wave.size, wave.ready) == (7, round(234.5 * FPS))
    goals[-1] = job("BANELING", 222, 236, 2)
    assert natural_wave(plan) is None


def test_unhatched_eggs_cannot_fill_the_escort(plan):
    mass = next(g for g in plan["goals"] if g["count"] == 28)
    mass["count"] = 20
    assert natural_wave(plan).escort == 16
    mass["count"] = 18
    assert natural_wave(plan) is None


@pytest.fixture(params=[1, -1], ids=["east", "west"])
def attack(squad, plan, request):
    def point(x):
        return Tile((x if request.param == 1 else 145 - x, 10))

    squad.motion.home = squad.ai.start_location = point(10)
    squad.motion.target = point(135)
    squad.ai.townhalls[0].position = squad.motion.home
    squad.ai.mediator.get_own_nat = point(26)
    squad.ai.mediator.get_enemy_nat = point(100)
    squad.ai.mediator.get_enemy_ramp = Record(bottom_center=point(124))
    squad.motion.started = None
    squad.motion.intent = "speed"
    squad.motion.goals = plan["goals"]
    return NaturalBust(squad.motion, natural_wave(plan))


def test_forward_morphs_reserve_the_first_burst_and_wait_for_escort(attack, plan):
    wave = natural_wave(plan)
    home = attack.motion.home
    natural = attack.ai.mediator.get_enemy_nat
    donors = lings(7, home.towards(natural, 20))
    escort = lings(24, home, start=10)
    assert not attack.stage(wave.start - round(30 * FPS), escort + donors, [])
    assert attack.parents == {u.tag for u in donors}
    moves = orders(attack, "move")
    assert set(moves) == {u.tag for u in donors + escort}
    for donor in donors:
        donor.position = moves[donor.tag]
        assert dist(donor.position, natural) < dist(donor.position, home)
    assert not attack.stage(wave.start, donors + escort, [])
    assert dist(attack.rally, natural) < dist(attack.rally, home)
    for donor in donors:
        donor.type_id.name = "BANELING"
        donor.position = attack.rally
    for ling in escort[:-8]:
        ling.position = attack.rally
    assert not attack.stage(wave.ready, donors + escort, [])
    assert not attack.stage(wave.ready + 24, donors + escort, [])
    for ling in escort[:-4]:
        ling.position = attack.rally
    assert not attack.stage(wave.ready + 48, donors[:-1] + escort, [])
    assert not attack.stage(wave.ready + 72, donors[:-1] + escort, [])
    together = donors + escort
    assert not attack.stage(wave.ready + 96, together, [])
    assert attack.stage(wave.ready + 120, together, []) == donors + escort[:-4]


def test_blocked_ground_routes_do_not_send_donors_or_escort(attack, plan):
    wave = natural_wave(plan)
    attack.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    troops = lings(32, attack.motion.home)
    assert not attack.stage(wave.start - round(30 * FPS), troops, [])
    assert not attack.stage(wave.start, troops, [])
    attack.motion.send.assert_not_called()


def test_disrupted_attack_does_not_wait_forever_for_morphs_or_stragglers(attack):
    nearby = lings(12, attack.motion.home)
    assert not attack.stage(attack.deadline - 24, nearby, [])
    for ling in nearby:
        ling.position = attack.rally
    troops = nearby + lings(12, attack.motion.home, start=20)
    assert not attack.stage(attack.deadline - 12, troops, [])
    assert attack.stage(attack.deadline + round(21 * FPS), troops, []) == nearby


def test_late_route_keeps_the_escort_until_the_morphs_catch_up(attack):
    escort = lings(20, attack.motion.home)
    banes = [unit(i, attack.motion.home, "BANELING") for i in range(20, 27)]
    troops = escort + banes
    assert not attack.stage(attack.deadline - 12, troops, [])
    for ling in escort:
        ling.position = attack.rally
    assert not attack.stage(attack.deadline, troops, [])
    for bane in banes:
        bane.position = attack.rally
    assert attack.stage(attack.deadline + 24, troops, []) == troops


def depot(tag, point):
    building = unit(tag, point, "SUPPLYDEPOT")
    building.is_structure = True
    building.can_attack_ground = False
    return building


@pytest.fixture
def assault(attack, plan):
    approach = attack.ai.mediator.get_enemy_nat.towards(attack.motion.home, 11)
    attack.rally = approach.towards(attack.motion.home, 8)
    front = approach.towards(attack.motion.home, 3)
    escort = lings(24, attack.rally)
    banes = [unit(i, front, "BANELING") for i in range(24, 31)]
    attack.motion.started = natural_wave(plan).ready + 24
    attack.launch(attack.motion.started, escort + banes, "opening")
    return attack, escort, banes, depot(-2, approach)


def advance(attack, offset, troops, visible):
    attack.motion.send.reset_mock()
    attack.advance(attack.started + offset, troops, visible, attack.objective(visible))


def test_unseen_wall_leads_with_banes_then_breaches_only_the_visible_natural(assault):
    attack, escort, banes, wall = assault
    natural = attack.ai.mediator.get_enemy_nat
    troops = escort + banes
    assert attack.objective([]) == natural
    advance(attack, 0, troops, [])
    assert orders(attack, "attack") == {u.tag: natural for u in banes}
    assert set(orders(attack, "move")) == {u.tag for u in escort}
    decoy = depot(-3, wall.position.towards(attack.motion.target, 7))
    decoy.type_id.name = "SUPPLYDEPOTLOWERED"
    advance(attack, 12, troops, [decoy, wall])
    assert orders(attack, "attack") == {u.tag: wall for u in banes}
    assert set(orders(attack, "move")) == {u.tag for u in escort}
    advance(attack, 24, troops, [])
    assert not orders(attack, "attack")
    assert attack.wall.tag == wall.tag
    assert orders(attack, "move") == {u.tag: attack.rally for u in troops}
    assert dist(attack.rally, natural) < dist(attack.rally, attack.motion.home)


def test_visible_wall_at_bane_front_is_not_cleared_by_distance_to_escort(assault):
    attack, escort, banes, wall = assault
    troops = escort + banes
    for ling in escort:
        ling.position = wall.position.towards(attack.motion.home, 21)
    attack.ai.is_visible = lambda point: point == wall.position
    for offset in (0, 12):
        advance(attack, offset, troops, [wall])
        assert orders(attack, "attack") == {u.tag: wall for u in banes}
        assert attack.wall.tag == wall.tag
        assert dist(attack.hold, wall.position) == pytest.approx(10)
    attack.ai.is_visible = lambda point: False
    advance(attack, 24, troops, [])
    assert attack.wall.tag == wall.tag
    assert not orders(attack, "attack")


@pytest.mark.parametrize("reason", ["unsafe", "blocked", "defended"])
def test_escort_never_closes_up_into_an_unsafe_or_blocked_hold(assault, reason):
    attack, escort, banes, wall = assault
    old = wall.position.towards(attack.motion.home, 21)
    for ling in escort:
        ling.position = old
    visible = [wall]
    if reason == "blocked":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    elif reason == "unsafe":
        attack.ai.in_pathing_grid = lambda p: False
    else:
        visible.append(unit(-3, wall.position.towards(old, 10), "MARINE"))
    advance(attack, 0, escort + banes, visible)
    assert attack.hold == old
    assert orders(attack, "attack") == {u.tag: wall for u in banes}


def test_after_clearing_both_bases_look_for_unseen_ground_near_the_natural(assault):
    attack, escort, banes, _ = assault
    attack.entered = attack.main_cleared = True
    attack.via = attack.leading_since = None
    troops = escort + banes
    for u in troops:
        u.position = attack.natural
    attack.ai.is_visible = lambda p: dist(p, attack.natural) < 9
    advance(attack, 12, troops, [])
    target = attack.objective([])
    assert dist(target, attack.natural) > 9
    assert attack.tags == {u.tag for u in troops}
    assert orders(attack, "attack") == {u.tag: target for u in troops}
    for u in troops:
        u.position = target
    advance(attack, 24, troops, [])
    assert attack.objective([]) not in (attack.natural, target)
    scv = unit(-5, attack.motion.target, "SCV")
    assert attack.objective([scv]) == attack.motion.target


@pytest.mark.parametrize("reason", ["visible", "unsafe", "cut", "lost", "weak"])
def test_a_search_cannot_override_a_retreat_or_chase_a_blocked_location(assault, reason):
    attack, escort, banes, _ = assault
    attack.entered = attack.main_cleared = True
    attack.via = attack.leading_since = None
    troops = escort + banes
    for u in troops:
        u.position = attack.natural
    if reason == "visible":
        attack.ai.is_visible = lambda p: True
    elif reason == "unsafe":
        attack.ai.in_pathing_grid = lambda p: False
    elif reason == "cut":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kwargs: []
    attack.withdraw(
        attack.started + 12,
        troops,
        attack.natural,
        [],
        reason == "weak",
        "losses" if reason == "lost" else "cleared",
    )
    assert not attack.tags


def test_a_visible_lowered_depot_is_only_a_cleanup_target(assault):
    attack, escort, banes, _ = assault
    attack.entered = attack.main_cleared = True
    attack.via = attack.leading_since = None
    troops = escort + banes
    for u in troops:
        u.position = attack.natural
    lower = depot(-6, attack.natural.towards(attack.motion.home, 11))
    lower.type_id.name = "SUPPLYDEPOTLOWERED"
    advance(attack, 12, troops, [])
    search = attack.objective([])
    lower.is_memory = True
    assert attack.objective([lower]) == search
    lower.is_memory = False
    assert attack.objective([lower]) == lower.position
    advance(attack, 24, troops, [lower])
    assert orders(attack, "attack") == {u.tag: lower for u in troops}
    port = unit(-7, attack.natural, "STARPORT")
    port.is_structure = True
    assert attack.objective([lower, port]) == port.position
    lower.is_visible = False
    assert attack.objective([lower]) != lower.position


def test_escort_uses_a_screened_step_when_the_ten_tile_hold_is_exposed(assault):
    attack, escort, banes, wall = assault
    old = wall.position.towards(attack.motion.home, 23)
    for ling in escort:
        ling.position = old
    marine = unit(-3, wall.position.towards(old, 3), "MARINE")
    advance(attack, 0, escort + banes, [wall, marine])
    assert dist(attack.hold, wall.position) == pytest.approx(13)
    assert orders(attack, "attack") == {u.tag: wall for u in banes}
    assert orders(attack, "move") == {u.tag: attack.hold for u in escort}


def test_escort_finishes_a_visible_damaged_depot_before_entering(assault):
    attack, escort, banes, wall = assault
    advance(attack, 0, escort + banes, [wall])
    wall.health_percentage = 0.2
    advance(attack, 96, escort, [wall])
    assert orders(attack, "attack") == {u.tag: wall for u in escort}
    assert attack.tags == {u.tag for u in escort}
    attack.observe_deaths({wall.tag})
    advance(attack, 108, escort, [])
    assert wall not in orders(attack, "attack").values()
    assert attack.tags


@pytest.mark.parametrize(
    "reason", ["healthy", "fog", "untargetable", "different", "far", "tank", "late"]
)
def test_finish_does_not_spend_the_escort_on_an_intact_or_unsafe_wall(assault, reason):
    attack, escort, banes, wall = assault
    advance(attack, 0, escort + banes, [wall])
    wall.health_percentage = 1.0 if reason == "healthy" else 0.2
    visible = [wall]
    if reason == "fog":
        visible = []
    elif reason == "untargetable":
        wall.can_be_attacked = False
    elif reason == "different":
        wall.tag -= 10
    elif reason == "far":
        for u in escort:
            u.position = wall.position.towards(attack.motion.home, 22)
    elif reason == "tank":
        visible.append(unit(-3, wall.position, "SIEGETANKSIEGED"))
    advance(attack, 216 if reason == "late" else 96, escort, visible)
    assert not orders(attack, "attack")
    assert not attack.tags


@pytest.mark.parametrize("hazard", ["flank", "detour", "cut", "split", "stragglers", "returned"])
def test_damage_does_not_override_escort_safety(assault, hazard):
    attack, escort, banes, wall = assault
    rear = wall.position.towards(attack.motion.home, 13)
    for ling in escort:
        ling.position = rear
    advance(attack, 0, escort + banes, [wall])
    wall.health_percentage = 0.2
    visible = [wall]
    if hazard == "returned":
        advance(attack, 84, escort, visible)
        assert orders(attack, "attack") == {u.tag: wall for u in escort}
    if hazard in {"flank", "returned"}:
        bunker = unit(-3, wall.position.towards(rear, 11), "BUNKER")
        bunker.is_structure = True
        bunker.can_attack_ground = False
        bunker.ground_range = 6
        visible.append(bunker)
    elif hazard == "detour":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kwargs: [rear]
    elif hazard == "cut":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kwargs: []
    else:
        for ling in escort[8:]:
            ling.position = wall.position.towards(rear, 28 if hazard == "stragglers" else 4)
    advance(attack, 96, escort, visible)
    assert not orders(attack, "attack")
    assert not attack.tags


def test_reinforcements_wait_for_the_lead_then_join_the_same_attack(assault):
    attack, escort, banes, _ = assault
    natural = attack.ai.mediator.get_enemy_nat
    troops = escort + banes
    advance(attack, 0, troops, [])
    fresh = lings(8, attack.motion.home, start=50)
    attack.motion.send.reset_mock()
    assert not attack.stage(attack.started + 12, fresh, [])
    assert orders(attack, "move") == {u.tag: attack.rally for u in fresh}
    for ling in fresh:
        ling.position = attack.rally
    assert not attack.stage(attack.started + 24, fresh, [])
    assert not orders(attack, "attack")
    assert attack.tags == {u.tag for u in troops}
    for u in troops:
        u.position = natural
    advance(attack, 72, troops, [])
    assert not attack.stage(attack.started + 72, fresh, [])
    assert orders(attack, "move") == {u.tag: attack.rally for u in fresh}
    for ling in fresh:
        ling.position = attack.rally
    for u in troops:
        u.position = attack.ai.mediator.get_enemy_ramp.bottom_center
    advance(attack, 240, troops, [])
    assert not attack.stage(attack.started + 240, fresh, [])
    assert attack.tags == {u.tag for u in troops + fresh}
    assert orders(attack, "attack") == {u.tag: attack.motion.target for u in troops + fresh}


@pytest.mark.parametrize("gap", ["lowered", "destroyed", "observed_absence"])
def test_confirmed_gap_releases_escort_then_continues_to_main_and_workers(assault, gap):
    attack, escort, banes, wall = assault
    natural, main = attack.ai.mediator.get_enemy_nat, attack.motion.target
    advance(attack, 0, escort + banes, [wall])
    assert attack.wall.tag == wall.tag
    visible = []
    if gap == "lowered":
        wall.type_id.name = "SUPPLYDEPOTLOWERED"
        visible.append(wall)
    elif gap == "destroyed":
        attack.observe_deaths({wall.tag})
    else:
        attack.ai.is_visible = lambda point: point == wall.position
    advance(attack, 12, escort, visible)
    assert attack.wall is None
    assert orders(attack, "attack") == {u.tag: natural for u in escort}
    for ling in escort:
        ling.position = natural
    advance(attack, 48, escort, [])
    assert orders(attack, "attack") == {u.tag: main for u in escort}
    assert attack.objective([]) == main
    worker = unit(-4, main, "SCV")
    survivors = escort[:8]
    for ling in survivors:
        ling.position = main
    advance(attack, 180, survivors, [worker])
    assert orders(attack, "attack") == {u.tag: worker for u in survivors}
    assert not orders(attack, "move")


@pytest.fixture
def approaching_main(assault):
    attack, escort, banes, wall = assault
    main = attack.motion.target
    inside = escort + banes
    attack.motion.last = {}

    def remember(u, action, target):
        attack.motion.last[u.tag] = (action, getattr(target, "tag", target))
        return True

    attack.motion.send.side_effect = remember
    for u in inside:
        u.position = attack.natural
    advance(attack, 48, inside, [])
    for u in inside:
        u.position = attack.natural.towards(main, 10)
    advance(attack, 60, inside, [])
    assert attack.objective([]) == main
    outside = wall.position.towards(attack.motion.home, 2)
    tail = lings(5, outside, start=50) + [unit(55, outside, "BANELING")]
    attack.reinforce(attack.started + 72, tail, [])
    assert attack.tags == {u.tag for u in inside + tail}
    return attack, inside, tail, wall


@pytest.fixture
def reclosed(approaching_main):
    attack, inside, tail, wall = approaching_main
    building = unit(-4, attack.motion.target, "COMMANDCENTER")
    building.is_structure = True
    building.can_attack_ground = False
    for u in inside:
        u.position = attack.motion.target
    return attack, inside, tail, wall, building


def observe_tail(attack, offset, troops, visible):
    advance(attack, offset, troops, visible)
    sent = [call.args[0].tag for call in attack.motion.send.call_args_list]
    assert len(sent) == len(set(sent))
    return orders(attack, "attack"), orders(attack, "move")


def test_reclosed_natural_keeps_the_lead_advancing_before_main_contact(approaching_main):
    attack, inside, tail, wall = approaching_main
    for offset in (84, 96):
        for u in inside:
            u.position = u.position.towards(attack.motion.target, 2)
        targets, _ = observe_tail(attack, offset, inside + tail, [wall])
        assert all(targets[u.tag] == attack.motion.target for u in inside)
    assert targets[tail[-1].tag] == wall


def test_reclosed_natural_only_redirects_stalled_fighters_outside(reclosed):
    attack, inside, tail, wall, building = reclosed
    # One fighter has just crossed. Another is fighting within the Marine's range.
    crossed, engaged = inside[-2:]
    crossed.position = wall.position.towards(attack.natural, 2)
    marine = unit(-5, attack.motion.target, "MARINE")
    engaged.position = marine.position.towards(attack.natural, 3)
    first, _ = observe_tail(attack, 84, inside + tail, [building, wall])
    assert wall not in first.values()
    attack.motion.last[engaged.tag] = ("attack", marine.tag)
    targets, moves = observe_tail(attack, 96, inside + tail, [marine, wall])
    assert {tag for tag, target in targets.items() if target == wall} == {tail[-1].tag}
    assert targets[inside[0].tag] == marine
    assert targets[engaged.tag] == marine
    assert targets[crossed.tag] in (marine, attack.motion.target)
    assert set(moves) == {u.tag for u in tail[:-1]}
    for point in moves.values():
        assert dist(point, attack.motion.home) < dist(wall.position, attack.motion.home)


@pytest.fixture
def stalled_tail(reclosed):
    attack, inside, tail, wall, building = reclosed
    for offset in (84, 96):
        targets, _ = observe_tail(attack, offset, inside + tail, [building, wall])
    assert targets[tail[-1].tag] == wall
    return reclosed


@pytest.mark.parametrize("gap", ["lowered", "destroyed", "observed_absence"])
def test_reclosed_natural_holds_in_fog_until_a_confirmed_gap(stalled_tail, gap):
    attack, inside, tail, wall, building = stalled_tail
    troops = inside + tail
    for offset in (108, 120):
        targets, moves = observe_tail(attack, offset, troops, [building])
        assert targets[inside[0].tag] == building
        assert not {u.tag for u in tail} & targets.keys()
        assert all(attack.motion.last[u.tag][0] == "move" for u in tail)
        if offset == 120:
            assert not moves
    visible = [building]
    if gap == "lowered":
        wall.type_id.name = "SUPPLYDEPOTLOWERED"
        visible.append(wall)
    elif gap == "destroyed":
        attack.observe_deaths({wall.tag})
    else:
        attack.ai.is_visible = lambda point: point == wall.position
    targets, moves = observe_tail(attack, 132, troops, visible)
    assert not moves
    assert all(targets[u.tag] in (building, attack.motion.target) for u in tail)


@pytest.mark.parametrize(
    "invalid", ["is_memory", "is_snapshot", "is_blip", "is_visible", "can_be_attacked"]
)
def test_reclosed_natural_ignores_unconfirmed_depot(reclosed, invalid):
    attack, inside, tail, wall, building = reclosed
    setattr(wall, invalid, invalid not in {"is_visible", "can_be_attacked"})
    for offset in (84, 96, 108):
        targets, moves = observe_tail(attack, offset, inside + tail, [building, wall])
        assert not moves
        assert all(targets[u.tag] in (building, attack.motion.target) for u in tail)


@pytest.mark.parametrize("reason", ["still_moving", "different_depot"])
def test_reclosed_natural_requires_a_stall_at_the_entrance(reclosed, reason):
    attack, inside, tail, wall, building = reclosed
    if reason == "different_depot":
        wall.position = wall.position.towards(attack.motion.home, 9)
    for offset, distance in ((84, 3), (96, 2), (108, 1)):
        for u in tail:
            gap = distance if reason == "still_moving" else 2
            u.position = wall.position.towards(attack.motion.home, gap)
        targets, moves = observe_tail(attack, offset, inside + tail, [building, wall])
        assert not moves
        assert all(targets[u.tag] in (building, attack.motion.target) for u in tail)


@pytest.mark.parametrize("reason", ["no_bane", "bane_lost", "blocked_route"])
def test_reclosed_natural_does_not_feed_stranded_escort(reclosed, reason):
    attack, inside, tail, wall, building = reclosed
    if reason == "blocked_route":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kw: []
    if reason == "no_bane":
        tail.pop()
    for offset in (84, 96):
        targets, _ = observe_tail(attack, offset, inside + tail, [building, wall])
    if reason == "bane_lost":
        assert targets[tail[-1].tag] == wall
        tail.pop()
    targets, _ = observe_tail(attack, 108, inside + tail, [building, wall])
    assert targets[inside[0].tag] == building
    assert not {u.tag for u in tail} & targets.keys()
    for u in tail:
        action, point = attack.motion.last[u.tag]
        assert action == "move"
        assert dist(point, attack.motion.home) < dist(wall.position, attack.motion.home)
        if reason == "blocked_route":
            assert point == u.position
        u.position = point
        u.is_idle = True
    _, moves = observe_tail(attack, 120, inside + tail, [building, wall])
    assert not moves
    if reason == "blocked_route":
        attack.ai.mediator.find_raw_path.side_effect = lambda **kw: [kw["target"]]
        targets, _ = observe_tail(attack, 156, inside + tail, [building, wall])
        assert targets[tail[-1].tag] == wall


def test_reclosed_natural_waits_for_an_escort_before_sending_a_lone_bane(reclosed):
    attack, inside, tail, wall, building = reclosed
    outside = tail[-1].position
    for ling in tail[:-1]:
        ling.position = attack.motion.home
    for offset in (84, 96):
        targets, _ = observe_tail(attack, offset, inside + tail, [building, wall])
    assert tail[-1].tag not in targets
    for ling in tail[:-1]:
        ling.position = outside
    for offset in (108, 120):
        observe_tail(attack, offset, inside + tail, [building, wall])
    assert attack.motion.last[tail[-1].tag] == ("attack", wall.tag)


def test_reclosed_natural_holds_at_a_snapshot_and_retargets_a_visible_replacement(stalled_tail):
    attack, inside, tail, wall, building = stalled_tail
    replacement = depot(-6, wall.position)
    attack.ai.is_visible = lambda point: point == wall.position
    wall.is_snapshot = True
    targets, _ = observe_tail(attack, 108, inside + tail, [building, wall])
    assert not {u.tag for u in tail} & targets.keys()
    for offset in (120, 132):
        targets, _ = observe_tail(attack, offset, inside + tail, [building, replacement])
        assert all(targets.get(u.tag) in (None, replacement) for u in tail)
    assert attack.motion.last[tail[-1].tag] == ("attack", replacement.tag)


def test_reclosed_natural_stops_retrying_and_releases_lost_reinforcements(stalled_tail):
    attack, inside, tail, wall, building = stalled_tail
    for offset in (204, 216):
        targets, moves = observe_tail(attack, offset, inside + tail, [building, wall])
        assert not {u.tag for u in tail} & targets.keys()
        if offset == 216:
            assert not moves
    targets, moves = observe_tail(attack, 228, inside, [building, wall])
    assert not moves
    assert targets == {u.tag: building for u in inside}
    assert attack.tags == set(targets)


@pytest.mark.parametrize("gap", ["destroyed", "observed_absence"])
def test_reclosed_natural_does_not_send_a_lone_survivor_back_and_forth(stalled_tail, gap):
    attack, inside, tail, wall, building = stalled_tail
    survivor = tail[-1]
    troops = inside + [survivor]
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    targets, _ = observe_tail(attack, 108, troops, [building, wall])
    assert targets[survivor.tag] in (building, attack.motion.target)
    wall.type_id.name = "SUPPLYDEPOT"
    for offset in (120, 132, 144, 156):
        targets, moves = observe_tail(attack, offset, troops, [building, wall])
        if offset >= 132:
            assert survivor.tag not in targets
        if offset > 132:
            assert survivor.tag not in moves
    assert attack.motion.last[survivor.tag][0] == "move"
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    targets, _ = observe_tail(attack, 168, troops, [building, wall])
    assert survivor.tag not in targets
    wall.type_id.name = "SUPPLYDEPOT"
    targets, _ = observe_tail(attack, 180, troops, [building, wall])
    assert survivor.tag not in targets
    if gap == "destroyed":
        attack.observe_deaths({wall.tag})
    else:
        attack.ai.is_visible = lambda point: point == wall.position
    targets, _ = observe_tail(attack, 192, troops, [building])
    assert targets[survivor.tag] in (building, attack.motion.target)


def test_reclosed_natural_does_not_repeat_focus_for_an_idle_wounded_bane(stalled_tail):
    attack, inside, tail, wall, building = stalled_tail
    bane = tail[-1]
    bane.is_idle = True
    bane.health_percentage = 0.2
    for offset in (108, 120):
        targets, _ = observe_tail(attack, offset, inside + tail, [building, wall])
        assert bane.tag not in targets


def test_reclosed_natural_gives_regrouped_banes_a_head_start_when_it_opens(stalled_tail):
    attack, inside, tail, wall, building = stalled_tail
    troops = inside + tail
    observe_tail(attack, 204, troops, [building, wall])
    for u in tail:
        action, u.position = attack.motion.last[u.tag]
        assert action == "move"
        u.is_idle = True
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    targets, _ = observe_tail(attack, 216, troops, [building, wall])
    assert targets[tail[-1].tag] == building
    assert not {u.tag for u in tail[:-1]} & targets.keys()
    targets, _ = observe_tail(attack, 228, troops, [building, wall])
    assert all(targets[u.tag] == building for u in troops)


@pytest.mark.parametrize("reason", ["disabled", "unsafe", "cut_off"])
def test_reclosed_natural_requires_a_capable_escort_and_a_clear_approach(reclosed, reason):
    attack, inside, tail, wall, building = reclosed
    if reason == "disabled":
        for u in tail[:3]:
            u.buffs = [Record(name="STASIS")]
    elif reason == "unsafe":
        attack.ai.mediator.is_position_safe = lambda **kw: False
    else:
        # The rally is reachable, but the exterior face of the Depot is not.
        def path(**kw):
            return [kw["target"]] if dist(kw["target"], wall.position) > 3 else []

        attack.ai.mediator.find_raw_path.side_effect = path
    for offset in (84, 96, 108):
        observe_tail(attack, offset, inside + tail, [building, wall])
    assert all(attack.motion.last[u.tag][0] == "move" for u in tail)
    assert all(attack.motion.last[u.tag] == ("attack", building.tag) for u in inside)


@pytest.mark.parametrize("step", [2, 4])
def test_reclosed_natural_ignores_a_pack_passing_an_offset_depot(reclosed, step):
    attack, inside, tail, wall, building = reclosed
    # Each step-2 Bane displacement is just 0.3125 tiles. Compare against
    # the start of the observation window, not the preceding sample.
    entrance = wall.position
    wall.position = Tile((entrance[0], entrance[1] + 1.75))
    for elapsed in range(0, 25, step):
        for u in tail:
            speed = 3.5 if u.type_id.name == "BANELING" else 6.58
            u.position = entrance.towards(attack.motion.home, 2.4 - speed * elapsed / FPS)
        targets, moves = observe_tail(attack, 84 + elapsed, inside + tail, [building, wall])
        assert not moves
        assert all(targets[u.tag] == building for u in tail)


@pytest.mark.parametrize("step", [2, 4])
def test_reclosed_natural_times_a_real_stall_with_an_unrelated_threat(reclosed, step):
    attack, inside, tail, wall, building = reclosed
    marine = unit(-5, wall.position.towards(attack.motion.home, 25), "MARINE")
    for elapsed in range(0, 13, step):
        targets, moves = observe_tail(attack, 84 + elapsed, inside + tail, [building, wall, marine])
        if elapsed < 12:
            assert not moves
            assert wall not in targets.values()
    assert targets[tail[-1].tag] == wall
    assert set(moves) == {u.tag for u in tail[:-1]}
    assert all(targets[u.tag] == building for u in inside)


@pytest.mark.parametrize("step", [2, 4, 8])
def test_reclosed_natural_remote_marine_order_is_not_engagement(reclosed, step):
    attack, inside, tail, wall, _ = reclosed
    marine = unit(-5, attack.motion.target, "MARINE")
    for u in tail:
        u.is_idle = True
    remote = {u.tag: [] for u in tail}
    focus = []
    for offset in range(84, 165, step):
        targets, _ = observe_tail(attack, offset, inside + tail, [wall, marine])
        assert all(targets[u.tag] == marine for u in inside)
        for u in tail:
            if targets.get(u.tag) == marine:
                remote[u.tag].append(offset)
        if targets.get(tail[-1].tag) == wall:
            focus.append(offset)
    assert all(requests in ([], [84]) for requests in remote.values())
    assert focus and 96 <= focus[0] <= 100
    assert all(attack.motion.last[u.tag][0] == "move" for u in tail[:-1])


@pytest.mark.parametrize("step", [2, 4, 8])
@pytest.mark.parametrize("lateral", [0, -2, 2])
def test_reclosed_natural_exposed_tail_defends_or_moves_out_of_fire(stalled_tail, step, lateral):
    attack, inside, tail, wall, building = stalled_tail
    # An offset Marine on the outside covers both straight retreat options.
    x, y = wall.position.towards(attack.motion.home if lateral else attack.natural, 1.5)
    marine = unit(-5, (x, y + lateral), "MARINE")
    routes = attack.ai.mediator.find_raw_path
    routes.reset_mock()
    for elapsed in range(step, 65, step):
        visible = [building, marine]
        if not lateral or elapsed == step or elapsed > 32:
            visible.append(wall)
        targets, moves = observe_tail(attack, 96 + elapsed, inside + tail, visible)
        assert all(targets[u.tag] == building for u in inside)
        for u in tail:
            action, target = attack.motion.last[u.tag]
            if not lateral and action == "attack":
                assert target == marine.tag
                continue
            assert action == "move" and dist(target, marine.position) > 9
            assert dist(target, attack.motion.home) < dist(wall.position, attack.motion.home)
            assert dist(target, wall.position) <= 10
            if lateral and elapsed == step:
                assert any(call.kwargs["target"] == target for call in routes.call_args_list)
                u.position = target
                u.is_idle = True
            elif lateral:
                assert u.tag not in moves and u.tag not in targets


@pytest.mark.parametrize("step", [2, 4, 8])
@pytest.mark.parametrize("flicker", [False, True])
def test_reclosed_natural_brief_fog_allows_a_bounded_retry(stalled_tail, step, flicker):
    attack, inside, tail, wall, building = stalled_tail
    troops = inside + tail
    bane = tail[-1]
    bane.is_idle = True
    focus = []
    for elapsed in range(step, 225, step):
        hidden = elapsed == step or (flicker and elapsed in (56, 72))
        visible = [building] if hidden else [building, wall]
        targets, _ = observe_tail(attack, 96 + elapsed, troops, visible)
        if hidden:
            assert not {u.tag for u in tail} & targets.keys()
        elif bane.tag in targets:
            assert targets[bane.tag] == wall
            focus.append(elapsed)
    # A hold order must not reset the original focus cooldown or its deadline.
    assert len(focus) == 1 and 2 * FPS <= focus[0] < 4 * FPS
    assert attack.motion.last[bane.tag][0] == "move"


@pytest.fixture
def natural_crossing(attack, plan):
    wall = depot(-2, attack.natural.towards(attack.motion.home, 11))
    front = wall.position.towards(attack.motion.home, 1.5)
    lead = lings(21, front) + [unit(tag, front, "BANELING") for tag in range(21, 28)]
    tail = lings(4, wall.position.towards(attack.motion.home, 3), start=28)
    attack.rally = wall.position.towards(attack.motion.home, 8)
    attack.motion.last = {}
    start = attack.motion.started = natural_wave(plan).ready
    attack.launch(start, lead, "opening")
    attack.reinforce(start, tail, [])
    advance(attack, 96, lead, [])
    attack.reinforce(start + 96, tail, [])
    assert attack.tags == {u.tag for u in lead + tail}
    return attack, lead, tail, wall


@pytest.mark.parametrize("sample_footprint", [False, True])
def test_natural_crossing_keeps_the_lead_inside_before_reaching_the_base(
    natural_crossing, sample_footprint
):
    attack, lead, tail, wall = natural_crossing
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    advance(attack, 108, lead + tail, [wall])
    if sample_footprint:
        for u in lead:
            u.position = wall.position
        advance(attack, 120, lead + tail, [wall])
    natural, home = attack.natural, attack.motion.home
    assert attack.objective([]) == natural
    wall.type_id.name = "SUPPLYDEPOT"
    for offset, position, objective in (
        (132, wall.position.towards(natural, 1.5), natural),
        (144, wall.position.towards(natural, 3), natural),
        (204, natural, attack.motion.target),
    ):
        for u in lead:
            u.position = position
        targets, moves = observe_tail(attack, offset, lead + tail, [wall])
        assert targets == {u.tag: objective for u in lead}
        assert attack.objective([]) == objective
        if offset == 132:
            for u in tail:
                u.position = moves[u.tag]
                u.is_idle = True
                assert dist(u.position, home) < dist(wall.position, home)
        else:
            assert not moves


@pytest.mark.parametrize(
    "case",
    [
        "lone",
        "half",
        "outside",
        "overlap",
        "sideways",
        "ambiguous",
        "raised",
        "stale",
        "replacement",
        "unseen",
        "inside",
        "interrupted",
        "substitutes",
    ],
)
def test_natural_crossing_requires_a_majority_and_a_witnessed_opening(natural_crossing, case):
    attack, lead, tail, wall = natural_crossing
    if case != "raised":
        wall.type_id.name = "SUPPLYDEPOTLOWERED"
    visible = [] if case == "unseen" else [wall]
    if case == "ambiguous":
        visible.append(depot(-3, Tile((wall.position[0], wall.position[1] + 3))))
    if case == "inside":
        for u in lead:
            u.position = wall.position.towards(attack.natural, 1.5)
    advance(attack, 108, lead + tail, visible)
    if case == "interrupted":
        advance(attack, 120, lead + tail, [])
    if case == "substitutes":
        lead = [unit(u.tag + 100, u.position, u.type_id.name) for u in lead]
        attack.reinforce(attack.started + 120, lead, visible)
    crossed = {"lone": 1, "half": 16}.get(case, len(lead))
    gap = {"outside": -1.5, "overlap": 0.75}.get(case, 1.5)
    point = wall.position.towards(attack.natural, gap)
    if case == "sideways":
        point = Tile((point[0], point[1] + 2.5))
    for u in lead[:crossed]:
        u.position = point
    gate = depot(-6 if case == "replacement" else wall.tag, wall.position)
    targets, _ = observe_tail(attack, 300 if case == "stale" else 132, lead + tail, [gate])
    assert all(targets.get(u.tag) == gate for u in lead if u.type_id.name == "BANELING")


@pytest.fixture
def exposed_tail(stalled_tail):
    attack, _, tail, wall, _ = stalled_tail
    for i, u in enumerate(tail):
        x, y = wall.position.towards(attack.motion.home, 2.5 + i // 3)
        u.position = Tile((x, y + i % 3 - 1))
    return stalled_tail


@pytest.mark.parametrize("step", [12, 16])
@pytest.mark.parametrize("side", [-1, 1])
def test_exposed_tail_escapes_a_marine_covering_both_flanks(exposed_tail, step, side):
    attack, inside, tail, wall, building = exposed_tail
    home = attack.motion.home
    x, y = wall.position.towards(home, 1.5)
    marine = unit(-5, (x, y + side), "MARINE")
    routes = attack.ai.mediator.find_raw_path
    routes.reset_mock()
    targets, moves = observe_tail(attack, 96 + step, inside + tail, [building, wall, marine])
    assert all(targets[u.tag] == building for u in inside)
    for u in tail:
        if targets.get(u.tag) == marine:
            continue
        point = moves[u.tag]
        assert dist(point, marine.position) > 9 and dist(point, wall.position) <= 10
        assert dist(point, home) < dist(wall.position, home)
        assert any(call.kwargs["target"] == point for call in routes.call_args_list)


@pytest.mark.parametrize("step", [12, 16])
@pytest.mark.parametrize("lateral", [0, 2])
@pytest.mark.parametrize("event", ["lowered", "scouted"])
def test_exposed_tail_waits_for_evidence_before_returning(exposed_tail, step, lateral, event):
    attack, inside, tail, wall, building = exposed_tail
    troops = inside + tail
    x, y = wall.position.towards(attack.motion.home if lateral else attack.natural, 1.5)
    marine = unit(-5, (x, y + lateral), "MARINE")
    eyes = []
    attack.ai.is_visible = lambda p: any(dist(p, u.position) <= 8 for u in troops + eyes)
    now = 96 + step
    _, moves = observe_tail(attack, now, troops, [building, wall, marine])
    for u in tail:
        u.position = moves[u.tag]
        u.is_idle = True
        assert dist(u.position, marine.position) > 9

    # A scout can see the gate without seeing the defender's last position.
    for tick in range(1, 13):
        if tick == 6:
            eyes.append(unit(100, wall.position.towards(marine.position, -7.5)))
        assert not attack.ai.is_visible(marine.position)
        visible = [e for e in (building, wall) if attack.ai.is_visible(e.position)]
        targets, moves = observe_tail(attack, now + tick * step, troops, visible)
        assert targets == {u.tag: building for u in inside}
        assert not moves

    assert attack.ai.is_visible(wall.position)
    if event == "lowered":
        wall.type_id.name = "SUPPLYDEPOTLOWERED"
    else:
        eyes.append(unit(101, marine.position))
    for elapsed in range(step, round(2 * FPS) + step, step):
        targets, _ = observe_tail(attack, now + 12 * step + elapsed, troops, [building, wall])
        assert all(targets[u.tag] == building for u in inside)
        assert marine not in targets.values()
    for u in tail:
        action, target = attack.motion.last[u.tag]
        if event == "lowered":
            assert (action, target) == ("attack", building.tag)
        else:
            assert action == "move"
            assert dist(target, wall.position) < dist(u.position, wall.position)


@pytest.mark.parametrize("step", [12, 16])
def test_exposed_tail_keeps_only_assigned_fighters_at_the_rally_edge(exposed_tail, step):
    attack, inside, tail, wall, building = exposed_tail
    marine = unit(-5, wall.position.towards(attack.natural, 1.5), "MARINE")
    now = 96 + step
    _, moves = observe_tail(attack, now, inside + tail, [building, wall, marine])
    for u in tail:
        u.position = moves[u.tag]
        u.is_idle = True
    # A formation edge can be within one tile of the rally but beyond the gate's limit.
    edge = tail[0]
    edge.position = edge.position.towards(wall.position, -0.87)
    assert dist(edge.position, wall.position) > 10
    fresh = lings(6, edge.position, start=80)
    attack.reinforce(attack.started + now, fresh, [building])
    troops = inside + tail + fresh
    targets, moves = observe_tail(attack, now + step, troops, [building])
    assert targets == {u.tag: building for u in inside + fresh}
    assert not moves
    attack.ai.is_visible = lambda point: point == wall.position
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    targets, _ = observe_tail(attack, now + 2 * step, troops, [building, wall])
    assert targets == {u.tag: building for u in inside + fresh + [tail[-1]]}
    targets, _ = observe_tail(attack, now + 3 * step, troops, [building, wall])
    assert targets == {u.tag: building for u in troops}


@pytest.mark.parametrize("missed", [0, 2, 4, 5])
def test_natural_passage_at_step_eight_keeps_recent_crossings(natural_crossing, missed):
    attack, lead, tail, wall = natural_crossing
    natural = attack.natural
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    # Movement runs every other observation. Faster Lings can skip the exterior sample.
    for loop, bane, ling in ((5593, -1.5, -4.5), (5609, 0, -1.5), (5625, 1.5, 1.5)):
        for i, u in enumerate(lead):
            depth = bane if u.type_id.name == "BANELING" else ling
            u.position = wall.position.towards(natural, depth + (0.65 if i < missed else 0))
        advance(attack, loop - attack.started, lead + tail, [wall])
    for u in lead:
        u.position = wall.position.towards(natural, 3)
    wall.type_id.name = "SUPPLYDEPOT"
    targets, moves = observe_tail(attack, 5641 - attack.started, lead + tail, [wall])
    if len(lead) - missed >= 24:
        assert targets == {u.tag: natural for u in lead}
        assert set(moves) == {u.tag for u in tail}
    else:
        assert all(targets.get(u.tag) == wall for u in lead if u.type_id.name == "BANELING")


def test_natural_passage_uses_the_first_lowered_observation_after_a_breach(natural_crossing):
    attack, lead, tail, wall = natural_crossing
    targets, _ = observe_tail(attack, 108, lead + tail, [wall])
    assert all(targets.get(u.tag) == wall for u in lead if u.type_id.name == "BANELING")
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    advance(attack, 124, lead + tail, [wall])
    for u in lead:
        u.position = wall.position.towards(attack.natural, 1.5)
    wall.type_id.name = "SUPPLYDEPOT"
    targets, moves = observe_tail(attack, 148, lead + tail, [wall])
    assert targets == {u.tag: attack.natural for u in lead}
    assert set(moves) == {u.tag for u in tail}


@pytest.mark.parametrize("case", ["across", "overlap", "interrupted"])
def test_natural_passage_refreshes_only_on_continuous_far_side_sight(natural_crossing, case):
    attack, lead, tail, wall = natural_crossing
    wall.type_id.name = "SUPPLYDEPOTLOWERED"
    advance(attack, 108, lead + tail, [wall])
    for u in lead:
        u.position = wall.position.towards(attack.natural, 1.5)
    for offset in (132, 148, 164, 180):
        visible = [] if case == "interrupted" and offset == 148 else [wall]
        if case == "overlap":
            for u in lead:
                u.position = wall.position
        advance(attack, offset, lead + tail, visible)
    for u in lead:
        u.position = wall.position.towards(attack.natural, 2)
    wall.type_id.name = "SUPPLYDEPOT"
    targets, _ = observe_tail(attack, 196, lead + tail, [wall])
    if case == "across":
        assert targets == {u.tag: attack.natural for u in lead}
    else:
        assert all(targets.get(u.tag) == wall for u in lead if u.type_id.name == "BANELING")
