# Testing on Windows

Work on `develop` or an isolated feature branch based on it. During development, run focused pytest cases alongside manual checks, lint and formatting. For example, use `uv run --locked pytest -q tests/test_producers.py` for production tracking. Follow the [integration checks](#integration-checks) before delivery.

For routine UI review, show Josep one screenshot or short clip with local SC2 icons. Use the saved opening when possible. See [replay and visual references](references.md) for selecting a single game and for optional wider checks.

Use the [first-session playtest](playtest.md) to observe a new player and record where the Getting Started checklist needs work.

[Windows CI](../.github/workflows/windows.yml) checks Ruff, formatting and the codebase index on Linux first. For PRs to `develop`, it compares the proposed merge with its base. Documentation-only changes stop after static checks. Test-only changes run affected Windows tests. Application changes also run map depot verification and both ZIP smoke tests in parallel with pytest. Unknown impact runs everything. The final `verify` job requires each planned job to succeed.

Every push to `main` runs full coverage and smoke checks. Direct pushes to `develop` skip CI. Only a successful push run on the exact `main` commit qualifies for release.

At 02:17 UTC daily, Linux checks the current `develop` commit against the verification job of the last successful scheduled run. A match skips setup, static checks and both Windows jobs. The gate carries the verified commit forward. A new commit, missing history or API error triggers full regression. Failed regressions retry the next night. The schedule activates when the workflow reaches the default branch (`main`).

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

## Integration checks

Run `.\tools\check_ci.ps1` during development. It isolates the profile, checks lint, formatting and the index, then runs affected tests. Add `-PlanOnly` to see the decision without running checks. The default comparison includes commits since the merge base with `origin/develop`, staged and unstaged edits, and non-ignored new files. Fetch the base first or use `-Base HEAD` for working changes alone.

Before opening a PR to `develop` or promoting `develop` to `main`, run `.\tools\pre_main_check.ps1` locally:

- Default (PR to `develop`): runs lint, formatting, index check, missing-dependency tests (`tests/test_missing_dependencies.py`), and replay/Play/Watch tests in an isolated `SC2_COMPANION_HOME`.
- `-Full` (push to `main`): runs full `pytest --cov=companion`, map depot check, app packaging, bot worker ZIP smoke test, and standalone verification.
- `-LiveSC2` (opt-in, requires idle local SC2): runs `python -m tools.live_smoke` against the local client. Pass `-Replay <path>` (and optional `-MapPath <path>`) to verify offline Watch playback in SC2.

The selector follows reverse Python imports, including sibling test helpers. An empty diff, missing base, broken graph, shared Service fixture dependency, tooling, deleted module or unmapped code triggers the full suite. Static imports cannot capture every runtime dependency. Use `.\tools\check_ci.ps1 -Full` for indirect behavior and before pushing a review candidate. Neither mode launches SC2 or packages the app. Regenerate a stale index with `uv run --locked python tools/codebase_index.py build`. The index includes new, non-ignored sources and tests.

- Batch local iterations into one reviewed push. Windows CI cancels obsolete runs for the same PR. Check the selection in the plan log. Application changes require map and packaging smoke tests. Local pytest alone cannot prove the packaged app works.
- Merge only a scoped PR to `develop` with a current base, passing local checks, green Windows CI for the current candidate, no unresolved feedback or holds, and the required manual evidence. Check actual run results. Missing, cancelled, unexpectedly skipped or stale checks do not count. For team delivery apply [product-owner review](#product-owner-review). Recheck after changes to either branch. Keep PRs blocked if evidence is missing.
- Before promotion to `main`, require Josep's approval, full local tests and the standalone verification above. Only a passing Windows push run on that exact commit qualifies for release.

### Product-owner review

For team delivery the director inspects the exact diff, new files and proof against the agreed outcome. Record the highest applicable risk and why. Escalate uncertainty. Additional independent Astra 6.3 High reviews depend on what could go wrong.

- **Low** — No extra reviewer for isolated, easily reversible changes such as typo fixes with clear proof.
- **Moderate** — One non-author checks the most likely regression for behavior changes such as replay parsing or timing.
- **High** — Two independent non-authors examine correctness and recovery separately for saved-data migrations, broad architecture changes or hard-to-reverse effects. For migrations demonstrate upgrade, preservation and recovery on disposable copies.

Require every assigned reviewer to find residual shipping risk low before automatic merge. Missing or stale verdicts block it. Reassess risk and renew required reviews against the current base and candidate after changes. All existing integration checks still apply.

When success depends on taste, playability or learning, give Josep a runnable scenario and a specific question. Keep the outcome in Review until human feedback confirms it. Technical checks can establish a narrower milestone separately.

### Offline bot experiments

1. Before editing, define the behavior, scenario, primary metric, target and regression limits. For example, reduce absolute opening milestone error by at least five game seconds with no newly failed openings. Record the baseline revision, controller fingerprint, replay pair, map, build, seed, step, spawn and cutoff. Use matching inputs for the candidate. Keep a separate unchanged scenario to catch regressions. Use synthetic fixtures for decision logic first.
2. Queue [private trials](replay-opponents.md#private-verification) with one owner across worktrees. A paired trial consumes **both** clients. Never overlap it with Play, replay viewing or standalone verification. The existing session mutex and idle checks reject contention. Leave existing clients alone and retry only when idle. Continue independent offline tests and analysis meanwhile.
3. Use `--require-pass` on opening regression trials. Require both active scores to pass, clean client exit and unchanged settings. Keep failures and disruptions for diagnosis. A passive rerun can isolate interference but cannot replace a required two-sided result. A continuation requires its own outcome metric. An opening score alone says nothing about later combat strength.
4. Repeat noisy comparisons with the same preselected seeds and report all attempts, including losses. Block behavior changes on missing required evidence, cleanup failures, missed targets or baseline regressions. Record results locally and share only sanitized summaries in PRs. Never upload game files, captures, profiles or trial output.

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
