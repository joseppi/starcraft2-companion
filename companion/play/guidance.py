"""Guided pauses require proof of native input with the simulation frozen."""

from .trainer import MILESTONES, Mode


class Guidance:
    """The UI may request a pause. It never advances SC2 or issues game orders."""

    def __init__(self, simulation):
        self.simulation = simulation
        self.interactive = False
        self.automatic = None
        self._frozen = None
        self._since = 0

    @property
    def paused(self):
        return bool(self.simulation and self.simulation.paused)

    def toggle(self):
        if self.paused:
            return self.resume()
        if self.simulation and self.simulation.enabled:
            self._frozen = None
            return self.simulation.pause()
        return False

    def resume(self):
        self.automatic = None
        self._frozen = None
        return bool(self.simulation and self.simulation.resume())

    def release(self):
        if self.automatic:
            self.resume()

    def update(self, attempt, now, visible):
        if not self.simulation or not self.simulation.enabled:
            return
        if not visible or not attempt or attempt.mode != Mode.GUIDED or not attempt.data:
            self.release()
            self._frozen = None
            return
        if self.paused:
            present = (attempt.actual.keys() | attempt.pending.keys()) & MILESTONES.keys()
            # Take the baseline *after* stopping. A late observation from a tick
            # already in flight cannot be taken as evidence of frozen input.
            if self._frozen and self._frozen[0] == attempt.loop and present - self._frozen[1]:
                self.interactive = True
            self._frozen = (attempt.loop, present)
            if self.automatic:
                if self.automatic != attempt.holding or attempt.data.disrupted:
                    self.resume()
                elif now - self._since >= 15:
                    # Fail open on lost input support. Never trap a player.
                    self.interactive = False
                    self.resume()
            return
        self._frozen = None
        if self.interactive and attempt.pause_due() and self.simulation.pause():
            self.automatic = attempt.holding
            attempt.pauses.add(self.automatic)
            self._since = now
