"""SQLite storage for Discover. Each operation owns its thread-local connection."""

import gzip
import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from statistics import median

from .migrations import migrate
from .model import Build
from .planning.benchmarks import observed
from .planning.catalog import TAGS, opening
from .planning.spec import LOOPS
from .vods import parse_video

BUNDLED = Path(__file__).with_name("openings.jsonl.gz")
BUNDLED_SHA256 = "0b4ee6c56c22c80fe3818bd4a82cd513b5fccbd6b45fb62307e5b4a1bc528836"
REVIEWED = "reviewed"
REVIEWED_NAME = "Reviewed openings"
PAGE_SIZE = 100
# The UI can select only these columns. Sort the index before applying LIMIT.
SORTS = {
    "Date": "played",
    "Tag": "tag_rank(tag)",
    "Patch": "patch_key(version)",
    "Benchmark": "ready",
    "Player": "player COLLATE NOCASE",
    "Map": "map_name COLLATE NOCASE",
    "Matchup": "matchup",
    "Build name": "name COLLATE NOCASE",
}


def patch_key(version):
    """Compare numeric components, including the build number. Unknown versions sort last."""
    parts = version.split(".")
    if not all(p.isascii() and p.isdecimal() for p in parts):
        return None
    return ".".join(p.zfill(50) for p in parts)


# Keep large payloads off the pages touched by searches and median comparisons.
SCHEMA = """
CREATE TABLE IF NOT EXISTS openings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event TEXT NOT NULL, origin TEXT NOT NULL, team INTEGER NOT NULL,
    name TEXT NOT NULL, player TEXT NOT NULL, opponent TEXT NOT NULL, map_name TEXT NOT NULL,
    matchup TEXT NOT NULL, tag TEXT NOT NULL, units TEXT NOT NULL,
    played TEXT NOT NULL, ready INTEGER NOT NULL, disruption TEXT NOT NULL,
    compatible INTEGER NOT NULL, cohort TEXT NOT NULL, search_text TEXT NOT NULL,
    UNIQUE(event, origin, team)
);
CREATE TABLE IF NOT EXISTS timelines (
    id INTEGER PRIMARY KEY REFERENCES openings(id) ON DELETE CASCADE,
    payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS by_date ON openings(played DESC, (disruption='') DESC, id);
CREATE INDEX IF NOT EXISTS by_cohort ON openings(cohort, disruption, origin, ready);
"""


def catalog_v1(db):
    for statement in SCHEMA.split(";"):
        if statement.strip():
            db.execute(statement)
    db.execute("SELECT id, payload FROM timelines LIMIT 0")
    db.execute("SELECT event, team, compatible, search_text FROM openings LIMIT 0")


def catalog_v2(db):
    """Rebuild only the derived card fields. Keep row ids and original replay data intact."""
    for row_id, payload in db.execute("SELECT id, payload FROM timelines"):
        build = Build.model_validate_json(payload)
        name, tag, units, ready, group, search = card_fields(build)
        db.execute(
            "UPDATE openings SET name=?, tag=?, units=?, ready=?, cohort=?, search_text=? WHERE id=?",
            (name, tag, units, ready, group, search, row_id),
        )


def catalog_v3(db):
    # Keep sorting off the larger replay payloads after this one-time upgrade.
    if "version" not in {row[1] for row in db.execute("PRAGMA table_info(openings)")}:
        db.execute("ALTER TABLE openings ADD COLUMN version TEXT NOT NULL DEFAULT ''")
    db.execute(
        """UPDATE openings SET version=coalesce((
            SELECT json_extract(payload, '$.version') FROM timelines WHERE id=openings.id
        ), '')"""
    )


def catalog_v4(db):
    # Both sides of a TvT share one recording. Reindexing replaces opening IDs.
    db.execute(
        "CREATE TABLE IF NOT EXISTS replay_vods (origin TEXT PRIMARY KEY, url TEXT NOT NULL)"
    )


def catalog_v5(db):
    # Earlier upgrades through v2 already rebuilt the index with quantities.
    if db.execute(
        "SELECT 1 FROM openings WHERE json_type(units, '$[0]')='text' LIMIT 1"
    ).fetchone():
        catalog_v2(db)


def catalog_v6(db):
    """Reserve producer histories on old indexes without discarding reviewed openings."""
    db.execute(
        """UPDATE timelines SET payload=json_insert(payload, '$.track.producers', json('[]'))
           WHERE json_type(payload, '$.track')='object' AND json_type(payload, '$.track.producers') IS NULL"""
    )


CATALOG_MIGRATIONS = (catalog_v1, catalog_v2, catalog_v3, catalog_v4, catalog_v5, catalog_v6)


@dataclass(frozen=True, slots=True)
class Summary:
    id: int
    event: str
    name: str
    player: str
    opponent: str
    map_name: str
    matchup: str
    tag: str
    army: tuple[tuple[str, int], ...]
    ready: int
    disruption: str
    played: str
    version: str
    origin: str

    @property
    def units(self):
        return tuple(kind for kind, _ in self.army)


@dataclass(frozen=True)
class Page:
    rows: list[Summary]
    matches: int
    total: int
    compatible: int


def cohort(b, card):
    ready = card.ready or b.track.ready
    # A reviewed push can be substantially later than the initial automatic checkpoint.
    target = b.track.target if ready == b.track.ready else card.primary
    production = [
        c.structure
        for c in b.cues
        if c.enabled
        and c.at <= ready / LOOPS
        and c.structure in ("Command Center", "Factory", "Starport", "Barracks")
    ]
    return json.dumps([b.matchup, b.version, target, card.tag, production])


def card_fields(b):
    t = b.track
    card = opening(b)
    name = b.name if b.creator == REVIEWED_NAME else card.tournament_name(b.player)
    text = " ".join(
        [
            name,
            card.original,
            card.alias,
            b.name,
            b.player,
            b.map_name,
            b.version,
            t.opponent,
            b.creator,
            card.tag,
            t.target,
            b.matchup,
            *t.units,
            *[c.label for c in b.visible],
        ]
    ).casefold()
    return name, card.tag, json.dumps(card.army), card.ready or t.ready, cohort(b, card), text


def index_values(key, b):
    t = b.track
    name, tag, units, ready, group, text = card_fields(b)
    return (
        key,
        b.origin,
        b.team,
        name,
        b.player,
        t.opponent,
        b.map_name,
        b.matchup,
        tag,
        units,
        t.played,
        ready,
        t.disruption,
        not patch_warning(b),
        group,
        text,
        b.version,
    )


class ReplayStore:
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "catalog.sqlite"
        migrate(self.path, CATALOG_MIGRATIONS, folder.parent / "backups")
        with closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")

    def connect(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def events(self):
        with closing(self.connect()) as db:
            return {key for (key,) in db.execute("SELECT DISTINCT event FROM openings")}

    @staticmethod
    def saved_vods(folder):
        """Library can read links before Discover is opened, without creating or migrating it."""
        path = folder / "catalog.sqlite"
        if not path.is_file():
            return {}
        try:
            with closing(
                sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.1)
            ) as db:
                return ReplayStore._read_vods(db)
        except sqlite3.Error:
            # Missing VOD table on older profiles, or Discover is unavailable.
            return {}

    def custom_vods(self):
        with closing(self.connect()) as db:
            return self._read_vods(db)

    @staticmethod
    def _read_vods(db):
        videos = {}
        for origin, url in db.execute(
            "SELECT origin, url FROM replay_vods WHERE typeof(url)='text'"
        ):
            try:
                videos[origin] = parse_video(url, require_time=True)
            except ValueError:
                continue
        return videos

    def set_vod(self, origin, url):
        with closing(self.connect()) as db, db:
            if url is None:
                db.execute("DELETE FROM replay_vods WHERE origin=?", (origin,))
            else:
                db.execute(
                    "INSERT OR REPLACE INTO replay_vods VALUES (?, ?)",
                    (origin, parse_video(url, require_time=True).url),
                )

    def migrate(self, events):
        """Read each legacy JSON array once. Leave the originals intact."""
        known = self.events()
        errors = []
        for key, event in events.items():
            path = self.path.with_name(key + ".json")
            if key in known or not path.is_file():
                continue
            try:
                with closing(self.connect()) as source:
                    data = path.read_text(encoding="utf-8")
                    if not data.lstrip().startswith("["):
                        raise ValueError("Expected replay array")
                    entries = source.execute("SELECT value FROM json_each(?)", (data,))
                    self.replace(
                        key, event.name, (Build.model_validate_json(row[0]) for row in entries)
                    )
            except (OSError, ValueError, sqlite3.Error):
                errors.append(event.name)
        return errors

    @staticmethod
    def _insert(db, key, name, build):
        if (
            not observed(build)
            or build.track.ready is None
            or build.creator != name
            or not build.visible
            or build.team is None
        ):
            raise ValueError("Invalid catalog. Download the event again.")
        cursor = db.execute(
            """
            INSERT OR REPLACE INTO openings
            (event, origin, team, name, player, opponent, map_name, matchup, tag,
             units, played, ready, disruption, compatible, cohort, search_text, version)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            index_values(key, build),
        )
        db.execute(
            "INSERT INTO timelines VALUES (?,?)", (cursor.lastrowid, build.model_dump_json())
        )

    def install_bundled(self):
        """Add missing groups atomically without replacing local events or VODs."""
        from .discovery import EVENTS

        names = {event.name: key for key, event in EVENTS.items()}
        names[REVIEWED_NAME] = REVIEWED
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            known = {key for (key,) in db.execute("SELECT DISTINCT event FROM openings")}
            # Keep legacy imports available to migrate() when Discover opens.
            known.update(key for key in EVENTS if self.path.with_name(key + ".json").is_file())
            missing = set(names.values()) - known
            if not missing:
                return
            installed = set()
            with BUNDLED.open("rb") as source:
                if hashlib.file_digest(source, "sha256").hexdigest() != BUNDLED_SHA256:
                    raise ValueError("Incomplete Discover catalog. Reinstall the application.")
                source.seek(0)
                with gzip.GzipFile(fileobj=source, mode="rb") as rows:
                    for payload in rows:
                        build = Build.model_validate_json(payload)
                        key = names.get(build.creator)
                        if key in missing:
                            self._insert(db, key, build.creator, build)
                            installed.add(key)
            if installed != missing:
                raise ValueError("Incomplete Discover catalog. Reinstall the application.")

    def replace(self, key, name, builds, check=lambda: None):
        """WAL readers see the previous event until the whole replacement commits."""
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM openings WHERE event=?", (key,))
            for b in builds:
                check()
                self._insert(db, key, name, b)
            count = db.execute("SELECT count(*) FROM openings WHERE event=?", (key,)).fetchone()[0]
            if not count:
                raise ValueError("No matching professional Terran openings found.")
            check()
            return count

    def page(
        self,
        event=None,
        query="",
        matchup="",
        tag="",
        clean=True,
        compatible=True,
        offset=0,
        *,
        sort="Date",
        descending=None,
        vod_origins=None,
        verified_origins=None,
    ):
        column = SORTS[sort]
        if descending is None:
            descending = sort in ("Date", "Patch")
        order = column + (" DESC" if descending else " ASC") + " NULLS LAST"
        if sort != "Date":
            order += ", played DESC"
        where = " WHERE event=?" if event else " WHERE 1"
        args = [event] if event else []
        if verified_origins is not None:
            where += " AND origin IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(sorted(verified_origins)))
        with closing(self.connect()) as db:
            if sort == "Patch":
                db.create_function("patch_key", 1, patch_key, deterministic=True)
            if sort == "Tag":
                ranks = {tag: i for i, tag in enumerate(TAGS)}
                db.create_function("tag_rank", 1, ranks.get, deterministic=True)
            db.execute("BEGIN")
            total, compatible_count = db.execute(
                "SELECT count(*), coalesce(sum(compatible),0) FROM openings" + where, args
            ).fetchone()
            if clean:
                where += " AND disruption=''"
            if compatible:
                where += " AND compatible=1"
            if vod_origins is not None:
                where += " AND origin IN (SELECT value FROM json_each(?))"
                args.append(json.dumps(list(vod_origins)))
            if matchup:
                where += " AND matchup=?"
                args.append(matchup)
            if tag:
                where += " AND tag=?"
                args.append(tag)
            terms = query.casefold().split()
            if len(terms) > 64:
                # Avoid SQLite expression depth limits on long pasted searches.
                where += (
                    " AND NOT EXISTS (SELECT 1 FROM json_each(?) WHERE instr(search_text,value)=0)"
                )
                args.append(json.dumps(terms))
            else:
                where += " AND instr(search_text,?) > 0" * len(terms)
                args.extend(terms)
            matches = db.execute("SELECT count(*) FROM openings" + where, args).fetchone()[0]
            result = db.execute(
                """
                SELECT id,event,name,player,opponent,map_name,matchup,tag,units,ready,disruption,
                    played,version,origin
                FROM openings
            """
                + where
                + " ORDER BY "
                + order
                + ", (disruption='') DESC, id LIMIT ? OFFSET ?",
                (*args, PAGE_SIZE, offset),
            )
            rows = [
                Summary(*row[:8], tuple(map(tuple, json.loads(row[8]))), *row[9:]) for row in result
            ]
            return Page(rows, matches, total, compatible_count)

    def load(self, row_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT payload FROM timelines WHERE id=?", (row_id,)).fetchone()
        if not row:
            raise ValueError("Opening replaced. Refresh the tournament.")
        build = Build.model_validate_json(row[0])
        if not observed(build) or not build.visible:
            raise ValueError("Invalid replay data. Rebuild the tournament.")
        return build

    def comparison(self, build, *, verified_origins=None):
        card = opening(build)
        where = "WHERE cohort=? AND disruption='' AND origin<>?"
        args = [cohort(build, card), build.origin]
        if verified_origins is not None:
            where += " AND origin IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(sorted(verified_origins)))
        with closing(self.connect()) as db:
            times = [t for (t,) in db.execute("SELECT ready FROM openings " + where, args)]
        if len(times) < 3:
            return "Too few comparable games"
        delta = ((card.ready or build.track.ready) - median(times)) / LOOPS
        return f"{delta:+.1f}s vs median of {len(times)} games"


def patch_warning(build):
    """Screen the indexed opening, including old catalogs, against 5.0.17."""
    track = build.track
    workers = track.units.get("SCV", ([], []))[0].count(0)
    if workers != 12:
        return f"{workers} starting SCVs recorded. Patch 5.0.17 starts with 12."
    version = build.version.split(".")[:3]
    if build.creator == REVIEWED_NAME and version[:1] == ["4"]:
        return f"Recorded on {build.version}. Timings may differ on 5.0.17."
    if version[:2] != ["5", "0"] or len(version) != 3 or not version[2].isdigit():
        return "Unverified replay patch."
    patch = int(version[2])
    if patch not in (12, 13, 14, 15, 17):
        return "Outside the reviewed 5.0.17 opening economy."
    if patch == 17:
        return ""
    changes = []
    end = build.cutoff * LOOPS
    for kind, affected, reason in (
        ("Cyclone", (12, 13), "Cyclone cost, supply and Tech Lab"),
        ("Viking", (12, 13, 14), "Viking cost"),
        ("Ghost", (14,), "Ghost supply"),
    ):
        born = track.units.get(kind, ([], []))[0]
        if born and born[0] < end and patch in affected:
            changes.append(reason)
    for cue in build.visible:
        if (
            patch == 12
            and cue.structure
            in {
                "Armory",
                "Infantry Armor Level 2",
                "Infantry Armor Level 3",
                "Infantry Weapons Level 2",
                "Infantry Weapons Level 3",
            }
        ) or (cue.structure == "Sensor Tower" and patch <= 13):
            changes.append(cue.structure + " cost")
    return "Changed since this replay: " + ", ".join(dict.fromkeys(changes)) if changes else ""
