import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools.replay_bots import field_practice as fp


def test_receipt_requires_exact_marker(tmp_path, monkeypatch):
    review = fp.Review(fp.ROSTER[0], tmp_path)
    review.status = tmp_path / "status.json"
    review.verify()
    with pytest.raises(RuntimeError, match="Missing"):
        review.verify(required=True)
    for wrong in (None, dict(review.selection, slot="2"), dict(review.selection, strategy="Macro")):
        review.status.write_bytes(fp.encode({"loop": 10, "field_practice": wrong}))
        with pytest.raises(RuntimeError, match="confirm"):
            review.verify()
    proof = tmp_path / "confirmed.json"
    assert not proof.exists()
    monkeypatch.setattr(fp.replay_match, "active_script", lambda: review.status)
    review.status.write_bytes(fp.encode({"loop": 11, "field_practice": review.selection}))
    review.verify(required=True)
    assert json.loads(proof.read_bytes())["field_practice"] == review.selection


@pytest.mark.parametrize(
    "extra",
    [
        {"paced": True},
        {"opening_only": True},
        {"stepped": True},
        {"continuation": {}},
        {"adaptation": {}},
    ],
)
def test_transport_rejects_mixed_modes(tmp_path, extra):
    with (
        pytest.raises(ValueError, match="standalone"),
        fp.replay_match.worker(tmp_path, {}, None, None, field_practice=fp.ROSTER[0], **extra),
    ):
        pytest.fail("unexpected worker")


def test_unknown_or_wrong_plan_rejected():
    for row in (fp.ROSTER[0], dict(fp.ROSTER[0], case="other")):
        with pytest.raises(ValueError, match="Unreviewed"):
            fp.validate_selection(row, {})


@pytest.mark.parametrize("minutes,stopped", [(0, False), (1, True)])
def test_stop_only_on_explicit_cap_or_result(tmp_path, monkeypatch, minutes, stopped):
    review = fp.Review(fp.ROSTER[0], tmp_path)
    review.status = tmp_path / "status.json"
    review.status.write_bytes(fp.encode({"loop": 2000, "field_practice": review.selection}))
    monkeypatch.setattr(fp.replay_match, "active_script", lambda: review.status)
    review.bot = Mock()
    review.human = Mock(loop=2000)
    game = Mock(status=fp.sc.in_game)
    game.observe.side_effect = [Mock(player_result=[]), Mock(player_result=[1])]
    monitor = Mock()
    save = Mock()
    monkeypatch.setattr(fp.watch, "_save", save)
    monkeypatch.setattr(fp.time, "sleep", lambda _: None)
    review.play(game, monitor, minutes)
    assert monitor.call_count == int(not stopped)
    save.assert_called_once_with([review.human, review.bot], tmp_path / "drill.SC2Replay", stopped)


def test_rematch_needs_confirmation_and_respects_filter(monkeypatch, tmp_path):
    plan = {"player": "Example", "race": "Zerg", "map_name": "Map", "against": "Terran"}
    entry = (fp.ROSTER[0], plan, "Tip")
    answers = iter(["H17F-1", "", "T", "R", "A", "R", "", "Q"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(
        fp, "options", lambda root, race, approved: {} if race else {"H17F-1": entry}
    )
    run = Mock()
    monkeypatch.setattr(fp, "run", run)
    fp.menu(SimpleNamespace(root=tmp_path, race=None, approved=[], minutes=0), tmp_path)
    assert run.call_count == 2


@pytest.fixture
def selection(monkeypatch):
    from tools.replay_bots import field_strategy

    def make(strategy):
        plan = {"race": "Zerg", "against": "Terran"}
        row = {
            "case": "Example",
            "slot": "1",
            "strategy": strategy,
            "plan_sha256": fp.digest(fp.encode(plan)),
        }
        monkeypatch.setattr(field_strategy, "ROSTER", (row,))
        return plan, {"stepped": False, "step": 4, "field_practice": row}

    return make


@pytest.mark.parametrize(
    "name,group,escort,bust",
    [
        ("Macro", "Macro", False, False),
        ("Standard", "Standard", False, False),
        ("Timing", "Timing", False, False),
        ("All-in", "All-in", False, False),
        ("RampEscort", None, True, False),
        ("NaturalBust", None, False, True),
        ("OracleGround", "Oracle ground", False, False),
    ],
)
def test_review_routes_only_the_exact_source_seat(tmp_path, selection, name, group, escort, bust):
    from tools.replay_bots.player import practice_orders

    plan, session = selection(name)
    assert practice_orders(tmp_path, session, plan) == (group, escort, bust)
    for field in ("case", "slot", "strategy", "plan_sha256", "extra"):
        bad = dict(session["field_practice"], **{field: "x"})
        with pytest.raises(ValueError):
            practice_orders(tmp_path, dict(session, field_practice=bad), plan)
    with pytest.raises(ValueError):
        practice_orders(tmp_path, session, dict(plan, race="Protoss"))


def test_realtime_never_inherits_a_trial_or_mixed_orders(tmp_path, selection):
    from tools.replay_bots import player

    plan, session = selection("Macro")
    assert player.practice_orders(tmp_path, {"stepped": False}, plan) == (None, False, False)
    for extra in (
        {"step": 8},
        {"step": 4.0},
        {"stepped": True},
        {"stepped": 0},
        {"opening_only": True},
        {"adaptive": {}},
        {"continuation": {}},
        {"paced": False},
        {"field_practice": None},
    ):
        with pytest.raises(ValueError):
            player.practice_orders(tmp_path, dict(session, **extra), plan)
    for name in (
        player.WALL_TRIAL,
        player.NATURAL_WALL_TRIAL,
        player.NATURAL_BUST_TRIAL,
        player.RAMP_ESCORT_TRIAL,
        player.GROUP_TRIAL,
        player.HOLD_RAID,
    ):
        marker = tmp_path / name
        marker.touch()
        with pytest.raises(ValueError):
            player.practice_orders(tmp_path, session, plan)
        marker.unlink()
