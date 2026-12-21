# SC2 Companion architecture

Start with the first two views to locate a change. Follow the remaining rows for the data or player action you need. These diagrams describe selected paths in the current code. State names group related conditions, and sequences omit some error branches. For the full set of entry points and tests, see the [codebase map](../codebase-map.md).

## Reading order and ownership

| Question | View | Where to start |
| --- | --- | --- |
| Which process owns the game connection? | [01 Processes and local interfaces](01-context.puml) | [App](../../companion/app.py) starts Qt, the optional API and polling. [Play ownership](../../companion/play/ownership.py) coordinates private clients across profiles. |
| Which code crosses package boundaries? | [02 Dependencies](02-packages.puml) | [Service](../../companion/service.py) shares the clock and library. [PlanLibrary](../../companion/plan_library.py) reuses Play timing code for saved Openings. |
| What does a Game Plan slot identify? | [03 Practice objects](03-domain.puml) | [Presets](../../companion/maps.py) stores a Plan Reference. [Recording](../../companion/browsing/openings.py) contains one participant and the recorded steps. |
| What survives a rescan or deletion? | [04 SQLite ownership](04-stores.puml) | [BrowseStore](../../companion/browsing/store.py) owns derived pairs and independent saved Openings. [ReplayArchive](../../companion/browsing/archive.py) stores originals in the Personal Library. |
| When can a schema upgrade run? | [05 Desktop lifetime](05-lifetime.puml) | [Profile startup](../../companion/app.py) checks the library and legacy catalog first. A saved Opening may trigger a separate check of an existing Replay Index. |
| How does a replay become a saved Opening? | [06 Indexing and saves](06-index.puml) | [Scan](../../companion/browsing/index.py) publishes batches. [Collection](../../companion/browsing/collection.py) checks the selection before displaying worker results. |
| Why was an Opening selected? | [07 Game Plan and Overlay](07-plan.puml) | [Service](../../companion/service.py) resolves queued choices, map overrides and the matchup Default. [Window](../../companion/window.py) updates the Overlay. |
| Why did the timing strip stop? | [08 Practice Clock](08-clock.puml) | [Clock](../../companion/session.py) handles game samples, pauses, disconnections and manual timing. |
| What restarts when the player retries? | [09 Human practice](09-play.puml) | [Worker](../../companion/play/runner.py) reuses a Built-in AI client and recreates paired sessions. |
| Can this recording run as an opponent? | [10 Opponent Ticket](10-ticket.puml) | [Preparation](../../companion/opponents/sources.py) checks source material. [Catalog](../../companion/opponents/tickets.py) checks the saved plan and verification evidence. |
| How does a bot issue commands? | [11 Worker and relay](11-worker.puml) | [Replay match](../../companion/play/replay_match.py) starts the child process. The [relay](../../companion/play/queenbot.py) checks requests before forwarding them to SC2. |
| Which action writes a new recording? | [12 Watch Bots and Watch in SC2](12-watch.puml) | [WatchWorker](../../companion/play/spectate.py) can save a new game to Practice history. [ReplayViewer](../../companion/play/replay_viewer.py) plays an existing recording. |
| When does a Zerg squad press or regroup? | [13 Zerg ground attacks](13-zerg-attack.puml) | [Movement](../../tools/replay_bots/tactics.py) selects the squad. [LingBaneAllIn](../../tools/replay_bots/ling_bane.py) leads a ramp attack. Private trials can select [RampEscort](../../tools/replay_bots/ramp_escort.py) to follow Banelings through a confirmed gap or [NaturalBust](../../tools/replay_bots/natural_bust.py) to attack the natural and regroup blocked reinforcements. |
| Did the reviewed army actually arrive? | [14 Private attack trials](14-group-trial.puml) | [Trial selection](../../tools/replay_bots/trial.py) binds an explicit strategy to one or both worker slots. [FieldWave](../../tools/replay_bots/field_wave.py) separates dispatch, local contact and outcomes. See the [comparison procedure](../replay-opponents.md#compare-a-reviewed-attack). |

For a mislabeled bot trial, check the [review reader](../../companion/browsing/practice_review.py) and the [checkpoint controls](../../companion/browsing/review_bar.py). Labels come from optional local notes. The original replay owns the result and both views use the same clock.

For a missing or misplaced unit in Practice history, start with the [match snapshot](../../companion/browsing/match_data.py). Watch Bots can save each side’s own army samples alongside the original replay. The [position recorder](../../companion/replay_positions.py) joins them to the replay by digest, owner, unit tag and lifetime. The [map](../../companion/browsing/battlefield.py) interpolates movement for display. Battle counts still come from tracker events. [Building landings](../../companion/browsing/replay_landings.py) use separate evidence from the replay.

## Decisions that constrain changes

- [One in-process Service](../adr/0001-single-process-qt-and-local-service.md) lets Qt read snapshots directly. Keep slow work off the UI thread and recheck the selected participant when results arrive.
- [Separate SQLite stores](../adr/0002-split-sqlite-stores-and-manual-migrations.md) have independent transactions and backups. Removing an indexed pair preserves its saved Openings. Back up the Replay Index as well as the Personal Library. See [schema upgrades](../architecture.md#schema-upgrades).
- [Profile isolation](../adr/0003-allowlist-gitignore-and-local-profile-isolation.md) keeps personal data outside Git. The profile lock protects a single instance. A separate Windows session mutex coordinates private play even across profiles.
- [Separate bot distribution](../adr/0004-bot-worker-packaging-and-license-boundary.md) keeps the optional worker in its own process. The Qt worker thread supervises a session. The bot child exchanges framed messages with the relay.

## Glossary

Use [CONTEXT.md](../../CONTEXT.md) for the canonical vocabulary.

- A **Build Card** is a saved practice target with timed **Cues**. An **Opening** records one replay participant. A **Plan Reference** identifies a Build Card by integer ID or a saved Opening by replay SHA-256 and participant ID.
- A **Replay Card** summarizes one or two participants for browsing. An **Opponent Ticket** describes a bot-executable Opening and its verification status. The two Python classes named `Ticket` live in [browsing](../../companion/browsing/tickets.py) and [opponents](../../companion/opponents/tickets.py).
- The **Personal Library** holds Build Cards, preferences, assignments and separate archives for study and Practice history. The **Replay Index** holds paired results and saved Openings. The **Legacy Practice Catalog** keeps older one-sided timing data.
- The **Practice Clock** drives the **Overlay**. Play has a separate session clock. The **Replay Map** is the in-app viewer. **Watch in SC2** starts an observer client and may need a matching game version.

## Check and render locally

Run from the repository root. The first command checks reading order and resolves each source symbol through the [codebase index](../../tools/codebase_index.py). It needs no Java installation.

```powershell
uv run --locked python -m docs.architecture.render
```

For the offline HTML guide, use Java and a local copy of [PlantUML 1.2025.4](https://repo.maven.apache.org/maven2/net/sourceforge/plantuml/plantuml/1.2025.4/plantuml-1.2025.4.jar). Set `$jar` to its path. The [renderer](render.py) checks the JAR digest and uses the bundled Smetana layout engine. It writes one SVG per view and an index outside the checkout. Keep these files together.

```powershell
$out = Join-Path $env:TEMP 'SC2 Companion architecture'
uv run --locked python -m docs.architecture.render --jar $jar --out $out
```

Open `index.html` in the output folder. Select a diagram for a full-size view or expand its source locations. No renderer service or app launch is needed.

When editing a view, keep the title, reading note and space-separated `path.py:Class.method` or `path.py:function` references in the first three comments after `@startuml`. Use the shared [style](style.iuml). Add each new view once to the table above in filename order. The symbol check catches moved or renamed definitions. Review the behavior against the code, then render and inspect the labels and arrows.
