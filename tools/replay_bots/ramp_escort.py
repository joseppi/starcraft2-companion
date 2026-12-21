"""Private trial for a closer escort behind the first Banelings at a raised ramp."""

from itertools import pairwise
from math import dist, isfinite

from companion.opponents.terrain import cells
from companion.opponents.tracker import FPS
from tools.replay_bots.ling_bane import LingBaneAllIn
from tools.replay_bots.zerg_squads import RADIUS


class RampEscort(LingBaneAllIn):
    """Private raised-ramp trial. Follow the morphs and use a witnessed opening."""

    def launch(self, now, group, reason, *, via=None):
        self.gap = None
        super().launch(now, group, reason, via=via)

    def breach(self, now, group, destination, nearby, depot):
        banes = [u for u in group if u.type_id.name == "BANELING"]
        site = depot.position
        if banes and any(dist(u.position, site) <= 12 for u in banes):
            rear = max(group, key=lambda u: dist(u.position, site)).position
            if self.breaching_since is None:
                self.leading_since = None
                self.breaching_since = now
                self.hold = rear
                self.motion.emit("squad", phase="breach", target=depot.tag)
            # Tighten in steps behind the slowest Bane. Keep the existing
            # hold when the next point is unsafe or unreachable.
            last = max(banes, key=lambda u: dist(u.position, site)).position
            gap = max(RADIUS, dist(last, site) + 1.5)
            if self.hold is not None and gap + 1 < dist(self.hold, site):
                point = self.escort_point(rear, last, site, gap)
                if point is not None:
                    self.hold = point
                    self.motion.emit(
                        "squad",
                        phase="escort_step",
                        point=tuple(map(float, point)),
                        gap=round(dist(point, site), 2),
                        lead=round(dist(last, site), 2),
                    )
        super().breach(now, group, destination, nearby, depot)

    def escort_point(self, rear, last, site, gap):
        point = site.towards(rear, gap)
        if self.safe(point):
            path = self.path(rear, point)
            if (
                path
                and dist(path[-1], point) <= 2
                and all(self.safe(p) and dist(p, site) >= gap - 1e-6 for p in path)
            ):
                return point
        # The straight line can cross a cliff. Follow the trailing Bane's
        # lane, stopping short of its position and before the first danger.
        path = self.path(rear, last)
        if not path or dist(path[-1], last) > 2:
            return None
        best = None
        distance = dist(self.hold, site) - 1
        for tile in path:
            if not self.safe(tile) or dist(tile, site) < gap:
                break
            if dist(tile, site) < distance:
                best = tile
                distance = dist(tile, site)
        return best

    def blocked_gap(self, now, front, site, main, nearby):
        if now - self.breaching_since >= 6 * FPS:
            return "timeout"
        if not self.ai.is_visible(site):
            return "fog"
        if not self.ai.in_pathing_grid(site):
            return "blocked"
        if any(e.type_id.name == "SUPPLYDEPOT" and dist(e.position, site) < 2 for e in nearby):
            return "replaced"
        if dist(front, site) > 1 and not self.path(front, site):
            return "approach"
        return self.blocked_exit(site, main, nearby)

    def blocked_exit(self, site, main, nearby):
        """Check the path from the old Depot into the main against current vision."""
        # Ares can still have the destroyed footprint in its ground grid.
        # Its pathfinder also snaps blocked endpoints to nearby tiles.
        mediator = self.ai.mediator
        grid = mediator.get_ground_grid
        start = tuple(map(round, site))
        goal = site.towards(main, 3)
        end = tuple(map(round, goal))
        if not isfinite(grid[end]):
            return "exit"
        if not isfinite(grid[start]):
            return "refresh"
        path = mediator.find_raw_path(start=site, target=goal, grid=grid, sensitivity=1)
        if not path or len(path) > 5 or tuple(path[-1]) != end:
            return "exit"
        if any(dist(a, b) > 1.5 for a, b in pairwise([start, *path])):
            return "exit"

        # The cached route can reopen while the live exit is closing.
        for point in path:
            if not self.ai.is_visible(point):
                return "fog"
            if not self.ai.in_pathing_grid(point):
                return "blocked"
        exit_tiles = set(path)
        for enemy in nearby:
            if enemy.type_id.name == "SUPPLYDEPOT" and exit_tiles.intersection(
                cells(enemy.position, 2)
            ):
                return "replaced"
        return None

    def observe_deaths(self, dead):
        if self.wall and self.wall.tag in dead and self.breaching_since is not None:
            self.gap = self.wall
            self.refresh_until = None
        super().observe_deaths(dead)

    def order_attack(self, now, group, destination, nearby):
        if self.gap is not None:
            site = self.gap.position
            main = self.motion.target
            if dist(self.anchor, main) + 1 < dist(site, main):
                self.motion.emit("squad", phase="breach_crossed", target=self.gap.tag)
                self.gap = None
                self.breaching_since = None
            else:
                # The other ramp Depot may still be up. Check both sides
                # of the destroyed footprint before disregarding it.
                front = min(group, key=lambda u: dist(u.position, site)).position
                reason = self.blocked_gap(now, front, site, main, nearby)
                if reason == "refresh":
                    if self.refresh_until is None:
                        # Give the ground grid one refresh cycle. Keep the
                        # original breach deadline and never order a blind rush.
                        self.refresh_until = now + 36
                        self.motion.emit("squad", phase="breach_wait", target=self.gap.tag)
                    if now < self.refresh_until:
                        return
                if reason:
                    self.motion.emit(
                        "squad",
                        phase="breach_blocked",
                        reason=reason,
                        front=round(dist(front, site), 2),
                        defenders=sorted(e.type_id.name for e in nearby if e.can_attack_ground),
                    )
                    self.gap = None
                    self.withdraw(now, group, self.anchor, nearby, False, "wall_held")
                    return
                if self.hold is not None:
                    self.motion.emit("squad", phase="breach_open", target=self.gap.tag)
                    self.hold = None
                for u in group:
                    self.motion.send(u, "attack", main)
                return
        super().order_attack(now, group, destination, nearby)
