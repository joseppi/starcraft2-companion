"""Late reviewed Zerg economy decisions without the optional worker."""

from types import SimpleNamespace as Record

import pytest

from tools.replay_bots.continuity import larva_limit, mature_macro


@pytest.fixture
def ai():
    return Record(
        motion=Record(groups=Record(strategy="Macro"), all_in=False, committed_swarm=None),
        opening=Record(end_reason="complete"),
        supply_cap=200,
        supply_left=8,
        supply_workers=70,
        time=420,
        townhalls=Record(ready=[1, 2, 3]),
    )


@pytest.mark.parametrize(
    "reason",
    [
        "Pressure",
        "All-in",
        "Timing",
        "ordinary",
        "early",
        "opening",
        "small",
        "workers",
        "director",
        "committed",
        "rush",
    ],
)
def test_never_change_other_economies(ai, reason):
    if reason == "ordinary":
        ai.motion.groups = None
    elif reason == "early":
        ai.time = 419
    elif reason == "opening":
        ai.opening.end_reason = None
    elif reason == "small":
        ai.townhalls.ready.pop()
    elif reason == "workers":
        ai.supply_workers = 59
    elif reason == "director":
        ai.director = object()
    elif reason == "committed":
        ai.motion.committed_swarm = object()
    elif reason == "rush":
        ai.motion.all_in = True
    else:
        ai.motion.groups.strategy = reason
    assert not mature_macro(ai)
    assert larva_limit(ai, False, False, False) == 1


def test_reservations_override_burst(ai):
    assert larva_limit(ai, False, False, False) == 3
    assert larva_limit(ai, True, False, False) == 1
    assert larva_limit(ai, False, True, False) == 1
    assert larva_limit(ai, False, False, True) == 1
    ai.supply_cap = 180
    assert larva_limit(ai, False, False, False) == 1
    ai.supply_left = 20
    assert larva_limit(ai, False, False, False) == 3
