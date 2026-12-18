# Testing on Windows

Work directly on `develop`. During development, run focused pytest cases alongside manual checks, lint and formatting. For example, use `uv run --locked pytest -q tests/test_producers.py` for production tracking. Promote `develop` to `main` when ready to trigger Windows CI, and run the full local suite before an authorized merge/push to `main` or when explicitly requested.

For routine UI review, show Josep one screenshot or short clip with local SC2 icons. Use the saved opening when possible. See [replay and visual references](references.md) for selecting a single game and for optional wider checks.

Use the [first-session playtest](playtest.md) to observe a new player and record where the Getting Started checklist needs work.

[Windows CI](../.github/workflows/windows.yml) runs Ruff, pytest, Blizzard map depot verification (`tools.check_map_depot`), packaged app smoke (`./package.ps1 -ZipOnly`), and relocatable BotWorker smoke (`tools.bot_worker --zip-only`) on every push to `main` (not `develop`), including direct commits and merges from `develop`. The commands below cover local checks, CI-parity checks, and the standalone fresh-user E2E pre-promotion check against real SC2.

Use Windows x64, Python 3.12 and [uv](https://docs.astral.sh/uv/). Run these commands in PowerShell at the repository root. Quit any local build first.

```powershell
uv sync --locked --python 3.12
uv run --locked python launch.pyw
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest -q --cov=companion
uv run --locked python -m tools.check_map_depot
.\package.ps1
uv run --locked python -m tools.bot_worker --zip-only
uv run --locked python -m tools.verify_standalone --reuse-dist
Start-Process -FilePath '.\dist\SC2Companion\SC2Companion.exe' -WindowStyle Hidden -ArgumentList '--smoke','previews' -Wait
Get-Content .\previews\result.txt
```

The packaging command already tests a copy extracted from the ZIP with a clean environment. The separate smoke test above uses temporary storage and saves Qt renders to the given output folder. It checks the ByuN production rows and drop benchmark, a full Recall attempt, promotion to Default in Game Plan, the picker, the macro reminder and both placement tools. It also checks the scheduled overlay and simulates a late Supply Depot in Play. Look for **NOW +0.8s** in `overlay-practice.png`. CI needs no personal files, external art or live services. Optional checks use environment variables.

The release tests exercise the PowerShell command and the workflow's publishing step with simulated Git and GitHub commands and a synthetic ZIP. They cover first and subsequent releases, automatic version increments, stale commits and tags, changed checksums and invalid input. The checklist tests verify that incomplete reviews block publication. No test creates a tag or publishes a release.

Run `uv run --locked python -m tools.planner_check` for the offline reconstruction, automatic forecasts and priority experiments. Add `--public --out previews/planner-validation.md` to compare three hash-verified Spawning Tool replays in memory. Reconstruction supplies recorded production gaps, Orbital calls, losses and the purchase sequence, withholding building start times. Its timing error measures calibration on Game 5. The automatic forecast has separate columns.

- `SC2_TEST_REPLAY` points to an owned Game 5 replay for pytest and the packaged smoke test.
- `SC2_TEST_LIVE=1` checks the three public reference pages in pytest. `SC2_SMOKE_LIVE=1` checks them in the executable.
- `SC2_SMOKE_ICONS=1` checks the reference opening for missing artwork. An empty custom folder setting uses the complete built-in pack.
- `SC2_SMOKE_DISCOVER` points to a directory of existing event JSON files. Smoke testing imports copies into a temporary catalogue.

## Public screenshots

Extract a release ZIP outside the checkout. Run its executable with `--smoke` and an empty output folder. Use a standard display scale and leave the optional environment variables unset. Check for ByuN as the only opening, the Getting Started panel and the original pictograms. Check that the guide can find One-Base Tank Drop offline, then add it without changing the active opening until **Use this Build Order** is chosen. Copy `library.png`, `benchmark.png` and `overlay-example.png` to `docs/images/` as `library.png`, `visualizer.png` and `overlay.png` respectively. Do not use a personal profile or external icon pack.

## Clock accuracy

For live acceptance, start a Faster practice game, compare the strip with the game clock, pause, Alt-Tab, restart, and check that the strip hides at cutoff and on the score screen.

### Play timing and input

Use an isolated profile, local maps and an idle SC2 installation. Keep the saved ByuN vs Dark opening and Game Plan unchanged.

1. Run focused tests in `tests/test_play_clock.py`, `tests/test_play_training.py`, `tests/test_play_pacing.py`, `tests/test_play_paired.py`, `tests/test_play.py` and `tests/test_zerg_squads.py`. Check the first Depot at loop 382. A repeated loop 380 or 381 must never show **NOW**. Verify countdown, insufficient resources, cancelled orders, out-of-order steps, late credit after Skip and production after cutoff.
2. Compare the selected opening and HUD at 1080p, 1440p and 4K. Record human-client loops, receipt and render times at 1:00, 3:00 and 5:00. Check for early cues and accumulating drift. Check the separate multiplayer display clock in an ordinary match. Do not mix it into Play timing.
3. Before changing the real-time default, compare native selection, rapid hotkeys, group recall, camera panning and repeated orders in foreground real-time and stepped matches on the same map with the same profile. A stable sampling rate alone does not establish input responsiveness. Check Built-in AI, then a replay opponent. Verify both clocks agree, a held pause advances zero loops, resume has no burst and restarting clears every score and pause. Test closing each client, including during a hold.
4. With Guided selected, pause manually and issue a key order. If a valid order never appears while loops are frozen, automatic pauses must remain off. Otherwise test the ten-second grace period, combat suppression, Skip, manual resume and loss of focus.
5. In private trials of the same verified 12-Drone Zerg recording on both spawns, inspect `squad` events for tags, spread, first contact, arrivals in four seconds, withdrawals and local defense. Check reachability, a deliberate small raid, morph reservations and a failed lane. Keep trial recordings and personal icons local.

With macro cycles on, check the default six-second reminder and its moving line at cutoff and again 30 game seconds later. Verify that hiding the strip preserves reminders, that Alt-Tab suppresses sound and that the score screen ends reminders.

For a real-time diagnostic, run `uv run --locked python -m tools.benchmark` from the project root. Allow about five minutes. It uses a temporary library and the local pack, checks pause and retry, then paints the 816 × 300 strip offscreen for all 275 seconds. It measures each first painted crossing against elapsed time from the restart request, reports the independent Windows tick count at cutoff, and checks restart after completion. CPU percentages refer to one logical core. This measures Qt painting, excluding monitor presentation, game load and foreground switching. The diagnostic is separate from the packaged app.

For automatic timing run `uv run --locked python -m tools.automatic` and repeat with `--fractional`. Each takes about five minutes. A local HTTP server on an ephemeral port reports elapsed seconds from an independent start time. The production poller drives the hidden library's real overlay. The diagnostic records painted cue delays, regressions, interruptions and cutoff, then simulates score, restart and foreground loss and return. It does not launch SC2 or measure the Windows compositor.
