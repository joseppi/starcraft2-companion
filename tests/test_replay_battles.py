"""Spatial grouping, attribution and the native Replay map report controls."""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QSlider
from test_browsing import event, game

from companion.browsing import battle_reports, match_data, replay_map
from companion.browsing.icons import BrowseArt
from companion.browsing.report_cards import replay_rect
from companion.opponents.tracker import FPS
from companion.replay_battles import QUIET, Battle, Loss, battles
from companion.replay_field import FieldRecorder, Mark
from companion.replay_timeline import build_timelines
from companion.timeline import Pack


def test_preserve_entire_moving_fight_and_close_after_local_quiet():
    # The battle lasts much longer than the old ten-second window and crosses the map.
    moving = tuple(Loss(i * (QUIET - 1), 2, "Marine", 10 + 10 * i, 50) for i in range(6))
    other = Loss(moving[2].frame, 5, "Drone", 30, 80)
    again = Loss(moving[-1].frame + QUIET, 5, "Queen", 60, 50)
    first, raid, last = battles((*moving[:3], other, *moving[3:], again), again.frame + 5)
    assert first.losses == moving and first.closed == again.frame
    assert first.at(moving[3].frame).losses == moving[:4]
    assert first.at(moving[3].frame).center == (35, 50)
    assert first.at(first.closed - 1).closed is None
    assert first.at(first.closed).counts(2) == {"Marine": 6}
    assert raid.losses == (other,) and raid.closed == moving[3].frame + 1
    assert raid.at(other.frame - 1) is None
    assert last.losses == (again,) and last.closed == again.frame + 5
    assert last.at(last.closed) == last


def test_tracker_damage_bridges_a_gap_without_adding_losses_or_changing_the_killer():
    lib, first, second, base = (i << 18 for i in range(1, 5))
    events = [
        event("UnitBornEvent", 0, lib, 2, "Liberator", location=(30, 30)),
        event("UnitBornEvent", 0, first, 5, "Drone"),
        event("UnitBornEvent", 0, second, 5, "Drone"),
        event("UnitBornEvent", 0, base, 5, "Hatchery", location=(30, 30)),
        event("UnitDiedEvent", 10, first, killer_pid=2, killing_unit_id=lib, location=(31, 31)),
        event("UnitPositionsEvent", 90, positions=[(1, (30, 30))]),
        event("UnitDiedEvent", 150, second, killer_pid=2, killing_unit_id=lib, location=(32, 31)),
        event("UnitBornEvent", 170, 5 << 18, 5, "Drone", location=(31, 31)),
        event("UnitPositionsEvent", 180, positions=[(4, (30, 30)), (3, (31, 31))]),
        event("UnitTypeChangeEvent", 190, lib, 2, "LiberatorAG", location=(30, 30)),
    ]
    recorder = FieldRecorder()
    build_timelines(events, origin="c" * 64, players=(2, 5), end=500, recorder=recorder)
    field = recorder.finish()
    assert [(m.frame, m.tag) for m in field.contacts] == [(90, lib)]
    (raid,) = field.battles(500)
    assert raid.at(10 + QUIET).closed is None
    assert raid.at(149).counts(5) == {"Drone": 1}
    assert raid.counts(5) == {"Drone": 2} and raid.attacker == "Liberator"
    assert raid.last == 150 and raid.closed == 150 + QUIET


def test_damage_extends_only_the_nearest_live_fight_and_cannot_move_or_revive_it():
    losses = (Loss(10, 2, "Marine", 10, 20), Loss(15, 5, "Zergling", 29, 20))
    contacts = (
        Mark(5, 5, "Queen", 90, 90, "army"),
        Mark(90, 5, "Queen", 19, 20, "army"),  # Within range of both, closer to the first.
        Mark(140, 2, "Marine", 28, 20, "army"),  # The second is over.
        Mark(170, 5, "Queen", 11, 20, "army"),
        Mark(170 + QUIET, 5, "Queen", 10, 20, "army"),
    )
    assert not battles((), 500, contacts=contacts)
    assert battles(losses, 500, contacts=contacts[:3])[0].closed == 90 + QUIET
    first, second = battles(losses, 500, contacts=contacts)
    assert first.closed == 170 + QUIET and second.closed == 15 + QUIET
    assert first.losses == losses[:1] and first.center == (10, 20)
    assert second.losses == losses[1:]
    assert first.at(first.closed - 1).closed is None
    assert first.at(first.closed) == first
    assert battles(losses, 190, contacts=contacts[:4])[0].closed == 190


def test_nearest_front_wins_and_a_same_frame_chain_does_not_span_the_map():
    losses = tuple(Loss(10, 5, "Drone", x, 20) for x in (0, 18, 10, 9, 27, 37))
    a, b, c = battles(losses, 200)
    assert a.losses == losses[:1]
    assert b.losses == losses[1:5]
    assert c.losses == losses[5:]
    assert Battle(26, losses).label == "Z" and Battle(27, losses).label == "AA"
    assert not battles((), 200)


def test_army_casualties_widen_an_engagement_without_swallowing_worker_raids():
    losses = (
        Loss(1, 2, "Marine", 10, 50),
        Loss(2, 5, "Zergling", 11, 50),
        Loss(3, 5, "Drone", 11, 65, 77, "Liberator"),
        Loss(4, 5, "Drone", 12, 65, 77, "Liberator"),
        Loss(5, 2, "Medivac", 29, 50),
        Loss(6, 5, "Corruptor", 28, 51),
    )
    battle, raid = battles(losses, 200)
    assert battle.losses == losses[:2] + losses[4:]
    assert raid.losses == losses[2:4] and raid.attacker == "Liberator"
    assert battle.at(4).losses == losses[:2]
    assert battle.closed == 6 + QUIET and raid.closed == 4 + QUIET


def test_isolated_kills_and_distant_armies_stay_independent():
    first = Loss(1, 2, "Marine", 0, 0)
    distant = Loss(2, 5, "Zergling", 14, 0)
    assert len(battles((first, distant), 200)) == 2
    # Each link is in reach of the previous casualty, but the last is off the front.
    chain = tuple(Loss(20, 2, "Marine", x, 20) for x in (0, 1, 18, 35))
    west, east = battles(chain, 200)
    assert west.losses == chain[:3] and east.losses == chain[3:]


@pytest.mark.parametrize(
    "positions", [(0, 1, 15, 16), (0, 15, 1, 16), (0, 15, 16, 1), (0, 17, 19, 1)]
)
def test_two_flanks_form_one_fight_regardless_of_which_takes_the_first_hits(positions):
    flank = tuple(Loss(i, 2, "Marine", x, 20) for i, x in enumerate(positions))
    (battle,) = battles(flank, 500)
    assert battle.losses == flank
    assert battle.at(1).losses == flank[:2] and battle.at(1).closed is None
    assert battle.closed == flank[-1].frame + QUIET


def test_new_battle_cannot_pull_in_closed_fights_workers_or_supply():
    losses = (
        Loss(0, 2, "Marine", 5, 20),
        Loss(10, 5, "Drone", 35, 20),
        Loss(20, 5, "Overlord", 20, 35),
        Loss(QUIET - 1, 2, "Marine", 20, 20),
        Loss(QUIET, 5, "Zergling", 21, 20),
    )
    old, worker, supply, battle = battles(losses, 500)
    assert old.closed == QUIET
    assert worker.losses == losses[1:2] and supply.losses == losses[2:3]
    assert battle.losses == losses[3:]


def test_confirm_one_attacker_only_by_recorded_live_enemy_tag():
    lib = (70 << 18) + 1
    second = (71 << 18) + 1
    events = [
        event("UnitBornEvent", 0, lib, 2, "Liberator"),
        event("UnitBornEvent", 0, second, 2, "Liberator"),
        event("UnitTypeChangeEvent", 10, lib, 2, "LiberatorAG"),
        event("UnitBornEvent", 10, 99, 5, "Queen"),
        event("UnitInitEvent", 10, 101, 2, "Marine"),
    ]
    for n, killer in enumerate((lib, lib, second, 99, lib + 1, 101, None, lib, lib)):
        events.append(event("UnitBornEvent", 20, 200 + n, 5, "Drone"))
        events.append(
            event(
                "UnitDiedEvent",
                30 + n,
                200 + n,
                killing_unit_id=killer,
                killer_pid=2 if n != 7 else 5,
                location=(8, 8) if n != 8 else None,
            )
        )
    field = FieldRecorder()
    _, track = build_timelines(
        sorted(events, key=lambda e: e.frame),
        origin="b" * 64,
        players=(2, 5),
        end=200,
        recorder=field,
    )
    (fight,) = battles(field.finish().losses, 200)
    assert fight.at(31).attacker == "Liberator" and fight.at(31).harass
    assert fight.at(31).counts(5) == {"Drone": 2}
    assert not fight.at(32).attacker  # Two different Liberators.
    assert [m.killer_tag for m in fight.losses] == [lib, lib, second, None, None, None, None]
    assert not fight.attacker
    # The unlocated death is in the timeline but cannot be placed in a battle.
    assert len(track.losses) == 8 and len(fight.losses) == 7


@pytest.fixture
def viewer(app, service, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(replay_map, "monotonic", lambda: clock[0])
    monkeypatch.setattr(battle_reports, "monotonic", lambda: clock[0])
    events = [event("UnitBornEvent", 1, 33, 2, "Liberator")]
    for tag, (frame, pid, name, xy) in enumerate(
        (
            (100, 5, "Drone", (24, 88)),
            (102, 2, "Marine", (75, 50)),
            (105, 2, "Marauder", (65, 20)),
            (125, 5, "Drone", (26, 88)),
            (140, 5, "Zergling", (76, 52)),
        ),
        40,
    ):
        events.append(event("UnitBornEvent", 1, tag, pid, name))
        events.append(
            event(
                "UnitDiedEvent",
                frame,
                tag,
                killer_pid=7 - pid,
                killing_unit_id=33 if name == "Drone" else None,
                location=xy,
            )
        )
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **k: game(events=events))
    match = match_data.decode(b"reports")
    axis = QSlider()
    axis.setRange(0, match.end)
    view = SimpleNamespace(
        service=service, jobs=SimpleNamespace(cancel=lambda key: None), remember=lambda match: None
    )
    r = replay_map.ReplayMap(view, axis)
    r.resize(1366, 768)
    r.match = match
    pack = Pack("")
    r.bind_art({race: BrowseArt(pack, race) for race in ("Terran", "Zerg")})
    r.controls.bind(match, r.colors)
    terrain = SimpleNamespace(image=None, bounds=(0, 0, 120, 120))
    r.ready((match, terrain, match.battlefield.battles(match.end)))
    r.show()
    app.processEvents()
    monkeypatch.setattr(r.reports.rows, "hovered", lambda: None)
    try:
        yield r, r.reports, clock
    finally:
        r.clear()
        r.close()
        r.deleteLater()
        app.processEvents()


def click_card(panel, number, *, replay=False):
    row = next(i for i, card in enumerate(panel.cards) if card.battle.number == number)
    item = panel.rows.item(row)
    panel.rows.scrollToItem(item)
    rect = panel.rows.visualItemRect(item)
    point = replay_rect(rect).center() if replay else rect.topLeft() + QPoint(56, 16)
    QTest.mouseClick(panel.rows.viewport(), Qt.LeftButton, pos=point)


def test_every_fight_updates_and_scrubbing_hides_future_results(viewer, app):
    r, panel, _ = viewer
    r.scrub(110)
    assert [c.totals for c in panel.cards] == [(0, 1), (1, 0), (1, 0)]
    assert not panel.completed and not panel.history.isEnabled()
    r.scrub(140)
    assert [c.totals for c in panel.cards] == [(0, 2), (1, 1), (1, 0)]
    assert panel.cards[0].source == "Liberator"
    assert len(r.camera.reports) == 3 and all(c.live for c in panel.cards)
    r.scrub(125 + QUIET - 1)
    assert [b.number for b in r.camera.reports] == [1, 2]
    r.scrub(125 + QUIET)
    assert [c.battle.number for c in panel.cards] == [2, 1]  # Singleton C is in History.
    assert len(panel.completed) == 2 and panel.cards[0].live and not panel.cards[1].live
    assert [b.number for b in r.camera.reports] == [2]
    r.scrub(260)
    assert not r.camera.reports and len(panel.cards) == 2
    panel.history.click()
    assert [c.battle.number for c in panel.cards] == [2, 1, 3]
    assert panel.cards[2].title == "Marauder lost"
    r.camera.grab()
    assert not r.camera.reports and not r.camera.report_hits
    r.scrub(110)
    assert not panel.history.isChecked() and not panel.completed
    assert panel.cards[0].totals == (0, 1)
    r.scrub(99)
    app.processEvents()
    assert not panel.cards and not r.camera.reports and not panel.expiry.isActive()


def test_closed_pin_stops_accepting_clicks_before_repaint_and_history_keeps_live_pin(viewer):
    r, panel, _ = viewer
    r.scrub(125 + QUIET - 1)
    r.camera.grab()
    old = next(rect for rect, n in r.camera.report_hits if n == 1)
    r.scrub(125 + QUIET)
    QTest.mouseClick(r.camera, Qt.LeftButton, pos=old.center())
    assert r.camera.focused is None
    panel.history.click()
    assert [b.number for b in r.camera.reports] == [2]
    r.camera.grab()
    ((live, number),) = r.camera.report_hits
    assert number == 2
    QTest.mouseClick(r.camera, Qt.LeftButton, pos=live.center())
    assert not panel.history.isChecked() and r.camera.focused == 2
    assert [b.number for b in r.camera.reports] == [2]


def test_title_and_map_label_toggle_location_without_seeking(viewer, app):
    r, panel, _ = viewer
    r.scrub(260)
    app.processEvents()
    click_card(panel, 1)
    assert r.camera.focused == 1 and r.camera.zoom > 1
    assert [b.number for b in r.camera.reports] == [1]
    assert r.camera.center.x() == pytest.approx(25 / 120)
    assert r.camera.center.y() == pytest.approx(1 - 88 / 120)
    assert r.axis.value() == 260 and not r.timer.isActive()
    click_card(panel, 1)
    assert r.camera.center == QPointF(0.5, 0.5)
    assert r.camera.focused is None and r.camera.zoom == 1
    assert not r.camera.reports
    r.scrub(140)
    r.camera.grab()
    pin = next(rect for rect, n in r.camera.report_hits if n == 1)
    QTest.mouseClick(r.camera, Qt.LeftButton, pos=pin.center())
    assert r.camera.focused == 1
    click_card(panel, 2)
    assert r.camera.focused == 2 and r.camera.center.x() > 0.5
    r.controls.fit.click()
    assert r.camera.focused is None and r.camera.zoom == 1
    click_card(panel, 1)
    r.scrub(99)
    assert r.camera.focused is None and not panel.cards


@pytest.mark.parametrize("rate", [1, 8])
def test_expiration_uses_wall_time_even_when_paused(viewer, rate):
    r, panel, clock = viewer
    r.controls.speed.setCurrentIndex(r.controls.speed.findData(rate))
    r.scrub(130)
    r.start()
    clock[0] = 6 / rate
    r.tick()
    assert r.axis.value() > 252 and len(panel.cards) == 2
    assert not r.camera.reports
    r.pause()
    clock[0] += 7.9
    panel.expire()
    assert all(0 < panel.rows.alpha(c) < 1 for c in panel.cards)
    clock[0] += 0.2
    panel.expire()
    assert not panel.cards and not panel.expiry.isActive() and not r.camera.reports
    panel.history.click()
    assert len(panel.cards) == 3
    assert all(panel.rows.alpha(c) == 1 for c in panel.cards)


def test_inspecting_one_card_does_not_hold_other_notifications(viewer, monkeypatch):
    r, panel, clock = viewer
    r.scrub(260)
    monkeypatch.setattr(panel.rows, "hovered", lambda: 1)
    clock[0] = 9
    panel.expire()
    assert [c.battle.number for c in panel.cards] == [1]
    click_card(panel, 1)
    monkeypatch.setattr(panel.rows, "hovered", lambda: None)
    clock[0] = 20
    panel.expire()
    assert len(panel.cards) == 1
    click_card(panel, 1)
    clock[0] = 29
    panel.expire()
    assert not panel.cards and r.camera.zoom == 1


def test_replay_stops_at_close_and_back_restores_exact_cursor(viewer):
    r, panel, clock = viewer
    r.scrub(700)
    assert not panel.cards
    r.start()
    panel.history.click()
    assert not r.timer.isActive()
    click_card(panel, 1)
    click_card(panel, 1, replay=True)
    assert r.timer.isActive() and r.camera.focused == 1
    assert not panel.history.isChecked() and panel.back.isVisible()
    assert r.axis.value() == 100 - round(2 * FPS) and not panel.cards
    clock[0] = 3
    r.tick()
    assert r.axis.value() == 125 + QUIET and not r.timer.isActive()
    assert panel.cards[-1].totals == (0, 2)
    panel.back.click()
    assert r.axis.value() == 700 and not panel.back.isVisible() and not r.timer.isActive()
    panel.history.click()
    click_card(panel, 2, replay=True)
    r.scrub(800)
    assert not panel.back.isVisible() and r.stop_at is None and r.axis.value() == 800


def test_report_column_uses_spare_space_and_respects_manual_widths(viewer, app):
    r, panel, _ = viewer
    r.scrub(125 + QUIET - 1)
    app.processEvents()
    assert r.camera.viewport().width() == r.stage.height() == 768
    assert panel.width() >= 260 and not r.split.rosters[1].reserved
    assert len(r.camera.reports) == 2
    r.resize(930, 768)
    app.processEvents()
    assert r.camera.viewport().width() == r.camera.width()
    assert r.split.rosters[1].reserved and panel.width() < 140
    assert r.split.rosters[1].alive.height() > 0
    assert panel.geometry().top() >= r.split.rosters[1].alive.geometry().bottom()
    r.split.moveSplitter(160, 1)
    manual = r.split.preferred
    r.resize(1920, 1080)
    app.processEvents()
    assert tuple(r.split.sizes()[::2]) == manual
    assert len(r.camera.reports) == 2 and not r.split.rosters[1].reserved
    assert panel.geometry().left() > r.split.map_slot.x() + r.camera.geometry().right()
    r.clear()
    assert not panel.isVisible() and not panel.expiry.isActive()
    assert not r.camera.reports and not r.camera.focused


def test_five_fights_fit_together_and_restore_detail_when_there_is_room(viewer, app):
    r, panel, _ = viewer
    losses = [Loss(50, 2, "Marine", 10 + 20 * i, 60) for i in range(5)]
    panel.bind(battles(losses, 300))
    r.scrub(75)
    app.processEvents()
    rows = panel.rows
    assert len(panel.active) == len(r.camera.reports) == rows.count() == 5
    assert rows.viewport().rect().contains(rows.visualItemRect(rows.item(4)))
    small = rows.visualItemRect(rows.item(0)).height()
    r.resize(1920, 1080)
    app.processEvents()
    assert rows.visualItemRect(rows.item(0)).height() > small
    assert rows.viewport().rect().contains(rows.visualItemRect(rows.item(4)))
    click_card(panel, 5)
    assert r.camera.focused == 5 and r.camera.center.x() > 0.5
    QTest.keyClick(rows, Qt.Key_Return)
    assert r.camera.focused is None and r.camera.zoom == 1


def test_focus_survives_closing_a_single_loss_or_history_until_fit(viewer, app):
    r, panel, clock = viewer
    r.scrub(110)
    click_card(panel, 3)
    r.start()
    clock[0] += 1
    r.tick()
    assert panel.cards[-1].battle.number == r.camera.focused == 3
    assert not panel.cards[-1].live and 3 not in panel.deadlines
    assert [b.number for b in r.camera.reports] == [3]
    QTest.keyClick(r.camera, Qt.Key_Home)
    assert not r.camera.reports
    assert [c.battle.number for c in panel.cards] == [2, 1]
    r.scrub(900)
    panel.history.click()
    app.processEvents()
    click_card(panel, 1)
    panel.history.click()
    assert len(panel.cards) == 1 and panel.cards[0].battle.number == 1
    assert [b.number for b in r.camera.reports] == [1]
    click_card(panel, 1)
    assert not panel.cards and not r.camera.reports and r.camera.zoom == 1
