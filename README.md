# SC2 Companion

Practice Terran openings in StarCraft II with a moving build-order overlay. Follow the game clock, rehearse offline or scrub through a professional replay to see what was ready at each moment.

[![Download latest version for Windows x64](docs/images/download.svg)](https://github.com/joseppi/starcraft2-companion/releases/latest/download/SC2Companion-Windows-x64.zip)

[![Latest release](https://img.shields.io/github/v/release/joseppi/starcraft2-companion?label=latest&color=208a76)](https://github.com/joseppi/starcraft2-companion/releases/latest)
[![Windows checks](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/joseppi/starcraft2-companion/actions/workflows/windows.yml)
[![MIT license](https://img.shields.io/badge/license-MIT-476892)](LICENSE)

![Library with Terran opening cards and unit icons beside the practice timeline](docs/images/library.png)

## Start practicing

1. Download **SC2Companion-Windows-x64.zip** from [Releases](https://github.com/joseppi/starcraft2-companion/releases/latest) and choose **Extract All**.
2. Open the extracted **SC2Companion** folder and run **SC2Companion.exe**. Keep the whole folder together. The original 512×512 icons are included for offline use. You don't need Python or a GitHub account.
3. In **Library → Practice builds**, pick a build. Scrub the timeline to see **Units alive** and **Production history**. Choose **Recall** to learn the order from memory.
4. Click **Use this Build Order**. Companion opens **Game Plan** and places the opening first in **Multiplayer → Default**. Matchup lists still take priority. You can override the choice for one game during loading.
5. In **Settings → Customization**, position the in-game overlay and loading picker. Enable **Macro cycles** for optional reminders after the opening.

Start a Faster game. Begin each action when its icon’s **left edge reaches the white line**. Selecting another opening in Library only changes the preview.

The private development build also includes **[Play](docs/practice.md#play-against-the-ai)**. Close SC2 and choose an opening from any race. **Custom Match** pairs independent openings or lets you practice against the built-in AI. **From Replay** lets you play either side on the original map. The optional [Companion Bot runtime](docs/replay-opponents.md) supports all three races and Dark’s [original QueenBot preset](docs/queenbot.md). Play uses the installed Windows client (build 98745).

Replay tickets remain playable as **Experimental** after a controller update. **Verified** requires a matching local match. You can [recheck saved games offline](docs/replay-opponents.md#review-saved-matches-offline) without launching SC2.

![Practice overlay with the Barracks icon reaching the white playhead at 1:50](docs/images/overlay.png)

| Shortcut | Action |
| --- | --- |
| Ctrl + Alt + F8 | Start, pause or resume manual practice |
| Ctrl + Alt + F9 | Reset the manual clock |
| Ctrl + Alt + F10 | Hide or show the overlay |
| Ctrl + Alt + Shift + C | Show or hide the loading picker |

If the strip disappears over SC2, try **Options → Graphics → Windowed (Fullscreen)**. Adjust position, scale and shortcuts in **Settings**. [Practice controls and custom icons](docs/practice.md)

When no icon pack is loaded, Companion downloads 35 Terran icons from Blizzard and caches them on this PC. In [**Settings → Icons**](docs/practice.md#offline-icons-and-personal-pngs), you can repair the cache, turn off automatic downloads, preview local 4× upscaling or use your own artwork.

## Getting Started

Open **Getting Started** beside **Settings**, or choose **Settings → Getting Started → Show the Getting Started checklist → Apply**. New profiles show the checklist automatically. Hiding it keeps your progress. Use **Reset progress** and **Apply** to clear the eleven goals without changing your builds.

## Find an opening

- **Library** starts with ByuN’s 2-1-1 as the default for all maps. Browse by army, matchup or strategy. Save a copy to try a different timing.
- **Discover → Replays** compares both players on a full-game timeline. Drop a local `.SC2Replay` or use **Import replay**. Companion checks that both players started with 12 workers in a Faster 1v1. **Save replay** stores a private copy of the exact file.
- **Discover → Openings** filters by opening race and opponent race. Choose either player, scrub the opening and inspect **Production** or **Build order**. **Save opening** keeps just that side. The two tabs in **Library** keep these saves separate from practice builds.
- **[Game Plan](docs/practice.md#game-plan-and-match-selection)** keeps separate plans for each race. **Multiplayer** shows your matchup openings followed by Default. **Strategy** lets you compare the live melee maps, assign an opening per map and matchup, and queue a choice for one game. Optional [loading-screen recognition](docs/practice.md#automatic-map-selection) puts that map’s opening first. It’s off by default.
- **Library** and **Discover** share a [timeline and production view](docs/replays.md#reading-the-timeline). In ByuN vs Dark, all 16 Marines and both Medivacs were ready at **4:33.53**. The move-out order followed at **4:35.94**.
- **[Recall](docs/practice.md#recall-the-opening)** hides the timeline so you can practice the opening from memory. Pick the actions in order, skipping add-ons and Orbital Command upgrades, then jump back to any missed step. Find the reviewed Tank Drop through **Getting Started** or **Discover → Practice catalog**.

![ByuN vs Dark in Library with surviving units and production history at the drop benchmark](docs/images/visualizer.png)

Designed for **Windows x64** and **Legacy of the Void on Faster**. The overlay displays scheduled construction and research starts. **Play** compares observed starts with your selected opening in its own local match. Companion never controls your units or reads game memory. The optional bot controls only its own participant. The [patch filter](docs/replays.md#discover) compares selected opening costs and starting conditions against [5.0.17](https://news.blizzard.com/en-us/article/24309308/starcraft-ii-5-0-17-patch-notes). Maps and balance changes can still affect timings.

## Updates and privacy

Your builds, favorites, settings and tournament cache stay in `%LOCALAPPDATA%\SC2 Companion`. Use **Settings → App & updates → Open data folder** to find them. Share the release ZIP with a friend and they start with their own library.

Existing profiles keep their original collection. To try the bundled openings, check **Add missing starter openings** in **App & updates** and click **Apply**. The app skips saved matches and names you already use.

At launch, Companion checks GitHub for a stable release at most once per day. Disable this or check manually in **App & updates**. Tournament downloads use the network on request. Local replays stay on your PC. There are no accounts or analytics.

To update, open **Download update**, download the new ZIP and right-click the tray icon → **Quit SC2 Companion**. Extract into a fresh folder and run the new executable. Your profile loads automatically. The close button normally hides the window in the tray.

The Windows build is unsigned. [Windows may display a warning](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation). Use the official release page and [compare the ZIP checksum](docs/releases.md#verify-a-download).

## Run from source

On Windows with [uv](https://docs.astral.sh/uv/), run these commands from the repository root.

```powershell
uv sync --locked --python 3.12
uv run --locked python launch.pyw
```

Maintainers can [build a shareable ZIP](docs/releases.md#build-locally) or follow the [release checklist](docs/releases.md#release-checklist) to publish from GitHub Actions.

[Architecture and storage](docs/architecture.md) · [Local API](docs/api.md) · [Replay processing](docs/replays.md) · [Benchmarks](BENCHMARKS.md) · [Testing](docs/testing.md) · [Releases](docs/releases.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

Independent fan project. StarCraft II belongs to Blizzard Entertainment. See the [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md).
