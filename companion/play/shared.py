"""Read-only boundary between practice sessions and the shared ticket browser."""

from companion.browsing import index
from companion.browsing.openings import RACES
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

try:
    from companion.browsing.tickets import Deck, ticket
except ModuleNotFoundError as exc:
    if exc.name != "companion.browsing.tickets":
        raise
    # The single-opening browser has no replay deck or reviewed benchmarks.
    Deck = ticket = benchmarks = ticket_art = paint_icon = None

    def opening_steps(recording):
        return recording.steps

else:
    from companion.browsing import benchmarks, ticket_art
    from companion.browsing.opening_axis import opening_steps, paint_icon


def indexed(store):
    """Reuse the browser's pair validation and full search text without reading steps."""
    if Deck is not None and hasattr(store, "summaries"):
        deck = Deck.read(store, None, {}, saved=False)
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
    if ticket and all(side.card for side in sides):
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
    resolve = getattr(index, "original", None)
    if store is not None and resolve:
        try:
            return resolve(store, origin)
        except ValueError:
            # There can still be a verified original in the opponent catalogue.
            pass
    return None
