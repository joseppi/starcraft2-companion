# Testing on Windows

Work directly on `main`. During development, use focused manual checks, lint and formatting. Run local pytest before an authorized push to `main` or when explicitly requested.

[Windows CI](../.github/workflows/windows.yml) runs Ruff and pytest on every push to `main`, including direct commits. The commands below cover the local checks and the separate packaging checks for releases.

Use Windows x64, Python 3.12 and [uv](https://docs.astral.sh/uv/). Run these commands in PowerShell at the repository root. Quit any local build first.

```powershell
uv sync --locked --python 3.12
uv run --locked python launch.pyw
uv run --locked ruff check
uv run --locked ruff format --check
uv run --locked pytest -q --cov=companion
.\package.ps1
Start-Process -FilePath '.\dist\SC2Companion\SC2Companion.exe' -WindowStyle Hidden -ArgumentList '--smoke','previews' -Wait
Get-Content .\previews\result.txt
```

The packaging command already tests a copy extracted from the ZIP with a clean environment. The separate smoke test above uses temporary storage and saves Qt renders to the given output folder. It checks the ByuN production rows and drop benchmark, a full Recall attempt, promotion to Default in Game Plan, the picker, the macro reminder and both placement tools. CI needs no personal files, external art or live services. Optional checks use environment variables.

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

With macro cycles on, check the default six-second reminder and its moving line at cutoff and again 30 game seconds later. Verify that hiding the strip preserves reminders, that Alt-Tab suppresses sound and that the score screen ends reminders.

For a real-time diagnostic, run `uv run --locked python -m tools.benchmark` from the project root. Allow about five minutes. It uses a temporary library and the local pack, checks pause and retry, then paints the 816 × 300 strip offscreen for all 275 seconds. It measures each first painted crossing against elapsed time from the restart request, reports the independent Windows tick count at cutoff, and checks restart after completion. CPU percentages refer to one logical core. This measures Qt painting, excluding monitor presentation, game load and foreground switching. The diagnostic is separate from the packaged app.

For automatic timing run `uv run --locked python -m tools.automatic` and repeat with `--fractional`. Each takes about five minutes. A local HTTP server on an ephemeral port reports elapsed seconds from an independent start time. The production poller drives the hidden library's real overlay. The diagnostic records painted cue delays, regressions, interruptions and cutoff, then simulates score, restart and foreground loss and return. It does not launch SC2 or measure the Windows compositor.
