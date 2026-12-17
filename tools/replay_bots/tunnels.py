"""Spend on verified forward Nydus exits under our own vision only."""

from collections import Counter, deque
from math import dist

from companion.opponents.tracker import FPS
from tools.replay_bots.continuity import reserved_tags


def boarding_party(units, network, requested):
    """Use a small available group near the entrance, never the first attack."""
    wanted = Counter(requested)
    crew = set()
    for unit in sorted(units, key=lambda u: dist(u.position, network.position)):
        kind = unit.type_id.name
        if wanted[kind] and dist(unit.position, network.position) <= 48:
            wanted[kind] -= 1
            crew.add(unit.tag)
            if len(crew) >= 12:
                break
    return crew


def destination(force, zone):
    home, enemy = force.motion.home, force.motion.target
    if zone == "natural":
        return force.ai.mediator.get_enemy_nat.towards(home, 8)
    if zone == "main":
        return force.ai.mediator.get_primary_nydus_enemy_main or enemy.towards(home, 10)
    if zone != "front":
        dx, dy = enemy[0] - home[0], enemy[1] - home[1]
        side = 1 if zone.endswith("left") else -1
        # A flank on the old map may be a cliff here. Choose a nearby
        # area from the map's static terrain. Placement still needs vision.
        widths = (0.38, 0.32, 0.26, 0.2) if zone.startswith("wide_") else (0.2, 0.16, 0.12)
        for width in widths:
            for along in (0.60, 0.68, 0.52, 0.74):
                aim = home.offset((along * dx - width * dy * side, along * dy + width * dx * side))
                if force.ai.in_map_bounds(aim) and force.ai.in_placement_grid(aim):
                    return aim
    return home.towards(enemy, 0.62 * dist(home, enemy))


async def visible_site(ai, kind, center):
    # Even the placement query must not be used to scout the fog.
    candidates = []
    for radius in (0, 3, 6, 9):
        for dx, dy in ((0, 1), (0, -1), (-1, 0), (1, 0), (1, 1), (-1, -1), (-1, 1), (1, -1)):
            point = center.rounded.offset((radius * dx + 0.5, radius * dy + 0.5))
            if ai.in_map_bounds(point) and ai.is_visible(point) and ai.in_pathing_grid(point):
                candidates.append(point)
            if not radius:
                break
    if not candidates:
        return None
    legal = await ai.can_place(kind, candidates)
    sites = [p for p, ok in zip(candidates, legal, strict=True) if ok]
    threats = [
        u
        for u in (*ai.enemy_units, *ai.enemy_structures)
        if u.is_visible and u.is_ready and u.can_attack_ground and not u.is_hallucination
    ]

    def clearance(point):
        margin = min((dist(point, u.position) - u.ground_range for u in threats), default=6)
        return min(margin, 6)

    # Keep the attack even when all sites are exposed. A worm cannot
    # unload until it finishes emerging, so prefer a nearby safer tile.
    return max(sites, key=clearance, default=None)


class Tunnels:
    """One shared cargo space. Resolve a trip or evacuate before the next one."""

    def __init__(self, orders):
        self.orders = deque(orders)
        self.scout = None
        self.site = None
        self.worm = None
        self.issued = None
        self.retry = 0
        self.riders = set()
        self.aboard = set()
        self.delivered = set()
        self.evacuating = False
        self.clear_at = 0

    @property
    def held(self):
        return self.riders | ({self.scout} if self.scout else set())

    def finish(self, ai, reason):
        ai.event(
            "tunnel_end",
            at=self.orders[0][0],
            reason=reason,
            boarded=len(self.aboard),
            delivered=len(self.delivered),
        )
        self.orders.popleft()
        self.scout = self.worm = self.site = self.issued = None
        self.aboard.clear()
        self.delivered.clear()
        self.riders.clear()
        self.evacuating = True
        self.clear_at = ai.state.game_loop + round(5 * FPS)

    def spotter(self, force, point):
        ai = force.ai
        if ai.is_visible(point):
            return
        if self.scout is None:
            busy = force.committed | force.drops.held | ai.replay_production.reserved_tags
            choices = [
                u
                for u in ai.units.ready
                if u.type_id.name in {"OVERLORD", "OVERSEER"}
                and u.tag not in busy
                and not u.is_hallucination
                and (u.type_id.name == "OVERSEER" or ai.supply_left > 8)
            ]
            if not choices:
                return
            self.scout = min(choices, key=lambda u: dist(u.position, point)).tag
            ai.event("tunnel_scout", actor=self.scout, target=point)
        if scout := ai.unit_tag_dict.get(self.scout):
            force.motion.send(scout, "move", point)

    async def update(self, force, loop):
        if loop < self.retry:
            return
        ai = force.ai
        networks = [u for u in ai.structures.ready if u.type_id.name == "NYDUSNETWORK"]
        worms = [u for u in ai.structures if u.type_id.name == "NYDUSCANAL"]
        if self.evacuating:
            # Orders in flight can load even after losing the exit. Never
            # carry those troops into the next, unrelated operation.
            for u in [*networks, *worms]:
                if u.is_ready and u.passengers_tags:
                    await ai.unload_container(u.tag)
                    return
            if loop < self.clear_at:
                return
            self.evacuating = False
        if not self.orders:
            return
        start, zone, wanted = self.orders[0]
        clock = force.director.clock
        if self.issued is None:
            if clock > start + 40 * FPS:
                self.finish(ai, "missed")
                return
            if clock < start - 24 * FPS or force.director.recovering or not networks:
                return
            point = destination(force, zone)
            if wanted:
                self.spotter(force, point)
            if clock < start:
                return
            from sc2.ids.ability_id import AbilityId as A
            from sc2.ids.unit_typeid import UnitTypeId as U

            self.retry = loop + round(2 * FPS)
            for network in networks:
                if (
                    network.tag not in ai.unit_tags_received_action
                    and A.BUILD_NYDUSWORM in network.abilities
                    and ai.can_afford(U.NYDUSCANAL)
                ):
                    site = await visible_site(ai, U.NYDUSCANAL, point)
                    if site is not None and network(A.BUILD_NYDUSWORM, site, subtract_cost=True):
                        self.issued, self.site = loop, site
                        ai.event("tunnel_start", at=start, zone=zone, target=site)
                    return
            return
        worm = next((w for w in worms if dist(w.position, self.site) <= 1.5), None)
        age = loop - self.issued
        if not worm:
            if self.worm or age > 5 * FPS:
                self.finish(ai, "lost")
            return
        if not self.worm:
            self.worm = worm.tag
            self.scout = None
        if not worm.is_ready:
            if age > 25 * FPS:
                self.finish(ai, "incomplete")
            return
        if not self.riders and networks and wanted:
            busy = (
                force.motion.picked | force.committed | force.drops.held | reserved_tags(ai.combat)
            )
            busy |= ai.replay_production.reserved_tags
            pool = [u for u in ai.units.ready if u.tag not in busy and not u.is_hallucination]
            self.riders = boarding_party(pool, networks[0], wanted)
        self.aboard.update(self.riders & worm.passengers_tags)
        if worm.passengers_tags:
            await ai.unload_container(worm.tag, replay_trip=True)
        for tag in self.riders - self.aboard:
            unit = ai.unit_tag_dict.get(tag)
            if (
                networks
                and unit
                and age < 32 * FPS
                and tag not in ai.unit_tags_received_action
                and unit.order_target != networks[0].tag
            ):
                unit.smart(networks[0])
        outside = self.riders & self.aboard & (ai.unit_tag_dict.keys() - worm.passengers_tags)
        arrived = {
            tag for tag in outside if dist(ai.unit_tag_dict[tag].position, worm.position) < 12
        }
        if arrived:
            ai.event("tunnel_delivery", exit=worm.tag, riders=sorted(arrived))
            force.committed.update(arrived)
            self.delivered.update(arrived)
        # Only the first position after unloading can prove the exit.
        self.riders.difference_update(outside)
        if not wanted or (self.aboard and not self.riders) or age > 40 * FPS:
            self.finish(ai, "arrived" if self.delivered else "exit only")
