# Local API

A single embedded FastAPI/Uvicorn server binds to 127.0.0.1 on an ephemeral port listed in `api.port` in the data directory. Native clients under the same Windows account can decrypt `api.token` with Windows DPAPI (CurrentUser) and use `Authorization: Bearer <token>`. Never log the token. Requests with an Origin header are rejected. There is no browser interface.

| Method and path | Payload or result |
| --- | --- |
| POST /imports/replay | Original local replay bytes as `application/octet-stream` |
| GET /builds, POST /builds | List practice builds or save a verified replay candidate |
| GET, PATCH, DELETE /builds/{id} | Read, edit or remove a practice build |
| POST /builds/{id}/activate | Select and arm |
| GET /session | Current clock, mode and visibility |
| POST /session/control | JSON action `start`, `toggle`, `reset`, `visibility`, `auto` or `disarm` and optional build `id` for start |

`POST /imports/replay` accepts Faster Legacy of the Void 1v1 matches with two opposing players and exactly 12 verified starting workers each. It returns Terran practice candidates with recorded player IDs. The desktop can also show the opponent’s opening, including matches without Terran. The API can cache the replay and map digests. Previewing a replay leaves the practice library and active selection unchanged.

Send one returned candidate to `POST /builds` during the same app session. You can change `name`, `favorite` and `cutoff` before saving. For cue edits, use `PATCH /builds/{id}` after saving. The server keeps fingerprints for the last 64 candidates in memory. An expired or altered candidate returns HTTP 422. Import the original again to refresh it.

Saving through the API creates a practice build and leaves the current selection and Game Plan unchanged. Use **Save replay** in the desktop app to retain the original replay file. Previously saved builds, including old sheets, remain editable. PATCH preserves their source, replay digest, team, recorded history and planner data.

`POST /imports/text` and `POST /imports/spawning-tool` are retired and return HTTP 410.

In `GET /session`, `id` identifies the practice build driving the strip. A saved replay opening sets `id` to zero and includes an `opening` string containing the replay digest and participant ID. [Game Plan](practice.md#game-plan-and-match-selection) or a loading choice can change the target for one match. `active` is the fallback practice build for Terran when the applicable lists are empty. `selected` is the practice build being previewed. Disabling automatic practice sets `active` to zero.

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
