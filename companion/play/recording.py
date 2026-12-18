"""Advance an offline two-bot match as soon as both controllers finish each turn."""

from threading import Condition
from time import monotonic

from companion.opponents.controller import PLAY_STEP

from .client import sc


class UnstableJoin(RuntimeError):
    """A mismatch before the first order can make the saved replay stall in SC2."""


def start_clock(games, pool):
    """Check the join and a full aligned turn before handing either bot its slot."""

    def clock(game, count):
        if count:
            game._exchange("step", {"count": count})
        response = game.observe()
        obs = response.observation
        if (
            game.status != sc.in_game
            or response.player_result
            or obs.player_common.player_id != game.player
            or not obs.HasField("game_loop")
        ):
            raise RuntimeError("SC2 did not confirm both starting players.")
        return obs.game_loop

    # Isolate SC2's extra startup loops in a single tick, then verify one
    # normal bot turn. A mismatched first tick can break native playback.
    previous = None
    for count in (0, 1, PLAY_STEP):
        left, right = pool.map(clock, games, (count, count))
        if left != right:
            raise UnstableJoin("The two SC2 clients started out of sync. Try Record only again.")
        if previous is not None and (
            left <= previous or (count == PLAY_STEP and left - previous != count)
        ):
            raise UnstableJoin("SC2 could not establish a steady recording clock.")
        previous = left
    return RecordingSteps(left)


class RecordingSteps:
    """A two-party rendezvous. Only timing crosses between the private relays."""

    def __init__(self, loop):
        self.loop = loop
        self._turn = Condition()
        self._observed = set()
        self._waiting = False
        self._closed = False

    def observed(self, player, response):
        if response.player_result:
            return
        obs = response.observation
        with self._turn:
            if obs.player_common.player_id != player or obs.game_loop != self.loop:
                raise RuntimeError("The SC2 recording clocks disagree.")
            self._observed.add(player)

    def batch(self, side, step):
        # Hold the endpoint until an agreed step completes. Stop can cancel a
        # lone waiter, but must never send save_replay halfway through a pair.
        with side.access:
            with self._turn:
                if self._closed or side.closing:
                    raise InterruptedError("Recording stopped.")
                if (
                    step.count != PLAY_STEP
                    or side.status != sc.in_game
                    or side.player not in self._observed
                ):
                    raise ValueError("Unexpected recording step.")
                self._observed.remove(side.player)
                loop = self.loop
                if self._waiting:
                    self._waiting = False
                    self.loop += PLAY_STEP
                    self._turn.notify_all()
                else:
                    self._waiting = True
                    if not self._turn.wait_for(
                        lambda: self._closed or self.loop != loop, timeout=60
                    ):
                        self._closed = True
                        raise TimeoutError("A bot stopped advancing the recording.")
                    if self.loop == loop:
                        raise InterruptedError("Recording stopped.")
            reply = side.game._exchange("step", {"count": PLAY_STEP})
            side.last_request = monotonic()
            return reply

    def close(self):
        with self._turn:
            self._closed = True
            self._turn.notify_all()
