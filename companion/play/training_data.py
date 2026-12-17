"""Additional, own-player-only observations for the Game 5 trainer."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from companion.planning.spec import LOOPS, STRUCTURES

ATTACHED = "Starport with Reactor"
ARMY = ("Marine", "Medivac")
REACTORS = {"Reactor", "StarportReactor", "BarracksReactor", "FactoryReactor"}
BUILDINGS = {
    "SupplyDepot": "Supply Depot",
    "CommandCenter": "Command Center",
    "Refinery": "Refinery",
    "Barracks": "Barracks",
    "Factory": "Factory",
    "Starport": "Starport",
    "EngineeringBay": "Engineering Bay",
}


@dataclass(frozen=True)
class Production:
    produced: int = 0
    alive: int = 0
    lost: int = 0
    queued: int = 0


@dataclass(frozen=True)
class TrainingData:
    marines: Production | None
    medivacs: Production | None
    attached: bool | None
    pending: frozenset[tuple[str, int]] = frozenset()
    available: frozenset[str] = frozenset()
    disrupted: bool = False


class Catalogue:
    """Resolve labels, training commands and costs once, using this match's patch."""

    def __init__(self, data):
        self.kinds = {}
        self.abilities = {}
        self.costs = {}
        for u in data.units:
            if not u.unit_id or (u.HasField("available") and not u.available):
                continue
            self.kinds[u.unit_id] = u.name
            label = BUILDINGS.get(u.name, u.name)
            if u.ability_id and (u.name in BUILDINGS or u.name in ARMY or u.name in REACTORS):
                self.abilities[u.ability_id] = label
                if u.mineral_cost:
                    self.costs[label] = (u.mineral_cost, u.vespene_cost)
        for upgrade in data.upgrades:
            if upgrade.name == "Stimpack" and upgrade.ability_id:
                self.abilities[upgrade.ability_id] = "Stimpack"
                if upgrade.mineral_cost:
                    self.costs["Stimpack"] = (upgrade.mineral_cost, upgrade.vespene_cost)
        self.supported = set(self.kinds.values())


class TrainingTracker:
    """Keep identities on the worker. Only immutable counts and labels reach the UI."""

    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.produced = {name: set() for name in ARMY}
        self.losses = {name: set() for name in ARMY}
        self.health = {}
        self.disrupted_until = -1

    def read(self, own, obs, counts):
        kinds = self.catalogue.kinds
        by_tag = {u.tag: u for u in own}
        complete = [u for u in own if u.build_progress == 1 and not u.is_flying]
        ready = {kinds.get(u.unit_type) for u in complete}
        if "SupplyDepotLowered" in ready:
            ready.add("SupplyDepot")
        buildings = {BUILDINGS[k] for k in ready if k in BUILDINGS}
        health = {u.tag: u.health for u in own if u.HasField("health")}
        for transport in own:
            for rider in transport.passengers:
                if rider.HasField("health"):
                    health.setdefault(rider.tag, rider.health)
                elif rider.tag in self.health:
                    health.setdefault(rider.tag, self.health[rider.tag])
        dead = set(obs.raw_data.event.dead_units)
        if (
            dead.intersection(self.health)
            or any(self.health.get(tag, hp) > hp for tag, hp in health.items())
            or any(u.weapon_cooldown > 0 or u.engaged_target_tag for u in own)
        ):
            self.disrupted_until = obs.game_loop + round(8 * LOOPS)
        self.health = health

        units = {name: set() for name in ARMY}
        queued = Counter()
        pending = set()
        sites = defaultdict(set)
        attached = False
        lab = False
        free_port = False
        for u in own:
            kind = kinds.get(u.unit_type)
            if kind in units and u.build_progress == 1:
                units[kind].add(u.tag)
            # Loaded troops can disappear from the top-level list. Their tag is unchanged.
            for passenger in u.passengers:
                passenger_kind = kinds.get(passenger.unit_type)
                if passenger.tag and passenger_kind in units:
                    units[passenger_kind].add(passenger.tag)
            if u.build_progress != 1 or u.is_flying:
                continue
            addon = by_tag.get(u.add_on_tag)
            if kind == "Starport":
                if addon and kinds.get(addon.unit_type) in REACTORS:
                    if addon.build_progress == 1:
                        attached = True
                    else:
                        pending.add((ATTACHED, 1))
                elif not u.add_on_tag and not u.orders:
                    free_port = True
            if (
                kind == "Barracks"
                and addon
                and addon.build_progress == 1
                and kinds.get(addon.unit_type) == "BarracksTechLab"
                and not addon.orders
            ):
                lab = True
            for order in u.orders:
                command = self.catalogue.abilities.get(order.ability_id)
                if kind == "SCV" and command in STRUCTURES:
                    # An SCV building at a foundation must not satisfy the next Depot.
                    if order.HasField("target_world_space_pos"):
                        pos = order.target_world_space_pos
                        if any(
                            BUILDINGS.get(kinds.get(b.unit_type)) == command
                            and abs(b.pos.x - pos.x) < 0.6
                            and abs(b.pos.y - pos.y) < 0.6
                            for b in own
                        ):
                            continue
                        sites[command].add((round(pos.x, 1), round(pos.y, 1)))
                    elif order.target_unit_tag and order.target_unit_tag not in by_tag:
                        sites[command].add(order.target_unit_tag)
                elif kind == "BarracksTechLab" and command == "Stimpack" and not order.progress:
                    pending.add(("Stimpack", counts.get("Stimpack", 0) + 1))
                elif kind == "Starport" and command in REACTORS:
                    pending.add((ATTACHED, 1))
                elif (kind, command) in {("Barracks", "Marine"), ("Starport", "Medivac")}:
                    queued[command] += 1
        for name, targets in sites.items():
            for n in range(1, len(targets) + 1):
                pending.add((name, counts.get(name, 0) + n))

        def production(name):
            if name not in self.catalogue.supported:
                return None
            self.produced[name].update(units[name])
            self.losses[name].update(self.produced[name] & dead)
            return Production(
                len(self.produced[name]),
                len(units[name] - self.losses[name]),
                len(self.losses[name]),
                queued[name],
            )

        pc = obs.player_common

        def affordable(name):
            cost = self.catalogue.costs.get(name)
            return cost is not None and pc.minerals >= cost[0] and pc.vespene >= cost[1]

        available = {
            name
            for name in BUILDINGS.values()
            if "SCV" in ready
            and affordable(name)
            and (not STRUCTURES[name].tech or STRUCTURES[name].tech in buildings)
        }
        if lab and affordable("Stimpack"):
            available.add("Stimpack")
        if free_port and affordable("StarportReactor"):
            available.add(ATTACHED)
        supports_reactor = bool(self.catalogue.supported & REACTORS)
        return TrainingData(
            production("Marine"),
            production("Medivac"),
            attached if supports_reactor and "Starport" in self.catalogue.supported else None,
            frozenset(pending),
            frozenset(available),
            obs.game_loop < self.disrupted_until,
        )
