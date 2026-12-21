"""Practice labels and exact seeks stay local to the archived bot replay."""

import json

import test_ticket_browser as browser
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_browsing_ui import opened

from companion.browsing.tickets import Deck, Filters
from companion.cards import ReplayCard
from companion.model import precise
from companion.opponents.tracker import FPS
from companion.play.spectate import keep_match

local_game = browser.local_game


def annotate(service, origin, trial, *, variant, checkpoints=True):
    cards = next(pair for pair in service.practice_history.cards() if pair[0].origin == origin)
    left, right = cards
    data = {
        "version": 1,
        "origin": origin,
        "map_name": left.map_name,
        "trial": trial,
        "variant": variant,
        "end": left.frames,
        "sides": [
            {
                "pid": left.pid,
                "race": left.race,
                "player": "Sun",
                "strategy": "Pressure",
                "opening": "Reactor Hellions",
            },
            {
                "pid": right.pid,
                "race": right.race,
                "player": "Moon",
                "strategy": "Timing",
                "opening": "Pool first · Ling–Bane",
            },
        ],
    }
    if checkpoints:
        data["checkpoints"] = [
            {"kind": "wall", "frame": 125, "note": "The wall starts."},
            {"kind": "formation", "frame": 660, "note": "The Marine is ready."},
            {"kind": "contact", "frame": 1025, "note": "First contact."},
            {"kind": "reinforcement", "frame": 3101, "note": "The next wave arrives."},
            {"kind": "outcome", "frame": left.frames, "note": "End of recording."},
        ]
    path = service.folder / "practice" / "bot-matches" / "reviews" / f"{origin}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_trial_search_and_card_keep_the_real_recording_identity(service, local_game):
    path, first = local_game
    archive = service.practice_history
    keep_match(archive, path)
    annotate(service, first, "02", variant="Open ramp")
    path.write_bytes(b"MPQ second game")
    second = keep_match(archive, path)
    annotate(service, second, "03", variant="Raised ramp", checkpoints=False)
    path.write_bytes(b"MPQ legacy game")
    legacy = keep_match(archive, path)
    deck = Deck.read(None, archive, {}, saved=True, history=True, folder=service.folder)

    def keys(query):
        return {t.key for t in deck.search(Filters(query=query), replays=True).rows}

    assert keys("02") == {first}  # Every replay is dated in February.
    assert keys("Early Map trial 03") == keys("raised") == {second}
    assert not keys("Early Map trial 01")
    assert not keys("trial 2024")
    assert keys("2024") == {first, second, legacy}
    assert keys("Sun vs Moon") == keys("moon VS. sun") == {first, second}
    assert not keys("Sun vs Sun")
    assert not keys("Hellions vs Moon")
    assert not keys("Sun vs Timing")
    assert keys("Terran Zerg pressure Timing") == keys("Ling-Bane") == {first, second}
    assert keys("Alpha vs Beta") == {first, second, legacy}
    reviewed = next(t for t in deck.replays if t.key == first)
    assert keys(reviewed.review.title) == {first}
    assert reviewed.description.startswith(reviewed.review.title)
    card = ReplayCard.from_ticket(reviewed)
    assert card.map_name == "Early Map 02 · Bots"
    assert "Terran vs Zerg" in card.subtitle and "Open ramp" in card.subtitle
    assert [side.player for side in card.players] == ["Alpha", "Beta"]
    assert [side.player for side in card.review.sides] == ["Sun", "Moon"]
    assert not next(t for t in deck.replays if t.key == legacy).review
    ordinary = Deck.read(None, archive, {}, saved=True, folder=service.folder)
    assert all(t.review is None for t in ordinary.replays)
    assert not ordinary.search(Filters(query="Reactor Hellions"), replays=True).rows


def test_checkpoints_pause_seek_and_clear_on_switch(app, service, local_game):
    path, origin = local_game
    archive = service.practice_history
    keep_match(archive, path)
    original = archive.original(origin)
    snapshot = archive.snapshot(origin)
    note = annotate(service, origin, "02", variant="Open ramp")
    contents = note.read_bytes()
    path.write_bytes(b"MPQ match without notes")
    other = keep_match(archive, path)
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.resize(1440, 900)
        window.show_tickets(True, replays=True, history=True, key=origin)
        page = browser.selected(app, window, True, origin)
        details = page.details
        bar = details.review
        axis = details.comparison.axis
        assert details.title.text() == "Early Map 02 · Bots"
        assert details.title.toolTip() == page.selected.review.title
        browser.until(app, lambda: details.width() >= 930)
        assert "Open ramp" in details.subtitle.text()
        assert bar.isVisible() and len(bar.buttons) == 5
        details.overview_button.click()
        bar.buttons["formation"].click()
        assert axis.value() == 660 and details.comparison.isVisible()
        details.map_button.click()
        replay = details.replay_map
        browser.until(app, lambda: replay.camera.field is not None)
        assert replay.camera.frame == 660
        for point in reversed(page.selected.review.checkpoints):
            replay.controls.play.click()
            assert replay.timer.isActive()
            button = bar.buttons[point.kind]
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            assert button.isChecked() and not replay.timer.isActive()
            assert (
                axis.value() == replay.controls.track.value() == replay.camera.frame == point.frame
            )
            assert precise(point.frame / FPS) in bar.note.text()
            assert point.note in bar.note.text() and point.note in button.toolTip()
        bar.buttons["wall"].click()
        assert bar.buttons["wall"].isChecked()
        axis.setValue(124)
        assert not any(b.isChecked() for b in bar.buttons.values())
        assert "The wall starts." not in bar.note.text()
        window.resize(1020, 742)
        browser.until(app, details.second_side.isVisible)
        for label, side in zip(
            (details.subtitle, details.second_side), page.selected.review.sides, strict=True
        ):
            assert label.fitted()[1] == side.label
        window.show_tickets(True, replays=True, history=True, key=other)
        browser.selected(app, window, True, other)
        assert not bar.isVisible() and not bar.buttons and not details.second_side.isVisible()
        assert not bar.note.text() and not bar.note.toolTip()
        assert details.title.text() == "Alpha vs Beta"
        assert "Sun" not in details.title.toolTip()
    assert archive.original(origin) == original
    assert archive.snapshot(origin) == snapshot
    assert note.read_bytes() == contents
    assert len(archive.cards()) == 2 and not service.replays.cards()


def test_trial_ids_do_not_match_letters_in_other_game_titles(service, local_game):
    path, _ = local_game
    archive = service.practice_history
    for trial in ("A", "B"):
        path.write_bytes(b"MPQ bot match " + trial.encode())
        annotate(service, keep_match(archive, path), trial, variant="Fast expansion")
    deck = Deck.read(None, archive, {}, saved=True, history=True, folder=service.folder)
    for trial in ("A", "B"):
        query = Filters(query=f"trial {trial.lower()} expansion")
        assert [t.review.trial for t in deck.search(query, replays=True).rows] == [trial]


def test_optional_opening_and_economy_can_share_one_frame(app, service, local_game):
    path, origin = local_game
    keep_match(service.practice_history, path)
    review = annotate(service, origin, "A", variant="Fast expansion", checkpoints=False)
    data = json.loads(review.read_bytes())
    data["checkpoints"] = [
        {"kind": "opening", "frame": 512, "note": "The Barracks is complete."},
        {"kind": "economy", "frame": 512, "note": "Check the worker count."},
    ]
    review.write_text(json.dumps(data), encoding="utf-8")
    with opened(app, service) as window:
        window.scan_replays = False
        window.show_tickets(True, replays=True, history=True, key=origin)
        details = browser.selected(app, window, True, origin).details
        bar = details.review
        assert list(bar.buttons) == ["opening", "economy"]
        for point in data["checkpoints"]:
            key = point["kind"]
            control = bar.buttons[key]
            assert key.capitalize() in control.text()
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            assert details.comparison.axis.value() == 512
            assert point["note"] in bar.note.text()
            assert [kind for kind, b in bar.buttons.items() if b.isChecked()] == [key]
