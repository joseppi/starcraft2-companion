# SC2 Companion workflow

- Make changes directly on `main` in the primary checkout. Create a feature branch or linked worktree only if the user explicitly requests one.
- Before editing, inspect `git status --short --branch`, `git worktree list` and existing branches. Check `main` against `origin/main` when configured. If main has no commit, report the missing baseline.
- Keep each change focused. Preserve unrelated work and review the diff before sharing. Never switch another task's checkout, discard its changes or force-push. Remove only clean, merged worktrees after confirming integration.
- Follow CONTRIBUTING.md and docs/testing.md. Give each development task a separate `SC2_COMPANION_HOME` outside the repository.
- During development use focused manual checks, lint and formatting. Run local pytest before an authorized push to `main` or when explicitly requested. Windows CI runs on every push to `main`. Confirm it passed on the exact commit before releasing.
- Never stage, commit, merge, push or publish without explicit user authorization for the relevant action. This workflow grants no standing permission.
- Publish from verified `main` via docs/releases.md. The workflow maintains `release` at the latest stable commit and creates a permanent `release-vX.Y.Z` at each tag's commit. Never develop on these branches or move a versioned branch. Route fixes through main and publish a new patch.
