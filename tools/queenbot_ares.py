"""Inject a single replay opening into a fresh, isolated QueenBot participant.

Import only in the pinned Ares worker. The caller verifies map bytes and starting
roles, provides a local event sink and continues to run QueenBot's normal on_step.
"""

from functools import cached_property
from itertools import batched, chain
from math import dist

from ares.consts import UnitRole
from sc2.ids.ability_id import AbilityId as A
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from companion.opponents.tracker import structure_kind
from tools.queenbot_opening import (
    MORPH_FROM,
    REQUIRES,
    SUPPLY,
    Opening,
    baneling_ability,
    fallback_sites,
    hold_defense_site,
    leaves_exit,
    orient,
)
from tools.queenbot_placement import tower_sites
from tools.queenbot_replay import EGGS, FOUNDATIONS, FPS, MORPHS, RESEARCH
from tools.replay_bots.extra_gas import ExtraGas
from tools.replay_bots.natural_bust import MorphDonors

ABILITIES = {
    **{kind: A["LARVATRAIN_" + kind] for kind in EGGS if kind != "SWARMHOSTMP"},
    "SWARMHOSTMP": A.TRAIN_SWARMHOST,
    "QUEEN": A.TRAINQUEEN_QUEEN,
    "LAIR": A.UPGRADETOLAIR_LAIR,
    "HIVE": A.UPGRADETOHIVE_HIVE,
    "ZERGLINGMOVEMENTSPEED": A.RESEARCH_ZERGLINGMETABOLICBOOST,
    "BURROW": A.RESEARCH_BURROW,
    "OVERLORDSPEED": A.RESEARCH_PNEUMATIZEDCARAPACE,
    "ZERGMELEEWEAPONSLEVEL1": A.RESEARCH_ZERGMELEEWEAPONSLEVEL1,
    "ZERGMISSILEWEAPONSLEVEL1": A.RESEARCH_ZERGMISSILEWEAPONSLEVEL1,
    "ZERGGROUNDARMORSLEVEL1": A.RESEARCH_ZERGGROUNDARMORLEVEL1,
    "GLIALRECONSTITUTION": A.RESEARCH_GLIALREGENERATION,
    "TUNNELINGCLAWS": A.RESEARCH_TUNNELINGCLAWS,
    "EVOLVEGROOVEDSPINES": A.RESEARCH_GROOVEDSPINES,
    "EVOLVEMUSCULARAUGMENTS": A.RESEARCH_MUSCULARAUGMENTS,
    "CENTRIFICALHOOKS": A.RESEARCH_CENTRIFUGALHOOKS,
    "BANELING": A.MORPHZERGLINGTOBANELING_BANELING,
    "RAVAGER": A.MORPHTORAVAGER_RAVAGER,
    "OVERLORDTRANSPORT": A.MORPH_OVERLORDTRANSPORT,
    "OVERSEER": A.MORPH_OVERSEER,
}
EGG_ORDERS = {ABILITIES[k].value: k for k in EGGS}
EVEN = {"SPINECRAWLER", "SPORECRAWLER", "SPIRE"}


async def morph_baneling(ai, ling, emit):
    """Confirm the current Zergling's live morph ability before issuing it."""
    offered = (await ai.client.query_available_abilities([ling]))[0]
    creation = ai.game_data.units[U.BANELING.value].creation_ability
    expected = creation.exact_id if creation else ABILITIES["BANELING"]
    # The pinned enum can name an entirely different spell at the same ID.
    # Resolve the game data returned by this participant on the current map.
    data = ai.game_data.abilities
    links = {a: data[a.value].link_name for a in offered if a.value in data}
    chosen = baneling_ability(offered, links)
    emit(
        "baneling_ability",
        tag=ling.tag,
        creation=expected.value,
        available=[a.value for a in offered],
        links={a.value: link for a, link in links.items()},
        chosen=chosen.value if chosen else None,
    )
    return bool(chosen and ling(chosen, subtract_cost=True))


class Sites:
    """Place actual foundations in replay order and retain Ares' worker jobs."""

    def __init__(self, ai, emit):
        self.ai = ai
        self.emit = emit
        self.adaptive = getattr(ai, "adaptive", None)
        self.avoid = {}
        self.forward_drone = None
        self.forward_step = None
        self.travel = {}

    async def approach_distant(self, jobs):
        """A third-base first expansion can require a long walk around obstructions."""
        ai = self.ai
        loop = ai.state.game_loop
        for job in jobs:
            if job.issued is not None or job.goal.start > loop + 32 * FPS:
                continue
            if self.forward_drone:
                if self.forward_step == job.index:
                    self.scout_proxy(job)
                    return
                continue
            target = Point2(job.goal.site)
            worker = min(
                (w for w in ai.workers if w.tag not in ai.mediator.get_building_tracker_dict),
                key=lambda w: dist(w.position, target),
                default=None,
            )
            if not worker or dist(worker.position, target) < 18:
                continue
            if job.index not in self.travel:
                # Aim just short of the footprint. Geyser centers are unpathable.
                length = await ai.client.query_pathing(worker, target.towards(worker.position, 3))
                distance = max(length or 0, dist(worker.position, target))
                self.travel[job.index] = min(32, distance / 3.45 + 3)
            self.scout_proxy(job, self.travel[job.index])
            if self.forward_drone:
                return

    def scout_proxy(self, job, travel=None):
        """A forward Hatchery needs the Drone to leave well before 300 minerals."""
        ai = self.ai
        site = Point2(job.goal.site)
        loop = ai.state.game_loop
        if self.forward_drone:
            worker = ai.unit_tag_dict.get(self.forward_drone)
            if worker and worker.type_id == U.DRONE:
                if worker.is_idle and dist(worker.position, site) > 3:
                    worker.move(site)
                return
            self.forward_drone = None
        travel = travel or min(47, 3 + dist(ai.start_location, site) / 3.45)
        if job.goal.start - loop > round(FPS * travel):
            return
        if worker := ai.mediator.select_worker(target_position=site, force_close=True):
            ai.mediator.assign_role(tag=worker.tag, role=UnitRole.CONTROL_GROUP_NINE)
            self.forward_drone = worker.tag
            self.forward_step = job.index
            self.emit("depart", step=job.index, actor=worker.tag, site=job.goal.site)
            worker.move(site)

    def release(self):
        if self.forward_drone in self.ai.unit_tag_dict:
            self.ai.mediator.assign_role(tag=self.forward_drone, role=UnitRole.GATHERING)
        self.forward_drone = None

    def candidates(self, job):
        ai = self.ai
        goal = job.goal
        site = Point2(goal.site)
        if goal.kind == "HATCHERY":
            yield site
            nearby = [p for p in ai.expansion_locations_list if dist(p, site) <= 3]
            yield from sorted(nearby, key=lambda p: dist(p, site))
            # Includes macro Hatcheries placed away from resource clusters.
            offsets = [(x, y) for x in range(-4, 5) for y in range(-4, 5) if x or y]
            for delta in sorted(offsets, key=lambda p: p[0] ** 2 + p[1] ** 2):
                yield site.offset(delta)
            return
        yield site
        minerals = [u.position for u in ai.mineral_field]
        geysers = [u.position for u in ai.vespene_geyser]
        bases = [h.position for h in ai.townhalls.ready]
        local_defense = (
            goal.kind in {"SPINECRAWLER", "SPORECRAWLER"}
            and ai.state.game_loop >= goal.start
            and any(dist(site, base) <= 15 for base in bases)
        )
        if local_defense:
            for point in tower_sites(site, bases, minerals, geysers):
                yield Point2(point)
        for point in fallback_sites(
            site, bases, ai.game_info.map_center, minerals + geysers, even=goal.kind in EVEN
        ):
            if not local_defense or dist(point, site) > 3:
                yield Point2(point)

    def valid(self, job):
        ai = self.ai
        seen = set()
        kind = U[job.kind]
        for pos in self.candidates(job):
            if pos in seen or not ai.in_map_bounds(pos):
                continue
            seen.add(pos)
            if self.avoid.get(tuple(pos), 0) > ai.state.game_loop:
                continue
            if self.adaptive:
                if not self.adaptive.allows(job.index - 1, job.kind, pos):
                    continue
                if kind != U.HATCHERY and not ai.has_creep(pos):
                    continue
                if ai.rejected.blocked(ai.state.game_loop, kind, pos):
                    continue
            if kind == U.HATCHERY and ai.location_is_blocked(ai.mediator, pos):
                continue
            if (
                kind == U.HATCHERY
                and pos == Point2(job.goal.site)
                and (clearance := getattr(ai, "clearance", None))
                and tuple(pos) in clearance.sites
            ):
                # The Ares grid can still show a depleted neutral patch.
                # The SC2 query below still has to accept the exact placement.
                yield pos
                continue
            if ai.mediator.can_place_structure(position=pos, structure_type=kind):
                yield pos

    async def place(self, job):
        ai = self.ai
        kind = U[job.kind]
        if (
            kind == U.HATCHERY
            and (clearance := getattr(ai, "clearance", None))
            and clearance.clearing(tuple(job.goal.site))
        ):
            return None
        if job.kind == "EXTRACTOR":
            geysers = sorted(
                (
                    g
                    for g in ai.vespene_geyser
                    if g.is_visible
                    and dist(g.position, job.goal.site) < 12
                    and all(dist(g.position, e.position) > 3.5 for e in ai.all_gas_buildings)
                ),
                key=lambda g: dist(g.position, job.goal.site),
            )
            if not geysers or dist(geysers[0].position, job.goal.site) > 1:
                return None
            target = geysers[0]
            worker = (
                ai.unit_tag_dict.get(self.forward_drone) if job.index == self.forward_step else None
            ) or ai.mediator.select_worker(target_position=target.position, force_close=True)
            if not worker:
                return None
            return self.assign(worker, kind, target)
        ability = ai.game_data.units[kind.value].creation_ability
        # Usually the preferred site works. Delay the more expensive fallback
        # search until the first footprint or path is actually rejected.
        options = self.valid(job)
        first = next(options, None)
        if first is None:
            return None
        # An opening can deliberately seal the ramp and later kill its own
        # wall. We never execute those player orders. Preserve a ground exit
        # when another legal site is within the allowed placement tolerance.
        original = None
        grid = None
        size = 2 if job.kind in EVEN else 3

        def route(candidate):
            return ai.mediator.find_raw_path(
                start=ai.start_location,
                target=(
                    Point2(self.adaptive.sites.enemy_natural)
                    if self.adaptive
                    else ai.mediator.get_enemy_nat
                ),
                grid=candidate,
                sensitivity=4,
            )

        for group in chain(((first,),), batched(options, 16)):
            if original and not self.adaptive and dist(group[0], job.goal.site) > 3:
                break
            # A busy mineral line can reject a tower on the first frame.
            # Retry a local site before taking a distant fallback. Candidates
            # are nearest first and the caller bounds retries to one a second.
            if hold_defense_site(job.goal, group[0], ai.state.game_loop):
                return None
            results = await ai.client.query_building_placement(ability, list(group))
            legal = [
                p
                for p, r in zip(group, results, strict=True)
                if r.name == "Success" and not hold_defense_site(job.goal, p, ai.state.game_loop)
            ]
            if not legal:
                continue
            worker = (
                ai.unit_tag_dict.get(self.forward_drone) if job.index == self.forward_step else None
            )
            if worker is None:
                worker = ai.mediator.select_worker(target_position=legal[0], force_close=True)
            if worker is None:
                return None
            lengths = await ai.client.query_pathings([[worker, pos] for pos in legal])
            for pos, length in zip(legal, lengths, strict=True):
                if not length and dist(worker.position, pos) >= 1:
                    continue
                if self.adaptive and original:
                    if not leaves_exit(grid, pos, size, route):
                        continue
                elif not self.adaptive and dist(pos, job.goal.site) > 3:
                    if original:
                        break
                elif original:
                    if not leaves_exit(grid, pos, size, route):
                        continue
                elif (
                    kind != U.HATCHERY
                    and hasattr(ai, "clearance")
                    and any(dist(s.position, pos) <= 6 for s in ai.structures)
                ):
                    # The normal grid is cached for several steps and can
                    # miss the foundation just started beside this one.
                    grid = ai.mediator.get_map_data_object.get_pyastar_grid()
                    if not leaves_exit(grid, pos, size, route) and route(grid):
                        original = (worker, kind, pos)
                        self.emit("exit_blocked", step=job.index, site=tuple(pos))
                        continue
                assigned = self.assign(worker, kind, pos)
                if assigned and self.adaptive:
                    self.adaptive.reserve(job.index - 1, job.kind, pos)
                return assigned
        if original and not self.adaptive:
            return self.assign(*original)
        return None

    def assign(self, worker, kind, target):
        ok = self.ai.mediator.build_with_specific_worker(
            worker=worker, structure_type=kind, pos=target
        )
        if ok:
            if self.forward_drone == worker.tag:
                self.forward_drone = None
            return worker.tag, tuple(target.position)
        return None


class ReplayOpening:
    """Replace only the active build runner's production callback."""

    def __init__(self, ai, plan, emit):
        self.ai = ai
        self.emit = emit
        self.sites = Sites(ai, emit)
        self.book = Opening(orient(plan, ai.start_location, ai.expansion_locations_list))
        self.extra_gas = ExtraGas(plan, self.sites.adaptive, self.book.jobs, UnitRole)
        self.temporary = None
        self.distant = [
            j
            for j in self.book.jobs
            if plan.get("version")
            and j.kind in FOUNDATIONS
            and dist(j.goal.site, ai.start_location) > (18 if self.sites.adaptive else 35)
        ]
        self.proxy = next(
            (
                j
                for j in self.book.jobs
                if j.kind == "HATCHERY"
                and plan.get("style") == "Proxy"
                and dist(j.goal.site, ai.enemy_start_locations[0])
                < dist(j.goal.site, ai.start_location)
            ),
            None,
        )
        self.end_reason = None
        self.end_loop = None
        self.deadline = max(j.goal.end for j in self.book.jobs) + round(90 * FPS)
        self.initial = {(u.tag, u.type_id) for u in ai.all_own_units}
        self.kinds = {j.kind for j in self.book.jobs}
        self.costs = {
            k: ai.calculate_cost(UpgradeId[k] if k in RESEARCH else U[k]) for k in self.kinds
        }
        self.reserved_ol = set()
        self.next_extra_supply = 0
        self.workers_per_gas = 3
        self.runner = ai.build_order_runner
        if self.runner.build_completed or self.runner.build_step or len(ai.workers) != 12:
            raise ValueError("A fresh 12-Drone build is required")
        self.runner.run_build = self.run
        # QueenBot's scout manager can otherwise spend a transport's Overlord
        # and gas as soon as the Lair finishes, even during a build order.
        self.overseer = ai.scout_manager._morph_overseer
        ai.scout_manager._morph_overseer = lambda overlords: None
        self.emit(
            "opening",
            origin=tuple(ai.start_location),
            steps=len(self.book.jobs),
            costs={k: (c.minerals, c.vespene) for k, c in self.costs.items()},
        )

    def finish(self, reason):
        if self.end_reason is not None:
            return
        self.end_reason = reason
        self.end_loop = self.ai.state.game_loop
        self.sites.release()
        self.extra_gas.release(self.ai)
        if not getattr(self.ai, "director", None):
            self.ai.scout_manager._morph_overseer = self.overseer
        for tag in self.reserved_ol:
            unit = self.ai.unit_tag_dict.get(tag)
            if unit and unit.type_id == U.OVERLORD:
                self.ai.mediator.assign_role(tag=tag, role=UnitRole.OVERLORD_CREEP_SPOTTER)
        if not self.runner.build_completed:
            self.runner.set_build_completed()
        self.emit(
            "handoff",
            reason=reason,
            completed=self.book.completed,
            unfinished=[j.index for j in self.book.jobs if j.done is None],
        )

    def record(self, kind, tag, ready, pos=None):
        key = (kind, tag, ready)
        if key in self.book.seen:
            return
        job = self.book.observe(self.ai.state.game_loop, kind, tag, ready=ready, site=pos)
        self.emit(
            "product" if ready else "foundation",
            kind=kind,
            tag=tag,
            site=pos,
            step=job.index if job else None,
            expected=job.goal.site if job else None,
        )

    def observe(self):
        ai = self.ai
        for u in ai.all_own_units:
            if u.type_id == U.EGG and u.orders:
                # The action's Larva tag may differ from the actual Egg tag.
                kind = EGG_ORDERS.get(u.orders[0].ability.exact_id.value)
                self.book.claim_egg(ai.state.game_loop, kind, u.tag)
                continue
            kind = structure_kind(u.type_id.name)
            if kind not in self.kinds or (u.tag, u.type_id) in self.initial:
                continue
            if kind == "EXTRACTOR" and self.extra_gas.owns(u):
                continue
            if kind in FOUNDATIONS:
                self.record(kind, u.tag, False, tuple(u.position))
            if u.is_ready:
                self.record(kind, u.tag, True, tuple(u.position))
        for upgrade in ai.state.upgrades:
            if upgrade.name in self.kinds:
                self.record(upgrade.name, upgrade.value, True)

    def reconcile(self):
        """Release dropped worker jobs or rejected commands after observing the game."""
        ai = self.ai
        loop = ai.state.game_loop
        jobs = ai.mediator.get_building_tracker_dict
        if self.sites.adaptive:
            for job in self.sites.adaptive.losses(ai, self.book.jobs, self.costs):
                # Preserve the old tag in seen. Only a new observed foundation
                # and completion can earn this step back.
                self.book.completed -= 1
                job.amount = 0
                job.done = job.started = job.tag = None
                job.release(loop)
        for j in self.book.jobs:
            if j.lost_foundation(loop, ai.state.dead_units):
                self.emit("lost_foundation", step=j.index, kind=j.kind)
                continue
            if (
                j.kind == "BANELING"
                and j.done is None
                and j.actor in ai.state.dead_units
                and getattr(ai.motion, "natural_wave", None)
            ):
                # Only a confirmed loss can invalidate an observed cocoon.
                self.emit("lost_donor", step=j.index, kind=j.kind, actor=j.actor)
                j.started = j.tag = None
                j.release(loop)
                continue
            if j.issued is None or j.started is not None or j.done is not None or j.amount:
                continue
            age = loop - j.issued
            if age < 24:
                continue
            actor = ai.unit_tag_dict.get(j.actor)
            if j.kind in FOUNDATIONS:
                stale = self.sites.adaptive and (
                    age > 42 * FPS
                    or (
                        actor
                        and age > 8 * FPS
                        and dist(actor.position, j.target) < 6
                        and (actor.is_idle or age > 16 * FPS)
                        and ai.can_afford(U[j.kind])
                    )
                )
                if stale and j.actor in jobs:
                    ai.manager_hub.building_manager.remove_unit(j.actor)
                elif j.actor in jobs:
                    continue
                if (
                    not stale
                    and actor
                    and isinstance(actor.order_target, Point2)
                    and dist(actor.order_target, j.target) < 1
                ):
                    continue
                self.sites.avoid[j.target] = loop + round(FPS * 6)
            elif actor and (
                (actor.type_id == U.EGG and not actor.orders)
                or actor.type_id.name in MORPHS
                or any(o.ability.id == ABILITIES[j.kind] for o in actor.orders)
            ):
                j.started = loop
                continue
            elif (actor is None or actor.orders) and age < max(44, j.goal.end - j.goal.start + 22):
                # Some game versions replace a producer tag during a successful morph.
                continue
            self.emit("retry", step=j.index, kind=j.kind, actor=j.actor, age=age)
            j.release(loop)
            if j.kind == "BANELING" and j.attempts >= 3:
                # Repeated rejections never count as a successful morph.
                self.finish("rejected_morph")
                return

    @cached_property
    def bane_donors(self):
        return MorphDonors()

    def select_actor(self, j):
        ai = self.ai
        kind = j.kind
        preferred = set()
        if kind in EGGS:
            units = ai.larva
        elif kind in MORPH_FROM:
            units = ai.units(U[MORPH_FROM[kind]]).ready
            if kind == "BANELING" and ai.motion.all_in:
                # The early Lings travelled to the flank for this morph.
                # Later reinforcements must not consume an active escort.
                preferred = ai.motion.ground_squad.parents
                units = [u for u in units if u.tag not in ai.motion.picked]
            if kind == "OVERLORDTRANSPORT":
                units = [u for u in units if u.tag in self.reserved_ol and ai.has_creep(u.position)]
        elif kind in {"QUEEN", "LAIR", "HIVE", "BURROW", "OVERLORDSPEED"}:
            base = {"LAIR": U.HATCHERY, "HIVE": U.LAIR}.get(kind)
            units = [h for h in ai.townhalls.ready.idle if base is None or h.type_id == base]
        else:
            units = ai.structures(U[REQUIRES[kind]]).ready.idle
        recent = {
            job.actor
            for job in self.book.jobs
            if job.issued is not None and job.done is None and ai.state.game_loop - job.issued < 24
        }
        target = j.goal.site or ai.start_location
        if kind == "BANELING" and (wave := getattr(ai.motion, "natural_wave", None)):
            units = self.bane_donors.candidates(units, self.book.jobs, ai.state.game_loop)
            if j.goal.start <= wave.start + FPS:
                target = getattr(ai.motion.ground_squad, "rally", None) or target
        return min(
            (u for u in units if u.tag not in recent and u.tag not in ai.unit_tags_received_action),
            key=lambda u: (u.tag not in preferred, dist(u.position, target), u.tag),
            default=None,
        )

    async def morph_cohort(self, wave, job, actor, minerals):
        """Only the private natural attack may issue its first morphs together."""
        ai = self.ai
        loop = ai.state.game_loop
        price = self.costs["BANELING"]
        gas = ai.vespene
        while job and actor and job.goal.start <= wave.start + FPS:
            if minerals < price.minerals or gas < price.vespene:
                break
            if not await morph_baneling(ai, actor, self.emit):
                job.retry = self.bane_donors.reject(actor.tag, loop)
                break
            self.bane_donors.failures = 0
            job.assign(loop, actor.tag)
            self.emit("issued", step=job.index, kind=job.kind, actor=job.actor, target=job.target)
            minerals -= price.minerals
            gas -= price.vespene
            # Keep same-kind ordering, retries and donor exclusions. Assignment
            # reserves each actor immediately, while credit still needs a birth.
            job = next((j for j in self.book.due(loop) if j.kind == "BANELING"), None)
            actor = self.select_actor(job) if job else None

    def hold_transports(self):
        """The transport morph needs creep. Keep just its future Overlords over the main."""
        ai = self.ai
        count = sum(1 for j in self.book.jobs if j.kind == "OVERLORDTRANSPORT" and j.issued is None)
        if not count:
            return
        available = sorted(
            ai.units(U.OVERLORD),
            key=lambda u: (
                u.tag not in self.reserved_ol,
                dist(u.position, ai.start_location),
                u.tag,
            ),
        )
        for unit in available[:count]:
            if unit.tag not in self.reserved_ol:
                self.reserved_ol.add(unit.tag)
                ai.mediator.assign_role(tag=unit.tag, role=UnitRole.CONTROL_GROUP_NINE)
                unit.move(ai.start_location)
            elif unit.is_idle and not ai.has_creep(unit.position):
                unit.move(ai.start_location)

    def gas(self):
        """Match planned spending without maintaining a second worker manager."""
        loop = self.ai.state.game_loop
        remaining = [j for j in self.book.jobs if j.issued is None]
        if any(j.kind == "OVERLORDTRANSPORT" for j in remaining):
            # The pinned Ares table prices the entire Overlord here. Let the
            # participant's own ability query decide when the morph can start.
            self.workers_per_gas = 3
            return
        total = sum(self.costs[j.kind].vespene for j in remaining)
        soon = sum(
            self.costs[j.kind].vespene for j in remaining if j.goal.start - loop < round(65 * FPS)
        )
        target = min(total, max(110, soon + 30))
        self.workers_per_gas = 3 if self.ai.vespene < target else 0

    async def run(self):
        ai = self.ai
        loop = ai.state.game_loop
        self.observe()
        self.reconcile()
        if self.end_reason:
            return
        if self.book.complete:
            return self.finish("complete")
        if loop >= self.deadline or self.book.blocked(loop):
            return self.finish("deadline" if loop >= self.deadline else "stall")
        self.gas()
        self.hold_transports()
        if self.proxy and self.proxy.issued is None:
            self.sites.scout_proxy(self.proxy)
        elif self.distant:
            await self.sites.approach_distant(self.distant)
        ready = {s.type_id.name for s in ai.structures if s.is_ready}
        if "HIVE" in ready:
            ready.add("LAIR")
        worker_job = next(
            (
                j
                for j in self.book.jobs
                if j.kind in FOUNDATIONS and j.issued is not None and j.started is None
            ),
            None,
        )
        if self.temporary and self.temporary.update(ai, worker_job, self.emit):
            return
        busy = worker_job or (self.temporary and self.temporary.steps)
        if self.extra_gas.update(ai, self.book.jobs, self.costs, busy, self.emit):
            return
        if self.extra_gas.worker is not None:
            # One pending builder at a time, including the unscored Extractor.
            worker_job = self.extra_gas
        minerals = ai.minerals - (self.costs[worker_job.kind].minerals if worker_job else 0)
        due = list(self.book.due(loop))
        # A cancelled Extractor can leave a Drone over cap. Buildings and
        # Overlords must remain legal at zero or negative supply.
        supply_left = max(0, ai.supply_left)
        blocked = any(SUPPLY.get(j.kind, 0) > supply_left for j in due)
        if blocked:
            due = list(self.book.due(loop, supply_blocked=True))
            if (
                loop >= self.next_extra_supply
                and minerals >= 100
                and self.book.needs_extra_overlord(ai.supply_left, ai.supply_cap)
            ):
                # Only when every planned Overlord has finished. The extra Egg
                # earns no replay credit. Wait a full production cycle to retry.
                larva = next(
                    (u for u in ai.larva if u.tag not in ai.unit_tags_received_action), None
                )
                if larva and larva(ABILITIES["OVERLORD"]):
                    self.next_extra_supply = loop + round(20 * FPS)
                    self.emit("extra_supply", actor=larva.tag)
                    return
        for j in due:
            kind = j.kind
            if kind in REQUIRES and REQUIRES[kind] not in ready:
                continue
            if kind in {"CENTRIFICALHOOKS", "TUNNELINGCLAWS"} and "LAIR" not in ready:
                continue
            if SUPPLY.get(kind, 0) > supply_left:
                continue
            if kind in FOUNDATIONS:
                if worker_job:
                    continue
                actor = None
            else:
                actor = self.select_actor(j)
                if not actor:
                    continue
            price = self.costs[kind]
            if ai.vespene < price.vespene:
                continue
            # Reserve the next affordable tech/expansion instead of starving it
            # by continuously buying later 50-mineral Eggs during a delay.
            lead = 75 if kind == "HATCHERY" else 0
            if kind == "OVERLORDTRANSPORT":
                if worker_job:
                    continue
                available = await ai.client.query_available_abilities([actor])
                if ABILITIES[kind] not in available[0]:
                    j.retry = loop + 12
                    continue
            elif minerals < price.minerals - lead:
                break
            if kind in FOUNDATIONS:
                assigned = await self.sites.place(j)
                if not assigned:
                    if (
                        self.sites.adaptive
                        and kind == "HATCHERY"
                        and ai.workers
                        and minerals >= price.minerals
                        and self.sites.adaptive.blocked_base(j.index - 1, self.book.jobs, loop)
                    ):
                        self.sites.release()
                        self.sites.travel.pop(j.index, None)
                    self.emit("no_site", step=j.index, kind=kind, site=j.goal.site)
                    j.retry = loop + 22
                    continue
                j.assign(loop, *assigned)
            elif kind == "BANELING":
                wave = getattr(ai.motion, "natural_wave", None)
                if wave and j.goal.start <= wave.start + FPS:
                    return await self.morph_cohort(wave, j, actor, minerals)
                if not await morph_baneling(ai, actor, self.emit):
                    j.retry = self.bane_donors.reject(actor.tag, loop) if wave else loop + 22
                    continue
                if wave:
                    self.bane_donors.failures = 0
                j.assign(loop, actor.tag)
            elif actor(ABILITIES[kind]):
                j.assign(loop, actor.tag)
            else:
                j.retry = loop + 12
                continue
            self.emit("issued", step=j.index, kind=kind, actor=j.actor, target=j.target)
            return
