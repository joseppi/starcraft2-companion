"""Grounded resource assignments for reviewed Terran Macro games."""

from math import dist


def terran_mining(ai):
    groups = getattr(getattr(ai, "motion", None), "groups", None)
    return bool(
        groups
        and groups.strategy == "Macro"
        and ai.race.name == "Terran"
        and ai.opening
        and ai.opening.end_reason
        and not ai.director
    )


def landed(hall):
    # The flying type can persist briefly after the flag clears.
    return hall.is_ready and not hall.is_flying and not hall.type_id.name.endswith("FLYING")


class MiningView:
    """Narrow the Ares assignment and return queries without changing the participant."""

    def __init__(self, ai):
        self.bot = ai
        self.townhalls = ai.townhalls.filter(landed)
        self.ready_townhalls = self.townhalls
        # Ares memoizes this query on the bot, including pre-handoff queries.
        self._frame_available_minerals = -1

    def __getattr__(self, key):
        return getattr(self.bot, key)


def reconcile(manager, halls):
    """Repair only assignments whose resource no longer has a working drop-off."""
    homes = manager.worker_tag_to_townhall_tag
    for assignments, radius, remove in (
        (manager.worker_to_mineral_patch_dict, 10, manager.remove_worker_from_mineral),
        (manager.worker_to_geyser_dict, 12, manager._remove_worker_from_vespene),
    ):
        for tag, resource in list(assignments.items()):
            node = manager.ai.unit_tag_dict.get(resource)
            if node is None:
                remove(tag)
                continue
            home = min(halls, key=lambda h: dist(h.position, node.position), default=None)
            if home is None or dist(home.position, node.position) >= radius:
                remove(tag)
            else:
                homes[tag] = home.tag
    # Vendor destruction cleanup can remove a resource before its home mapping.
    for tag in list(homes):
        if (
            tag not in manager.worker_to_mineral_patch_dict
            and tag not in manager.worker_to_geyser_dict
        ):
            del homes[tag]


class Gathering:
    """Keep Ares safety and mining orders, except for stranded cargo."""

    def __init__(self, ai, mediator, retry):
        self.ai = ai
        self.mediator = mediator
        self.retry = retry

    def __getattr__(self, key):
        return getattr(self.mediator, key)

    def get_units_from_role(self, **kwargs):
        return self.mediator.get_units_from_role(**kwargs).filter(self.available)

    def available(self, worker):
        ai = self.ai
        tag = worker.tag
        if tag in ai.unit_tags_received_action or tag in self.mediator.get_building_tracker_dict:
            return False
        if not worker.is_carrying_resource:
            self.retry.pop(tag, None)
            return True
        if not ai.townhalls or not (
            worker.is_idle
            or (
                worker.is_returning
                and worker.order_target
                and worker.order_target not in ai.townhalls.tags
            )
        ):
            return True
        if not all(
            self.mediator.is_position_safe(grid=grid, position=worker.position)
            for grid in (self.mediator.get_ground_grid, self.mediator.get_ground_avoidance_grid)
        ):
            return True
        home = min(ai.townhalls, key=lambda h: dist(h.position, worker.position))
        previous = self.retry.get(tag)
        if previous is None or previous[0] != home.tag or ai.time >= previous[1]:
            worker.smart(home)
            self.retry[tag] = (home.tag, ai.time + 1)
        return False
