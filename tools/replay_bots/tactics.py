"""One opening-specific move, followed by ordinary local Ares macro and defense."""

from collections import Counter
from math import dist

from ares.behaviors.macro import AutoSupply, BuildWorkers
from ares.consts import UnitRole
from sc2.ids.ability_id import AbilityId as A
from sc2.ids.buff_id import BuffId as B
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from companion.opponents.moves import dispatch_time, gateway_size, hellion_size, objective
from companion.opponents.tracker import ARMY, FPS
from tools.queenbot_combat import GroundApproach, raid_approach, reinforcements
from tools.queenbot_opening import baneling_ability
from tools.replay_bots.committed_swarm import CommittedSwarm, ReinforcementGroup
from tools.replay_bots.continuity import ling_bane_macro, macro_bane, reserved_tags
from tools.replay_bots.field_strategy import ORACLE_GROUND, compatible
from tools.replay_bots.field_wave import FieldWave
from tools.replay_bots.ground_exits import GroundExits
from tools.replay_bots.group_dispatch import GroupDispatch, home_threats
from tools.replay_bots.ling_bane import LingBaneAllIn, committed_build
from tools.replay_bots.ling_roach import eligible as ling_roach_opening
from tools.replay_bots.natural_bust import NaturalBust, natural_wave
from tools.replay_bots.oracle_ground import OracleGround
from tools.replay_bots.pressure import incapacitated, targetable
from tools.replay_bots.ramp_escort import RampEscort
from tools.replay_bots.reviewed_army import stage_immortal
from tools.replay_bots.schedule import (
    base_drop,
    escort_site,
    first_group,
    landing_exits,
    mine_payload,
    only_construction_left,
    raid_ready,
    rally_exit,
    transport_routes,
)
from tools.replay_bots.zerg_squads import (
    GROUND,
    MELEE,
    RADIUS,
    GroundSquad,
    assemble,
    follow_up,
    morph_parents,
)

WORKERS = {U.DRONE, U.SCV, U.PROBE}
SUPPORT = {U.OBSERVER, U.WARPPRISM, U.MEDIVAC, U.RAVEN}
SQUADS = (
    ("blink", {"STALKER"}),
    ("immortal", {"IMMORTAL", "WARPPRISM", "STALKER", "ADEPT", "ZEALOT", "SENTRY"}),
    ("bio", {"MARINE", "MARAUDER", "MEDIVAC"}),
    ("hellions", {"HELLION"}),
    ("gateway", {"STALKER", "ADEPT", "ZEALOT"}),
    ("speed", {"ZERGLING", "BANELING"}),
    ("proxy", {"MARINE", "REAPER", "ZEALOT", "STALKER", "ADEPT", "IMMORTAL"}),
)


class Movement:
    def __init__(
        self,
        ai,
        plan,
        emit,
        *,
        natural_bust=False,
        ramp_escort=False,
        group_strategy=None,
        hold_raid=False,
        opening_only=False,
    ):
        self.ai = ai
        self.emit = emit
        self.zerg = plan["race"] == "Zerg"
        self.opening_only = opening_only or group_strategy == "Pressure"
        self.intent = None if self.opening_only else objective(plan)
        self.move = plan.get("move")
        self.payload = (plan.get("move") or {}).get("payload")
        self.double_drop = self.intent == "bio" and bool(self.payload)
        self.boarding = {}
        self.gateway_size = gateway_size(plan) if self.intent == "gateway" else 0
        self.hellion_size = hellion_size(plan) if self.intent == "hellions" else 0
        self.mine_count = mine_payload(plan, continuation=bool(getattr(ai, "director", None)))
        self.rallied = set()
        if self.intent in {"mutalisk", "roach"}:
            # QueenBot's replay combat adapter has first claim on these.
            self.intent = None
        self.dispatch = dispatch_time(plan)
        self.next = 0
        self.last = {}
        self.started = None
        self.finished = False
        self.picked = set()
        self.pressure = None
        self.drop_phase = "load"
        self.flank = None
        self.drop_site = None
        self.blinked = set()
        self.beams = {}
        self.cloaks = {}
        self.retreat_until = {}
        self.target = ai.enemy_start_locations[0]
        self.home = ai.start_location
        self.adaptive = getattr(ai, "adaptive", None)
        self.ground = GroundApproach()
        self.count = Counter(j["kind"] for j in plan["goals"])
        self.goals = plan["goals"]
        self.attacking = False
        self.next_reserve = 0
        self.cutoff = plan["cutoff"]
        self.training = False
        self.all_in = (
            self.intent == "speed" and not getattr(ai, "director", None) and committed_build(plan)
        )
        self.natural_wave = natural_wave(plan) if natural_bust else None
        self.groups = None
        self.wave = None
        self.group_opening = False
        self.ling_bane_macro = ling_bane_macro(plan, group_strategy)
        self.ground_commitment = False
        self.oracle_ground = None
        self.prism_commitment = False
        self.immortal_staged = False
        self.exits = None
        self.ling_roach = self.opening_only and ling_roach_opening(plan)
        self.committed_swarm = None
        self.reserve_group = None
        if group_strategy is not None:
            if (
                not compatible(plan, group_strategy)
                or self.all_in
                or natural_bust
                or ramp_escort
                or self.adaptive
                or getattr(ai, "director", None)
                or self.intent == "proxy"
            ):
                raise ValueError("Incompatible group dispatch trial.")
            self.wave = FieldWave(ai, emit)
            if self.zerg and group_strategy in {"All-in", "Macro"}:
                self.reserve_group = ReinforcementGroup()
            if plan["race"] == "Protoss" and group_strategy != ORACLE_GROUND:
                self.exits = GroundExits(ai)
            if self.zerg and group_strategy == "All-in":
                self.committed_swarm = CommittedSwarm(plan)
            elif group_strategy == ORACLE_GROUND:
                self.oracle_ground = OracleGround(self, group_strategy)
            elif group_strategy == "All-in":
                # The reviewed Prism variant keeps its original cargo and
                # transport logic. Only this experiment adds a buildup cycle.
                self.prism_commitment = True
                self.dispatch += round(45 * FPS)
            else:
                self.groups = GroupDispatch(self, group_strategy)
                self.group_opening = group_strategy == "Timing" or (
                    group_strategy == "Macro" and hold_raid and self.intent == "hellions"
                )
        elif self.opening_only:
            self.groups = GroupDispatch(self, "Pressure")
        if ramp_escort:
            if not self.all_in or natural_bust or self.adaptive:
                raise ValueError("This Opening cannot run the ramp escort experiment.")
            self.ground_squad = RampEscort(self)
        elif natural_bust:
            if not self.natural_wave or getattr(ai, "director", None) or self.adaptive:
                raise ValueError("This Opening cannot run the natural bust experiment.")
            self.all_in = True
            self.ground_squad = NaturalBust(self, self.natural_wave)
        else:
            squad = LingBaneAllIn if self.all_in else GroundSquad
            self.ground_squad = squad(self) if self.zerg else None
        self.gathering = set()
        self.morph = None

    def speed_group(self, gathered):
        planned = sum(j["count"] for j in self.goals if j["kind"] == "ZERGLING")
        target = self.move["group"] if self.move else min(24, max(6, planned))
        if self.all_in:
            # The recorded six are morph parents, not a limit on the escort.
            return gathered if len(gathered) >= 8 else []
        # A recorded selection sizes the opening. In a committed rush it
        # sets readiness, without leaving the other ready Lings at the rally.
        return assemble(
            gathered,
            target,
            opening=self.committed_swarm is None,
            needs_banes=self.count["BANELING"],
        )

    def send(self, u, action, target, force=False):
        if (
            u.tag in self.ai.unit_tags_received_action
            or (self.zerg and u.is_transforming)
            or ((self.pressure or self.zerg) and incapacitated(u))
        ):
            return False
        key = (action, getattr(target, "tag", target))
        if not force and self.last.get(u.tag) == key and not u.is_idle:
            return False
        if action == "attack":
            ok = u.attack(target)
        elif action == "stop":
            ok = u.stop()
        elif self.zerg or (self.pressure and self.pressure.director.goal is not None):
            # Burny groups GeneralMove orders to the same point. Unit.move
            # uses MOVE_MOVE, which sends a separate order per escort.
            ok = u(A.MOVE, target=target)
        else:
            ok = u.move(target)
        if ok:
            self.last[u.tag] = key
        return bool(ok)

    def troops(self):
        return [u for u in self.ai.units.ready if u.type_id.name in ARMY and not u.is_hallucination]

    def ready(self):
        ai = self.ai
        if ai.state.game_loop < self.dispatch:
            return False
        if self.intent == "speed":
            if self.all_in and ai.state.game_loop >= self.ground_squad.deadline:
                # The six Banes may have been intercepted on the approach.
                return True
            return (
                (
                    not self.count["ZERGLINGMOVEMENTSPEED"]
                    or UpgradeId.ZERGLINGMOVEMENTSPEED in ai.state.upgrades
                )
                and (not self.count["BANELING"] or ai.units(U.BANELING).ready)
                and len(ai.units({U.ZERGLING, U.BANELING}).ready)
                >= min(6, self.count["ZERGLING"] * 2)
            )
        if self.intent == "blink":
            return UpgradeId.BLINKTECH in ai.state.upgrades and len(ai.units(U.STALKER).ready) >= 3
        if self.intent == "immortal":
            if self.payload:
                crew = ai.units(U[self.payload["kind"]]).ready
                return bool(ai.units(U.WARPPRISM).ready) and len(crew) >= self.payload["count"]
            return bool(ai.units(U.IMMORTAL).ready)
        if self.intent == "bio":
            if self.double_drop:
                # The two Medivacs can leave before Stim finishes in transit.
                return (
                    len(ai.units(U.MEDIVAC).ready) >= 2
                    and len(ai.units(U.MARINE).ready) >= self.payload["count"]
                )
            return (
                (not self.count["STIMPACK"] or UpgradeId.STIMPACK in ai.state.upgrades)
                and len(ai.units(U.MEDIVAC).ready) >= min(2, self.count["MEDIVAC"])
                and len(ai.units({U.MARINE, U.MARAUDER}).ready)
                >= min(6, self.count["MARINE"] + self.count["MARAUDER"])
            )
        if self.intent == "drop":
            return bool(ai.units(U.MEDIVAC).ready) and (
                len(ai.units(U.WIDOWMINE).ready) >= self.mine_count
            )
        if self.intent in {"hellions", "gateway"}:
            kinds = dict(SQUADS)[self.intent]
            count = len(ai.units({U[name] for name in kinds}).ready)
            needed = self.hellion_size if self.intent == "hellions" else self.gateway_size
            orders = ai.opening.jobs if self.pressure and self.move else ()
            return raid_ready(count, needed, kinds, orders)
        if self.intent == "oracle":
            return bool(ai.units(U.ORACLE).ready)
        if self.intent == "banshee":
            return bool(ai.units(U.BANSHEE).ready)
        return bool(self.troops())

    def squad(self, rally=None):
        if self.double_drop:
            ships = list(self.ai.units(U.MEDIVAC).ready)[:2]
            marines = list(self.ai.units(U.MARINE).ready)
            crew = []
            for i, ship in enumerate(ships):
                marines.sort(key=lambda u: dist(u.position, ship.position))
                n = (self.payload["count"] + 1 - i) // 2
                for u in marines[:n]:
                    self.boarding[u.tag] = ship.tag
                    crew.append(u)
                del marines[:n]
            return [*ships, *crew]
        if self.payload:
            prism = self.ai.units(U.WARPPRISM).ready.first
            crew = sorted(
                self.ai.units(U[self.payload["kind"]]).ready,
                key=lambda u: dist(u.position, prism.position),
            )
            return [prism, *crew[: self.payload["count"]]]
        kinds = dict(SQUADS).get(self.intent)
        if kinds:
            team = [u for u in self.troops() if u.type_id.name in kinds]
            if self.intent == "speed" and rally is not None:
                return self.speed_group([u for u in team if dist(u.position, rally) <= RADIUS])
            return first_group(team, self.move, self.target)
        if self.intent == "drop":
            ship = self.ai.units(U.MEDIVAC).ready.first
            mines = sorted(
                self.ai.units(U.WIDOWMINE).ready,
                key=lambda u: dist(u.position, ship.position),
            )
            return [ship, *mines[: self.mine_count]]
        return [
            u
            for u in self.troops()
            if u.type_id.name == {"oracle": "ORACLE", "banshee": "BANSHEE"}[self.intent]
        ]

    def workers(self, u):
        return [
            e
            for e in self.ai.enemy_units
            if e.is_visible and e.type_id in WORKERS and dist(e.position, u.position) < 11
        ]

    def air(self, u):
        loop = self.ai.state.game_loop
        workers = self.workers(u)
        threats = [
            e
            for e in (*self.ai.enemy_units, *self.ai.enemy_structures)
            if e.is_visible
            and e.can_attack_air
            and e.is_ready
            and dist(e.position, u.position) < e.air_range + 2.5
        ]
        if (
            u.type_id == U.BANSHEE
            and UpgradeId.BANSHEECLOAK in self.ai.state.upgrades
            and not u.is_cloaked
            and u.energy >= 30
            and (threats or dist(u.position, self.target) < 27)
            and loop >= self.cloaks.get(u.tag, 0)
        ):
            u(A.BEHAVIOR_CLOAKON_BANSHEE)
            self.cloaks[u.tag] = loop + round(5 * FPS)
            return
        if (
            threats
            and loop >= self.retreat_until.get(u.tag, 0)
            and (not u.is_cloaked or u.health_percentage < 0.55)
            and (len(threats) > 1 or u.health_percentage < 0.55)
            and (
                u.health_percentage < 0.45
                or not any(dist(w.position, u.position) < 6 for w in workers)
            )
        ):
            self.retreat_until[u.tag] = loop + round(7 * FPS)
            self.flank = self.approach(u, threats)
        if loop < self.retreat_until.get(u.tag, 0):
            self.send(u, "move", self.flank or self.home)
        elif self.flank and dist(u.position, self.flank) > 4 and not workers:
            self.send(u, "move", self.flank)
        elif workers:
            self.flank = None
            if (
                u.type_id == U.ORACLE
                and not u.has_buff(B.ORACLEWEAPON)
                and u.energy >= 25
                and loop >= self.beams.get(u.tag, 0)
            ):
                u(A.BEHAVIOR_PULSARBEAMON)
                self.beams[u.tag] = loop + round(8 * FPS)
                self.emit("beam", tag=u.tag, energy=u.energy)
                return
            if not any(w.tag == u.order_target for w in workers):
                self.send(u, "attack", min(workers, key=lambda e: dist(e.position, u.position)))
        elif dist(u.position, self.target) > 6:
            self.flank = None
            self.send(u, "move", self.drop_site or self.target)
        else:
            minerals = [m for m in self.ai.mineral_field if dist(m.position, self.target) < 12]
            if minerals:
                self.send(u, "move", minerals[0].position)

    def approach(self, unit, threats=()):
        """Avoid flying straight through the natural to reach the worker line."""
        ai = self.ai
        patches = [p.position for p in ai.mineral_field if dist(p.position, self.target) < 11]
        if self.adaptive:
            self.drop_site = Point2(self.adaptive.destinations.drop)
        elif patches:
            center = Point2.center(patches)
            self.drop_site = self.target.towards(center, 5)
        else:
            self.drop_site = self.target.towards(self.home, -5)
        if not self.payload:
            point = raid_approach(
                unit.position,
                self.target,
                self.adaptive.sites.enemy_natural if self.adaptive else ai.mediator.get_enemy_nat,
                self.drop_site,
                lambda p: ai.in_map_bounds(Point2(p)),
                [e.position for e in threats],
            )
            if point:
                self.emit("approach", destination=point)
                return Point2(point)
        # A long straight flight over the army exposes the transport before
        # it can unload. Pick a waypoint near the outside edge of the base.
        dx, dy = self.target.x - self.home.x, self.target.y - self.home.y
        options = []
        for side in (-1, 1):
            for along in (0.79, 0.72, 0.68):
                p = self.home.towards(self.target, dist(self.home, self.target) * along)
                for amount in (0.37, 0.33, 0.29, 0.26):
                    point = p.offset((-dy * side * amount, dx * side * amount))
                    if ai.in_map_bounds(point):
                        options.append(point)
        if options:
            return max(
                options,
                key=lambda p: (
                    dist(p, self.target) - dist(p, self.drop_site) + 0.05 * dist(self.home, p)
                ),
            )
        return None

    def drop(self, group):
        if self.payload:
            flyer, kind, amount = U.WARPPRISM, U[self.payload["kind"]], self.payload["count"]
            load, unload = A.LOAD_WARPPRISM, A.UNLOADALLAT_WARPPRISM
        else:
            flyer, kind, amount = U.MEDIVAC, U.WIDOWMINE, self.mine_count
            load, unload = A.LOAD_MEDIVAC, A.UNLOADALLAT_MEDIVAC
        crew = [u for u in group if u.type_id == kind]
        if self.drop_phase in {"unload", "burrow"}:
            if self.payload:
                self.fight(crew, self.target)
            else:
                for mine in crew:
                    if dist(mine.position, self.target) < 19 and mine.is_idle:
                        mine(A.BURROWDOWN_WIDOWMINE)
        transport = next((u for u in group if u.type_id == flyer), None)
        if not transport:
            return
        if self.drop_phase == "load":
            if len(transport.passengers) >= amount:
                self.drop_phase = "move"
                self.emit("cargo", tag=transport.tag, count=len(transport.passengers))
                self.flank = self.approach(transport)
                return
            elif crew:
                passenger = min(crew, key=lambda u: dist(u.position, transport.position))
                if not transport.orders or transport.order_target != passenger.tag:
                    transport(load, passenger)
                return
            return
        if self.drop_phase == "move":
            distance = dist(transport.position, self.target)
            # A Prism can disembark on the flank while the Immortal advances
            # up the middle. Mines need to get closer to the mineral line.
            reach = 17 if self.payload else 9
            if (distance < reach or (distance < 15 and transport.health_percentage < 0.55)) and (
                self.ai.in_pathing_grid(transport.position)
                or dist(transport.position, self.drop_site) < 2
            ):
                self.drop_phase = "unload"
            elif self.flank and dist(transport.position, self.flank) > 4:
                self.send(transport, "move", self.flank)
                return
            else:
                if self.flank:
                    self.flank = None
                    if not self.payload:
                        transport(A.EFFECT_MEDIVACIGNITEAFTERBURNERS)
                        return
                self.send(transport, "move", self.drop_site)
                return
        if self.drop_phase == "unload":
            if transport.passengers:
                if transport.is_idle or not transport.is_using_ability(unload):
                    transport(unload, transport.position)
                return
            self.drop_phase = "burrow"
        self.send(transport, "move", self.home)

    async def landing_route(self, zone="flank"):
        """Keep away from the main ground route. Reject cliffs with no way off."""
        ai = self.ai
        natural = self.adaptive.sites.enemy_natural if self.adaptive else ai.mediator.get_enemy_nat
        threats = [
            e.position
            for e in ai.enemy_units | ai.enemy_structures
            if e.is_visible and e.can_attack_air
        ]
        if zone in {"main", "natural"}:
            route = base_drop(
                self.home,
                self.target if zone == "main" else natural,
                lambda p: ai.in_map_bounds(Point2(p)),
                lambda p: ai.in_pathing_grid(Point2(p)),
                lambda p: ai.get_terrain_height(Point2(p)),
                threats,
            )
            if route:
                return Point2(route[0]), Point2(route[1])
        routes = [
            (Point2(via), Point2(site))
            for via, site in transport_routes(
                self.home,
                self.target,
                lambda p: ai.in_map_bounds(Point2(p)),
                lambda p: ai.in_pathing_grid(Point2(p)),
            )
        ]
        exits = [
            Point2(p)
            for p in landing_exits(
                natural, self.home, lambda p: ai.in_map_bounds(p) and ai.in_pathing_grid(Point2(p))
            )
        ]
        if routes and exits:
            lengths = await ai.client.query_pathings(
                [[spot, end] for _, spot in routes for end in exits]
            )
            best = None
            for i, (via, spot) in enumerate(routes):
                paths = lengths[i * len(exits) : (i + 1) * len(exits)]
                if not any(0 < length < 65 for length in paths):
                    continue
                clear = min((min(dist(via, t), dist(spot, t)) for t in threats), default=22)
                if clear >= 22:
                    return via, spot
                if best is None or clear > best[0]:
                    best = (clear, via, spot)
            if best:
                return best[1], best[2]
        if self.adaptive:
            return None, Point2(self.adaptive.destinations.approach)
        return None, exits[0] if exits else natural

    async def infantry_drop(self, group):
        ships = {u.tag: u for u in group if u.type_id == U.MEDIVAC}
        crew = [u for u in group if u.type_id == U.MARINE]
        if not ships:
            self.fight(crew, self.target)
            return
        if self.drop_phase == "load":
            if crew and self.ai.state.game_loop - self.started < 16 * FPS:
                for u in crew:
                    ship = ships.get(self.boarding[u.tag])
                    if ship and u.order_target != ship.tag:
                        u(A.SMART, ship)
                return
            self.drop_phase = "move"
            self.flank, self.drop_site = await self.landing_route()
            self.emit("landing_route", via=self.flank, target=self.drop_site)
            for ship in ships.values():
                if ship.passengers:
                    self.emit("cargo", tag=ship.tag, count=len(ship.passengers))
                    ship(A.EFFECT_MEDIVACIGNITEAFTERBURNERS)
            return
        if self.flank and min(dist(s.position, self.flank) for s in ships.values()) < 4:
            self.flank = None
        support = []
        for ship in ships.values():
            if not ship.passengers:
                support.append(ship)
                continue
            close = dist(ship.position, self.drop_site) < 2
            if close or (ship.health_percentage < 0.6 and self.ai.in_pathing_grid(ship.position)):
                if not ship.is_using_ability(A.UNLOADALLAT_MEDIVAC):
                    ship(A.UNLOADALLAT_MEDIVAC, self.drop_site if close else ship.position)
            else:
                self.send(ship, "move", self.flank or self.drop_site)
        self.fight([*crew, *support], self.target)

    def proxy(self, group):
        ai = self.ai
        site = None
        if self.count["BUNKER"] and not ai.opening.end_reason:
            site = escort_site(ai.opening.jobs, self.home, self.target, ai.state.game_loop)
        if site is None:
            self.fight(group, self.target)
            return
        # An attack-move toward the main can get stuck shooting a Hatchery
        # while nearby workers kill the construction SCV.
        threats = [
            u
            for u in ai.enemy_units
            if u.is_visible
            and not u.is_flying
            and dist(u.position, site) < 7
            and (u.can_attack_ground or u.type_id in WORKERS)
        ]
        for unit in group:
            if threats:
                focus = min(threats, key=lambda u: (dist(u.position, site), u.health))
                self.send(unit, "attack", focus)
            elif dist(unit.position, site) > 4:
                self.send(unit, "move", Point2(site))

    def advance(self, group):
        """Use Ares for a detour only if the first ground push stops progressing."""
        if not self.adaptive or not group:
            return self.target
        ai = self.ai
        point = Point2.center([u.position for u in group])
        target = Point2(self.adaptive.ground_target(point))
        if any(e.is_visible and dist(e.position, point) < 12 for e in ai.enemy_units):
            self.ground = GroundApproach()
            return target

        def detour():
            return (
                ai.mediator.find_raw_path(
                    start=point, target=target, grid=ai.mediator.get_ground_grid, sensitivity=2
                )
                or []
            )

        return Point2(self.ground.advance(ai.state.game_loop, point, target, detour))

    def fight(self, group, target):
        fighters = [u for u in group if u.type_id not in SUPPORT]
        if not fighters:
            return
        rally = Point2.center([u.position for u in fighters])
        for u in group:
            # Direct abilities bypass send(), including during home defense.
            if u.tag in self.ai.unit_tags_received_action:
                continue
            if u.type_id in SUPPORT:
                if dist(u.position, rally) > 5:
                    self.send(u, "move", rally)
                continue
            if u.type_id == U.WIDOWMINE:
                if dist(u.position, target) < 10:
                    u(A.BURROWDOWN_WIDOWMINE)
                else:
                    self.send(u, "move", target)
                continue
            enemies = [
                e
                for e in self.ai.enemy_units
                if e.is_visible
                and dist(e.position, u.position) < 9
                and not (self.groups and self.groups.passive_scout(e))
            ]
            if enemies and u.type_id == U.SIEGETANK:
                u(A.SIEGEMODE_SIEGEMODE)
                continue
            if (
                enemies
                and u.type_id in {U.MARINE, U.MARAUDER}
                and UpgradeId.STIMPACK in self.ai.state.upgrades
                and u.health_percentage > 0.75
                and not (u.has_buff(B.STIMPACK) or u.has_buff(B.STIMPACKMARAUDER))
            ):
                u(A.EFFECT_STIM)
                continue
            if (
                self.intent == "blink"
                and u.type_id == U.STALKER
                and UpgradeId.BLINKTECH in self.ai.state.upgrades
                and u.tag not in self.blinked
            ):
                # When met outside the enemy base, save wounded front-line
                # Stalkers. Otherwise use Blink to close the last stretch.
                withdraw = enemies and u.shield_percentage < 0.3
                direction = self.home if withdraw else self.target
                distance = dist(u.position, direction)
                if distance > 4 and (withdraw or distance < 28):
                    destination = u.position.towards(direction, min(6, distance))
                    if (
                        self.ai.in_pathing_grid(destination)
                        and self.ai.is_visible(destination)
                        and u(A.EFFECT_BLINK_STALKER, destination)
                    ):
                        self.blinked.add(u.tag)
                        continue
            self.send(u, "attack", target)

    def defense(self):
        ai = self.ai
        threats = home_threats(ai, self.groups)
        busy = self.picked | self.pressure.held if self.pressure else self.picked
        if self.opening_only and getattr(ai, "replay_production", None):
            busy = busy | ai.replay_production.reserved_tags
        transfer = getattr(ai, "expansion_transfer", None)
        if transfer and not threats and getattr(transfer, "scout", None) is not None:
            busy = busy | {transfer.scout}
        if not self.zerg and not ai.opening.end_reason:
            busy = busy | {
                ai.opening.link[source]
                for job in ai.opening.jobs
                if job.op == "merge" and job.done is None
                for source in (job.producer, job.partner)
                if source in ai.opening.link
            }
        free = [u for u in self.troops() if u.tag not in busy]
        if (
            self.started is None
            and self.intent in {"oracle", "banshee"}
            and ai.state.game_loop < self.dispatch
        ):
            # Keep the planned raider behind the line while ground defenders
            # meet an early push. It will depart on its own flanking route.
            raider = U.ORACLE if self.intent == "oracle" else U.BANSHEE
            free = [u for u in free if u.type_id != raider]
        if threats:
            target = min(threats, key=lambda e: dist(e.position, self.home)).position
            if self.groups:
                free = self.groups.defend(ai.state.game_loop, free, threats)
            self.fight(free, target)
        elif self.groups and ai.opening.end_reason:
            if (
                self.group_opening
                or not self.intent
                or ai.state.game_loop >= (self.started or self.dispatch) + 20 * FPS
            ):
                self.groups.direct(free)
        elif self.payload and self.started and not self.finished and ai.units(U.IMMORTAL).ready:
            self.fight(free, self.target)
        elif (
            ai.opening.end_reason
            and ai.supply_army >= 18
            and (
                not self.intent
                # Don't attach the entire home army to a four-Hellion raid.
                # Free troops still defend immediately if something gets in.
                or ai.state.game_loop >= (self.started or self.dispatch) + 20 * FPS
            )
        ):
            self.attacking = True
            self.fight(free, self.target)
        elif not self.attacking:
            if (
                self.prism_commitment
                and self.started is None
                and not self.immortal_staged
                and ai.units(U.WARPPRISM).ready
                and len(ai.units(U.ADEPT).ready) >= self.payload["count"]
            ):
                self.immortal_staged = stage_immortal(self, free)
            for u in free:
                if u.is_idle and dist(u.position, self.home) < 8:
                    rally = (
                        Point2(self.adaptive.destinations.rally)
                        if self.adaptive
                        else self.home.towards(self.target, 10)
                    )
                    if not self.adaptive or dist(u.position, rally) > 2:
                        self.send(u, "move", rally)
        for tank in ai.units(U.SIEGETANKSIEGED):
            if tank.tag in ai.unit_tags_received_action:
                continue
            if not any(dist(tank.position, e.position) < 14 for e in ai.enemy_units):
                tank(A.UNSIEGE_UNSIEGE)

    def support_queens(self):
        """Allow follow-up production without spending an opening's Larvae or morphs."""
        ai = self.ai
        self.morph = None
        if not ai.townhalls:
            return
        swarm = self.committed_swarm
        if not ai.opening.end_reason:
            if self.all_in or (swarm and swarm.mixed):
                return
            # Keep Larvae available for the opening until all units, Eggs and
            # morphs are finished. An observed Hatchery may need another minute.
            loop = ai.state.game_loop
            jobs = ai.opening.book.jobs
            if not only_construction_left(loop, self.cutoff, jobs, zerg=True):
                self.training = False
                return
            if not self.training:
                self.emit("training", pending=[j.index for j in jobs if j.done is None])
                self.training = True
            if loop >= self.next_reserve:
                ai.register_behavior(AutoSupply(base_location=ai.start_location))
                ai.register_behavior(BuildWorkers(to_count=min(66, 22 * len(ai.townhalls))))
                ai.register_behavior(self)
                self.next_reserve = loop + round(2 * FPS)
            return
        if swarm and not swarm.mixed:
            return
        if ai.state.game_loop >= self.next_reserve and ai.structures(U.BANELINGNEST).ready:
            # Ares executes the morph after macro. Keep one Ling idle until then
            # so an attack order cannot consume every available morph target.
            self.next_reserve = ai.state.game_loop + round(2 * FPS)
            kind, _, lings = self.reinforcement()
            if kind == "BANELING":
                ling = next(
                    (u for u in lings if u.is_idle and u.tag not in ai.unit_tags_received_action),
                    None,
                )
                if ling:
                    self.morph = ling.tag
                    ai.register_behavior(self)

    def claim_squad(self):
        squad = self.ground_squad
        for tag in squad.tags - self.picked:
            self.ai.mediator.assign_role(tag=tag, role=UnitRole.CONTROL_GROUP_NINE)
        self.picked = squad.tags.copy()

    def direct_squad(self, loop, troops, visible, destination):
        squad = self.ground_squad
        squad.advance(loop, troops, visible, destination)
        if self.wave and not squad.tags:
            self.wave.finish(loop, "withdraw")
        for tag in self.picked - squad.tags:
            if tag in self.ai.unit_tag_dict:
                self.ai.mediator.assign_role(tag=tag, role=UnitRole.ATTACKING)
        self.picked = squad.tags.copy()
        if self.started is not None and not self.picked:
            self.finished = True

    async def zerg_turn(self, loop):
        """The opening and the continuation have exclusive control of their own fighters."""
        ai = self.ai
        squad = self.ground_squad
        visible = [
            e
            for pool in (ai.enemy_units, ai.enemy_structures)
            for e in pool
            if targetable(e) and not e.is_hallucination
        ]
        troops = self.troops()
        swarm = self.committed_swarm
        if swarm and swarm.mixed:
            if not ai.opening.end_reason:
                # Leave Roach donors with the opening until Ravager morphs finish.
                troops = [u for u in troops if u.type_id.name in MELEE]
            elif squad.tags:
                await ai.combat.cast_bile([u for u in troops if u.tag in squad.tags], visible)
        if not ai.opening.end_reason:
            changing = {
                j.actor
                for j in ai.opening.book.jobs
                if j.kind == "BANELING" and j.actor is not None and j.done is None
            }
            troops = [u for u in troops if u.tag not in changing]
        self.gathering.clear()
        if squad.tags:
            destination = self.target
            if self.all_in:
                destination = squad.objective(visible)
            elif self.started is not None and not self.finished:
                destination = self.advance([u for u in troops if u.tag in squad.tags])
            self.direct_squad(loop, troops, visible, destination)
        waiting = self.intent == "speed" and self.started is None
        if self.pressure:
            if waiting:
                self.gathering = {
                    u.tag
                    for u in troops
                    if u.type_id.name in MELEE and u.tag not in self.pressure.committed
                }
            if await self.pressure.follow(loop) and not waiting:
                return
        elif self.opening_only and getattr(ai, "replay_production", None):
            if not ai.opening.end_reason and only_construction_left(
                loop, self.cutoff, ai.opening.book.jobs, zerg=True
            ):
                await ai.replay_production.update(ai.director.update(ai))
        else:
            self.support_queens()

        busy = self.picked | reserved_tags(ai.combat) | ai.unit_tags_received_action
        if getattr(ai, "replay_production", None):
            busy |= ai.replay_production.reserved_tags
        if self.pressure:
            busy |= self.pressure.held | self.pressure.committed
        if not ai.opening.end_reason and not (self.all_in and waiting):
            donors = morph_parents(
                ai.opening.book.jobs, [u for u in troops if u.tag not in busy], self.home
            )
            if self.all_in and squad.rally and squad.safe(squad.rally):
                # Reserve the morph, not a parking place at home. Already
                # issued morphs were excluded from troops above.
                for u in troops:
                    if u.tag in donors and dist(u.position, squad.rally) > RADIUS:
                        self.send(u, "move", squad.rally)
            busy |= donors
        if self.morph is not None:
            busy.add(self.morph)
        free = [
            u
            for u in troops
            if u.tag not in busy and not u.is_transforming and not incapacitated(u)
        ]
        if not waiting and not self.pressure and not self.opening_only and ai.opening.end_reason:
            flyers = [u for u in free if u.type_id == U.MUTALISK and u.is_idle]
            if len(flyers) >= 3:
                self.fight(flyers, ai.combat_manager.attack_target)
        # A speed opening owns the selected ground types until it departs. A
        # continuation can still reserve morph parents, transports and riders.
        eligible = MELEE if waiting or self.all_in else GROUND
        ground = [u for u in free if u.type_id.name in eligible]
        if self.reserve_group and ai.opening.end_reason:
            gathered = squad.stage(loop, ground, visible, support=self.reserve_group)
        else:
            gathered = squad.stage(loop, ground, visible)
        if squad.tags:
            self.claim_squad()
            return
        via = None
        if waiting:
            # A disrupted opening cannot reserve a whole army indefinitely.
            if ai.opening.end_reason and loop >= max(ai.opening.end_loop, self.dispatch) + 35 * FPS:
                self.finished = True
                self.intent = None
                self.gathering.clear()
                return
            group = self.speed_group(gathered)
            if not group or not self.ready():
                return
            self.started = loop
            self.emit(
                "wave",
                intent=self.intent,
                tags=sorted(u.tag for u in group),
                rally=tuple(map(float, squad.rally)),
            )
            reason = "opening"
            destination = squad.objective(visible) if self.all_in else self.advance(group)
        elif self.all_in:
            if not gathered:
                return
            group = gathered
            reason = "follow_up"
            destination = squad.objective(visible)
        elif swarm:
            first_mixed = swarm.first
            if not ai.opening.end_reason or not swarm.release(
                loop - ai.opening.end_loop,
                gathered,
                ground,
                morphing=first_mixed and bool(ai.units(U.BANELINGCOCOON)),
                forward=squad.meeting is not None,
            ):
                return
            group = gathered
            if first_mixed:
                # This trial takes over the Roach departure from the combat
                # adapter. Score the actual release, including its delay.
                self.emit("wave", intent="roach", tags=sorted(u.tag for u in group))
            reason = "committed_swarm"
            destination = self.target
        else:
            if self.pressure or not ai.opening.end_reason or not ai.townhalls:
                return
            target = follow_up(ai.supply_workers, len(ai.townhalls.ready))
            group = assemble(gathered, target)
            if not group:
                return
            if self.groups and not self.groups.release(loop, group, ground):
                return
            reason = "follow_up"
            via = ai.combat_manager.attack_target
            destination = self.target
        squad.launch(loop, group, reason, via=via)
        if self.wave:
            self.wave.launch(loop, group)
        self.claim_squad()
        self.direct_squad(loop, group, visible, destination)

    def reinforcement(self):
        ai = self.ai
        available = [u for u in ai.larva if u.tag not in ai.unit_tags_received_action]
        busy = self.picked | reserved_tags(ai.combat)
        swarm = self.committed_swarm
        if self.reserve_group:
            busy |= self.reserve_group.batch | self.ground_squad.pending_return
            if self.ground_squad.meeting:
                busy |= self.ground_squad.meeting.tags
        lings = [u for u in ai.units(U.ZERGLING).ready if u.tag not in busy]
        if swarm:
            banes = len(ai.units({U.BANELING, U.BANELINGCOCOON}))
            morph = swarm.needs_bane(len(lings), banes) and ai.can_afford(U.BANELING)
            return "BANELING" if morph else None, available, lings
        if self.ling_bane_macro and ai.opening.end_reason:
            banes = len(ai.units({U.BANELING, U.BANELINGCOCOON}))
            morph = macro_bane(len(lings), banes, ai.minerals, ai.vespene)
            return "BANELING" if morph and ai.can_afford(U.BANELING) else None, available, lings
        if self.all_in:
            # Keep a Ling escort. Never hold a pair at home waiting for gas.
            banes = len(ai.units({U.BANELING, U.BANELINGCOCOON}))
            escort = len(ai.units(U.ZERGLING).ready)
            target = 4 if self.ground_squad.wall else 2
            morph = lings and escort >= 6 and banes < target and ai.can_afford(U.BANELING)
            return "BANELING" if morph else None, available, lings
        kind = reinforcements(
            workers=ai.supply_workers,
            minerals=ai.minerals,
            gas=ai.vespene,
            supply=ai.supply_left,
            larvae=len(available),
            lings=len(lings),
            banes=len(ai.units({U.BANELING, U.BANELINGCOCOON})),
            nest=bool(ai.structures(U.BANELINGNEST).ready),
        )
        return kind, available, lings

    def execute(self, ai, config, mediator):
        if (
            not self.zerg
            or not (ai.opening.end_reason or self.training)
            or not ai.structures(U.SPAWNINGPOOL).ready
        ):
            return False
        kind, available, lings = self.reinforcement()
        if kind == "ZERGLING" and not ai.opening.end_reason:
            larva = available[0]
            if larva(A.LARVATRAIN_ZERGLING, subtract_cost=True, subtract_supply=True):
                self.emit("reinforcement", kind=kind, actor=larva.tag)
                return True
        if kind == "BANELING":
            data = ai.game_data.abilities
            for u in lings:
                if self.morph is not None and u.tag != self.morph:
                    continue
                if not u.is_idle or u.tag in ai.unit_tags_received_action:
                    continue
                links = {a: data[a.value].link_name for a in u.abilities if a.value in data}
                ability = baneling_ability(u.abilities, links)
                if ability and u(ability, subtract_cost=True):
                    self.emit("reinforcement", kind=kind, actor=u.tag)
                    return True
        return False

    async def rally_ground(self):
        """Pick the walkable side of a new producer before the first unit pops."""
        ai = self.ai
        for building in ai.structures({U.GATEWAY, U.ROBOTICSFACILITY, U.BARRACKS, U.FACTORY}).ready:
            if building.type_id == U.GATEWAY and UpgradeId.WARPGATERESEARCH in ai.state.upgrades:
                # The automatic transition to Warp Gate rejects rally orders.
                continue
            site = (building.tag, building.position)
            if site in self.rallied or building.tag in ai.unit_tags_received_action:
                continue
            # Mirroring a wall also mirrors the open side. A default spawn
            # to the south can be completely cut off on the second spawn.
            origin = building.position
            natural = ai.mediator.get_own_nat
            center = ai.game_info.map_center
            anchors = (natural.towards(center, n) for n in (6, 9, 12, 16))
            goal = next((p for p in anchors if ai.in_map_bounds(p) and ai.in_pathing_grid(p)), None)
            if self.exits:
                goal = self.exits.rally()
            else:
                self.rallied.add(site)
            if goal is None:
                return
            tiles = [
                p
                for x in range(-2, 3)
                for y in range(-2, 3)
                if max(abs(x), abs(y)) == 2
                and ai.in_map_bounds(p := origin.offset((x, y)))
                and ai.in_pathing_grid(p)
                and (not self.exits or self.exits.reachable(p))
            ]
            if tiles:
                routes = await ai.client.query_pathings([[tile, goal] for tile in tiles])
                target = rally_exit(tiles, routes)
                if target is not None and building(A.RALLY_BUILDING, target):
                    self.rallied.add(site)
                    self.emit("rally", producer=building.tag, target=target)
                elif self.exits:
                    continue
            elif self.exits:
                continue
            return

    async def update(self):
        ai = self.ai
        loop = ai.state.game_loop
        if self.all_in:
            self.ground_squad.observe_deaths(ai.state.dead_units)
        if self.oracle_ground:
            self.oracle_ground.observe(loop)
            if self.oracle_ground.bases and not self.ground_commitment:
                self.ground_commitment = True
                self.groups = self.oracle_ground
                self.exits = GroundExits(ai)
        if loop < self.next:
            return
        self.next = loop + 12
        if self.zerg:
            await self.zerg_turn(loop)
            return
        if self.pressure or self.exits:
            await self.rally_ground()
        if self.intent and not self.group_opening and self.started is None and self.ready():
            squad = self.squad()
            if squad:
                self.started = loop
                self.picked = {u.tag for u in squad}
                if self.prism_commitment:
                    self.wave.launch(loop, squad)
                if self.intent in ("oracle", "banshee"):
                    self.flank = self.approach(squad[0])
                self.emit("wave", intent=self.intent, tags=sorted(self.picked))
        if self.started is not None and not self.finished:
            if loop - self.started >= round(100 * FPS):
                self.finished = True
                self.picked.clear()
                if self.prism_commitment:
                    self.wave.finish(loop, "timeout")
            else:
                group = [u for u in self.troops() if u.tag in self.picked]
                if self.intent in ("oracle", "banshee"):
                    for u in group:
                        self.air(u)
                elif self.double_drop:
                    await self.infantry_drop(group)
                elif self.intent == "drop" or self.payload:
                    self.drop(group)
                elif self.intent == "proxy":
                    self.proxy(group)
                else:
                    self.fight(group, self.advance(group))
        if self.pressure:
            if not await self.pressure.follow(loop):
                self.defense()
        else:
            self.defense()
