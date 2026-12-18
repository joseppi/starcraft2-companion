# Default-deny allowlist .gitignore and SC2_COMPANION_HOME isolation

The repository uses a catch-all `*` ignore rule in `.gitignore` with explicit `!` allowlist entries for source, docs, and reviewed assets, while all runtime data lives outside the checkout under `%LOCALAPPDATA%\SC2 Companion` or an explicit `SC2_COMPANION_HOME` directory. This prevents personal `.SC2Replay` files, downloaded Blizzard CDN textures, local SQLite databases, screenshots, and API credentials from accidentally entering Git history or public release archives.

## Consequences

- New root files, `tools/` scripts, or new doc subdirectories remain untracked and ignored until explicitly allowlisted in `.gitignore` before the trailing private-pattern block.
- Every development or visual-review task must point `SC2_COMPANION_HOME` at an isolated folder outside the repository.
