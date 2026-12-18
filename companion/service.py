import json
from pathlib import Path
from threading import RLock
from time import perf_counter as monotonic

from sqlalchemy import URL, Column, Integer, MetaData, Table, Text, create_engine, select
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateTable

from .browsing.archive import (
    ReplayArchive,
    archive_order_queue,
    archived_estimates,
    archived_waves,
    practice_schema,
    replay_schema,
)
from .maps import ALL_MAPS, DEFAULT, LADDER_MAPS, NextGame, Preparation, Presets, groups_for
from .menu_check import MenuCheck
from .migrations import migrate
from .model import Build, Settings, layout, seed
from .plan_library import PlanLibrary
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


def library_v10(db):
    """Keep ordered global lists. Older per-map priorities remain in the v9 backup."""
    prefs = dict(db.execute("SELECT name, value FROM prefs"))
    if "map_presets" not in prefs:
        return
    data = json.loads(prefs["map_presets"])
    if "by_race" in data:
        return
    valid = {row[0] for row in db.execute("SELECT id FROM library")}
    lists = {}
    for arena, groups in data.get("lists", {}).items():
        for group, keys in groups.items():
            if arena != ALL_MAPS and group == DEFAULT:
                # The old map-only Random list has no per-opponent equivalent.
                continue
            available = list(dict.fromkeys(k for k in keys if k in valid))
            if available:
                lists.setdefault(arena, {})[group] = (
                    available if arena == ALL_MAPS else available[:1]
                )
    updated = Presets(
        by_race={"Terran": lists} if lists else {},
        enabled=data.get("enabled", True) and bool(int(prefs["active"])),
    )
    db.execute("UPDATE prefs SET value=? WHERE name='map_presets'", (updated.model_dump_json(),))


def library_v19(db):
    """Keep title recognition opt-in, independent of the retired preset option."""
    db.execute(
        """UPDATE prefs SET value=json_insert(value, '$.detect_loading_map', json('false'))
           WHERE name='settings' AND json_type(value, '$.detect_loading_map') IS NULL"""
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
    practice_schema,
    library_v10,
    archived_estimates,
    archived_estimates,  # v12 retries missing estimates with defensive and late groups.
    archived_waves,
    archive_order_queue,
    archive_order_queue,  # v15 adds expansion starts and production around the order.
    archive_order_queue,  # v16 separates reactive counterattacks from opening plans.
    archive_order_queue,  # v17 adds research orders and completion markers.
    archive_order_queue,  # v18 rechecks final fights and production before the third CC.
    library_v19,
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
        self.practice_history = ReplayArchive(path, practice=True)
        self.engine = create_engine(URL.create("sqlite", database=str(path)))
        self.lock = RLock()
        self.revision = 0
        self.preparation = Preparation()
        self.plan_library = PlanLibrary(self.folder)
        self.clock = Clock(preparation=self.preparation)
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
                    map_presets=Presets(
                        by_race={"Terran": {DEFAULT: {seed().matchup: [key]}}}
                    ).model_dump_json(),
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
            self.preparation.race = self.presets.race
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

        if any(
            isinstance(key, str)
            for lists in self.presets.by_race.values()
            for groups in lists.values()
            for keys in groups.values()
            for key in keys
        ):
            self.refresh_plan_library()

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

    @property
    def has_map_plan(self):
        return self.settings.detect_loading_map and any(
            name in LADDER_MAPS for name in self.presets.lists
        )

    @property
    def has_plan(self):
        return bool(self.presets.lists.get(DEFAULT)) or self.has_map_plan

    @property
    def automatic(self):
        return self.presets.enabled and (self.usable(self.active) or self.has_plan)

    @property
    def next_game(self):
        return self.preparation.next_game

    @property
    def monitoring(self):
        match = self.clock.match
        return bool(
            self.usable(self.active)
            or self.automatic
            or self.next_game
            or match
            and (match.override or match.frozen)
        )

    @property
    def picker_enabled(self):
        return bool(self.next_game or (self.presets.enabled and self.has_plan))

    def target(self, key):
        """The HTTP build API retains integer IDs. Replays use their participant identity."""
        if isinstance(key, str):
            return self.plan_library.timings[key]
        return self.get(key)

    def usable(self, key, race=None):
        race = race or self.presets.race
        if isinstance(key, str):
            timing = self.plan_library.timings.get(key)
            return timing is not None and timing.race == race
        return race == "Terran" and key in self.builds

    def refresh_plan_library(self):
        with self.lock:
            previous = self.plan_library.cards, self.plan_library.issue
            if self.plan_library.refresh(self.settings.speed):
                updated = self.presets.model_copy(deep=True).clean(
                    self.builds, self.plan_library.cards
                )
                self.set_presets(updated)
            if previous != (self.plan_library.cards, self.plan_library.issue):
                self.revision += 1
            if self.next_game and not self.usable(self.next_game.keys[0]):
                self.cancel_next_game()

    def promote_matchup(self, key, matchup):
        """Only change the first choice for this matchup. Keep the live session intact."""
        with self.lock:
            race = next(
                (r for r in ("Terran", "Zerg", "Protoss") if matchup in groups_for(r)[1:]), None
            )
            if not race or not self.usable(key, race) or self.target(key).matchup != matchup:
                raise ValueError("Choose a practice build for the same matchup.")
            cfg = self.presets.model_copy(deep=True)
            cfg.race = race
            cfg.replace(DEFAULT, matchup, [key])
            self.set_presets(cfg)

    def set_presets(self, presets):
        with self.lock:
            updated = Presets.model_validate(presets.model_dump()).clean(self.builds)
            if updated != self.presets:
                with self.engine.begin() as conn:
                    put(conn, map_presets=updated.model_dump_json())
                self.apply_presets(updated)
                self.revision += 1

    def apply_presets(self, updated):
        if updated.race != self.presets.race:
            self.cancel_next_game()
            self.reset_loading_choice()
            self.preparation.race = updated.race
            match = self.clock.match
            if match and match.loading:
                match.group = DEFAULT
        self.presets = updated

    def set_race(self, race):
        with self.lock:
            self.set_presets(self.presets.model_copy(update={"race": race}))

    def use_next_game(self, key, arena="", group=""):
        """Snapshot the explicit selection, never the multiplayer fallback lists."""
        with self.lock:
            keys = [key]
            if arena:
                if (
                    arena not in (DEFAULT, *LADDER_MAPS)
                    or group not in groups_for(self.presets.race)[1:]
                ):
                    raise ValueError("Select a current map and matchup.")
                options = self.presets.choices(arena, group)
                if key not in options:
                    raise ValueError("This slot has changed.")
                keys += [k for k in options if k != key and self.usable(k)]
            if not self.usable(key):
                raise ValueError("This opening is unavailable.")
            self.preparation.next_game = NextGame(tuple(keys), group, arena)
            self.reset_loading_choice()
            self.revision += 1

    def reset_loading_choice(self):
        match = self.clock.match
        if match and match.loading:
            match.chosen = 0
            match.dismissed = False
            match.manual_group = False

    def cancel_next_game(self):
        with self.lock:
            if self.next_game:
                self.preparation.next_game = None
                self.reset_loading_choice()
                self.revision += 1

    def pending_for(self, match):
        if match.eligible is False:
            return None
        if match.override:
            return match.override
        if match.loading or match.awaiting_players:
            return self.next_game
        return None

    def map_choices(self, match):
        """Only an explicit, usable Strategy assignment outranks Multiplayer."""
        if (
            not self.settings.detect_loading_map
            or not self.presets.enabled
            or match.eligible is not True
            or match.arena not in LADDER_MAPS
            or match.group == DEFAULT
        ):
            return []
        primary = self.presets.entries(match.arena, match.group)
        if not primary or not self.usable(primary[0]):
            return []
        return [k for k in self.presets.choices(match.arena, match.group) if self.usable(k)]

    def opening_choices(self, match):
        """Single source of ordering for the picker and automatic start."""
        override = self.pending_for(match)
        if override:
            options = [k for k in override.keys if self.usable(k)]
            if options:
                return options
        fallback = [self.active] if self.usable(self.active) else []
        if not self.automatic:
            return fallback
        map_picks = self.map_choices(match)
        if map_picks:
            return map_picks
        defaults = [k for k in self.presets.choices(DEFAULT, match.group) if self.usable(k)]
        return defaults or fallback

    def match_opening(self, match):
        if match.frozen is not None:
            return (
                match.frozen
                if match.frozen in self.builds or match.frozen in self.plan_library.timings
                else 0
            )
        options = self.opening_choices(match)
        manual = (
            match.eligible is not False
            and self.usable(match.chosen)
            and (not self.pending_for(match) or match.chosen in options)
        )
        key = match.chosen if manual else next(iter(options), 0)
        if not match.loading and not match.awaiting_players:
            match.frozen = key
        return key

    @property
    def automatic_default(self):
        if self.next_game and self.usable(self.next_game.keys[0]):
            return self.next_game.keys[0]
        if self.automatic:
            choices = [k for k in self.presets.choices(DEFAULT, DEFAULT) if self.usable(k)]
            if self.active in choices:
                return self.active
            if choices:
                return choices[0]
        return self.active if self.usable(self.active) else 0

    def use_default(self, key):
        """Promote a reference atomically, without restarting an ongoing match or practice."""
        self.enable_practice(key, promote=True)

    def enable_practice(self, key, *, promote=False):
        with self.lock:
            if key:
                self.get(key)
            elif not self.has_plan:
                raise ValueError("Choose an opening first.")
            cfg = self.presets.model_copy(deep=True)
            cfg.enabled = True
            if promote:
                cfg.race = "Terran"
                matchup = self.get(key).matchup
                if matchup in groups_for("Terran")[1:]:
                    cfg.replace(DEFAULT, matchup, [key])
                else:
                    for group in groups_for("Terran")[1:]:
                        cfg.replace(DEFAULT, group, [key])
            match = self.clock.match
            playing = match is not None and not match.loading and not self.clock.manual
            current = self.match_opening(match) if playing else None
            with self.engine.begin() as conn:
                put(conn, active=key, map_presets=cfg.model_dump_json())
            if playing:
                match.frozen = current
            self.apply_presets(cfg)
            self.active = key
            self.revision += 1

    def pick(self, match, key):
        """A loading-screen choice belongs to this match, even if a click arrives late."""
        with self.lock:
            if (
                self.clock.match is not match
                or not match.loading
                or self.clock.manual
                or not self.picker_enabled
                or match.eligible is False
                or not self.usable(key)
                or (self.pending_for(match) and key not in self.opening_choices(match))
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
            speed_changed = self.settings.speed != settings.speed
            self.settings = settings
            if speed_changed and self.plan_library.cards:
                self.refresh_plan_library()
            self.revision += 1

    def activate_build(self, conn, key):
        # Integer activation is the existing Terran build API. Re-arm it
        # even if the current plan was disarmed or belonged to another race.
        cfg = self.presets.model_copy(update={"race": "Terran", "enabled": True})
        put(conn, active=key, map_presets=cfg.model_dump_json())
        return cfg

    def choose(self, i, activate=False):
        with self.lock:
            self.get(i)
            with self.engine.begin() as conn:
                put(conn, selected=i)
                if activate:
                    cfg = self.activate_build(conn, i)
            self.selected = i
            if activate:
                self.apply_presets(cfg)
                self.active = i
                self.clock = Clock(preparation=self.preparation)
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
                    cfg = self.activate_build(conn, i)
            self.builds[i] = b
            if select_saved or activate:
                self.selected = i
            if activate:
                self.apply_presets(cfg)
                self.active = i
                self.clock = Clock(preparation=self.preparation)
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
            if self.next_game and self.next_game.keys[0] == i:
                self.cancel_next_game()
            self.presets = presets
            self.selected, self.active = selected, active
            if not self.monitoring and not self.clock.manual:
                self.clock = Clock(preparation=self.preparation)
            if self.manual_id == i:
                if self.clock.manual:
                    self.clock = Clock(preparation=self.preparation)
                self.manual_id = 0
            self.revision += 1

    def control(self, action, i=None):
        with self.lock:
            now = monotonic()
            if action == "visibility":
                self.clock.hidden = not self.clock.hidden
            elif action == "auto":
                self.clock = Clock(preparation=self.preparation)
            elif action == "disarm":
                cfg = self.presets.model_copy(update={"enabled": False})
                with self.engine.begin() as conn:
                    put(conn, active=0, map_presets=cfg.model_dump_json())
                self.presets = cfg
                self.cancel_next_game()
                self.active = 0
                if not self.clock.manual:
                    self.clock = Clock(preparation=self.preparation)
                self.revision += 1
            elif action in ("toggle", "reset", "start"):
                if not self.clock.manual or action == "start":
                    selected = self.selected if i is None else i
                    self.get(selected)
                    self.manual_id = selected
                    self.clock = Clock(preparation=self.preparation)
                if action == "reset":
                    self.clock = Clock(manual=True, status="Ready", preparation=self.preparation)
                else:
                    if (
                        self.clock.status == "Complete"
                        or self.clock.elapsed(now) >= self.get(self.manual_id).cutoff
                    ):
                        self.clock = Clock(preparation=self.preparation)
                    self.clock.toggle(now)
            else:
                raise ValueError("Unknown control")
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            c = self.clock
            i = self.manual_id if c.manual else self.active if self.usable(self.active) else 0
            if not c.manual and c.match:
                i = self.match_opening(c.match)
            elapsed = c.elapsed(monotonic())
            cutoff = self.target(i).cutoff if i else 0
            # A fractional clock can stop just shy of cutoff. Wait for confirmation
            # before ending the strip, even if interpolation reaches the boundary.
            if not c.manual and 0 <= c.sample < cutoff:
                elapsed = min(elapsed, cutoff - 0.001)
            if c.manual and elapsed >= cutoff:
                c.status = "Complete"
                c.base = elapsed = cutoff
            if not i:
                elapsed = 0
            waiting = self.picker_enabled and c.status in (
                "Waiting for SC2",
                "SC2 disconnected",
                "Menu / loading",
                "Replay",
            )
            status = c.status if i or waiting else "Inactive"
            live = status in ("In game", "Game paused")
            macro = bool(
                i
                and self.usable(i, "Terran")
                and not c.manual
                and live
                and self.settings.macro_enabled
                and c.sample >= cutoff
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
                "id": i if isinstance(i, int) else 0,
                **({"opening": i} if isinstance(i, str) else {}),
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
