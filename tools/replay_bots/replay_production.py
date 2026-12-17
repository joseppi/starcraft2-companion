"""Spend toward the selected Terran or Protoss replay's current concurrent targets."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import ceil, dist

from companion.opponents.rules import ADDONS, BUILDINGS, PRODUCTION, footprint_radius
from companion.opponents.tracker import ARMY, FPS, structure_kind
from tools.replay_bots.director import transition_room
from tools.replay_bots.production_sites import ProductionSites

MODES = {
    "SIEGETANKSIEGED": "SIEGETANK",
    "THORAP": "THOR",
    "WIDOWMINEBURROWED": "WIDOWMINE",
    "VIKINGASSAULT": "VIKINGFIGHTER",
    "LIBERATORAG": "LIBERATOR",
    "OBSERVERSIEGEMODE": "OBSERVER",
    "WARPPRISMPHASING": "WARPPRISM",
    "SUPPLYDEPOTLOWERED": "SUPPLYDEPOT",
    "WARPGATE": "GATEWAY",
}
DONORS = ("HIGHTEMPLAR", "DARKTEMPLAR")
UPGRADED_BASES = ("ORBITALCOMMAND", "PLANETARYFORTRESS")


def canonical(name):
    kind = structure_kind(name.removesuffix("FLYING"))
    return MODES.get(kind, kind)


def parent(kind):
    return kind.removesuffix("TECHLAB").removesuffix("REACTOR")


@dataclass(frozen=True)
class Recipe:
    op: str
    producer: str
    building: str | None = None
    prior: str | None = None
    lab: bool = False
    ability: object = None
    warp: object = None


def catalogue(terran):
    """Keep the worker-only dependencies out of the desktop and offline scheduler."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.dicts.upgrade_researched_from import UPGRADE_RESEARCHED_FROM
    from sc2.ids.ability_id import AbilityId
    from sc2.ids.unit_typeid import UnitTypeId as U
    from sc2.ids.upgrade_id import UpgradeId

    worker = "SCV" if terran else "PROBE"
    buildings = BUILDINGS["Terran" if terran else "Protoss"]
    recipes = {}

    def add(op, producer, item, info):
        recipes[item.name] = Recipe(
            op,
            producer,
            getattr(info.get("required_building"), "name", None),
            getattr(info.get("required_upgrade"), "name", None),
            info.get("requires_techlab", False),
            info["ability"],
            TRAIN_INFO[U.WARPGATE][item]["ability"] if producer == "GATEWAY" else None,
        )

    for item, info in TRAIN_INFO[U[worker]].items():
        if item.name in buildings:
            add("build", worker, item, info)
    for name in sorted(buildings):
        for item, info in TRAIN_INFO.get(U[name], {}).items():
            if item.name in ARMY or item.name in {worker, "HELLIONTANK"}:
                add("train", name, item, info)
            elif item.name in UPGRADED_BASES:
                add("morph", name, item, info)
    if terran:
        for kind in sorted(ADDONS):
            source = parent(kind)
            ability = AbilityId[f"BUILD_{kind.removeprefix(source)}_{source}"]
            recipes[kind] = Recipe("addon", source, ability=ability)
    for item, source in UPGRADE_RESEARCHED_FROM.items():
        if (source.name in buildings or (terran and source.name in ADDONS)) and (
            info := RESEARCH_INFO.get(source, {}).get(item)
        ):
            add("research", source.name, item, info)
    return U, AbilityId, UpgradeId, recipes


def requirements(recipes, tech, army, upgrades, skipped):
    """Derive only prerequisite buildings and earlier research levels from the tech tree."""
    counts = Counter()
    research = []

    def require(kind, amount=1):
        if not kind or amount <= counts[kind] or kind not in recipes:
            return
        recipe = recipes[kind]
        if recipe.op == "research":
            if kind in skipped or kind in research:
                return
            require(recipe.prior)
            research.append(kind)
        elif recipe.op != "train":
            counts[kind] = amount
        if recipe.op != "build":
            require(recipe.producer)
        require(recipe.building)
        if recipe.lab:
            require(recipe.producer + "TECHLAB")

    for kind, amount in tech.items():
        require(kind, amount)
    for kind in army:
        require(kind)
    for kind in upgrades:
        require(kind)
    for producer in sorted(PRODUCTION):
        require(producer, counts[producer + "TECHLAB"] + counts[producer + "REACTOR"])
    return counts, research


def reinforce_production(tech, army, recipes, budget):
    """Spend sustained surplus on the busiest recorded producers and their add-ons."""
    if not budget:
        return
    demand = Counter()
    for kind, count in army.items():
        if kind in recipes:
            producer = recipes[kind].producer
            if producer in PRODUCTION or producer in {"GATEWAY", "ROBOTICSFACILITY", "STARGATE"}:
                demand[producer] += count
    original = tech.copy()
    # A two-Gateway recording can end with two fully saturated bases.
    # Once the source ends, doubling to four still leaves many workers'
    # income unspent. Limit growth by demand and actual economic headroom.
    capacity = {
        k: min(12, max(8 if k in {"GATEWAY", "BARRACKS"} else 0, 2 * original[k])) for k in demand
    }
    for _ in range(budget):
        busy = [
            k
            for k, count in demand.items()
            if original[k] and tech[k] < capacity[k] and count > 4 * tech[k]
        ]
        if not busy:
            break
        name = max(busy, key=lambda k: (demand[k] / tech[k], k))
        tech[name] += 1
        parts = [name + suffix for suffix in ("TECHLAB", "REACTOR") if original[name + suffix]]
        if parts:
            part = min(parts, key=lambda k: tech[k] / original[k])
            tech[part] += 1


class ReplayProduction:
    """One accepted command per decision. Only observations satisfy a target."""

    def __init__(self, ai, opening):
        self.ai = ai
        self.opening = opening
        self.terran = opening.terran
        self.worker, self.base, self.well = (
            ("SCV", "COMMANDCENTER", "REFINERY")
            if self.terran
            else ("PROBE", "NEXUS", "ASSIMILATOR")
        )
        self.units, self.abilities, self.upgrades, self.recipes = catalogue(self.terran)
        self.sites = ProductionSites(ai, self.units)
        self.reserved_tags = set()
        self.merging_until = 0
        self.turning = None
        self.next_step = 0
        self.retry = {}
        self.blocked = {}
        self.observed = set()
        self.reserved_supply = 0
        self.deferred = {}
        self.research_due = {}
        self.active_loops = 0
        self.previous_step = None
        self.next_group = 0

    def snapshot(self):
        ai = self.ai
        self.minerals, self.gas = ai.minerals, ai.vespene
        self.ready = Counter()
        self.pending = Counter()
        self.by_type = defaultdict(list)
        self.attached = {s.add_on_tag: s for s in ai.structures if s.add_on_tag and not s.is_flying}
        seen = set()
        for u in ai.all_own_units:
            if u.is_hallucination:
                continue
            kind = canonical(u.type_id.name)
            if kind in ADDONS and u.is_ready and u.tag not in self.attached:
                continue
            if (
                kind == self.well
                and u.is_ready
                and (
                    not u.vespene_contents
                    or not any(
                        not h.is_flying and dist(h.position, u.position) < 12 for h in ai.townhalls
                    )
                )
            ):
                continue
            self.by_type[kind].append(u)
            (self.ready if u.is_ready else self.pending)[kind] += 1
            if kind in UPGRADED_BASES:
                self.ready[self.base] += 1
            seen.add(u.tag)
        for u in ai.all_own_units:
            if u.has_cargo and not u.is_hallucination:
                for passenger in u.passengers:
                    if passenger.tag not in seen:
                        seen.add(passenger.tag)
                        self.ready[canonical(passenger.type_id.name)] += 1

        # Workers harvesting gas can be absent from the raw unit list.
        # Include them once and still count queued workers separately.
        self.ready[self.worker] = max(self.ready[self.worker], getattr(ai, "supply_workers", 0))
        # A building manager assignment can precede both the worker order and
        # the charge. Reserve each such foundation once, even across a handoff.
        self.sites.reserved = [
            (s.position.offset((2.5, -0.5)), 1)
            for s in ai.structures
            if s.type_id.name in PRODUCTION and not s.add_on_tag
        ]
        for assignment in ai.mediator.get_building_tracker_dict.values():
            kind = canonical(assignment["id"].name)
            target = assignment["target"]
            if not target or kind not in self.recipes:
                continue
            p = target.position
            if any(dist(s.position, p) < 1 and not s.is_flying for s in ai.structures):
                continue
            price = ai.calculate_cost(self.units[kind])
            self.minerals -= price.minerals
            self.gas -= price.vespene
            self.pending[kind] += 1
            self.sites.reserved.append((p, footprint_radius(kind)))
            if kind in PRODUCTION:
                self.sites.reserved.append((p.offset((2.5, -0.5)), 1))

    def total(self, kind):
        if kind not in ADDONS:
            self.pending[kind] = max(self.pending[kind], self.ai.already_pending(self.units[kind]))
        return self.ready[kind] + self.pending[kind]

    def idle(self, actor):
        return (
            actor.is_ready
            and actor.is_idle
            and actor.tag not in self.opening.relocations
            and actor.tag not in self.ai.unit_tags_received_action
            and self.loop >= self.retry.get(actor.tag, 0)
        )

    def powered(self, u):
        return (
            self.terran
            or canonical(u.type_id.name) in {"NEXUS", "PYLON", "ASSIMILATOR"}
            or u.is_powered
        )

    def emit(self, op, kind, actor):
        self.ai.event("continuation_order", op=op, kind=kind, actor=actor.tag)
        self.retry[actor.tag] = self.loop + (24 if op in {"land", "lift", "addon"} else 12)
        return True

    def live_upgrade(self, kind):
        recipe = self.recipes.get(kind)
        if not recipe or recipe.op != "research":
            return None
        data = self.ai.game_data.upgrades.get(self.upgrades[kind].value)
        return data.research_ability if data else None

    def targets(self, goal):
        """A short window can end while the producer finishes an earlier order."""
        army = Counter(goal.army)
        self.observed.update(self.ready)
        if self.previous_step is not None and not goal.recovering:
            self.active_loops += self.loop - self.previous_step
        self.previous_step = self.loop
        if goal.expired:
            # A donor may still be warping in at the end of a short game.
            # Finish an already-started first pair once, without replacing
            # it later if the final composition no longer calls for Archons.
            until = self.deferred.get("ARCHON", 0)
            self.deferred.clear()
            if (
                until > self.active_loops
                and "ARCHON" not in self.observed
                and not army["ARCHON"]
                and any(self.total(k) for k in DONORS)
                and (self.total("TEMPLARARCHIVE") or self.total("DARKSHRINE"))
            ):
                self.deferred["ARCHON"] = until
                army["ARCHON"] = 1
            return army
        for kind in goal.army:
            if kind not in self.observed and (kind in self.recipes or kind == "ARCHON"):
                # Waiting behind an Immortal or merging two warp-ins can
                # take an extra production cycle.
                grace = 60 if kind in {"ARCHON", "OBSERVER"} else 35
                self.deferred[kind] = self.active_loops + round(grace * FPS)
        for kind, until in tuple(self.deferred.items()):
            if (
                self.active_loops >= until
                or kind in self.observed
                or (kind in DONORS and (army["ARCHON"] or self.merging_until))
            ):
                del self.deferred[kind]
            elif kind not in army:
                # One first product only, with the original route still present.
                if kind == "ARCHON":
                    can_make = self.total("GATEWAY") and (
                        self.total("TEMPLARARCHIVE") or self.total("DARKSHRINE")
                    )
                else:
                    recipe = self.recipes[kind]
                    can_make = (
                        (self.total(recipe.producer) or recipe.producer in goal.tech)
                        and (not recipe.building or self.total(recipe.building))
                        and (not recipe.lab or self.total(recipe.producer + "TECHLAB"))
                    )
                if can_make:
                    army[kind] = 1
                else:
                    del self.deferred[kind]
        return army

    def busy(self):
        busy = self.ai.motion.picked | self.ai.unit_tags_received_action
        if pressure := self.ai.motion.pressure:
            busy.update(pressure.committed)
            if drops := getattr(pressure, "drops", None):
                busy.update(drops.held)
        return busy

    def composition(self, goal):
        """Keep both Hellion forms, but do not replace a unit just because it transformed."""
        army = self.targets(goal)
        if self.terran:
            for kind, other in (("HELLION", "HELLIONTANK"), ("HELLIONTANK", "HELLION")):
                if army[kind]:
                    army[kind] -= max(0, self.total(other) - goal.army.get(other, 0))
            return +army

        # A merge is a queued two-tag action, not an instant Archon. Ares gets
        # no immediate acknowledgement. Reconcile from observed tags and orders.
        outstanding = army.pop("ARCHON", 0) - self.total("ARCHON")
        if self.merging_until > self.loop and self.reserved_tags <= self.ai.unit_tag_dict.keys():
            if not self.pending["ARCHON"]:
                outstanding -= 1
            for tag in self.reserved_tags:
                kind = self.ai.unit_tag_dict[tag].type_id.name
                if kind in DONORS:
                    self.ready[kind] -= 1
        else:
            self.reserved_tags.clear()
            self.merging_until = 0

        if outstanding > 0:
            needed = 2 * outstanding
            pair = []
            busy = self.busy()
            for kind in DONORS:
                available = [u for u in self.by_type[kind] if u.is_ready and u.tag not in busy]
                spare = min(
                    max(0, self.total(kind) - army[kind]), len(available) + self.pending[kind]
                )
                needed -= spare
                pair.extend(available[: int(spare)])
            if not self.merging_until:
                # If the first merge has already slipped, use free Templars
                # from the same army. Replenish those roles on the next cycle.
                if "ARCHON" in self.deferred and len(pair) < 2:
                    pair.extend(
                        u
                        for kind in DONORS
                        for u in self.by_type[kind]
                        if u.is_ready and u.tag not in busy and u not in pair
                    )
                self.reserved_tags.update(u.tag for u in pair[:2])
            if needed > 0:
                dark = ("DARKSHRINE" in goal.tech or self.ready["DARKSHRINE"]) and not (
                    "TEMPLARARCHIVE" in goal.tech or self.ready["TEMPLARARCHIVE"]
                )
                army["DARKTEMPLAR" if dark else "HIGHTEMPLAR"] += needed
                # Include donors already present or queued in the desired total.
                for kind in DONORS:
                    spare = max(0, self.total(kind) - goal.army.get(kind, 0))
                    army[kind] += spare
        return +army

    def hellion_mode(self, goal):
        """Switch one spare idle chassis without issuing another Factory order."""
        if self.turning:
            tag, old, until = self.turning
            u = self.ai.unit_tag_dict.get(tag)
            if u and u.type_id.name == old and self.loop < until:
                return False
            self.turning = None
            self.reserved_tags.discard(tag)
        for old, new, ability in (
            ("HELLION", "HELLIONTANK", self.abilities.MORPH_HELLBAT),
            ("HELLIONTANK", "HELLION", self.abilities.MORPH_HELLION),
        ):
            if (
                self.ready[old] <= goal.army.get(old, 0)
                or self.total(new) >= goal.army.get(new, 0)
                or (new == "HELLIONTANK" and not self.ready["ARMORY"])
            ):
                continue
            busy = self.busy()
            for u in self.by_type[old]:
                if u.tag not in busy and self.idle(u) and ability in u.abilities and u(ability):
                    self.turning = (u.tag, old, self.loop + round(5 * FPS))
                    self.reserved_tags.add(u.tag)
                    return self.emit("mode", new, u)
        return False

    async def transformations(self, goal):
        ai = self.ai
        if not self.terran:
            if len(self.reserved_tags) == 2 and not self.merging_until:
                pair = [ai.unit_tag_dict[tag] for tag in sorted(self.reserved_tags)]
                ai.request_archon_morph(pair)
                self.merging_until = self.loop + round(FPS * 6)
                return self.emit("request_morph", "ARCHON", pair[0])
            if self.upgrades["WARPGATERESEARCH"] in ai.state.upgrades:
                for u in self.by_type["GATEWAY"]:
                    if (
                        u.type_id.name == "GATEWAY"
                        and self.idle(u)
                        and u.is_powered
                        and self.abilities.MORPH_WARPGATE in u.abilities
                        and u(self.abilities.MORPH_WARPGATE)
                    ):
                        return self.emit("morph", "WARPGATE", u)
            return False

        for u in ai.structures:
            kind = canonical(u.type_id.name)
            if not u.is_flying or not self.idle(u):
                continue
            if kind not in PRODUCTION | {"COMMANDCENTER", "ORBITALCOMMAND"}:
                continue
            building = kind if kind in PRODUCTION else self.base
            sites = await self.sites.choices(building, u.position)
            if sites and u(self.abilities["LAND_" + kind], sites[0]):
                return self.emit("land", kind, u)
            self.retry[u.tag] = self.loop + 32
        return self.hellion_mode(goal)

    def actors(self, recipe):
        ai = self.ai
        names = [recipe.producer]
        if recipe.producer == "COMMANDCENTER" and recipe.op == "train":
            names.extend(UPGRADED_BASES)
        for name in names:
            for u in self.by_type[name]:
                if (
                    not u.is_ready
                    or u.is_flying
                    or not self.powered(u)
                    or u.tag in self.opening.relocations
                    or u.tag in ai.unit_tags_received_action
                    or self.loop < self.retry.get(u.tag, 0)
                ):
                    continue
                addon = ai.unit_tag_dict.get(u.add_on_tag)
                if u.add_on_tag and (not addon or not addon.is_ready):
                    continue
                if recipe.lab and (not addon or not u.has_techlab):
                    continue
                if u.type_id.name == "WARPGATE":
                    if recipe.warp in u.abilities:
                        yield u
                    continue
                if u.is_idle or (recipe.op == "train" and u.has_reactor and len(u.orders) == 1):
                    yield u

    async def addon(self, kind, recipe, actors):
        """Never lift an active producer. Check a replacement pad before lifting."""
        free = [u for u in actors if not u.add_on_tag]
        for u in free:
            if await self.opening.placement.pad_available(u):
                self.blocked.pop(u.tag, None)
                if u(recipe.ability):
                    return self.emit("addon", kind, u)
                continue
            self.blocked.setdefault(u.tag, self.loop)

        if not free and self.total(recipe.producer) <= self.ready[recipe.producer]:
            # The opening can leave every factory attached to the opposite part.
            for u in actors:
                addon = self.ai.unit_tag_dict.get(u.add_on_tag)
                if (
                    addon
                    and addon.is_idle
                    and addon.type_id.name != kind
                    and self.ready[addon.type_id.name] > self.tech[addon.type_id.name]
                ):
                    free.append(u)
                    self.blocked.setdefault(u.tag, self.loop)
                    break
        for u in free:
            since = self.blocked.get(u.tag, self.loop)
            if self.loop - since < 2 * FPS:
                continue
            if await self.sites.choices(recipe.producer, u.position) and u(
                self.abilities["LIFT_" + recipe.producer]
            ):
                self.blocked.pop(u.tag, None)
                return self.emit("lift", recipe.producer, u)
        return False

    def affordable(self, kind, recipe):
        ai = self.ai
        if recipe.op == "train":
            item = self.units[kind]
            cost = ai.calculate_supply_cost(item)
            if cost > ai.supply_left:
                return False
            if (
                self.reserved_supply
                and kind != self.worker
                and kind in self.observed
                and cost + self.reserved_supply > 200 - ai.supply_cap + ai.supply_left
            ):
                return False
            price = ai.game_data.units[item.value].cost
        elif recipe.op == "research":
            price = ai.calculate_cost(self.upgrades[kind])
        else:
            price = ai.calculate_cost(self.units[kind])
        if price.vespene > self.gas:
            # Gas starvation must not block mineral-only production or a refinery.
            if price.vespene:
                self.gas = 0
            return False
        if price.minerals > self.minerals:
            # Save for the first *legal* expensive order instead of endless cheap units.
            self.minerals = 0
            return False
        return True

    async def attempt(self, kind, anchor=None):
        recipe = self.recipes[kind]
        if recipe.building and not self.ready[recipe.building]:
            return False
        if recipe.prior and self.upgrades[recipe.prior] not in self.ai.state.upgrades:
            return False
        if self.loop < self.retry.get(kind, 0):
            return False
        if recipe.op == "build":
            if self.affordable(kind, recipe):
                worker = await self.sites.build(kind, anchor)
                if worker:
                    return self.emit("build", kind, worker)
                self.retry[kind] = self.loop + 32
                # All existing Pylon footprints can fill up even at 200 supply.
                if self.sites.power_target is not None and not self.pending["PYLON"]:
                    target = self.sites.power_target
                    self.sites.reserved.append((target, footprint_radius(kind)))
                    return await self.attempt("PYLON", target)
            return False

        actors = list(self.actors(recipe))
        if recipe.op == "research":
            ability = self.live_upgrade(kind)
            if not ability:
                return False
            offered = {recipe.ability, ability.exact_id, ability.id}
            actors = [u for u in actors if offered & u.abilities]
        if not actors or not self.affordable(kind, recipe):
            return False
        if recipe.op == "addon":
            issued = await self.addon(kind, recipe, actors)
            if not issued:
                self.retry[kind] = self.loop + 16
            return issued
        for u in actors:
            if recipe.op == "research":
                # The client may list a campaign alias on the upgrade itself.
                # For example, a ladder Armory offers plating 864, while
                # Unit.research would send the unavailable Swarm ability 2297.
                if ability.exact_id in u.abilities:
                    accepted = u.research(self.upgrades[kind])
                else:
                    action = recipe.ability if recipe.ability in u.abilities else ability.id
                    accepted = u(action, subtract_cost=True)
            elif recipe.op == "morph":
                accepted = u(recipe.ability)
            elif u.type_id.name == "WARPGATE":
                p = await self.sites.warp(recipe.warp)
                if p is not None and u.warp_in(self.units[kind], p):
                    return self.emit("warp", kind, u)
                self.retry[kind] = self.loop + 12
                continue
            elif kind == "HELLIONTANK":
                accepted = u(recipe.ability, queue=not u.is_idle, subtract_cost=True)
            else:
                accepted = u.train(self.units[kind], queue=not u.is_idle)
            if accepted:
                return self.emit(recipe.op, kind, u)
        return False

    def research_in_progress(self, requested):
        """Suppress each completed or in-flight tier, including a zero-progress order."""
        skipped = set()
        for kind in requested:
            while kind and kind in self.recipes:
                ability = self.live_upgrade(kind)
                recipe = self.recipes[kind]
                if (
                    not ability
                    or self.ai.pending_or_complete_upgrade(self.upgrades[kind])
                    or (
                        recipe.ability != ability.exact_id
                        and any(
                            order.ability.exact_id == recipe.ability
                            for structure in self.by_type[recipe.producer]
                            for order in structure.orders
                        )
                    )
                ):
                    skipped.add(kind)
                kind = recipe.prior
        return skipped

    async def update(self, goal):
        ai = self.ai
        self.loop = ai.state.game_loop
        if self.loop < self.next_step:
            return
        self.next_step = self.loop + 8
        self.snapshot()
        army = self.composition(goal)
        self.reserved_supply = transition_room(goal, self.observed | set(+self.pending))
        self.tech, research = requirements(
            self.recipes,
            goal.tech,
            goal.army | dict(army),
            goal.upgrades,
            self.research_in_progress(goal.upgrades),
        )
        reinforce_production(self.tech, army, self.recipes, goal.extra_producers)
        self.research_due = {k: self.research_due.get(k, self.active_loops) for k in research}
        workers = self.total(self.worker)
        bases = self.total(self.base)
        wells = self.total(self.well)
        self.opening.workers_per_gas = min(
            goal.gas_staff, max(0, (self.ready[self.worker] - 6) // max(1, self.ready[self.well]))
        )
        if await self.transformations(goal):
            return
        if not bases:
            await self.attempt(self.base)
            return

        train = [k for k in army if k in self.recipes and self.total(k) < army[k]]
        # A first Observer, siege unit or Archon can have a brief window
        # between two much larger demands for the existing army.
        first = set(self.deferred)
        if "ARCHON" in first:
            first.update(DONORS)
        # A brief first unit can otherwise lose its only producer to the
        # next long-running order for the same building.
        train.sort(
            key=lambda k: (
                k not in first,
                k in goal.army,
                self.total(k) / army[k],
                -army[k],
                k,
            )
        )
        # A player can keep a large workforce after losing an expansion.
        # Capping below the recovery threshold would freeze the source clock.
        add_worker = workers < goal.workers
        supply = self.opening.supply
        self.total(supply)
        spare = ai.supply_left + self.pending[supply] * 8
        if not self.terran and not self.pending[supply]:
            unpowered = next((u for u in ai.structures if u.is_ready and not self.powered(u)), None)
            if unpowered and await self.attempt(supply, unpowered.position):
                return
        if (
            ai.supply_cap < 200
            and (train or add_worker)
            and spare < min(15, 5 + len(train) + bases)
            and await self.attempt(supply)
        ):
            return
        rebuilding = goal.recovering or workers < 10
        if add_worker and rebuilding and await self.attempt(self.worker):
            return

        missing = [
            kind
            for kind, count in self.tech.items()
            if kind not in {self.base, self.well} and self.total(kind) < count
        ]
        # A first producer or lost prerequisite precedes extra capacity.
        missing.sort(key=lambda k: (self.total(k) > 0, not k.endswith("TECHLAB")))
        gas_need = goal.gas
        if not wells and (
            any(ai.game_data.units[self.units[k].value].cost.vespene > ai.vespene for k in train)
            or any(ai.calculate_cost(self.units[k]).vespene > ai.vespene for k in missing)
            or any(ai.calculate_cost(self.upgrades[k]).vespene > ai.vespene for k in research)
        ):
            gas_need = max(1, gas_need)
        need_well = wells < gas_need and workers >= 8
        can_drill = need_well and next(self.sites.gas(self.well), None) is not None
        if can_drill:
            missing.insert(0, self.well)

        # Protect the first technology and first unit in a new line. A
        # mineral-only purchase can still proceed while saving the gas.
        if not rebuilding:
            for kind in missing:
                if not self.total(kind) and await self.attempt(kind):
                    return
            for kind in train:
                # The second Templar completes the first Archon. A lone
                # donor must not lose the saved gas to routine replacements.
                merge = kind in DONORS and "ARCHON" in first
                if (merge or kind in first and not self.total(kind)) and await self.attempt(kind):
                    return
            # A cheap order on a different resource can reset the spending
            # rotation every tick. Give overdue research first claim over
            # replacements once an idle building actually offers the upgrade.
            for kind, since in self.research_due.items():
                if self.active_loops - since >= 20 * FPS:
                    research.remove(kind)
                    if await self.attempt(kind):
                        return
            # Keep the first transition affordable even on a mineral-heavy
            # economy. Recovery, supply and the first product have priority.
            if wells:
                for kind in (*train, *goal.upcoming):
                    recipe = self.recipes.get(kind)
                    if not recipe or self.total(kind):
                        continue
                    if recipe.op == "train":
                        if kind in self.observed:
                            continue
                        cost = ai.game_data.units[self.units[kind].value].cost.vespene
                    else:
                        cost = ai.calculate_cost(self.units[kind]).vespene
                    if cost:
                        self.gas = max(0, self.gas - cost)
                        break

        # A mined-out base still trains workers and can provide supply, but
        # cannot finance a replacement army after a long game.
        mining = sum(
            h.is_ready and not h.is_flying and self.sites.has_minerals(h.position)
            for h in ai.townhalls
        )
        needed = max(1, min(goal.bases, ceil((goal.workers - 3 * wells) / 18)))
        short_gas = (
            need_well and not wells and not can_drill and workers >= 12 and mining <= goal.bases
        )
        expand = (
            (bases < goal.bases or mining < needed or short_gas)
            and not self.pending[self.base]
            and workers >= min(goal.workers, (16 if rebuilding else 12) * mining)
            and next(self.sites.bases(), None) is not None
        )
        economy = [self.worker] if add_worker else []
        # Rotate the first claim on income. A stream of cheap units must not
        # indefinitely postpone a ship, a tech transition or the next base.
        groups = [train, missing, economy, train, research, [self.base] if expand else []]
        for offset in range(len(groups)):
            group = (self.next_group + offset) % len(groups)
            for kind in groups[group]:
                if await self.attempt(kind):
                    self.next_group = (group + 1) % len(groups)
                    return
