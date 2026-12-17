"""Recreate corroborated transport attacks on the current map, under our own vision."""

from collections import Counter, deque
from dataclasses import dataclass, field
from math import dist

from companion.opponents.continuation import TRANSPORT
from companion.opponents.tracker import FPS


def select_cargo(group, carrier, wanted, home):
    """The recorded selection can exceed capacity or contain unavailable units."""
    ground = [u for u in group if u.type_id.name in wanted and u.cargo_size > 0]
    ships = [
        u for u in group if u.type_id.name == carrier and u.cargo_left and not u.passengers_tags
    ]
    if not ground or not ships:
        return None
    ship = min(ships, key=lambda u: dist(home, u.position))
    space = ship.cargo_left
    remaining = Counter(wanted)
    crew = set()
    for unit in sorted(ground, key=lambda u: dist(u.position, ship.position)):
        name = unit.type_id.name
        if remaining[name] and unit.cargo_size <= space:
            crew.add(unit.tag)
            space -= unit.cargo_size
            remaining[name] -= 1
    return (ship.tag, crew) if crew else None


@dataclass
class Flight:
    tag: int
    riders: set[int]
    start: int
    zone: str = "flank"
    embarked: set[int] = field(default_factory=set)
    via: tuple | None = None
    landing: tuple | None = None
    next_unload: int = 0

    async def advance(self, force, loop, load, unload):
        """Hold actual cargo through transit. Release a lost ship or missed rendezvous."""
        ai, motion = force.ai, force.motion
        ship = ai.unit_tag_dict.get(self.tag)
        if not ship:
            ai.event("drop_lost", ship=self.tag, aboard=len(self.embarked))
            return False
        aboard = ship.passengers_tags
        self.embarked.update(aboard)
        age = loop - self.start
        can_order = ship.tag not in ai.unit_tags_received_action
        if self.landing is None:
            waiting = [
                ai.unit_tag_dict[tag]
                for tag in self.riders - self.embarked
                if tag in ai.unit_tag_dict
            ]
            if waiting and age < 15 * FPS:
                near = min(waiting, key=lambda u: dist(u.position, ship.position))
                if can_order and ship.order_target != near.tag:
                    ship(load, near)
                for unit in waiting:
                    if (
                        unit.tag not in ai.unit_tags_received_action
                        and unit.order_target != self.tag
                    ):
                        unit.smart(ship)
                return True
            if not aboard:
                ai.event("drop_missed", ship=self.tag)
                return False
            self.riders = set(aboard)
            self.via, self.landing = await motion.landing_route(self.zone)
            ai.event("drop_departed", ship=self.tag, aboard=len(aboard), zone=self.zone)
        if not aboard:
            landed = self.embarked & ai.unit_tag_dict.keys()
            force.committed.update(landed)
            ai.event("drop_landed", ship=self.tag, troops=len(landed))
            return False
        if can_order:
            if age >= 100 * FPS and self.landing != motion.home:
                # If an entrance was sealed while travelling, bring any
                # stranded passengers to known ground and unload them there.
                self.via, self.landing = None, motion.home
            if self.via and (dist(ship.position, self.via) < 4 or age > 60 * FPS):
                self.via = None
            close = dist(ship.position, self.landing) < 2.5
            emergency = age >= 85 * FPS or ship.health_percentage < 0.55
            if close or (emergency and ai.in_pathing_grid(ship.position)):
                if loop >= self.next_unload and not ship.is_using_ability(unload):
                    ship(unload, self.landing if close else ship.position)
                    self.next_unload = loop + round(2 * FPS)
            else:
                motion.send(ship, "move", self.via or self.landing)
        return True


class Drops:
    def __init__(self, race, orders):
        self.carrier = TRANSPORT[race]
        self.orders = deque(orders)
        self.active = []
        self.held = set()

    def assign(self, force, loop, *, preparing=False):
        if not self.orders or force.director.recovering:
            return
        start, landing, wanted, zone = self.orders[0]
        if preparing and start >= force.director.cutoff:
            return
        clock = loop if preparing else force.director.clock
        if clock < start:
            return
        if clock > landing + 24 * FPS:
            self.orders.popleft()
            return
        pool = force.army()
        if "QUEEN" in wanted:
            pool.extend(
                u
                for u in force.ai.units.ready
                if u.type_id.name == "QUEEN" and not u.is_hallucination
            )
        busy = (
            force.committed | self.held | force.ai.unit_tags_received_action | force.motion.picked
        )
        if tunnels := getattr(force, "tunnels", None):
            busy.update(tunnels.held)
        selected = select_cargo(
            [u for u in pool if u.tag not in busy], self.carrier, wanted, force.motion.home
        )
        if not selected:
            return
        ship, riders = selected
        self.orders.popleft()
        self.active.append(Flight(ship, riders, loop, zone))
        force.ai.event("drop_assemble", at=start, ship=ship, crew=len(riders))

    async def update(self, force, loop, *, preparing=False):
        if not self.active and not self.orders:
            return
        self.assign(force, loop, preparing=preparing)
        if not self.active:
            return
        from sc2.ids.ability_id import AbilityId as A

        load, unload = {
            "MEDIVAC": (A.LOAD_MEDIVAC, A.UNLOADALLAT_MEDIVAC),
            "WARPPRISM": (A.LOAD_WARPPRISM, A.UNLOADALLAT_WARPPRISM),
            "OVERLORDTRANSPORT": (A.LOAD_OVERLORD, A.UNLOADALLAT_OVERLORD),
        }[self.carrier]
        self.held.clear()
        for flight in self.active.copy():
            if await flight.advance(force, loop, load, unload):
                self.held.add(flight.tag)
                self.held.update(flight.riders)
            else:
                self.active.remove(flight)
