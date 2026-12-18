"""Short, auditable subtitles and benchmark evidence for both ticket sizes."""

from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..planning.readiness import ESTIMATED, PRODUCED, REVIEWED, Benchmark
from ..planning.reference import GAME5_DROP, GAME5_HASH
from .engagements import presentation
from .openings import FOCUS, Card, Recording
from .zerg_waves import family


def benchmark(source: Card | Recording, *, replay=False):
    card = source.card if isinstance(source, Recording) else source
    if card.engagement:
        order = card.engagement.order
        return Benchmark(order.frame, "Order", order.counts, presentation.describe(card))
    point = REVIEWED.get((card.origin, card.pid))
    if point and point.frame <= card.end:
        # The paired replay comparison has separate, reviewed command markers.
        if replay and card.origin == GAME5_HASH:
            if card.pid == 1 and card.end >= GAME5_DROP.depart:
                return Benchmark(
                    GAME5_DROP.depart,
                    "Medivacs depart",
                    point.counts,
                    "The reviewed drop force was ready at 4:33.53. The move order came at 4:35.94.",
                )
            if card.pid == 2 and card.end >= 6726:
                return Benchmark(6726, "Group orders", point.counts, point.hint)
        return point
    if (estimate := card.estimate) and estimate.frame <= card.end:
        evidence = ""
        if card.race == "Zerg" and family(estimate):
            if estimate.order_frame and estimate.order_frame <= card.end:
                at = precise(round(estimate.order_frame / FPS, 6))
                evidence = (
                    f"Estimated first wave. These units were selected together for an attack "
                    f"order at {at}. The card shows when the last unit finished."
                )
            else:
                evidence = (
                    "Estimated first wave from surviving units, production pauses and losses. "
                    "The group may include defenders."
                )
        return Benchmark(estimate.frame, ESTIMATED, estimate.counts, evidence)
    return Benchmark(min(FOCUS, card.end), PRODUCED, card.army)


def short_title(card):
    if card.renamed:
        return card.name
    if card.origin == GAME5_HASH:
        if card.pid == 1 and card.name == "ByuN · 2-1-1 vs Dark":
            return "2-1-1 · Stim"
        if card.pid == 2 and card.name.endswith(" · Dark"):
            return "Pool first · Baneling Nest"
    if card.reviewed:
        return card.name.removeprefix(card.player + " · ").removesuffix(" vs " + card.opponent)
    return presentation.title(card, card.name.removesuffix(" · " + card.player))


def match_label(card):
    event = "" if card.event == "local" else card.creator
    return "    ·    ".join(filter(None, (event, "Game 5" if card.origin == GAME5_HASH else "")))


def facts(card):
    return "    ·    ".join(
        filter(
            None,
            (
                card.matchup,
                card.map_name,
                match_label(card),
                card.played,
                stamp(card.frames / FPS) if card.frames else "",
            ),
        )
    )


def label_evidence(recording):
    card = recording.card
    relevant = (
        {"Barracks", "Factory", "Starport", "Stimpack"}
        if card.race == "Terran"
        else {
            "Spawning Pool",
            "Hatchery",
            "Baneling Nest",
            "Roach Warren",
            "Gateway",
            "Nexus",
            "Stargate",
            "Twilight Council",
            "Robotics Facility",
        }
    )
    starts = [
        f"{precise(s.frame / FPS)}    {s.name}"
        for s in recording.steps
        if s.name in relevant and s.action in {"Build", "Upgrade"} and s.frame <= FOCUS
    ]
    reviewed = card.reviewed or card.origin == GAME5_HASH
    caption = "Reviewed replay" if reviewed else "Opening label derived from recorded events"
    if card.race == "Terran":
        caption += ". The three numbers count Barracks, Factory and Starport starts by 5:00."
    elif card.race == "Zerg":
        caption += ". Pool first and Hatch first compare the Pool with the first expansion."
    return "\n".join((caption, *starts))


def explain(recording):
    label = label_evidence(recording)
    point = benchmark(recording)
    if recording.card.engagement:
        return f"{point.hint}\n\n{label}"
    return f"{label}\n{point.hint}"
