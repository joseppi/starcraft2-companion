# Single-process Qt desktop app with in-process Service

SC2 Companion runs as a single Windows desktop process where the Qt UI calls `Service` directly in-process and the timeline paint loop never issues HTTP requests. An optional loopback FastAPI server shares that same reentrant-locked `Service` instance alongside the SC2 poller thread, eliminating hosted backends, separate worker services, and IPC serialization overhead on UI reads.

## Consequences

- UI, polling, and loopback API handlers must synchronize mutations through `Service`'s reentrant lock.
- Blocking work (replay parsing, map downloads, loading-screen OCR, bot trials) must run on worker threads or subprocesses and check selection tokens before updating Qt state.
