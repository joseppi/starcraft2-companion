"""Limits and priorities for Zerg after the opening releases control.

Only previously observed tech is restored. The Pool is always essential. These
decisions use our own units and completed structures, never the opponent's build.
"""

from math import dist

from companion.opponents.tracker import FPS

TECH = ("SPAWNINGPOOL", "ROACHWARREN", "BANELINGNEST", "HYDRALISKDEN", "SPIRE")
ARMY = (("HYDRALISKDEN", "HYDRALISK"), ("ROACHWARREN", "ROACH"), ("SPIRE", "MUTALISK"))


def missing_tech(seen, ready, pending):
    """Wait for prerequisite structures and for workers already on the way."""
    if "SPAWNINGPOOL" not in ready:
        return None if "SPAWNINGPOOL" in pending else "SPAWNINGPOOL"
    for name in TECH[1:]:
        if name not in seen or name in ready or name in pending:
            continue
        if name in {"SPIRE", "HYDRALISKDEN"} and not ready.intersection({"LAIR", "HIVE"}):
            continue
        return name
    return None


def queen_room(bases, live, pending):
    """Cover injects and a small support group. Account for queued Queens."""
    target = min(10, bases + 3)
    return max(0, min(2 - pending, target - live - pending)) if bases else 0


def expansion_limit(workers, depleted):
    """Replace exhausted mining bases without building a Hatchery on every site."""
    mining = min(6, max(2, 1 + workers // 16))
    return min(8, mining + depleted)


def trained_units(ready, counts):
    """Continue existing production. Prefer the least represented unlocked unit."""
    options = [kind for tech, kind in ARMY if tech in ready]
    options.sort(key=lambda kind: counts.get(kind, 0))
    if "SPAWNINGPOOL" in ready:
        # A healthy gas bank must not starve an existing Nest of morph targets.
        if (
            "BANELINGNEST" in ready
            and counts.get("ZERGLING", 0) < 6
            and not (counts.get("BANELING") or counts.get("BANELINGCOCOON"))
        ):
            options.insert(0, "ZERGLING")
        else:
            options.append("ZERGLING")
    return options


def spend_on_army(workers, mining_bases, stockpile, pending_workers, expanding):
    # At saturation save the next expansion's cost. With spare capacity allow
    # alternating army and worker batches rather than using every Larva on Drones.
    if workers < 16:
        return False
    if expanding and workers >= mining_bases * 20 and stockpile < 350:
        return False
    return workers >= min(30, 22 * max(1, mining_bases)) or pending_workers >= 2 or stockpile >= 350


def choose_larva(options, prices, supply, minerals, gas, room):
    """Spend only what's left after reservations. A Zergling order makes two."""
    for kind in options:
        if room < supply[kind]:
            continue
        price = prices(kind)
        if gas < price.vespene:
            continue
        # Don't keep buying Lings at 50 minerals when a Roach needs 75.
        return kind if minerals >= price.minerals else None
    return None


def reserved_tags(combat):
    """The first recorded wave keeps its own orders until the controller releases it."""
    wave = combat.wave
    if combat.stopped or wave.phase == "off":
        return set()
    if wave.phase == "waiting":
        return {job.tag for job in wave.jobs if job.done is not None}
    return wave.tags


class Recovery:
    """A placement request is not a foundation. Observe, retry, and try another base."""

    def __init__(self):
        self.seen = set()
        self.next_try = 0
        self.attempt = 0

    def observe(self, ready):
        self.seen.update(ready.intersection(TECH))

    async def place(self, ai, kind, emit):
        loop = ai.state.game_loop
        if (
            loop < self.next_try
            or len(ai.workers) < 2
            or not ai.can_afford(kind, check_supply_cost=False)
        ):
            return False
        self.next_try = loop + round(2 * FPS)
        mediator = ai.mediator
        grid = mediator.get_ground_grid
        homes = sorted(ai.townhalls.ready, key=lambda h: dist(h.position, ai.start_location))
        if not homes:
            return False
        cycle, start = divmod(self.attempt, len(homes))
        self.attempt += 1
        # Ares marks occupied footprints, including our own Hatcheries, as
        # impassable. Check danger on the actual candidate, never the base tile.
        # Bound placement queries per step and vary the search after a rejection.
        for hall in (homes[start:] + homes[:start])[:2]:
            near = hall.position.towards(ai.game_info.map_center, (6, 4, 8)[cycle % 3])
            point = await ai.find_placement(kind, near, max_distance=10, random_alternative=False)
            if (
                not point
                or not ai.has_creep(point)
                or (
                    getattr(ai, "director", None)
                    and ai.director.goal
                    and ai.rejected.blocked(loop, kind, point)
                )
                or not mediator.is_position_safe(grid=grid, position=point)
            ):
                continue
            worker = mediator.select_worker(target_position=point, force_close=True)
            if not worker or worker.tag in ai.unit_tags_received_action:
                continue
            if mediator.build_with_specific_worker(worker=worker, structure_type=kind, pos=point):
                emit("restore_tech", kind=kind.name, actor=worker.tag, site=tuple(point))
                return True
        return False
