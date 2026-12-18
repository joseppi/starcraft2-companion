import math
from dataclasses import dataclass, field
from threading import Event, Thread
from time import perf_counter as monotonic

import httpx

from .maps import DEFAULT, Match, Preparation, playing_pair


def macro_window(sample, cutoff, interval, duration):
    """Use confirmed SC2 timestamps for both edges, including after a missed poll."""
    if sample < cutoff:
        return None
    cycle, age = divmod(sample - cutoff, interval)
    return int(cycle) if age < duration else None


@dataclass
class Clock:
    base: float = 0
    anchor: float = 0
    sample: float = -1
    changed: float = 0
    status: str = "Waiting for SC2"
    manual: bool = False
    hidden: bool = False
    fractional: bool = False
    rollback: float | None = None
    match: Match | None = None
    preparation: Preparation = field(default_factory=Preparation)
    loading_screen_at: float | None = None

    def elapsed(self, now):
        delta = max(now - self.anchor, 0)
        if self.manual:
            return self.base + (delta if self.status == "Running" else 0)
        if self.status != "In game" or self.rollback is not None:
            return self.base
        # Do not let a paused whole-second sample trigger the following cue or cutoff.
        horizon = 0.30 if self.fractional else 0.999
        return max(self.base, self.sample + min(delta, horizon))

    def toggle(self, now):
        if not self.manual:
            self.manual = True
            self.base = 0
            self.hidden = False
            self.status = "Ready"
        self.base = self.elapsed(now)
        self.anchor = now
        self.status = "Paused" if self.status == "Running" else "Running"

    def update(self, game, ui, now, *, sampled=None):
        self.loading_screen_at = None
        if self.manual:
            return
        t = game.get("displayTime")
        players = game.get("players")
        if (
            type(t) not in (int, float)
            or not 0 <= t < 86400
            or not math.isfinite(t)
            or not isinstance(ui.get("activeScreens"), list)
            or not isinstance(players, list)
            or not all(isinstance(p, dict) for p in players)
            or type(game.get("isReplay")) is not bool
        ):
            self.fail(now)
            return
        ended = all(
            str(p.get("result", "")).lower() in {"victory", "defeat", "tie", "win", "loss"}
            for p in players
        )
        screens = ui["activeScreens"]
        exited = any(
            str(screen).startswith(("ScreenScore/", "ScreenBackgroundSC2/")) for screen in screens
        )
        loading = any(str(screen).split("/")[0] == "ScreenLoading" for screen in screens)
        if game["isReplay"]:
            self.match = None
        elif loading or (not screens and not t and len(players) == 2 and not ended):
            if not self.match or not self.match.loading:
                self.match = Match()
            self.match.last_loading = now
            # A zero clock alone can mean the first in-game frame. Only a fresh,
            # explicit loading screen allows a title capture, even with late races.
            if (
                loading
                and not t
                and len(screens) == 1
                and (not players or (playing_pair(players) and not ended))
            ):
                self.loading_screen_at = now
            # /game can still describe the previous game when /ui first changes.
            if not t and not ended:
                self.match.observe_players(players, self.preparation.race)
        elif exited or not players or ended or (screens and self.match and self.match.loading):
            # /ui may clear the loading screen before /game publishes the players.
            between_reports = (
                not screens
                and not players
                and self.match
                and self.match.loading
                and now - self.match.last_loading < 5
            )
            if not between_reports:
                self.match = None
        if game["isReplay"] or not players or ended or screens or not t:
            self.base = self.elapsed(now)
            self.rollback = None
            if game["isReplay"] or not players or ended or exited or loading or not t:
                self.base = 0
                self.sample = -1
                self.fractional = False
            self.status = "Replay" if game.get("isReplay") else "Menu / loading"
            return
        if 0 < t < self.sample:
            # One out-of-order response must not replay a cue. Confirm a rewind
            # with a second low sample, or an explicit zero/loading transition.
            if self.rollback is None or t < self.rollback:
                self.base = self.elapsed(now)
                self.rollback = t
                return
            self.fractional = False
            self.match = None
        if not self.match:
            self.match = Match()
        if self.match.loading or self.match.awaiting_players:
            self.match.observe_players(players, self.preparation.race)
            # Only a running 1v1 consumes a plan. The loading event can be
            # skipped entirely, or it can precede a cancelled connection.
            if playing_pair(players) and self.match.override is None:
                self.match.override = self.preparation.next_game
                self.preparation.next_game = None
            self.match.awaiting_players = t <= 5 and (
                len(players) < 2
                or (
                    len(players) == 2
                    and not self.match.manual_group
                    and self.match.group == DEFAULT
                    and not all(p.get("race") for p in players)
                )
            )
        self.match.loading = False
        self.rollback = None
        if self.sample == t:
            if self.status != "In game" or now - self.changed >= (0.5 if self.fractional else 1.1):
                self.base = self.elapsed(now)
                self.status = "Game paused"
            return
        self.fractional = self.fractional or not float(t).is_integer()
        # Absorb sub-poll jitter without rewinding a cue. A restart can jump back.
        self.base = max(t, self.elapsed(now)) if t > self.sample >= 0 else t
        self.sample = t
        # /ui may finish much later than /game. Freeze against the current
        # displayed time above, but interpolate from the actual clock observation.
        self.changed = self.anchor = now if sampled is None else sampled
        self.status = "In game"

    def fail(self, now):
        self.loading_screen_at = None
        if not self.manual:
            if self.match and self.match.loading and now - self.match.last_loading > 5:
                self.match = None
            self.rollback = None
            self.base = self.elapsed(now)
            self.status = "SC2 disconnected" if self.sample >= 0 else "Waiting for SC2"


class Poller(Thread):
    def __init__(self, service, url="http://127.0.0.1:6119"):
        super().__init__(daemon=True)
        self.service = service
        self.url = url
        self.stop_event = Event()

    def run(self):
        deadline = 0
        with httpx.Client(timeout=0.55, trust_env=False, base_url=self.url) as client:
            while not self.stop_event.is_set():
                with self.service.lock:
                    clock = self.service.clock
                    idle = (
                        self.service.practice_active
                        or clock.manual
                        or (not self.service.monitoring and not self.service.menu_check.enabled)
                    )
                if idle:
                    deadline = 0
                    self.stop_event.wait(0.25)
                    continue
                start = monotonic()
                if not deadline or start - deadline > 0.1:
                    deadline = start
                delay = 1
                try:
                    game = client.get("/game").raise_for_status().json()
                    sampled = monotonic()
                    ui = client.get("/ui").raise_for_status().json()
                    if not isinstance(game, dict) or not isinstance(ui, dict):
                        raise TypeError()
                    with self.service.lock:
                        if self.accepts(clock):
                            clock.update(game, ui, monotonic(), sampled=sampled)
                            self.service.menu_check.sample(game, ui)
                            if (
                                self.service.picker_enabled
                                or (
                                    self.service.menu_check.enabled
                                    or clock.status in ("In game", "Game paused")
                                )
                                or (
                                    game.get("players")
                                    and not ui.get("activeScreens")
                                    and game.get("displayTime") == 0
                                )
                            ):
                                delay = 0.25
                except (httpx.HTTPError, ValueError, TypeError):
                    with self.service.lock:
                        if self.accepts(clock):
                            if clock.status in ("In game", "Game paused"):
                                delay = 0.25
                            clock.fail(monotonic())
                            self.service.menu_check.disconnected()
                # Keep the 4 Hz sampling phase stable despite scheduler jitter.
                deadline += delay
                self.stop_event.wait(max(0.03, deadline - monotonic()))

    def accepts(self, clock):
        # A local practice game can start while an HTTP poll is in flight.
        return (
            self.service.clock is clock
            and not self.service.practice_active
            and not self.stop_event.is_set()
        )
