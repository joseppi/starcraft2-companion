"""A paid, unscored Extractor when Adaptive loses the Zerg opening's rich gas."""

from math import dist

from companion.opponents.terrain import cells
from companion.opponents.tracker import FPS
from companion.opponents.zerg import FOUNDATIONS
from tools.replay_bots.schedule import nearby_miner

# Unknown resource types do not qualify. These are neutral IDs in the worker.
ORDINARY = {
    "VESPENEGEYSER",
    "SPACEPLATFORMGEYSER",
    "PROTOSSVESPENEGEYSER",
    "PURIFIERVESPENEGEYSER",
    "SHAKURASVESPENEGEYSER",
}
BUILDER_WAIT = round(6 * FPS)


def source_job(plan, adaptive, jobs):
    """Find the first rich Extractor, even if ordinary gas came earlier."""
    if (
        not adaptive
        or plan.get("race") != "Zerg"
        or not plan.get("source_map")
        or plan["source_map"] == plan["map_sha256"]
    ):
        return None
    for job in jobs:
        if job.kind == "EXTRACTOR":
            anchor = adaptive.pattern.anchors.get(job.index - 1)
            if anchor and anchor.role == "gas" and anchor.rich is True:
                return job
    return None


def support_well(ai, adaptive, job, previous):
    """Use actual resources and the current reservations after any base relocation."""
    wells = {tuple(g.position): g for g in ai.vespene_geyser}
    target = wells.get(job.goal.site)
    # Once construction starts the neutral can disappear from the observation.
    # Only a confirmed ordinary Extractor belonging to this player can replace it.
    if target is None:
        if not any(
            b.is_mine and b.type_id.name == "EXTRACTOR" and dist(b.position, job.goal.site) < 1
            for b in ai.all_gas_buildings
        ):
            return None
    elif target.type_id.name not in ORDINARY:
        return None
    board = adaptive.board
    occupied = [b.position for b in ai.all_gas_buildings]
    ready = [h.position for h in ai.townhalls if h.is_ready]
    for base in sorted(board.bases, key=lambda b: dist(b.center, ai.start_location)):
        if not any(dist(home, base.center) < 3.5 for home in ready):
            continue
        for point in sorted(base.gas, key=lambda p: (dist(base.center, p), p)):
            well = wells.get(point)
            if (
                not well
                or not well.is_visible
                or well.type_id.name not in ORDINARY
                or (previous is not None and point != previous)
                or point in adaptive.sites.tiles.values()
                or any(not area.isdisjoint(cells(point, 3)) for area in adaptive.claims.values())
                or any(dist(point, b) <= 3.5 for b in occupied)
                or ai.rejected.blocked(ai.state.game_loop, ai.gas_type, point)
                or not board.gas_access(adaptive.sites.home, point)
            ):
                continue
            return well
    return None


class ExtraGas:
    """One well, at most two attempts. Never insert an opening step or alter a time."""

    kind = "EXTRACTOR"

    def __init__(self, plan, adaptive, jobs, roles):
        self.job = source_job(plan, adaptive, jobs)
        self.adaptive = adaptive
        self.roles = roles
        self.site = self.worker = self.tag = None
        self.retry = self.attempts = 0

    def owns(self, unit):
        # Retain this site after timeout, death and handoff. A late observation
        # cannot satisfy the next replay Extractor, even with no worker left.
        if self.site is None:
            return False
        if self.tag == unit.tag or dist(self.site, unit.position) < 1:
            self.tag = unit.tag
            return True
        return False

    def release(self, ai):
        if self.worker is None:
            return
        actor = ai.unit_tag_dict.get(self.worker)
        self.worker = None
        if (
            actor
            and actor.type_id == ai.worker_type
            and actor.tag not in ai.mediator.get_building_tracker_dict
        ):
            actor.stop()
            ai.mediator.assign_role(tag=actor.tag, role=self.roles.GATHERING)

    def funded(self, ai, jobs, costs):
        loop = ai.state.game_loop
        remaining = [j for j in jobs if j.issued is None]
        # A dedicated Drone and three miners are expensive on a regular mineral
        # line. Leave one Drone's price in reserve on top of imminent orders.
        if len(ai.workers) < 16:
            return False
        # Even a failed attempt must time out before Opening.due needs a Drone.
        if any(
            j.kind in FOUNDATIONS
            and j.goal.start - round((10 if j.kind == "HATCHERY" else 3) * FPS)
            <= loop + BUILDER_WAIT
            for j in remaining
        ):
            return False
        soon = [j for j in remaining if j.goal.start <= loop + BUILDER_WAIT]
        reserve = 50 + sum(costs[j.kind].minerals for j in soon)
        if ai.minerals < costs[self.kind].minerals + reserve:
            return False
        # Avoid a speculative well for cheap research or a late transition.
        demand = sum(
            costs[j.kind].vespene
            for j in remaining
            if j.goal.start <= self.job.goal.end + 100 * FPS
        )
        return demand - ai.vespene >= 150

    def update(self, ai, jobs, costs, busy, emit):
        """Return True only for a new order. Missing or denied sites never stall the book."""
        if self.job is None:
            return False
        loop = ai.state.game_loop
        if self.worker is not None:
            if self.tag is not None or self.worker in ai.state.dead_units or loop >= self.timeout:
                self.release(ai)
                self.retry = loop + round(2 * FPS)
            return False
        if (
            self.tag is not None
            or busy
            or self.attempts >= 2
            or loop < self.retry
            or not self.job.goal.start - 12 * FPS <= loop < self.job.goal.end
            or ai.mediator.get_building_tracker_dict
            or not self.funded(ai, jobs, costs)
        ):
            return False
        well = support_well(ai, self.adaptive, self.job, self.site)
        if not well:
            return False
        miners = ai.mediator.get_units_from_role(
            role=self.roles.GATHERING, unit_type=ai.worker_type
        )
        worker = nearby_miner(
            (
                w
                for w in miners
                if not w.is_carrying_resource and w.tag not in ai.unit_tags_received_action
            ),
            ai.mediator.get_worker_to_mineral_patch_dict,
            well.position,
        )
        if not worker:
            return False
        # Directly target this visible well. Ares' generic builder can retarget
        # a contested site to a different geyser reserved by a future step.
        self.site = tuple(well.position)
        self.attempts += 1
        self.retry = loop + round(2 * FPS)
        accepted = bool(worker.build_gas(well, can_afford_check=True))
        emit("extra_gas_order", actor=worker.tag, site=self.site, accepted=accepted)
        if not accepted:
            return False
        self.worker = worker.tag
        self.timeout = loop + BUILDER_WAIT
        ai.mediator.remove_worker_from_mineral(worker_tag=worker.tag)
        ai.mediator.assign_role(tag=worker.tag, role=self.roles.CONTROL_GROUP_NINE)
        return True
