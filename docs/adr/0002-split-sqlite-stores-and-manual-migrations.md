# Split local SQLite stores with manual versioned migrations

Profile state is split across three independent local SQLite files—`library.sqlite` (Personal Library), `discover/races.sqlite` (Replay Index), and legacy `discover/catalog.sqlite`—each tracking its own integer `PRAGMA user_version` independently of app releases. Schema upgrades run through `companion/migrations.py`, which takes a write reservation, creates a verified SQLite backup copy, and executes a tuple of explicit SQL/Python migration steps inside one transaction instead of relying on an ORM migration tool or a single monolithic database.

## Consequences

- Changes to stored schemas or JSON payload shapes require appending a migration callable and testing upgrade compatibility against older profiles. Only the v1 Practice history field described below is exempt from the migration step.
- Separate files keep user-authored builds isolated from large regenerable replay indexes while allowing independent recovery from `backups/`.

## 2026-12-20 — Optional positions in v1 Practice history

The optional `positions` field in version 1 of `practice_history.snapshot` leaves the SQLite schema and `PRAGMA user_version` unchanged so Companion at `684ba13` can still open the profile. That reader ignores the samples and uses the ordinary timeline. The current reader accepts snapshots with or without samples.

Opening a match or saving the same replay again neither removes nor backfills samples. The old reader omits them when writing a fresh snapshot. If the snapshot is lost or unreadable, rebuilding from the original replay alone cannot recover the samples.

Require the [v1 regression test](../../tests/test_practice_snapshot_compatibility.py) and a round trip in each direction using both actual readers on temporary profiles. Verify unchanged SQLite schemas and versions, original replay bytes, winner and both timelines. Confirm that samples survive reopening and duplicate saves, and that a fresh copy without them remains readable. Required fields, new snapshot versions and all other payload changes still require migrations.
