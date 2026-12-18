"""Wall-clock pacing for opted-in practice. Progress still comes exclusively from SC2."""

from threading import Event, Lock
from time import perf_counter as now
from time import sleep

from companion.planning.spec import LOOPS


class Simulation:
    """One scheduling decision per observed frame. Only the worker issues steps."""

    def __init__(self, enabled, rate=1.0):
        self.enabled = enabled
        self._lock = Lock()
        self._running = Event()
        self.rate = rate
        self.reset()

    @property
    def rate(self):
        with self._lock:
            return self._rate

    @rate.setter
    def rate(self, value):
        if type(value) not in (int, float) or value not in (0.5, 0.75, 1.0):
            raise ValueError("Choose 0.5, 0.75 or 1.0 for the simulation rate.")
        with self._lock:
            self._rate = value
            self._due = None

    @property
    def paused(self):
        return not self._running.is_set()

    def reset(self):
        with self._lock:
            self._due = None
            self._running.set()

    def pause(self):
        if not self.enabled:
            return False
        with self._lock:
            self._running.clear()
            self._due = None
        return True

    def resume(self):
        if not self.paused:
            return False
        self.reset()
        return True

    def wait(self, stopped, retry=None):
        """Keep observing during a pause, without banking any elapsed wall time."""
        if stopped.is_set() or (retry and retry.is_set()):
            return False
        with self._lock:
            if self._running.is_set():
                period = 1 / (LOOPS * self._rate)
                if self._due is None:
                    self._due = now() + period
                due = self._due
            else:
                due = None
        if due is None:
            self._running.wait(0.05)
            return False
        # Python 3.12 sleep uses a high resolution timer on Windows. Event.wait
        # alone can overshoot a 44.6 ms deadline by a full scheduler tick.
        delay = due - now()
        if delay > 0:
            sleep(delay)
        with self._lock:
            if self._due != due or stopped.is_set() or (retry and retry.is_set()):
                return False
            t = now()
            # Absorb small wakeup jitter. Rebase after stalls to avoid a burst.
            self._due = (due if t - due < 0.005 else t) + period
            return True
