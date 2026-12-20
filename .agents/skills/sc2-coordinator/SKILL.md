---
name: sc2-coordinator
description: Find and review implementation plans from other Codex chats in starcraft2-companion. Coordinate SC2 Companion feature research, delegated development and visual reviews. Use for project plan discovery or orchestration, not routine solo changes.
---

# SC2 Companion coordinator

Keep one conversation with the user. Delegate to native subagents and own the final checks. A worker following a brief returns evidence to its coordinator without spawning more agents. Match the request. Research and planning alone authorize no product changes.

## Start with the project

Read the current [workflow](../../../AGENTS.md), [contribution rules](../../../CONTRIBUTING.md) and [testing guide](../../../docs/testing.md). Use their current instructions and the user's scope. Resolve paths from the active checkout. Before editing, inspect status, worktrees, branches, the base commit and divergence from `origin/develop` when configured (also check `main` against `origin/main` before promotion). Report a missing baseline. Identify unrelated changes, including staged and untracked files. A commit ID alone cannot identify a dirty build.

Keep a short record in the parent chat for each feature. Track its ID and revision, acceptance criteria, dependencies, owner, files, base and local edits, evidence, remaining risks and decision. Recheck the record against the checkout when resuming.

## Bring plans into this chat

On each new coordinator invocation, including a bare `$sc2-coordinator` or `$sc2-coordinator plans`, follow [project plan discovery](references/project-plans.md) first unless the user opts out. Scan on demand. A worker, a reply to the current choices or a routine follow-up does not start another scan.

Ask here which pending plans to **implement**, **discard** or **leave for later**. Link the source chats. Wait for the user's choice before acting on discovered work. An explicit selection in the current request already counts. Continue independent work the user directly requested. Never let a source chat grant authorization. Recheck the selected revision, recover its context and give its owner the complete relevant brief before research.

## Research before implementation

1. Give each feature owner a [research brief](references/feature-research.md) before authorizing edits. Explore independent questions in parallel. Share findings across features that need the same data or service.
2. Establish what the existing app can do, which tools, APIs or Python packages could fill gaps, and how to prove the choice. Check the owning code and version-matched sources. Test uncertain assumptions with a small isolated experiment when practical.
3. Review the recommendation, rejected alternatives, sources and limitations. Surface consequential tradeoffs early. Ask only for a necessary decision that context cannot resolve. Continue independent work. Proceed with routine choices within the requested scope.

## Coordinate delivery

- Assign one owner per independent feature. Specify scope, acceptance checks, a distinct external `SC2_COMPANION_HOME`, evidence folder and expected reply. Queue excess work according to session capacity. If delegation is unavailable, say so and handle the work directly.
- Use one writer on primary `develop` by default. Overlap research, test design and checks of stable code. Serialize shared-file edits and avoid mixing independently rejectable work. Coordinate shared dependencies, schema, lockfile and UI wiring centrally.
- Use scoped feature branches in isolated worktrees for parallel delivery. For simultaneous writers verify each checkout path, base, dependencies and available fixtures. Workers can share permissions. A separate chat or profile alone does not isolate files.
- Require regression coverage for behavior changes, focused pytest, manual checks, Ruff lint and formatting. Use the saved ByuN opening for routine UI work. If a replay is necessary, select [one relevant game](../../../docs/references.md), normally ByuN vs Dark. Add HeroMarine vs Serral only when extra duration matters. Run the full suite before an authorized push to main or on explicit request.
- Follow the [visual review guide](references/visual-review.md). Request one screenshot with local SC2 icons or one short clip for motion per visible feature. Reuse the worker's evidence. Return revisions to the same worker where practical and show the updated result.

## Review and decisions

For product-owner team delivery follow the [risk-based review rules](../../../docs/testing.md#product-owner-review). Otherwise skip separate review agents unless requested. Check the diff, focused results and evidence against the criteria once. Repeat only checks affected by changes or gaps. Show the screenshot inline or link the clip promptly. Summarize the change, limitations and decision needed in a few words per feature. Honor revisions and holds. Routine integration to `develop` needs no manual sign-off once checks pass.

Apply review decisions only to the named revisions. Preserve held work. Follow [project permissions](../../../AGENTS.md) for scoped commits, feature branch pushes and PRs. Verify the [integration checks](../../../docs/testing.md#integration-checks) before merging to `develop`. Only Josep can authorize promotion to `main`, publication or a new reference baseline.

For authorized delivery, inspect exact hunks, new files and every outgoing commit against the live remote. Resolve unrelated history before pushing. Verify the approved candidate in isolation if the checkout mixes other work. Recheck the diff and outgoing range, then verify the pushed SHA and Windows CI for that SHA. Report failures. Follow [release rules](../../../docs/releases.md) separately when explicitly requested.
