"""Protocol-free tests for the optional QueenBot opening placement hook."""

import asyncio
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from tools.queenbot_placement import BATCH, RETRY_LOOPS, OpeningPlacement, SiteHint, candidate_sites

BASE = (70.5, 50.5)
PREFERRED = (69.5, 37.5)
KIND = NS(name="EVOLUTIONCHAMBER", value=90)
HINT = SiteHint(KIND.name, BASE, PREFERRED)
GAS = NS(name="EXTRACTOR", value=88)
GAS_HINT = SiteHint(GAS.name, BASE, (63.5, 47.5))
OK = NS(name="Success")
BLOCKED = NS(name="CantBuildLocationInvalid")


def setup_pilot(kind=KIND, hint=HINT):
    step = NS(command=kind, target="", start_at_supply=1, start_condition=lambda: True)
    runner = NS(
        build_step=0,
        build_order=[step],
        do_step=AsyncMock(),
        get_position=AsyncMock(return_value=None),
        chosen_opening="Example",
        current_step_started=False,
        current_step_complete=False,
        build_completed=False,
    )

    def started(value, kind):
        assert kind is step.command
        runner.current_step_started = value

    runner.set_step_started = started
    worker = NS(tag=13, position=BASE, order_target=None)
    mediator = NS(
        get_building_tracker_dict={},
        can_place_structure=Mock(return_value=True),
        select_worker=Mock(return_value=worker),
        build_with_specific_worker=Mock(return_value=True),
    )
    ai = NS(
        build_order_runner=runner,
        mediator=mediator,
        townhalls=[NS(is_ready=True, position=BASE, tag=1)],
        game_info=NS(map_center=(84, 82)),
        game_data=NS(units={90: NS(creation_ability=90)}),
        state=NS(game_loop=100),
        supply_used=51,
        structures=[],
        workers=[worker],
        mineral_field=[],
        vespene_geyser=[],
        all_gas_buildings=[],
        in_map_bounds=lambda p: True,
        get_terrain_height=lambda p: 1,
        client=NS(
            query_building_placement=AsyncMock(side_effect=lambda _, ps: [OK] * len(ps)),
            query_pathings=AsyncMock(side_effect=lambda pairs: [8.0] * len(pairs)),
        ),
    )
    hook = OpeningPlacement(ai, {1: hint}, Mock())
    hook.install()
    return ai, runner, hook, step


def test_rank_reserved_cells_and_keep_mining_lanes_clear():
    resource = (76.5, BASE[1])
    pts = list(candidate_sites(BASE, (84, 82), PREFERRED, [resource], [PREFERRED]))
    assert pts and len(set(pts)) == len(pts)
    assert all(abs(p[0] - PREFERRED[0]) >= 3 or abs(p[1] - PREFERRED[1]) >= 3 for p in pts)
    assert all(abs(p[1] - BASE[1]) >= 2.5 for p in pts if BASE[0] <= p[0] <= resource[0])
    assert all(x % 1 == y % 1 == 0.5 for x, y in pts)


def test_select_actual_site_and_wait_for_ares_to_advance():
    ai, r, hook, step = setup_pilot()
    asyncio.run(r.do_step(step))
    assert r.current_build_position == PREFERRED
    assert ai.mediator.can_place_structure.call_count == BATCH
    ai.mediator.select_worker.assert_called_once_with(target_position=PREFERRED, force_close=True)
    job = ai.mediator.build_with_specific_worker
    job.assert_called_once_with(worker=ai.workers[0], structure_type=KIND, pos=PREFERRED)
    assert r.current_step_started and r.build_step == 0
    ai.state.game_loop += 100
    r.current_step_complete = True
    asyncio.run(r.do_step(step))
    hook.original.assert_awaited_once_with(step)
    job.assert_called_once()


def test_rejection_and_unreachable_site_do_not_consume_extra_drones():
    ai, r, _, step = setup_pilot()
    ai.client.query_building_placement.side_effect = lambda _, ps: [BLOCKED] + [OK] * (len(ps) - 1)
    ai.client.query_pathings.side_effect = lambda pairs: [0] + [8] * (len(pairs) - 1)
    asyncio.run(r.do_step(step))
    proposed = ai.client.query_building_placement.await_args.args[1]
    assert proposed[0] == PREFERRED and r.current_build_position == proposed[2]
    ai.mediator.select_worker.assert_called_once()
    ai.mediator.build_with_specific_worker.assert_called_once()


def test_second_chamber_moves_one_tile_when_ares_rejects_replay_site():
    ai, r, _, step = setup_pilot()
    # Translated layout of the opposite spawn. Ares rejects the preferred cell
    # and its neighbors toward the first Chamber. The cell to the east works.
    ai.structures = [NS(type_id=KIND, position=(67.5, 40.5))]
    ai.mediator.can_place_structure.side_effect = lambda position, structure_type: (
        position[0] > PREFERRED[0]
    )
    asyncio.run(r.do_step(step))
    assert ai.mediator.can_place_structure.call_args_list[0].kwargs["position"] == PREFERRED
    assert r.current_build_position == (PREFERRED[0] + 1, PREFERRED[1])
    assert r.current_step_started and not r.current_step_complete
    ai.mediator.build_with_specific_worker.assert_called_once()


def test_retry_another_batch_after_all_routes_fail_with_the_same_drone():
    ai, r, _, step = setup_pilot()
    ai.client.query_pathings.side_effect = [[0] * BATCH, [1] * BATCH]
    asyncio.run(r.do_step(step))
    first, second = ai.client.query_pathings.await_args_list
    assert first.args[0][0] == [ai.workers[0], PREFERRED]
    assert second.args[0][0] == [ai.workers[0], r.current_build_position]
    assert r.current_build_position != PREFERRED
    ai.mediator.select_worker.assert_called_once()


def test_recheck_at_next_base_only_if_ready():
    ai, r, hook, step = setup_pilot()
    other = (53.5, 81.5)
    ai.townhalls.extend(
        [
            NS(is_ready=False, position=(72.5, 72.5), tag=2),
            NS(is_ready=True, position=other, tag=3),
        ]
    )
    ai.mediator.can_place_structure.side_effect = lambda position, structure_type: position[1] > 66
    asyncio.run(r.do_step(step))
    assert r.current_build_position[1] > 66
    assert hook.emit.call_args_list[0].kwargs["base"] == other


def test_no_legal_site_retries_after_delay_without_claiming_worker():
    ai, r, _, step = setup_pilot()
    ai.mediator.can_place_structure.return_value = False
    asyncio.run(r.do_step(step))
    ai.mediator.can_place_structure.return_value = True
    ai.state.game_loop += RETRY_LOOPS - 1
    asyncio.run(r.do_step(step))
    ai.mediator.select_worker.assert_not_called()
    assert not r.current_step_started
    ai.state.game_loop += 1
    asyncio.run(r.do_step(step))
    assert r.current_step_started


@pytest.mark.parametrize("protected", ["tracker", "foundation", "worker", "lost", "other_site"])
def test_handling_disappearing_job(protected):
    ai, r, _, step = setup_pilot()
    asyncio.run(r.do_step(step))
    if protected in {"tracker", "other_site"}:
        target = NS(position=PREFERRED if protected == "tracker" else (78.5, 51.5))
        ai.mediator.get_building_tracker_dict[13] = {"id": KIND, "target": target}
    elif protected == "foundation":
        ai.structures = [NS(type_id=KIND, position=PREFERRED)]
    elif protected == "worker":
        ai.workers[0].order_target = PREFERRED
    ai.state.game_loop += 2
    asyncio.run(r.do_step(step))
    ai.state.game_loop += RETRY_LOOPS
    asyncio.run(r.do_step(step))
    lost = protected in {"lost", "other_site"}
    assert ai.mediator.build_with_specific_worker.call_count == (2 if lost else 1)
    assert (r.current_build_position != PREFERRED) == lost


def test_no_dispatch_when_ares_rejects_job_or_supplies_are_low():
    ai, r, _, step = setup_pilot()
    ai.supply_used = 0
    asyncio.run(r.do_step(step))
    ai.mediator.select_worker.assert_not_called()
    ai.supply_used = 51
    ai.mediator.build_with_specific_worker.return_value = False
    asyncio.run(r.do_step(step))
    ai.mediator.build_with_specific_worker.assert_called_once()
    assert not r.current_step_started and r.build_step == 0


def test_keep_other_targets_and_openings_untouched():
    ai, r, hook, step = setup_pilot()
    step.target = "NAT"
    asyncio.run(r.do_step(step))
    step.target = ""
    r.chosen_opening = "Other"
    asyncio.run(r.do_step(step))
    assert hook.original.await_count == 2
    ai.mediator.select_worker.assert_not_called()
    with pytest.raises(ValueError):
        OpeningPlacement(ai, {1: SiteHint("HATCHERY", BASE, PREFERRED)}, Mock())


def test_gas_site_selects_the_replay_geyser_and_keeps_ares_in_charge():
    ai, r, hook, step = setup_pilot(GAS, GAS_HINT)
    geyser = NS(position=GAS_HINT.site, is_visible=True)
    ai.vespene_geyser = [NS(position=(40.5, 54.5), is_visible=True), geyser]
    asyncio.run(r.do_step(step))
    hook.original.assert_awaited_once_with(step)
    assert asyncio.run(r.get_position(GAS, "")) is geyser
    assert r.current_build_position == geyser.position
    hook.original_position.assert_not_awaited()
    ai.mediator.build_with_specific_worker.assert_not_called()


@pytest.mark.parametrize("case", ["missing", "occupied", "hidden", "no_base", "explicit", "other"])
def test_gas_site_falls_back_to_ares(case):
    ai, r, hook, _ = setup_pilot(GAS, GAS_HINT)
    geyser = NS(position=GAS_HINT.site, is_visible=case != "hidden")
    ai.vespene_geyser = [] if case == "missing" else [geyser]
    ai.all_gas_buildings = [geyser] if case == "occupied" else []
    ai.townhalls[0].is_ready = case != "no_base"
    if case == "other":
        r.chosen_opening = "Other"
    target = "NAT" if case == "explicit" else None
    alternate = NS(position=(40.5, 54.5))
    hook.original_position.return_value = alternate
    assert asyncio.run(r.get_position(GAS, target)) is alternate
    hook.original_position.assert_awaited_once_with(GAS, target)


def test_ares_cannot_reuse_a_reserved_geyser():
    ai, r, hook, _ = setup_pilot(GAS, GAS_HINT)
    geyser = NS(position=GAS_HINT.site, is_visible=True)
    ai.vespene_geyser = [geyser]
    ai.mediator.get_building_tracker_dict[17] = {"id": GAS, "target": geyser}
    hook.original_position.return_value = geyser
    assert asyncio.run(r.get_position(GAS, None)) is None
