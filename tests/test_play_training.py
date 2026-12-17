"""Game 5 trainer contract. The player retains control of SC2 in every mode."""

from types import SimpleNamespace

import pytest
from s2clientprotocol import raw_pb2 as raw
from s2clientprotocol import sc2api_pb2 as sc

from companion.model import seed
from companion.planning.reference import GAME5_DROP, GAME5_HASH
from companion.planning.spec import LOOPS
from companion.play import timing
from companion.play.guidance import Guidance
from companion.play.simulation import Simulation
from companion.play.telemetry import Event, Sample, Tracker, unit_names
from companion.play.trainer import GRACE, MILESTONES, Attempt, Mode, training_schedule
from companion.play.training_data import ATTACHED, Production, TrainingData

DEPOT = "Supply Depot", 1
BARRACKS = "Barracks", 1
STIM = "Stimpack", 1
EQUIPPED = ATTACHED, 1
CAPABLE = frozenset(k[0] for k in MILESTONES)


def sample(loop, *events, pending=(), attached=False, army=(0, 0), available=CAPABLE, combat=False):
    return Sample(
        loop,
        400,
        200,
        15,
        23,
        12,
        events,
        training=TrainingData(
            Production(army[0]),
            Production(army[1]),
            attached,
            frozenset(pending),
            available,
            combat,
        ),
    )


def started(key, at):
    return Event(at, *key, "started")


def test_full_reference_is_uninterrupted_at_normal_cadence():
    assert list(MILESTONES.values()) == [382, 895, 988, 2232, 2466, 3233, 3984, 4383, 5371]
    attempt = Attempt(Mode.GUIDED)
    guide = Guidance(Simulation(True))
    guide.interactive = True
    targets = {v: k for k, v in MILESTONES.items()}
    for loop in range(GAME5_DROP.ready + 1):
        key = targets.get(loop)
        events = (started(key, loop),) if key and key != EQUIPPED else ()
        attempt.observe(
            sample(
                loop,
                *events,
                attached=loop >= MILESTONES[EQUIPPED],
                army=(16, 2) if loop == GAME5_DROP.ready else (0, 0),
            )
        )
        guide.update(attempt, loop / LOOPS, True)
        assert not guide.paused
        assert attempt.offset == 0 and attempt.position == loop
    assert attempt.count == 9 and not attempt.pauses and not attempt.skipped
    assert attempt.produced_at == GAME5_DROP.ready
    assert attempt.next_step is None


def test_recovery_uses_the_furthest_resolved_step_and_can_get_ahead():
    attempt = Attempt()
    starts = [started(key, at) for key, at in list(MILESTONES.items())[:5]]
    attempt.observe(sample(3793, *starts, started(("Factory", 1), 3793)))
    assert attempt.offset == 560
    assert attempt.next_step == STIM
    attempt.observe(sample(4543))
    assert not attempt.holding
    attempt.observe(sample(4544))
    assert attempt.holding == STIM
    assert attempt.position == MILESTONES[STIM]
    # The Starport really started first. Do not lose the missing Stim cue.
    attempt.observe(sample(4719, started(("Starport", 1), 4719)))
    assert attempt.holding == STIM and attempt.offset == 560
    attempt.observe(sample(4800, started(STIM, 4800)))
    assert attempt.offset == 336
    attempt.observe(sample(5281, attached=True))
    assert attempt.offset == -90 and attempt.position == 5371
    assert attempt.count == 9


def test_pending_release_rejection_retry_and_delayed_credit_after_skip():
    attempt = Attempt()
    attempt.observe(sample(500))
    assert attempt.holding == DEPOT
    attempt.observe(sample(503, pending={DEPOT}))
    assert attempt.next_step == BARRACKS and attempt.count == 0
    assert attempt.pending == {DEPOT: 503}
    attempt.observe(sample(520, pending={DEPOT}))
    assert attempt.pending == {DEPOT: 503}
    attempt.observe(sample(523))
    assert attempt.holding == DEPOT
    attempt.observe(sample(539, started(DEPOT, 539)))
    assert attempt.offset == 157
    attempt.observe(sample(555, Event(555, *DEPOT, "interrupted")))
    assert attempt.holding == DEPOT and not attempt.count
    assert attempt.skip()
    attempt.observe(sample(900, started(BARRACKS, 900)))
    assert attempt.offset == 5
    attempt.observe(sample(953, started(("Supply Depot", 2), 953)))
    assert attempt.actual[DEPOT] == 953 and attempt.offset == 5
    assert DEPOT in attempt.skipped and attempt.count == 2
    attempt.observe(sample(957, Event(957, "Supply Depot", 2, "lost")))
    assert attempt.actual[DEPOT] == 953


def test_optional_steps_never_hold_and_production_counts_beyond_cutoff():
    original = seed()
    before = original.model_dump()
    display, targets = training_schedule(*timing.selected_targets(original))
    assert original.model_dump() == before and len(display.visible) == len(original.visible) + 1
    assert targets[EQUIPPED][1] == 5371
    attempt = Attempt()
    for key, loop in MILESTONES.items():
        events = () if key == EQUIPPED else (started(key, loop),)
        attempt.observe(sample(loop, *events, attached=key == EQUIPPED))
    attempt.observe(sample(6210, army=(13, 1)))
    assert attempt.position > original.cutoff * LOOPS
    assert not attempt.holding and attempt.focus(targets) is None
    assert attempt.produced_at is None
    attempt.observe(sample(6485, army=(15, 2)))
    attempt.observe(sample(6746, army=(16, 2)))
    assert attempt.produced_at == 6746
    assert "+27.6s" in attempt.production_text and "Reactor slots" in attempt.advice()
    attempt.observe(sample(7200, army=(17, 3)))
    assert attempt.produced_at == 6746


def test_guided_fails_open_and_only_trusts_new_orders_on_a_frozen_loop():
    attempt = Attempt(Mode.GUIDED)
    guide = Guidance(Simulation(True))
    for loop in (610, 612, 614):
        attempt.observe(sample(loop))
        guide.update(attempt, 1, True)
        assert not guide.paused
    assert not guide.interactive and guide.toggle()
    guide.update(attempt, 2, True)
    attempt.observe(sample(615, pending={DEPOT}))
    guide.update(attempt, 2.1, True)
    assert not guide.interactive
    attempt.observe(sample(615))
    guide.update(attempt, 2.2, True)
    attempt.observe(sample(615, pending={DEPOT}))
    guide.update(attempt, 2.3, True)
    assert guide.interactive and guide.paused
    assert guide.toggle()
    attempt.observe(sample(617, started(DEPOT, 617)))
    guide.update(attempt, 3, True)
    due = MILESTONES[BARRACKS] + GRACE + attempt.offset
    for loop in (due - 1, due):
        attempt.observe(sample(loop))
        guide.update(attempt, 4, True)
        assert guide.paused == (loop == due)
    assert attempt.pauses == {BARRACKS}
    attempt.observe(sample(due, pending={BARRACKS}))
    guide.update(attempt, 4.1, True)
    assert not guide.paused
    attempt.observe(sample(due + 1))
    guide.update(attempt, 4.2, True)
    assert not guide.paused and attempt.holding == BARRACKS


@pytest.mark.parametrize(
    "reason", ["realtime", "assisted", "challenge", "pending", "combat", "stale", "tech", "hidden"]
)
def test_guidance_cannot_pause_unsafe_or_unsupported_attempts(reason):
    attempt = Attempt(
        {"assisted": Mode.ASSISTED, "challenge": Mode.CHALLENGE}.get(reason, Mode.GUIDED)
    )
    guide = Guidance(Simulation(reason != "realtime"))
    guide.interactive = True
    attempt.observe(sample(500 if reason == "stale" else 610))
    attempt.observe(
        sample(
            612,
            combat=reason == "combat",
            pending=(DEPOT,) if reason == "pending" else (),
            available=frozenset() if reason == "tech" else CAPABLE,
        )
    )
    guide.update(attempt, 2, reason != "hidden")
    assert not guide.paused
    if reason == "challenge":
        assert attempt.position == attempt.loop and not attempt.hint() and not attempt.skip()


@pytest.mark.parametrize("release", ["hidden", "timeout", "manual", "skip", "mode", "damage"])
def test_guided_escape_routes(release):
    attempt = Attempt(Mode.GUIDED)
    guide = Guidance(Simulation(True))
    guide.interactive = True
    attempt.observe(sample(605))
    attempt.observe(sample(606))
    guide.update(attempt, 1, True)
    assert guide.paused and guide.automatic == DEPOT
    if release == "manual":
        assert guide.toggle()
    elif release == "skip":
        assert attempt.skip()
    elif release == "mode":
        attempt.mode = Mode.CHALLENGE
    elif release == "damage":
        attempt.observe(sample(606, combat=True))
    guide.update(attempt, 16 if release == "timeout" else 2, release != "hidden")
    assert not guide.paused


def test_reviewed_starts_only_for_the_exact_participant_and_session(monkeypatch):
    build = seed()
    assert timing.trainer_available(build)
    build.cues[0].at += 1
    assert not timing.trainer_available(build)
    assert not timing.trainer_available(seed().model_copy(update={"cutoff": 210}))
    card = SimpleNamespace(origin=GAME5_HASH, pid=1, matchup="TvZ")
    side = SimpleNamespace(
        origin=GAME5_HASH,
        pid=1,
        race="Terran",
        recording=SimpleNamespace(card=card),
        title="Opening",
        player="ByuN",
        duration=300,
        build=None,
    )
    steps = [
        SimpleNamespace(frame=t, action="Build", name=kind, supply=None, count=1)
        for (kind, _), t in MILESTONES.items()
        if kind not in {ATTACHED, "Stimpack"}
    ]
    monkeypatch.setattr(timing.shared, "opening_steps", lambda record: steps)
    chosen = timing.coaching_build(side)
    assert timing.trainer_available(chosen)
    card.practice_match = False
    assert timing.coaching_build(side) == chosen
    _, targets = timing.selected_targets(chosen)
    assert targets["Orbital Command", 2][1] == 3843 and targets[STIM][1] == 3984
    side.duration = 151
    short = timing.coaching_build(side)
    assert not timing.trainer_available(short)
    assert {c.structure for c in short.visible}.isdisjoint({"Stimpack", "Starport"})
    card.practice_match = True
    assert "Orbital Command" not in {c.structure for c in timing.coaching_build(side).visible}
    card.practice_match = False
    side.pid = 2
    assert "Orbital Command" not in {c.structure for c in timing.coaching_build(side).visible}


KINDS = {
    18: "CommandCenter",
    19: "SupplyDepot",
    20: "Refinery",
    21: "Barracks",
    27: "Factory",
    28: "Starport",
    37: "BarracksTechLab",
    38: "BarracksReactor",
    40: "FactoryReactor",
    42: "StarportReactor",
    45: "SCV",
    48: "Marine",
    54: "Medivac",
    47: "SupplyDepotLowered",
    6: "Reactor",
    46: "BarracksFlying",
}


def player():
    data = sc.ResponseData()
    for uid, name in KINDS.items():
        data.units.add(
            unit_id=uid,
            name=name,
            ability_id=uid + 1000,
            mineral_cost=100,
            vespene_cost=100 if uid in {27, 28} else 0,
        )
    data.upgrades.add(
        upgrade_id=15, ability_id=730, name="Stimpack", mineral_cost=100, vespene_cost=100
    )
    game = SimpleNamespace(request=lambda *args, **kwargs: data)
    return Tracker(1, unit_names(game, targets=(ATTACHED, "Stimpack")))


def unit(tag, kind, progress=1, **kwargs):
    return raw.Unit(
        tag=tag,
        unit_type=kind,
        owner=1,
        alliance=raw.Self,
        display_type=raw.Visible,
        build_progress=progress,
        **kwargs,
    )


def frame(loop, *units, dead=(), gas=150):
    return sc.ResponseObservation(
        observation={
            "game_loop": loop,
            "player_common": {"player_id": 1, "minerals": 425, "vespene": gas, "food_workers": 12},
            "raw_data": {"units": units, "event": {"dead_units": dead}},
        }
    )


def test_own_sites_deduplicated_no_credit_for_order_and_no_double_count_after_foundation():
    tracker = player()
    center = unit(1, 18)
    pos = {"x": 14, "y": 20}
    order = {"ability_id": 1019, "target_world_space_pos": pos}
    worker = unit(2, 45, orders=[order])
    helper = unit(3, 45, orders=[order])
    result = tracker.read(frame(0, center, worker, helper))
    assert result.training.pending == {DEPOT} and result.training.available >= {
        "Supply Depot",
        "Refinery",
    }
    assert "Barracks" not in result.training.available
    foundation = unit(4, 19, 0.2, pos=pos)
    result = tracker.read(frame(4, center, worker, foundation))
    assert not result.training.pending and started(DEPOT, 4) in result.events
    lowered = unit(4, 47, pos=pos)
    result = tracker.read(frame(7, center, unit(2, 45), lowered, unit(5, 21), gas=12))
    assert "Barracks" in result.training.available and "Factory" not in result.training.available
    result = tracker.read(frame(9, center, unit(2, 45), lowered, unit(5, 21)))
    assert "Factory" in result.training.available


@pytest.mark.parametrize("addon", [6, 38, 40, 42])
def test_any_real_reactor_attachment_counts_only_when_both_complete_and_landed(addon):
    tracker = player()
    port = unit(11, 28, add_on_tag=12)
    reactor = unit(12, addon, 0.52)
    opening = tracker.read(frame(1, port, reactor))
    assert not opening.training.attached and EQUIPPED in opening.training.pending
    reactor.build_progress = 1.0
    port.is_flying = True
    assert not tracker.read(frame(2, reactor, port)).training.attached
    port.is_flying = False
    port.add_on_tag = 0
    assert not tracker.read(frame(3, port, reactor)).training.attached
    port.add_on_tag = 12
    assert tracker.read(frame(4, reactor, port)).training.attached


def test_orders_cancellations_research_queues_and_production_survive_combat():
    tracker = player()
    attempt = Attempt()
    lab = unit(1, 37, orders=[{"ability_id": 730, "progress": 0.2}])
    rax = unit(2, 21, add_on_tag=1, orders=[{"ability_id": 1048}])
    port = unit(3, 28, orders=[{"ability_id": 1054}, {"ability_id": 1054}])
    marine = unit(4, 48, health=45)
    other = unit(5, 48)
    other.owner = 2
    fake = unit(6, 48, is_hallucination=True)
    medivac = unit(7, 54, passengers=[{"tag": 4, "unit_type": 48}, {"tag": 9, "unit_type": 48}])
    obs = tracker.read(frame(1, lab, rax, port, marine, other, fake, medivac))
    assert obs.training.marines == Production(2, 2, 0, 1)
    assert obs.training.medivacs == Production(1, 1, 0, 2)
    assert obs.training.disrupted is False
    attempt.observe(obs)
    assert attempt.actual[STIM] == 1
    del lab.orders[:]
    obs = tracker.read(frame(3, lab, rax, port, medivac))
    attempt.observe(obs)
    assert STIM not in attempt.actual
    assert obs.training.marines == Production(2, 2, 0, 1)
    lab.orders.add(ability_id=730, progress=0.1)
    marine.health = 10
    obs = tracker.read(frame(5, lab, rax, port, marine, medivac))
    assert obs.training.disrupted
    attempt.observe(obs)
    assert attempt.actual[STIM] == 5
    obs = tracker.read(frame(10, dead=[4, 7, 9, 5]))
    assert obs.training.marines == Production(2, 0, 2, 0)
    assert obs.training.medivacs == Production(1, 0, 1, 0)
    assert not tracker.read(frame(10 + round(9 * LOOPS))).training.disrupted
