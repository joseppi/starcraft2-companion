# Feature research

Answer the player's question first. Identify the action, the observable result, when the data must be available and what would make a solution unacceptable. Keep a local UI fix brief. Spend more time where a new integration or data source determines feasibility.

## Establish the baseline

Trace the user action from the [README](../../../../README.md) and [architecture](../../../../docs/architecture.md) to the owning code, tests and data. Distinguish current behavior, roadmap and requested changes. Check [declared dependencies](../../../../pyproject.toml), [locked versions](../../../../uv.lock), actual imports and tests. A package can be declared without being used. In PowerShell, use `rg`, `uv tree --locked --offline --depth 1` and the locked interpreter's `importlib.metadata` as appropriate.

| Question | Where to start | What to verify |
| --- | --- | --- |
| Can the UI do this locally? | [Practice](../../../../docs/practice.md), [Window](../../../../companion/window.py), [Service](../../../../companion/service.py), PySide6 Essentials and [Qt Test](https://doc.qt.io/qtforpython-6/PySide6/QtTest/QTest.html) | Available modules, layout at different scales, input focus, responsiveness and existing state transitions |
| Which API supplies the signal? | [SC2 poller](../../../../companion/session.py) for local game and UI samples, [Companion API](../../../../docs/api.md) for native clients, direct service calls for the desktop | Required fields, timing, authentication, failure modes and whether an external dependency adds anything |
| Is the answer in a replay? | [Replays](../../../../docs/replays.md), [importer](../../../../companion/imports.py), [tracker](../../../../companion/producer_replay.py), [sc2reader](https://pypi.org/project/sc2reader/) and mpyq | Use [one relevant game](../../../../docs/references.md) if needed. Check build version, missing events and precision. Follow [benchmark criteria](../../../../BENCHMARKS.md) for practice targets |
| Should we integrate another source? | [Discover](../../../../companion/discovery.py), [HTTPX transports](https://www.python-httpx.org/advanced/transports/), existing parsers, caches and provider documentation | Availability, rights, privacy, credentials, rate limits, pricing, timeouts, offline fallback and a mock response |
| Does it change stored data? | [Schema upgrades](../../../../docs/architecture.md#schema-upgrades), [migrations](../../../../companion/migrations.py), SQLite, SQLAlchemy and Pydantic | Backup, migration, rollback and a test with an older synthetic profile |

## Compare credible options

- Start with reuse or standard library support. Compare suitable APIs, libraries, tools or a small custom implementation against the same criteria. Separate development tools from dependencies shipped to players.
- For external or uncertain facts, search current primary documentation, release notes, protocol definitions and package sources. Use the versions this checkout targets. Cite the exact source beside the claim. Treat third-party examples as leads and verify them. Keep private data, captures, credentials and replay contents out of searches and uploads.
- Check Windows x64, supported Python and Qt versions, wheels, native dependencies, maintenance, performance, [PyInstaller](https://pyinstaller.org/en/stable/when-things-go-wrong.html), the [bundle](../../../../tools/bundle.py) and [notices](../../../../THIRD_PARTY_NOTICES.md). When a dependency is adopted, keep its declaration, lock and applicable notices consistent. Check [license collection](../../../../tools/notices.py).
- Probe the riskiest assumption with an isolated fixture, mock or read-only sample. Confirm a failure case. Avoid modifying the shared environment just to compare candidates. Report unavailable evidence and its effect on confidence.

## Return a decision

Give the coordinator the recommended approach and why, the strongest alternative and its tradeoff when relevant, supporting source links or code paths, what the probe established, remaining unknowns, affected files and an acceptance test. Distinguish documented, observed and inferred behavior.

For a post-match worker report, check which events the parser exposes for the sample's version. Flag unverified versions. Do not promise live statistics based on replay data. Distinguish missing tracker fields from zero.
