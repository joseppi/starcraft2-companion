"""Recognize and reproduce the short-lived Extractors in 15-Drone openings."""

from math import dist

from companion.opponents.tracker import FPS
from tools.queenbot_replay import FOUNDATIONS


def supply_drones(jobs, excluded):
    """Infer a temporary supply slot only from a blocked prefix and skipped Extractors."""
    budget = excluded.get("EXTRACTOR", 0) if isinstance(excluded, dict) else 0
    if type(budget) is not int or budget < 1:
        return []
    steps = []
    left = 2  # 12 Drones, one Hatchery and one Overlord
    for j in jobs:
        if j.goal.start > 50 * FPS or j.kind == "OVERLORD" or len(steps) >= min(2, budget):
            break
        if j.kind == "DRONE":
            if left == 0:
                steps.append(j)
            left -= 1
        elif j.kind in FOUNDATIONS:
            left += 1
        else:
            break
    return steps


class TemporaryExtractor:
    """Reserve one home geyser, start the scheduled Egg and cancel only our own foundation."""

    def __init__(self, jobs, excluded):
        self.steps = supply_drones(jobs, excluded)
        self.active = None
        self.building = None
        self.retry = 0

    def update(self, ai, builder, emit):
        """Return to the normal supply scheduler on any failed or expired attempt."""
        if not self.steps and self.active is None:
            return False
        from ares.consts import UnitRole
        from sc2.ids.ability_id import AbilityId as A

        loop = ai.state.game_loop
        if self.active is not None:
            return self.finish(ai, loop, emit, A, UnitRole)

        j = self.steps[0]
        if j.issued is not None or loop > j.goal.start + 7 * FPS or ai.supply_cap != 14:
            self.steps.pop(0)
            return False
        if loop < j.goal.start - 3 * FPS or ai.supply_left > 0:
            return False
        if builder:
            # The preceding expansion must consume its Drone first.
            return True
        if ai.supply_left < 0:
            return False
        if ai.minerals < 75 or not ai.larva:
            return True
        self.steps.pop(0)
        free = [
            g
            for g in ai.vespene_geyser
            if g.is_visible
            and dist(g.position, ai.start_location) < 11
            and all(dist(g.position, b.position) > 3.5 for b in ai.all_gas_buildings)
        ]
        if not free:
            return False
        target = min(
            free, key=lambda g: min((dist(w.position, g.position) for w in ai.workers), default=100)
        )
        worker = ai.mediator.select_worker(target_position=target.position, force_close=True)
        if not worker or worker.tag in ai.unit_tags_received_action or not worker.build_gas(target):
            return False
        ai.mediator.assign_role(tag=worker.tag, role=UnitRole.CONTROL_GROUP_NINE)
        self.active = j
        self.worker = worker.tag
        self.site = target.position
        self.start = loop
        self.building = None
        emit("temporary_extractor", actor=worker.tag, drone=j.index, site=tuple(self.site))
        return True

    def finish(self, ai, loop, emit, ability, role):
        j = self.active
        # The opening is paused during this operation. No replay Extractor can
        # be assigned or credited until the temporary building has gone.
        gas = next(
            (
                b
                for b in ai.all_gas_buildings
                if b.is_mine and dist(b.position, self.site) < 1 and self.building in (None, b.tag)
            ),
            None,
        )
        if not gas or gas.is_ready:
            if not self.building and loop < self.start + 7 * FPS:
                return True
            if (worker := ai.unit_tag_dict.get(self.worker)) and worker.type_id == ai.worker_type:
                if not self.building:
                    worker.stop()
                ai.mediator.assign_role(tag=worker.tag, role=role.GATHERING)
            emit("temporary_end", drone=j.index, tag=self.building, removed=gas is None)
            self.active = None
            return False
        if self.building is None:
            self.building = gas.tag
            self.began = loop
            emit("temporary_foundation", drone=j.index, tag=gas.tag, site=tuple(gas.position))
        if j.issued is None and loop < self.began + 3 * FPS:
            larva = next((u for u in ai.larva if u.tag not in ai.unit_tags_received_action), None)
            if (
                larva
                and ai.supply_left > 0
                and ai.minerals >= 50
                and larva(ability.LARVATRAIN_DRONE)
            ):
                j.assign(loop, larva.tag)
                emit("issued", step=j.index, kind=j.kind, actor=j.actor, target=None)
            return True
        if j.started is None and loop < self.began + 4 * FPS:
            return True
        if loop >= self.retry and gas(ability.CANCEL_BUILDINPROGRESS):
            self.retry = loop + round(FPS)
            emit("temporary_cancel", drone=j.index, tag=gas.tag)
        return True
