"""Link replay sides to integer practice keys only through verified identities."""

from ..imports import decode_replay, replay_builds
from .index import original
from .openings import reviewed_side


def candidates(service, card):
    if not card.practice_available:
        return []
    exact, reviewed = [], []
    with service.lock:
        for key, build in service.builds.items():
            if build.plan or build.matchup != card.matchup:
                continue
            if build.origin == card.origin and build.track and build.track.pid == card.pid:
                exact.append(key)
            elif reviewed_side(build) == (card.origin, card.pid):
                reviewed.append(key)
    return exact or reviewed


def practice_build(store, archive, card):
    if not card.practice_available:
        raise ValueError("This opening is available for study.")
    raw = archive.original(card.origin) or original(store, card.origin)
    game = decode_replay(raw)
    for build in replay_builds(game, raw):
        if build.track and build.track.pid == card.pid and build.origin == card.origin:
            return build
    raise ValueError("This recording has no verified practice timing track for that player.")
