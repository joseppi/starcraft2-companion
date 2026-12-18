"""Read-only boundary between practice sessions and the shared ticket browser."""

from companion.browsing import benchmarks, index, ticket_art
from companion.browsing.opening_axis import opening_steps, paint_icon
from companion.browsing.openings import RACES
from companion.browsing.tickets import Deck, ticket
from companion.vods import card_links

__all__ = (
    "benchmarks",
    "indexed",
    "listing",
    "opening_steps",
    "original",
    "paint_icon",
    "preview",
    "ticket_art",
)


def indexed(store):
    """Reuse the browser's pair validation and full search text without reading steps."""
    if hasattr(store, "summaries"):
        # Keep the second player for From Replay even if their plan was disrupted.
        deck = Deck.read(store, None, {}, saved=False, include_interrupted=True)
        for choice in deck.openings:
            yield choice.card, choice.text
        return
    for race in RACES:
        offset = 0
        while True:
            page = store.page(race, offset=offset)
            for card in page.rows:
                yield card, card.search
            offset += len(page.rows)
            if not page.rows or offset >= page.matches:
                break


def listing(sides):
    """Use the same display record for selected files and for indexed replays."""
    if all(side.card for side in sides):
        return ticket(tuple(side.card for side in sides), card_links(sides[0].origin))
    return None


def preview(local):
    """Reuse the verified game in memory without importing it into Discover or Library."""
    from companion.browsing.match_data import Match
    from companion.replay_timeline import build_timelines

    game = local.loaded.game
    pair = tuple(side.recording for side in local.game.sides)
    tracks = build_timelines(
        game.tracker_events,
        origin=local.game.origin,
        players=tuple(side.pid for side in local.game.sides),
        end=game.frames,
    )
    winners = [p.pid for p in game.players if getattr(p, "result", None) == "Win"]
    return Match(pair, tracks, winners[0] if len(winners) == 1 else None)


def original(store, origin):
    """Only read source hints. Locating a replacement in Play is session-local."""
    if store is not None:
        try:
            return index.original(store, origin)
        except ValueError:
            # There can still be a verified original in the opponent catalogue.
            pass
    return None
