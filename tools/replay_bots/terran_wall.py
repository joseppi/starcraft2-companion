"""Observed threats and Depot orders for the optional private wall experiments."""

from math import dist, isclose, isfinite

from companion.opponents.tracker import FPS


class RampWall:
    """Keep the main ramp closed briefly after losing sight of a ground attack."""

    def __init__(self, ramp):
        self.sites = ramp.corner_depots if ramp and len(ramp.corner_depots) == 2 else ()
        self.wall_tags = set()
        self.last_threat = None
        self.pending = {}

    def corners(self, depots):
        # A slope edge can differ from the buildable lip by one diagonal tile.
        # Prefer an exact match and never guess between equally close Depots.
        tags = set()
        for site in self.sites:
            nearest = sorted((dist(d.position, site), d.tag) for d in depots)
            if not nearest or nearest[0][0] > 1.5:
                continue
            if len(nearest) == 1 or not isclose(nearest[0][0], nearest[1][0]):
                tags.add(nearest[0][1])
        return tags

    def threatens(self, enemy):
        return (
            enemy.is_visible
            and not enemy.is_memory
            and not enemy.is_snapshot
            and not enemy.is_blip
            and enemy.can_be_attacked
            and not enemy.is_hallucination
            and not enemy.is_flying
            and not enemy.is_structure
            and (enemy.can_attack_ground or enemy.type_id.name == "BANELING")
            and any(dist(enemy.position, site) <= 12 for site in self.sites)
        )

    def orders(self, loop, depots, enemies):
        depots = {
            d.tag: d for d in depots if d.type_id.name in {"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED"}
        }
        self.wall_tags = self.corners(depots.values())
        if self.sites and any(self.threatens(enemy) for enemy in enemies):
            self.last_threat = loop
        close = self.last_threat is not None and loop - self.last_threat < round(4 * FPS)
        orders = []
        pending = {}
        for depot in depots.values():
            if not depot.is_ready:
                continue
            raise_depot = close and depot.tag in self.wall_tags
            if (depot.type_id.name == "SUPPLYDEPOT") == raise_depot:
                continue
            # A unit on the footprint can block a raise. Retry by game time,
            # never once per observation. A change of intent can act at once.
            previous = self.pending.get(depot.tag)
            if previous and previous[0] == raise_depot and loop < previous[1]:
                pending[depot.tag] = previous
                continue
            if depot.is_idle and not depot.is_transforming:
                orders.append((depot, raise_depot))
                pending[depot.tag] = (raise_depot, loop + round(FPS))
        self.pending = pending
        return orders


class NaturalWall(RampWall):
    """Control one observed Depot at the natural, without assuming the route is sealed."""

    def __init__(self, own_natural, enemy_natural, *, emit=None):
        super().__init__(None)
        self.emit = emit
        self.observed = (None, None, None)
        self.approach = None
        if own_natural is None or enemy_natural is None:
            return
        if len(own_natural) != 2 or len(enemy_natural) != 2:
            return
        length = dist(own_natural, enemy_natural)
        if length > 0 and isfinite(length):
            self.approach = tuple(
                a + 12 * (b - a) / length for a, b in zip(own_natural, enemy_natural, strict=True)
            )

    def corners(self, depots):
        candidates = [
            d
            for d in depots
            if self.approach is not None and d.is_ready and dist(d.position, self.approach) <= 6
        ]
        if len(candidates) == 1:
            depot = candidates[0]
            tag = depot.tag
            site = tuple(depot.position)
            raised = depot.type_id.name == "SUPPLYDEPOT"
        else:
            tag = site = raised = None
        if (tag, site) != self.observed[:2]:
            # A replacement must earn its own hold from current observations.
            self.last_threat = None
        self.sites = (site,) if site is not None else ()
        if (tag, site, raised) != self.observed:
            self.observed = (tag, site, raised)
            if self.emit is not None:
                self.emit("natural_wall", tag=tag, site=site, raised=raised)
        return {tag} if tag is not None else set()
