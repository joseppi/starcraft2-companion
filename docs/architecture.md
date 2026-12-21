# How SC2 Companion runs

One Windows process owns the desktop, a practice clock and a small local HTTP server.
Everything needed to start practicing ships in the extracted folder.
The program never needs a hosted database, a domain or a separate Uvicorn deployment.
The [UML guide](architecture/README.md) traces the process boundaries, stores and runtime paths in more detail.

```mermaid
flowchart LR
    UI[Qt library and overlay] <-->|Direct Python calls| S[Service]
    Client[Optional local client] -->|Loopback HTTP| API[FastAPI on Uvicorn]
    API <--> S
    SC2[SC2 game and UI endpoints] --> Poller
    Poller --> Clock[Practice clock]
    S <--> Clock
    S <--> L[(library.sqlite)]
    D[Discover and Library] -->|Pairs and saved openings| R[(races.sqlite)]
    D -->|Original replay and comparison| L
    D -->|Practice catalog| C[(catalog.sqlite)]
    Packs[Local replays and verified packs] -->|Parse locally| R
    P[Play] -->|Read indexed choices| R
    P -->|Read saved matches and save Watch Bots history| L
    UI -->|Optional update check| GH[GitHub Releases]
```

## From double-click to the first cue

1. [launch.pyw](../launch.pyw) starts [app.py](../companion/app.py). Qt resolves a profile folder and takes a per-profile lock. A second launch brings the existing window forward.
2. The app checks the Personal Library and Legacy Practice Catalog schema versions before opening either for writes. [Service](../companion/service.py) loads Build Cards and preferences. A Plan Reference to a saved Opening can trigger an early [Replay Index refresh](../companion/plan_library.py) if the file exists. A new profile starts with ByuN vs Dark selected, armed and assigned to **Multiplayer → Default** for Terran. The Getting Started panel stores visibility, width and progress separately in `windows.ini`. Existing profiles keep their own library, including an intentionally empty one.
3. [Window](../companion/window.py) owns the library, preview and floating overlay. A Qt timer asks the service for clock state. [Timeline](../companion/timeline.py) paints the visible icons using a precomputed layout and the current time. No HTTP request runs in that paint loop.
4. [Poller](../companion/session.py) runs on a separate thread. It reads SC2's local game and UI clocks. Manual practice uses a monotonic timer. Starting manual practice pauses polling and keeps the automatic selection for later.
5. The optional [local API](api.md) shares the same service instance. The UI calls that instance directly. A reentrant lock protects shared state across Qt, polling and API threads. Quitting from the tray closes the server and releases the profile lock.

## Memory and disk

A Build Card is a validated [Pydantic model](../companion/model.py) serialized as JSON in one SQLite row. The service keeps Build Cards and their embedded replay tracks in a dictionary keyed by integer IDs. A save commits its SQLite transaction before updating the dictionary. Archived originals and Practice history are read separately.

The [paired index](../companion/browsing/store.py) groups a match by the SHA-256 of the original bytes. An opening adds the participant ID. Discovery publishes both players in the same transaction after checking their starts. The browser reads summaries first and resolves full evidence for the selected game on a worker. Late selections cannot replace a newer result. Each page retains at most three decoded games. The [archive](../companion/browsing/archive.py) checks the source again when saving a match. Saved player snapshots remain independent of that match and of the derived index.

The earlier [practice catalog](../companion/replay_store.py) contains one-sided timing data. Existing profiles keep their catalogues. Requesting the Tank Drop shortcut can add missing groups without replacing local events, legacy JSON or saved video links. New paired tickets require replay evidence for both players.

Play [reads saved and indexed choices](../companion/play/roster.py). Watch Bots [writes the replay file](../companion/play/watch.py) before [saving it to Practice history](../companion/play/spectate.py). If the history save fails, the file remains available on disk. This operation leaves the study archive and Replay Index alone. **Watch in SC2** plays an existing recording.

| Location | Role |
| --- | --- |
| Extracted `SC2Companion/` | Executable, Qt and Python runtime, bundled data, licenses |
| `library.sqlite` | Build Cards, selected and armed IDs, preferences, Game Plan assignments, shortcuts, archived replays and separate Practice history |
| `practice/bot-matches/` | Watch Bots recordings and local copies of their maps |
| `discover/races.sqlite` | Indexed games, private source locations, player recordings, independently saved openings, favorites and production history. Include this database in backups. |
| `windows.ini` | Window geometry, sidebar widths, Discover ordering, last edited map, picker and Reference placement, and both test images’ framing |
| `menu-check.json` | Optional, single-match diagnostic of screen transitions and end-of-game fields |
| `overlay-preview.jpg` or `overlay-preview.png` | Optional personal gameplay still for desktop placement tests |
| `loading-preview.jpg` or `loading-preview.png` | Optional personal loading screen for Settings → Customize loading screen |
| `Terran-icons-…/` | Local PNG crops from a Hotkeys screenshot. SQLite stores the selected folder path. |
| `SC2-icons-98745/`, `icons.ini` | Verified game textures, decoded PNGs and the download and upscaling preferences. Keep all downloaded artwork outside Git and release artifacts. |
| `updates.ini` | Automatic-check preference, last attempt and cached release information |
| `discover/files/` | Verified tournament files downloaded on request |
| `discover/catalog.sqlite` | Searchable event summaries and timelines |
| `backups/` | SQLite snapshots created before upgrading existing schemas |
| `map-previews/` | Locally rendered map PNGs and a replay-to-map checksum index |
| `api.token`, `api.port`, `instance.lock` | Windows account-protected local credential, running server port and process lock |

All rows except the first live under `%LOCALAPPDATA%\SC2 Companion`. To test with another profile, set `SC2_COMPANION_HOME` to an absolute, writable folder outside the application. Each profile has an independent lock. Do not share that folder or put it under version control.

## Which files cross the network?

| Action | Data flow |
| --- | --- |
| Manual practice or review | Local models, icons and clock |
| Missing game icons at launch or manual check | [Download only pinned byte ranges](../companion/sc2_icons.py) from Blizzard’s HTTPS CDN. Verify SHA-256 before decoding. Refresh bypasses the cache. No game installation, account or replay is sent. |
| Import Hotkeys icons | [Read the chosen image locally](../companion/hotkey_icons.py). [Settings](../companion/icon_settings.py) keeps the preview folder on Apply and removes it on Cancel. |
| Import a replay | Read the file locally. Saving an opening stores one side. Saving a replay stores the original file locally. |
| Watch in SC2 | [ReplayViewer](../companion/play/replay_viewer.py) passes the recording to a local SC2 client. With approval, that client can request a matching build and game data. Availability depends on the replay version. |
| Hover over a Library or Discover card | Read cached terrain or request a missing map by SHA-256 from Blizzard’s HTTPS depot. Only the map identifier is sent. |
| Get replays | Download selected files from the configured event source and verify their digests before parsing |
| Check for updates | GET public release metadata for this repository on GitHub, with the application version in the user agent |
| Download update | Open a validated GitHub release page in the user's browser |

The app sends no player library, replay bytes, match results or telemetry to a backend.
A remote service still sees an ordinary request from your network.

The [timeline](../companion/timeline.py) prepares 4× copies of downloaded game icons in memory with Pillow's Lanczos filter. It uses the larger copy only when the rendered size in physical pixels exceeds the trimmed source. The cache key includes the source pixels so repairs take effect without restarting. Personal PNGs, Hotkeys imports and bundled artwork retain their original rendering.
[Replay processing](replays.md) describes the event sources, filters and timing limits.

## Match selection

[Presets](../companion/maps.py) keeps separate assignments for each race. A reference is a practice build ID or a saved replay participant ID. [PlanLibrary](../companion/plan_library.py) prepares the saved participant’s coaching timeline before loading. Multiplayer resolves the selected race and SC2’s player list to a matchup, then appends unique Default choices. Strategy pairs a single map assignment with the corresponding matchup backup. Both views derive inherited entries when displayed.

[The melee pool](../companion/ladder.py) pairs each map digest with its route measurements. When the pool changes, update the editions and measurements together using [MapReader](../companion/play/map_routes.py). Each map contributes one median per route, independent of which previews are cached. The [Strategy board](../companion/strategy_ui.py) loads terrain separately.

Library v19 adds the opt-in `detect_loading_map` setting. The retired preset flag never enables it. With an assigned map, the [title reader](../companion/map_title.py) requires a recent, explicit `ScreenLoading` report, a zero game clock and a foreground SC2 client. The picker shortcut and inferred loading at 0:00 cannot authorize a capture. The crop follows the [Versus map label](https://github.com/SC2Mapster/SC2GameData/blob/6dd323aae4209a01f110719a00b4e8f7a88389bc/mods/core.sc2mod/base.sc2data/UI/Layout/Glue/MultiplayerLoadingPanel.SC2Layout#L1016-L1029) below the preview. Only this region goes through a pipe to local Windows OCR on a worker. Missing OCR support leaves Multiplayer in control.

The GUI checks the match, current loading report, foreground window and player choices again before accepting a complete ladder title. Only the canonical map name survives in the match. The choice waits for a valid 1v1 matchup. An explicit Strategy assignment adds that slot and its backup ahead of Multiplayer. A loading click or queued choice takes precedence. Nothing about the detected map is written to the profile.

**Use for next game** queues the chosen reference and any alternative in memory. [The picker](../companion/match_ui.py) and [Service](../companion/service.py) share the same ordering. The [clock](../companion/session.py) consumes the queue when a 1v1 starts, even if the loading screen was missed. Neither the queue nor a loading choice rewrites saved priorities. The strip and macro reminder are click-through. Independent Settings switches control the loading picker, timing strip and post-opening reminders. A separate [one-match diagnostic](../companion/menu_check.py) saves only a limited set of screen IDs, clock readings and result metadata.

The [loading preview](../companion/loading_preview.py) hosts the same picker as a child of a full-screen dialog, with a temporary match. Both pickers read `maps/pickerAnchor` and `maps/pickerScale` from `windows.ini`. Each anchor coordinate is a fraction of the available travel on that axis. A smaller game client can limit the displayed scale without overwriting the preference. The dialog discards the background when hidden.

[Transform controls](../companion/transforms.py) exist only during placement tests. The timing strip and macro panel store independent displays, scales, opacity and 1920 × 1080 insets in the library. The macro preview loops while its desktop editor is open. Each inset scales along its own axis. The separate `overlay/gameImage` and `maps/loadingImage` entries store offsets and scale relative to the preview area. These optional keys leave existing profiles and their picker anchors usable without a database migration.

## Schema upgrades

Application versions and database versions are independent. Each SQLite file records an integer in `PRAGMA user_version`. Append a callable to its migration tuple for each new schema version. [The migration runner](../companion/migrations.py) takes a write reservation, backs up an existing populated database with SQLite's backup API, verifies the copy and executes all pending steps for that file in one transaction. Each step must leave commit and rollback to the runner.

A failed step rolls back changes to that file. A newer `library.sqlite` or `discover/catalog.sqlite` blocks profile startup before either is upgraded. [Service](../companion/service.py) migrates the library. [ReplayStore](../companion/replay_store.py) migrates the legacy catalog when it opens, including during setup of a new profile. Its second migration recalculates search and card information while preserving replay timelines and IDs. Legacy event JSON files remain available after import.

[BrowseStore](../companion/browsing/store.py) checks and migrates `discover/races.sqlite` independently whenever the store opens. This can happen during startup for a saved Opening or later when browsing. A failure there cannot roll back a completed migration of another file.

Library v3 and catalog v6 reserve producer rows in existing replay tracks. New imports retain creator tags while decoding each game and store chronological completions, deaths, upgrades, flights and add-on changes against the physical producer. The preview first uses matching embedded data or the reviewed recordings. An older tournament entry can recover its rows in memory on a worker thread from a hash-verified local game. A stale response is ignored when the selection changes. Opening the production timeline never triggers a network request.

**Settings → App & updates** offers any missing [starter openings](../companion/starters.json) on both new and existing profiles. Applying the change inserts those openings and the new preferences together. The existing selection and armed opening are preserved. An empty library selects the first new opening and leaves automatic practice off.

For recovery, first quit the application and copy the entire profile, including any SQLite sidecar files. Restore a verified backup into a **separate** test profile under its original filename. Use a matching app version and check the library before adopting that profile.


## Macro cycle roadmap

- V2 adds an optional shortcut to acknowledge the current cycle and restart its timer.
- V3 needs a separate design for post-match replay analysis of worker production gaps, MULE usage, production efficiency, supply blocks and improvement across matches.
