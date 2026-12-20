"""Production uses physical creator IDs, never the number of available buildings."""

from datetime import datetime
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage

from companion.model import Build, Cue, Producer
from companion.planning.benchmarks import milestones
from companion.planning.cards import loss_tint
from companion.planning.counts import Recording, producers_for, unreplaced_losses
from companion.planning.history import monochrome, state_at
from companion.planning.inspection import inspect_opening
from companion.planning.producers import extract_producers
from companion.planning.spec import LOOPS


def event(name, frame, tag, raw="", *, parent=None, pos=(0, 0), player=1):
    return SimpleNamespace(
        name=f"Unit{name}Event",
        unit_id=tag,
        control_pid=player,
        unit_type_name=raw,
        producer_id=parent,
        location=pos,
        frame=frame,
    )


def test_physical_creators_and_deaths_survive_serialization():
    events = [
        event("Born", 0, 1, "CommandCenter"),
        event("Born", 0, 2, "SCV"),
        event("Born", 100, 3, "SCV", parent=1),
        event("Init", 130, 4, "Barracks"),
        event("Init", 190, 5, "Barracks"),
        event("Done", 400, 4),
        event("Done", 420, 5),
        event("Born", 530, 6, "Marine", parent=5),
        event("Born", 530, 7, "Marine", parent=4),
        event("Born", 530, 8, "Marine", parent=5),
        event("Born", 530, 9, "Marine", player=2),
        event("Died", 620, 8),
        event("Born", 690, 10, "Reaper", parent=4),
        event("Died", 710, 4),
        event("Born", 712, 11, "Marine", parent=5),
    ]
    cc, first, second = extract_producers(events, 1, 711)
    assert cc.births == [(100, "SCV")]
    assert first.births == [(530, "Marine"), (690, "Reaper")]
    assert second.births == [(530, "Marine")] * 2
    assert second.deaths == {1: 620} and not first.deaths
    assert Producer.model_validate_json(second.model_dump_json()) == second
    assert [state_at(first, f) for f in (100, 130, 400, 710)] == [
        "Planned",
        "Under construction",
        "Complete",
        "Destroyed",
    ]


def test_invalid_production_records_cannot_move_a_loss_to_another_unit():
    for data in (
        {"births": [(50, "Marine"), (35, "Marine")]},
        {"births": [(50, "Marine")], "deaths": {1: 80}},
        {"births": [(50, "Marine")], "deaths": {0: 42}},
        {"births": [(50, "Medivac")]},
    ):
        with pytest.raises(ValueError):
            Producer(kind="Barracks", start=10, ready=30, **data)


def test_addon_changes_follow_the_landing_and_the_original_base():
    events = [
        event("Born", 0, 1, "CommandCenter"),
        event("Born", 10, 2, "Barracks", pos=(12, 14)),
        event("Born", 20, 3, "Factory", pos=(28, 30)),
        event("Init", 21, 4, "BarracksReactor", pos=(15, 14)),
        event("Done", 32, 4),
        event("TypeChange", 35, 2, "BarracksFlying"),
        event("TypeChange", 35, 4, "Reactor"),
        event("TypeChange", 38, 3, "FactoryFlying"),
        event("TypeChange", 62, 3, "Factory"),
        event("TypeChange", 63, 4, "FactoryReactor"),
        event("Born", 76, 8, "HellionTank", parent=3),
        event("TypeChange", 81, 8, "Hellion"),
        SimpleNamespace(
            frame=100,
            name="CommandEvent",
            ability_name="UpgradeToOrbitalCommand",
            player=SimpleNamespace(pid=1),
        ),
        event("TypeChange", 660, 1, "OrbitalCommand"),
    ]
    cc, barracks, factory = extract_producers(events, 1, 700)
    assert cc.attachments == [(100, "Orbital Command", 660)]
    assert barracks.attachments == [(21, "Reactor", 32), (35, "", None)]
    assert factory.attachments == [(63, "Reactor", 32)]
    assert factory.births == [(76, "Hellbat")]
    assert state_at(factory, 45) == "Flying" and state_at(factory, 63) == "Complete"


def test_unattributed_completions_are_never_assigned_to_the_only_producer():
    events = [
        event("Born", 0, 1, "CommandCenter"),
        event("Born", 3, 2, "Barracks"),
        event("Born", 4, 3, "Marine"),
        event("Init", 8, 4, "Starport"),
        event("Died", 14, 4),
    ]
    cc, barracks, port = extract_producers(events, 1, 100)
    assert not barracks.births and not barracks.complete_history
    assert cc.complete_history and port.complete_history
    assert state_at(port, 14) == "Canceled"


def test_short_game_without_benchmark_still_has_production():
    events = [
        event("Born", 0, 1, "CommandCenter"),
        event("Born", 0, 2, "SCV"),
        event("Born", 110, 3, "SCV", parent=1),
    ]
    terran = SimpleNamespace(pid=1)
    game = SimpleNamespace(
        frames=360,
        events=events,
        tracker_events=events,
        players=[terran, SimpleNamespace(pid=2, name="Other")],
        date=datetime(2026, 8, 3),
    )
    b = Build(
        name="Short game", source="Replay", cues=[Cue(at=10, structure="Supply Depot")], cutoff=15
    )
    inspect_opening(game, terran, b)
    b = Build.model_validate_json(b.model_dump_json())
    assert not milestones(b)
    assert producers_for(b)[0].births == [(110, "SCV")]
    b.cues[0].at = 12
    assert not producers_for(b)


def test_tint_keeps_alpha_and_recognizes_modes_and_replacements():
    image = QImage(2, 1, QImage.Format.Format_ARGB32)
    image.fill(QColor(4, 100, 200, 125))
    image.setPixelColor(1, 0, QColor(0, 0, 0, 0))
    tint = loss_tint(image)
    assert tint.pixelColor(0, 0).red() > image.pixelColor(0, 0).red() == 4
    for icon in (monochrome(image), tint):
        assert icon.pixelColor(0, 0).alpha() == 125
        assert icon.pixelColor(1, 0).alpha() == 0
    track = Recording(
        {
            "Hellion": ([25], [71]),
            "Hellbat": ([71], []),
            "Marine": ([31, 31, 90], [70, 72]),
            "MULE": ([12], [50]),
            "Marauder": ([74], []),
        },
        {},
    )
    assert unreplaced_losses(track, 74 / LOOPS) == {"Marine": 31}
    assert unreplaced_losses(track, 90 / LOOPS) == {}
    assert unreplaced_losses(track, 69 / LOOPS) == {}


def test_hellbat_loss_persists_through_mode_switch_until_a_new_unit_finishes():
    track = Recording(
        {
            "Hellion": ([20, 20, 80], [35, 60]),
            "Hellbat": ([35, 60], [50]),
        },
        {},
    )
    assert unreplaced_losses(track, 35 / LOOPS) == {}
    assert unreplaced_losses(track, 60 / LOOPS) == {"Hellbat": 20}
    assert unreplaced_losses(track, 80 / LOOPS) == {}
