"""Post-opening production at established mineral lines in private field trials."""

from collections import Counter
from math import dist

MINING = {
    "COMMANDCENTER",
    "ORBITALCOMMAND",
    "PLANETARYFORTRESS",
    "NEXUS",
    "HATCHERY",
    "LAIR",
    "HIVE",
    "REFINERY",
    "EXTRACTOR",
    "ASSIMILATOR",
    "REFINERYRICH",
    "EXTRACTORRICH",
    "ASSIMILATORRICH",
}
TERRAN_PRODUCTION = {"FACTORY", "BARRACKS", "STARPORT"}
PRODUCTION = TERRAN_PRODUCTION | {"WARPGATE", "GATEWAY", "STARGATE", "ROBOTICSFACILITY"}


def capacity_sample(raw, kind):
    """Sample our own completed sites. An empty Warp Gate queue cannot prove idleness."""
    if kind not in MINING and kind not in PRODUCTION:
        return None
    if raw.build_progress < 1 or raw.is_flying:
        return None
    site = {"tag": raw.tag, "kind": kind, "xy": (raw.pos.x, raw.pos.y)}
    if kind in MINING:
        return dict(site, workers=raw.assigned_harvesters, ideal=raw.ideal_harvesters)
    if kind in TERRAN_PRODUCTION:
        site["addon"] = raw.add_on_tag
    else:
        site["powered"] = raw.is_powered
    if kind != "WARPGATE":
        site["queued"] = len(raw.orders)
    return site


def mineral_bases(ai):
    """Count landed, completed sites with resources, independently of worker saturation."""
    bases = {}
    for hall in ai.townhalls:
        if not hall.is_ready or hall.is_flying:
            continue
        site = next((p for p in ai.expansion_locations_list if dist(hall.position, p) < 6), None)
        if site is not None and any(
            m.is_visible and m.mineral_contents and dist(site, m.position) < 10
            for m in ai.mineral_field
        ):
            bases[site] = hall
    return bases


def next_facility(terran, bases, structures, *, scaled=False, waiting=()):
    """Ares can still grow busy production beyond these minimums."""
    if bases < 3:
        return None
    # Count foundations once, including a Gateway changing into a Warp Gate.
    counts = Counter(s.type_id.name for s in structures)
    if terran and scaled:
        # Keep a displaced building in the total. A blocked request for one
        # type must not prevent the other two types from catching up.
        targets = {"BARRACKS": 8, "FACTORY": 3, "STARPORT": 3}
        if bases == 3:
            targets.update(FACTORY=2, STARPORT=1)
        ratios = {
            kind: (counts[kind] + counts[kind + "FLYING"]) / goal
            for kind, goal in targets.items()
            if kind not in waiting
        }
        missing = [kind for kind in ratios if ratios[kind] < 1]
        return min(missing, key=ratios.get, default=None)
    if terran:
        if counts["BARRACKS"] < 8:
            return "BARRACKS"
        # A Reactor Factory cannot train Tanks. Keep it for Hellions.
        if (
            bases >= 4
            and sum(s.type_id.name == "FACTORY" and not s.has_reactor for s in structures) < 2
        ):
            return "FACTORY"
    elif counts["GATEWAY"] + counts["WARPGATE"] < 8:
        return "GATEWAY"
    elif bases >= 4 and counts["ROBOTICSFACILITY"] < 2:
        return "ROBOTICSFACILITY"
    return None


def macro_limit(ai):
    """Raise the ceiling on productive sites, independently of exhausted halls."""
    seconds = getattr(ai, "time", 0)
    return 4 + (seconds >= 600) + (seconds >= 750) + (seconds >= 960)


def growth(ai, lines, *, limit=None):
    """Worker goal and maximum total halls for the next single expansion."""
    if limit is None:
        limit = macro_limit(ai)
    workers = min(80, 22 * max(1, lines))
    transfer = getattr(ai, "expansion_transfer", None)
    if (
        lines >= limit
        or (limit == 2 and len(ai.townhalls) >= 3)
        or (transfer and transfer.pending)
        or any(h.is_flying or not h.is_ready for h in ai.townhalls)
    ):
        return workers, 0
    # The next site must still be a safe, unoccupied resource cluster. Ask
    # Ares for only one more hall even when several older ones have run dry.
    if lines >= 4 and (ai.supply_workers < 66 or ai.minerals < 800):
        return workers, 0
    if lines < 2 or ai.supply_workers >= (54 if lines >= 3 else 31):
        return workers, len(ai.townhalls) + 1
    return workers, 0


def expansion_site(ai, mediator, *, current=None):
    """Prefer a safe home-side resource cluster in the worker's path-distance order."""
    retry = getattr(ai, "expansion_retry", {})
    for site, _ in mediator.get_own_expansions:
        if current is not None:
            if site != current:
                continue
            # The lane checker recognizes the assigned object by identity.
            site = current
        if site in retry and ai.time < retry[site]:
            continue
        if any(dist(site, h.position) < 6 for h in ai.townhalls):
            continue
        if any(dist(site, ai.start_location) >= dist(site, p) for p in ai.enemy_start_locations):
            continue
        if ai.is_visible(site) and not any(
            m.mineral_contents and dist(site, m.position) < 10 for m in ai.mineral_field
        ):
            continue
        if any(
            e.is_visible and not e.is_hallucination and dist(e.position, site) < 16
            for pool in (ai.enemy_units, ai.enemy_structures)
            for e in pool
        ):
            continue
        if (
            mediator.is_position_safe(grid=mediator.get_ground_grid, position=site)
            and not ai.location_is_blocked(mediator, site)
            and mediator.can_place_structure(position=site, structure_type=ai.base_townhall_type)
        ):
            return site
    return None


def field_growth(ai):
    """Only private Terran and Protoss growth after the replay hands off."""
    if not ai.opening or not ai.opening.end_reason or ai.director or ai.race.name == "Zerg":
        return False
    groups = ai.motion.groups
    return ai.motion.ground_commitment or bool(groups and groups.strategy == "Macro")


class FieldBuilder:
    """Follow the accepted task object even when Ares replaces a dead worker."""

    def __init__(self, task, worker, site, now):
        self.task = task
        self.worker = worker.tag
        self.site = site
        self.distance = dist(worker.position, site)
        self.progress = now

    def review(self, manager):
        ai = manager.ai
        tag = next((k for k, v in manager.building_tracker.items() if v is self.task), None)
        if (
            tag is None
            or self.task["target"] != self.site
            or self.task["id"] != ai.base_townhall_type
            or not field_growth(ai)
        ):
            return None
        worker = ai.unit_tag_dict.get(tag)
        if any(not h.is_flying and dist(h.position, self.site) < 1.5 for h in ai.townhalls):
            return None
        if not worker:
            if ai.time - self.progress >= 20:
                manager.remove_unit(tag)
                return None
            return self
        if tag != self.worker:
            self.worker = tag
            self.progress = ai.time
            self.distance = dist(worker.position, self.site)
        if worker.is_constructing_scv:
            return self
        remaining = dist(worker.position, self.site)
        if remaining <= self.distance - 1:
            self.progress = ai.time
            self.distance = remaining
        stalled = ai.time - self.progress >= 20
        transfer = ai.expansion_transfer
        reserved = (transfer and transfer.pending) or any(
            h.is_flying or not h.is_ready for h in ai.townhalls
        )
        limit = 2 if ai.motion.ground_commitment else macro_limit(ai)
        reserved = reserved or len(mineral_bases(ai)) >= limit
        mediator = manager.manager_mediator
        if (
            not reserved
            and not stalled
            and not ai.building_worker_blocked_by_burrowed_unit(tag, self.site)
            and expansion_site(ai, mediator, current=self.site) is not None
        ):
            return self
        # A queued build may outlive its tracker. Cancel only our own target.
        if (
            worker.order_target == self.site
            and tag not in ai.unit_tags_received_action
            and worker.orders
            and worker.orders[0].ability.id.name
            in {"MOVE", "MOVE_MOVE", "TERRANBUILD_COMMANDCENTER", "PROTOSSBUILD_NEXUS"}
        ):
            worker.stop()
        if not reserved:
            ai.expansion_retry[self.site] = ai.time + 45
        replacement = None
        if not reserved and not stalled and tag not in ai.unit_tags_received_action:
            replacement = ai.get_next_expansion_location(mediator, field_retry=True)
        ai.event(
            "field_builder",
            actor=tag,
            site=tuple(self.site),
            stalled=stalled,
            replacement=tuple(replacement) if replacement else None,
        )
        if replacement is None:
            manager.remove_unit(tag)
            return None
        self.task["target"] = replacement
        return FieldBuilder(self.task, worker, replacement, ai.time)
