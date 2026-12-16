"""Card navigation stays local until a specific recording is chosen."""

from contextlib import closing

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from companion import vod_ui
from companion.discovery import EVENTS
from companion.map_depot import MapCard
from companion.model import ReplayTrack, seed
from companion.planning.benchmarks import fingerprint
from companion.planning.inspection import milestone
from companion.planning.profiles import PROFILES
from companion.planning.recordings import RECORDINGS
from companion.planning.reference import GAME5_HASH, original
from companion.replay_store import ReplayStore
from companion.sidebar import OpeningCard, OpeningList
from companion.starters import starter_openings
from companion.timeline import Pack
from companion.tournament_vods import ALTERNATE_VIDEOS, SC2LINKS, YOUTUBE
from companion.vods import card_links, parse_video, recording_key
from companion.widgets import STYLE
from companion.window import Window

MARU = "a296d97a7b4b4fc246784c94ff276339147c995e00d238aeae308156af1ce9b0"
TOURMALINE = "d7fe439046273d411b52caf115843340e42ee1e8a5d63e9ffa896c749786b258"
FEET = "c5795485fe456a4fae0ca4acf3d3597b26d58d91ab5e41e0339f4d6af2c05546"


def test_replay_links_are_map_specific_and_do_not_use_the_build_name():
    assert recording_key(seed()) == recording_key(original()) == GAME5_HASH
    renamed = seed()
    renamed.name = "My copy"
    assert recording_key(renamed) == GAME5_HASH
    renamed.cues[0].at += 1
    assert not recording_key(renamed)
    assert not card_links("unknown")
    series, video, bilibili = card_links(GAME5_HASH)
    assert series.choices[0].url == "https://www.sc2links.com/match/?match=39250"
    assert video.choices[0].url == "https://www.youtube.com/watch?v=c2IlcS7AHxM&t=3640s"
    assert card_links(TOURMALINE)[0].choices[0].url.endswith("57PogIt1GMQ&t=1210s")
    assert card_links(FEET)[0].choices[0].url.endswith("57PogIt1GMQ&t=1696s")
    assert bilibili.choices[0].url == "https://www.bilibili.com/video/BV1ps411x7h7/?p=2&t=0"
    assert ALTERNATE_VIDEOS.keys() <= YOUTUBE.keys()
    for origin in SC2LINKS.keys() | YOUTUBE.keys():
        links = card_links(origin)
        assert len({link.platform for link in links}) == len(links)
        for link in links:
            for choice in link.choices:
                if link.platform == "SC2Links":
                    assert choice.url == f"https://www.sc2links.com/match/?match={SC2LINKS[origin]}"
                else:
                    assert parse_video(choice.url, require_time=True).url == choice.url


def test_prefer_personal_time_on_same_video_but_keep_other_casts():
    custom = parse_video("https://youtu.be/U7nOTpKQbrs?t=24m1s")
    series, youtube = card_links(MARU, custom)
    assert series.platform == "SC2Links"
    assert [choice.url for choice in youtube.choices] == [
        custom.url,
        "https://www.youtube.com/watch?v=8VfAcNgAXY4&t=20295s",
    ]
    third = parse_video("https://youtu.be/abcdefghijk?t=0")
    assert len(card_links(MARU, third)[1].choices) == 3
    twitch = parse_video("https://twitch.tv/videos/123?t=1h5s")
    assert [link.platform for link in card_links(MARU, twitch)] == ["SC2Links", "Twitch", "YouTube"]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=57PogIt1GMQ",
        "https://youtu.be/57PogIt1GMQ?t=10&t=11",
        "https://www.youtube.com/results?search_query=Clem&t=10",
        "https://www.twitch.tv/videos/123",
        "https://www.twitch.tv.example.org/videos/123?t=10",
        "https://www.bilibili.com/video/BV1ab4y1Z7xY/?p=2&p=3&t=7",
        "https://www.bilibili.com/video/BV1ab4y1Z7xY/?p=0&t=7",
    ],
)
def test_unverified_untimed_or_ambiguous_destinations_are_rejected(url):
    with pytest.raises(ValueError):
        parse_video(url, require_time=True)


def test_timed_personal_videos_loaded_before_discover_and_legacy_links_ignored(tmp_path):
    folder = tmp_path / "discover"
    assert ReplayStore.saved_vods(folder) == {} and not folder.exists()
    store = ReplayStore(folder)
    with closing(store.connect()) as db, db:
        db.execute("INSERT INTO replay_vods VALUES ('untimed', 'https://youtu.be/57PogIt1GMQ')")
    store.set_vod(MARU, "https://www.bilibili.com/video/BV1ab4y1Z7xY/?p=2&t=7&share_source=copy")
    store.set_vod(GAME5_HASH, "https://twitch.tv/videos/123?t=0")
    saved = ReplayStore.saved_vods(folder)
    assert store.custom_vods() == saved
    assert saved.keys() == {MARU, GAME5_HASH}
    assert saved[MARU].url == "https://www.bilibili.com/video/BV1ab4y1Z7xY/?p=2&t=7"
    assert saved[GAME5_HASH].clock == "0:00"


def click_location(cards, row, platform):
    item = cards.item(row)
    rect = cards.visualItemRect(item)
    cards.viewport().grab()
    _, regions = cards.itemDelegate().regions[row]
    (box,) = (box for link, box in regions if link.platform == platform)
    return rect.topLeft() + box.center()


def test_single_click_opens_directly_and_multiple_casts_offer_one_menu(app, monkeypatch):
    opened = []
    monkeypatch.setattr(vod_ui, "open_url", lambda parent, url: opened.append(url))
    cards = OpeningList()
    cards.setStyleSheet(STYLE)
    cards.resize(326, 350)
    for digest in ("unlinked", FEET, MARU):
        cards.add_opening(None, "Opening", "Map", "TvT", "", (), links=card_links(digest))
    cards.setCurrentRow(0)
    cards.show()
    try:
        app.processEvents()
        pos = click_location(cards, 1, "YouTube")
        QTest.mouseMove(cards.viewport(), pos)
        assert cards.viewport().cursor().shape() == Qt.PointingHandCursor
        QTest.mousePress(cards.viewport(), Qt.LeftButton, pos=pos)
        QTest.mouseRelease(cards.viewport(), Qt.LeftButton, pos=pos + QPoint(40, 0))
        assert not opened
        QTest.mouseClick(cards.viewport(), Qt.LeftButton, pos=pos)
        assert opened == ["https://www.youtube.com/watch?v=57PogIt1GMQ&t=1696s"]
        assert not app.activePopupWidget() and cards.currentRow() == 0
        pos = click_location(cards, 2, "YouTube")
        QTest.mouseClick(cards.viewport(), Qt.LeftButton, pos=pos)
        menu = app.activePopupWidget()
        assert isinstance(menu, QMenu)
        assert len(opened) == 1
        cast, stream = menu.actions()
        assert "EWC Extra" in cast.text() and "23:50" in cast.text()
        assert "Stream A" in stream.text() and "5:38:15" in stream.text()
        QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(stream).center())
        assert len(opened) == 2 and opened[1].endswith("8VfAcNgAXY4&t=20295s")
        assert cards.currentRow() == 0
        QTest.mouseClick(cards.viewport(), Qt.LeftButton, pos=QPoint(18, pos.y()))
        assert cards.currentRow() == 2 and len(opened) == 2
    finally:
        cards.close()
        cards.deleteLater()


@pytest.mark.parametrize("width", [254, 268, 326, 470])
def test_compact_card_reserves_army_space_with_four_platforms(app, monkeypatch, width):
    cards = OpeningList()
    cards.setStyleSheet(STYLE)
    cards.resize(width, 240)
    pack = Pack("")
    links = card_links(GAME5_HASH, parse_video("https://twitch.tv/videos/123?t=60"))
    icon_rect = OpeningCard.icon_rect
    targets = []

    def track(*args):
        rect, count = icon_rect(*args)
        targets.append((rect, count))
        return rect, count

    monkeypatch.setattr(OpeningCard, "icon_rect", staticmethod(track))
    for group in (links, ()):
        item = cards.add_opening(
            pack,
            "Fast 3 CC · 9 Marines + Tank + 2 Medivacs · Clem",
            "2026-02-01",
            "TvZ  ·  5:22",
            "Eco",
            (("Marine", 9), ("Siege Tank", 1), ("Medivac", 2)),
            links=group,
            map_card=MapCard("10000 Feet", ""),
        )
        assert "10000 Feet" not in item.data(OpeningCard.details)[0]
        assert "10000 Feet" in item.data(Qt.AccessibleTextRole)
    try:
        cards.show()
        app.processEvents()
        targets.clear()
        cards.viewport().grab()
        assert len(targets) == 2
        (army, count), (plain, plain_count) = targets
        assert count == plain_count == 3 and army.size() == plain.size()
        rect = cards.visualItemRect(cards.item(0))
        _, regions = cards.itemDelegate().regions[0]
        assert len(regions) == 4
        past = -1
        for link, box in regions:
            assert box.left() > past and box.width() >= 16
            assert rect.contains(box) and not army.intersects(box)
            assert cards.link_at(box.center()) == (link, box)
            past = box.right()
    finally:
        cards.close()
        cards.deleteLater()


def test_discover_and_library_share_links_and_edits_without_opening_a_browser(app, service):
    b = next(b for b in starter_openings() if b.name.startswith("Clem"))
    digest, pid, _ = PROFILES[fingerprint(b)]
    end, units, buildings = RECORDINGS[digest, pid]
    target, ready, tag = milestone(units, buildings, False)
    b.track = ReplayTrack(
        signature=fingerprint(b),
        pid=pid,
        end=end,
        units=units,
        buildings=buildings,
        target=target,
        ready=ready,
        tag=tag,
        opponent="ShoWTimE",
        played="2026-02-01",
    )
    b.creator = EVENTS["hsc28"].name
    store = ReplayStore(service.folder / "discover")
    store.replace("hsc28", b.creator, [b])
    store.set_vod(digest, "https://www.twitch.tv/videos/123?t=55s")
    service.save(b)
    window = Window(service, False)
    try:
        window.show()
        app.processEvents()
        lib_links = window.list.currentItem().data(OpeningCard.links)
        assert {link.platform for link in lib_links} == {"SC2Links", "YouTube", "Twitch"}
        window.discover_tab.click()
        app.processEvents()
        page = window.discover
        page.compatible.setChecked(False)
        page.with_vod.setChecked(True)
        item = page.list.item(0)
        assert item.data(OpeningCard.links) == lib_links
        assert "vs ShoWTimE" not in item.data(OpeningCard.details)[0]
        assert item.data(OpeningCard.map_card).title == b.map_name
        assert b.map_name not in item.data(OpeningCard.details)[0]
        assert window.list.currentItem().data(OpeningCard.map_card).title == b.map_name
        assert "vs ShoWTimE" in item.toolTip()
        store.set_vod(digest, None)
        page.populate()
        window.show_library()
        assert window.list.currentItem().data(OpeningCard.links) == card_links(digest)
        b.cues[0].at += 1
        assert not recording_key(b)
    finally:
        window.shutdown()
        window.close()
