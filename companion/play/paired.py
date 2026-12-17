"""One simulation tick at a time across two independently owned SC2 clients."""

from threading import Barrier, BrokenBarrierError, Event

from companion.opponents.controller import PLAY_STEP
from companion.opponents.tracker import FPS

from .client import sc


class PairedSteps:
    """Share timing only. Each endpoint stays with the thread that already owns it.

    Ares still thinks every PLAY_STEP loops. Its private relay waits here while
    the Play worker meters out single ticks. Both clients must enter SC2's
    blocking RequestStep concurrently. A pause can hold the first barrier
    indefinitely, so session teardown must abort it before waiting on the pool.
    """

    def __init__(self):
        self._barrier = Barrier(2)
        self.ready = Event()
        self._loop = None
        self._fresh = False
        self._stamp = None
        self._misses = 0
        self._started = False

    def close(self):
        self._barrier.abort()

    @staticmethod
    def _clock(player, response):
        obs = response.observation
        if response.player_result or obs.player_common.player_id != player:
            raise RuntimeError("SC2 did not return the opponent's own observation.")
        return obs.game_loop

    def settle(self, bot):
        """Check each join tick before the bot receives a slot or issues orders."""
        self._loop = self._clock(bot.player, bot.observe())
        ticks = 0
        while ticks < 2 or self._loop < PLAY_STEP:
            self.ready.set()
            self._tick(bot, relay=True, starting=True)
            ticks += 1
        return self._loop

    def observed(self, player, response):
        self._fresh = False
        if response.player_result:
            return
        loop = self._clock(player, response)
        if self._loop is not None and loop != self._loop:
            raise RuntimeError("The opponent's simulation clock changed unexpectedly.")
        self._loop = loop
        self._fresh = True

    def batch(self, bot, step):
        """Answer one exact Ares request, never passing its count to either game."""
        if not self._fresh or step.count != PLAY_STEP or bot.status != sc.in_game:
            raise ValueError("Unexpected Companion Bot step.")
        self._fresh = False
        self._started = True
        for _ in range(PLAY_STEP):
            self.ready.set()
            result = self._tick(bot, relay=True)
            if bot.status != sc.in_game:
                break
        return result

    def advance(self, human, loop):
        if not self.ready.is_set():
            # Keep polling the human client during startup and long AI turns.
            # Only actual scheduled ticks count against this timeout, never a pause.
            self._misses += 1
            if self._misses > (10 if self._started else 70) * FPS:
                raise TimeoutError("The replay opponent stopped responding. Restart practice.")
            return loop
        self.ready.clear()
        if self._loop != loop:
            self.close()
            raise RuntimeError("The SC2 clocks disagree. Restart practice in real time.")
        self._misses = 0
        self._tick(human, relay=False)
        return self._loop

    def _tick(self, game, *, relay, starting=False):
        try:
            self._barrier.wait(timeout=None if relay else 10)
            result = game._exchange("step", {"count": 1}) if relay else game._advance_observe()
            step = result.step
            stamp = step.simulation_loop if step.HasField("simulation_loop") else None
            if relay:
                self._stamp = stamp
                if starting:
                    # SC2 can include an extra setup loop on the first step.
                    # Both sides must report the same clock, including this tick.
                    loop = self._clock(game.player, game.observe())
                    if loop != self._loop + 1 and (self._loop, loop) != (0, 2):
                        raise RuntimeError("SC2 did not start in sync. Restart practice.")
                    self._loop = loop
                else:
                    self._loop += 1
            self._barrier.wait(timeout=22)
            if not relay and stamp is not None and self._stamp not in (None, stamp):
                raise RuntimeError("The SC2 clocks disagree. Restart practice in real time.")
            return result
        except BrokenBarrierError:
            if game.cancelled():
                raise InterruptedError("Practice cancelled.") from None
            raise RuntimeError("The two SC2 clients could not advance together.") from None
        except Exception:
            self.close()
            raise


class PairedHuman:
    """Expose just the Play worker interface after replay_match.verify succeeds."""

    def __init__(self, human, steps):
        self._game = human
        self._steps = steps
        self._loop = None
        self.child = human.child
        self.player = human.player
        self.expected_keys = human.expected_keys
        self.request = human.request

    @property
    def status(self):
        return self._game.status

    def observe(self):
        response = self._game.observe()
        if self.status == sc.in_game and not response.player_result:
            loop = response.observation.game_loop
            if self._loop is not None and loop != self._loop:
                raise RuntimeError("The player's simulation clock changed unexpectedly.")
            self._loop = loop
        return response

    def advance_one(self):
        if self._loop is None or self.status != sc.in_game:
            raise RuntimeError("No verified paced practice frame.")
        self._loop = self._steps.advance(self._game, self._loop)
