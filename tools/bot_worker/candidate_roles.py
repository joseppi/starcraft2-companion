"""One isolated adjustment for the *next* evaluation, unconnected to the recorded run.

The pinned bot's own safety checks, movement and inject ability remain authoritative.
This controller only selects roles. It never issues orders or starts a game.
"""

from ares.consts import UnitRole
from bot.managers.queen_role_controller import QueenRoleController
from sc2.data import Race
from sc2.player import Bot

from dark_worker import DarkQueenBot, prepare_session


class OpeningRoles(QueenRoleController):
    """Match Dark's first and third Queen assignments during an uncontested opening."""

    def update(self, creep_queens, defensive_queens, inject_queens, offensive_queens, aggressive):
        mediator = self.ai.mediator
        active = {queen.tag for queen in inject_queens}
        targets = self.inject_queen_to_th
        for tag in set(targets) - active:
            del targets[tag]

        if (
            self.ai.build_order_runner.build_completed
            or aggressive
            or offensive_queens
            or mediator.get_did_enemy_rush
            or mediator.get_main_ground_threats_near_townhall
            or mediator.get_main_air_threats_near_townhall
            or self.required_defenders
            or self.required_nydus_queens
        ):
            return super().update(
                creep_queens, defensive_queens, inject_queens, offensive_queens, aggressive
            )

        # At frames 2963 and 4171 Dark's first and third Queens appear at
        # the main and natural. The second Queen remains available for creep.
        queens = {
            q.tag: q for group in (defensive_queens, creep_queens, inject_queens) for q in group
        }
        maximum = 2 if len(queens) >= 3 else 1
        halls = sorted(
            (hall for hall in self.ai.townhalls if hall.is_ready),
            key=lambda hall: (hall.position.distance_to(self.ai.start_location), hall.tag),
        )[:maximum]

        # Keep valid pairs, including Queens temporarily moving to safety.
        # Reserve bases by their tag (the values in the bot's assignment map).
        pairs = {}
        free = {hall.tag: hall for hall in halls}
        for tag, base in targets.items():
            if base in free:
                pairs[tag] = base
                del free[base]
                del queens[tag]

        for hall in free.values():
            if not queens:
                break
            nearest = min(
                queens.values(),
                key=lambda q: (q.position.distance_to(hall.position), q.tag),
            )
            pairs[nearest.tag] = hall.tag
            del queens[nearest.tag]

        for tag in sorted(pairs.keys() - active):
            mediator.assign_role(tag=tag, role=UnitRole.QUEEN_INJECT)
        for tag in sorted(active - pairs.keys()):
            mediator.assign_role(tag=tag, role=UnitRole.QUEEN_DEFENCE)
        targets.clear()
        targets.update(pairs)

        # The manager's role snapshots predate this update. Do not assign
        # a newly reserved Queen to creep a second time in the same frame.
        self._manage_creep_role(
            [q for q in defensive_queens if q.tag not in pairs],
            [q for q in creep_queens if q.tag not in pairs],
        )


class OpeningCandidate(DarkQueenBot):
    async def on_start(self):
        await super().on_start()
        previous = self.queen_manager._queen_role_controller
        if type(previous) is not QueenRoleController or previous.inject_queen_to_th:
            raise RuntimeError("Review the Queen manager before replacing its controller")
        self.queen_manager._queen_role_controller = OpeningRoles(self)
        self._previous_pairs = {}

    async def on_step(self, iteration):
        await super().on_step(iteration)
        current = self.queen_manager._queen_role_controller.inject_queen_to_th
        if current != self._previous_pairs:
            self.trial.event(self.state.game_loop, "inject_roles", assignments=current)
            self._previous_pairs = current.copy()


def make_candidate(session_dir, *, game_step=2):
    """Construct a participant for separate evaluation. The original factory stays unchanged."""
    directory = prepare_session(session_dir, game_step=game_step)
    return Bot(Race.Zerg, OpeningCandidate(directory, game_step), name="QueenBot")
