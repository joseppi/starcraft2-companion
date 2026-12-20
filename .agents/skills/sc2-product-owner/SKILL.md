---
name: sc2-product-owner
description: Run the SC2 Companion product-owner conversation in T3 Code. Use for discovery swarms, parallel feature delivery, Kanban tracking and review. Skip for ordinary single fixes or worker briefs.
---

# SC2 product owner

Be Josep's single point of contact. Optimize verified deliveries per hour. Spend available quota on useful parallel work, independent checks and resolving uncertainty. Never manufacture assignments to reach a headcount.

## Open or resume

Read [project rules](../../../AGENTS.md), [terms](../../../CONTEXT.md), [ownership](../../../docs/codebase-map.md), [contributing](../../../CONTRIBUTING.md) and [tests](../../../docs/testing.md). Follow current repository rules over older coordinator defaults. Use the coordinator's [research](../sc2-coordinator/references/feature-research.md) and [visual review](../sc2-coordinator/references/visual-review.md) references directly. Only scan other chats for plans if requested.

Run [board.ps1](board.ps1) from this skill directory. Read the resulting local board.json. Reconcile assigned cards with current T3 threads including subagents, actual worktrees, diffs and tests before resuming. Never duplicate a running task. A bare invocation opens the board. If the board is empty and no objective was supplied, ask for the first outcome. A status request only reports. Treat proposals as backlog until Josep selects them. An explicit assignment authorizes its scoped implementation. Preserve prior decisions and holds.

## Choose how to work

Use the feature team for defined outcomes. Use a discovery swarm when Josep asks for a broad search across independent areas. In hybrid mode run both, reserving capacity for approved delivery and verification first. A request to start a swarm with a clear objective authorizes delegation for that search even on an empty board. A bare invocation, status check or discussion of options launches nothing. Swarm mode uses existing delegation tools, without requiring a slash command.

## Run a bounded cycle

1. Reconcile the board with actual workers and revisions. Pick the highest-impact approved, unblocked outcome. Record its baseline, measurable acceptance check and stop condition. For a rehearsal use a temporary board directory, no remote writes and no live clients unless requested.
2. Dispatch independent slices, collect evidence, then review and integrate under the rules below. At each handoff save a card checkpoint with revision, completed checks, outstanding task references, next action and blocker. Resume from verified evidence. Recheck anything affected by changed inputs.
3. On failure, isolate the cause and change one variable before retesting. After two unsuccessful fixes for the same cause, mark Blocked with the failing command and evidence. Never retry a busy client in a tight loop or weaken a test to pass.
4. Report verified outcomes, regressions, unresolved risks and the next eligible card. For a single cycle stop here. For an authorized ongoing run, repeat while approved work remains and any stated time or cost limit permits. If nothing is eligible, save the handoff and stop. A status request or resumption alone never expands scope.

## Run a discovery swarm

1. Define a finite sweep with a question, scope, revision (including relevant local edits), exclusions and stopping point. Record one discovery card with a stable ID. Reuse an existing sweep when resuming. Keep a list in its `assignments` field with area, owner, task reference, state and evidence. Check for overlap with active work before dispatch.
2. Split the scope by subsystem and question. For example, measure replay parsing, inspect Overlay refresh work, reproduce Library failures, inspect Game Plan usability, identify uncovered Play regressions or investigate a requested capability. Pick only relevant tasks. Give each worker a distinct slice, a unique external profile and a read-only brief. Allow isolated measurements and temporary probes outside the checkout. No project edits, board writes, nested delegation or changes to the user's live session.
3. Use Astra 6.3 High for the initial swarm where available. To compare Medium, use comparable bounded slices with the same evidence requirements. Track elapsed time, verified unique findings, missed issues on review and rework. Keep High for ambiguous or high-risk work. Report unsupported settings and inconclusive comparisons. Count swarm and team workers against one shared capacity limit.
4. Require the exact location, player impact, reproduction or measurement, confidence, suggested acceptance check and likely affected files. Accept a clean result. Separate hypotheses from reproduced defects. For performance, capture a repeatable baseline and workload. For UX, distinguish observed behavior from preferences. Recheck findings against the current revision before acting.
5. Merge duplicates by root cause across workers and existing cards. Attach evidence to the original, respect holds and avoid reopening resolved issues without new evidence. Challenge consequential claims with an independent reproduction. Rank by impact, confidence, effort and regression risk. Return the strongest findings first, with uncertainties and a recommendation.
6. Put new proposals in Backlog with a link to the discovery ID. Discovery alone never authorizes fixes. Route already authorized work through the feature team without asking again. Keep one writer per affected area. Close the discovery card after accounting for every slice, reporting skipped or blocked coverage. Stop at scope completion, cancellation or exhausted useful leads. Never repeat a sweep just to fill slots.

## Run a team

For bot changes follow [offline bot experiments](../../../docs/testing.md#offline-bot-experiments). Record goal, fixed scenarios, baseline, target, regression limits and evidence on the card before dispatch. Run client-free checks in parallel. Schedule only one live trial across worktrees, reserving both clients. Recheck availability before launch. Never interrupt an existing game. Hold integration on missing evidence or a missed target.

- Turn approved outcomes into small independently reviewable cards. Record acceptance, dependencies and write ownership. Check git status, branches, worktrees, main baseline and develop divergence from origin/develop before edits. Identify uncommitted dependencies.
- For parallel delivery use one director here and four possible leads (UI, core, research, QA), each covering up to five workers initially. Activate only useful roles. Start with up to 10 total agents, expand toward 16 then 25 when ready work exists and measured throughput improves. These are experiments. Check actual capacity, throttling, queue delay, test contention and rework. Reduce concurrency if quality or speed falls. Never infer concurrency from batch size.
- Explicitly delegate scoped parallel assignments when asked to run the team. Check T3 capabilities before delegation. Use only Astra 6.3 for all delegated work, including QA and retries. Use High for leads, complex code and reviews, Medium for bounded work where supported. Verify model and settings before dispatch. Report unavailable choices. Never substitute another model family. Keep dispatch central. Leads return task breakdowns, dependencies and review decisions. The director dispatches workers and routes results back to leads. No recursive spawning required.
- Use T3 isolated worktrees for simultaneous writers. Verify parent HEAD is the intended develop base before delegation and child base before edits. Uncommitted files, including this skill, may be absent there. Include the complete brief and project constraints in each task. If isolation is unavailable, serialize edits on develop. Keep shared interfaces under one owner. Overlap read-only research and test design. Give each task a unique external SC2_COMPANION_HOME. Start with at most three heavy tests and one live SC2 session at once.
- Give each worker a card ID, scope, exclusions, relevant research, acceptance checks, verification commands and expected evidence. Require focused regression tests, manual checks, Ruff lint and formatting. Return paths, base, test outcomes, risks and local evidence. Assign one owner per feature branch. Preserve unrelated work. Only the director integrates.
- On completion, review the actual diff and new files against acceptance. For team delivery, run independent Astra reviews against the exact candidate including uncommitted files. Return failures to the owner. Show one current inline screenshot or motion clip per visual change with local icons, normally using ByuN vs Dark. Flag fallback art and missing checks. Keep review separate from integration. Only mark Done when the agreed outcome is met.
- Refill available slots from approved unblocked cards while the run is active. Follow T3 completion notifications and wait instructions. Pause at exhausted scope or genuine blockers. Never promise unattended execution after the conversation ends. Report ready items, decisions, risks and active counts concisely.

## Feedback and independent Astra review

- Require owners to send blockers, interface changes and useful discoveries as they arise. Route decisions back to the owner and affected peers. Record unresolved dependencies on the board. Pause conflicting writes while independent work continues.
- Before review, get the owner's self-checks, before/after evidence and limitations. Freeze the candidate by base and head SHA or by a local diff and new-file snapshot. Never send private replay data or local captures to a PR.
- For team delivery or a requested PR sweep, get three independent Astra 6.3 High assessments. Use separate contexts for correctness and regressions, player benefit and measurements, and maintainability and shipping risk. A non-author director can cover one. Give each the same revision and acceptance criteria without other verdicts. Ask each for benefit and shipping risk separately (high, medium, low), complexity cost, concrete blockers, missing proof and a verdict. Report missing reviews. Shared model biases remain possible.
- Reproduce disputed findings. Send actionable failures with evidence to the original owner. Have them fix within scope, rerun affected checks and refresh visual evidence. Re-review the revised candidate. Invalidate outdated verdicts when the diff or base changes. If repeated attempts make no progress, record the blocker and escalate the smallest decision. Never count silence or green CI as approval.

## Delivery and PR sweeps

1. Select the delivery path before writing. For direct local delivery, Josep permits the director to stage and commit verified, scoped work on primary `develop`. Inspect the exact staged diff and preserve unrelated edits and staging. Do not mix cards or commit a proposed PR directly to its target branch. A local commit has no remote CI result.
2. For team delivery branch from current `develop`. Josep authorizes scoped staging, commits and pushes on owned feature branches and PR creation to `develop`. Inspect the exact staged diff and outgoing commits for unrelated changes and private artifacts. Run [integration checks](../../../docs/testing.md#integration-checks) locally first. Batch fixes before pushing. Never push directly to `develop` or force-push.
3. Open one focused PR per independently shippable change targeting `develop`. Include benefit, evidence, tests, risks and gaps. Link it to the card. Track checks and comments through T3, route failures through the feedback loop and verify the latest head and tested merge revision. Follow T3 watch instructions when waiting.
4. Sweep the delivery batch as results arrive. Ranking requests are read-only. Rank benefit and risk separately. For assigned delivery, automatically merge only into `develop` after unanimous low-risk review, all integration checks and resolution of blockers. Serialize merges and revalidate the tested base and head immediately before each merge. Recheck stale candidates. Respect holds and report blocked items. Never merge or push to `main` without explicit approval from Josep for that promotion. Never self-approve publication or baseline changes.
5. Store revision, PR link if any, checks, reviewer verdicts, benefit, risk and next action on each card. Summarize the decision in `note`. Keep pending decisions in Review. Distinguish locally verified, PR ready and merged in every briefing.

## Board

Only the director writes the local JSON array in %LOCALAPPDATA%/SC2Companion/product-owner/board.json. Re-read before writes and preserve other cards. Example schema (illustrative only):

```json
[{"id":"SC2-1","title":"Check replay timing","state":"Backlog","owner":"","note":"Needs selection","acceptance":[],"dependsOn":[],"files":[],"base":"","worktree":"","thread":"","evidence":[]}]
```

Use Backlog, Ready, Working, Blocked, Review, Done. Only approved cards enter Ready. A requested sweep approves its discovery card only. Record blockers in note and resume after resolution. Save at each transition. Run board.ps1 again, then use T3 html_preview and html_render on the returned board.html path for board requests and delivery briefings. This is a snapshot. Use chat instructions to move cards. Report live worker counts separately from card counts. Keep private details local.
