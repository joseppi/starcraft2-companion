"""Synthetic tracker, cache and scoring examples. Never start the optional bot or SC2."""

import json
from collections import defaultdict
from types import SimpleNamespace as Record

import pytest

from companion.opponents import compiler, controller, moves, rules, sources, tickets, tracker
from companion.opponents import zerg as queenbot_replay
from companion.play import replay_match
from tools.queenbot_combat import FirstWave, flight_clearance, raid_approach, reinforcements
from tools.queenbot_opening import Opening
from tools.queenbot_replay import Goal
from tools.replay_bots import audit, measure, observe, offline, review, schedule, trial, verify
from tools.replay_bots.early_supply import supply_drones
from tools.replay_bots.player import (
    bind_observed_orders,
    exit_cargo,
    natural_bust_enabled,
    natural_wall_enabled,
    raised_wall_enabled,
    rejected_expansion,
)
from tools.replay_bots.prepare import pairing
from tools.replay_bots.schedule import (
    RejectedSites,
    awaiting_construction,
    awaiting_lift,
    blocking_minerals,
    cyclone_labs,
    cyclone_overflow,
    departing_footprint,
    escort_site,
    first_group,
    first_lifts,
    fits_formation,
    incoming_pads,
    independent_sites,
    keep_cyclone_lab,
    landing_exits,
    landing_target,
    nearby_miner,
    needs_extra_supply,
    only_construction_left,
    preserve_build_order,
    probe_predecessor,
    product_priority,
    raid_ready,
    redirected,
    requires_pad,
    reserved_producer,
    supply_priority,
    swap_pending,
    transport_routes,
    waiting_for_lab,
    waiting_for_power,
    warp_tiles,
)
from tools.replay_bots.trial import (
    checkpoint_worker,
    initial_orientation,
    seat_mirror,
    stable_join,
    synchronize,
)

MAP = b"synthetic map"
ARENA = tickets.digest(MAP)
ORIGIN = tickets.digest(b"replay")
PATCH = "5.0.14.94137"


def test_extended_opening_trial_runs_the_same_attack_without_a_director():
    plans = [{"goals": [{"end": 5500}]}, {"goals": [{"end": 5000}], "move": {"loop": 5200}}]
    assert trial.trial_end(plans, 0, 4, 105, None) == 7852
    assert trial.trial_end(plans, 0, 4, 294, None) == 12088
    assert trial.trial_end(plans, 1, 4, 300, None) == 11920
    assert trial.trial_end(plans, 0, 4, 300, 540) == 12096
    for bad in (0, 301, True, 1.5):
        with pytest.raises(ValueError, match="tail"):
            trial.trial_end(plans, 0, 4, bad, None)


@pytest.mark.parametrize("status", ["Failed", "Disrupted"])
def test_trial_gate_keeps_both_scores_and_rejects_nonpasses(tmp_path, monkeypatch, status):
    for slot in ("1", "2"):
        (tmp_path / slot).mkdir()
    scores = {1: status, 2: "Passed"}
    monkeypatch.setattr(trial, "assess", lambda path, n: {"status": scores[n], "issues": []})
    with pytest.raises(RuntimeError, match=f"slot 1: {status}"):
        trial.score_attempt(tmp_path, passive=0, require_pass=True)
    for n, expected in scores.items():
        assert json.loads((tmp_path / str(n) / "score.json").read_bytes())["status"] == expected
    trial.score_attempt(tmp_path, passive=0, require_pass=False)
    trial.score_attempt(tmp_path, passive=1, require_pass=True)
    scores[1], scores[2] = "Passed", status
    with pytest.raises(RuntimeError, match=f"slot 2: {status}"):
        trial.score_attempt(tmp_path, passive=0, require_pass=True)
    scores[2] = "Passed"
    trial.score_attempt(tmp_path, passive=0, require_pass=True)


@pytest.mark.parametrize("terran", [1, 2])
def test_raised_wall_is_private_to_one_trial_side_and_never_certifies(tmp_path, terran):
    plans = [{"race": "Terran", "against": "Zerg"}, {"race": "Zerg", "against": "Terran"}]
    if terran == 2:
        plans.reverse()
    session = {"stepped": True, "step": 4}
    for enabled in (False, True):
        folder = tmp_path / ("raised" if enabled else "control")
        result = {}
        slot = trial.wall_defender(plans, 0, None, enabled)
        trial.write_inputs(folder, plans, slot, result)
        assert result == ({"raised_wall": terran} if enabled else {})
        for i, plan in enumerate(plans, 1):
            side = folder / str(i)
            assert json.loads((side / "plan.json").read_bytes()) == plan
            assert raised_wall_enabled(side, session, plan) == (enabled and i == terran)
            assert not raised_wall_enabled(side, {"stepped": False, "paced": True}, plan)
            assert not raised_wall_enabled(side, {**session, "continuation": {}}, plan)
    # Either the saved result or the worker marker alone excludes both tickets.
    for record in ({}, result):
        trial.write(folder / "result.json", record)
        for i in (1, 2):
            with pytest.raises(ValueError, match="raised-wall"):
                verify.install(folder, i, tmp_path, tmp_path)
        if not record:
            (folder / str(terran) / trial.WALL_TRIAL).unlink()


def test_wall_experiment_rejects_unpaired_or_unsupported_trials():
    tvz = [{"race": "Terran"}, {"race": "Zerg"}]
    for plans, passive, through in (
        (tvz, 1, None),
        (tvz, 2, None),
        (tvz, 0, 360),
        ([tvz[0], tvz[0]], 0, None),
        ([tvz[0], {"race": "Protoss"}], 0, None),
    ):
        with pytest.raises(ValueError, match="active TvZ"):
            trial.wall_defender(plans, passive, through, True)
        assert trial.wall_defender(plans, passive, through, False) is None


@pytest.mark.parametrize("terran", [1, 2])
@pytest.mark.parametrize("bust", [False, True])
def test_natural_wall_can_face_either_zerg_policy_and_never_certifies(tmp_path, terran, bust):
    plans = [{"race": "Terran", "against": "Zerg"}, {"race": "Zerg", "against": "Terran"}]
    if terran == 2:
        plans.reverse()
    session = {"stepped": True, "step": 4}
    defender = trial.wall_defender(plans, 0, None, False, natural_wall=True)
    attacker = 3 - terran if bust else None
    result = {}
    trial.write_inputs(tmp_path, plans, defender, result, attacker, natural_wall=True)
    assert result == (
        {"natural_wall": terran, "natural_bust": attacker} if bust else {"natural_wall": terran}
    )
    for seat, plan in enumerate(plans, 1):
        worker = tmp_path / str(seat)
        assert json.loads((worker / "plan.json").read_bytes()) == plan
        assert natural_wall_enabled(worker, session, plan) == (seat == terran)
        assert natural_bust_enabled(worker, session, plan) == (seat == attacker)
        assert not raised_wall_enabled(worker, session, plan)
        for invalid in (
            {"stepped": False},
            {"stepped": 1},
            {"paced": True},
            {"adaptive": {}},
            {"continuation": {}},
        ):
            if seat == terran:
                with pytest.raises(ValueError, match="Invalid natural-wall"):
                    natural_wall_enabled(worker, {**session, **invalid}, plan)
            else:
                assert not natural_wall_enabled(worker, {**session, **invalid}, plan)
    for saved in ({}, result):
        trial.write(tmp_path / "result.json", saved)
        for seat in (1, 2):
            with pytest.raises(ValueError, match="natural-wall"):
                verify.install(tmp_path, seat, tmp_path, tmp_path)
        if not saved:
            (tmp_path / str(terran) / trial.NATURAL_WALL_TRIAL).unlink()


def test_natural_wall_rejects_incompatible_trials_and_conflicting_markers(tmp_path):
    terran = {"race": "Terran", "against": "Zerg"}
    plans = [terran, {"race": "Zerg", "against": "Terran"}]
    for participants, passive, through, ramp, natural in (
        (plans, 0, None, True, True),
        (plans, 0, None, False, 1),
        (plans, 1, None, False, True),
        (plans, 2, None, False, True),
        (plans, 0, 360, False, True),
        ([terran, terran], 0, None, False, True),
    ):
        with pytest.raises(ValueError):
            trial.wall_defender(participants, passive, through, ramp, natural_wall=natural)
    for defender, attacker in ((None, None), (2, None), (1, 1)):
        with pytest.raises(ValueError, match="dedicated Terran"):
            trial.write_inputs(tmp_path, plans, defender, {}, attacker, natural_wall=True)
    assert not list(tmp_path.iterdir())
    marker_path = tmp_path / trial.NATURAL_WALL_TRIAL
    marker_path.write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="Invalid natural-wall"):
        natural_wall_enabled(tmp_path, {"stepped": True}, terran)
    marker_path.write_bytes(b"")
    with pytest.raises(ValueError, match="Invalid natural-wall"):
        natural_wall_enabled(tmp_path, {"stepped": True}, plans[1])
    for marker in (trial.WALL_TRIAL, trial.NATURAL_BUST_TRIAL):
        (tmp_path / marker).touch()
        with pytest.raises(ValueError, match="Conflicting"):
            natural_wall_enabled(tmp_path, {"stepped": True}, terran)
        (tmp_path / marker).unlink()


def test_trial_participants_are_isolated_from_later_edits(tmp_path):
    root = tmp_path / "source"
    hashes = dict(checkpoint_worker(root))
    for module in (
        "companion/play/bot_pipe.py",
        "tools/replay_bots/player.py",
        "tools/replay_bots/placement.py",
        "tools/replay_bots/terran_wall.py",
        "tools/queenbot_ares.py",
        "companion/opponents/moves.py",
    ):
        copy = root / module
        assert hashes[module] == tickets.digest(copy.read_bytes())
    with pytest.raises(FileExistsError):
        checkpoint_worker(root)


def test_queenbot_exit_only_uses_an_offered_raw_nydus_action():
    choice = Record(name="UNLOADALL_NYDASNETWORK")
    other = Record(name="UNLOADALLAT_MEDIVAC")
    assert exit_cargo("NYDUSNETWORK", [other, choice]) is choice
    assert exit_cargo("NYDUSCANAL", [other]) is None
    assert exit_cargo("MEDIVAC", [choice]) is None
    assert exit_cargo("NYDUSNETWORK", []) is None


def test_ticket_names_highlight_the_defining_move_and_count_landed_producers_once():
    plan = {
        "style": "Harass",
        "race": "Terran",
        "origin": (15, 15),
        "other": (70, 70),
        "goals": [
            {"kind": "MARINE", "count": 12},
            {"kind": "MEDIVAC", "count": 1},
            {"kind": "WIDOWMINE", "count": 2},
        ],
    }
    assert tickets.title(plan) == "Widow Mine drop"
    plan["style"] = "Standard"
    plan["goals"].extend(
        {"op": "build", "kind": k, "site": (17, 18), "count": 1} for k in rules.PRODUCTION
    )
    plan["goals"].append({"op": "land", "kind": "FACTORY", "count": 1, "site": (60, 60)})
    assert tickets.title(plan) == "1-1-1"
    plan["style"] = "Proxy"
    plan["goals"].append({"op": "build", "kind": "BARRACKS", "count": 1, "site": (60, 60)})
    assert tickets.title(plan) == "Forward Barracks"
    plan["name"] = "Manual label"
    assert tickets.title(plan) == "Manual label"


def test_standard_titles_distinguish_early_expansions_and_count_lings_in_pairs():
    def title(race, *kinds):
        goals = [{"kind": k, "count": 2 if k == "ZERGLING" else 1} for k in kinds]
        return tickets.title({"race": race, "goals": goals, "style": "Standard"})

    assert (
        title("Zerg", "HATCHERY", "SPAWNINGPOOL", "ZERGLING", "ZERGLING") == "Hatch first · 4 Lings"
    )
    assert title("Zerg", "SPAWNINGPOOL", "HATCHERY", "QUEEN") == "Pool first"
    assert title("Zerg", "HATCHERY", "SPAWNINGPOOL", "ROACH") == "Roach"
    assert title("Protoss", "NEXUS", "GATEWAY", "PHOENIX") == "Nexus first · Phoenix"
    assert title("Protoss", "GATEWAY", "NEXUS", "STALKER") == "Gateway expand · Stalker"
    assert title("Protoss", "GATEWAY", "GATEWAY", "NEXUS") == "Two-Gate expand"
    assert title("Terran", "BARRACKS", "COMMANDCENTER", "FACTORY") == "Barracks expand"
    assert title("Terran", "BARRACKS", "FACTORY", "COMMANDCENTER") == "Factory expand"


def test_audit_deduplicates_before_counting_and_excludes_both_sides_of_bad_starts(
    tmp_path, monkeypatch
):
    replay = game("Zerg", "Terran")
    games = {b"good": replay, b"old": game("Zerg", "Terran", (8, 12))}
    monkeypatch.setattr(audit, "decode_replay", games.get)
    for i, raw in enumerate([b"good", b"good", b"old"]):
        (tmp_path / f"{i}.SC2Replay").write_bytes(raw)
    results = list(audit.scan(tmp_path, tmp_path, [300]))
    stats = audit.summarize(results)
    assert len(results) == 2 and stats["games"] == 1
    assert stats["openings"] == 2 and sum(stats["excluded"].values()) == 1
    assert stats["coverage"]["300"]["either"] == 0
    assert "map" in results[0]["players"][0]["tests"]["300"]["error"]


def test_offline_checks_use_the_matching_side_and_never_approve_a_ticket(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    stats = {
        "name": "PlayerStatsEvent",
        "frame": 1,
        "food_made": 15,
        "food_used": 12,
        "minerals_current": 50,
        "vespene_current": 0,
    }
    replay.tracker_events.extend(
        [
            Record(**stats, pid=1),
            Record(**{**stats, "food_used": 15}, pid=2),
        ]
    )
    monkeypatch.setattr(audit, "decode_replay", lambda _: replay)
    (tmp_path / (ARENA + ".s2ma")).write_bytes(MAP)
    result = audit.audit_game(
        ORIGIN, b"example", tmp_path, [90], prices={"SCV": [50, 0], "PROBE": [50, 0]}
    )
    left, right = (p["tests"]["90"] for p in result["players"])
    assert left["diagnostics"]["steps"] == left["goals"]
    assert left["diagnostics"]["sampled"] == 1
    assert "tight_supply" not in left["diagnostics"]
    assert right["diagnostics"]["tight_supply"] == 1
    assert right["diagnostics"]["priced"] == 1
    counts = audit.summarize([result])["checks"]["90"]
    assert counts["sides"] == 2 and counts["tight_supply"] == 1
    assert counts["steps"] == left["goals"] + right["goals"]
    assert "Verified" not in json.dumps(result) and not (tmp_path / "tickets").exists()
    monkeypatch.setattr(audit, "decode_replay", lambda _: game("Terran", "Zerg", (12, 8)))
    with pytest.raises(ValueError, match="12-worker"):
        audit.audit_game(ORIGIN, b"example", tmp_path, [90], prices={})


def test_offline_diagnostic_failure_keeps_both_replay_sides(tmp_path, monkeypatch):
    replay = sample(monkeypatch)
    monkeypatch.setattr(audit, "decode_replay", lambda _: replay)
    (tmp_path / (ARENA + ".s2ma")).write_bytes(MAP)
    (tmp_path / "source.SC2Replay").write_bytes(b"example")

    def diagnose(plan, samples, prices):
        if plan["pid"] == 1:
            raise ValueError("No production deadline.")
        return offline.decision_checks(plan, samples, prices)

    monkeypatch.setattr(audit, "decision_checks", diagnose)
    rows = list(audit.scan(tmp_path, tmp_path, [90], prices={}))
    left, right = (p["tests"]["90"] for p in rows[0]["players"])
    assert left["diagnostic_error"] == "No production deadline."
    assert right["diagnostics"]["steps"] == right["goals"]
    stats = audit.summarize(rows)
    assert stats["openings"] == 2 and stats["coverage"]["90"]["compiled"] == 2
    assert stats["checks"]["90"]["errors"] == stats["checks"]["90"]["sides"] == 1


def test_offline_notes_separate_estimated_queue_overlap_from_missing_dependencies(monkeypatch):
    plan = compiler.compile_player(sample(monkeypatch), ORIGIN, 1, 90, MAP)
    goal = plan["goals"][-1]
    duplicate = {**goal, "tag": 615}
    plan["goals"].append(duplicate)
    stats = offline.graph(plan, {})
    assert not stats["missing"] and stats["queue_overlaps"] == 1
    duplicate.update(producer=0)
    assert offline.graph(plan, {})["missing"][-1][2] == "missing producer"
    duplicate.update(kind="SIEGETANK", producer=plan["main"])
    assert any("expected FACTORY" in reason for _, _, reason in offline.graph(plan, {})["missing"])
    duplicate.update(kind="SIEGETANK", producer=99999)
    results = offline.graph(plan, {"SIEGETANK": [150, 125]})
    assert {issue[2] for issue in results["missing"]} == {
        "missing producer",
        "FACTORY",
        "TECHLAB",
        "gas",
    }
    with pytest.raises(ValueError, match="out of order"):
        offline.decision_checks(plan, [{"loop": 30}, {"loop": 25}])


def test_live_purchase_boundaries_include_partial_supply_and_builders_in_transit():
    unit = schedule.Order(1, "train", "SIEGETANK", 30, 90, 25, 12, None)
    price = offline.Price(150, 125)

    def blocked(m=150, g=125, left=3, ready=True):
        return schedule.purchase_blocker(unit, price, m, g, left, lambda _: 3, lambda _: ready)

    assert blocked() is None
    assert blocked(g=124) == "gas"
    assert blocked(m=149) == "minerals"
    assert blocked(left=2) == "supply"
    assert blocked(ready=False) == "tech"
    unit.op = "build"
    unit.kind = "FACTORY"
    assert blocked(m=138, left=-1) is None and blocked(m=137) == "minerals"
    unit.kind = "COMMANDCENTER"
    assert blocked(m=100, left=0) is None and blocked(m=99) == "minerals"


def test_offline_recovery_needs_real_progress_and_has_a_bounded_extension():
    job = schedule.Order(1, "build", "NEXUS", 100, 900, 2, 0, (12, 10))
    job.issued = 85
    deadline = 5000
    assert schedule.handoff_reason(1300, 85, deadline, [job]) is None
    assert schedule.handoff_reason(3300, 85, deadline, [job]) == "stall"
    assert schedule.handoff_reason(deadline, deadline - 4, deadline, [job]) == "deadline"
    job.started, job.actual, job.progress = 150, 88, 0.84
    assert schedule.handoff_reason(deadline, deadline - 4, deadline, [job]) is None
    end = deadline + round(36 * tracker.FPS)
    assert schedule.handoff_reason(end, end - 4, deadline, [job]) == "deadline"
    job.done = end
    assert schedule.handoff_reason(end, end, deadline, [job]) == "complete"


def test_frequencies_count_sides_once_and_require_twenty_matchup_examples():
    def row(i):
        opponent = "P" if i < 20 else "Z"
        units = [(50, "MARINE"), (55, "MARINE")]
        if i < 7:
            units.append((80, "CYCLONE"))
        if i >= 20:
            units.append((80, "REAPER"))
        return {
            "players": [
                {"race": "T", "units": units, "tests": {"300": {"goals": 5}}},
                {"race": opponent, "units": [], "tests": {"300": {} if i else {"goals": 1}}},
            ]
        }

    stats = audit.summarize(row(i) for i in range(39))
    assert stats["coverage"]["300"]["both"] == 1
    assert stats["coverage"]["300"]["compiled"] == 40
    data = stats["frequencies"]
    assert data["T"]["counts"]["MARINE"] == 39
    assert data["T"]["common"] == ["MARINE", "REAPER"]
    assert data["TvP"]["common"] == ["MARINE", "CYCLONE"]
    assert not data["TvZ"]["common"]
    assert "CYCLONE" in audit.summarize(row(i) for i in range(35))["frequencies"]["T"]["common"]


def test_muta_approach_goes_around_the_front_of_the_base_and_respects_map_edges():
    def legal(point):
        return all(14 <= c <= 172 for c in point)

    start, main, natural, minerals = (155, 123), (42, 40), (40, 69), (37, 38)
    for sign in (-1, 1):
        a, b, c, d = [
            tuple(90 + sign * (v - 90) for v in p) for p in (start, main, natural, minerals)
        ]
        waypoint = raid_approach(a, b, c, d, legal)
        assert legal(waypoint)
        assert flight_clearance(a, waypoint, b) >= 15
        assert flight_clearance(a, waypoint, c) >= 17
        assert flight_clearance(waypoint, d, b) >= 4
        diverted = raid_approach(a, b, c, d, legal, [waypoint])
        assert legal(diverted)
        assert flight_clearance(diverted, d, waypoint) > 10
        assert raid_approach(a, b, c, d, lambda _: False) is None
    assert flight_clearance(main, main, main) == 0


def test_only_the_confirmed_death_of_an_unfinished_hatchery_reopens_its_site():
    book = Opening([Goal("HATCHERY", 300, 1900, site=(18.5, 33.5))])
    job = book.jobs[0]
    job.assign(300, 14, job.goal.site)
    assert book.observe(310, job.kind, 90, ready=False, site=job.target) is job
    assert not job.lost_foundation(320, {14})
    assert job.lost_foundation(334, {90})
    assert not list(book.due(338))
    assert list(book.due(350)) == [job]
    job.assign(350, 15, job.goal.site)
    assert book.observe(370, job.kind, 91, ready=False, site=job.target) is job
    assert book.observe(1910, job.kind, 90, ready=True) is None
    assert book.observe(1970, job.kind, 91, ready=True) is job
    assert not job.lost_foundation(2040, {91})
    assert book.complete


def test_immediate_invalid_expansion_enters_ares_recovery_only_for_a_town_hall():
    from s2clientprotocol import error_pb2, raw_pb2

    cmd = raw_pb2.ActionRawUnitCommand(
        ability_id=123, target_world_space_pos={"x": 44.5, "y": 17.5}
    )
    denial = error_pb2.CantBuildTooCloseToResources
    assert rejected_expansion(cmd, denial, 123) == (44.5, 17.5)
    assert rejected_expansion(cmd, denial, 124) is None
    assert rejected_expansion(cmd, error_pb2.NotEnoughMinerals, 123) is None
    cmd.ClearField("target_world_space_pos")
    assert rejected_expansion(cmd, denial, 123) is None


def test_formation_requires_both_dimensions_even_in_an_isolated_map_pocket():
    assert not fits_formation(set(), (2, 2))
    thin = {(x, y) for x in range(12, 16) for y in range(9, 15)}
    assert not fits_formation(thin, (5, 3))
    assert fits_formation(thin, (3, 5))
    assert fits_formation({(2, 9), (6, 11)}, (5, 3))


def test_gas_reserve_for_a_lab_swap_is_producer_specific_and_bounded():
    order = Record(op="train", kind="CYCLONE", producer=3, start=80)
    landing = Record(op="land", producer=2, start=50, issued=72, done=None)
    jobs = [landing, order]
    assert not waiting_for_lab(order, jobs, 100)
    landing.producer = 3
    assert waiting_for_lab(order, jobs, 100)
    assert not waiting_for_lab(order, jobs, 360)
    landing.done = 128
    assert not waiting_for_lab(order, jobs, 128)


def test_warp_in_waits_for_nearby_pylon_then_releases_a_stalled_group():
    order = Record(op="warp", kind="ADEPT", start=5546, site=(59.5, 67.5))
    pylon = Record(kind="PYLON", start=5105, site=(58, 66), target=None, done=None)
    jobs = [pylon, order]
    assert waiting_for_power(order, jobs, 5514)
    assert waiting_for_power(order, jobs, 5682)
    assert not waiting_for_power(order, jobs, 5860)
    pylon.target = (31, 51)
    assert not waiting_for_power(order, jobs, 5514)
    pylon.target = pylon.site
    pylon.done = 5684
    assert not waiting_for_power(order, jobs, 5690)


def test_flying_addon_must_start_on_the_landing_pad_within_a_short_window():
    orders = defaultdict(list)
    orders["BUILDFACTORYREACTOR"] = [
        Record(frame=74, location=(23.5, 28.5), ability_name="BuildFactoryReactor"),
        Record(frame=90, location=(60.5, 50.5), ability_name="BuildFactoryReactor"),
    ]

    def landing(t, position):
        pads = {("FACTORY", t): [position]}
        return compiler.landing_site(orders, "FACTORY", 50, 100, pads)

    for t in (100, 108, 126, 132):
        assert landing(t, (23.5, 28.5)) == (23.5, 28.5)
    with pytest.raises(ValueError, match="landing"):
        landing(133, (23.5, 28.5))
    with pytest.raises(ValueError, match="landing"):
        landing(110, (23.5, 29.5))


def test_late_addon_proves_a_landing_only_on_a_unique_stationary_producer():
    site = (56.5, 147.5)
    order = compiler.LandingOrder(6343, "BUILDFACTORYTECHLAB", site, frozenset([710]))
    commands = defaultdict(list, {order.ability_name: [order]})

    def locate(sole=True, until=7800, pos=site):
        return compiler.landing_site(
            commands,
            "FACTORY",
            6338,
            6461,
            {("FACTORY", 7737): [pos]},
            tag=710,
            until=until,
            sole=sole,
        )

    assert locate() == site
    with pytest.raises(ValueError, match="landing"):
        locate(sole=False)
    with pytest.raises(ValueError, match="landing"):
        locate(until=7600)
    with pytest.raises(ValueError, match="landing"):
        locate(pos=(55.5, 147.5))


def test_proxy_escort_uses_only_an_imminent_unfinished_forward_bunker():
    home = (10, 10)
    enemy = (80, 80)
    bunker = Record(kind="BUNKER", site=(78, 70), start=2000, done=None, target=None)
    orders = [Record(kind="BARRACKS"), bunker]
    assert escort_site(orders, home, enemy, 1000) is None
    assert escort_site(orders, home, enemy, 1800) == bunker.site
    assert escort_site(orders, enemy, home, 2100) is None
    bunker.target = (80, 71)
    assert escort_site(orders, home, enemy, 2300) == bunker.target
    bunker.done = 2600
    assert escort_site(orders, home, enemy, 2720) is None


def test_barracks_waits_for_a_delayed_factory_overlapping_its_landing_footprint():
    incoming = Record(op="land", kind="BARRACKS", start=5000)
    outgoing = Record(op="land", kind="FACTORY", start=5160, producer=5, done=None, issued=None)
    site = (58.5, 54.5)
    building = Record(tag=13, position=(57.5, 56.5), is_flying=False)

    def blocked(loop):
        return swap_pending(incoming, site, [incoming, outgoing], [building], {5: 13}, loop)

    assert blocked(5500)
    assert not blocked(6300)
    building.is_flying = True
    assert not blocked(5500)
    building.is_flying = False
    building.position = (57.5, 57.5)
    assert not blocked(5500)


def test_long_factory_swap_waits_for_the_reactor_then_uses_its_recorded_pad():
    site = (63.5, 56.5)
    incoming = Record(op="land", kind="FACTORY", start=4035, end=4549)
    outgoing = Record(op="land", kind="BARRACKS", start=4499, producer=5, done=None, issued=None)
    building = Record(tag=13, position=site, is_flying=False)

    def blocked(loop, recorded=True):
        return swap_pending(
            incoming, site, [incoming, outgoing], [building], {5: 13}, loop, recorded=recorded
        )

    assert not blocked(4430, recorded=False)
    assert blocked(4430)
    outgoing.issued = 4490
    assert blocked(4493)
    building.is_flying = True
    assert not blocked(4500)
    building.is_flying = False
    assert not blocked(5300)
    outgoing.issued = None
    outgoing.start = 5100
    assert not blocked(4410)


@pytest.mark.parametrize(("op", "kind"), [("train", "HELLION"), ("warp", "STALKER")])
def test_recorded_raiders_leave_after_a_loss_but_never_count_unfinished_units(op, kind):
    orders = [Record(op=op, kind=kind, done=i, count=1) for i in range(3)]
    orders.append(Record(op="train", kind="MARINE", done=2, count=1))
    orders.append(Record(op=op, kind=kind, done=None, count=1))
    assert not raid_ready(3, 4, {kind}, orders)
    orders[-1].done = 4
    assert raid_ready(3, 4, {kind}, orders)
    assert not raid_ready(0, 4, {kind}, orders)
    assert not raid_ready(3, 4, {kind}, ())
    assert raid_ready(4, 4, {kind}, ())


def test_workers_respect_a_shifted_factory_landing_and_the_future_reactor():
    site = (45.5, 48.5)
    landing = Record(
        op="land", kind="FACTORY", site=site, target=(45.5, 49.5), start=5900, done=None
    )
    reactor = Record(op="addon", site=site, start=6361)
    job = Record(site=(49.5, 48.5), target=(50.5, 48.5), started=None)
    orders = [landing, reactor]
    assert not list(incoming_pads(job, orders, 4000))
    assert list(incoming_pads(job, orders, 6350)) == [
        ((45.5, 49.5), 1.5),
        ((48, 49), 1),
    ]
    assert not list(incoming_pads(reactor, orders, 6350))
    landing.done = 6400
    assert not list(incoming_pads(job, orders, 7000))
    assert not redirected(job, job.target)
    assert not redirected(job, (49.5, 51.5))
    assert redirected(job, (48.5, 40.5))
    job.started = 6580
    assert not redirected(job, (48.5, 40.5))


def test_stalker_pressure_departure_uses_the_source_group_size():
    army = [{"kind": "STALKER", "count": 1}] * 5 + [{"kind": "SENTRY", "count": 1}]
    assert moves.gateway_size({"goals": army, "move": {"group": 2}}) == 2
    assert moves.gateway_size({"goals": army, "move": None}) == 4
    assert moves.gateway_size({"goals": army[:2]}) == 2


def test_parallel_landings_respect_selection_grid_edits_and_occupied_pads(monkeypatch):
    a, b = Record(id=9), Record(id=17)
    player = Record(pid=2)

    def land(at, xy, *, amendment=False):
        return Record(
            name="UpdateTargetPointCommandEvent" if amendment else "TargetPointCommandEvent",
            ability_name="RightClick" if amendment else "LandBarracks",
            ability_id=0 if amendment else 1,
            frame=at,
            location=xy,
        )

    events = [
        (land(80, (90.5, 92.5)), [a]),
        (land(82, (86.5, 92.5), amendment=True), [a]),
        (land(83, (85.6, 90.5), amendment=True), [a]),
        (land(84, (81.5, 90.5), amendment=True), [b]),
        (land(119, (89.5, 90.5), amendment=True), [a]),
        (land(120, (51.5, 36.5)), [b]),
        (land(400, (21.5, 30.5)), [a, b]),
        (land(404, (21.5, 34.5), amendment=True), [a, b]),
        (land(700, (30.5, 35.5)), [a, b]),
        (land(715, (41.5, 35.5), amendment=True), [b]),
    ]
    monkeypatch.setattr(compiler, "selected_commands", lambda *_: iter(events))
    orders = compiler.player_commands(None, player, 500)
    site = compiler.landing_site
    assert site(orders, "BARRACKS", 50, 165, {}, tag=9) == (86.5, 92.5)
    assert site(orders, "BARRACKS", 60, 170, {}, tag=17) == (51.5, 36.5)
    first = site(orders, "BARRACKS", 395, 460, {}, tag=17)
    second = site(orders, "BARRACKS", 395, 462, {}, tag=9, occupied={first})
    assert {first, second} == {(21.5, 30.5), (21.5, 34.5)}
    orders["BUILDBARRACKSREACTOR"] = [
        compiler.LandingOrder(510, "BUILDBARRACKSREACTOR", second, frozenset([17]))
    ]
    pads = {("BARRACKS", 510): [second]}
    assert site(orders, "BARRACKS", 395, 460, pads, tag=17, until=520) == second
    assert site(orders, "BARRACKS", 395, 460, pads, tag=17, until=510) == first
    assert site(orders, "BARRACKS", 395, 460, {}, tag=17, until=520) == first
    assert site(orders, "BARRACKS", 395, 460, pads, tag=9, until=520) == first
    with pytest.raises(ValueError, match="landing"):
        site(orders, "BARRACKS", 395, 480, {}, tag=23)
    assert site(orders, "BARRACKS", 680, 775, {}, tag=17) == (41.5, 35.5)
    assert site(orders, "BARRACKS", 680, 775, {}, tag=9) == (30.5, 35.5)


def test_missing_roach_creator_needs_index_zero_and_matching_tracker_and_command(monkeypatch):
    birth = Record(frame=9391, location=(117, 177))
    larva = Record(name="UnitTypeChangeEvent", unit_id=2, unit_type_name="Larva", frame=9391)
    died = Record(
        name="UnitDiedEvent", unit_id=2, frame=9391, location=birth.location, killer_pid=None
    )
    game = Record(tracker_events=[larva, died])
    command = Record(frame=8959, ability_name="MorphRoach")
    group = [Record(id=2), Record(id=8120650)]
    monkeypatch.setattr(moves, "selected_commands", lambda *_: [(command, group)])
    recover = queenbot_replay._zero_index_roach
    assert recover(game, 2, birth, {2: 8959}) == 2
    for eggs in ({2: 8958}, {2: 8959, 3: 8959}, {262146: 8959}):
        assert recover(game, 2, birth, eggs) is None
    died.killer_pid = 1
    assert recover(game, 2, birth, {2: 8959}) is None
    died.killer_pid = None
    died.location = (118, 177)
    assert recover(game, 2, birth, {2: 8959}) is None
    died.location = birth.location
    group.pop(0)
    assert recover(game, 2, birth, {2: 8959}) is None


def test_queued_overlord_speed_requires_the_selected_hatchery_and_queen_birth(monkeypatch):
    hall = Record(id=71)
    queen = Record(
        name="UnitBornEvent", frame=5001, control_pid=2, unit_type_name="Queen", producer_id=71
    )
    replay = Record(tracker_events=[queen])
    command = Record(frame=4860, ability_name="Researchoverlordspeed")
    commands = {command.ability_name: [command]}
    orders = [(command, [hall])]
    monkeypatch.setattr(moves, "selected_commands", lambda *_: iter(orders))

    def timing():
        return queenbot_replay._research_start(
            "OVERLORDSPEED", 5960, commands, replay=replay, pid=2
        )

    assert timing() == 5000
    queen.producer_id = 72
    with pytest.raises(ValueError, match="Unverified"):
        timing()
    queen.producer_id = 71
    queen.frame = 5005
    with pytest.raises(ValueError, match="Unverified"):
        timing()
    queen.frame = 5001
    orders.append((Record(frame=4990, ability_name="CancelLast"), [hall]))
    with pytest.raises(ValueError, match="Unverified"):
        timing()


@pytest.mark.parametrize(
    "patch,ability",
    [("5.0.12.91115", 23104), ("5.0.13.92440", 23104), (PATCH, 23136), ("5.0.15.96883", 23136)],
)
def test_chrono_boost_moves_to_new_id_and_requires_an_own_target(patch, ability):
    replay = game("Protoss", "Terran")
    replay.release_string = patch
    replay.game_events = [
        Record(
            name="TargetUnitCommandEvent",
            player=replay.players[0],
            ability_name="NexusMassRecall",
            ability_id=action,
            frame=t,
            target_unit_id=tag,
        )
        for action, t, tag in [
            (23136 if ability == 23104 else 23104, 130, 100),
            (ability, 150, 200),
            (ability, 155, 100),
        ]
    ]
    assert compiler.production(replay, replay.players[0], 200)["boosts"] == [(155, 100)]


@pytest.mark.parametrize("kind", ["EXTRACTOR", "ASSIMILATOR", "REFINERY"])
def test_rich_gas_observation_matches_the_worker_command(kind):
    assert tracker.structure_kind(kind + "RICH") == kind
    assert tracker.structure_kind("RICHMINERALFIELD") == "RICHMINERALFIELD"
    race = {"REFINERY": "Terran", "ASSIMILATOR": "Protoss", "EXTRACTOR": "Zerg"}[kind]
    replay = game(race)
    replay.tracker_events.extend(
        [
            event(900, "UnitInitEvent", 888, kind.title() + "Rich", location=(28, 35)),
            event(1200, "UnitDoneEvent", 888),
        ]
    )
    replay.game_events = [
        Record(
            frame=850,
            player=replay.players[0],
            name="TargetUnitCommandEvent",
            ability_name="Build" + kind.title(),
            ability_id=20,
            location=(28.5, 35.5),
        )
    ]
    if race == "Zerg":
        from tools.queenbot_replay import compile_opening

        plan = compile_opening(replay, 70, pid=1)
    else:
        plan = compiler.production(replay, replay.players[0], 1500)
    goal = plan["goals"][0]
    assert goal["kind"] == kind and goal["site"] == (28.5, 35.5)
    done, *_ = measure.history(replay.tracker_events, 1, race)
    assert done[kind, 888] == [1200]


def test_injection_assignments_follow_own_hatcheries_once_and_respect_cutoff():
    replay = Record(
        tracker_events=[
            event(0, "UnitBornEvent", 11, "Hatchery", 2, location=(23, 38)),
            event(0, "UnitBornEvent", 90, "Hatchery", 1, location=(80, 48)),
            event(480, "UnitInitEvent", 13, "Hatchery", 2, location=(28, 63)),
            event(560, "UnitInitEvent", 14, "Hatchery", 2, location=(32, 75)),
        ],
        game_events=[
            Record(frame=t, player=Record(pid=pid), target_unit_id=tag, ability_name="SpawnLarva")
            for t, pid, tag in [
                (3100, 1, 13),
                (3101, 2, 11),
                (3102, 2, 13),
                (3104, 2, 13),
                (3500, 2, 90),
                (4900, 2, 14),
            ]
        ],
    )
    assert compiler.inject_sites(replay, 2, 4000) == [(3101, (23.5, 38.5)), (3102, (28.5, 63.5))]


def test_move_reference_uses_selected_participant_and_historical_type_only():
    player, enemy = Record(pid=2, selection="untouched"), Record(pid=1)
    plan = {
        "style": "Pressure",
        "race": "Terran",
        "pid": 2,
        "origin": (0, 0),
        "other": (100, 0),
        "cutoff": 5000,
        "goals": [{"kind": "HELLION", "count": 1, "end": 4500}] * 4,
    }

    class Selection:
        def __init__(self, owner):
            self.owner = owner
            self.died_at = None
            self.type_history = {4240: Record(name="Hellion"), 7800: Record(name="HellionTank")}

        def __lt__(self, other):
            return id(self) < id(other)

    def select(n, mask="None", data=None):
        return Record(
            name="SelectionEvent",
            player=player,
            control_group=10,
            frame=4600,
            mask_type=mask,
            mask_data=data,
            objects=[Selection(player) for _ in range(n)],
        )

    def attack(loop, p=player, x=88):
        return Record(
            name="TargetPointCommandEvent",
            frame=loop,
            player=p,
            ability_name="Attack",
            location=(x, 0, 100),
        )

    replay = Record(
        game_events=[
            select(1),
            attack(4600),
            select(2),
            attack(4800, enemy),
            attack(4900, x=8),
            attack(5400),
        ]
    )
    reference = moves.recorded_move(replay, plan)
    assert reference == {"intent": "hellions", "loop": 5400, "group": 3, "ability": "Attack"}
    assert player.selection == "untouched"
    assert moves.dispatch_time({**plan, "move": reference}) == 5400 - round(3 * tracker.FPS)
    replay.game_events[-1] = attack(8200)
    assert moves.recorded_move(replay, plan) is None
    replay.game_events = [select(2), attack(4777)]
    pair = moves.recorded_move(replay, plan)
    assert pair == {"intent": "hellions", "loop": 4777, "group": 2, "ability": "Attack"}
    replay.game_events += [select(2), attack(5330)]
    assert moves.recorded_move(replay, plan)["group"] == 4
    goals = [{"kind": "HELLION", "end": t} for t in (4700, 4701, 6200, 6201)]
    goals.append({"kind": "MARINE", "end": 6702})
    example = {**plan, "move": pair, "goals": goals}
    assert moves.hellion_size(example) == 2
    assert measure.signature(example, goals) == (2, "end")
    assert measure.signature({**example, "move": None}, goals) == (4, "end")
    replay.game_events = [select(4, "Mask", [False]), attack(5000)]
    assert moves.recorded_move(replay, plan) is None


def test_sentry_scout_does_not_set_oracle_raid_time(monkeypatch):
    p = Record(pid=1)

    def birth(tag, at, kind, creator):
        return Record(
            name="UnitBornEvent",
            frame=at,
            control_pid=1,
            unit_id=tag,
            unit_type_name=kind,
            producer_id=creator,
        )

    def command(tag, at):
        unit = Record(id=tag, type_history={at: Record(name="Oracle")}, owner=p, died_at=None)
        event = Record(
            frame=at, name="TargetPointCommandEvent", ability_name="RightClick", location=(98, 3, 0)
        )
        return event, [unit]

    plan = {
        "style": "Harass",
        "race": "Protoss",
        "pid": 1,
        "origin": (0, 0),
        "other": (100, 0),
        "cutoff": 6000,
        "goals": [{"kind": "ORACLE", "count": 1, "end": 5356}],
    }
    replay = Record(
        tracker_events=[
            birth(1, 3735, "Sentry", 20),
            birth(2, 3799, "Oracle", 1),
            birth(3, 5356, "Oracle", 24),
        ]
    )
    commands = [command(2, 3823), command(2, 5360), command(3, 5381)]
    monkeypatch.setattr(moves, "selected_commands", lambda *args: commands)
    assert moves.recorded_move(replay, plan)["loop"] == 5381
    commands.pop()
    assert moves.recorded_move(replay, plan) is None


def test_combat_wave_waits_for_the_source_order_even_with_ready_units():
    group = [Record(tag=1, type_id=Record(name="ROACH"), is_ready=True)]
    jobs = [Record(kind="ROACH", done=110, tag=1)]
    wave = FirstWave(jobs, dispatch=430)
    assert not wave.launch(320, group)
    assert wave.launch(430, group)
    assert not wave.launch(431, group)


@pytest.mark.parametrize(
    ("intent", "tech", "effect"),
    [("blink", "BLINKTECH", "blink"), ("bio", "STIMPACK", "stim"), ("roach", "RAVAGER", "bile")],
)
def test_defining_ability_requires_observed_effect_on_the_outgoing_group(intent, tech, effect):
    plan = {
        "style": "Timing",
        "origin": (0, 0),
        "other": (100, 0),
        "enemy_start": (100, 0),
        "goals": [{"kind": tech}],
        "move": {"loop": 70, "intent": intent},
    }
    events = [
        {"event": "wave", "tags": [123], "intent": intent, "loop": 70},
        {"event": "positions", "loop": 220, "units": [[123, "SQUAD", 78, 0, 80, 5, []]]},
        {"event": "effect", "loop": 224, "kind": effect, "tag": 900, "xy": (20, 0)},
    ]
    if effect == "bile":
        events.append({"event": "bile", "actor": 123, "at": (84, 0), "loop": 229})
    assert not measure.operation(events, plan, [])["passed"]
    events.append(
        {
            "event": "effect",
            "kind": effect,
            "loop": 230,
            "tag": None if effect == "bile" else 123,
            "xy": (84, 0),
        }
    )
    result = measure.operation(events, plan, [])
    assert result["passed"] and result["effects"] == {effect: 1}


def test_second_swap_follows_relocated_lab_on_the_opposite_spawn():
    site = (31.5, 48.5)
    factory = Record(op="build", site=(31.5, 52.5), target=(29.5, 52.5))
    barracks = Record(op="land", site=site, target=site)
    lab = Record(op="addon", site=site, target=None)
    port = Record(index=4, op="land", site=site, target=None)
    future = Record(op="land", site=site, target=(30.5, 48.5))
    steps = [factory, barracks, lab, port, future]
    assert landing_target(port, steps) == site
    lab.target = (28.5, 48.5)
    assert landing_target(port, steps) == lab.target
    assert landing_target(Record(index=2, site=factory.site), steps) == factory.target
    assert landing_target(Record(index=2, site=site), steps) == site


@pytest.mark.parametrize("worker", ["Probe", "Drone", "SCV"])
def test_retail_worker_and_free_warpgate_orders_use_this_games_data(worker):
    abilities = {
        42: Record(link_name=worker + "Harvest", button_name="Gather"),
        43: Record(link_name="UpgradeToWarpGate", button_name="UpgradeToWarpGate"),
        44: Record(link_name="Existing", button_name="Gather"),
    }
    orders = [
        (4135, "WorkerStopIdleAbilityVespene", "Gather"),
        (44, "WorkerStopIdleAbilityVespene", "Gather"),
        (4115, "MorphBuildingGatewayWarpGateFree", "UpgradeToWarpGate"),
        (5555, "Guess", "Gather"),
        (5556, "WorkerStopIdleAbilityVespene", "Cancel"),
    ]
    bind_observed_orders(abilities, orders, worker)
    assert abilities[4135] is abilities[42] and abilities[4115] is abilities[43]
    assert abilities[44].link_name == "Existing" and len(abilities) == 5


def test_earliest_pylon_only_and_partial_supply_recovery():
    first = Record(kind="PYLON", op="build", issued=None, done=None, waiting=True)
    home = Record(kind="PYLON", op="build", issued=None, done=None, waiting=True)
    stalker = Record(kind="STALKER", op="warp", issued=None, done=None, waiting=True, start=80)
    jobs = [first, stalker, home]

    def priority(left, loop=82):
        return supply_priority(jobs, "PYLON", left, 15, loop, lambda k: 2)

    assert priority(0)[1] is first
    assert priority(1, 0) == (False, None)
    assert priority(2) == (False, None)
    assert priority(1)[1] is first
    first.issued = 100
    first.waiting = False
    assert priority(0) == (False, None)
    first.done = 150
    assert priority(0)[1] is home
    jobs.pop()
    assert priority(1) == (True, None)


def test_extractor_trick_requires_both_replay_evidence_and_an_early_supply_block():
    kinds = ("DRONE", "DRONE", "DRONE", "HATCHERY", "DRONE", "OVERLORD", "DRONE")
    jobs = [Record(kind=k, goal=Record(start=i * 150)) for i, k in enumerate(kinds)]
    assert supply_drones(jobs, {"EXTRACTOR": 2}) == [jobs[2], jobs[4]]
    assert supply_drones(jobs, {"EXTRACTOR": 1}) == [jobs[2]]
    assert not supply_drones(jobs, {"EXTRACTOR": "2"})
    assert not supply_drones(jobs, {"EVOLUTIONCHAMBER": 5})
    assert not supply_drones([jobs[5], *jobs], {"EXTRACTOR": 1})
    jobs[2].goal.start = 1220
    assert not supply_drones(jobs, {"EXTRACTOR": 2})


def test_recorded_squad_leaves_later_hellions_home_and_keeps_morphed_banelings():
    def select(group, intent, size):
        return first_group(group, {"intent": intent, "group": size}, (15, 0))

    def units(kind, count):
        return [Record(type_id=Record(name=kind), tag=i, position=(i, 0)) for i in range(count)]

    cars = units("HELLION", 10)
    assert select(cars, "hellions", 4) == list(reversed(cars[6:]))
    assert select(cars, "hellions", 16) == cars
    assert first_group(cars, None, (15, 0)) == cars
    assert len(select(units("STALKER", 7), "blink", 4)) == 4
    lings = units("ZERGLING", 9)
    bane = units("BANELING", 1)[0]
    chosen = select([*lings, bane], "speed", 8)
    assert len(chosen) == 8 and bane in chosen
    crew = units("MARINE", 16) + units("MEDIVAC", 2)
    assert select(crew, "bio", 2) == crew


def test_six_patch_gold_base_prefers_a_local_miner_without_stealing_gas_workers():
    def worker(tag, x, carrying=False):
        return Record(tag=tag, position=(x, 0), is_carrying_resource=carrying)

    workers = [worker(1, 0), worker(2, 1, True), worker(3, 5), worker(4, 33)]
    assert nearby_miner(workers, {2: 10, 3: 11, 4: 11}, (0, 0)).tag == 3
    assert nearby_miner(workers, {2: 10, 4: 11}, (0, 0)).tag == 2
    assert nearby_miner(workers, {4: 11}, (0, 0)) is None


def test_expansion_blockers_use_the_footprint_and_the_current_visible_contents():
    def ore(x, y, amount, visible=True, kind="MINERALFIELD450"):
        return Record(
            position=(x, y), type_id=Record(name=kind), is_visible=visible, mineral_contents=amount
        )

    fog = ore(108, 135.5, 0, False)
    small = ore(109, 134.5, 5)
    full = ore(110, 135.5, 450)
    edge = ore(112, 134.5, 5)
    seam = ore(109, 137.5, 10)
    line = ore(115, 134.5, 5)
    fields = [fog, small, full, edge, seam, line, ore(108, 135.5, 0)]
    assert list(blocking_minerals((108.5, 134.5), fields)) == [fog, small]


def test_supply_recovery_preserves_imminent_construction_with_bounded_wait():
    robo = Record(op="build", start=5300, started=None, done=None)
    supply = Record(op="build", index=2, start=6030)
    jobs = [robo, supply]
    assert preserve_build_order(supply, jobs, 5100)
    assert not preserve_build_order(supply, jobs, 4300)
    assert not preserve_build_order(supply, jobs, 5540)
    robo.started = 5310
    assert not preserve_build_order(supply, jobs, 5320)


def test_supply_recovery_pays_only_for_a_long_block_without_an_earlier_expansion():
    supply = Record(op="build", kind="PYLON", end=6600)
    queue = [
        Record(op="train", kind="PROBE", waiting=True, start=5400),
        Record(op="warp", kind="STALKER", waiting=True, start=5600),
        Record(op="train", kind="SENTRY", waiting=True, start=5980),
    ]

    def needs(extra=(), left=0, loop=5500):
        return needs_extra_supply(
            supply, [*queue, *extra, supply], left, loop, lambda k: 1 if k == "PROBE" else 2
        )

    assert needs()
    assert not needs(left=1)
    assert not needs(loop=6100)
    assert not needs([Record(op="build", kind="NEXUS", done=None, end=6100)])
    queue[0].waiting = False
    assert not needs()


def test_only_cyclones_from_the_reactor_patches_require_adaptation():
    plan = {"race": "Terran", "release": "5.0.13.92440", "goals": [{"kind": "CYCLONE"}]}
    assert rules.legacy_cyclones(plan)
    assert rules.legacy_cyclones({**plan, "release": "5.0.12.91115"})
    assert not rules.legacy_cyclones({**plan, "release": PATCH})
    assert not rules.legacy_cyclones({**plan, "goals": [{"kind": "SIEGETANK"}]})


def test_legacy_cyclones_use_a_replay_lab_before_a_swap_or_pay_for_one():
    factory = Record(op="build", tag=12, kind="FACTORY")
    other = Record(op="build", tag=92, kind="FACTORY")
    first = Record(op="train", kind="CYCLONE", start=3450, producer=12, waiting=False)
    lab = Record(op="addon", index=4, kind="FACTORYTECHLAB", start=4000, producer=12)
    lift = Record(op="land", kind="FACTORY", start=4470, producer=12)
    late = Record(op="train", kind="CYCLONE", start=5200, producer=12, waiting=True)
    jobs = [factory, other, first, lab, lift, late]
    assert cyclone_labs(jobs) == ({4: 3450}, {})
    assert keep_cyclone_lab(lift, jobs, 4470)
    assert not keep_cyclone_lab(lift, jobs, 9000)
    late.waiting = False
    assert not keep_cyclone_lab(lift, jobs, 4470)
    lab.kind = "FACTORYREACTOR"
    assert cyclone_labs(jobs) == ({}, {})
    lab.start = 5000
    assert cyclone_labs(jobs) == ({}, {12: 3450})


def test_extra_capacity_only_for_a_single_committed_or_overloaded_old_factory():
    def job(kind, start, op="train", tag=0, producer=10, site=(27, 24)):
        return Record(
            kind=kind, start=round(22.4 * start), op=op, producer=producer, tag=tag, site=site
        )

    f = job("FACTORY", 128, "build", tag=10)
    reactor = job("BARRACKSREACTOR", 155, "addon", producer=9)
    lift = job("FACTORY", 179, "land")
    pair = [job("CYCLONE", 210), job("CYCLONE", 211)]
    assert cyclone_overflow([f, reactor, *pair]) is None
    urgent = [f, reactor, lift, *pair]
    assert cyclone_overflow(urgent) == pair[0].start - round(62 * 22.4)
    assert cyclone_overflow([*urgent, job("FACTORY", 140, "build", tag=11)]) is None
    assert cyclone_overflow([f, *(job("CYCLONE", 190 + i * 18) for i in range(7))]) is not None
    assert cyclone_overflow([f, *(job("CYCLONE", 190 + i * 32) for i in range(7))]) is None
    assert cyclone_overflow([f, job("FACTORYREACTOR", 174, "addon"), *pair]) is not None
    late = job("FACTORYTECHLAB", 275, "addon")
    port_lab = job("STARPORTTECHLAB", 270, "addon", producer=11)
    assert cyclone_overflow([f, *pair, late]) is None
    assert cyclone_overflow([f, *pair, port_lab, late]) is not None
    assert cyclone_overflow([f, pair[0], port_lab, late]) is None
    assert cyclone_overflow([f]) is None


@pytest.mark.parametrize(
    ("tag", "progress", "rush"),
    [(71, 0.9025, False), (71, 0.9, False), (71, 0.899, True), (99, 0.95, True)],
)
def test_supply_checks_the_current_matching_base_before_rushing_a_depot(tag, progress, rush):
    # The progress watchdog updates only after a full percentage point.
    base = schedule.Order(7, "build", "COMMANDCENTER", 1362, 2962, 9, 0, None)
    base.actual, base.started, base.issued, base.progress = 71, 1349, 1300, 0.895
    depot = schedule.Order(31, "build", "SUPPLYDEPOT", 4440, 4920, 10, 0, None)
    result = supply_priority(
        [base, depot],
        "SUPPLYDEPOT",
        0,
        23,
        2793,
        lambda kind: 1,
        bases=[Record(tag=tag, build_progress=progress)],
    )
    assert result == (rush, depot if rush else None)
    assert base.progress == 0.895


def test_incoming_command_center_can_cover_a_partial_supply_block():
    base = Record(
        kind="COMMANDCENTER",
        op="build",
        issued=250,
        started=300,
        end=1990,
        waiting=False,
        done=None,
        progress=0.98,
        actual=71,
    )
    train = Record(kind="MARAUDER", op="train", waiting=True, start=1950)
    depot = Record(kind="SUPPLYDEPOT", op="build", waiting=True, issued=None, done=None)

    def priority(loop):
        return supply_priority([base, train, depot], "SUPPLYDEPOT", 1, 31, loop, lambda k: 2)

    assert priority(1970) == (False, None)
    assert priority(2400) == (True, depot)
    base.progress = 0.88
    depot.start = 3900
    assert priority(1970) == (True, depot)
    assert supply_priority(
        [base, train, depot], "SUPPLYDEPOT", 1, 31, 1970, lambda k: 2, continuation=True
    ) == (False, None)
    depot.start = 2080
    assert supply_priority(
        [base, train, depot], "SUPPLYDEPOT", 1, 31, 1970, lambda k: 2, continuation=True
    ) == (True, depot)
    base.progress = 0.26
    assert priority(1970) == (True, depot)


def test_adjacent_addon_space_is_preserved_when_a_depot_lowers():
    assert (
        rules.footprint_radius("SUPPLYDEPOT") == rules.footprint_radius("SUPPLYDEPOTLOWERED") == 1
    )
    assert rules.footprint_radius("FACTORYREACTOR") == rules.footprint_radius("TECHLAB") == 1
    assert (
        rules.footprint_radius("COMMANDCENTER") == rules.footprint_radius("ORBITALCOMMAND") == 2.5
    )
    assert rules.footprint_radius("STARPORT") == 1.5


def test_one_tile_can_serve_a_factory_starport_and_barracks_in_sequence():
    anchor = (55.5, 65.5)
    factory = Record(index=1, kind="FACTORY", op="build", site=anchor, start=100, tag=1)
    reactor = Record(index=2, kind="FACTORYREACTOR", op="addon", site=anchor, start=1100)
    port = Record(index=3, kind="STARPORT", op="land", tag=3, producer=3, site=anchor, start=1400)
    move = Record(
        index=4,
        kind="STARPORT",
        op="land",
        tag=3,
        producer=3,
        site=(55.5, 62.5),
        start=1800,
        started=None,
        done=None,
    )
    rax = Record(index=5, kind="BARRACKS", op="build", tag=4, site=anchor, start=1810)
    order = [factory, reactor, port, move, rax]
    assert requires_pad(factory, order)
    assert not requires_pad(rax, order)
    assert awaiting_lift(rax, order, 1810)
    assert not awaiting_lift(rax, order, 2450)
    move.started = 1820
    assert not awaiting_lift(rax, order, 1820)
    # The exact footprint can be available already. Only defer a relocation,
    # and only briefly while this specific building takes off.
    assert awaiting_lift(rax, order, 1827, relocating=True)
    assert not awaiting_lift(rax, order, 1865, relocating=True)
    move.producer = factory.tag
    assert not awaiting_lift(rax, order, 1827, relocating=True)
    move.producer = port.tag
    move.done = 1826
    assert not awaiting_lift(rax, order, 1827, relocating=True)


def test_a_depot_waits_for_the_corner_of_a_moving_factory():
    depot = Record(kind="SUPPLYDEPOT", site=(139, 118), start=3913)
    factory = Record(position=(140.5, 117.5))
    move = Record(op="land", kind="FACTORY", producer=3, site=(141.5, 122.5), start=3882, done=None)

    def blocked(at=3841):
        return departing_footprint(depot, [move], {3: 103}, {103: factory}, at)

    assert blocked()
    assert not blocked(4400)
    assert not departing_footprint(depot, [move], {3: 103}, {}, 3841)
    factory.position = (141.5, 117.5)
    assert not blocked()
    factory.position = (140.5, 117.5)
    move.site = (139.5, 118.5)
    assert not blocked()
    move.site = (141.5, 122.5)
    move.start = 5000
    assert not blocked()


def test_training_resumes_only_with_the_final_structures_confirmed_in_game():
    base = Record(op="build", started=111, done=None, actual=88)
    work = [Record(done=90), base]
    assert not only_construction_left(117, 118, work)
    assert only_construction_left(118, 118, work)
    assert not only_construction_left(120, 118, [*work, Record(started=None, done=None)])
    base.actual = None
    assert not only_construction_left(120, 118, work)
    base.actual = 88
    for order in ["warp", "morph", "land", "train", "research"]:
        base.op = order
        assert not only_construction_left(121, 118, work)
    base.op = "addon"
    assert only_construction_left(122, 118, work)
    base.done = 125
    assert not only_construction_left(125, 118, work)


def test_egg_or_unobserved_hatchery_keeps_larvae_reserved_for_the_opening():
    job = Record(kind="HATCHERY", done=None, started=None, tag=None)
    assert not only_construction_left(201, 200, [job], zerg=True)
    job.started = 202
    assert not only_construction_left(202, 200, [job], zerg=True)
    job.tag = 72
    assert only_construction_left(203, 200, [job], zerg=True)
    job.kind = "ZERGLING"
    assert not only_construction_left(204, 200, [job], zerg=True)


def test_proxy_probe_warps_the_beacon_and_remote_gas_without_a_second_crossing():
    nexus = Record(op="build", start=3349, site=(30.5, 118.5))
    probe = Record(op="train")
    beacon = Record(index=3, op="build", start=4135, site=(20.5, 120.5))
    gas = Record(index=4, op="build", start=5358, site=(25.5, 124.5))
    jobs = [nexus, probe, beacon, gas]
    assert probe_predecessor(beacon, jobs, remote=True) is nexus
    assert probe_predecessor(gas, jobs, remote=True) is beacon
    assert probe_predecessor(beacon, jobs, remote=False) is None
    assert probe_predecessor(gas, jobs, remote=False) is None
    gas.start += 224
    assert probe_predecessor(gas, jobs, remote=True) is None


def test_readiness_uses_first_gateway_squad_only_without_a_recorded_order():
    plan = {"goals": [{"kind": "ADEPT", "count": 1, "end": n} for n in (55, 33, 72, 74, 88)]}
    move = {"action": "gateway"}
    assert measure.launch_reference(plan, move, 88) == 74
    assert measure.launch_reference(plan, {"action": "oracle"}, 88) == 88
    plan["move"] = {"loop": 93}
    assert measure.launch_reference(plan, move, 88) == 93


def test_scheduled_raid_lost_before_it_launches_needs_proof_of_every_loss():
    events = [{"event": "product", "tag": 0x100000007, "kind": "BANSHEE"}]
    losses = [{"kind": "BANSHEE", "tag": 7, "loop": 208}]
    ref = {"intent": "banshee", "loop": 218}
    args = (events, losses, [], [], 180, {"passed": False}, True, ref)
    assert measure.disrupted(*args)
    losses[0]["loop"] = 221
    assert not measure.disrupted(*args)
    losses[0]["loop"] = 208
    events.append({"event": "product", "tag": 8, "kind": "BANSHEE"})
    assert not measure.disrupted(*args)


def test_immediate_denials_must_repeat_on_one_worker_and_one_building_site():
    sites = RejectedSites()
    tile = (56.5, 65.5)
    for loop in (26, 26, 300, 304):
        assert not sites.failed(loop, 1, "BARRACKS", tile)
    assert not sites.failed(308, 2, "BARRACKS", tile)
    assert not sites.failed(308, 1, "FACTORY", tile)
    assert not sites.failed(308, 1, "BARRACKS", (57.5, 65.5))
    assert sites.failed(308, 1, "BARRACKS", tile)
    assert sites.blocked(309, "BARRACKS", tile)
    assert not sites.blocked(309, "FACTORY", tile)
    assert not sites.blocked(309, "BARRACKS", (57.5, 65.5))
    assert not sites.blocked(308 + round(45 * 22.4), "BARRACKS", tile)
    for step in (360, 364, 368):
        sites.failed(step, 3, "REFINERY", tile, gas=True)
    assert sites.blocked(432, "REFINERY", tile)
    assert not sites.blocked(610, "REFINERY", tile)


def test_warp_checks_previous_ground_units_and_keeps_replay_radius():
    site = (117.5, 115.5)
    close, edge, far = (118.5, 115.5), (120.5, 115.5), (120.5, 116.5)
    occupied = Record(position=site, radius=0.5, is_flying=False)
    floating = Record(position=edge, radius=1, is_flying=True)
    points = [site, close, edge, far]
    assert warp_tiles(site, points, [occupied, floating]) == [edge]
    assert warp_tiles(site, points, [floating]) == points[:3]


def test_mirror_orientation_swaps_clients_only_before_commands():
    def side(pid, x):
        own = Record(owner=pid, pos=Record(x=x, y=21))
        obs = Record(game_loop=12, raw_data=Record(units=[own]))
        client = Record(player=pid, observe=lambda: Record(observation=obs))
        return Record(game=client, loop=12, orders=0)

    sides = [side(1, 16), side(2, 106)]
    plan = {"origin": (16, 21), "other": (106, 21), "race": "Protoss", "against": "Protoss"}
    assert initial_orientation(sides, {**plan, "against": "Zerg"}) == "original"
    assert [s.game.player for s in sides] == [1, 2]
    with pytest.raises(RuntimeError, match="disagree"):
        initial_orientation([side(1, 16), side(2, 16)], plan)
    seat_mirror(sides, plan, "opposite")
    assert [s.game.player for s in sides] == [2, 1]
    assert initial_orientation(sides, plan) == "opposite"
    with pytest.raises(ValueError):
        seat_mirror(sides, {**plan, "against": "Zerg"}, "original")
    sides[0].orders = 1
    with pytest.raises(RuntimeError):
        seat_mirror(sides, plan, "original")


@pytest.mark.parametrize(("failures", "code", "tries"), [(1, 5, 2), (9, 32, 5), (1, 19, 1)])
def test_windows_checkpoint_replace_is_bounded_and_keeps_old_data(
    tmp_path, monkeypatch, failures, code, tries
):
    dest = tmp_path / "clock.json"
    dest.write_bytes(b"old")
    replace = type(dest).replace
    attempts = []

    def held(path, target):
        attempts.append(path.read_bytes())
        assert target.read_bytes() == b"old"
        if len(attempts) <= failures:
            error = PermissionError()
            error.winerror = code
            raise error
        return replace(path, target)

    monkeypatch.setattr(type(dest), "replace", held)
    monkeypatch.setattr(tickets, "sleep", lambda delay: None)
    if failures >= tries:
        with pytest.raises(PermissionError):
            tickets.atomic(dest, b"new")
        assert dest.read_bytes() == b"old"
    else:
        tickets.atomic(dest, b"new")
        assert dest.read_bytes() == b"new"
    assert attempts == [b"new"] * tries
    assert list(tmp_path.iterdir()) == [dest]


def test_private_join_requires_equal_first_steps_for_playable_recordings():
    assert stable_join([[0, 0], [5, 5], [9, 9]])
    assert not stable_join([])
    assert not stable_join([[0, 0], [5, 6], [10, 10], [14, 14]])
    assert not stable_join([[0, 0], [7, 5], [11, 11], [15, 15]])
    assert not stable_join([[0, 0], [5, 7], [11, 11], [15, 15]])


def test_paired_trial_always_advances_to_one_shared_loop():
    sides = [Record(loop=n, last=600, step=4) for n in (1, 3)]
    synchronize(sides)
    assert [s.loop + s.stride for s in sides] == [7, 7]
    for s in sides:
        s.loop = 598
    synchronize(sides)
    assert [s.stride for s in sides] == [2, 2]
    sides[0].loop = 19
    with pytest.raises(RuntimeError, match="diverged"):
        synchronize(sides)


def test_queenbot_only_diverts_spare_larvae_and_never_asks_for_a_nest():
    extra = {
        "workers": 50,
        "minerals": 351,
        "gas": 125,
        "supply": 5,
        "larvae": 3,
        "lings": 6,
        "banes": 0,
        "nest": False,
    }
    assert reinforcements(**extra) == "ZERGLING"
    for k, v in (("workers", 25), ("minerals", 340), ("supply", 3), ("larvae", 1), ("lings", 40)):
        assert reinforcements(**{**extra, k: v}) is None
    extra.update(nest=True)
    assert reinforcements(**extra) == "BANELING"
    assert reinforcements(**{**extra, "minerals": 175, "gas": 75, "larvae": 0}) == "BANELING"
    assert reinforcements(**{**extra, "minerals": 160}) is None
    assert reinforcements(**{**extra, "banes": 3}) == "ZERGLING"
    assert reinforcements(**{**extra, "gas": 40}) == "ZERGLING"


def test_adjacent_barracks_cannot_claim_each_others_marines():
    def marine(tag, at, index):
        return Record(op="train", actor=tag, start=at, issued=at, end=at + 400, index=index)

    left = marine(11, 5621, 42)
    right = marine(22, 5641, 43)
    orders = [left, right]
    # On Ley Lines a Marine exited nearer the other Barracks, whose order
    # still had 20 loops to run. Retrying it delayed its Reactor a full cycle.
    assert product_priority(left, orders, 6025, 0, 3) < product_priority(right, orders, 6025, 1, 2)
    fresh = marine(11, 6025, 48)
    orders = [right, fresh]
    assert product_priority(right, orders, 6045, 0, 3) < product_priority(fresh, orders, 6045, 0, 2)
    twin = marine(22, 5645, 44)
    orders = [right, twin, left]
    assert product_priority(right, orders, 6045, 1, 3) < product_priority(left, orders, 6045, 1, 2)


def test_spare_barracks_keeps_a_tech_lab_slot_free_during_reactor_backlog():
    marine = Record(op="train", producer=10, start=3890, end=4290)
    lab = Record(op="addon", producer=20, start=4025, waiting=True, started=None, done=None)
    starport = Record(op="build", index=3, start=4280)
    orders = [marine, lab, starport]
    link = {10: 110, 20: 120}
    assert not reserved_producer(marine, orders, link, 110, 3960)
    assert reserved_producer(marine, orders, link, 120, 3960)
    assert awaiting_construction(starport, orders, 4220)
    assert not awaiting_construction(starport, orders, 4600)
    lab.started = 4060
    lab.waiting = False
    assert not reserved_producer(marine, orders, link, 120, 4200)
    assert not awaiting_construction(starport, orders, 4220)


@pytest.mark.parametrize("kind", ["COMMANDCENTER", "NEXUS"])
def test_rebuild_releases_only_a_lost_bases_own_reservation(kind):
    site = (50.5, 65.5)
    earlier = schedule.Order(1, "build", kind, 100, 1700, 10, 0, site)
    rebuild = schedule.Order(2, "build", kind, 2500, 4100, 36, 0, site)
    assert not schedule.replaces_lost_base(rebuild, earlier, {})
    earlier.actual = 801
    assert not schedule.replaces_lost_base(rebuild, earlier, {})
    earlier.done = 1680
    assert not schedule.replaces_lost_base(rebuild, earlier, {801: object()})
    assert schedule.replaces_lost_base(rebuild, earlier, {10: object()})
    assert not schedule.replaces_lost_base(earlier, rebuild, {})
    rebuild.site = (55.5, 65.5)
    assert not schedule.replaces_lost_base(rebuild, earlier, {})
    rebuild.site = site
    rebuild.op = "land"
    assert not schedule.replaces_lost_base(rebuild, earlier, {})


def test_temporary_cc_can_use_space_before_a_later_barracks_and_lab():
    base = Record(op="build", tag=20, start=900, issued=None)
    lift = Record(op="land", producer=20, start=3400, started=None)
    rax = Record(op="build", tag=70, start=3800, issued=None)
    lifts = first_lifts([base, lift, rax, Record(op="land", producer=20, start=4700)])
    assert independent_sites(base, rax, lifts) and independent_sites(rax, base, lifts)
    rax.issued = 3800
    assert not independent_sites(rax, base, lifts)
    lift.started = 3450
    assert independent_sites(base, rax, lifts)
    rax.start = 3100
    assert not independent_sites(base, rax, lifts)


def test_roaches_can_group_on_both_sides_of_the_natural_hatchery():
    wave = FirstWave([Record(kind="ROACH", done=1, tag=i) for i in range(8)])
    group = [
        Record(
            tag=i, type_id=Record(name="ROACH"), is_ready=True, position=pos, health_percentage=1
        )
        for i, pos in enumerate(
            [
                (38.4, 67.3),
                (42.7, 71.5),
                (36.1, 67.4),
                (37.4, 66.6),
                (39.1, 66.8),
                (37.7, 68.2),
                (37.0, 67.5),
                (38.3, 66.3),
            ]
        )
    ]
    assert wave.launch(2, group)
    wave.advance(3, group, False)
    assert wave.phase == "rally"
    wave.advance(445, group, False)
    assert wave.phase == "push"
    wave.advance(467, group, True)
    assert wave.phase == "return"


def event(frame, name, tag, kind="", pid=1, **kwargs):
    return Record(
        frame=frame, name=name, unit_id=tag, unit_type_name=kind, control_pid=pid, **kwargs
    )


def game(left="Terran", right="Protoss", workers=(12, 12)):
    players = [
        Record(pid=n, team_id=n, name=chr(64 + n), play_race=r)
        for n, r in enumerate((left, right), 1)
    ]
    events = []
    for p, n in zip(players, workers, strict=True):
        worker, base, *extra = tracker.STARTS[p.play_race]
        xy = (20, 30) if p.pid == 1 else (120, 130)
        for i, k in enumerate([base] + [worker] * n + extra):
            events.append(event(0, "UnitBornEvent", 100 * p.pid + i, k, p.pid, location=xy))
    return Record(
        speed="Faster",
        release_string=PATCH,
        players=players,
        tracker_events=events,
        map_hash=ARENA,
        map_name="Example",
        game_events=[],
        frames=18000,
    )


def test_localized_mirror_uses_only_the_original_slots_placement_commands():
    replay = game("Zerg", "Zerg")
    for player in replay.players:
        player.play_race = "Зерги"
    replay.tracker_events.extend(
        [
            event(785, "UnitInitEvent", 220, "SpawningPool", pid=2, location=(117, 129)),
            event(1800, "UnitDoneEvent", 220, pid=2),
        ]
    )
    command = Record(
        frame=777,
        name="TargetPointCommandEvent",
        player=replay.players[0],
        ability_name="BuildSpawningPool",
        location=(117.5, 129.5),
    )
    replay.game_events.append(command)
    with pytest.raises(ValueError, match="No matching placement"):
        queenbot_replay.compile_opening(replay, 100, pid=2)
    command.player = replay.players[1]
    plan = queenbot_replay.compile_opening(replay, 100, pid=2)
    assert [g["kind"] for g in plan["goals"]] == ["SPAWNINGPOOL"]
    assert replay.players[1].play_race == "Зерги"


@pytest.mark.parametrize("release", ["5.0.17.98745", "5.0.15.96592"])
def test_computer_foundation_requires_its_completion_and_verified_starts(release):
    replay = game("Terran", "Zerg")
    replay.release_string = release
    replay.tracker_events.extend(
        [
            event(785, "UnitInitEvent", 220, "SpawningPool", pid=2, location=(117, 129)),
            event(920, "UnitInitEvent", 221, "Extractor", pid=2, location=(111, 121)),
            event(1800, "UnitDoneEvent", 220, pid=2),
        ]
    )
    with pytest.raises(ValueError, match="No matching placement"):
        queenbot_replay.compile_opening(replay, 100, pid=2)
    replay.players[1].is_human = False
    plan = queenbot_replay.compile_opening(replay, 100, pid=2)
    assert [(g["kind"], g["site"]) for g in plan["goals"]] == [("SPAWNINGPOOL", (117.5, 129.5))]
    replay.tracker_events.pop(1)
    with pytest.raises(ValueError, match="12-worker"):
        queenbot_replay.compile_opening(replay, 100, pid=2)


def test_three_spawn_map_explains_the_replay_bot_limit():
    from companion.opponents.layout import layout as resolve_layout

    objects = [{"Type": "StartLoc", "Position": p} for p in ("30,40", "50,60", "20,10")]
    with pytest.raises(ValueError, match="3 starting positions.*two-start map"):
        resolve_layout({"origin": (30, 40)}, objects)


def layout(opening, data):
    assert tickets.digest(data) == opening["map_sha256"]
    return {
        "other": (120.5, 130.5) if opening["origin"][0] < 30 else (20.5, 30.5),
        "swap": False,
        "opposite_gas": [],
        "resource_match": (10, 10),
    }


def sample(monkeypatch, second="Protoss"):
    g = game(right=second)
    g.tracker_events.extend(
        [
            event(280, "UnitBornEvent", 501, "SCV", producer_id=100),
            event(
                300,
                "UnitBornEvent",
                502,
                "SCV" if second == "Terran" else "Probe",
                2,
                producer_id=200,
            ),
            event(400, "UnitInitEvent", 601, "SupplyDepot", location=(34, 36)),
            event(
                450,
                "UnitInitEvent",
                602,
                "SupplyDepot" if second == "Terran" else "Pylon",
                2,
                location=(110, 110),
            ),
            event(550, "UnitInitEvent", 603, "Barracks", location=(35, 39)),
            event(680, "UnitDoneEvent", 601),
            event(710, "UnitDoneEvent", 602),
            event(800, "UnitDoneEvent", 603),
            event(900, "UnitInitEvent", 604, "BarracksReactor", location=(38, 39)),
            event(1100, "UnitDoneEvent", 604),
            event(1330, "UnitBornEvent", 605, "Marine", producer_id=603),
        ]
    )
    monkeypatch.setattr(compiler, "map_layout", layout)
    return g


@pytest.mark.parametrize(
    "left,right",
    [
        ("Terran", "Terran"),
        ("Protoss", "Zerg"),
        ("Zerg", "Zerg"),
        ("Protoss", "Protoss"),
        ("Zerg", "Terran"),
        ("Terran", "Protoss"),
    ],
)
def test_both_starting_economies_are_required_even_in_mirrors(left, right):
    assert list(tracker.participants(game(left, right))) == [1, 2]
    for counts in ((8, 12), (12, 8), (12, 0), (13, 12)):
        with pytest.raises(ValueError, match="12-worker"):
            tracker.participants(game(left, right, counts))
    g = game(left, right)
    g.tracker_events.append(event(0, "UnitBornEvent", 800, "Drone", 2))
    with pytest.raises(ValueError, match="12-worker"):
        tracker.participants(g)


@pytest.mark.parametrize("tag", [None, 0, 100, 201])
def test_start_requires_known_and_distinct_worker_ids_across_both_sides(tag):
    replay = game("Zerg", "Terran")
    replay.tracker_events[1].unit_id = tag
    with pytest.raises(ValueError, match="12-worker"):
        tracker.participants(replay)
    assert not queenbot_replay.standard_start(replay, replay.players[0])


def test_dont_take_an_unknown_start_a_missing_team_or_a_late_worker():
    g = game("Zerg", workers=(11, 12))
    g.tracker_events.append(event(1, "UnitBornEvent", 800, "Drone"))
    with pytest.raises(ValueError, match="12-worker"):
        tracker.participants(g)
    g = game()
    g.players[1].team_id = None
    with pytest.raises(ValueError, match="1v1"):
        tracker.participants(g)
    g = game()
    g.tracker_events = []
    with pytest.raises(ValueError, match="12-worker"):
        tracker.participants(g)


def test_tracker_counts_morph_and_warp_once_excludes_hallucination():
    g = game("Zerg", "Protoss")
    g.tracker_events.extend(
        [
            event(20, "UnitBornEvent", 800, "Roach"),
            event(30, "UnitTypeChangeEvent", 800, "RavagerCocoon"),
            event(40, "UnitTypeChangeEvent", 800, "Ravager"),
            event(45, "UnitBornEvent", 810, "Sentry", 2),
            event(46, "UnitBornEvent", 811, "Phoenix", 2, producer_id=810),
            event(48, "UnitInitEvent", 812, "Stalker", 2),
            event(49, "UnitInitEvent", 813, "Zealot", 2),
            event(52, "UnitDoneEvent", 812),
            event(53, "UnitTypeChangeEvent", 812, "Stalker"),
            event(tracker.LIMIT + 1, "UnitBornEvent", 814, "Immortal", 2),
        ]
    )
    assert list(tracker.products(g)) == [
        (20, 1, "ROACH", 800),
        (40, 1, "RAVAGER", 800),
        (45, 2, "SENTRY", 810),
        (52, 2, "STALKER", 812),
    ]
    done, *_ = measure.history(g.tracker_events, 2, "Protoss")
    assert ("PHOENIX", 811) not in done
    assert done["SENTRY", 810] == [45]
    assert done["STALKER", 812][0] == 52


def test_replay_side_controls_own_goals_and_addon_pad(monkeypatch):
    g = sample(monkeypatch)
    a = compiler.compile_player(g, ORIGIN, 1, 80, MAP)
    b = compiler.compile_player(g, ORIGIN, 2, 80, MAP)
    assert a["player"] == "A" and b["opponent"] == "A"
    assert [j["kind"] for j in a["goals"]] == [
        "SCV",
        "SUPPLYDEPOT",
        "BARRACKS",
        "BARRACKSREACTOR",
        "MARINE",
    ]
    assert [j["kind"] for j in b["goals"]] == ["PROBE", "PYLON"]
    reactor = a["goals"][3]
    assert (
        reactor["op"] == "addon" and reactor["producer"] == 603 and reactor["site"] == (35.5, 39.5)
    )
    assert rules.facing(a, a["other"])[3]["site"] == (105.5, 121.5)
    assert a["goals"][3]["site"] == reactor["site"]
    for pid, sec in ((1, 451), (1, 0), (3, 60)):
        with pytest.raises(ValueError):
            compiler.compile_player(g, ORIGIN, pid, sec, MAP)
    g.release_string = "unknown"
    with pytest.raises(ValueError, match="patch"):
        compiler.compile_player(g, ORIGIN, 2, 60, MAP)


def test_compiler_skips_unfinished_construction_and_sentry_birth(monkeypatch):
    g = sample(monkeypatch)
    g.tracker_events.extend(
        [
            event(1400, "UnitInitEvent", 701, "Gateway", 2, location=(118, 115)),
            event(1410, "UnitInitEvent", 702, "Pylon", 2, location=(116, 125)),
            event(1580, "UnitDoneEvent", 701),
            event(2130, "UnitBornEvent", 703, "Sentry", 2, producer_id=701),
            event(2150, "UnitBornEvent", 704, "Phoenix", 2, producer_id=703),
            event(2400, "UnitInitEvent", 705, "Stalker", 2, location=(114, 112)),
            event(2430, "UnitDoneEvent", 705),
        ]
    )
    plan = compiler.compile_player(g, ORIGIN, 2, 110, MAP)
    assert plan["excluded"] == {"PYLON": 1, "PHOENIX": 1}
    assert [j["kind"] for j in plan["goals"]][-2:] == ["SENTRY", "STALKER"]
    assert plan["goals"][-1]["op"] == "warp"


def test_replay_classification_and_signed_layout_are_player_specific():
    opening = {
        "origin": (20.5, 30.5),
        "other": (120.5, 130.5),
        "swap": True,
        "signs": (1, -1),
        "opposite_gas": [((24.5, 33.5), (123.5, 126.5))],
        "goals": [],
    }
    assert rules.point_for(opening, opening["other"], (26.5, 38.5), "PYLON") == (128.5, 124.5)
    assert rules.point_for(opening, opening["other"], (24.5, 33.5), "ASSIMILATOR") == (123.5, 126.5)
    with pytest.raises(ValueError, match="spawn"):
        rules.point_for(opening, (44, 55), (2, 3), "GATEWAY")
    for race, kinds, style in (
        ("Protoss", ["ORACLE"], "Harass"),
        ("Terran", ["WIDOWMINE", "MEDIVAC"], "Harass"),
        ("Terran", ["STIMPACK"], "Timing"),
        ("Zerg", ["ROACH"] * 3, "Pressure"),
        ("Protoss", ["NEXUS", "NEXUS"], "Eco"),
        ("Protoss", ["PYLON", "GATEWAY"], "Standard"),
    ):
        opening["goals"] = [{"kind": k, "start": 560, "site": (29, 31)} for k in kinds]
        assert compiler.classify(opening, race) == style
    opening["goals"][-1]["site"] = (115, 124)
    assert compiler.classify(opening, "Protoss") == "Proxy"


def test_source_availability_checks_packs_once_and_refreshes_individual_files(
    tmp_path, monkeypatch
):
    a, b, pack = ("a" * 64, "b" * 64, "c" * 64)
    home = tmp_path / "home"
    library = tmp_path / "library"
    directory = library / "files"
    directory.mkdir(parents=True)
    catalog = tickets.Catalog(home, library, 1)
    monkeypatch.setitem(
        sources.discovery.EVENTS, "pack", Record(archive=True, files={"weekend.zip": pack})
    )
    monkeypatch.setitem(
        sources.discovery.EVENTS, "single", Record(archive=False, files={"one": a, "two": b})
    )
    original = sources.paths
    reads = []

    def paths(catalog, event, origin):
        reads.append((event, origin))
        return original(catalog, event, origin)

    monkeypatch.setattr(sources, "paths", paths)
    stored = library / "sources.json"

    def refresh(event):
        rows = [[event, key, "TvZ", "A", "B", "Arena"] for key in (a, b)]
        stored.write_text(json.dumps(rows))
        return {row.origin: row.available for row in sources.sources(catalog)}

    assert refresh("pack") == {a: False, b: False}
    assert len(reads) == 1
    (directory / pack).touch()
    assert refresh("pack") == {a: True, b: True}
    assert len(reads) == 2
    (directory / b).touch()
    assert refresh("single") == {a: False, b: True}
    assert len(reads) == 4
    assert not home.exists()


def test_pair_preparation_requires_distinct_sides_same_map_and_matchup(monkeypatch):
    pair = sources.Replay(
        sample(monkeypatch), ORIGIN, ((1, "A", "Terran"), (2, "B", "Protoss")), 450
    )
    cases = pairing((pair, pair), None, [90, 90], None, MAP)
    assert [c["race"] for c in cases] == ["Terran", "Protoss"]
    with pytest.raises(ValueError, match="distinct"):
        pairing((pair, pair), [1, 1], [90, 90], None, MAP)
    with pytest.raises(ValueError, match="same exact"):
        pairing((pair, pair), None, [90, 90], None, b"wrong edition")
    second = sources.Replay(
        sample(monkeypatch, "Terran"), "1" * 64, ((1, "A", "Terran"), (2, "B", "Terran")), 450
    )
    with pytest.raises(ValueError, match="matchup"):
        pairing((pair, second), [1, 2], [90, 90], None, MAP)


def test_identity_and_prepare_are_side_map_and_version_specific(monkeypatch, tmp_path):
    g = sample(monkeypatch, "Terran")
    catalog = tickets.Catalog(tmp_path / "profile", tmp_path / "local", 99)
    loaded = sources.Replay(g, ORIGIN, ((1, "A", "Terran"), (2, "B", "Terran")), 450)
    supplied = tmp_path / "test.SC2Map"
    supplied.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="edition"):
        sources.prepare(catalog, loaded, 1, 90, supplied)
    supplied.write_bytes(MAP)
    t = sources.prepare(catalog, loaded, 1, 90, supplied)
    other = sources.prepare(catalog, loaded, 2, 90)
    short = sources.prepare(catalog, loaded, 1, 60)
    assert len({t.key, other.key, short.key}) == 3
    assert t.status == other.status == "Experimental"
    assert t.key != tickets.identity(ORIGIN, 1, "f" * 64, 2016)
    assert t.key != tickets.identity(ORIGIN, 1, ARENA, 2016, rules.VERSION + 1)
    assert catalog.resolve(t)[1] == MAP
    assert not catalog.library.exists()
    monkeypatch.setattr(sources, "compile_player", lambda *a: pytest.fail("recompiled"))
    assert sources.prepare(catalog, loaded, 1, 90) == t
    assert sources.prepare(catalog, loaded, 2, 90) == other
    cached = catalog.cache / "maps" / (ARENA + ".s2ma")
    cached.write_bytes(b"damaged")
    assert sources.prepare(catalog, loaded, 1, 90, supplied) == t
    assert cached.read_bytes() == catalog.resolve(t)[1] == MAP
    with pytest.raises(ValueError):
        sources.prepare(catalog, loaded, 3, 100)
    with pytest.raises(ValueError):
        catalog.read(catalog.cache, "../invalid")


def test_unsupported_product_only_offers_a_confirmed_earlier_cutoff(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    replay.tracker_events.append(event(2240, "UnitBornEvent", 611, "Thor"))
    loaded = sources.Replay(replay, ORIGIN, ((1, "A", "Terran"), (2, "B", "Protoss")), 450)
    catalog = tickets.Catalog(tmp_path / "profile", tmp_path / "private", 99)
    monkeypatch.setattr(catalog, "map_data", lambda *_: MAP)
    with pytest.raises(sources.ShorterOpening, match="THOR") as exc:
        sources.prepare(catalog, loaded, 1, 200)
    assert exc.value.seconds == 99 and not catalog.cache.exists()
    assert sources.prepare(catalog, loaded, 1, 99).duration == 99
    with pytest.raises(ValueError, match="No compatible") as early:
        sources.prepare(catalog, loaded, 1, 1)
    assert not isinstance(early.value, sources.ShorterOpening)


def test_ticket_validation_can_offer_an_earlier_opening_before_saving(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    loaded = sources.Replay(replay, ORIGIN, ((1, "A", "Terran"), (2, "B", "Protoss")), 450)
    catalog = tickets.Catalog(tmp_path / "profile", tmp_path / "private", 99)
    monkeypatch.setattr(catalog, "map_data", lambda *_: MAP)

    def candidate(game, digest, pid, seconds, data):
        plan = compiler.compile_player(game, digest, pid, seconds, data)
        if seconds >= 100:
            plan["move"] = {"intent": "invalid"}
        return plan

    monkeypatch.setattr(sources, "compile_player", candidate)
    with pytest.raises(sources.ShorterOpening, match="movement") as exc:
        sources.prepare(catalog, loaded, 1, 200)
    assert exc.value.seconds == 99 and not catalog.cache.exists()
    assert sources.prepare(catalog, loaded, 1, 99).duration == 99


def test_retested_card_archives_the_previous_plan_and_evidence(monkeypatch, tmp_path):
    plan = compiler.compile_player(sample(monkeypatch), ORIGIN, 1, 90, MAP)
    old = {"status": "Historical", "recording": tickets.digest(b"old")}
    key = tickets.save(tmp_path, plan, MAP, evidence=old)
    card = tmp_path / "tickets" / (key + ".json")
    previous = card.read_bytes()
    tickets.save(tmp_path, plan, MAP, evidence=old)
    assert not (tmp_path / "history").exists()
    later = {**old, "recording": tickets.digest(b"new")}
    tickets.save(tmp_path, plan, MAP, evidence=later)
    archived = tmp_path / "history" / (tickets.digest(previous) + ".json")
    assert archived.read_bytes() == previous
    assert json.loads(card.read_bytes())["evidence"] == later
    assert list((tmp_path / "tickets").iterdir()) == [card]


def test_only_test_library_can_prove_verified_and_checksum_changes_expire_it(monkeypatch, tmp_path):
    version = tickets.digest(b"tested controller and worker runtime")
    monkeypatch.setattr(tickets.controller, "current", lambda: version)
    plan = compiler.compile_player(sample(monkeypatch), ORIGIN, 1, 90, MAP)
    catalog = tickets.Catalog(tmp_path / "profile", tmp_path / "private", 99)
    replay = b"synthetic private evidence"
    peer = b"peer evidence"
    peer_hash = tickets.digest(peer)
    key = tickets.key_for(plan)
    digest = tickets.digest(replay)
    proof = {
        "status": "Passed",
        "controller": version,
        "plan": tickets.digest(tickets.encode(plan)),
        "confirmed": len(plan["goals"]),
        "build": 99,
        "recording": digest,
        "peer": peer_hash,
        "passive": False,
        "placements": 3,
        "max_offset": 1.414,
        "timing": -0.5,
        "within_30s": len(plan["goals"]),
        "largest_delta": 3.2,
    }
    for root in (catalog.cache, catalog.library):
        tickets.save(root, plan, MAP, evidence=proof)
        tickets.atomic(root / "recordings" / (digest + ".SC2Replay"), replay)
    assert catalog.read(catalog.cache, key)[0].status == "Experimental"
    assert catalog.read(catalog.library, key)[0].status == "Experimental"
    peer_path = catalog.library / "recordings" / (peer_hash + ".SC2Replay")
    tickets.atomic(peer_path, peer)
    t, _ = catalog.read(catalog.library, key)
    assert t.status == "Verified" and t.proof == "Paired test"
    count = len(plan["goals"])
    assert t.trial == tickets.Trial(count, 3, 1.414, -0.5, False, count, 3.2)
    assert not t.needs_retest
    for incomplete in (
        dict(proof, placements=1),
        dict(proof, launch_delta=1.0),
        dict(proof, timing=31),
        dict(proof, within_30s=None, largest_delta=None),
    ):
        tickets.save(catalog.library, plan, MAP, evidence=incomplete)
        assert catalog.read(catalog.library, key)[0].status == "Experimental"
    for stale in (
        {k: v for k, v in proof.items() if k != "controller"},
        dict(proof, controller=tickets.digest(b"another worker")),
        dict(proof, status="Historical"),
    ):
        tickets.save(catalog.library, plan, MAP, evidence=stale)
        older, _ = catalog.read(catalog.library, key)
        assert older.status == "Experimental" and older.needs_retest
        assert older.trial == t.trial and older.proof == "Paired test"
        resolved, data = catalog.resolve(older)
        assert tickets.encode(resolved) == tickets.encode(plan) and data == MAP
    tickets.save(catalog.library, plan, MAP, evidence=proof)
    with monkeypatch.context() as context:
        context.setattr(tickets.controller, "current", lambda: None)
        assert catalog.read(catalog.library, key)[0].needs_retest
        with pytest.raises(ValueError, match="changed"):
            catalog.resolve(t)
    assert not catalog.read(catalog.cache, key)[0].trial
    assert tickets.Trial.from_proof({**proof, "max_offset": 3.1}) is None
    assert tickets.Trial.from_proof({**proof, "launch_delta": 32}) is None
    assert tickets.Trial.from_proof({**proof, "launch_delta": 1, "timing": 31}) is None
    assert tickets.Trial.from_proof({**proof, "launch_delta": 10}).delta == 10
    detail = dict(proof, within_30s=len(plan["goals"]) - 1, largest_delta=-36.4)
    assert tickets.Trial.from_proof(detail).largest_delta == -36.4
    notes = dict(detail, status="Historical")
    tickets.save(catalog.library, plan, MAP, evidence=notes)
    prior = catalog.read(catalog.library, key)[0]
    verify.timing_notes(
        catalog.library,
        notes,
        {"goals": [{"step": 2, "delta": -36.4}], "signature": "BARRACKS"},
    )
    decorated = catalog.read(catalog.library, key)[0]
    assert prior == decorated and decorated.status == "Experimental"
    assert decorated.trial.outliers == ((2, "Supply Depot", -36.4),)
    assert decorated.trial.milestone == "Barracks"
    assert not prior.trial.outliers
    for bad in [[[0, -36.4]], [[2, 36.4]], [[2, -36.4], [2, -36.4]], [[2, 2]]]:
        trial.write(
            tickets.timing_path(catalog.library, notes),
            {"steps": bad, "milestone": "BARRACKS"},
        )
        assert not catalog.read(catalog.library, key)[0].trial.outliers
    assert tickets.Trial.from_proof({**detail, "largest_delta": 30}) is None
    assert tickets.Trial.from_proof({**detail, "within_30s": -1}) is None
    assert tickets.Trial.from_proof({**detail, "largest_delta": float("nan")}) is None
    tickets.save(catalog.library, plan, MAP, evidence={**proof, "peer": digest})
    assert catalog.read(catalog.library, key)[0].status == "Experimental"
    tickets.save(catalog.library, plan, MAP, evidence=proof)
    catalog.build = 100
    assert catalog.read(catalog.library, key)[0].status == "Experimental"
    with pytest.raises(ValueError, match="changed"):
        catalog.resolve(t)
    catalog.build = 99
    peer_path.write_bytes(b"modified")
    assert catalog.read(catalog.library, key)[0].status == "Experimental"
    peer_path.write_bytes(peer)
    assert catalog.read(catalog.library, key)[0].status == "Verified"
    (catalog.library / "recordings" / (digest + ".SC2Replay")).write_bytes(b"modified")
    assert catalog.read(catalog.library, key)[0].status == "Experimental"
    tickets.save(catalog.library, {**plan, "custom": True}, MAP, evidence=proof)
    assert catalog.read(catalog.library, key)[0].status == "Custom"
    path = catalog.library / "tickets" / (key + ".json")
    record = json.loads(path.read_bytes())
    record["plan"]["goals"][0]["count"] = 999
    path.write_bytes(tickets.encode(record))
    candidates, errors = catalog.list()
    assert len(errors) == 1 and len(candidates) == 1 and candidates[0].root == catalog.cache
    record["checksum"] = tickets.digest(tickets.encode(record["plan"]))
    path.write_bytes(tickets.encode(record))
    with pytest.raises(ValueError):
        catalog.read(catalog.library, key)


def test_wrong_map_or_malformed_plan_fails_before_client(monkeypatch):
    plan = compiler.compile_player(sample(monkeypatch), ORIGIN, 1, 80, MAP)
    monkeypatch.setattr(replay_match, "installed", lambda: True)
    monkeypatch.setattr(replay_match.queenbot, "PINS", {})
    assert replay_match.ReplayMatch(plan, MAP, False).arena == "Example"
    with pytest.raises(ValueError, match="map"):
        replay_match.ReplayMatch(plan, MAP + b"X")
    for field, value in (("goals", []), ("pid", 0), ("version", -1), ("origin", [0, float("nan")])):
        with pytest.raises(ValueError):
            replay_match.ReplayMatch({**plan, field: value}, MAP)


def test_orders_are_not_evidence_of_a_drop_or_air_raid():
    plan = {"style": "Harass", "origin": (0, 0), "other": (100, 0), "enemy_start": (100, 0)}
    events = [{"event": "wave", "tags": [7, 8], "intent": "drop", "loop": 90}]
    assert not measure.operation(events, plan, [])["passed"]
    events.append(
        {"event": "positions", "loop": 100, "units": [[7, "MEDIVAC", 92, 0, 100, 0, [8]]]}
    )
    assert not measure.operation(events, plan, [])["passed"]
    events.append(
        {"event": "positions", "loop": 120, "units": [[8, "WIDOWMINEBURROWED", 95, 0, 80, 0, []]]}
    )
    assert measure.operation(events, plan, [])["passed"]
    events[0].update(intent="oracle", tags=[9])
    events.append({"event": "positions", "loop": 150, "units": [[9, "ORACLE", 95, 0, 80, 0, []]]})
    assert not measure.operation(events, plan, [])["passed"]
    events[-1]["units"][0][5] = 10
    assert measure.operation(events, plan, [])["passed"]


def test_ground_push_requires_a_group_and_real_penetration_or_contact():
    plan = {"style": "Pressure", "origin": (0, 0), "other": (100, 0), "enemy_start": (100, 0)}
    events = [{"event": "wave", "tags": [1, 2, 3], "intent": "hellions", "loop": 90}]
    units = [[1, "HELLION", 53, 0, 90, 0, []], [2, "HELLION", 54, 0, 90, 0, []]]
    events.append({"event": "positions", "loop": 110, "units": units})
    assert not measure.operation(events, plan, [])["passed"]
    units[0][5] = 6
    assert measure.operation(events, plan, [])["passed"]
    units[0][5] = 0
    units[1][2] = 80
    assert measure.operation(events, plan, [])["passed"]
    units.pop(0)
    assert not measure.operation(events, plan, [])["passed"]


def test_medivacs_can_fly_around_the_center_from_either_spawn():
    def inside(p):
        return all(0 <= v < 160 for v in p)

    def walkable(p):
        return p[1] > 28

    for home, target in [((20, 35), (120, 35)), ((120, 35), (20, 35))]:
        routes = list(transport_routes(home, target, inside, walkable))
        assert routes
        for via, site in routes:
            assert via[1] >= 50
            assert abs(site[0] - target[0]) <= 30
            assert inside(via) and inside(site) and walkable(site)
    assert not list(transport_routes(home, target, inside, lambda p: False))


def test_drop_path_query_avoids_occupied_town_hall_and_terrain():
    for home in ((20, 50), (100, 50)):
        exits = list(landing_exits((60, 50), home, lambda p: p[1] > 45))
        assert len(exits) == 3
        assert all(abs(x - 60) > 3 and y > 45 for x, y in exits)
        assert abs(home[0] - exits[0][0]) == 33
    assert not list(landing_exits((60, 50), home, lambda p: False))


def test_double_drop_requires_distinct_recent_marines_and_both_selected_medivacs():
    def unit(n, name="Marine", owner=1):
        return Record(
            id=n, owner=Record(pid=owner), type_history={20: Record(name=name)}, died_at=None
        )

    ships = [unit(50, "Medivac"), unit(51, "Medivac")]
    troops = [unit(i) for i in range(16)] + [unit(90, owner=2), unit(91, "Reaper")]
    boarding = {}
    plan = {"MARINE": 18}
    event = Record(target=ships[0], frame=100, ability_name="RightClick")
    moves.marine_load(event, troops, 1, boarding)
    assert len(boarding[50]) == 16
    assert moves.double_drop(boarding, ships, 140, plan) is None
    event.target = ships[1]
    moves.marine_load(event, troops[:8], 1, boarding)
    crew = moves.double_drop(boarding, ships, 140, plan)
    assert crew == {"kind": "MARINE", "count": 16}
    assert moves.double_drop(boarding, ships, 140, {"MARINE": 12})["count"] == 12
    assert moves.double_drop(boarding, ships[:1], 140, plan) is None
    assert moves.double_drop(boarding, ships, 600, plan) is None
    assert moves.dispatch_time({"move": {"intent": "bio", "payload": crew, "loop": 6500}}) == 6231


def test_stim_drop_needs_two_loaded_medivacs_crossing_unloaded_troops_and_stim():
    plan = {
        "style": "Timing",
        "goals": [{"kind": "MEDIVAC"}, {"kind": "STIMPACK"}],
        "origin": (0, 0),
        "other": (100, 0),
        "enemy_start": (100, 0),
        "move": {"intent": "bio", "payload": {"kind": "MARINE", "count": 12}},
    }
    ships = [
        [1, "MEDIVAC", 62, 0, 100, 0, list(range(3, 9))],
        [2, "MEDIVAC", 62, 0, 100, 0, list(range(9, 15))],
    ]
    troops = [[i, "MARINE", 65, 0, 40, 4, []] for i in range(3, 15)]
    events = [
        {"event": "wave", "tags": list(range(1, 15)), "intent": "bio", "loop": 50},
        {"event": "cargo", "tag": 1, "loop": 110},
        {"event": "positions", "loop": 275, "units": ships},
        {"event": "positions", "loop": 310, "units": troops},
    ]
    assert not measure.operation(events, plan, [])["passed"]
    events.append({"event": "effect", "loop": 350, "tag": 3, "kind": "stim"})
    assert measure.operation(events, plan, [])["passed"]
    ships[0][2] = 15
    assert not measure.operation(events, plan, [])["passed"]
    ships[0][2] = 62
    troops.pop()
    assert not measure.operation(events, plan, [])["passed"]


def test_prism_requires_the_boarded_group_to_disembark_near_the_enemy():
    plan = {
        "style": "Timing",
        "goals": [{"kind": "WARPPRISM"}, {"kind": "IMMORTAL"}],
        "origin": (0, 0),
        "other": (100, 0),
        "enemy_start": (100, 0),
        "move": {"payload": {"kind": "ADEPT", "count": 2}},
    }
    units = [[1, "WARPPRISM", 6, 0, 100, 0, [2, 3]]]
    arrivals = [[2, "ADEPT", 85, 0, 100, 0, []]]
    events = [
        {"event": "wave", "tags": [1, 2, 3], "intent": "immortal", "loop": 90},
        {"event": "cargo", "tag": 1, "loop": 110},
        {"event": "positions", "loop": 125, "units": units},
        {"event": "positions", "loop": 500, "units": arrivals},
    ]
    assert not measure.operation(events, plan, [])["passed"]
    arrivals.append([3, "ADEPT", 60, 0, 100, 0, []])
    assert not measure.operation(events, plan, [])["passed"]
    arrivals[1][2] = 87
    assert measure.operation(events, plan, [])["passed"]
    units[0][-1] = []
    assert not measure.operation(events, plan, [])["passed"]


def test_raid_counts_a_worker_kill_at_an_expansion_during_the_wave_only():
    plan = {"style": "Harass", "origin": (0, 0), "other": (100, 0), "enemy_start": (100, 0)}
    events = [
        {"event": "wave", "tags": [7], "intent": "banshee", "loop": 90},
        {"event": "positions", "loop": 120, "units": [[7, "BANSHEE", 71, 0, 100, 10, []]]},
    ]
    strikes = [{"loop": 130, "actor": 7, "kind": "SCV", "site": (72, 1)}]
    sites = measure.economy_sites(
        [
            event(50, "UnitInitEvent", 108, "CommandCenter", 2, location=(74, 2)),
            event(500, "UnitDiedEvent", 108),
        ],
        2,
    )
    assert measure.operation(events, plan, strikes, sites)["workers"] == 1
    assert measure.operation(events, plan, strikes, sites)["passed"]
    strikes[0]["loop"] = 550
    assert not measure.operation(events, plan, strikes, sites)["passed"]
    strikes[0]["loop"] = 3490
    assert not measure.operation(events, plan, strikes, [(0, 5000, (74, 2))])["passed"]


def test_loss_must_be_related_to_the_failure():
    events = [
        {"event": "wave", "tags": [0x100000007, 8], "loop": 50},
        {"event": "depart", "actor": 99, "step": 3},
    ]
    losses = [{"loop": 55, "tag": 22, "kind": "CREEPTUMOR"}]
    move = {"passed": False}
    assert not measure.disrupted(events, losses, [], [], 80, move, True)
    losses.append({"loop": 65, "tag": 7, "kind": "ROACH"})
    assert measure.disrupted(events, losses, [], [], 80, move, True)
    assert not measure.disrupted(events, losses, [], [3], 80, {"passed": True}, True)
    losses.append({"loop": 56, "tag": 99, "kind": "SCV"})
    assert measure.disrupted(events, losses, [], [3], 80, {"passed": True}, True)


@pytest.mark.parametrize("with_inputs", [False, True])
def test_install_requires_an_immutable_input_and_distinct_recordings(tmp_path, with_inputs):
    trial = {
        "build": verify.SUPPORTED_BUILD,
        "passive": 0,
        "recording": "first",
        "peer": "first" if with_inputs else "second",
    }
    if with_inputs:
        trial["plans"] = ["a", "b"]
    (tmp_path / "result.json").write_text(json.dumps(trial))
    with pytest.raises(ValueError, match="two independent recordings"):
        verify.install(tmp_path, 1, tmp_path, tmp_path)


def test_trial_checks_frozen_sources_installed_runtime_and_both_boundaries(monkeypatch, tmp_path):
    root = tmp_path / "checkout"
    worker = root / "local/queenbot/worker"
    monkeypatch.setattr(trial.queenbot, "PROJECT", root)
    monkeypatch.setattr(trial.queenbot, "ROOT", worker)
    # No Python is executed from the synthetic runtime.
    for path in [
        "tools/replay_bots/player.py",
        "tools/replay_bots/schedule.py",
        "tools/queenbot_opening.py",
        "companion/opponents/rules.py",
        "companion/__init__.py",
        *(
            f"companion/play/{p}.py"
            for p in (
                "__init__",
                "bot_pipe",
                "client",
                "ownership",
                "paired",
                "queenbot",
                "replay_match",
            )
        ),
    ]:
        tickets.atomic(root / path, b"source")
    dependencies = [
        "worker-requirements.txt",
        "replay_sites.json",
        "runtime/pyvenv.cfg",
        "runtime/Scripts/python.exe",
        "vendor/ares/config.yml",
        "vendor/queenbot/bot/main.py",
        "vendor/burny/sc2/main.py",
        "vendor/mapanalyzer/MapAnalyzer/grid.pyd",
        "opening/config.yml",
        "runtime/Lib/site-packages/sc2.pth",
        "runtime/Lib/site-packages/native.pyd",
        "runtime/Lib/site-packages/other/lib.dll",
        "runtime/Lib/site-packages/other/logic.py",
    ]
    for path in dependencies:
        tickets.atomic(worker / path, b"pinned")
    here = tmp_path / "fixture"
    here.mkdir()
    source = trial.checkpoint_worker(here / "source")
    runtime = controller.manifest(worker, controller.runtime_files(worker))
    trial.write(here / "runtime.json", runtime)
    code = controller.fingerprint(source, runtime, 4)
    game = {"controller": code, "controller_after": code, "source": source, "step": 4}
    assert verify.tested_controller(here, game) == controller.current() == code
    for attr in ("controller", "controller_after", "source", "step"):
        with pytest.raises(ValueError, match="controller"):
            verify.tested_controller(here, {**game, attr: None})
    for path in [
        root / "tools/replay_bots/schedule.py",
        root / "tools/queenbot_opening.py",
        root / "companion/opponents/rules.py",
        root / "companion/play/replay_match.py",
        root / "companion/play/paired.py",
        here / "source/tools/replay_bots/player.py",
        *(worker / dep for dep in dependencies),
    ]:
        before = path.read_bytes()
        path.write_bytes(b"edited")
        with pytest.raises(ValueError, match="controller"):
            verify.tested_controller(here, game)
        path.write_bytes(before)
    assert verify.tested_controller(here, game) == code
    trial.write(here / "runtime.json", runtime[:-1])
    with pytest.raises(ValueError, match="controller"):
        verify.tested_controller(here, game)
    (worker / "runtime/pyvenv.cfg").unlink()
    assert controller.current() is None


def test_install_rejects_unversioned_results_before_looking_at_commands(tmp_path):
    trial.write(
        tmp_path / "result.json",
        {
            "build": verify.SUPPORTED_BUILD,
            "passive": 0,
            "recording": "a",
            "peer": "b",
            "plans": ["a", "b"],
        },
    )
    with pytest.raises(ValueError, match="controller"):
        verify.install(tmp_path, 1, tmp_path, tmp_path)


def test_install_checks_the_other_input_even_for_a_passive_slot(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    plans = [compiler.compile_player(replay, ORIGIN, slot, 90, MAP) for slot in (1, 2)]
    for slot, plan in enumerate(plans, 1):
        (tmp_path / str(slot)).mkdir()
        trial.write(tmp_path / str(slot) / "plan.json", plan)
    game = {
        "build": verify.SUPPORTED_BUILD,
        "recording": "first",
        "peer": "second",
        "passive": 2,
        "map_sha256": ARENA,
        "plans": [tickets.digest(tickets.encode(p)) for p in plans],
    }
    trial.write(tmp_path / "result.json", game)
    monkeypatch.setattr(verify, "tested_controller", lambda *_: "test")
    assert len(measure.paired_inputs(tmp_path, game)) == 2
    other = {**plans[1], "against": "Zerg"}
    trial.write(tmp_path / "2" / "plan.json", other)
    with pytest.raises(ValueError, match="pre-match"):
        verify.install(tmp_path, 1, tmp_path, tmp_path)
    game["plans"][1] = tickets.digest(tickets.encode(other))
    trial.write(tmp_path / "result.json", game)
    with pytest.raises(ValueError, match="matchup"):
        verify.install(tmp_path, 1, tmp_path, tmp_path)
    assert not (tmp_path / "tickets").exists()


def test_queue_review_needs_both_tracker_creators_and_does_not_guess_from_distance():
    births = [
        event(112, "UnitBornEvent", 82, "Marine", producer_id=11),
        event(122, "UnitBornEvent", 83, "Marine", producer_id=22),
        event(123, "UnitBornEvent", 84, "Marine", producer_id=22, pid=2),
        event(124, "UnitBornEvent", 85, "Marine"),
    ]
    left = measure.producers(births, 1)
    assert left == {(82, "MARINE"): (112, 11), (83, "MARINE"): (122, 22)}
    goals = [{"op": "train"}] * 2
    first = {"event": "issued", "actor": 0x10000000B, "step": 1}
    second = {"event": "issued", "actor": 0x100000016, "step": 2}
    events = [
        first,
        second,
        {"event": "product", "tag": 0x100000052, "step": 1, "kind": "MARINE", "loop": 115},
        {"event": "product", "tag": 0x100000053, "step": 2, "kind": "MARINE", "loop": 125},
    ]
    assert measure.queue_check(events[:2], goals, left, left, 4)["compared"] == 0
    assert measure.queue_check(events, goals, left, left, 4) == {
        "compared": 2,
        "unknown": [],
        "different_producer": [],
    }
    right = {**left, (83, "MARINE"): (122, 11)}
    assert measure.queue_check(events, goals, left, right, 4)["unknown"] == [2]
    second["actor"] = 11
    assert measure.queue_check(events, goals, left, left, 4)["different_producer"] == [2]
    events.insert(2, {"event": "retry", "step": 2})
    assert measure.queue_check(events, goals, left, left, 4)["unknown"] == [2]
    events.insert(3, {"event": "issued", "actor": 22, "step": 2})
    events[4]["loop"] = 120
    assert measure.queue_check(events, goals, left, left, 4)["unknown"] == [1]


def test_economic_timing_uses_the_third_base_even_when_a_fourth_is_present():
    goals = [{"op": "build", "kind": "NEXUS"}] * 3
    goals.insert(1, {"op": "build", "kind": "PYLON"})
    assert measure.signature({"style": "Eco"}, goals) == (3, "start")
    plan = {"style": "Proxy", "spawn": (80, 80), "enemy_start": (15, 15)}
    assert measure.signature(plan, [{"kind": "STARPORT", "site": (27, 24)}]) == (1, "start")


def test_offline_movement_requires_positions_for_half_the_original_squad():
    move = {"started": 10, "reference": 9, "compared_to": "replay order"}
    events = [
        {"event": "wave", "tags": [1, 2, 3], "loop": 224},
        {"event": "combat_order", "loop": 224, "target": [20, 10]},
    ]
    assert review.movement([], {}) is None
    with pytest.raises(ValueError, match="Missing group"):
        review.movement([], move)
    assert review.movement(events, move)["delta"] is None

    def at(loop, coords):
        units = [[tag, "ROACH", x, 8, 100, 0, []] for tag, x in coords.items()]
        return {"loop": loop, "event": "positions", "units": units}

    events.extend(
        [
            at(44, {1: 0, 2: 0, 3: 0}),
            at(220, {1: 5, 2: 7, 4: 5}),
            at(248, {1: 8, 2: 9, 3: 20, 4: 10}),
        ]
    )
    # A missing baseline, a lost unit or a passing reinforcement cannot fill the group.
    assert review.movement(events, move)["half_at"] is None
    assert review.movement([*events, at(2600, {3: 24})], move)["half_at"] is None
    events.append(at(280, {3: 23}))
    assert review.movement(events, move) == {
        "compared_to": "replay order",
        "lead": "army",
        "members": 3,
        "seen": 3,
        "moved": 2,
        "half_at": 12.5,
        "delta": 3.5,
    }


@pytest.mark.parametrize("kind", ["MEDIVAC", "WARPPRISM"])
def test_offline_transport_movement_needs_observed_passengers(kind):
    move = {"started": 10, "reference": 9, "compared_to": "readiness", "loaded": True}
    events = [
        {"event": "wave", "tags": [1, 2, 3], "loop": 220},
        {"event": "cargo", "tag": 1, "count": 2, "loop": 224},
        {"event": "positions", "loop": 224, "units": [[1, kind, 2, 4, 90, 0, [4]]]},
        {"event": "positions", "loop": 336, "units": [[1, kind, 6, 4, 90, 0, []]]},
    ]
    assert review.movement(events, move)["delta"] is None
    events[2]["units"][0][-1] = [2, 3]
    result = review.movement(events, move)
    assert result["lead"] == "transports" and result["members"] == 1
    assert result["moved"] == 1 and result["delta"] == 6


def test_offline_review_requires_both_recordings_and_immutable_inputs(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    plans = [compiler.compile_player(replay, ORIGIN, slot, 90, MAP) for slot in (1, 2)]
    for slot, plan in enumerate(plans, 1):
        dest = tmp_path / str(slot)
        dest.mkdir()
        trial.write(dest / "plan.json", plan)
    game = {
        "stage": "Complete",
        "recording": "one",
        "peer": "one",
        "pair": "demo",
        "attempt": "first",
        "normal_fog": True,
        "unchanged": True,
        "clients_exited": True,
        "passive": 2,
        "step": 4,
        "plans": [tickets.digest(tickets.encode(p)) for p in plans],
        "map_sha256": ARENA,
    }
    trial.write(tmp_path / "result.json", game)
    with pytest.raises(ValueError, match="independent"):
        review.review(tmp_path)
    game["peer"] = "two"
    trial.write(tmp_path / "result.json", game)
    trial.write(tmp_path / "2" / "plan.json", {**plans[1], "style": "Proxy"})
    with pytest.raises(ValueError, match="pre-match"):
        review.review(tmp_path)
    trial.write(tmp_path / "2" / "plan.json", plans[1])
    # Missing worker observations cannot be substituted with the old grade.
    trial.write(tmp_path / "1" / "score.json", {"status": "Passed"})
    with pytest.raises(FileNotFoundError):
        review.review(tmp_path)
    (tmp_path / "1" / "events.jsonl").write_text(json.dumps({"event": "issued", "loop": 20}))
    with pytest.raises(ValueError, match="initial player observation"):
        review.review(tmp_path)


def test_offline_review_issued_steps_never_complete_jobs_or_release_training(monkeypatch):
    plan = compiler.compile_player(sample(monkeypatch), ORIGIN, 1, 90, MAP)
    score = {
        "spawn": plan["origin"],
        "handoff": None,
        "goals": [{"step": 1, "confirmed": False}],
        "sites": [],
        "pads": [],
        "warps": [],
    }
    economy = {"event": "economy", "minerals": 0, "gas": 0, "supply": 15, "cap": 15}
    events = [
        {"loop": 0, "event": "opening", "costs": {"SCV": [50, 0]}},
        {**economy, "loop": 20},
        *(
            {"event": "issued", "loop": g["start"] + 20, "step": i}
            for i, g in enumerate(plan["goals"], 1)
        ),
        {**economy, "loop": 4300},
    ]
    checks = review.observations(plan, score, events)
    assert checks["samples"] == checks["at_cap"] == 2
    assert checks["priced"] == checks["low_supply"] == 1
    assert checks["stall_or_deadline"] == 1 and not checks["training_window"]
    with pytest.raises(ValueError, match="out of order"):
        review.observations(plan, score, [*events, events[0]])


def test_observer_inputs_require_the_reviewed_trace_and_all_starting_workers(tmp_path):
    plan = {"origin": [10, 10], "other": [90, 90], "race": "Zerg"}
    side = {"race": "Zerg", "plan": tickets.digest(tickets.encode(plan))}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    path = tmp_path / "events.jsonl"

    def trace(n):
        events = [{"event": "initial", "loop": 1, "race": "Zerg", "spawn": [10, 10]}]
        for tag, kind in enumerate(["HATCHERY", "OVERLORD"] + ["DRONE"] * n, 1):
            events.append({"loop": 1, "event": "raw", "tag": tag, "kind": kind})
        events.extend(
            [
                {"loop": 100, "event": "handoff"},
                {"loop": 100, "event": "raw", "kind": "DRONE"},
                {"loop": 110, "event": "raw", "kind": "QUEEN"},
            ]
        )
        path.write_text("\n".join(map(json.dumps, events)))
        return tickets.digest(path.read_bytes())

    side["trace"] = trace(12)
    _, events = observe.inputs(tmp_path, side)
    assert events[-1]["kind"] == "DRONE" and events[-1]["loop"] == 100
    before = side["trace"]
    reviewed = path.read_bytes()
    side["trace"] = trace(8)
    with pytest.raises(ValueError, match="changed"):
        observe.inputs(tmp_path, side, trace=reviewed)
    with pytest.raises(ValueError, match="12-worker"):
        observe.inputs(tmp_path, side)
    side["trace"] = before
    with pytest.raises(ValueError, match="changed"):
        observe.inputs(tmp_path, side)
    side["trace"] = trace(12)
    (tmp_path / "plan.json").write_text(json.dumps({**plan, "race": "Protoss"}))
    with pytest.raises(ValueError, match="changed"):
        observe.inputs(tmp_path, side)


def test_squad_state_uses_observations_through_the_first_group_including_after_handoff():
    original = {"event": "raw", "loop": 1, "tag": 7, "kind": "ROACH", "xy": [5, 5]}
    wave = {"event": "wave", "loop": 12, "tags": [7, 8]}
    events = [
        original,
        {**original, "tag": 8},
        {**original, "tag": 9},
        {"event": "handoff", "loop": 5},
        {"event": "positions", "loop": 6, "units": [[7, "ROACH", 9, 8, 34, 0, []]]},
        {"event": "deaths", "loop": 7, "tags": [9]},
        {"event": "issued", "loop": 9, "tag": 10, "kind": "ROACH"},
        wave,
        {**original, "loop": 12, "tag": 8, "kind": "RAVAGER"},
        {"event": "upgrade", "loop": 12, "kind": "BURROW"},
        {"event": "deaths", "loop": 13, "tags": [8]},
    ]
    chosen, units, upgrades = observe.squad_state(events)
    assert chosen == wave and set(units) == {7, 8}
    assert units[7]["xy"] == (9, 8) and original["xy"] == [5, 5]
    assert units[8]["kind"] == "RAVAGER" and upgrades == {"BURROW"}
    assert observe.squad_state(events[:7])[0] is None
    with pytest.raises(ValueError, match="Nonchronological"):
        observe.squad_state([wave, original])


def test_observer_comparison_catches_reused_units_and_shifted_sites():
    plan = {"goals": [{"op": "train"}, {"op": "train"}, {"op": "build"}, {"op": "land"}]}
    item = {"event": "product", "step": 1, "kind": "MARINE", "tag": 5, "loop": 800, "site": None}
    other = {**item, "step": 2, "tag": 6}
    foundation = {
        "event": "foundation",
        "step": 3,
        "kind": "FACTORY",
        "tag": 3,
        "loop": 900,
        "site": [1, 2],
    }
    expected = [
        item,
        other,
        foundation,
        {**item, "step": 4, "kind": "FACTORY", "tag": 3},
        {"event": "producer", "queued": 1},
    ]
    replayed = [{**item, "step": 2}, {**other, "step": 1}, {**foundation, "site": [2, 1]}]
    measured = observe.compare(plan, expected, replayed, [])
    assert measured["queue_samples"] == measured["excluded_landings"] == 1
    assert measured["product"]["matched"] == 2 and measured["product"]["same_step"] == 0
    assert measured["foundation"]["matched"] == measured["command_only_credits"] == 0
    reused = observe.compare(plan, expected, [item, item], [item])
    assert reused["product"]["matched"] == reused["product"]["additional"] == 1
    assert reused["command_only_credits"] == 1
    assert reused["foundation"]["missing_steps"] == [3]


def test_recording_confirms_order_site_production_handoff_and_peer(monkeypatch, tmp_path):
    replay = sample(monkeypatch)
    plan = compiler.compile_player(replay, ORIGIN, 1, 90, MAP)
    trial = {
        "pair": "demo",
        "attempt": "first",
        "passive": 0,
        "map_sha256": ARENA,
        "normal_fog": True,
        "stage": "Complete",
        "unchanged": True,
        "clients_exited": True,
        "participants": [1, 2],
        "step": 4,
        "peer": True,
        "loops": [3020, 3020],
        "last": 3020,
    }
    folder = tmp_path / "1"
    folder.mkdir()
    (tmp_path / "result.json").write_text(json.dumps(trial))
    (folder / "plan.json").write_text(json.dumps(plan))
    events = [
        {
            "event": "initial",
            "player": 1,
            "spawn": plan["origin"],
            "race": "Terran",
            "against": "Protoss",
        }
    ]
    for i, g in enumerate(plan["goals"], 1):
        events.append(
            {"event": "product", "step": i, "tag": g["tag"], "kind": g["kind"], "loop": g["end"]}
        )
        if g["site"]:
            x, y = g["site"]
            xy = [x + 2.5, y - 0.5] if g["op"] == "addon" else list(g["site"])
            events.append(
                {"event": "foundation", "step": i, "tag": g["tag"], "site": xy, "loop": g["start"]}
            )
    events.append({"event": "handoff", "reason": "complete", "loop": 1400})

    def score():
        (folder / "events.jsonl").write_text("\n".join(map(json.dumps, events)))
        return measure.assess(tmp_path, 1)

    evidence = list(replay.tracker_events)
    monkeypatch.setattr(measure, "recording", lambda *a, **k: evidence)
    evidence.append(event(1550, "UnitBornEvent", 909, "SCV"))
    assert score()["issues"] == ["No observed follow-up"]
    evidence.append(event(2180, "UnitBornEvent", 910, "SCV"))
    good = score()
    assert good["status"] == "Passed"
    assert good["sustained"] == {"SCV": 1}
    assert good["exact"] == 2 and good["pads"][0]["offset"] == 0
    other = compiler.compile_player(replay, ORIGIN, 2, 90, MAP)
    (tmp_path / "2").mkdir()
    (tmp_path / "2" / "plan.json").write_text(json.dumps(other))
    result = {
        **trial,
        "passive": 2,
        "recording": "first",
        "peer": "second",
        "plans": [tickets.digest(tickets.encode(p)) for p in (plan, other)],
    }
    (tmp_path / "result.json").write_text(json.dumps(result))
    events[0]["loop"] = 0
    events.append({"loop": 1200, "event": "economy", "supply": 15, "cap": 23})
    events.sort(key=lambda e: e["loop"])
    score()
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    report = review.review(tmp_path)
    assert len(report["historical"]) == 1
    assert report["historical"][0]["queues"]["unknown"]
    assert report["historical"][0]["trace"] == tickets.digest(
        (folder / "events.jsonl").read_bytes()
    )
    assert report["historical"][0]["observations"]["samples"] == 1
    assert report["historical"][0]["sustained"] == {"SCV": 1}
    assert report["historical"][0]["movement"] is None
    assert report["historical"][0]["recorded_result"] == "Passed"
    assert report["controller_at_start"] is None
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before
    first, second, pad = [e for e in events if e["event"] == "foundation"]
    pad["site"][0] += 3
    assert score()["issues"] == ["Add-on or landing"]
    actual = next(e for e in evidence if getattr(e, "unit_id", None) == pad["tag"])
    actual.location = tuple(pad["site"])
    assert score()["status"] == "Passed"
    original = pad["loop"]
    actual.frame = pad["loop"] = second["loop"] - 4
    assert score()["issues"] == ["Construction order"]
    actual.frame = pad["loop"] = original
    pad["site"][0] += 1
    actual.location = tuple(pad["site"])
    assert score()["issues"] == ["Add-on or landing"]
    first["loop"] = second["loop"] + 5
    next(e for e in evidence if getattr(e, "unit_id", None) == first["tag"]).frame = first["loop"]
    assert "Construction order" in score()["issues"]
    product = next(e for e in events if e["event"] == "product")
    product["tag"] = 9999
    assert "Incomplete production" in score()["issues"]
    monkeypatch.setattr(
        measure, "recording", lambda *a, peer=False: evidence[:-1] if peer else evidence
    )
    assert score()["issues"] == ["Client recordings disagree"]
