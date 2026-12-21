# Codebase Map & Agent Checkpoints

Use this guide to find files and tests. The [UML guide](architecture/README.md) traces ownership, stored data and runtime calls across packages.

## Fast-Start Agent Workflow

1. Read [CONTEXT.md](../CONTEXT.md) first for canonical domain vocabulary (`Build Card`, `Opening`, `Replay Card`, `Opponent Ticket`, `Plan Reference`, `Cue`).
2. Read this map for subsystem boundaries, hotspots, and test targets.
3. Run the zero-dependency AST index CLI instead of scanning large files or grepping blindly:
   - `uv run --locked python tools/codebase_index.py find <query>` — exact `file:line` checkpoints
   - `uv run --locked python tools/codebase_index.py outline <file>` — class/method/function line ranges
   - `uv run --locked python tools/codebase_index.py deps <module>` — internal imports, reverse importers, and covering tests
   - `uv run --locked python tools/codebase_index.py check` — verify [docs/codebase-index.md](codebase-index.md) is current

## Subsystem Ownership

| Package | Owns | Key Entry Points | Data Store | Primary Tests |
| --- | --- | --- | --- | --- |
| `companion/` | App lifecycle, service lock, SQLite migrations, Library/Game Plan/Overlay UI, SC2 poller, loopback API | `app.py`, `service.py`, `model.py`, `migrations.py`, `window.py`, `timeline.py`, `session.py`, `maps.py`, `maps_ui.py` | Personal Library (`library.sqlite`), `windows.ini` | `test_service.py`, `test_migrations.py`, `test_ui.py`, `test_game_plan.py`, `test_maps.py` |
| `companion/browsing/` | Replay Index storage, Discover/Library Replay Cards, replay decoding, battle reports, opening comparisons | `store.py`, `tickets.py`, `openings.py`, `collection.py`, `discover.py`, `library.py`, `archive.py`, `preview.py` | Replay Index (`discover/races.sqlite`), Legacy Catalog (`discover/catalog.sqlite`) | `test_browsing.py`, `test_browsing_ui.py`, `test_ticket_browser.py`, `test_discovery.py`, `test_replay_archive.py` |
| `companion/browsing/engagements/` | Detecting and presenting mid-game engagement waves and opener comparisons | `detect.py`, `tracker.py`, `waves.py`, `openers.py`, `evidence.py`, `presentation.py` | Derived into Replay Index | `test_engagement_tickets.py`, `test_engagements.py`, `test_zerg_waves.py` |
| `companion/planning/` | Plan specs, producer records, unit counts, coaching profiles, review engine | `spec.py`, `engine.py`, `reference.py`, `catalog.py`, `profiles.py`, `recordings.py`, `review.py` | Embedded tracks in Personal Library / Replay Index | `test_planning.py`, `test_planner_ui.py`, `test_card_readiness.py`, `test_plan_decisions.py` |
| `companion/play/` | Local SC2 match launcher, Built-in AI & Companion Bot sessions, Watch Bots, ByuN trainer | `screen.py`, `client.py`, `session.py`, `setup.py`, `choices.py`, `roster.py`, `spectate.py`, `watch.py`, `replay_viewer.py`, `hud.py` | Selection reads the Personal Library and Replay Index. Watch Bots can write a recording to `practice_history` in the Personal Library. | `test_play.py`, `test_play_session.py`, `test_opponent_play.py`, `test_replay_viewer.py` |
| `companion/opponents/` | Opponent Ticket compilation, verification status, adaptive/map placement rules, bot controller | `tickets.py`, `compiler.py`, `controller.py`, `rules.py`, `tracker.py`, `zerg.py`, `sites.py` | Local ticket/trial cache under profile | `test_replay_opponents.py`, `test_adaptive.py`, `test_production_lanes.py` |
| `tools/` & `tools/replay_bots/` | Packaging, visual/replay benchmarks, bot runtime, AST index CLI | `bundle.py`, `codebase_index.py`, `queenbot_*.py`, `replay_bots/player.py` | N/A (dev & bot tooling) | `test_codebase_index.py`, `test_release_workflow.py`, `test_repository_privacy.py` |

## Task → Checkpoint Lookup

| Task | Start Here | Verify With (`uv run --locked pytest ...`) |
| --- | --- | --- |
| Change overlay timing strip, icons, or cues | `companion/timeline.py`, `companion/cue_highlights.py`, `companion/artwork.py`, `companion/sc2_icons.py` | `tests/test_ui.py tests/test_icons.py tests/test_macro.py` |
| Add/modify Personal Library models or SQLite schema | `companion/model.py`, `companion/migrations.py`, `companion/service.py` | `tests/test_service.py tests/test_migrations.py` |
| Modify Game Plan (Multiplayer/Strategy) or loading OCR | `companion/maps.py`, `companion/maps_ui.py`, `companion/strategy_ui.py`, `companion/match_ui.py`, `companion/map_title.py` | `tests/test_game_plan.py tests/test_maps.py tests/test_map_title.py` |
| Modify Discover/Library search, Replay Cards, or archives | `companion/browsing/store.py`, `companion/browsing/tickets.py`, `companion/browsing/collection.py`, `companion/browsing/archive.py` | `tests/test_browsing.py tests/test_ticket_browser.py tests/test_replay_archive.py` |
| Modify Play setup, SC2 launch, Watch Bots, or Play HUD | `companion/play/screen.py`, `companion/play/session.py`, `companion/play/client.py`, `companion/play/watch.py` | `tests/test_play.py tests/test_play_session.py tests/test_watch_engine.py` |
| Modify Opponent Ticket compilation or Companion Bot rules | `companion/opponents/tickets.py`, `companion/opponents/compiler.py`, `companion/opponents/rules.py`, `tools/replay_bots/player.py` | `tests/test_replay_opponents.py tests/test_opponent_play.py` |
| Change `.gitignore`, tracked files, or release packaging | `.gitignore`, `tools/bundle.py`, `tests/test_repository_privacy.py` | `tests/test_repository_privacy.py tests/test_release_workflow.py` |

## Hotspots & Colliding Filenames

Always run `outline` before reading large UI files:
- `companion/play/screen.py` (+1,700 LOC) — `Practice` screen for Play.
- `companion/window.py` (+1,200 LOC) — main desktop `Window`, tray, tab switching, clock tick loop.
- `companion/dialogs.py` (+1,000 LOC) — `CueEditor`, `Review`, and `Preferences` dialogs.

Do not confuse identically named modules across packages:
- `companion/session.py` (live SC2 `Poller` + `Clock`) vs `companion/play/session.py` (Play match launcher session).
- `companion/browsing/tickets.py` (**Replay Card** in Discover/Library) vs `companion/opponents/tickets.py` (**Opponent Ticket** for Companion Bot).
- `companion/planning/profiles.py` (coaching producer profiles) vs `companion/play/profiles.py` (SC2 client hotkey/account profiles).
- `companion/browsing/benchmarks.py` (card summary timings) vs `companion/planning/benchmarks.py` (plan coaching benchmarks).
- `companion/browsing/extract.py` (replay extraction for browsing) vs `companion/planning/extract.py` (cue/plan extraction).

## Architectural Invariants & ADRs

- **Single-process desktop + locked `Service`**: [ADR 0001](adr/0001-single-process-qt-and-local-service.md), [architecture.md](architecture.md).
- **Split SQLite stores + backup-before-migrate**: [ADR 0002](adr/0002-split-sqlite-stores-and-manual-migrations.md).
- **Default-deny `.gitignore` + `SC2_COMPANION_HOME` isolation**: [ADR 0003](adr/0003-allowlist-gitignore-and-local-profile-isolation.md).
- **2-ZIP bot worker packaging + MIT/GPLv3 process boundary**: [ADR 0004](adr/0004-bot-worker-packaging-and-license-boundary.md).
