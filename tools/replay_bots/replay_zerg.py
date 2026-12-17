"""Spend real Zerg resources against the selected side's post-opening targets.

This controller runs after the opening hands off. Starts and outstanding builder
requests are read from our own observation. A submitted command never advances a
source cursor or earns a completion. QueenBot still runs mining and injects.
"""

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import dist

from companion.opponents.tracker import FPS, MORPHS, structure_kind
from companion.opponents.zerg import EGGS, MORPH_FROM, REQUIRES
from tools.queenbot_opening import baneling_ability
from tools.replay_bots.continuity import Recovery, reserved_tags
from tools.replay_bots.director import WEIGHT, transition_room

LARVA = EGGS | {"ULTRALISK", "VIPER", "SWARMHOSTMP"}
DONOR = {**MORPH_FROM, "LURKERMP": "HYDRALISK", "BROODLORD": "CORRUPTOR"}
MORPH = {"LAIR": "HATCHERY", "HIVE": "LAIR", "GREATERSPIRE": "SPIRE"}
NEEDS = {
    **REQUIRES,
    "RAVAGER": "ROACHWARREN",
    "HIVE": "INFESTATIONPIT",
    "ULTRALISKCAVERN": "HIVE",
    "ULTRALISK": "ULTRALISKCAVERN",
    "VIPER": "HIVE",
    "LURKERDENMP": "HYDRALISKDEN",
    "LURKERMP": "LURKERDENMP",
    "GREATERSPIRE": "HIVE",
    "BROODLORD": "GREATERSPIRE",
    "SWARMHOSTMP": "INFESTATIONPIT",
}
# Prerequisites precede dependents. A Lair or Hive is still one usable base.
TECH = (
    "SPAWNINGPOOL",
    "ROACHWARREN",
    "BANELINGNEST",
    "EVOLUTIONCHAMBER",
    "LAIR",
    "HYDRALISKDEN",
    "INFESTATIONPIT",
    "SPIRE",
    "LURKERDENMP",
    "NYDUSNETWORK",
    "HIVE",
    "ULTRALISKCAVERN",
    "GREATERSPIRE",
)
BUILDS = (set(TECH) - MORPH.keys()) | {"HATCHERY", "EXTRACTOR"}
PRODUCES = LARVA | DONOR.keys() | MORPH.keys() | {"QUEEN"}


def opening_tumor(origin, jobs, loop, covered, legal):
    """Spend one available tumor toward an upcoming unserved tech site."""
    for job in jobs:
        goal = job.goal
        if (
            job.kind not in TECH
            or not goal.site
            or job.issued is not None
            or job.done is not None
            or not 8 * FPS < goal.start - loop < 75 * FPS
            or not 10 < dist(origin, goal.site) < 18
            or covered(goal.site)
        ):
            continue
        # A tumor blocks building footprints, including the very site it
        # needs to reach. Stay clear of all the planned structures.
        sites = [j.goal.site for j in jobs if j.goal.site and j.done is None]
        options = []
        for x in range(-9, 10):
            for y in range(-9, 10):
                if 36 <= x * x + y * y <= 94:
                    p = (origin[0] + x, origin[1] + y)
                    if dist(p, goal.site) <= 8 and all(dist(p, site) >= 3 for site in sites):
                        options.append(p)
        for p in sorted(options, key=lambda p: dist(p, goal.site)):
            if legal(p):
                return p
    return None


class CreepPace:
    """Let QueenBot pick legal local sites at the selected player's recorded pace."""

    def __init__(self, data):
        self.starts = data["creep"]
        self.end = data["end"]
        self.seen = set()
        self.remaining = 0
        self.next = 0
        self.retry = {}
        self.tried = set()

    def observe(self, structures, clock):
        # A tumor changes type as it burrows. Count its first sighting only,
        # even after it dies. Failed placements never consume the budget.
        self.seen.update(
            unit.tag for unit in structures if unit.type_id.name.startswith("CREEPTUMOR")
        )
        due = bisect_right(self.starts, clock)
        if clock > self.end:
            due += len(self.starts) * (clock - self.end) // self.end
        self.remaining = due - len(self.seen)

    def offer(self, tag, loop):
        if self.remaining <= 0 or loop < self.next or loop < self.retry.get(tag, 0):
            return False
        # Limit the attention given to creep. If the first candidate has
        # no local site, another Queen or tumor can act at the next check.
        self.next = loop + round(0.6 * FPS)
        self.retry[tag] = loop + round(2 * FPS)
        return True

    def toward_build(self, ai, unit):
        from sc2.position import Point2

        def legal(site):
            p = Point2(site)
            return (
                site not in self.tried
                and ai.in_map_bounds(p)
                and ai.is_visible(p)
                and ai.has_creep(p)
                and ai.in_placement_grid(p)
                and not ai.structures.closer_than(3, p)
            )

        destination = opening_tumor(
            unit.position,
            ai.opening.book.jobs,
            ai.state.game_loop,
            lambda site: ai.has_creep(Point2(site)),
            legal,
        )
        if destination:
            self.tried.add(destination)
            return Point2(destination)
        return None


def creep_backoff(rejections, tag, target):
    """Space out retries when Ares keeps suggesting the same invalid tile."""
    location = round(target.x), round(target.y)
    last, attempts = rejections.get(tag, (None, 0))
    # Ares can jitter its suggestion a tile or two along the same cliff.
    count = min(5, attempts + 1) if last is not None and dist(last, location) <= 2 else 0
    rejections[tag] = (location, count)
    return min(round(60 * FPS), 48 * 2**count)


def injection_pairs(queens, halls, previous):
    """Keep distinct injectors at up to four live bases, replacing missing pairs."""
    homes = {h.tag: h for h in halls}
    available = {q.tag: q for q in queens}
    # Preserve a spare for creep or defence once three sites can be covered.
    limit = min(4, len(homes), len(available) - int(len(available) > 3))
    pairs = {}
    while len(pairs) < limit:
        # A Queen running from danger should return to her own Hatchery.
        queen, home = min(
            ((q, h) for q in available.values() for h in homes.values()),
            key=lambda pair: (
                previous.get(pair[0].tag) != pair[1].tag,
                dist(pair[0].position, pair[1].position),
                pair[1].tag,
                pair[0].tag,
            ),
        )
        pairs[queen.tag] = home.tag
        del available[queen.tag]
        del homes[home.tag]
    return pairs


@dataclass(frozen=True)
class Research:
    upgrade: object
    producer: str
    tech: str | None = None
    previous: str | None = None


def _catalog():
    """Only loaded in the pinned worker. Use its prerequisites and the client's abilities."""
    from sc2.dicts.unit_research_abilities import RESEARCH_INFO
    from sc2.dicts.upgrade_researched_from import UPGRADE_RESEARCHED_FROM
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId

    research = {}
    for key, producer in UPGRADE_RESEARCHED_FROM.items():
        if producer.name in TECH or producer.name == "HATCHERY":
            info = RESEARCH_INFO[producer][key]
            research[key.name] = Research(
                key,
                producer.name,
                getattr(info.get("required_building"), "name", None),
                getattr(info.get("required_upgrade"), "name", None),
            )
    # Missing from the pinned reader's producer table. Issue only if the
    # participant actually reports this upgrade and offers it on a Pit.
    key = UpgradeId.MICROBIALSHROUD
    research[key.name] = Research(key, "INFESTATIONPIT")
    return UnitTypeId.__members__, research


def targets(goal, known, research):
    """Expand only requested transitions and their prerequisites, including lost tech."""
    tech = known.copy()
    tech["SPAWNINGPOOL"] = 1
    for name in TECH:
        tech[name] = max(tech[name], goal.tech.get(name, 0))

    studies = []

    def request(name):
        if name in studies or name not in research:
            return
        study = research[name]
        if study.previous:
            request(study.previous)
        for required in (study.tech, study.producer):
            if required in TECH:
                tech[required] = max(1, tech[required])
        studies.append(name)

    for name in goal.upgrades:
        request(name)
    for name in goal.army:
        if goal.army[name] and name in NEEDS:
            tech[NEEDS[name]] = max(1, tech[NEEDS[name]])
    for name in reversed(TECH):
        if tech[name]:
            for required in (NEEDS.get(name), MORPH.get(name)):
                if required in TECH:
                    tech[required] = max(1, tech[required])
    return tech, studies


def army_orders(army, stock, *, replacing=False):
    """Keep simultaneous source and morphed counts. A consumed parent needs replacing."""
    total = stock.total
    wanted = Counter({k: n for k, n in army.items() if k in LARVA | DONOR.keys() and n > 0})
    morphs = []
    for child, parent in DONOR.items():
        missing = wanted[child] - total[child]
        if missing > 0:
            # Recover a depleted force in the proportions of the last army.
            # Otherwise every new Ling can be turned into a Baneling while
            # chasing a target that assumed a full supply of units.
            target = wanted[child] + wanted[parent]
            family = total[child] + total[parent]
            share = (family * wanted[child] + target // 2) // target
            if not replacing or not wanted[parent] or total[child] < max(1, share):
                morphs.append(child)
            wanted[parent] += missing
            # The only parent may be reserved for the opening wave. Allow
            # one spare in that case, never keep stacking parents in flight.
            if (
                stock.live[parent] == wanted[parent]
                and not stock.idle[parent]
                and not stock.pending[parent]
            ):
                wanted[parent] += 1
    train = [name for name in wanted if name in LARVA and wanted[name] > total[name]]
    train.sort(key=lambda name: total[name] / wanted[name])
    return morphs, train


class Stock:
    """One snapshot. A cocoon and its order describe the same morph."""

    def __init__(self, ai, abilities, recent=()):
        self.live = Counter()
        self.pending = Counter()
        self.idle = defaultdict(list)
        self.orders = set()
        # A live wave exposes a frozen tag set. Keep a mutable local snapshot.
        busy = ai.motion.picked.union(reserved_tags(ai.combat), ai.unit_tags_received_action)
        if pressure := getattr(ai.motion, "pressure", None):
            busy.update(pressure.committed)
            busy.update(getattr(pressure, "held", ()))
        busy.update(recent)
        cargo = {}
        for unit in ai.all_own_units:
            kind = structure_kind(unit.type_id.name).replace("BURROWED", "")
            if kind in {"OVERLORDTRANSPORT", "NYDUSNETWORK", "NYDUSCANAL"}:
                # All Nydus exits share the same cargo. Riders are alive,
                # but unavailable as producers or morph donors.
                cargo.update((u.tag, u.type_id.name) for u in unit.passengers)
            if kind == "OVERSEERSIEGEMODE":
                kind = "OVERSEER"
            if kind in MORPHS:
                self.pending[MORPHS[kind]] += 1
                continue
            if (
                kind == "EXTRACTOR"
                and unit.is_ready
                and (
                    not unit.vespene_contents
                    or not any(
                        dist(unit.position, hall.position) < 12 for hall in ai.townhalls.ready
                    )
                )
            ):
                continue
            if unit.is_ready:
                self.live[kind] += 1
                if unit.is_idle and unit.tag not in busy and unit.type_id.name == kind:
                    self.idle[kind].append(unit)
            else:
                self.pending[kind] += 1
                if kind in {"LAIR", "HIVE"}:
                    self.pending["HATCHERY"] += 1
            for order in unit.orders:
                ability = order.ability.exact_id
                self.orders.add(ability)
                product = abilities.get(ability)
                if product and product != kind:
                    self.pending[product] += 2 if product == "ZERGLING" else 1

        if cargo:
            for unit in ai.all_own_units:
                cargo.pop(unit.tag, None)
            self.live.update(cargo.values())
        # A Drone inside an Extractor disappears from the unit list until
        # it comes back out. The player's worker supply still includes it.
        self.live["DRONE"] = max(self.live["DRONE"], getattr(ai, "supply_workers", 0))
        # Upgraded structures can still satisfy the lower-level requirement.
        for child, parent in reversed(MORPH.items()):
            self.live[parent] += self.live[child]
            if parent != "HATCHERY":
                self.pending[parent] += self.pending[child]
        self.total = self.live + self.pending

    def producer(self, name, ability=None):
        choices = {"HATCHERY": ("HATCHERY", "LAIR", "HIVE"), "SPIRE": ("SPIRE", "GREATERSPIRE")}
        return next(
            (
                u
                for key in choices.get(name, (name,))
                for u in self.idle[key]
                if ability is None or ability in u.abilities
            ),
            None,
        )


class ReplayZerg:
    def __init__(self, ai):
        self.ai = ai
        self.ids, self.research = _catalog()
        self.abilities = {}
        for name in PRODUCES:
            unit = ai.game_data.units.get(self.ids[name].value)
            if unit and unit.creation_ability:
                self.abilities[name] = unit.creation_ability.exact_id
        self.products = {ability: name for name, ability in self.abilities.items()}
        for name, study in self.research.items():
            data = ai.game_data.upgrades.get(study.upgrade.value)
            if data and data.research_ability:
                self.abilities[name] = data.research_ability.exact_id
        self.known = Counter()
        self.observed = set()
        self.next = self.next_drone = 0
        self.need_gas = False
        self.recent = {}
        self.retry = Counter()
        self.recovery = Recovery()
        self.unsupported = set()
        self.reserved_tags = set()
        self.workers_per_gas = 3
        self.macro_hatch = False

    def report(self, name):
        if name not in self.unsupported:
            self.ai.event("continuation_unsupported", kind=name)
            self.unsupported.add(name)

    async def update(self, goal):
        ai = self.ai
        now = ai.state.game_loop
        if now < self.next:
            return
        # One paid order per decision. Never issue a burst to catch up a delay.
        self.next = now + round(0.5 * FPS)
        self.reserved_tags.clear()
        # A local success only enqueues an action. If the game drops it,
        # let that actor retry after a pause instead of spamming the order.
        self.recent = {tag: end for tag, end in self.recent.items() if end > now}
        stock = Stock(ai, self.products, self.recent)
        for name in TECH:
            self.known[name] = max(self.known[name], stock.live[name])
        for name in (*goal.upgrades, *goal.army):
            if name not in self.abilities and name != "BANELING":
                self.report(name)
        tech, studies = targets(goal, self.known, self.research)
        self.minerals, self.gas = ai.minerals, ai.vespene
        self.saving = False
        self.building = set()
        # Ares has already assigned these workers but does not pay until arrival.
        for name in BUILDS:
            key = self.ids[name]
            count = ai.mediator.get_building_counter.get(key, 0)
            if count > 0:
                self.building.add(name)
                self.reserve(ai.calculate_cost(key), count)
                stock.total[name] += count

        candidates = self.choices(goal, stock, tech, studies)
        self.need_gas = False
        for name in dict.fromkeys(candidates):
            if self.retry[name] > now or (name in NEEDS and not stock.live[NEEDS[name]]):
                continue
            if name in BUILDS:
                # A Drone en route to a Warren can be waiting on a Pool
                # that just died. Only suppress a duplicate of its own job.
                if name not in self.building and await self.build(name):
                    return
            elif self.order(name, stock):
                return

    def choices(self, goal, stock, tech, studies):
        ai = self.ai
        live, total = stock.live, stock.total
        halls = ai.townhalls.ready
        mining = sum(
            any(m.mineral_contents and dist(h.position, m.position) < 12 for m in ai.mineral_field)
            for h in halls
        )
        workers = live["DRONE"]
        active = live["EXTRACTOR"]
        self.gas_base = False
        self.macro_hatch = False
        self.workers_per_gas = max(0, min(goal.gas_staff, (workers - 5) // max(1, active)))
        # Count only live bases with resources toward the replay's economy.
        grow = total["DRONE"] < min(90, goal.workers, max(16, mining * 22 + active * 3))
        expand = total["HATCHERY"] == len(halls) and mining < max(1, goal.bases)
        if not halls:
            return ["HATCHERY"] if not total["HATCHERY"] else []

        morphs, train = army_orders(goal.army, stock, replacing=goal.expired or goal.recovering)
        self.observed.update(+stock.live)
        room = transition_room(goal, self.observed | set(+stock.pending))
        if room:
            spare = 200 - ai.supply_cap + ai.supply_left - room
            train = [
                name
                for name in train
                if name not in self.observed or max(1, WEIGHT.get(name, 2)) <= spare
            ]
        self.donors = {}
        for name in morphs:
            parent = DONOR[name]
            choices = stock.idle[parent]
            if name == "OVERLORDTRANSPORT":
                choices = [u for u in choices if ai.has_creep(u.position)]
            if choices and live[NEEDS[name]]:
                ability = self.abilities.get(name)
                actor = next((u for u in choices if ability in u.abilities), choices[0])
                self.donors[name] = actor
                self.reserved_tags.add(actor.tag)

        actions = []
        supply = ai.supply_left + 8 * stock.pending["OVERLORD"]
        if expand and not mining:
            actions.append("HATCHERY")
        if grow and workers < 6 and ai.supply_left > 0:
            actions.append("DRONE")
        if ai.supply_cap + 8 * stock.pending["OVERLORD"] < 200 and supply < min(
            16, max(6, 3 * len(halls))
        ):
            actions.append("OVERLORD")
        if grow and (workers < 12 or (goal.recovering and workers < 18)):
            actions.append("DRONE")
        if not total["SPAWNINGPOOL"]:
            actions.append("SPAWNINGPOOL")
        if expand and workers >= max(12, mining * 16):
            actions.append("HATCHERY")
        if grow and ai.state.game_loop >= self.next_drone:
            actions.append("DRONE")
        # A rebuilt Extractor costs a Drone. Avoid replacing a lost
        # well while an existing reserve is keeping the others idle.
        delay_gas = (
            (goal.recovering or goal.expired)
            and active
            and goal.gas_staff < 3
            and ai.vespene >= 900
            and not self.need_gas
        )
        if (
            not delay_gas
            and total["EXTRACTOR"] < max(goal.gas, int(self.need_gas))
            and workers >= 9
        ):
            self.well = self.geyser()
            if self.well:
                actions.append("EXTRACTOR")
            elif self.need_gas and not total["EXTRACTOR"] and total["HATCHERY"] == len(halls):
                # All nearby wells are exhausted or occupied. Replace lost
                # access to gas even if this replay originally had enough bases.
                self.gas_base = not expand
                actions.append("HATCHERY")
        if total["QUEEN"] < min(len(halls), goal.queens):
            actions.append("QUEEN")
        if expand and workers >= 12:
            actions.append("HATCHERY")
        # A Ling-heavy army can exhaust Larvae even with regular injects.
        # Add production on creep, waiting for each Hatchery to finish
        # before checking whether the shortage and mineral surplus persist.
        spare_halls = len(halls) - goal.bases
        limit = min(3 if goal.expired else 1, goal.extra_producers // 2)
        self.macro_hatch = (
            0 <= spare_halls < limit
            and len(halls) == total["HATCHERY"]
            and not goal.recovering
            and not expand
            and not self.gas_base
            and bool(train)
            and ai.num_larva_left < 2
            and ai.minerals >= 1500 + 600 * spare_halls
            and workers >= 36
            and ai.supply_left >= 8
        )
        if self.macro_hatch:
            actions.append("HATCHERY")
        # The director reads chronological snapshots. A Lair already
        # started in the source takes precedence over a later Nest.
        sequence = dict.fromkeys((*goal.tech, *TECH))
        actions.extend(name for name in sequence if name in TECH and tech[name] > total[name])
        actions.extend(morphs)
        actions.extend(studies)
        if total["QUEEN"] < min(10, goal.queens):
            actions.append("QUEEN")
        actions.extend(train)
        if grow:
            actions.append("DRONE")
        return actions

    def reserve(self, price, count=1):
        self.minerals = max(0, self.minerals - price.minerals * count)
        self.gas = max(0, self.gas - price.vespene * count)

    def funded(self, key):
        ai = self.ai
        price = ai.calculate_cost(key)
        if price.minerals <= self.minerals and price.vespene <= self.gas:
            return ai.can_afford(key)
        self.need_gas |= ai.vespene < price.vespene
        if not self.saving:
            # Protect the next transition. Leave the other currency free if
            # all sources of the missing gas were destroyed.
            if ai.vespene >= price.vespene or ai.gas_buildings:
                self.reserve(price)
            self.saving = True
        return False

    def order(self, name, stock):
        ai = self.ai
        research = self.research.get(name)
        ability = self.abilities.get(name)
        if not ability and name != "BANELING":
            return False
        if research:
            key = research.upgrade
            if (
                key in ai.state.upgrades
                or ability in stock.orders
                or (research.tech and not stock.live[research.tech])
                or (
                    research.previous
                    and self.research[research.previous].upgrade not in ai.state.upgrades
                )
            ):
                return False
            actor = stock.producer(research.producer, ability)
            op = "research"
        else:
            key = self.ids[name]
            if name in LARVA:
                if ai.num_larva_left < 1:
                    return False
                actor = stock.producer("LARVA")
                op = "train"
            elif name == "QUEEN":
                actor = stock.producer("HATCHERY", ability)
                op = "train"
            elif name in DONOR:
                actor = self.donors.get(name)
                op = "morph"
            else:
                actor = next(iter(stock.idle[MORPH[name]]), None)
                op = "morph"
            if not ai.can_feed(key):
                return False
        if not actor:
            return False
        offered = actor.abilities
        # A structure's offered abilities ignore resources. An absent study
        # or town-hall morph must never reserve the entire bank indefinitely.
        if name in MORPH and ability not in offered:
            return False
        if name == "OVERLORDTRANSPORT" and (self.saving or self.building):
            # The pinned cost table does not include this morph's gas.
            # Never spend against a construction or transition reservation.
            return False
        if not self.funded(key):
            return False
        if name == "BANELING":
            data = ai.game_data.abilities
            links = {a: data[a.value].link_name for a in offered if a.value in data}
            ability = baneling_ability(offered, links)
        if not ability or ability not in offered:
            return False
        before = ai.supply_left
        if not actor(ability, subtract_cost=True, subtract_supply=True):
            self.retry[name] = ai.state.game_loop + round(2 * FPS)
            return False
        # Burny's same-frame supply table omits combat morphs and Swarm
        # Hosts. Debit only when the adapter did not already do so.
        if not research and ai.supply_left == before:
            supply = max(0, ai.calculate_supply_cost(key))
            ai.supply_used += supply
            ai.supply_left -= supply
        if name in LARVA:
            ai.num_larva_left -= 1
        if name == "DRONE":
            self.next_drone = ai.state.game_loop + round(1.5 * FPS)
        self.recent[actor.tag] = ai.state.game_loop + round(2 * FPS)
        ai.event("continuation_order", op=op, kind=name, actor=actor.tag)
        return True

    def geyser(self):
        # The pinned placement grid has no Extractor footprint. Its target
        # is a visible neutral Unit, not a buildable ground coordinate.
        ai = self.ai
        mediator = ai.mediator

        def accessible(well):
            # The neutral geyser itself occupies an impassable grid cell.
            return any(
                dist(well.position, h.position) < 12
                and mediator.is_position_safe(
                    grid=mediator.get_ground_grid,
                    position=well.position.towards(h.position, 3),
                )
                for h in ai.townhalls.ready
            )

        return min(
            (
                g
                for g in ai.vespene_geyser
                if g.is_visible
                and g.vespene_contents
                and not any(dist(g.position, s.position) < 4 for s in ai.all_gas_buildings)
                and accessible(g)
            ),
            key=lambda g: dist(g.position, ai.start_location),
            default=None,
        )

    async def build(self, name):
        ai = self.ai
        key = self.ids[name]
        now = ai.state.game_loop
        if not ai.workers or (name != "HATCHERY" and len(ai.workers) < 2):
            return False
        if name not in {"HATCHERY", "EXTRACTOR"} or (name == "HATCHERY" and self.macro_hatch):
            if now < self.recovery.next_try or not self.funded(key):
                return False

            def accepted(_, **details):
                ai.event("continuation_order", op="build", **details)

            if await self.recovery.place(ai, key, accepted):
                return True
            self.retry[name] = now + round(5 * FPS)
            return False

        mediator = ai.mediator
        if name == "HATCHERY":
            resources = ai.vespene_geyser if self.gas_base else ai.mineral_field
            site = next(
                (
                    point
                    for point, _ in mediator.get_own_expansions
                    if any(dist(m.position, point) < 12 for m in resources)
                    and not ai.location_is_blocked(mediator, point, check_own=True)
                    and mediator.is_position_safe(grid=mediator.get_ground_grid, position=point)
                    and mediator.can_place_structure(position=point, structure_type=key)
                ),
                None,
            )
        else:
            site = self.well
        if not site:
            self.retry[name] = now + round(3 * FPS)
            return False
        if not self.funded(key):
            return False
        self.retry[name] = now + round(2 * FPS)
        worker = mediator.select_worker(target_position=site, force_close=True)
        if not worker or worker.tag in ai.unit_tags_received_action:
            return False
        if not mediator.build_with_specific_worker(worker=worker, structure_type=key, pos=site):
            return False
        ai.event(
            "continuation_order", op="build", kind=name, actor=worker.tag, site=tuple(site.position)
        )
        return True
