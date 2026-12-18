# Split local SQLite stores with manual versioned migrations

Profile state is split across three independent local SQLite files—`library.sqlite` (Personal Library), `discover/races.sqlite` (Replay Index), and legacy `discover/catalog.sqlite`—each tracking its own integer `PRAGMA user_version` independently of app releases. Schema upgrades run through `companion/migrations.py`, which takes a write reservation, creates a verified SQLite backup copy, and executes a tuple of explicit SQL/Python migration steps inside one transaction instead of relying on an ORM migration tool or a single monolithic database.

## Consequences

- Any change to stored schemas or JSON payload shapes requires appending a migration callable and testing upgrade compatibility against older profiles.
- Separate files keep user-authored builds isolated from large regenerable replay indexes while allowing independent recovery from `backups/`.
