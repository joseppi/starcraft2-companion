"""Practice annotations are optional and cannot change an archived match."""

import json
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from test_browsing_ui import pair

from companion.browsing.practice_review import MAX_REVIEW_BYTES, load_review, load_reviews


@pytest.fixture
def review(tmp_path):
    origin, _, _, recordings = pair(7, "TvZ")
    cards = tuple(
        r.card.model_copy(update={"practice_match": True, "frames": 10000}) for r in recordings
    )
    path = tmp_path / "practice" / "bot-matches" / "reviews" / f"{origin}.json"
    data = {
        "version": 1,
        "origin": origin,
        "map_name": "Island",
        "trial": "03",
        "variant": "Open ramp",
        "end": 10000,
        "sides": [
            {
                "pid": 1,
                "race": "Terran",
                "player": "Alpha",
                "strategy": "Pressure",
                "opening": "1-1-1 · Hellion",
            },
            {"pid": 2, "race": "Zerg", "player": "Beta", "strategy": "Eco", "opening": "Hatch"},
        ],
        "checkpoints": [
            {"kind": "formation", "frame": 0, "note": "Group at home"},
            {"kind": "outcome", "frame": 10000, "note": "Last frame"},
        ],
    }
    return path, cards, data


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_review_is_optional_frozen_and_read_only(tmp_path, review):
    path, cards, data = review
    assert load_review(tmp_path, cards) is None
    assert not path.parent.exists()
    write(path, data)
    original = path.read_bytes()
    result = load_review(tmp_path, cards)
    assert result.model_dump(mode="json") == data
    with pytest.raises(ValidationError):
        result.sides[0].player = "Changed"
    assert path.read_bytes() == original
    assert [card.player for card in cards] == ["Moon", "River"]
    data["checkpoints"] = []
    del data["variant"]
    write(path, data)
    result = load_review(tmp_path, cards)
    assert result.checkpoints == ()
    assert result.variant is None


@pytest.mark.parametrize(
    "section,changes",
    [
        ("review", {"version": True}),
        ("review", {"version": 2}),
        ("review", {"origin": "a" * 64}),
        ("review", {"map_name": "Different"}),
        ("review", {"trial": 3}),
        ("review", {"trial": "  "}),
        ("review", {"variant": "a" * 49}),
        ("review", {"variant": "A\nB"}),
        ("review", {"end": 10001}),
        ("review", {"unsupported": True}),
        ("side", {"pid": True}),
        ("side", {"pid": 3}),
        ("side", {"race": "Protoss"}),
        ("side", {"player": "<b>Rich</b>"}),
        ("side", {"opening": "A" * 129}),
        ("side", {"strategy": "Build\norder"}),
        ("point", {"kind": "other"}),
        ("point", {"kind": "outcome"}),
        ("point", {"frame": False}),
        ("point", {"frame": "42"}),
        ("point", {"frame": -1}),
        ("point", {"frame": 10001}),
        ("point", {"note": "Hidden\u202econtrol"}),
    ],
)
def test_invalid_review_is_ignored(tmp_path, review, section, changes):
    path, cards, data = review
    targets = {"review": data, "side": data["sides"][0], "point": data["checkpoints"][0]}
    targets[section].update(changes)
    write(path, data)
    assert load_review(tmp_path, cards) is None


def test_review_requires_both_ordered_practice_cards_and_sorted_frames(tmp_path, review):
    path, cards, data = review
    write(path, data)
    assert load_review(tmp_path, cards[::-1]) is None
    assert load_review(tmp_path, cards[:1]) is None
    for update in ({"practice_match": False}, {"origin": "e" * 64}, {"frames": None}):
        assert load_review(tmp_path, (cards[0], cards[1].model_copy(update=update))) is None
    data["checkpoints"].reverse()
    write(path, data)
    assert load_review(tmp_path, cards) is None


def test_five_distinct_checkpoints_can_include_opening_and_economy(tmp_path, review):
    path, cards, data = review
    kinds = ["opening", "economy", "wall", "formation", "contact"]
    points = [{"kind": k, "frame": i, "note": k} for i, k in enumerate(kinds)]
    data["checkpoints"] = points
    write(path, data)
    assert [p.kind for p in load_review(tmp_path, cards).checkpoints] == kinds
    points.append({"kind": "outcome", "frame": 10000, "note": "The last frame."})
    write(path, data)
    assert load_review(tmp_path, cards) is None


def test_unreadable_or_oversized_review_is_ignored(tmp_path, review):
    path, cards, data = review
    write(path, data)
    path.write_bytes(path.read_bytes().ljust(MAX_REVIEW_BYTES + 1, b" "))
    assert load_review(tmp_path, cards) is None
    path.write_bytes(b"not JSON")
    assert load_review(tmp_path, cards) is None


def test_listing_skips_missing_folder_and_isolates_failed_reads(tmp_path, review, monkeypatch):
    path, cards, data = review
    assert load_reviews(tmp_path, None) == {}  # No per-game lookup without a review directory.
    write(path, data)
    expected = load_review(tmp_path, cards)
    other = tuple(c.model_copy(update={"origin": "a" * 64}) for c in cards)
    blocked = path.with_name(f"{other[0].origin}.json")
    write(blocked, data | {"origin": other[0].origin})
    original = Path.open

    def deny_one(candidate, *args, **kwargs):
        if candidate == blocked:
            raise PermissionError
        return original(candidate, *args, **kwargs)

    monkeypatch.setattr(Path, "open", deny_one)
    assert load_reviews(tmp_path, [other, cards]) == {data["origin"]: expected}


@pytest.mark.parametrize("redirect", ["directory", "file"])
def test_review_rejects_redirects(tmp_path, review, monkeypatch, redirect):
    path, cards, data = review
    write(path, data)
    link = path if redirect == "file" else path.parents[1]
    original = Path.lstat

    def redirected(candidate):
        info = original(candidate)
        if candidate == link:
            return SimpleNamespace(
                st_mode=info.st_mode, st_file_attributes=FILE_ATTRIBUTE_REPARSE_POINT
            )
        return info

    monkeypatch.setattr(Path, "lstat", redirected)
    assert load_review(tmp_path, cards) is None
