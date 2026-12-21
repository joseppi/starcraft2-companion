"""Late economy for reviewed Ling/Bane Macro against Terran."""

from math import dist


def active(ai):
    motion = getattr(ai, "motion", None)
    return bool(
        getattr(motion, "ling_bane_macro", False)
        and getattr(getattr(motion, "groups", None), "strategy", None) == "Macro"
        and not motion.ling_roach
        and not motion.all_in
        and not motion.committed_swarm
        and not getattr(ai, "director", None)
        and ai.opening.end_reason
        and ai.build_order_runner.build_completed
        and ai.time >= 540
    )


def patches(ai, site):
    return sum(
        m.is_visible
        and not m.is_snapshot
        and m.mineral_contents > 0
        and dist(site, m.position) < 10
        for m in ai.mineral_field
    )


def next_site(ai, mediator):
    from tools.replay_bots.field_economy import expansion_site

    for site, _ in mediator.get_own_expansions:
        if ai.is_visible(site) and patches(ai, site) < 5:
            continue
        if expansion_site(ai, mediator, current=site) is not None:
            return site
    return None


class Growth:
    def __init__(self):
        self.bio_until = self.tanks_until = self.next_base = 0
        self.short_since = None

    def observe(self, ai):
        bio = 0
        for unit in ai.enemy_units:
            if not unit.is_visible or unit.is_memory or unit.is_snapshot or unit.is_hallucination:
                continue
            kind = unit.type_id.name
            if kind in {"SIEGETANK", "SIEGETANKSIEGED"}:
                self.tanks_until = ai.time + 60
            if kind in {"MARINE", "MARAUDER"}:
                bio += 1
        if bio >= 6:
            self.bio_until = ai.time + 60
        if ai.minerals < 1000 or ai.supply_left < 8 or len(ai.larva) >= 2:
            self.short_since = None
        elif self.short_since is None:
            self.short_since = ai.time

    def targets(self, ai, halls):
        """Replace thin lines, retaining their remaining mining and inject capacity."""
        lines = [patches(ai, h.position) for h in halls]
        gas = sum(g.is_ready and g.vespene_contents > 0 for g in ai.gas_buildings)
        workers = max(22, min(80, 2 * sum(lines) + 3 * gas))
        productive = sum(n >= 4 for n in lines)
        desired = min(5, 1 + int(ai.supply_workers) // 16)
        # One additional production site under sustained unsatisfied demand.
        if (
            ai.supply_workers >= 64
            and ai.supply_army >= 40
            and self.short_since is not None
            and ai.time - self.short_since >= 8
        ):
            desired = 6
        # Do not keep replacing thin lines when 36 patches still support
        # the worker cap with three Extractors.
        replace = productive < desired and (sum(lines) < 36 or len(halls) < desired)
        if (
            len(halls) >= 8
            or len(ai.townhalls) != len(halls)
            or ai.time < self.next_base
            or ai.minerals < 500
            or ai.supply_army < 24
        ):
            replace = False
        return workers, len(halls) + int(replace)

    def hydras(self, ai):
        if ai.time >= self.bio_until:
            return 0
        return 6 if ai.time < self.tanks_until else 12
