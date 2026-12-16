# Offline replay and visual checks

Use the [Windows development environment](testing.md). Keep all captures and replay files local.

## Routine review in chat

Show Josep one inspected screenshot of the affected UI or one short clip if timing or movement matters. Use a clean profile and point it at the local SC2 icon folder for private review. Mention any visible fallback art. Use bundled artwork for public screenshots, packaging checks and the reproducible gallery.

For layout work, use the saved ByuN vs Dark opening without parsing a replay. If the change needs a real game, start with ByuN vs Dark (22:58) or substitute the one game that demonstrates the issue.

```powershell
uv run --locked pytest -q tests/test_replay_references.py -k ae7e4d9b
```

Only add HeroMarine vs Serral on 10000 Feet LE (26:35) if the extra time matters. Use `-k "ae7e4d9b or bc627101"` to select both. These times describe the source games. Verify the feature actually reaches the relevant point beyond any opening cutoff.

The collection and gallery below are for explicit broad checks. Keep the required full pytest run before an authorized push.

## Check the full replay collection

```powershell
uv run --locked python -m tools.replay_references check
uv run --locked pytest -q tests/test_replay_references.py tests/test_producers.py
```

The local collection lives in `replays/reference/`. Its `index.json` lists the SHA-256, map, game version, players and Terran slots for each game. Use a digest prefix with `-k` to select a single case.

| Replay prefix | Case to inspect |
| --- | --- |
| `ae7e4d9b` | ByuN's drop, reviewed assignments for an older tracker, losses and replacement Marines |
| `bc627101` | HeroMarine vs Serral on 10000 Feet LE, optional longer game |
| `26863f8f` | Kas moving a Factory from a Reactor to a Tech Lab |
| `6931d7e4` | Six Hellions switching to Hellbat mode, then one real loss in a game under five minutes |
| `2e5e67ec` | Older recording with valid aggregate counts and missing producer IDs |
| `e7433d75` | Proxy opening and early worker loss |
| `2104ffaf` | Site Delta, EWC 2024. Cure cancels a base and Maru loses a completed Barracks |
| `ac66bde3` | Rainfall, HomeStory Cup XXIX. This eight-worker game must be rejected for both players. |

The importer tests compare production with the checked-in records, including completed units and individual deaths where attribution exists. Older aggregate records omit MULEs. The tests compare MULEs where they are recorded. These checks cover replay extraction and rendering. Keep the game evidence separate from decisions about which opening to teach.

### Recreate the collection

```powershell
uv run --locked python -m tools.replay_references collect
```

By default the collector checks `build/inspection`, `replays/tournaments` and `build/discover`. To supply other local sources, append one or more folder paths after `collect`. It reads files directly inside each folder, accepts approved tournament ZIPs and copies only games whose complete digest matches the reference list. Existing files are verified and preserved. If a game is missing, the command lists the required digests. Source information is in [the replay review](../BENCHMARKS.md) and [Discover](replays.md#discover).

Set `SC2_REFERENCE_REPLAYS` to an absolute directory to store or reuse the collection outside the checkout. The real-game cases skip when no local collection exists. An explicitly configured or partial collection fails on missing or changed games. Replay files, local indexes and screenshots stay out of Git and the portable ZIP.

## Compare the full desktop gallery

The gallery uses fresh temporary profiles and bundled artwork. It renders multiple games and resolutions, so skip it for routine chat review.

```powershell
uv run --locked python -m tools.visual_references capture
```

Open the printed `index.html` in `previews/reference/<id>/`. The ID identifies the exact rendered pixels. Discover uses the collection's HomeStory Cup games with verified 12-worker starts for both players. The gallery includes Discover, Library, expanded bases with the sidebar closed, a recorded loss, Recall, Setup, Import, Review, Settings and both placement previews. It renders each at 1920 × 1080, 2560 × 1440 and 3840 × 2160 at 100%, plus 3840 × 2160 at 150%.

To repeat a comparison before approving anything, replace `<id>` with the gallery's 16-character ID.

```powershell
uv run --locked python -m tools.visual_references check <id>
```

After reviewing and accepting a gallery, select it as the local baseline. Future comparisons can then omit the ID.

```powershell
uv run --locked python -m tools.visual_references approve <id>
uv run --locked python -m tools.visual_references check
```

Only `approve` changes the local `approved.txt` pointer. Each distinct capture gets a separate folder. A difference returns exit code 1 and prints an HTML report. Hover or focus a changed image to compare it with its reference. Check for clipped text, overlap, missing controls and unexpected icon or color changes. Review intended changes before approving a replacement.

Run `uv run --locked pytest -q tests/test_visual_references.py` for focused checks. Pytest automatically compares the approved gallery when available. Set `SC2_REFERENCE_GALLERY` to a capture ID to check a candidate without approving it. With neither, pytest skips rendering and still checks the comparison logic with synthetic images.

Qt renders only Companion widgets offscreen. These checks do not capture your desktop or exercise the Windows compositor. Compare on the same machine with the locked Qt version and fonts. Changes to fonts, locale or the rendering environment can affect exact pixels.
