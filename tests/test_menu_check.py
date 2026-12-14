"""One-game client observations must never include raw player data."""

import json

from companion.menu_check import MenuCheck


def game(clock=5, result="Undecided", **overrides):
    return {
        "isReplay": False,
        "displayTime": clock,
        "players": [
            {"name": "PrivatePlayer", "race": "Terr", "type": "user", "result": result},
            {
                "name": "PrivateRival",
                "race": "Prot",
                "type": "user",
                "result": "Defeat" if result == "Victory" else "Undecided",
            },
        ],
        "accountId": "PrivateId",
        **overrides,
    }


def test_one_match_with_options_and_late_results(tmp_path):
    check = MenuCheck(tmp_path)
    ui = {"activeScreens": []}
    check.sample(game(), ui, 0)
    assert not check.file.exists()
    check.set_enabled(True)
    check = MenuCheck(tmp_path)
    check.sample(game(), {"activeScreens": ["ScreenLobby/ScreenLobby"]}, 0)
    check.sample(game(isReplay=True), ui, 0.25)
    check.sample(game(clock=0), ui, 0.5)
    assert check.data == {"status": "armed"}
    check.sample(game(), ui, 1)
    check.sample(game(6), {"activeScreens": ["TestOptions/Options", "private text"]}, 2)
    check.sample(game(7), ui, 3)
    check.sample(game(7), ui, 4)
    check.sample(game(8), {"activeScreens": ["ScreenScore/Score"]}, 5)
    check.sample(
        game(8, "Victory"), {"activeScreens": ["ScreenScore/Score"], "extra": "private text"}, 6
    )
    check.sample(game(0, players=[]), ui, 15.1)
    assert not check.enabled
    report = check.file.read_text(encoding="utf-8")
    assert "private" not in report.casefold()
    data = json.loads(report)
    assert data["samples"] == 4 and data["last_clock"] == 7
    assert [r["screens"] for r in data["changes"]] == [[], ["TestOptions/Options"], []]
    assert data["end"][1]["ui_fields"] == ["activeScreens", "extra"]
    assert [p["result"] for p in data["end"][1]["players"]] == ["victory", "defeat"]
    assert data["status"] == "complete"
    again = MenuCheck(tmp_path)
    again.sample(game(), ui, 16)
    assert again.file.read_text(encoding="utf-8") == report


def test_interrupted_check_does_not_span_games(tmp_path):
    check = MenuCheck(tmp_path)
    check.set_enabled(True)
    check.sample(game(), {"activeScreens": []}, 1)
    reopened = MenuCheck(tmp_path)
    assert not reopened.enabled and reopened.data["status"] == "interrupted"
    reopened.set_enabled(True)
    assert reopened.data == {"status": "armed"}
    reopened.set_enabled(False)
    assert not MenuCheck(tmp_path).enabled


def test_malformed_and_non_game_samples_are_ignored(tmp_path):
    check = MenuCheck(tmp_path)
    check.set_enabled(True)
    for packet in (
        game(players=[None]),
        game(clock=True),
        game(clock=float("nan")),
        game(players=[]),
    ):
        check.sample(packet, {"activeScreens": []})
    check.sample(game(), {"activeScreens": "bad"})
    assert check.data == {"status": "armed"}
    check.sample(game(), {"activeScreens": []}, 10)
    check.sample(game(), {"activeScreens": ["ScreenLoading/ScreenLoading"]}, 11)
    assert not check.enabled
