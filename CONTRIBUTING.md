# Contributing to SC2 Companion

Use `develop` in the primary checkout or scoped feature branches in isolated worktrees for parallel delivery. Check the current branch and working tree before editing, and keep unrelated changes out of your commit. See the [project workflow](AGENTS.md). Replace the example profile name below with a unique name for your task.

Use Windows x64, Python 3.12 and [uv](https://docs.astral.sh/uv/). Start with an isolated profile so experiments cannot change your regular builds.

```powershell
uv sync --locked --python 3.12
$env:SC2_COMPANION_HOME = Join-Path $env:TEMP "SC2 Companion development"
uv run --locked python launch.pyw
```

- Keep changes focused. Describe the player-facing behavior, how to reproduce the original issue and how you tested the fix.
- Include a regression test for behavior changes. Show Josep one screenshot or short clip of the affected UI using a clean profile and local SC2 icons. Check another scale when relevant to the change. Use bundled artwork for public screenshots and reproducible gallery comparisons. See [visual review](docs/references.md).
- Use synthetic replay fixtures, published references or reproducible measurements. Follow the [benchmark criteria](BENCHMARKS.md) for new practice targets. Keep personal replays, screenshots of private profiles, third-party art, credentials and database files out of the repository.
- Changes to stored data need a migration, a backup and a test using an older profile. Keep the public ZIP independent of local assets.
- Contribute original code and artwork under the [MIT license](LICENSE). Document the source and terms of new dependencies in [third-party notices](THIRD_PARTY_NOTICES.md).

## Check what Git will include

[The ignore rules](.gitignore) allow the project's source folders, reviewed assets, documentation and build files. New root files, scripts under `tools/` and other file types stay local until you add a specific rule. Check a missing file with `git check-ignore -v -- path/to/file`. Avoid forcing ignored files into Git.

Before sharing changes, review `git status --short --untracked-files=all` and the staged diff locally. Keep credentials in the OS credential store or environment. [Git ignores untracked paths](https://git-scm.com/docs/gitignore), so it cannot detect secrets pasted into source or protect a file already tracked. With [Gitleaks](https://github.com/gitleaks/gitleaks) installed, use `gitleaks git --staged --redact` before committing. Revoke any credential that has already been exposed.

Run focused pytest cases, lint and manual checks for changed behavior during development on `develop`. Direct pushes to `develop` skip CI. Run the full local suite and `uv run --locked python -m tools.verify_standalone` before an authorized merge/push to `main` and report what you checked. [Windows CI](docs/testing.md) runs on PRs targeting `develop` and every push to `main`. Maintainers handle [tagged releases](docs/releases.md) separately.
