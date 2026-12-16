from pathlib import Path
from threading import RLock
from time import perf_counter as monotonic

from sqlalchemy import URL, Column, Integer, MetaData, Table, Text, create_engine, select
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateTable

from .browsing.archive import ReplayArchive, replay_schema
from .maps import ALL_MAPS, DEFAULT, Presets
from .menu_check import MenuCheck
from .migrations import migrate
from .model import Build, Settings, layout, seed
from .play import ownership
from .session import Clock, macro_window
from .starters import missing_from

meta = MetaData()
library = Table(
    "library",
    meta,
    Column("id", Integer, primary_key=True),
    Column("data", Text, nullable=False),
    sqlite_autoincrement=True,
)
prefs = Table("prefs", meta, Column("name", Text, primary_key=True), Column("value", Text))


def library_v1(db):
    for table in (library, prefs):
        db.execute(str(CreateTable(table, if_not_exists=True).compile(dialect=sqlite.dialect())))
    # Reject incompatible legacy records before committing the schema marker.
    cfg = dict(db.execute("SELECT name, value FROM prefs"))
    ids = set()
    for key, raw in db.execute("SELECT id, data FROM library"):
        Build.model_validate_json(raw)
        ids.add(key)
    if cfg or ids:
        if not {"active", "selected", "settings"} <= cfg.keys():
            raise ValueError("Incomplete library preferences.")
        Settings.model_validate_json(cfg["settings"])
        if any(int(cfg[k]) not in ids | {0} for k in ("active", "selected")):
            raise ValueError("Library preferences reference a missing opening.")


def library_v2(db):
    """Keep earlier hotkeys and all library IDs when adding the match picker."""
    row = db.execute("SELECT value FROM prefs WHERE name='settings'").fetchone()
    if row:
        settings = Settings.model_validate_json(row[0])
        db.execute(
            "UPDATE prefs SET value=? WHERE name='settings' AND json_type(value,'$.companion_key') IS NULL",
            (settings.model_dump_json(),),
        )
        db.execute(
            "INSERT OR IGNORE INTO prefs(name, value) VALUES('map_presets', ?)",
            (Presets().model_dump_json(),),
        )


def library_v3(db):
    """Unattributed legacy tracks keep their verified totals and library IDs."""
    db.execute(
        """UPDATE library SET data=json_insert(data, '$.track.producers', json('[]'))
           WHERE json_type(data, '$.track')='object' AND json_type(data, '$.track.producers') IS NULL"""
    )


def library_v4(db):
    """Retire the loading-screen reader without touching preset lists or activation."""
    db.execute(
        """UPDATE prefs SET value=json_remove(value, '$.read_title')
           WHERE name='map_presets' AND json_type(value, '$.read_title') IS NOT NULL"""
    )


def library_v5(db):
    """Populate overlay defaults without changing existing preferences."""
    db.execute(
        """UPDATE prefs SET value=json_insert(value,
           '$.loading_enabled',json('true'), '$.strip_enabled',json('true'),
           '$.macro_enabled',json('false'), '$.macro_interval',30,
           '$.macro_sound',json('false'), '$.macro_pulse',json('true'))
           WHERE name='settings' AND json_type(value,'$.macro_enabled') IS NULL"""
    )


def library_v6(db):
    db.execute(
        """UPDATE prefs SET value=json_insert(value, '$.macro_duration', 6)
           WHERE name='settings' AND json_type(value,'$.macro_duration') IS NULL"""
    )


def library_v7(db):
    """Start the independent macro overlay at the previously shared placement."""
    db.execute(
        """UPDATE prefs SET value=json_insert(value, '$.macro_layout', json_object(
            'scale', coalesce(json_extract(value, '$.scale'), 1),
            'opacity', coalesce(json_extract(value, '$.opacity'), 1),
            'right', coalesce(json_extract(value, '$.right'), 24),
            'bottom', coalesce(json_extract(value, '$.bottom'), 270),
            'screen', coalesce(json_extract(value, '$.screen'), '')))
           WHERE name='settings' AND json_type(value,'$.macro_layout') IS NULL"""
    )


LIBRARY_MIGRATIONS = (
    library_v1,
    library_v2,
    library_v3,
    library_v4,
    library_v5,
    library_v6,
    library_v7,
    replay_schema,
)


def put(conn, **values):
    conn.execute(
        prefs.insert().prefix_with("OR REPLACE"),
        [{"name": k, "value": str(v)} for k, v in values.items()],
    )


class Service:
    def __init__(self, path, icons="", *, starters=(), on_create=None):
        self.folder = Path(path).parent
        self.menu_check = MenuCheck(self.folder)
        migrate(Path(path), LIBRARY_MIGRATIONS, self.folder / "backups")
        self.replays = ReplayArchive(path)
        self.engine = create_engine(URL.create("sqlite", database=str(path)))
        self.lock = RLock()
        self.revision = 0
        self.clock = Clock()
        self.playing_offline = False
        self.manual_id = 0
        with self.engine.begin() as conn:
            cfg = dict(conn.execute(select(prefs)).all())
            self.new_profile = not cfg
            personal = self.folder / "icons"
            saved_pack = personal.is_dir() and any(personal.glob("*.png"))
            if self.new_profile:
                if conn.execute(select(library.c.id).limit(1)).first():
                    raise ValueError("Incomplete library preferences.")
                key = conn.execute(
                    library.insert().values(data=seed().model_dump_json())
                ).inserted_primary_key[0]
                for build in starters:
                    conn.execute(library.insert().values(data=build.model_dump_json()))
                # If preparation fails the seed rolls back and the next open retries.
                if on_create is not None:
                    on_create()
                defaults = Settings(icons=str(personal) if saved_pack else icons)
                put(
                    conn,
                    selected=key,
                    active=key,
                    settings=defaults.model_dump_json(),
                    map_presets=Presets(lists={ALL_MAPS: {DEFAULT: [key]}}).model_dump_json(),
                )
                cfg = dict(conn.execute(select(prefs)).all())
            self.selected = int(cfg["selected"])
            self.active = int(cfg["active"])
            self.settings = Settings.model_validate_json(cfg["settings"])
            # A moved external pack can fall back to the profile copy. Respect an explicit clear.
            if saved_pack and self.settings.icons and not Path(self.settings.icons).is_dir():
                self.settings = self.settings.model_copy(update={"icons": str(personal)})
            self.builds = {
                i: Build.model_validate_json(b) for i, b in conn.execute(select(library))
            }
            self.presets = Presets.model_validate_json(cfg.get("map_presets", "{}")).clean(
                self.builds
            )
            # Only upgrade the original bundled opening, preserving review choices.
            original = self.builds.get(1)
            reference = seed()
            if (
                original
                and "stim_migrated" not in cfg
                and original.origin == reference.origin
                and original.player == reference.player
            ):
                legacy = [c for c in reference.cues if c.structure != "Stimpack"]

                def signature(cues):
                    return [(c.at, c.label, c.supply) for c in cues]

                if signature(original.cues) == signature(legacy):
                    original.cues.append(
                        next(c for c in reference.cues if c.structure == "Stimpack")
                    )
                    original.cues.sort(key=lambda c: c.at)
                    for index, cue in enumerate(original.cues):
                        cue.order = index
                    conn.execute(
                        library.update()
                        .where(library.c.id == 1)
                        .values(data=original.model_dump_json())
                    )
            if "stim_migrated" not in cfg:
                put(conn, stim_migrated=1)

    @property
    def practice_active(self):
        """Local launch and teardown, or a private SC2 client in another profile."""
        return self.playing_offline or ownership.active()

    def get(self, i):
        with self.lock:
            if i not in self.builds:
                raise KeyError("Build not found")
            return self.builds[i]

    def missing_starters(self):
        with self.lock:
            return missing_from(self.builds.values())

    def promote_matchup(self, key, matchup):
        """Only change the first choice for this matchup. Keep the live session intact."""
        with self.lock:
            if matchup not in ("TvT", "TvP", "TvZ") or self.get(key).matchup != matchup:
                raise ValueError("Choose a practice build for the same matchup.")
            cfg = self.presets.model_copy(deep=True)
            cfg.replace(ALL_MAPS, matchup, [key, *cfg.entries(ALL_MAPS, matchup)])
            self.set_presets(cfg)

    def set_presets(self, presets):
        with self.lock:
            updated = Presets.model_validate(presets.model_dump()).clean(self.builds)
            if updated != self.presets:
                with self.engine.begin() as conn:
                    put(conn, map_presets=updated.model_dump_json())
                self.presets = updated
                self.revision += 1

    @property
    def automatic_default(self):
        if self.active and self.presets.enabled:
            return self.presets.preferred(ALL_MAPS, DEFAULT, self.active)
        return self.active

    def use_default(self, key):
        """Promote a reference atomically, without restarting an ongoing match or practice."""
        self.enable_practice(key, promote=True)

    def enable_practice(self, key, *, promote=False):
        with self.lock:
            self.get(key)
            cfg = self.presets.model_copy(deep=True)
            cfg.enabled = True
            if promote:
                cfg.replace(ALL_MAPS, DEFAULT, [key, *cfg.entries(ALL_MAPS, DEFAULT)])
            match = self.clock.match
            playing = match is not None and not match.loading and not self.clock.manual
            current = self.snapshot()["id"] if playing else None
            with self.engine.begin() as conn:
                put(conn, active=key, map_presets=cfg.model_dump_json())
            if playing:
                match.frozen = current
            self.presets = cfg
            self.active = key
            self.revision += 1

    def pick(self, match, key):
        """A loading-screen choice belongs to this match, even if a click arrives late."""
        with self.lock:
            if (
                self.clock.match is not match
                or not match.loading
                or self.clock.manual
                or not self.active
                or not self.presets.enabled
                or key not in self.builds
            ):
                return False
            match.chosen = key
            match.dismissed = True
            return True

    def configure(self, settings, *, add_starters=False):
        with self.lock:
            additions = self.missing_starters() if add_starters else []
            for b in (*self.builds.values(), *additions):
                try:
                    layout(b, settings.speed)
                except ValueError as exc:
                    raise ValueError(f"{b.name} · {exc}") from exc
            added = {}
            with self.engine.begin() as conn:
                for b in additions:
                    result = conn.execute(library.insert().values(data=b.model_dump_json()))
                    added[result.inserted_primary_key[0]] = b
                selected = self.selected or next(iter(added), 0)
                if selected != self.selected:
                    put(conn, selected=selected)
                put(conn, settings=settings.model_dump_json())
            self.builds.update(added)
            self.selected = selected
            self.settings = settings
            self.revision += 1

    def choose(self, i, activate=False):
        with self.lock:
            self.get(i)
            with self.engine.begin() as conn:
                put(conn, selected=i)
                if activate:
                    put(conn, active=i)
            self.selected = i
            if activate:
                self.active = i
                self.clock = Clock()
            self.revision += 1

    def named_openings(self, name, player, *, exclude=None):
        """A missing player cannot distinguish two otherwise identical titles."""
        with self.lock:
            return {
                key: build
                for key, build in self.builds.items()
                if key != exclude
                and build.name.strip().casefold() == name.strip().casefold()
                and not (player and build.player and player != build.player)
            }

    def save(self, b, i=None, activate=False, select_saved=True, expected=None):
        # Review edits a mutable draft. Validate and detach it before persistence.
        b = Build.model_validate(b.model_dump())
        if b.plan is not None:
            from .planning.engine import simulate
            from .planning.reference import variation

            forecast = simulate(b.plan)
            if forecast.blocked or not forecast.actions:
                raise ValueError("Resolve the unfinished priorities before saving the plan.")
            calculated = variation(b.plan, forecast, b.name)
            if b.cues != calculated.cues or b.cutoff != calculated.cutoff or b.source != "Planner":
                raise ValueError("Edit priorities in the planner or make a manual copy.")
        elif b.source == "Planner":
            raise ValueError("A planner variation needs its production queues and priorities.")
        with self.lock:
            if expected is not None and self.get(i) is not expected:
                raise ValueError("This opening changed during review. Reopen it before replacing.")
            if (
                i is not None
                and self.get(i).name.strip().casefold() != b.name.strip().casefold()
                and self.named_openings(b.name, b.player, exclude=i)
            ):
                raise ValueError("Another opening uses this name. Choose a different name.")
            if not b.visible:
                raise ValueError("Include at least one action before cutoff.")
            layout(b, self.settings.speed)
            with self.engine.begin() as conn:
                if i is None:
                    i = conn.execute(
                        library.insert().values(data=b.model_dump_json())
                    ).inserted_primary_key[0]
                else:
                    conn.execute(
                        library.update().where(library.c.id == i).values(data=b.model_dump_json())
                    )
                if select_saved or activate:
                    put(conn, selected=i)
                if activate:
                    put(conn, active=i)
            self.builds[i] = b
            if select_saved or activate:
                self.selected = i
            if activate:
                self.active = i
                self.clock = Clock()
            self.revision += 1
            return i

    def patch(self, i, changes):
        with self.lock:
            data = self.get(i).model_dump()
            self.save(Build.model_validate(data | changes), i, select_saved=False)
            return self.get(i)

    def delete(self, i):
        with self.lock:
            self.get(i)
            selected = (
                self.selected if self.selected != i else next((k for k in self.builds if k != i), 0)
            )
            active = 0 if self.active == i else self.active
            presets = self.presets.model_copy(deep=True).clean(self.builds.keys() - {i})
            with self.engine.begin() as conn:
                conn.execute(library.delete().where(library.c.id == i))
                put(conn, selected=selected, active=active, map_presets=presets.model_dump_json())
            del self.builds[i]
            self.presets = presets
            self.selected, self.active = selected, active
            if not active and not self.clock.manual:
                self.clock = Clock()
            if self.manual_id == i:
                if self.clock.manual:
                    self.clock = Clock()
                self.manual_id = 0
            self.revision += 1

    def control(self, action, i=None):
        with self.lock:
            now = monotonic()
            if action == "visibility":
                self.clock.hidden = not self.clock.hidden
            elif action == "auto":
                self.clock = Clock()
            elif action == "disarm":
                with self.engine.begin() as conn:
                    put(conn, active=0)
                self.active = 0
                if not self.clock.manual:
                    self.clock = Clock()
                self.revision += 1
            elif action in ("toggle", "reset", "start"):
                if not self.clock.manual or action == "start":
                    selected = self.selected if i is None else i
                    self.get(selected)
                    self.manual_id = selected
                    self.clock = Clock()
                if action == "reset":
                    self.clock = Clock(manual=True, status="Ready")
                else:
                    if (
                        self.clock.status == "Complete"
                        or self.clock.elapsed(now) >= self.get(self.manual_id).cutoff
                    ):
                        self.clock = Clock()
                    self.clock.toggle(now)
            else:
                raise ValueError("Unknown control")
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            c = self.clock
            i = self.manual_id if c.manual else self.active
            if not c.manual and c.match and (self.presets.lists or c.match.frozen is not None):
                i = c.match.resolve(self.presets, self.active, self.builds)
            elapsed = c.elapsed(monotonic())
            cutoff = self.builds[i].cutoff if i else 0
            # A fractional clock can stop just shy of cutoff. Wait for confirmation
            # before ending the strip, even if interpolation reaches the boundary.
            if not c.manual and 0 <= c.sample < cutoff:
                elapsed = min(elapsed, cutoff - 0.001)
            if c.manual and elapsed >= cutoff:
                c.status = "Complete"
                c.base = elapsed = cutoff
            if not i:
                elapsed = 0
            status = c.status if i else "Inactive"
            live = status in ("In game", "Game paused")
            macro = bool(
                i and not c.manual and live and self.settings.macro_enabled and c.sample >= cutoff
            )
            cycle = (
                macro_window(
                    c.sample, cutoff, self.settings.macro_interval, self.settings.macro_duration
                )
                if macro
                else None
            )
            if i and elapsed >= cutoff and (c.manual or live) and not macro:
                status = "Complete"
            strip = bool(
                i and elapsed < cutoff and (c.manual or (live and self.settings.strip_enabled))
            )
            visible = not c.hidden and (strip or cycle is not None)
            return {
                "id": i,
                "active": self.active,
                "selected": self.selected,
                "manual": c.manual,
                "elapsed": min(elapsed, cutoff),
                "macro_active": macro,
                "macro_cycle": cycle,
                "game_time": c.sample if macro else None,
                "visible": visible,
                "status": status,
                "hidden": c.hidden,
            }
