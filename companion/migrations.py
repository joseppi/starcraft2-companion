"""Version each SQLite file independently. Never copy a live SQLite file with shutil."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path


def check_version(db, path, supported):
    current = db.execute("PRAGMA user_version").fetchone()[0]
    if not 0 <= current <= supported:
        raise ValueError(
            f"{path.name} uses schema {current}. This version supports up to {supported}. "
            "Install the latest SC2 Companion before opening this profile."
        )
    return current


def preflight(path: Path, supported: int):
    if path.exists():
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            check_version(db, path, supported)


def backup(path, folder, version):
    folder.mkdir(exist_ok=True, parents=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = folder / f"{path.stem}-v{version}-{timestamp}.sqlite"
    partial = target.with_suffix(".partial")
    try:
        # A separate reader includes committed WAL data while the writer holds its reservation.
        with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            if copy.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError(f"Could not verify backup of {path.name}.")
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)


def migrate(path: Path, steps, backups: Path):
    """Steps are ordered by destination version and must not commit or call executescript."""
    with closing(sqlite3.connect(path)) as db, db:
        if check_version(db, path, len(steps)) == len(steps):
            return
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        current = check_version(db, path, len(steps))
        if current == len(steps):
            return
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
            backup(path, backups, current)
        for version, step in enumerate(steps[current:], current + 1):
            step(db)
            db.execute(f"PRAGMA user_version={version}")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError(f"Broken references in {path.name}.")
