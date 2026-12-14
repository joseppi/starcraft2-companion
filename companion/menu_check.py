"""One local match's screen transitions and anonymous post-game fields."""

import json
import re
from time import perf_counter as monotonic


class MenuCheck:
    def __init__(self, folder):
        self.file = folder / "menu-check.json"
        self.data = {}
        self.start = None
        self.last = None
        self.previous = None
        self.ending = None
        self.error = False
        try:
            if self.file.is_file() and self.file.stat().st_size < 128_000:
                self.data = json.loads(self.file.read_text(encoding="utf-8-sig"))
                if not isinstance(self.data, dict):
                    self.data = {}
                if self.data.get("status") == "recording":
                    self.finish("complete" if self.data.get("end") else "interrupted")
        except (OSError, ValueError):
            self.error = True

    @property
    def enabled(self):
        return self.data.get("status") in ("armed", "recording") and not self.error

    def save(self):
        try:
            temp = self.file.with_suffix(".tmp")
            temp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            temp.replace(self.file)
        except OSError:
            self.error = True

    def set_enabled(self, enabled):
        self.error = False
        if enabled:
            self.data = {"status": "armed"}
            self.start = self.last = self.previous = self.ending = None
            self.save()
        else:
            self.finish("stopped")

    def finish(self, status="complete"):
        self.data["status"] = status
        self.save()

    def sample(self, game, ui, now=None):
        if not self.enabled:
            return
        now = monotonic() if now is None else now
        screens = ui.get("activeScreens")
        clock = game.get("displayTime")
        players = game.get("players")
        if (
            not isinstance(screens, list)
            or type(clock) not in (int, float)
            or not 0 <= clock < 86400
            or not isinstance(players, list)
            or not all(isinstance(p, dict) for p in players)
        ):
            return
        # Accept UI identifiers only, never raw endpoint payloads or free-form strings.
        names = [
            s for s in screens if isinstance(s, str) and re.fullmatch(r"[a-zA-Z0-9_./-]{1,120}", s)
        ][:12]
        decided = any(
            str(p.get("result", "")).lower() in {"victory", "defeat", "tie", "win", "loss"}
            for p in players
        )
        exiting = (
            not clock or not players or decided or any(s.startswith("ScreenScore") for s in names)
        )
        if game.get("isReplay") is not False or any(s.startswith("ScreenLoading") for s in names):
            if self.start is not None:
                self.finish()
            return
        if exiting or self.ending is not None:
            if self.start is None:
                return
            if self.ending is None:
                self.ending = now
            if not exiting:
                self.finish()
                return
            # /game and /ui can transition on different polls. Follow the score screen
            # briefly so the final results and transition back to the lobby are visible.
            summary = end_fields(game, ui, names)
            end = self.data.setdefault("end", [])
            if not end or summary != end[-1]:
                end.append(summary)
                self.save()
            if now - self.ending >= 10 or len(end) >= 24:
                self.finish()
            return
        if self.start is None:
            if screens:
                # Ignore a stale positive game clock behind the lobby or a replay menu.
                return
            self.start = now
            self.data = {"status": "recording", "samples": 0, "max_gap": 0, "changes": []}
        if self.last is not None:
            self.data["max_gap"] = max(self.data["max_gap"], round(now - self.last, 2))
        self.last = now
        self.data["samples"] += 1
        self.data["last_clock"] = clock
        if names != self.previous:
            self.data["changes"].append(
                {"seconds": round(now - self.start, 2), "game_clock": clock, "screens": names}
            )
            self.previous = names
            self.save()
        elif self.data["samples"] % 40 == 0:
            self.save()
        if now - self.start >= 3600 or len(self.data["changes"]) >= 256:
            self.finish("limit")

    def disconnected(self):
        if self.enabled and self.last is not None and monotonic() - self.last > 12:
            self.finish("disconnected")


def end_fields(game, ui, screens):
    def fields(data):
        return sorted(
            k for k in data if isinstance(k, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,50}", k)
        )[:48]

    def value(p, key, known):
        v = str(p.get(key, "")).lower()
        return v if v in known else "unknown"

    return {
        "game_clock": game["displayTime"],
        "screens": screens,
        "game_fields": fields(game),
        "ui_fields": fields(ui),
        "player_fields": sorted({k for p in game["players"] for k in fields(p)})[:48],
        "players": [
            {
                "type": value(p, "type", {"user", "computer", "human"}),
                "race": value(p, "race", {"terr", "prot", "terran", "protoss", "zerg", "random"}),
                "result": value(
                    p, "result", {"win", "loss", "victory", "defeat", "tie", "undecided"}
                ),
            }
            for p in game["players"][:16]
        ],
    }
