<div align="center">

# SC2 Companion

**Understand StarCraft II replays fast. Drill pro tournament build orders live in-game. Spar against experimental replay-driven bots.**

[![Download latest version for Windows x64](docs/images/download.svg)](https://github.com/joseppi/starcraft2-companion/releases/latest/download/SC2Companion-Windows-x64.zip)

[![Latest release](https://img.shields.io/github/v/release/joseppi/starcraft2-companion?label=alpha&color=208a76)](https://github.com/joseppi/starcraft2-companion/releases/latest)
[![Windows checks](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-476892)](LICENSE)

[Features](#features) · [Install](#install--getting-started) · [Shortcuts](#overlay-shortcuts) · [Run from Source](#run-from-source) · [Privacy & Files](#files-folders--network) · [Docs](#documentation)

<br>

![SC2 Companion quick tour: 2D Replay Map, Library timeline, Game Plan, and Play](docs/images/hero.webp)

</div>

> [!WARNING]
> **Early Alpha · Passion Project:** This started as a personal tool and was never meant to be shared. Expect rough onboarding, a dense UI, and plenty of bugs.
> - **Requirements:** Windows x64 · `1920×1080+` · StarCraft II **Legacy of the Void** (**Faster** speed, **Windowed (Fullscreen)** for the overlay).
> - **Unsigned EXE:** Windows SmartScreen will warn on first launch — verify your download with the `.sha256` file on [Releases](https://github.com/joseppi/starcraft2-companion/releases/latest) ([how to verify](docs/releases.md#verify-a-download)).
> - **Scope:** **Terran** is the main focus (all 3 races supported for replays/openings). **Bots are experimental** — not meant to challenge **Diamond+** players (**Zerg** is furthest along; **Terran/Protoss** are early prototypes).

---

## Features

- **2D Replay Analysis** — Drop any `.SC2Replay` or browse tournament packs in **Discover** to inspect unit positions, economy, upgrades, and **Battle Reports**.
- **Build-Order Library & Recall** — Study pro openings, scrub **Units alive** and **Production history**, and test timings from memory with **Recall**.
- **Live Click-Through Overlay** — Hit every building and upgrade as its icon's left edge meets the playhead inside StarCraft II.
- **Map-Specific Game Plan** — Pin a **Default** opening per matchup (`TvP`, `TvZ`, `TvT`, etc.) and override individual ladder maps.
- **Bot Sparring & Simulation (`EXPERIMENTAL`)** — Practice against **Built-in AI** out of the box, or download the optional **Companion Bot** runtime to spar against replay-derived openings and watch bots fight.

### Replay Map & Battle Reports

Drop any `.SC2Replay` or browse tournament packs in **Discover**. Scrub the **Replay Map** to see unit positions, economy, upgrades, and **Battle Reports** for every fight.

![Discover Replay Map demo showing 2D battlefield playback, Battle Reports, and live economy](docs/images/replay-map-demo.webp)

### Library, Timings & In-Game Overlay

Pick a build in **Library**, scrub **Units alive** and **Production history**, or click **Recall** to drill from memory.

![Library demo with build order timeline, surviving units, and production history](docs/images/library-demo.webp)

Start a Faster game and trigger each building or upgrade as its icon's **left edge hits the white line**.

![In-game practice overlay strip with icons reaching the playhead](docs/images/overlay.png)

### Overlay Shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl + Alt + F8` | Start, pause, or resume manual practice |
| `Ctrl + Alt + F9` | Reset manual clock |
| `Ctrl + Alt + F10` | Hide or show overlay |
| `Ctrl + Alt + Shift + C` | Show or hide loading-screen picker |

### Game Plan

Pin a **Default** opening per matchup and override specific ladder maps directly on the board.

![Game Plan Strategy map board with live melee maps and matchup columns](docs/images/game-plan.png)

### Play vs Bots & Watch Bots (`EXPERIMENTAL`)

Close StarCraft II and open **Play** to rehearse against **Built-in AI** out of the box — or switch to **Companion Bot** / **Watch bots** and click **Download Experimental Bot Runtime** inside the app.

![Play screen showing Experimental Companion Bot mode, Watch bots, and disclaimer](docs/images/play-experimental.png)

---

## Install & Getting Started

No installer, no Python, no account required.

1. Download **`SC2Companion-Windows-x64.zip`** from [Releases](https://github.com/joseppi/starcraft2-companion/releases/latest) and choose **Extract All**.
2. Open the extracted **`SC2Companion`** folder and run **`SC2Companion.exe`** (keep the folder together).
3. Companion auto-detects your StarCraft II install (or click **Locate StarCraft II folder…** in **Play** if installed on another drive).
4. Follow the **Getting Started** checklist on the right (11 quick goals — toggle anytime in **Settings**).

## Run from Source

Requires Windows x64 and [uv](https://docs.astral.sh/uv/):

```powershell
uv sync --locked --python 3.12
uv run --locked python launch.pyw
```

Checks & tests (same gates run by [`.github/workflows/windows.yml`](.github/workflows/windows.yml)):

```powershell
uv run --locked pytest
uv run --locked ruff check .
```

## Files, Folders & Network

<details>
<summary><strong>Local storage paths & network transparency</strong></summary>

<br>

| Location | What lives there |
| --- | --- |
| Extracted `SC2Companion/` | `SC2Companion.exe`, Python/Qt runtime, bundled offline icons, licenses |
| `%LOCALAPPDATA%\SC2 Companion\library.sqlite` | Your saved builds, favorites, settings, Game Plan, and archived replays |
| `%LOCALAPPDATA%\SC2 Companion\discover\` | Indexed replays, tournament packs, and saved openings |
| `%LOCALAPPDATA%\SC2 Companion\SC2-icons-98745\` | Official SC2 icons downloaded automatically from Blizzard's CDN |
| `%LOCALAPPDATA%\SC2 Companion\map-previews\` | Cached 2D map terrain renders |
| `%LOCALAPPDATA%\SC2 Companion\bot-worker\` | Optional experimental bot runtime (only if you click Download in **Play**) |
| `%LOCALAPPDATA%\SC2 Companion\backups\` & `windows.ini` | Pre-migration database backups, window layout, and custom SC2 path |

**Network behavior:**
- **Blizzard CDN:** Downloads official SC2 unit/building icons on first launch (falls back to bundled vector icons if offline) and caches missing map terrain on hover.
- **GitHub Releases:** Checks once per day for new releases (toggleable in **Settings → App & updates**) and downloads the optional bot runtime when requested.
- **Zero telemetry:** No accounts, no analytics, and your replays never leave your PC.

</details>

## Documentation

| Guide | Covers |
| --- | --- |
| [Architecture](docs/architecture.md) | App structure, FastAPI/service/storage layers, and desktop integration |
| [API](docs/api.md) | Local backend API surface |
| [Replay processing](docs/replays.md) | `.SC2Replay` parsing, Battle Reports, and timeline extraction |
| [Practice & Overlay](docs/practice.md) | Build-order overlay, Recall drills, and hotkeys |
| [Testing](docs/testing.md) | Automated `pytest` suites and verification workflow |
| [Releases](docs/releases.md) | Packaging, SHA-256 checksum verification, and release workflow |
| [Contributing](CONTRIBUTING.md) | How to report bugs, open PRs, and run checks locally |

## Credits & License

<details>
<summary><strong>Open-source tools & StarCraft II bot credits</strong></summary>

<br>

- **Desktop & Backend:** [PySide6 / Qt](https://doc.qt.io/qtforpython-6/) (LGPLv3), [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/), [Pydantic](https://docs.pydantic.dev/), [SQLAlchemy](https://www.sqlalchemy.org/), [httpx](https://www.python-httpx.org/), [BeautifulSoup4](https://www.crummy.com/software/BeautifulSoup/), [Pillow](https://python-pillow.org/), [psutil](https://github.com/giampaolo/psutil), [websockets](https://github.com/python-websockets/websockets), [PyInstaller](https://pyinstaller.org/), [uv](https://docs.astral.sh/uv/).
- **StarCraft II Replay & Protocol:** [sc2reader](https://github.com/ggtracker/sc2reader), [mpyq](https://github.com/eagleflo/mpyq), [pys2clientprotocol](https://github.com/maxnus/py-s2client-proto), [s2client-proto](https://github.com/Blizzard/s2client-proto).
- **Experimental Bot Runtime:** [QueenBot](https://github.com/AresSC2/QueenBot), [Ares (`ares-sc2`)](https://github.com/AresSC2/ares-sc2), [python-sc2 (`BurnySc2`)](https://github.com/august-k/python-sc2), [WilldZergBot](https://github.com/willeli/WilldZergBot) (inspiration for Zerg), [SC2MapAnalysis](https://github.com/spudde123/SC2MapAnalysis) (GPLv3), and [cython-extensions-sc2](https://pypi.org/project/cython-extensions-sc2/) (GPLv3). Terran and Protoss bot prototypes are early original experiments built on Ares/python-sc2.

</details>

Licensed under [MIT](LICENSE) — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party licenses. Independent fan project — StarCraft II is a trademark of Blizzard Entertainment.
