"""Incremental, offline discovery of existing replay bytes. Never extract ZIPs to disk."""

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic
from zipfile import BadZipFile, ZipFile

from ..discovery import EVENTS, MAX_ARCHIVE, MAX_REPLAY
from .archive import checked_original
from .extract import Ineligible, read_openings, tracker_reader
from .openings import EVENT_BY_ORIGIN, LOCAL

# Invalidate the derived cache when the extraction rules change, without
# overwriting saved snapshots. File stamps only avoid work on unchanged input.
REVISION = 10
DIGEST = re.compile(r"[a-f0-9]{64}")


def project_root():
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[2]
    base = Path(sys.executable).parent
    if base.parent.name == "dist" and (base.parent.parent / "launch.pyw").is_file():
        return base.parent.parent
    return None


@dataclass
class Report:
    files: int = 0
    cached: int = 0
    duplicates: int = 0
    added: int = 0
    skipped: Counter = field(default_factory=Counter)
    cancelled: bool = False


def folders(home, project):
    """Only these flat replay caches. Never scan Battle.net accounts or arbitrary folders."""
    yield home / "discover/files"
    if project:
        # Only original sources. Sibling 'recordings' hold synthetic trials.
        yield project / "local/replay-opponents/files"
        yield project / "build/discover"
        yield project / "replays/reference"
        yield project / "replays/tournaments"
        yield project / "build/inspection"
        yield project / "build/pro-replays"
    yield home / "replays"


def inputs(home, project, report):
    for folder in folders(home, project):
        try:
            if not folder.is_dir() or folder.is_symlink() or folder.is_junction():
                continue
            paths = sorted(folder.iterdir())
        except OSError:
            report.skipped["Unreadable folder"] += 1
            continue
        for path in paths:
            known = path.suffix.casefold() in {".sc2replay", ".zip"} or DIGEST.fullmatch(
                path.name.lower()
            )
            try:
                if known and not path.is_symlink() and path.is_file():
                    yield path
            except OSError:
                report.skipped["Unreadable file"] += 1


def file_stamp(path, stat):
    info = (REVISION, str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return sha256(repr(info).encode()).hexdigest()


def entries(pack):
    members = [e for e in pack.infolist() if e.filename.casefold().endswith(".sc2replay")]
    if len(members) > 1000 or sum(e.file_size for e in members) > 500_000_000:
        raise ValueError("Unexpected tournament archive size.")
    return members


def games(data, archive):
    if not archive:
        yield data
        return
    with ZipFile(BytesIO(data)) as pack:
        for entry in entries(pack):
            yield pack.read(entry) if entry.file_size <= MAX_REPLAY else None


def read_source(path, origin, pack="", slot=0):
    """Treat private index locations only as hints. Never trust a stamp as a checksum."""
    if not path.is_absolute() or path.drive.startswith("\\\\") or path.is_symlink():
        raise ValueError("Choose a local replay file.")
    if not path.is_file():
        raise ValueError("Replay source missing.")
    size = path.stat().st_size
    if size > (MAX_ARCHIVE if pack else MAX_REPLAY):
        raise ValueError("Replay source too large.")
    if not pack and path.suffix.casefold() != ".sc2replay" and path.name.lower() != origin:
        raise ValueError("Choose a .SC2Replay file.")
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    if len(data) != size:
        raise ValueError("Replay source changed while reading.")
    if pack:
        if (
            not any(e.archive and pack in e.files.values() for e in EVENTS.values())
            or sha256(data).hexdigest() != pack
        ):
            raise ValueError("Unverified tournament file.")
        with ZipFile(BytesIO(data)) as archive:
            members = entries(archive)
            if not 0 <= slot < len(members) or members[slot].file_size > MAX_REPLAY:
                raise ValueError("This replay is not in the tournament file.")
            # Use the member ordinal, never its potentially ambiguous or unsafe name.
            data = archive.read(members[slot])
    return checked_original(data, origin)


def original(store, origin, *, path=None) -> bytes:
    """Resolve one game offline, or verify an explicitly chosen replacement."""
    if path is not None:
        return read_source(Path(path).absolute(), origin)
    with store.connect() as db:
        hints = db.execute(
            """SELECT path,pack,slot FROM replay_sources WHERE origin=?
               ORDER BY pack != '', rowid DESC""",
            (origin,),
        ).fetchall()
    for location, pack, slot in hints:
        try:
            return read_source(Path(location), origin, pack, slot)
        except (OSError, BadZipFile, EOFError, ValueError, RuntimeError, TypeError):
            continue
    raise ValueError("Replay source unavailable or changed. Locate the original .SC2Replay.")


def source_hint(origin, path):
    """Recheck a dropped file before publishing its location alongside the two sides."""
    path = Path(path).absolute()
    read_source(path, origin)
    return origin, str(path), "", 0


def remember(store, origin, path):
    """Relink a previously published file without saving either opening or any bytes."""
    store.publish((), REVISION, sources=[source_hint(origin, path)])


def refresh_saved(store, archived):
    """Upgrade independent Library snapshots even if Discover has never been opened."""
    pending = store.pending_saved()
    if not pending:
        return
    sources = {pair[0].origin: pair for pair in archived}
    for origin, event in {(c.origin, c.event) for c in pending}:
        if origin in sources:
            store.refresh_saved(sources[origin])
            continue
        try:
            pair = read_openings(original(store, origin), origin, event)
        except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError):
            # A later verified scan can still update the snapshot after relinking.
            store.refresh_saved([c for c in pending if c.origin == origin])
            continue
        if not any(r.card.practice_match for r in pair):
            store.refresh_saved([r.card for r in pair])


def scan(
    store,
    home,
    *,
    project=None,
    progress=lambda count: None,
    cancelled=lambda: False,
    published=None,
):
    """Run on a worker. Resume even a partially indexed archive by replay SHA-256."""
    report = Report()
    manifest = {
        sha: (key, event.archive) for key, event in EVENTS.items() for sha in event.files.values()
    }
    stamps, known = store.indexed(REVISION)
    unchecked = store.unchecked_local_sources()
    recheck = {path for _, path in unchecked}
    unverified = {origin for origin, _ in unchecked}
    reader = None
    pending = []
    sources = []
    completed = []
    archives = {}
    last = monotonic()
    notified = 0

    def publish():
        nonlocal last, notified
        # A transaction per loose file can make a scan of a large local collection
        # disk-bound. Commit source hints and their completed stamps together.
        store.publish(pending, REVISION, sources=sources, completed=completed)
        if published and pending and not cancelled():
            published(tuple(r.card for _, _, _, pair in pending for r in pair))
        pending.clear()
        sources.clear()
        completed.clear()
        if notified != report.added:
            progress(report.added)
            notified = report.added
        last = monotonic()

    for path in inputs(home, project, report):
        if cancelled():
            report.cancelled = True
            break
        report.files += 1
        try:
            stat = path.stat()
            stamp = file_stamp(path, stat)
            if stamp in stamps and str(path.absolute()) not in recheck:
                report.cached += 1
                continue
            claimed = path.stem.lower() if DIGEST.fullmatch(path.stem.lower()) else None
            if not claimed and not path.suffix:
                continue
            limit = MAX_REPLAY if path.suffix.casefold() == ".sc2replay" else MAX_ARCHIVE
            if stat.st_size > limit:
                report.skipped["Oversized file"] += 1
                continue
            with path.open("rb") as stream:
                data = stream.read(stat.st_size + 1)
            if len(data) != stat.st_size or stamp != file_stamp(path, path.stat()):
                report.skipped["File changed"] += 1
                continue
            digest = sha256(data).hexdigest()
            if claimed and claimed != digest:
                report.skipped["Checksum mismatch"] += 1
                continue
            event, archive = manifest.get(digest, (LOCAL, False))
            raw_replay = path.suffix.casefold() == ".sc2replay" or (
                not path.suffix and claimed and data.startswith(b"MPQ")
            )
            if event == LOCAL and not raw_replay:
                report.skipped["Unverified tournament file"] += 1
                continue
            location = str(path.absolute())
            if archive and digest in archives:
                report.duplicates += 1
                sources.extend((key, location, digest, i) for key, i in archives[digest])
                completed.append(stamp)
                if len(sources) >= 128:
                    publish()
                continue
            members = []
            for slot, raw in enumerate(games(data, archive)):
                if cancelled():
                    report.cancelled = True
                    break
                if raw is None or len(raw) > MAX_REPLAY:
                    report.skipped["Oversized replay"] += 1
                    continue
                origin = sha256(raw).hexdigest() if archive else digest
                sources.append((origin, location, digest if archive else "", slot))
                if archive:
                    members.append((origin, slot))
                source = EVENT_BY_ORIGIN.get(origin, LOCAL) if event == LOCAL else event
                if origin in known:
                    report.duplicates += 1
                    # Previously seen loose bytes can gain tournament metadata.
                    if origin not in unverified and (known[origin] != LOCAL or event == LOCAL):
                        continue
                reason = ""
                pair = ()
                try:
                    reader = reader or tracker_reader(cancelled)
                    pair = read_openings(raw, origin, source, reader=reader)
                    if any(r.card.practice_match for r in pair):
                        # A scan is never permission to add a game to practice history.
                        sources.pop()
                        if archive:
                            members.pop()
                        if origin in known:
                            store.exclude_practice(origin)
                            del known[origin]
                        report.skipped["Practice game"] += 1
                        continue
                except Ineligible as exc:
                    reason = str(exc)
                except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError):
                    reason = "Unreadable replay"
                if origin not in known:
                    if reason:
                        report.skipped[reason] += 1
                    else:
                        report.added += len(pair)
                known[origin] = source
                unverified.discard(origin)
                pending.append((origin, source, reason, pair))
                if archive and (len(pending) >= 24 or monotonic() - last > 1):
                    publish()
        except (OSError, BadZipFile, EOFError, ValueError, RuntimeError):
            report.skipped["Unreadable file"] += 1
            continue
        if report.cancelled:
            break
        completed.append(stamp)
        if archive:
            archives[digest] = members
        if len(pending) >= 24 or len(completed) >= 96 or monotonic() - last > 1:
            publish()
    if pending or sources or completed:
        publish()
    # Individually opened replays can live outside the flat discovery folders.
    # Revisit only previously registered, checksum-verified games, never their siblings.
    if not report.cancelled:
        for origin, source in store.outdated_sources(REVISION):
            if cancelled():
                report.cancelled = True
                break
            try:
                raw = original(store, origin)
            except ValueError:
                report.skipped["Source unavailable"] += 1
                continue
            try:
                reader = reader or tracker_reader(cancelled)
                pair = read_openings(raw, origin, source, reader=reader)
            except Ineligible as exc:
                pending.append((origin, source, str(exc), ()))
                report.skipped[str(exc)] += 1
            except (ValueError, KeyError, AttributeError, TypeError, IndexError, OverflowError):
                report.skipped["Unreadable replay"] += 1
            else:
                if any(r.card.practice_match for r in pair):
                    store.exclude_practice(origin)
                    report.skipped["Practice game"] += 1
                    continue
                pending.append((origin, source, "", pair))
                report.added += len(pair)
            if len(pending) >= 24 or monotonic() - last > 1:
                publish()
        if pending:
            publish()
    return report
