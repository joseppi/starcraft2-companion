"""Keep a surviving reviewed Macro wave together after a confirmed clear."""

import pytest
import test_zerg_squads
from test_macro_front import observed, start, step
from test_zerg_squads import Tile, unit

squad = test_zerg_squads.squad


def test_clear_redirects_without_recalling_or_changing_home_objective(squad, monkeypatch):
    army, _ = observed(squad, monkeypatch)
    main = squad.motion.target
    first, second = Tile((105, 30)), Tile((75, 40))
    squad.ai.expansion_locations_list = [main, second, first]
    seen = {main}
    squad.ai.is_visible = seen.__contains__
    for u in army:
        u.position = main
    step(squad, 11221, army, [])
    assert squad.tags == {u.tag for u in army}
    assert squad.motion.target == main
    assert squad.motion.send.call_args.args[1:] == ("attack", first)
    fight = squad.motion.wave.engagement
    assert fight.objective == first
    for u in army:
        u.position = Tile((118, 22))
    step(squad, 11601, army, [])
    assert fight.last_progress == 11601
    seen.add(first)
    for u in army:
        u.position = first
    step(squad, 11701, army, [])
    assert squad.search == [first, second]
    assert squad.motion.send.call_args.args[1:] == ("attack", second)
    seen.add(second)
    for u in army:
        u.position = second
    step(squad, 11801, army, [])
    assert not squad.tags
    seen.clear()
    squad.launch(12200, army, "follow_up")
    third = Tile((45, 20))
    squad.ai.expansion_locations_list.append(third)
    assert squad.next_search(main, []) == third


@pytest.mark.parametrize("reason", ["memory", "flying", "hallucination", "visible"])
def test_visible_ground_buildings_only_and_no_island_or_revisit(squad, reason):
    start(squad)
    main = squad.motion.target
    building = unit(501, (100, 60), "BARRACKS")
    building.is_structure = True
    building.is_memory = reason == "memory"
    building.is_flying = reason == "flying"
    building.is_hallucination = reason == "hallucination"
    island, visited, fog = Tile((130, 30)), Tile((110, 30)), Tile((80, 45))
    squad.search = [visited]
    squad.ai.expansion_locations_list = [island, visited, fog]
    squad.ai.mediator.find_raw_path.side_effect = lambda **kw: (
        [] if kw["target"] == island else [kw["target"]]
    )
    result = squad.next_search(main, [building])
    assert result == (building.position if reason == "visible" else fog)
    squad.search = [visited] * 4
    assert squad.next_search(main, [building]) is None


@pytest.mark.parametrize(
    ("strategy", "supply", "all_in"),
    [("Pressure", 200, False), ("Macro", 160, False), ("Macro", 200, True)],
)
def test_ordinary_clear_and_all_in_keep_previous_ownership(squad, strategy, supply, all_in):
    army = start(squad, strategy, supply)
    squad.motion.all_in = all_in
    main = squad.motion.target
    squad.ai.is_visible = lambda p: p == main
    squad.ai.expansion_locations_list = [Tile((100, 40))]
    for u in army:
        u.position = main
    squad.advance(11221, army, [], main)
    assert not squad.search and not squad.tags


def test_new_destination_does_not_suspend_stall_timeout(squad, monkeypatch):
    army, _ = observed(squad, monkeypatch)
    main = squad.motion.target
    squad.ai.is_visible = lambda p: p == main
    squad.ai.expansion_locations_list = [Tile((100, 40))]
    for u in army:
        u.position = main
    step(squad, 11221, army, [])
    assert squad.tags
    step(squad, 11681, army, [])
    assert not squad.tags
    assert any(call.kwargs.get("reason") == "stalled" for call in squad.motion.emit.call_args_list)
