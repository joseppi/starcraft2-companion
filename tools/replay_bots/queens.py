"""Use the opening's injection sites while leaving control of individual Queens to QueenBot."""

from math import dist

from ares.consts import UnitRole
from candidate_roles import OpeningRoles

from companion.opponents.rules import point_for
from companion.opponents.tracker import FPS
from tools.replay_bots.ling_roach import keep_queens_home


class Roles(OpeningRoles):
    def __init__(self, ai, plan):
        super().__init__(ai)
        self.next_roles = 0
        self.sites = [
            (at, point_for(plan, ai.start_location, xy, "HATCHERY", ai.expansion_locations_list))
            for at, xy in plan.get("injects", ())
        ]

    def update(self, creep_queens, defensive_queens, inject_queens, offensive_queens, aggressive):
        ai = self.ai
        motion = getattr(ai, "motion", None)
        if keep_queens_home(motion) and ai.opening.end_reason:
            for queen in offensive_queens:
                ai.mediator.assign_role(tag=queen.tag, role=UnitRole.QUEEN_DEFENCE)
            return self.continue_injects(creep_queens, defensive_queens, inject_queens)
        if ai.build_order_runner.build_completed and getattr(ai, "director", None):
            return self.continue_injects(creep_queens, defensive_queens, inject_queens)
        adapted = getattr(ai, "adaptive", None)
        due = [
            adapted.sites.bases[adapted.pattern.injects[i]] if adapted else xy
            for i, (at, xy) in enumerate(self.sites)
            if at <= ai.state.game_loop + 5 * FPS
        ]
        if ai.build_order_runner.build_completed or len(due) < 2:
            return super().update(
                creep_queens, defensive_queens, inject_queens, offensive_queens, aggressive
            )
        # The baseline can devote its second Queen to creep even if the
        # replay relies on two simultaneous injects. Only change assignments.
        # QueenBot still prioritizes safety and shooting a nearby attacker.
        homes = list(ai.townhalls.ready)
        available = {
            q.tag: q for group in (creep_queens, defensive_queens, inject_queens) for q in group
        }
        active = {q.tag for q in inject_queens}
        targets = self.inject_queen_to_th
        pairs = {}
        for site in due:
            if not homes or not available:
                break
            hall = min(homes, key=lambda h: dist(h.position, site))
            if dist(hall.position, site) > 4:
                continue
            queen = min(
                available.values(),
                key=lambda q: (
                    targets.get(q.tag) != hall.tag,
                    dist(q.position, hall.position),
                    q.tag,
                ),
            )
            pairs[queen.tag] = hall.tag
            homes.remove(hall)
            del available[queen.tag]
        for tag in pairs.keys() - active:
            ai.mediator.assign_role(tag=tag, role=UnitRole.QUEEN_INJECT)
        for tag in active - pairs.keys():
            ai.mediator.assign_role(tag=tag, role=UnitRole.QUEEN_DEFENCE)
        targets.clear()
        targets.update(pairs)
        self._manage_creep_role(
            [q for q in defensive_queens if q.tag not in pairs],
            [q for q in creep_queens if q.tag not in pairs],
        )

    def continue_injects(self, creep, defenders, injectors):
        """The all-Queen strategy drops injectors at five bases. Ours needs larvae."""
        from .replay_zerg import injection_pairs

        ai = self.ai
        if ai.state.game_loop < self.next_roles:
            return
        self.next_roles = ai.state.game_loop + round(1.5 * FPS)
        queens = [*creep, *defenders, *injectors]
        pairs = injection_pairs(queens, ai.townhalls.ready, self.inject_queen_to_th)
        if pairs != self.inject_queen_to_th:
            ai.event("inject_roles", assignments=pairs)
            self.inject_queen_to_th.clear()
            self.inject_queen_to_th.update(pairs)
        spare = next((q.tag for q in queens if q.tag not in pairs), None)
        spread = spare if spare and self.required_creep_spreaders else None
        # Change only the assignments. QueenBot still decides whether each
        # Queen should first dodge, defend herself or use her inject.
        for actors, role in (
            (creep, UnitRole.QUEEN_CREEP),
            (defenders, UnitRole.QUEEN_DEFENCE),
            (injectors, UnitRole.QUEEN_INJECT),
        ):
            for queen in actors:
                wanted = UnitRole.QUEEN_DEFENCE
                if queen.tag in pairs:
                    wanted = UnitRole.QUEEN_INJECT
                elif queen.tag == spread:
                    wanted = UnitRole.QUEEN_CREEP
                if wanted != role:
                    ai.mediator.assign_role(tag=queen.tag, role=wanted)
