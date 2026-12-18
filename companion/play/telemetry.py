"""Turn observations into small, own-player-only values. Never expose a raw response."""

from dataclasses import dataclass, replace

from s2clientprotocol import raw_pb2 as raw
from s2clientprotocol import sc2api_pb2 as sc

from companion.browsing.openings import label_for
from companion.model import STRUCTURES
from companion.opponents.rules import BUILDINGS
from companion.opponents.tracker import structure_kind
from companion.opponents.zerg import FOUNDATIONS
from companion.planning.spec import LOOPS
from companion.research import REPLAY_UPGRADES, RESEARCH_NAMES

from .timing import HOME_BASE
from .training_data import ATTACHED, Catalogue, TrainingData, TrainingTracker

ALIASES = {
    "SupplyDepot": "Supply Depot",
    "SupplyDepotLowered": "Supply Depot",
    "Barracks": "Barracks",
    "BarracksFlying": "Barracks",
    "Refinery": "Refinery",
    "RefineryRich": "Refinery",
}
REQUIRED = frozenset(ALIASES.values())
OPENING_TYPES = {
    **ALIASES,
    "CommandCenter": "Command Center",
    "CommandCenterFlying": "Command Center",
    "PlanetaryFortress": "Command Center",
    "OrbitalCommand": "Orbital Command",
    "OrbitalCommandFlying": "Orbital Command",
    "Factory": "Factory",
    "FactoryFlying": "Factory",
    "Starport": "Starport",
    "StarportFlying": "Starport",
    "EngineeringBay": "Engineering Bay",
    "BarracksReactor": "Barracks Reactor",
    "BarracksTechLab": "Barracks Tech Lab",
    "FactoryReactor": "Factory Reactor",
    "FactoryTechLab": "Factory Tech Lab",
}


@dataclass(frozen=True)
class Event:
    loop: int
    name: str
    number: int
    state: str


@dataclass(frozen=True)
class Sample:
    loop: int
    minerals: int
    gas: int
    used: int
    cap: int
    workers: int
    events: tuple[Event, ...]
    result: str = ""
    tracked: frozenset[str] = REQUIRED
    mineral_costs: tuple[tuple[str, int], ...] = ()
    training: TrainingData | None = None

    @property
    def seconds(self):
        return self.loop / LOOPS


class UnitNames(dict):
    """IDs from this match's catalogue. Missing optional abilities stay unavailable."""

    orbital_ability = 0
    stim_ability = 0
    stim_upgrade = 0
    transformed = frozenset()
    planetary_ability = 0
    research = ()
    home = "Command Center"
    egg = 0
    overlord_ability = 0
    mineral_costs = ()
    training = None


def mineral_costs(data, names, race):
    """The amount paid at the start, using this match's catalogue once per attempt."""
    prices = {}
    raw_cost = {
        u.name: getattr(u, "mineral_cost", 0)
        for u in data.units
        if u.name in {"Drone", "CommandCenter", "Overlord"}
    }
    for unit in data.units:
        if unit.unit_id in names.transformed:
            continue
        name = names.get(unit.unit_id)
        cost = getattr(unit, "mineral_cost", 0)
        if not name or not cost:
            continue
        # SC2 includes the consumed Drone or the existing base in the unit value.
        if race == "Zerg" and unit.name != "NydusCanal":
            cost -= raw_cost.get("Drone") or 50
        elif name in {"Orbital Command", "Planetary Fortress"}:
            cost -= raw_cost.get("CommandCenter") or 400
        if cost > 0:
            prices[name] = cost
    if race == "Zerg" and raw_cost.get("Overlord"):
        prices["Overlord"] = raw_cost["Overlord"]
    upgrades = {uid: name for uid, _, name in names.research}
    if names.stim_upgrade:
        upgrades[names.stim_upgrade] = "Stimpack"
    if upgrades:
        for upgrade in data.upgrades:
            if upgrade.upgrade_id in upgrades and upgrade.mineral_cost:
                prices[upgrades[upgrade.upgrade_id]] = upgrade.mineral_cost
    return tuple(prices.items())


def other_structures(data, race):
    """Map only foundations and already transformed structures, never other units."""
    names = UnitNames()
    names.home = HOME_BASE[race]
    if race == "Protoss":
        structures = BUILDINGS["Protoss"]
        transformed = {"WarpGate": "Gateway"}
    else:
        structures = FOUNDATIONS | {"LURKERDENMP", "ULTRALISKCAVERN", "NYDUSCANAL"}
        transformed = {"Lair": "Hatchery", "Hive": "Hatchery", "GreaterSpire": "Spire"}
    for kind in data.units:
        if not kind.unit_id or (
            hasattr(kind, "HasField") and kind.HasField("available") and not kind.available
        ):
            continue
        if structure_kind(kind.name.upper()) in structures:
            names[kind.unit_id] = label_for(kind.name.removesuffix("Rich"))
        elif kind.name in transformed:
            names[kind.unit_id] = transformed[kind.name]
            names.transformed |= {kind.unit_id}
        elif race == "Zerg" and kind.name == "Egg":
            names.egg = kind.unit_id
        elif race == "Zerg" and kind.name == "Overlord":
            names.overlord_ability = kind.ability_id
    if not any(n == names.home and uid not in names.transformed for uid, n in names.items()):
        raise RuntimeError(f"SC2 did not provide the required {race} unit IDs.")
    return names


def unit_names(game, *, targets=(), race="Terran"):
    data = game.request("data", unit_type_id=True, upgrade_id=True)
    targets = frozenset(targets)
    names = terran_structures(data, targets) if race == "Terran" else other_structures(data, race)
    # Stim has its own check for a completed Barracks Tech Lab.
    research = (targets & RESEARCH_NAMES) - {"Stimpack"}
    if research:
        names.research = tuple(
            (upgrade.upgrade_id, upgrade.ability_id, name)
            for upgrade in getattr(data, "upgrades", ())
            if (name := REPLAY_UPGRADES.get(upgrade.name.lower())) in research
            and upgrade.upgrade_id
            and upgrade.ability_id
        )
    names.mineral_costs = mineral_costs(data, names, race)
    if race == "Terran" and ATTACHED in targets:
        names.training = Catalogue(data)
    return names


def terran_structures(data, targets):
    result = UnitNames()
    types = dict(OPENING_TYPES)
    optional = (*STRUCTURES, "Starport Reactor", "Starport Tech Lab")
    for kind in optional:
        if kind in targets and kind not in {"Reactor", "Tech Lab"}:
            types[kind.replace(" ", "")] = kind
    for unit in data.units:
        if unit.name not in types or not unit.unit_id:
            continue
        if hasattr(unit, "HasField") and unit.HasField("available") and not unit.available:
            continue
        result[unit.unit_id] = types[unit.name]
        if (
            unit.name.endswith("Flying")
            or unit.name == "SupplyDepotLowered"
            or (unit.name == "PlanetaryFortress" and types[unit.name] == "Command Center")
        ):
            result.transformed |= {unit.unit_id}
        if unit.name == "OrbitalCommand":
            result.orbital_ability = getattr(unit, "ability_id", 0)
        if unit.name == "PlanetaryFortress" and "Planetary Fortress" in targets:
            result.planetary_ability = getattr(unit, "ability_id", 0)
    if not REQUIRED.issubset(result.values()):
        raise RuntimeError("SC2 did not provide the required Terran unit IDs.")
    if "Barracks Tech Lab" in result.values():
        for upgrade in getattr(data, "upgrades", ()):
            if upgrade.name == "Stimpack" and upgrade.ability_id and upgrade.upgrade_id:
                result.stim_ability = upgrade.ability_id
                result.stim_upgrade = upgrade.upgrade_id
                break
    return result


def progressing(unit, ability):
    """Only an active first order is evidence. Queued orders don't count."""
    if not ability or not unit.orders:
        return False
    order = unit.orders[0]
    return order.ability_id == ability and 0 < order.progress < 1


def upgrading_base(unit, ability):
    """SC2 98745 omits progress while a Command Center actively morphs."""
    if not ability or not unit.orders:
        return False
    order = unit.orders[0]
    return order.ability_id == ability and (
        0 < order.progress < 1 or unit.is_active and not order.HasField("progress")
    )


class Tracker:
    """One per attempt. A command and an actual construction start are different."""

    def __init__(self, player, names):
        self.player = player
        self.names = names if isinstance(names, UnitNames) else UnitNames(names)
        self.tracked = frozenset(
            name for uid, name in names.items() if uid not in self.names.transformed
        )
        if not self.names.orbital_ability or "Command Center" not in self.tracked:
            self.tracked -= {"Orbital Command"}
        if self.names.stim_ability:
            self.tracked |= {"Stimpack"}
        if not self.names.planetary_ability or "Command Center" not in self.tracked:
            self.tracked -= {"Planetary Fortress"}
        self.tracked |= {name for _, _, name in self.names.research}
        if self.names.egg and self.names.overlord_ability:
            self.tracked |= {"Overlord"}
        self.seen = {}
        self.upgrades = {}
        self.home_seen = False
        self.counts = {self.names.home: 1}
        self.training = TrainingTracker(self.names.training) if self.names.training else None
        self.last = None

    def _record(self, events, loop, records, tag, name, complete):
        if tag in records:
            original, number, done = records[tag]
            if complete and not done:
                events.append(Event(loop, original, number, "complete"))
                records[tag] = (original, number, True)
            return
        # The completed starting base owns #1 even if the expansion was listed first.
        if name == self.names.home and complete and not self.home_seen:
            self.home_seen = True
            number = 1
        else:
            number = self.counts.get(name, 0) + 1
            self.counts[name] = number
        records[tag] = (name, number, complete)
        events.append(Event(loop, name, number, "present" if complete else "started"))

    def read(self, response):
        result = next(
            (
                sc.Result.Name(p.result)
                for p in response.player_result
                if p.player_id == self.player
            ),
            "",
        )
        obs = response.observation
        pc = obs.player_common
        if result and (not obs.HasField("player_common") or obs.game_loop == 0xFFFFFFFF):
            return replace(self.last, events=(), result=result) if self.last else None
        if pc.player_id != self.player or not obs.HasField("raw_data"):
            raise ValueError("SC2 did not return this participant's observation.")
        if self.last and obs.game_loop < self.last.loop:
            raise ValueError("Game time rewound. Start a fresh attempt.")
        loop = obs.game_loop
        events = []
        own = []
        researching = False
        if self.names.stim_upgrade and self.names.stim_upgrade in obs.raw_data.player.upgrade_ids:
            self._record(events, loop, self.upgrades, "Stimpack", "Stimpack", True)
        for uid, _, name in self.names.research:
            if uid in obs.raw_data.player.upgrade_ids:
                self._record(events, loop, self.upgrades, name, name, True)
        for u in obs.raw_data.units:
            if (
                u.owner != self.player
                or u.alliance != raw.Self
                or u.display_type != raw.Visible
                or u.is_hallucination
                or not u.tag
            ):
                continue
            if self.training and u.HasField("build_progress") and 0 <= u.build_progress <= 1:
                own.append(u)
            if self.names.egg and u.unit_type == self.names.egg:
                # The initial Overlord and completed births are never evidence of a start.
                if progressing(u, self.names.overlord_ability):
                    self._record(events, loop, self.seen, u.tag, "Overlord", False)
                continue
            name = self.names.get(u.unit_type)
            if not name or not u.HasField("build_progress") or not 0 <= u.build_progress <= 1:
                continue
            transformed = u.is_flying or u.unit_type in self.names.transformed
            complete = transformed or u.build_progress == 1
            # A morph keeps the physical base's tag. An add-on transferred to a
            # different producer likewise retains its original construction event.
            if name in {"Orbital Command", "Planetary Fortress"}:
                if not complete and name not in self.tracked:
                    self.tracked |= {name}
                self._record(events, loop, self.seen, u.tag, "Command Center", True)
                self._record(events, loop, self.upgrades, u.tag, name, complete)
                continue
            self._record(events, loop, self.seen, u.tag, name, complete)
            # A Lair or Hive still researches upgrades after the base morphs.
            if not u.is_flying and u.build_progress == 1:
                for _, ability, upgrade in self.names.research:
                    if progressing(u, ability):
                        self._record(events, loop, self.upgrades, upgrade, upgrade, False)
            if not complete or transformed:
                continue
            if name == "Command Center" and upgrading_base(u, self.names.orbital_ability):
                self._record(events, loop, self.upgrades, u.tag, "Orbital Command", False)
            if name == "Command Center" and upgrading_base(u, self.names.planetary_ability):
                self._record(events, loop, self.upgrades, u.tag, "Planetary Fortress", False)
            if name == "Barracks Tech Lab" and progressing(u, self.names.stim_ability):
                researching = True
                self._record(events, loop, self.upgrades, "Stimpack", "Stimpack", False)
        if self.training and not researching and "Stimpack" in self.upgrades:
            name, number, done = self.upgrades["Stimpack"]
            if not done:
                events.append(Event(loop, name, number, "interrupted"))
                del self.upgrades["Stimpack"]
        for tag in obs.raw_data.event.dead_units:
            morph = self.upgrades.pop(tag, None)
            if morph and not morph[2]:
                events.append(Event(loop, morph[0], morph[1], "interrupted"))
            if tag in self.seen:
                name, number, done = self.seen.pop(tag)
                events.append(Event(loop, name, number, "lost" if done else "interrupted"))
        self.last = Sample(
            obs.game_loop,
            pc.minerals,
            pc.vespene,
            pc.food_used,
            pc.food_cap,
            pc.food_workers,
            tuple(events),
            result,
            self.tracked,
            self.names.mineral_costs,
            self.training.read(own, obs, self.counts) if self.training else None,
        )
        return self.last
