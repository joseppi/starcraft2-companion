# Board and team operations

## Board

Run [board.ps1](../board.ps1) and read the adjacent board.json in the output directory. Default storage is %LOCALAPPDATA%/SC2Companion/product-owner. For rehearsals use a fresh temporary -Directory, no remote writes or live clients. Only the director writes the JSON array. Re-read before saving and preserve unknown fields, other cards and holds.

Reconcile T3 threads including children, worktrees, actual diffs and checks before resuming. Never duplicate running work. Search unrelated chats for plans only on request. Track Backlog → Ready (approved only) → Working → Review → Done. Use Blocked for unresolved dependencies. Save meaningful transitions with stable id, title, state, owner, note, acceptance, dependencies, revision, task references, evidence and next action. Resume from verified evidence. After two failed fixes for the same cause record the command and blocker, then continue independent work.

For board requests and delivery briefings regenerate and show board.html with T3 html_preview then html_render. Label snapshots and verify live worker counts separately.

## Discovery and delivery

Use the coordinator's [research](../../sc2-coordinator/references/feature-research.md) and [visual checks](../../sc2-coordinator/references/visual-review.md) as needed. A requested swarm approves one discovery card. Track each assignment's area, owner, task reference, state and evidence. Give read-only workers distinct questions, revision, exclusions and stopping point. No project edits or live-session changes. Reproduce consequential findings, deduplicate by cause, rank by impact, confidence, effort and risk. Link proposals to discovery and account for skipped coverage. Reserve capacity for approved delivery first.

For requested team work check T3 capacity and settings. Dispatch centrally using Astra 6.3 only, Medium for bounded work and High for complex work and reviews. Report unavailable settings. Give each worker scope, exclusions, acceptance, checks, base and unique external SC2_COMPANION_HOME. Verify current develop and child bases. Use isolated worktrees for parallel writers or serialize edits. One owner per shared interface. Start at most three heavy tests and one live SC2 trial across worktrees. Reserve both clients for a paired trial.

Only the director integrates. For [team review](../../../../docs/testing.md#product-owner-review) give reviewers the same frozen candidate including new files and acceptance criteria without other verdicts. Return failures to owners and refresh affected proof. Ranking requests are read-only. For authorized delivery use focused feature PRs to develop, record checks, verdicts and links, and follow T3 watch instructions. Serialize merges and revalidate the tested base and head under [integration checks](../../../../docs/testing.md#integration-checks). Respect holds and explicit promotion, publication and baseline approvals.
