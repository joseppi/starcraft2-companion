"""Short, auditable subtitles and benchmark evidence for both ticket sizes."""

from dataclasses import dataclass

from ..model import precise, stamp
from ..opponents.tracker import FPS
from ..planning.reference import GAME5_DROP, GAME5_HASH
from .openings import FOCUS, Card, Recording


@dataclass(frozen=True)
class Benchmark:
    frame: int
    label: str
    counts: tuple[tuple[str, int], ...]

    @property
    def time(self):
        return precise(self.frame / FPS)

    @property
    def caption(self):
        return f"{self.label}  {self.time}"

    @property
    def hint(self):
        if self.label == "Group orders":
            return "Two recorded group orders at 5:00.22 and 5:00.27. No attack is inferred."
        if self.label == "Medivacs depart":
            return (
                "The reviewed drop force was ready at 4:33.53. Departure was observed at 4:35.94."
            )
        if self.label == "Ready":
            return "First drop force ready. The same units were verified through the unload."
        return "Completed by this time, including units later lost or morphed. This is not a move-out time."


def benchmark(source: Card | Recording, *, replay=False):
    card = source.card if isinstance(source, Recording) else source
    # Reviewed command evidence is local to this exact player in this exact game.
    if card.origin == GAME5_HASH:
        if card.pid == 1 and card.end >= GAME5_DROP.depart:
            drop = GAME5_DROP
            return Benchmark(
                drop.depart if replay else drop.ready,
                "Medivacs depart" if replay else "Ready",
                (("Marine", drop.marines), ("Medivac", drop.medivacs)),
            )
        if card.pid == 2 and card.end >= 6726:
            return Benchmark(6726, "Group orders", (("Zergling", 18), ("Queen", 5)))
    frame = min(FOCUS, card.end)
    return Benchmark(frame, "Produced by", card.army)


def short_title(card):
    if card.origin == GAME5_HASH:
        if card.pid == 1 and card.name == "ByuN · 2-1-1 vs Dark":
            return "2-1-1 · Stim"
        if card.pid == 2 and card.name.endswith(" · Dark"):
            return "Pool first · Baneling Nest"
    if card.reviewed:
        return card.name.removeprefix(card.player + " · ").removesuffix(" vs " + card.opponent)
    return card.name.removesuffix(" · " + card.player)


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


def explain(recording):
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
    return "\n".join((caption, *starts, benchmark(card).hint))
