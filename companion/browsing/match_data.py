"""One checked match, two opening recordings and seekable full-game evidence."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path

from ..imports import MAX_REPLAY, decode_replay
from ..map_depot import remember_map
from ..producer_replay import ProducerReplay
from ..replay_field import Battlefield, FieldRecorder
from ..replay_motion import Motion
from ..replay_stats import extract_research
from ..replay_timeline import PlayerTimeline, build_timelines
from . import index, replay_landings
from .extract import extract
from .openings import LOCAL, Recording

VERSION = 1


@dataclass(frozen=True)
class Match:
    pair: tuple[Recording, Recording]
    timelines: tuple[PlayerTimeline, PlayerTimeline]
    winner: int | None = None
    # Unsaved previews carry their local source only in memory.
    source: Path | None = field(default=None, repr=False, compare=False)
    map_hash: str = ""
    battlefield: Battlefield | None = field(default=None, repr=False, compare=False)
    motion: Motion | None = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if len(self.pair) != 2 or len(self.timelines) != 2:
            raise ValueError("A match requires both players.")
        a, b = (r.card for r in self.pair)
        if (
            a.origin != b.origin
            or a.pid == b.pid
            or a.team == b.team
            or a.frames != b.frames
            or a.practice_match != b.practice_match
        ):
            raise ValueError("Inconsistent match participants.")
        for recording, track in zip(self.pair, self.timelines, strict=True):
            if recording.card.id != track.id or track.end != recording.card.frames:
                raise ValueError("Timeline belongs to a different replay or participant.")

    @property
    def origin(self):
        return self.pair[0].card.origin

    @property
    def practice(self):
        return self.pair[0].card.practice_match

    def as_practice(self):
        if self.practice:
            return self
        pair = tuple(
            r.model_copy(update={"card": r.card.model_copy(update={"practice_match": True})})
            for r in self.pair
        )
        return replace(self, pair=pair)

    @property
    def end(self):
        return self.timelines[0].end

    def side(self, key):
        for recording, track in zip(self.pair, self.timelines, strict=True):
            if recording.card.id == key:
                return recording, track
        raise ValueError("No matching opening in this game.")

    def snapshot(self):
        return {
            "version": VERSION,
            "winner": self.winner,
            "timelines": [t.to_dict() for t in self.timelines],
        }

    @classmethod
    def restore(cls, pair, snapshot):
        if snapshot.get("version") != VERSION:
            raise ValueError("Unknown replay snapshot. Rebuild from the original.")
        tracks = tuple(PlayerTimeline.from_dict(d) for d in snapshot["timelines"])
        return cls(pair, tracks, snapshot.get("winner"))


def decode(raw, *, expected="", event=LOCAL, practice=False):
    digest = sha256(raw).hexdigest()
    if expected and expected != digest:
        raise ValueError("This is a different replay. Locate the original .SC2Replay.")
    game = decode_replay(raw, tracker=ProducerReplay)
    pair = tuple(sorted(extract(game, digest, event), key=lambda r: r.card.pid))
    field = FieldRecorder()
    timelines = build_timelines(
        game.tracker_events,
        origin=digest,
        players=tuple(r.card.pid for r in pair),
        end=game.frames,
        recorder=field,
    )
    winners = [p.pid for p in game.players if getattr(p, "result", None) == "Win"]
    match = Match(
        pair,
        timelines,
        winners[0] if len(winners) == 1 else None,
        map_hash=getattr(game, "map_hash", ""),
        battlefield=field.finish(),
    )
    return match.as_practice() if practice else match


def with_battlefield(match, archive, store=None):
    """Rebuild the optional spatial index lazily from a checked archived original."""
    raw = None
    if match.battlefield is None:
        raw = archive.original(match.origin)
        if raw is None:
            raise ValueError("Original replay unavailable.")
        fresh = decode(
            raw, expected=match.origin, event=match.pair[0].card.event, practice=match.practice
        )
        if fresh.end != match.end or {r.card.pid for r in fresh.pair} != {
            r.card.pid for r in match.pair
        }:
            raise ValueError("Archived replay participants or duration changed.")
        match = replace(match, map_hash=fresh.map_hash, battlefield=fresh.battlefield)
    needs_research = not match.battlefield.research and any(t.upgrades for t in match.timelines)
    if (
        not match.battlefield.relocations
        and not needs_research
        and (match.motion is not None or not match.battlefield.births)
    ):
        return match
    # Only the map needs player commands. A tracker-only recording, missing
    # source, or unsupported command stream still has usable map evidence.
    try:
        if raw is None:
            raw = archive.original(match.origin)
        if raw is None and (store is not None or match.source):
            raw = index.original(store, match.origin, path=match.source)
        if raw and sha256(raw).hexdigest() == match.origin:
            game = decode_replay(raw)
            field = match.battlefield
            if field.relocations:
                field = replay_landings.restore(field, game)
            if not field.research and any(t.upgrades for t in match.timelines):
                field = replace(field, research=extract_research(game, match.timelines))
            motion = match.motion
            if motion is None and field.births:
                motion = Motion(field, game)
            return replace(match, battlefield=field, motion=motion)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        pass
    if not match.battlefield.research and any(t.upgrades for t in match.timelines):
        return replace(
            match,
            battlefield=replace(
                match.battlefield, research=extract_research(None, match.timelines)
            ),
        )
    return match


def import_file(store, path, *, expected="", practice=False):
    path = Path(path)
    if path.suffix.casefold() != ".sc2replay":
        raise ValueError("Choose a .SC2Replay file.")
    if path.drive.startswith("\\\\") or path.is_symlink() or not path.is_file():
        raise ValueError("Choose a local .SC2Replay file.")
    with path.open("rb") as stream:
        raw = stream.read(MAX_REPLAY + 1)
    origin = sha256(raw).hexdigest()
    _, known = store.indexed(index.REVISION)
    match = decode(raw, expected=expected, event=known.get(origin, LOCAL))
    if match.practice and origin in known:
        # A legacy index could include computer opponents. Choosing the history
        # tab for a human match must never invalidate its separate study copy.
        store.exclude_practice(origin)
    if practice or match.practice:
        # Never publish an attempt, its source location or its map to the pro index.
        return replace(match.as_practice(), source=path.absolute())
    store.publish(
        [(origin, match.pair[0].card.event, "", match.pair)],
        index.REVISION,
        sources=[index.source_hint(origin, path)],
    )
    remember_map(store.path.parent.parent, origin, match.map_hash)
    return match


def load_match(store, archive, card):
    if archive.contains(card.origin):
        pair = archive.load(card.origin)
        try:
            return Match.restore(pair, archive.snapshot(card.origin))
        except (KeyError, TypeError, IndexError, ValueError):
            raw = archive.original(card.origin)
            if raw is None:
                raise ValueError("The archived replay could not be restored.") from None
    else:
        raw = index.original(store, card.origin)
    return decode(raw, expected=card.origin, event=card.event, practice=card.practice_match)


def save_match(store, archive, match):
    if match.practice != archive.practice:
        raise ValueError("Practice history is separate from saved replays.")
    if archive.contains(match.origin):
        return
    # Verify the source again at save time. A stale preview cannot authorize changed bytes.
    raw = index.original(store, match.origin, path=match.source)
    archive.save(match.pair, raw, match.snapshot())
