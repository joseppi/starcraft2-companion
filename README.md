# SC2 Companion (Alpha)

**Understand StarCraft II replays fast. Drill pro tournament build orders live in-game. Spar against experimental replay-driven bots.**

[![Download latest version for Windows x64](docs/images/download.svg)](https://github.com/joseppi/starcraft2-companion/releases/latest/download/SC2Companion-Windows-x64.zip)

[![Latest release](https://img.shields.io/github/v/release/joseppi/starcraft2-companion?label=alpha&color=208a76)](https://github.com/joseppi/starcraft2-companion/releases/latest)
[![Windows checks](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-476892)](LICENSE)

![SC2 Companion overview: 2D Replay Map, Library, Game Plan, and Play](docs/images/hero.webp)

## What this app does

- **Understand replays fast** — Scrub a 2D **Replay Map**, inspect **Battle Reports**, and read full-game production and unit timelines in seconds.
- **Learn pro tournament build orders** — Follow a live click-through **Overlay** in-game, drill timings from memory with **Recall**, and assign openings per map in **Game Plan**.
- **Experimental bot sparring & match simulation** — Practice against **Built-in AI**, or download the optional **Companion Bot** runtime to play against replay-derived openings and watch bots fight.

## Read this first (Alpha expectations)

> [!WARNING]
> **Early Alpha · Passion Project:** This started as a personal tool and was never meant to be shared. Expect rough onboarding, a dense UI, and plenty of bugs.

- **Windows x64 only** · **1080p resolution or higher required** (`1920×1080+`).
- **StarCraft II settings:** Legacy of the Void (**Faster** speed) and **Options → Graphics → Windowed (Fullscreen)** so the overlay stays visible.
- **Unsigned Windows EXE:** Windows SmartScreen will warn you on first launch — verify your download with the `.sha256` file on the [Releases page](https://github.com/joseppi/starcraft2-companion/releases/latest) ([how to verify](docs/releases.md#verify-a-download)).
- **Race priority:** **Terran** is the main focus right now, though all 3 races are supported for replays and openings.
- **Bots are experimental:** Companion Bot & Watch Bots are fun side projects — **not** meant to be competitive or challenge anyone **Diamond or above**. **Zerg** has the most work; **Terran and Protoss bots are very underdeveloped**.

---

## Understand replays fast

Drop any `.SC2Replay` or browse tournament packs in **Discover**. Scrub the **Replay Map** to see unit positions, economy, upgrades, and **Battle Reports** for every fight.

https://github.com/user-attachments/assets/360c49b5-de31-4f59-9465-74fb64752cb4

![Discover Replay Map showing 2D battlefield playback, Battle Reports, and live economy](docs/images/replay-map.png)

## Learn pro build orders & hit your timings

Pick a build in **Library**, scrub **Units alive** and **Production history**, or click **Recall** to test yourself from memory.

https://github.com/user-attachments/assets/a7e2a3d6-0fce-47f4-8bbd-4fa947620bd9

![Library with build order timeline, surviving units, and production history](docs/images/library.png)

Start a Faster game and trigger each building or upgrade as its icon's **left edge hits the white line**.

![In-game practice overlay strip with icons reaching the playhead](docs/images/overlay.png)

| Shortcut | Action |
| --- | --- |
| `Ctrl + Alt + F8` | Start, pause, or resume manual practice |
| `Ctrl + Alt + F9` | Reset manual clock |
| `Ctrl + Alt + F10` | Hide or show overlay |
| `Ctrl + Alt + Shift + C` | Show or hide loading-screen picker |

## Plan every map & matchup

**Game Plan** lets you pin a **Default** opening per matchup (`TvP`, `TvZ`, `TvT`, etc.) and override specific ladder maps.

![Game Plan Strategy map board with live melee maps and matchup columns](docs/images/game-plan.png)

## Experimental: Play vs bots & Watch bots

Close StarCraft II and open **Play** to rehearse against **Built-in AI** out of the box — or switch to **Companion Bot** / **Watch bots** (`EXPERIMENTAL`) and click **Download Experimental Bot Runtime** inside the app.

![Play screen showing Experimental Companion Bot mode, Watch bots, and disclaimer](docs/images/play-experimental.png)

---

## Install & Getting Started

No installer, no Python, no account required.

1. Download **`SC2Companion-Windows-x64.zip`** from [Releases](https://github.com/joseppi/starcraft2-companion/releases/latest) and choose **Extract All**.
2. Open the extracted **`SC2Companion`** folder and run **`SC2Companion.exe`** (keep the folder together).
3. Companion auto-detects your StarCraft II install (or click **Locate StarCraft II folder…** in **Play** if you installed it on another drive).
4. Follow the **Getting Started** checklist on the right (11 quick goals to set up your first build, overlay, and match — toggle anytime in **Settings**).

## Files, folders & network

| Location | What lives there |
| --- | --- |
| Extracted `SC2Companion/` | `SC2Companion.exe`, Python/Qt runtime, bundled offline icons, licenses |
| `%LOCALAPPDATA%\SC2 Companion\library.sqlite` | Your saved builds, favorites, settings, Game Plan, and archived replays |
| `%LOCALAPPDATA%\SC2 Companion\discover\` | Indexed replays, tournament packs, and saved openings |
| `%LOCALAPPDATA%\SC2 Companion\SC2-icons-98745\` | Official SC2 icons downloaded automatically from Blizzard's CDN |
| `%LOCALAPPDATA%\SC2 Companion\map-previews\` | Cached 2D map terrain renders |
| `%LOCALAPPDATA%\SC2 Companion\bot-worker\` | Optional experimental bot runtime (only if you click Download in **Play**) |
| `%LOCALAPPDATA%\SC2 Companion\backups\` & `windows.ini` | Pre-migration database backups, window layout, and custom SC2 path |

**Network transparency:**
- **Blizzard CDN:** Downloads official SC2 unit/building icons on first launch (falls back to bundled vector icons if offline) and caches missing map terrain on hover.
- **GitHub Releases:** Checks once per day for new releases (toggleable in **Settings → App & updates**) and downloads the optional bot runtime when requested.
- **Zero telemetry:** No accounts, no analytics, and your replays never leave your PC.

## Run from source

On Windows x64 with [uv](https://docs.astral.sh/uv/):

```powershell
uv sync --locked --python 3.12
uv run --locked python launch.pyw
```

## Credits & open source

Built with great open-source tools and StarCraft II bot projects:

- **Desktop & Backend:** [PySide6 / Qt](https://doc.qt.io/qtforpython-6/) (LGPLv3), [FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/), [Pydantic](https://docs.pydantic.dev/), [SQLAlchemy](https://www.sqlalchemy.org/), [httpx](https://www.python-httpx.org/), [BeautifulSoup4](https://www.crummy.com/software/BeautifulSoup/), [Pillow](https://python-pillow.org/), [psutil](https://github.com/giampaolo/psutil), [websockets](https://github.com/python-websockets/websockets), [PyInstaller](https://pyinstaller.org/), [uv](https://docs.astral.sh/uv/).
- **StarCraft II Replay & Protocol:** [sc2reader](https://github.com/ggtracker/sc2reader), [mpyq](https://github.com/eagleflo/mpyq), [pys2clientprotocol](https://github.com/maxnus/py-s2client-proto), [s2client-proto](https://github.com/Blizzard/s2client-proto).
- **Experimental Bot Runtime:** [QueenBot](https://github.com/AresSC2/QueenBot), [Ares (`ares-sc2`)](https://github.com/AresSC2/ares-sc2), [python-sc2 (`BurnySc2`)](https://github.com/august-k/python-sc2), [WilldZergBot](https://github.com/willeli/WilldZergBot) (inspiration for Zerg), [SC2MapAnalysis](https://github.com/spudde123/SC2MapAnalysis) (GPLv3), and [cython-extensions-sc2](https://pypi.org/project/cython-extensions-sc2/) (GPLv3). Terran and Protoss bot prototypes are early original experiments built on Ares/python-sc2.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [LICENSE](LICENSE) for full license details. Independent fan project — StarCraft II is a trademark of Blizzard Entertainment.

---

[Architecture](docs/architecture.md) · [Replay processing](docs/replays.md) · [Practice & Overlay](docs/practice.md) · [Releases](docs/releases.md) · [Testing](docs/testing.md) · [Contributing](CONTRIBUTING.md)
