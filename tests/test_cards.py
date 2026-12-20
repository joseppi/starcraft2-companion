"""Consistency and rendering tests for BuildCard and ReplayCard."""

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage, QPainter, QPixmap

from companion.browsing.engagements.evidence import Engagement, Opener, Selection
from companion.browsing.openings import Card
from companion.browsing.plan_card import PlanItem
from companion.browsing.tickets import ticket
from companion.cards import BUILD_CARD_HEIGHT, BuildCard, BuildCardView, CardChrome, ReplayCard
from companion.planning.catalog import opening
from companion.play.session import Opening
from companion.starters import starter_openings
from companion.vods import card_links, parse_video


def _dummy_art(_name: str) -> QPixmap:
    pix = QPixmap(32, 32)
    pix.fill()
    return pix


def _selection(
    frame: int, counts: tuple[tuple[str, int], ...], ability: str = "Attack"
) -> Selection:
    members = []
    tag = frame * 100
    for name, n in counts:
        ids = tuple(range(tag, tag + n))
        tag += n
        members.append((name, ids))
    return Selection(
        frame=frame,
        index=1,
        ability=ability,
        xy=(64.0, 64.0),
        ready=frame - 100,
        members=tuple(members),
    )


def test_build_card_matches_across_library_game_plan_and_play():
    build = next(starter_openings())
    info = opening(build)

    direct = BuildCard.from_build(build, info)
    plan_item = PlanItem.from_build(1, build, info, {})
    play_opening = Opening.library(1, build)
    from_play = BuildCard.from_play_opening(play_opening)

    assert plan_item.title == build.name
    assert plan_item.build_card == direct
    assert from_play == direct
    assert direct.title == build.name
    assert direct.clock == "2:43"
    assert direct.left_stat == "5 units"
    assert direct.right_stat == "Reviewed"
    assert direct.counts


def test_build_card_from_opening_preserves_engagement_and_opener():
    origin = "a" * 64
    card = Card(
        origin=origin,
        pid=1,
        team=1,
        player="Nicoract",
        opponent="HeroMarine",
        matchup="TvT",
        event="Ladder",
        map_name="White Rabbit LE",
        version="5.0.17",
        played="2026-05-17",
        name="3-1-1 · Raven",
        tag="Standard",
        reviewed=True,
        end=9590,
        frames=13529,
        army=(("Marine", 18), ("Medivac", 4)),
        engagement=Engagement(
            role="Attack",
            order=_selection(9590, (("Marine", 18), ("Medivac", 4))),
            first=9590,
            first_counts=(("Marine", 18), ("Medivac", 4)),
            opener=Opener(role="Poke", order=_selection(4800, (("Reaper", 1),))),
            workers=57,
            bases=3,
        ),
    )
    bc = BuildCard.from_opening(card)
    assert bc.title == "3-1-1 · Raven"
    assert bc.players == "Nicoract vs HeroMarine"
    assert bc.opener_counts == (("Reaper", 1),)
    assert bc.left_stat == "22 selected"
    assert "3 bases" in bc.right_stat and "57 SCVs" in bc.right_stat
    assert bc.counts == (("Marine", 18), ("Medivac", 4))


def test_replay_card_composes_two_build_cards_and_draws(app):
    _ = app
    origin = "b" * 64
    a = Card(
        origin=origin,
        pid=1,
        team=1,
        player="HeroMarine",
        opponent="Nicoract",
        matchup="TvT",
        event="Ladder",
        map_name="White Rabbit LE",
        version="5.0.17",
        played="2026-05-17",
        name="HeroMarine - 2 Ravens",
        tag="Standard",
        reviewed=True,
        end=9500,
        frames=13529,
        army=(("Viking", 6), ("Marine", 5)),
    )
    b = Card(
        origin=origin,
        pid=2,
        team=2,
        player="Nicoract",
        opponent="HeroMarine",
        matchup="TvT",
        event="Ladder",
        map_name="White Rabbit LE",
        version="5.0.17",
        played="2026-05-17",
        name="3-1-1 · Raven",
        tag="Standard",
        reviewed=True,
        end=9590,
        frames=13529,
        army=(("Marine", 18), ("Medivac", 4)),
    )
    rc = ReplayCard.from_ticket(ticket((a, b), ()))
    assert len(rc.players) == 2
    assert all(isinstance(p, BuildCard) for p in rc.players)
    assert rc.map_name == "White Rabbit LE"

    image = QImage(380, 260, QImage.Format.Format_ARGB32)
    image.fill(0)
    painter = QPainter(image)
    rc.draw(painter, QRect(0, 0, 380, 260), {"Terran": _dummy_art}, 1.0, CardChrome(selected=True))
    painter.end()
    assert not image.isNull()


def test_build_card_link_boxes_and_view_widget(app):
    _ = app
    build = next(starter_openings())
    card = BuildCard.from_build(build)
    links = card_links(build.origin, parse_video("https://twitch.tv/videos/123?t=60"))
    rect = QRect(0, 0, 320, BUILD_CARD_HEIGHT)
    boxes = list(card.link_boxes(rect, links))
    assert len(boxes) == len(links)
    for _, box in boxes:
        assert rect.contains(box)

    view = BuildCardView()
    view.resize(360, BUILD_CARD_HEIGHT)
    view.bind(card, _dummy_art, CardChrome(show_panel=False, links=links))
    pix = view.grab()
    assert pix.width() == 360
    assert pix.height() == BUILD_CARD_HEIGHT
