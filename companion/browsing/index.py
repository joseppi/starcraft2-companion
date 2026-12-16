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
from .extract import Ineligible, read_openings, tracker_reader
from .openings import EVENT_BY_ORIGIN, LOCAL

# Invalidate the derived cache when the extraction rules change, without
# overwriting saved snapshots. File stamps only avoid work on unchanged input.
REVISION = 2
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


def games(data, archive):
    if not archive:
        yield data
        return
    with ZipFile(BytesIO(data)) as pack:
        entries = [e for e in pack.infolist() if e.filename.casefold().endswith(".sc2replay")]
        if len(entries) > 1000 or sum(e.file_size for e in entries) > 500_000_000:
            raise ValueError("Unexpected tournament archive size.")
        for entry in entries:
            if entry.file_size <= MAX_REPLAY:
                yield pack.read(entry)
            else:
                yield None


def scan(store, home, *, project=None, progress=lambda count: None, cancelled=lambda: False):
    """Run on a worker. Resume even a partially indexed archive by replay SHA-256."""
    report = Report()
    manifest = {
        sha: (key, event.archive) for key, event in EVENTS.items() for sha in event.files.values()
    }
    stamps, known = store.indexed(REVISION)
    reader = None
    pending = []
    archives = set()
    last = monotonic()
    for path in inputs(home, project, report):
        if cancelled():
            report.cancelled = True
            break
        report.files += 1
        try:
            stat = path.stat()
            stamp = file_stamp(path, stat)
            if stamp in stamps:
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
            if archive and digest in archives:
                report.duplicates += 1
                store.publish((), REVISION, stamp)
                continue
            for raw in games(data, archive):
                if cancelled():
                    report.cancelled = True
                    break
                if raw is None or len(raw) > MAX_REPLAY:
                    report.skipped["Oversized replay"] += 1
                    continue
                origin = sha256(raw).hexdigest() if archive else digest
                source = EVENT_BY_ORIGIN.get(origin, LOCAL) if event == LOCAL else event
                if origin in known:
                    report.duplicates += 1
                    # Previously seen loose bytes can gain tournament metadata.
                    if known[origin] != LOCAL or event == LOCAL:
                        continue
                reason = ""
                pair = ()
                try:
                    reader = reader or tracker_reader(cancelled)
                    pair = read_openings(raw, origin, source, reader=reader)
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
                pending.append((origin, source, reason, pair))
                if len(pending) >= 24 or monotonic() - last > 1:
                    store.publish(pending, REVISION)
                    pending.clear()
                    progress(report.added)
                    last = monotonic()
        except (OSError, BadZipFile, EOFError, ValueError, RuntimeError):
            report.skipped["Unreadable file"] += 1
            continue
        store.publish(pending, REVISION, None if report.cancelled else stamp)
        if archive:
            archives.add(digest)
        pending.clear()
        if report.cancelled:
            break
    if pending:
        store.publish(pending, REVISION)
    return report
