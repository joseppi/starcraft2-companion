"""Observed footprints on the original spawn, then short legal alternatives."""

from contextlib import contextmanager
from itertools import batched, chain
from math import dist

from ares.behaviors.macro import Mining
from ares.consts import ID, TARGET, UnitRole
from ares.managers.building_manager import BuildingManager as BaseBuildingManager
from ares.managers.placement_manager import PlacementManager as BasePlacementManager
from ares.managers.resource_manager import ResourceManager as BaseResourceManager
from s2clientprotocol import error_pb2
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.position import Point2

from companion.opponents.rules import GAS, PRODUCTION, point_for
from companion.opponents.rules import footprint_radius as radius
from companion.opponents.terrain import grid_point
from companion.opponents.tracker import BASES, FPS
from tools.replay_bots.field_economy import FieldBuilder, field_growth
from tools.replay_bots.field_mining import Gathering, MiningView, reconcile, terran_mining
from tools.replay_bots.production_sites import (
    arriving_builder,
    reactor_partner,
    swap_reservations,
    terran_lanes,
)
from tools.replay_bots.schedule import (
    awaiting_lift,
    blocking_minerals,
    blocks_landing,
    departing_footprint,
    first_lifts,
    fits_formation,
    future_pads,
    incoming_pads,
    independent_sites,
    nearby_miner,
    probe_predecessor,
    recovery_builder,
    replaces_lost_base,
    requires_pad,
)


class ExpansionClearance:
    """Mine small map blockers before an intended expansion, with ordinary workers."""

    def __init__(self, ai, plan):
        self.ai = ai
        self.pending = {}
        self.workers = {}
        self.ready_after = {}
        self.next = 0
        self.sites = set()
        if plan.get("adaptive"):
            # Adapted expansions use clear resource clusters. No blocker micro.
            return
        for i, g in enumerate(plan["goals"], 1):
            # A Terran expansion can arrive by air after being built at home.
            if g["kind"] not in BASES | {"ORBITALCOMMAND"} or g.get("op", "build") not in {
                "build",
                "land",
            }:
                continue
            site = point_for(
                plan, ai.start_location, g["site"], g["kind"], ai.expansion_locations_list
            )
            for f in blocking_minerals(site, ai.mineral_field):
                self.pending.setdefault(tuple(f.position), (i, g["start"], site))
        self.sites = {site for _, _, site in self.pending.values()}

    def clearing(self, site):
        return self.ai.state.game_loop < self.ready_after.get(site, 0) or any(
            target == site for _, _, target in self.pending.values()
        )

    def update(self):
        ai = self.ai
        loop = ai.state.game_loop
        if not self.pending or loop < self.next:
            return
        self.next = loop + 12
        for xy, (step, start, site) in list(self.pending.items()):
            if loop < start - 24 * FPS and not ai.opening.end_reason:
                continue
            worker = ai.unit_tag_dict.get(self.workers.get(xy))
            field = next(
                (f for f in blocking_minerals(site, ai.mineral_field) if tuple(f.position) == xy),
                None,
            )
            if not field or ai.opening.end_reason or loop > start + 24 * FPS:
                self.pending.pop(xy)
                if not field:
                    self.ready_after[site] = loop + round(FPS)
                    ai.event("patch_gone", step=step, site=xy)
                if worker and worker.type_id == ai.worker_type:
                    ai.mediator.assign_role(tag=worker.tag, role=UnitRole.GATHERING)
                continue
            if worker and worker.type_id == ai.worker_type and worker.is_carrying_resource:
                # The first five minerals must travel home. Reissuing Gather
                # interrupts that trip indefinitely. Free this worker and let
                # an empty one remove the rest of the patch.
                ai.mediator.assign_role(tag=worker.tag, role=UnitRole.GATHERING)
                self.workers.pop(xy)
                worker = None
            if not worker or worker.type_id != ai.worker_type:
                worker = ai.mediator.select_worker(target_position=field.position, force_close=True)
                if not worker:
                    continue
                ai.mediator.assign_role(tag=worker.tag, role=UnitRole.CONTROL_GROUP_NINE)
                self.workers[xy] = worker.tag
                worker.move(field.position)
                ai.event("clear_site", step=step, actor=worker.tag, site=xy)
            elif field.is_visible and worker.order_target != field.tag:
                if worker.gather(field):
                    ai.event(
                        "clear_patch",
                        step=step,
                        actor=worker.tag,
                        site=xy,
                        minerals=field.mineral_contents,
                    )
            elif worker.is_idle and not field.is_visible:
                worker.move(field.position)


def check_denial(ai, command, result):
    """Handle immediate build failures the normal Ares observation does not include."""
    if result not in {
        error_pb2.Error,
        error_pb2.CantFindPlacementLocation,
        error_pb2.CantBuildOnThat,
        error_pb2.CantBuildLocationInvalid,
        error_pb2.CantBuildOnDenseTerrain,
        error_pb2.CantBuildTooFarFromBuildPowerSource,
    } and not (getattr(ai, "adaptive", None) and result == error_pb2.CantBuildTooCloseToResources):
        return
    loop = ai.state.game_loop
    manager = ai.manager_hub.building_manager
    for tag in command.unit_tags:
        task = manager.building_tracker.get(tag)
        worker = ai.unit_tag_dict.get(tag)
        if not task or not worker or worker.is_constructing_scv:
            continue
        kind, target = task[ID], task[TARGET]
        ability = ai.game_data.units[kind.value].creation_ability
        if (
            not target
            or not ability
            or command.ability_id
            not in {
                ability.id.value,
                ability.exact_id.value,
            }
        ):
            continue
        site = target.position
        if any(b.type_id == kind and dist(b.position, site) < 1 for b in ai.structures):
            continue
        if kind == ai.gas_type:
            if command.target_unit_tag != getattr(target, "tag", None):
                continue
            # A fog snapshot and a revealed geyser can have different tags.
            live = next((g for g in ai.vespene_geyser if g.is_visible and g.position == site), None)
            if live and live.tag != target.tag:
                task[TARGET] = live
                ai.event("refresh_geyser", actor=tag, site=tuple(site))
                continue
        else:
            if not command.HasField("target_world_space_pos"):
                continue
            xy = command.target_world_space_pos
            if dist((xy.x, xy.y), site) > 0.1:
                continue
        if ai.rejected.failed(loop, tag, kind, site, gas=kind == ai.gas_type):
            # During an opening, reconcile notices the missing pending order
            # and retries locally. Later the macro controller requests a new
            # location instead of tying the same worker to a failed tile.
            manager.remove_unit(tag)
            ai.event("invalid_site", actor=tag, kind=kind.name, site=tuple(site), code=result)


class FieldMining(Mining):
    def execute(self, ai, config, mediator):
        if not terran_mining(ai):
            return super().execute(ai, config, mediator)
        manager = ai.manager_hub.resource_manager
        view = manager.mining_view()
        workers = Gathering(view, mediator, manager.cargo_retry)
        return super().execute(view, config, workers)


class ResourceManager(BaseResourceManager):
    """Keep Ares assignments and let six-patch bases supply local builders and gas."""

    hall_sites = None

    def mining_view(self):
        view = MiningView(self.ai)
        sites = {h.tag: tuple(h.position) for h in view.townhalls}
        if self.hall_sites is None:
            self.cargo_retry = {}
        if self.hall_sites != sites:
            reconcile(self, view.townhalls)
            self.hall_sites = sites
        return view

    async def update(self, iteration):
        if not terran_mining(self.ai):
            return await super().update(iteration)
        # Reconcile on lift even between the vendor's assignment ticks.
        view = self.mining_view()
        await super().update(iteration)
        self.cached_townhalls = view.townhalls

    @contextmanager
    def mining_scope(self):
        # Only the synchronous manager calls see the filtered set. Neither the
        # participant nor the transfer controller loses sight of a flying hall.
        ai = self.ai
        if not isinstance(ai, MiningView) and terran_mining(ai):
            self.ai = self.mining_view()
        try:
            yield
        finally:
            self.ai = ai

    @property
    def available_minerals(self):
        with self.mining_scope():
            return super().available_minerals

    def _assign_workers(self, workers):
        with self.mining_scope():
            super()._assign_workers(workers)

    def _assign_worker_to_gas_buildings(self, gas_buildings):
        with self.mining_scope():
            super()._assign_worker_to_gas_buildings(gas_buildings)

    def select_worker(self, target_position, force_close=False, *args, **kwargs):
        ai = self.ai
        if getattr(target_position, "is_vespene_geyser", False) and (
            not target_position.is_visible
            or ai.rejected.blocked(ai.state.game_loop, ai.gas_type, target_position.position)
        ):
            return None
        if (
            force_close
            and not args
            and not kwargs
            and target_position is not None
            and getattr(ai, "director", None)
            and ai.director.goal
            and not any(h.is_ready and not h.is_flying for h in ai.townhalls)
        ):
            # Ares usually chooses a miner assigned to a patch. When the last
            # base dies, even idle workers can lose their patch assignment.
            gatherers = self.manager_mediator.get_units_from_role(
                role=UnitRole.GATHERING, unit_type=ai.worker_type
            )
            worker = recovery_builder(
                gatherers,
                target_position.position,
                set(self.manager_mediator.get_building_tracker_dict) | ai.unit_tags_received_action,
            )
            if worker:
                self.remove_worker_from_mineral(worker.tag)
                self._remove_worker_from_vespene(worker.tag)
            return worker
        if force_close and not args and not kwargs and ai.opening and not ai.opening.end_reason:
            target = target_position.position
            # Ares normally searches townhalls with eight patches first.
            # On Dynasty this can send every gas worker from the main.
            if any(
                b.is_ready
                and dist(b.position, target) < 14
                and ai.mineral_field.closer_than(10, b).amount < 8
                for b in ai.townhalls
            ):
                gatherers = self.manager_mediator.get_units_from_role(
                    role=UnitRole.GATHERING, unit_type=ai.worker_type
                )
                worker = nearby_miner(gatherers, self.worker_to_mineral_patch_dict, target)
                if worker:
                    self.remove_worker_from_mineral(worker.tag)
                    return worker
        return super().select_worker(target_position, force_close, *args, **kwargs)


class BuildingManager(BaseBuildingManager):
    """Distinguish synchronous Ares arrival checks from new site requests."""

    field_builder = None

    def build_with_specific_worker(self, worker, structure_type, pos, *args, **kwargs):
        accepted = super().build_with_specific_worker(worker, structure_type, pos, *args, **kwargs)
        if accepted and structure_type == self.ai.base_townhall_type and field_growth(self.ai):
            self.field_builder = FieldBuilder(
                self.building_tracker[worker.tag], worker, pos, self.ai.time
            )
        return accepted

    def _handle_construction_orders(self):
        placement = self.ai.manager_hub.placement_manager
        placement.checking_builders = True
        try:
            if self.field_builder:
                placement.expansion_review = self.field_builder
                self.field_builder = self.field_builder.review(self)
                placement.expansion_review = None
            super()._handle_construction_orders()
        finally:
            placement.expansion_review = None
            placement.checking_builders = False


class PlacementManager(BasePlacementManager):
    """Ares routes requests by class name. Keep its placement manager's name."""

    checking_builders = False
    expansion_review = None

    def production_lanes(self):
        # A second macro request can follow a worker assignment in the same frame.
        jobs = self.ai.mediator.get_building_tracker_dict
        key = self.ai.state.game_loop, tuple((job[ID], job[TARGET]) for job in jobs.values())
        if getattr(self, "lane_key", None) != key:
            self.lanes = terran_lanes(self.ai)
            self.lane_key = key
        return self.lanes

    def can_place_structure(self, position, structure_type, include_addon=False):
        if self.ai.rejected.blocked(self.ai.state.game_loop, structure_type, position.position):
            return False
        if not super().can_place_structure(position, structure_type, include_addon):
            return False
        exits = getattr(getattr(self.ai, "motion", None), "exits", None)
        if exits and structure_type.name not in GAS:
            return exits.allows(structure_type.name, position.position)
        # Replay-directed continuation checks its own candidate batches. Apply
        # the same protection to the regular Ares macro controller after handoff.
        if (
            self.ai.race.name == "Terran"
            and not self.ai.director
            and self.ai.opening
            and self.ai.opening.end_reason
            and structure_type.name not in GAS
        ):
            # A failed arrival may synchronously check hundreds of alternate
            # sites. They all use the shared grid including every reservation.
            tag = None
            if self.checking_builders:
                tag = arriving_builder(self.ai, structure_type, position)
                if tag is None and structure_type == U.COMMANDCENTER:
                    # Revalidate a travelling expansion without colliding with
                    # its own reservation. Equal candidate coordinates still block.
                    watch = self.expansion_review
                    if watch and watch.site is position:
                        tag = watch.worker
            if tag is None:
                lanes = self.production_lanes()
            else:
                lanes = terran_lanes(self.ai, arriving=tag)
            return lanes.allows(structure_type.name, position.position)
        return True

    def _find_placements_for_base_location(self, *, el, max_dist, kernel_shape, **options):
        # A tiny disconnected pocket on King's Cove is smaller than the 5x3
        # Terran stencil. SciPy's valid convolution cannot slide it there.
        area = self.manager_mediator.get_flood_fill_area(start_point=el, max_dist=max_dist)
        if not fits_formation(area, kernel_shape):
            self.ai.event("narrow_site", site=tuple(el), minimum=kernel_shape, tiles=len(area))
            return
        super()._find_placements_for_base_location(
            el=el, max_dist=max_dist, kernel_shape=kernel_shape, **options
        )


def nearby(origin, radius):
    yield origin
    for ring in range(1, radius + 1):
        for x, y in sorted(
            (
                (x, y)
                for x in range(-ring, ring + 1)
                for y in range(-ring, ring + 1)
                if max(abs(x), abs(y)) == ring
            ),
            key=lambda p: p[0] ** 2 + p[1] ** 2,
        ):
            yield origin.offset((x, y))


def overlaps(a, b, minimum):
    return abs(a[0] - b[0]) < minimum and abs(a[1] - b[1]) < minimum


class Placement:
    def __init__(self, ai, jobs, emit, extra_labs=()):
        self.ai = ai
        self.jobs = jobs
        self.emit = emit
        self.avoid = {}
        self.forward = {}
        self.next_notice = {}
        self.pads = {tuple(j.site) for j in jobs if j.op == "addon"}
        self.extra_labs = set(extra_labs)
        self.pads.update(tuple(j.site) for j in jobs if j.op == "build" and j.tag in extra_labs)
        self.lifts = first_lifts(jobs)
        self.adaptive = getattr(ai, "adaptive", None)
        self.last_offers = {}

    def remote(self, j):
        return (
            j.op == "build"
            and j.site
            and dist(j.site, self.ai.start_location)
            > 0.5 * dist(self.ai.start_location, self.ai.enemy_start_locations[0])
        )

    def move_out(self, loop, supply):
        ai = self.ai
        for j in self.jobs:
            if (
                j.issued is not None
                or j.op != "build"
                or (j.kind in GAS and not self.remote(j))
                or j.start > loop + round(40 * FPS)
            ):
                continue
            if j.index in self.forward:
                tag = self.forward[j.index]
                if (u := ai.unit_tag_dict.get(tag)) and u.type_id == ai.worker_type:
                    if u.is_idle and dist(u.position, j.site) > 4:
                        u.move(Point2(j.site))
                    continue
                self.forward.pop(j.index, None)
            target = Point2(j.site)
            busy = set(self.forward.values()) | set(ai.mediator.get_building_tracker_dict)
            # A Probe is free as soon as the foundation is observed. Keep it
            # near an expansion or proxy for follow-up structures such as
            # the Pylon powering the first warp-in at the third Nexus.
            remote = self.remote(j)
            if ai.race.name == "Protoss" and (remote or dist(target, ai.start_location) >= 30):
                prior = probe_predecessor(j, self.jobs, remote)
                if prior:
                    if prior.started is None and loop < j.start + 12 * FPS:
                        continue
                    probe = ai.unit_tag_dict.get(prior.actor)
                    if (
                        probe
                        and prior.started is not None
                        and probe.type_id == ai.worker_type
                        and dist(probe.position, target) < (16 if remote else 12)
                    ):
                        if probe.tag not in busy and probe.tag not in ai.unit_tags_received_action:
                            self.reserve(j, probe, target)
                            return
                        if loop < prior.started + FPS * 3:
                            continue
            if j.start + round(25 * FPS) < loop and not remote:
                continue
            distance = min(
                (
                    dist(w.position, target)
                    for w in ai.workers
                    if not w.is_constructing_scv and w.tag not in busy
                ),
                default=0,
            )
            if distance < 19 and not remote:
                continue
            # A remote Pylon can be the next source of supply. Send its
            # builder while earlier foundations still have to start.
            lead = 12 if j is supply and remote else 0
            if self.adaptive and distance > 18:
                # The closest worker may be at a different base. Use the
                # route estimate from home only when a home worker will travel.
                home = dist(target, ai.start_location)
                if distance >= home - 9:
                    distance += self.adaptive.detour(target)
            travel = min(39, distance / 3.45 + 2 + lead)
            if loop < j.start - round(FPS * travel):
                continue
            worker = ai.mediator.select_worker(target_position=target, force_close=True)
            if not worker:
                continue
            self.reserve(j, worker, target)
            return

    def reserve(self, j, worker, target):
        self.ai.mediator.assign_role(tag=worker.tag, role=UnitRole.CONTROL_GROUP_NINE)
        self.forward[j.index] = worker.tag
        worker.move(target)
        self.emit("depart", step=j.index, actor=worker.tag, site=j.site)

    def release_builder(self, index):
        tag = self.forward.pop(index, None)
        if tag in self.ai.unit_tag_dict:
            self.ai.mediator.assign_role(tag=tag, role=UnitRole.GATHERING)

    def release(self):
        for index in tuple(self.forward):
            self.release_builder(index)

    def stale_builder(self, j, worker, age, replacement):
        """Bound a rejected assignment without interrupting an actual build."""
        if not self.adaptive:
            return False
        if (
            replacement
            and j.kind not in GAS
            and replacement.position != j.target
            and not self.adaptive.allows(j.index - 1, j.kind, replacement.position)
        ):
            return True
        return bool(
            age > 8 * FPS
            and worker
            and j.target
            and dist(worker.position, j.target) < 6
            and self.ai.can_afford(U[j.kind])
            and (worker.is_idle or age > 16 * FPS)
        )

    def needs_pad(self, j):
        return (
            j.tag in self.extra_labs
            or requires_pad(j, self.jobs)
            or self.adaptive is not None
            and j.kind in PRODUCTION
            and not any(
                k.op == "addon" and k.site == j.site and k.start < j.start for k in self.jobs
            )
        )

    def automatic(self, j, site, powered):
        """Ask Ares for a conventional site without booking it before both grids agree."""
        ai = self.ai
        loop = ai.state.game_loop
        if (
            j.kind in BASES | GAS
            or not ai.manager_hub.placement_manager.placements_dict
            or loop < self.last_offers.get(j.index, 0)
        ):
            return None
        self.last_offers[j.index] = loop + round(FPS)
        local = min(self.adaptive.sites.bases, key=lambda p: dist(p, site))
        try:
            return ai.mediator.request_building_placement(
                base_location=Point2(local),
                structure_type=U[j.kind],
                closest_to=site,
                within_psionic_matrix=powered,
                production=j.kind in PRODUCTION,
                supply_depot=j.kind == "SUPPLYDEPOT",
                reserve_placement=False,
                find_alternative=False,
                wall=False,
            )
        except (ValueError, KeyError, IndexError, AssertionError, StopIteration) as exc:
            # Some small bases do not have a formation of the requested size.
            self.emit("no_formation", step=j.index, reason=type(exc).__name__)
            return None

    def adaptive_candidates(self, j, site, search):
        ai = self.ai
        record = self.adaptive
        idx = j.index - 1
        anchor = record.pattern.anchors.get(idx)
        if anchor and anchor.role == "town":
            yield site
            return
        powered = ai.race.name == "Protoss" and j.kind not in {"PYLON", "NEXUS", "ASSIMILATOR"}
        matrix = ai.state.psionic_matrix if powered else None
        if powered and not matrix.sources:
            return
        # If SC2 forced the Pylon to move, its future tech follows the actual
        # building. Always query the present power field, even at the planned tile.
        if powered and (provider := record.sites.powered_by.get(idx)) is not None:
            pylon = self.jobs[provider]
            if pylon.target and pylon.done is not None and not matrix.covers(site):
                delta = Point2(pylon.target) - Point2(pylon.site)
                site = site.offset(delta)
        offer = self.automatic(j, site, powered)
        near = bool(offer and dist(offer, site) <= 3 and j.kind != "PYLON")
        initial = (offer, site) if near else (site, offer)
        anchors = [site]
        if powered:
            anchors.extend(
                Point2(grid_point(src.position, int(2 * radius(j.kind))))
                for src in sorted(matrix.sources, key=lambda s: dist(s.position, site))[:3]
            )
        seen = set()
        need_pad = self.needs_pad(j)
        options = chain(initial, *(nearby(anchor, search) for anchor in anchors))
        if j.kind == "PYLON":
            # Keep the preflight site first. Only rank backups on a denial.
            options = chain((site,), record.pylon_backups(idx, options))
        for p in options:
            if not p or p in seen or not ai.in_map_bounds(p):
                continue
            seen.add(p)
            if powered and not matrix.covers(p):
                continue
            if not record.allows(idx, j.kind, p, addon=need_pad):
                continue
            yield p

    def warp_sites(self, j, units):
        """Warp only into observed power, outside future building footprints."""
        from tools.replay_bots.schedule import warp_tiles

        matrix = self.ai.state.psionic_matrix
        site = Point2(j.site)
        centers = [site]
        for src in sorted(matrix.sources, key=lambda s: dist(s.position, site))[:3]:
            centers.append(Point2(grid_point(src.position, 1)))
        choices = []
        seen = set()
        for center in centers:
            for p in warp_tiles(center, nearby(center, 3), units):
                if p in seen or not self.ai.in_map_bounds(p) or not matrix.covers(p):
                    continue
                seen.add(p)
                if self.adaptive.can_warp(p):
                    choices.append(p)
                    if len(choices) >= 32:
                        return choices
        return choices

    def mirrored_trial(self):
        ai = self.ai
        evidence = getattr(ai, "evidence", None)
        plan = getattr(evidence, "plan", None)
        return (
            not self.adaptive
            and plan
            and getattr(evidence, "stepped", False) is True
            and not getattr(ai, "director", None)
            and not getattr(ai.opening, "wall", None)
            and tuple(ai.start_location) == tuple(plan["other"])
        )

    def candidates(self, j, *, extra=False):
        ai = self.ai
        kind = U[j.kind]
        site = Point2(j.site)
        reserved = list(incoming_pads(j, self.jobs, ai.state.game_loop))
        repair = False
        depot_reservations = ()
        if (
            not extra
            and j.op == "build"
            and (j.kind in PRODUCTION or j.kind == "SUPPLYDEPOT")
            and self.mirrored_trial()
        ):
            future = list(future_pads(j, self.jobs, self.lifts))
            if j.kind == "SUPPLYDEPOT":
                # Lowering a Depot opens the path but never frees an add-on tile.
                depot_reservations = future
            else:
                repair = any(r == 1 and overlaps(site, target, 2.5) for target, r in future) or any(
                    u.type_id.name.endswith(("REACTOR", "TECHLAB"))
                    and overlaps(site, u.position, 2.5)
                    for u in ai.structures
                )
                # Mirrored gas anchors can occupy a padded producer's original body.
                # Keep the existing bounded repair and all client checks.
                if not repair and requires_pad(j, self.jobs):
                    repair = any(
                        u.type_id.name in GAS and overlaps(site, u.position, 3)
                        for u in ai.structures
                    )
        footprints = reserved.copy()
        for other in self.jobs:
            if other is j or (other.op != "build" and not (extra and other.op == "land")):
                continue
            if not extra and self.lifts and independent_sites(j, other, self.lifts):
                continue
            if not extra and j.kind in BASES and replaces_lost_base(j, other, ai.unit_tag_dict):
                continue
            # A vacated production tile may be reused by the same opening.
            if other.site == j.site and j.kind in PRODUCTION and other.kind in PRODUCTION:
                continue
            anchor = other.target or other.site
            footprints.append((anchor, radius(other.kind)))
            if extra or other.target or tuple(other.site) in self.pads:
                reserved.append((anchor, radius(other.kind)))
            if tuple(other.site) in self.pads:
                reserved.append(((anchor[0] + 2.5, anchor[1] - 0.5), 1))
        need_pad = self.needs_pad(j)
        search = 15 if extra else (5 if j.attempts < 2 else 9)
        if self.adaptive:
            # A spare producer needs five clear tiles across, including its
            # add-on. Search outward lazily on the first client denial.
            search = max(search, 16 if need_pad else 10)
        options = (
            self.adaptive_candidates(j, site, search) if self.adaptive else nearby(site, search)
        )
        for p in options:
            if not ai.in_map_bounds(p) or self.avoid.get(p, 0) > ai.state.game_loop:
                continue
            if ai.rejected.blocked(ai.state.game_loop, kind, p):
                continue
            if extra and (
                dist(p, site) < 8 or ai.get_terrain_height(p) != ai.get_terrain_height(site)
            ):
                continue
            if (
                depot_reservations
                and p != site
                and blocks_landing(p, False, depot_reservations, half_size=1)
            ):
                continue
            if repair and blocks_landing(p, need_pad, future):
                continue
            if any(overlaps(p, target, radius(j.kind) + r) for target, r in reserved):
                continue
            if need_pad:
                pad = p.offset((2.5, -0.5))
                if any(
                    overlaps(pad, target, r + 1)
                    for target, r in footprints
                    if target != j.site and (r != 1 or target != tuple(pad))
                ):
                    continue
                if any(
                    overlaps(pad, u.position, radius(u.type_id.name) + 1)
                    for u in ai.structures
                    if not u.is_flying
                ):
                    continue
            # The Ares grid can still include depleted mineral blockers. A
            # fresh placement query to SC2 is authoritative for this site.
            if p == site and j.kind in BASES:
                if not ai.motion.exits or ai.motion.exits.allows(j.kind, p):
                    yield p
                continue
            if not ai.mediator.can_place_structure(
                position=p, structure_type=kind, include_addon=need_pad
            ):
                continue
            if not self.adaptive and j.kind in PRODUCTION and (extra or p != site):
                lanes = ai.manager_hub.placement_manager.production_lanes()
                if not lanes.allows(j.kind, p) and not (
                    repair and dist(p, site) <= 3 and lanes.allows(j.kind, p, compact=True)
                ):
                    continue
            if (
                p != site
                and j.kind not in BASES
                and any(
                    dist(p, m.position) < 2.5 + radius(j.kind)
                    and any(
                        dist(b.position, m.position) < 10
                        and dist(p, b.position) < dist(m.position, b.position)
                        for b in ai.townhalls
                    )
                    for m in ai.mineral_field
                )
            ):
                continue
            yield p

    def blocked(self, j, worker, reason):
        """Bound diagnostic output when a site fails repeatedly across frames."""
        loop = self.ai.state.game_loop
        if (
            self.adaptive
            and j.kind in BASES
            and reason not in {"worker unavailable", "travel", "builder assignment"}
            and self.adaptive.blocked_base(j.index - 1, self.jobs, loop)
        ):
            self.release_builder(j.index)
            return False
        if loop >= self.next_notice.get(j.index, j.start):
            self.next_notice[j.index] = loop + round(8 * FPS)
            self.emit(
                "placement_wait",
                step=j.index,
                site=j.site,
                reason=reason,
                worker=tuple(worker.position) if worker else None,
            )
        return False

    async def place(self, j, *, extra=False):
        ai = self.ai
        if not extra and awaiting_lift(j, self.jobs, ai.state.game_loop):
            return False
        if (
            not extra
            and self.lifts
            and ai.director
            and ai.race.name == "Terran"
            and departing_footprint(
                j, self.jobs, ai.opening.link, ai.unit_tag_dict, ai.state.game_loop
            )
        ):
            return False
        kind = U[j.kind]
        site = Point2(j.site)
        if j.kind in BASES and ai.clearance.clearing(tuple(site)):
            return False
        worker = ai.unit_tag_dict.get(self.forward.get(j.index))
        if not worker:
            worker = ai.mediator.select_worker(target_position=site, force_close=True)
        if not worker or worker.tag in ai.unit_tags_received_action:
            return self.blocked(j, worker, "worker unavailable")
        if self.remote(j) and dist(worker.position, site) > 8:
            return self.blocked(j, worker, "travel")
        if j.kind in GAS:
            if ai.rejected.blocked(ai.state.game_loop, kind, site):
                return self.blocked(j, worker, "geyser retry")
            geysers = [
                g
                for g in ai.vespene_geyser
                if g.is_visible
                and dist(g.position, site) < 1.5
                and all(dist(g.position, e.position) > 3 for e in ai.all_gas_buildings)
            ]
            if not geysers:
                return self.blocked(j, worker, "geyser unavailable")
            # At a forward mineral line a Pylon can separate a Probe from
            # the geyser's center. Ares can keep issuing only point moves.
            # Let SC2 approach the visible unit using the actual build order.
            # Keep control until we see a foundation or time out, then let
            # normal worker assignment handle persistent obstruction.
            if j.kind == "ASSIMILATOR" and self.remote(j) and j.attempts < 2:
                if not ai.can_afford(kind) or not worker.build_gas(
                    geysers[0], can_afford_check=True
                ):
                    return self.blocked(j, worker, "gas order unavailable")
                if self.forward.get(j.index) != worker.tag:
                    ai.mediator.assign_role(tag=worker.tag, role=UnitRole.CONTROL_GROUP_NINE)
                    self.forward[j.index] = worker.tag
                j.actor = worker.tag
                j.target = tuple(geysers[0].position)
                self.emit("forward_gas", step=j.index, actor=j.actor, site=j.target)
                return True
            return self.assign(j, worker, geysers[0])
        replan = bool(self.adaptive and not extra and j.kind == "PYLON")
        result = await self.try_sites(j, worker, extra, replan)
        if result is None:
            # A new first Pylon changed unissued reservations. Check the new
            # locations immediately, once, then use the normal fallback search.
            result = await self.try_sites(j, worker, extra, False)
        return result

    async def try_sites(self, j, worker, extra, replan):
        ai = self.ai
        candidates = self.candidates(j, extra=extra)
        first = next(candidates, None)
        if replan and first != j.site and self.adaptive.replan_pylon(j.index - 1, self.jobs):
            return None
        if not first:
            return self.blocked(j, worker, "no candidate")
        ability = ai.game_data.units[U[j.kind].value].creation_ability
        reason = "no route"
        for i, group in enumerate(chain(((first,),), batched(candidates, 16))):
            if i >= 4:
                break
            if (
                not extra
                and not ai.director
                and (i or first != j.site)
                and awaiting_lift(j, self.jobs, ai.state.game_loop, relocating=True)
            ):
                # A detached Reactor can be usable before the lifting Factory's
                # former footprint is placeable. Do not lose the planned swap.
                cause = reason if first == j.site else "original tile unavailable"
                return self.blocked(j, worker, f"lift in progress ({cause})")
            results = await ai.client.query_building_placement(ability, list(group))
            if not i and results and results[0].name != "Success":
                reason = results[0].name
                if replan and self.adaptive.replan_pylon(j.index - 1, self.jobs):
                    return None
            legal = [p for p, r in zip(group, results, strict=True) if r.name == "Success"]
            if legal and self.needs_pad(j):
                # The terrain grid can look clear at a ramp while the client
                # rejects the adjacent two-by-two footprint. Check both now.
                depot = ai.game_data.units[U.SUPPLYDEPOT.value].creation_ability
                checked = await ai.client.query_building_placement(
                    depot, [p.offset((2.5, -0.5)) for p in legal]
                )
                legal = [p for p, r in zip(legal, checked, strict=True) if r.name == "Success"]
            if not legal:
                continue
            routes = await ai.client.query_pathings([[worker, p] for p in legal])
            for p, length in zip(legal, routes, strict=True):
                if length > 0 or dist(worker.position, p) < 1.5:
                    # Ares considers a ready structure within 1.5 tiles to
                    # mean "already built", including a departing flyer. Wait
                    # briefly instead of blacklisting a legal swap location.
                    if ai.race.name == "Terran" and any(
                        u.is_flying and dist(u.position, p) < 1.5 for u in ai.structures
                    ):
                        if ai.state.game_loop < j.start + 12 * FPS:
                            return False
                        continue
                    return self.assign(j, worker, p)
        return self.blocked(j, worker, reason)

    async def pad_available(self, producer):
        """Check the actual two-by-two footprint, including lowered Depots."""
        pad = producer.position.offset((2.5, -0.5))
        if not self.ai.in_map_bounds(pad):
            return False
        ability = self.ai.game_data.units[U.SUPPLYDEPOT.value].creation_ability
        result = await self.ai.client.query_building_placement(ability, [pad])
        return bool(result and result[0].name == "Success")

    async def swap_site(self, j, pos):
        """Leave the inherited lab to the Barracks and clear the Factory's new Reactor."""
        if j.kind != "FACTORY" or pos != j.site or not self.mirrored_trial():
            return None
        ai = self.ai
        partner = reactor_partner(j, self.jobs, ai.unit_tag_dict)
        if partner is None:
            return None
        sites = swap_reservations(j, partner, self.jobs, self.needs_pad)
        if sites is None:
            return None
        planned, reserved = sites
        lanes = terran_lanes(ai, planned=planned)
        candidates = (
            p
            for p in nearby(pos, 3)
            if dist(p, pos) <= 3
            and ai.in_map_bounds(p)
            and ai.in_map_bounds(p.offset((2.5, -0.5)))
            and not blocks_landing(p, True, reserved)
            and not ai.clearance.clearing(tuple(p))
            and not ai.rejected.blocked(ai.state.game_loop, U.FACTORY, p)
            and lanes.allows(j.kind, p, compact=True)
            and ai.mediator.can_place_structure(
                position=p, structure_type=U.FACTORY, include_addon=True
            )
        )
        return await self.query_pads(U.FACTORY, candidates)

    async def open_pad(self, j, origin, extended):
        """Find a legal production site after lifting a persistently blocked add-on."""
        ai = self.ai
        parent = j.kind.removesuffix("TECHLAB").removesuffix("REACTOR")
        kind = U[parent]
        distance = 12 if extended and self.adaptive else 7 if extended else 3
        candidates = (
            p
            for p in nearby(Point2(j.site), distance)
            if p != origin
            and ai.in_map_bounds(p)
            and ai.in_map_bounds(p.offset((2.5, -0.5)))
            and (dist(p, j.site) <= 3 or extended)
            and ai.manager_hub.placement_manager.production_lanes().allows(parent, p)
            and (
                not self.adaptive
                or (
                    self.adaptive.allows(j.index - 1, parent, p)
                    and ai.mediator.can_place_structure(
                        position=p, structure_type=kind, include_addon=True
                    )
                )
            )
        )
        return await self.query_pads(kind, candidates)

    async def query_pads(self, kind, candidates):
        ai = self.ai
        ability = ai.game_data.units[kind.value].creation_ability
        depot = ai.game_data.units[U.SUPPLYDEPOT.value].creation_ability
        for batch in batched(candidates, 16):
            buildings = await ai.client.query_building_placement(ability, list(batch))
            pads = await ai.client.query_building_placement(
                depot, [p.offset((2.5, -0.5)) for p in batch]
            )
            for p, b, pad in zip(batch, buildings, pads, strict=True):
                if b.name == pad.name == "Success":
                    return p
        return None

    def assign(self, j, worker, target):
        if self.ai.mediator.build_with_specific_worker(
            worker=worker, structure_type=U[j.kind], pos=target
        ):
            self.forward.pop(j.index, None)
            j.actor = worker.tag
            j.target = tuple(target.position)
            if self.adaptive and j.kind not in GAS:
                self.adaptive.reserve(j.index - 1, j.kind, j.target)
            return True
        return self.blocked(j, worker, "builder assignment")
