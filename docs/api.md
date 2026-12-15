# Local API

A single embedded FastAPI/Uvicorn server binds to 127.0.0.1 on an ephemeral port listed in `api.port` in the data directory. Native clients under the same Windows account can decrypt `api.token` with Windows DPAPI (CurrentUser) and use `Authorization: Bearer <token>`. Never log the token. Requests with an Origin header are rejected. There is no browser interface.

| Method and path | Payload or result |
| --- | --- |
| POST /imports/spawning-tool | JSON `{"url":"…"}` |
| POST /imports/text | JSON `{"text":"14 0:17 Supply Depot"}` |
| POST /imports/replay | Local bytes as `application/octet-stream` |
| GET /builds, POST /builds | List builds or save one reviewed import object |
| GET, PATCH, DELETE /builds/{id} | Read, update fields or remove |
| POST /builds/{id}/activate | Select and arm |
| GET /session | Current clock, mode and visibility |
| POST /session/control | JSON action `start`, `toggle`, `reset`, `visibility`, `auto` or `disarm` and optional build `id` for start |

Import routes return a list of candidates and perform no writes. The desktop and API use the same locked service. The overlay renders directly from the monotonic clock and precomputed cue positions.

In `GET /session`, `id` identifies the opening driving the current strip. A [map preset](practice.md#game-plan-and-match-selection) or a loading choice can change it for one match. `active` is the Library fallback when all applicable preset lists are empty. `selected` is the opening being previewed. Disabling automatic practice sets `active` to zero.

The session keeps `elapsed` capped at the opening cutoff. During automatic post-opening reminders, `macro_active` is true and `game_time` contains the confirmed SC2 clock in seconds. Otherwise `game_time` is null. `macro_cycle` is the zero-based cycle number during each configured reminder window and null between reminders. `visible` indicates that the strip or reminder is requested after applying visibility settings. The desktop also checks foreground focus before rendering. With macro cycles enabled, status follows the live game or pause state after cutoff.

Requests must use the loopback host and a bounded body with a known length.
The replay limit is 16 MiB. Other requests are capped at 2,000,000 bytes.
An invalid token or host returns HTTP 401. Oversized requests return 413
and validation failures return 422. Treat the bearer token as a secret.

## Read the current session from Python

Run this from the checkout under the same Windows account as the running application.
For a custom profile, set the same `SC2_COMPANION_HOME` in both processes.
The example only reads existing files and prints the clock status.

```python
import os
from pathlib import Path

import httpx

from companion.api import protect

folder = Path(os.getenv("SC2_COMPANION_HOME") or Path(os.environ["LOCALAPPDATA"]) / "SC2 Companion")
port = int((folder / "api.port").read_text())
token = protect((folder / "api.token").read_bytes(), False).decode("ascii")
with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
    session = client.get("/session", headers={"Authorization": f"Bearer {token}"})
    print(session.raise_for_status().json()["status"])
```

Keep the server on loopback. Companion starts and stops it with the desktop process.
If the port or token is unavailable, the desktop can still run a practice session.
