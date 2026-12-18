# SC2 Companion

A local Windows StarCraft II practice companion that reads live game clocks and saved replays to guide build-order execution, matchup planning, and local bot practice.

## Language

### Core Artifacts

**Build Card**:
A saved player Opening in your Library (with replay-backed timings, Opener, and army benchmarks) used for practice in the Overlay, Game Plan, and Play.
_Avoid_: practice build, bare build, bare plan

**Opening**:
One player's early-game recording extracted from a StarCraft II replay.
_Avoid_: build, recording, clip

**Replay Card**:
A one-sided or two-sided replay search result displayed in Discover or Library, summarizing player benchmarks and evidence.
_Avoid_: match card, browsing ticket, bare card

**Opponent Ticket**:
A launchable, bot-executable opening specification used in Play, carrying a verification status (`Verified`, `Experimental`, `Unsupported`, or `Custom`).
_Avoid_: bare ticket, bot script, card

**Plan Reference**:
A pointer stored in a Game Plan slot that targets either a Build Card or a saved Opening.
_Avoid_: preset link, bare reference, target

**Cue**:
A single timed build-order instruction (structure, add-on, research, or swap) displayed on the timing strip.
_Avoid_: step (when referring to the overlay icon), alert

**Battle Report**:
A grouped engagement summary showing units and resources lost for a fight on the Replay Map.
_Avoid_: fight card, skirmish log

### Surfaces

**Library**:
The player's personal workspace for managing saved Build Cards, saved Openings, and archived replays.
_Avoid_: collection, home

**Discover**:
The replay browser for searching, filtering, and inspecting Replay Cards from local replays and verified tournament packs.
_Avoid_: browser, catalog

**Game Plan**:
The Strategy matchup and map assignment surface with a pinned **Default** row (per-matchup defaults) and per-map overrides.
_Avoid_: presets, maps tab, schedule

**Play**:
The local match launcher for practicing against Built-in AI or Companion Bot (**From Replay** and **Custom Match**) and observing bot-vs-bot games (**Watch Bots**).
_Avoid_: arena, simulator, trainer (trainer is specifically the ByuN 2-1-1 coaching mode inside Play)

**Overlay**:
The click-through in-game HUD comprising the timing strip, post-opening macro reminder, and loading-screen picker.
_Avoid_: HUD (when ambiguous with Play's in-app readout)

**Replay Map**:
The 2D spatial replay viewer pairing live player economy, upgrades, armies, and Battle Reports with seekable battlefield playback.
_Avoid_: map tab, battlefield viewer

### Data Stores

**Personal Library**:
The player's primary store of saved Build Cards, preferences, Game Plan assignments, and archived replays.
_Avoid_: main database, user DB

**Replay Index**:
The paired replay store holding indexed matches, both players' openings, and independently saved Openings.
_Avoid_: discover DB, races DB

**Legacy Practice Catalog**:
The earlier one-sided timing catalog retained for backward compatibility with older profiles and starter shortcuts.
_Avoid_: catalog DB, old index

### Practice & Coaching

**Practice Clock**:
The active game-time source driving the Overlay, fed either by StarCraft II's local clock or a manual monotonic timer.
_Avoid_: timer, poller

**Companion Bot**:
A local StarCraft II bot opponent that executes an Opponent Ticket's opening and subsequent replay-derived macro/army plan.
_Avoid_: AI (reserve Built-in AI for Blizzard's native AI), QueenBot (QueenBot is specifically Dark's legacy preset)
