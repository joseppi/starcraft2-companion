"""Production decisions that do not require a live SC2 client."""

from dataclasses import dataclass
from math import dist

from companion.opponents.rules import LAB, PRODUCTION, footprint_radius
from companion.opponents.tracker import BASES, FPS
from tools.queenbot_replay import FOUNDATIONS


def chrono_target(ready, *, continuation):
    """A Battery healing a unit also reports a non-idle order."""
    for building in ready:
        if building.is_idle or building.buffs:
            continue
        if continuation and building.type_id.name not in {
            "NEXUS",
            "GATEWAY",
            "WARPGATE",
            "FORGE",
            "CYBERNETICSCORE",
            "ROBOTICSFACILITY",
            "STARGATE",
            "ROBOTICSBAY",
            "TWILIGHTCOUNCIL",
            "TEMPLARARCHIVE",
            "DARKSHRINE",
            "FLEETBEACON",
        }:
            continue
        return building
    return None


@dataclass
class Order:
    index: int
    op: str
    kind: str
    start: int
    end: int
    tag: int
    producer: int
    site: tuple | None
    count: int = 1
    issued: int | None = None
    started: int | None = None
    done: int | None = None
    actor: int | None = None
    target: tuple | None = None
    actual: int | None = None
    attempts: int = 0
    retry: int = 0
    progress: float = 0
    pad_wait: int = 0
    partner: int = 0

    @property
    def waiting(self):
        return self.issued is None and self.done is None


def handoff_reason(loop, last_change, deadline, jobs):
    """Stop only on completion, a missed overdue job or the bounded deadline."""
    if all(j.done is not None for j in jobs):
        return "complete"
    # Allow a brief, bounded grace period only for active foundations.
    extension = (
        round(36 * FPS)
        if loop - last_change < 8 * FPS
        and all(j.done is not None or (j.op == "build" and j.progress > 0) for j in jobs)
        else 0
    )
    if loop >= deadline + extension or (
        loop - last_change > 78 * FPS
        and any(j.done is None and loop - j.end > 60 * FPS for j in jobs)
    ):
        return "deadline" if loop >= deadline else "stall"
    return None


def purchase_blocker(job, price, minerals, gas, left, supply_cost, tech_ready):
    """Apply the same checks to a worker observation or an offline boundary test."""
    if price.vespene and gas < price.vespene:
        return "gas"
    if job.op in ("train", "warp") and left < supply_cost(job.kind):
        return "supply"
    if job.op in ("build", "train") and not tech_ready(job.kind):
        return "tech"
    # Allow a worker to travel while the last few minerals are being mined.
    lead = 0
    if job.op == "build":
        lead = 50 if job.kind in BASES else 12
    if minerals < price.minerals - lead:
        return "minerals"
    return None


def only_construction_left(loop, cutoff, jobs, *, zerg=False):
    """Resume training only after the cutoff with every pending structure on the map."""
    if loop < cutoff:
        return False
    constructing = False
    for job in jobs:
        if job.done is not None:
            continue
        if job.started is None:
            return False
        if zerg:
            if job.kind not in FOUNDATIONS or not job.tag:
                return False
        elif job.op not in {"build", "addon"} or not job.actual:
            return False
        constructing = True
    return constructing


class RejectedSites:
    """Temporarily exclude only the attempted structure and tile from Ares."""

    def __init__(self):
        self.failures = {}
        self.until = {}

    def blocked(self, loop, kind, site):
        return loop < self.until.get((kind, tuple(site)), 0)

    def failed(self, loop, actor, kind, site, *, gas=False, interval=3):
        key = kind, tuple(site)
        previous, count = self.failures.get((actor, key), (-1, 0))
        if loop <= previous:
            return False
        count = count + 1 if loop - previous <= interval * FPS else 1
        if count < 3:
            self.failures[actor, key] = loop, count
            return False
        self.failures.pop((actor, key))
        self.until[key] = loop + round((8 if gas else 45) * FPS)
        return True


def mine_payload(plan, *, continuation):
    """Later Factory cycles are not passengers for the first Medivac."""
    move = plan.get("move") or {}
    mines = [g for g in plan["goals"] if g["kind"] == "WIDOWMINE"]
    if continuation and move.get("intent") == "drop":
        ready = [g for g in mines if g["end"] <= move["loop"]]
        if ready:
            mines = ready
    return min(2, len(mines))


def rally_exit(tiles, paths):
    """Skip isolated pockets between the production building and a cliff."""
    routes = [(length, tile) for tile, length in zip(tiles, paths, strict=True) if length > 0]
    return min(routes, key=lambda route: route[0])[1] if routes else None


def raid_ready(ready, needed, kinds, orders):
    """Take a recorded ground group out on time after early losses."""
    if ready >= needed:
        return True
    if not ready:
        return False
    trained = sum(
        job.count
        for job in orders
        if job.op in {"train", "warp"} and job.kind in kinds and job.done is not None
    )
    return trained >= needed


def first_group(troops, move, destination):
    """Keep reinforcements at home when the replay sent a smaller first squad."""
    if not move or move["intent"] not in {"blink", "gateway", "hellions", "speed"}:
        # A transport selection counts ships, not their passengers or escort.
        return troops
    amount = move["group"]
    if amount >= len(troops):
        return troops
    # Keep the Banelings in a Ling–Bane timing even if they morph at the rear.
    return sorted(
        troops,
        key=lambda u: (u.type_id.name != "BANELING", dist(u.position, destination), u.tag),
    )[:amount]


def warp_tiles(site, candidates, units):
    """Keep earlier warp-ins from blocking the same tile in later cycles."""
    nearby = [
        (u.position, u.radius) for u in units if not u.is_flying and dist(u.position, site) <= 6
    ]
    return [
        p
        for p in candidates
        if dist(p, site) <= 3 and all(dist(p, xy) > radius + 0.75 for xy, radius in nearby)
    ]


def probe_predecessor(step, orders, remote):
    """Keep the original builder at a forward base across a short run of warps."""
    radius, seconds = (14, 60) if remote else (10, 42)
    for prior in reversed(orders[: step.index - 1]):
        if (
            prior.op == "build"
            and prior.site
            and 0 <= step.start - prior.start < seconds * FPS
            and dist(prior.site, step.site) < radius
        ):
            return prior
    return None


def recovery_builder(workers, target, busy):
    """Without a drop-off point the builder cannot return its cargo first."""
    return min(
        (u for u in workers if not u.is_carrying_resource and u.tag not in busy),
        key=lambda u: dist(u.position, target),
        default=None,
    )


def nearby_miner(workers, assignments, target):
    """Prefer a local miner to a worker selected from a remote, full-sized base."""
    local = (u for u in workers if u.tag in assignments and dist(u.position, target) < 14)
    return min(
        local,
        key=lambda u: (u.is_carrying_resource, dist(u.position, target)),
        default=None,
    )


def base_drop(home, goal, inside, walkable, elevation, threats):
    """Try a main or natural on this map. Use the same plateau as the town hall."""
    distance = dist(home, goal)
    if not distance:
        return None
    dx, dy = ((g - h) / distance for h, g in zip(home, goal, strict=True))
    level = elevation(goal)
    best = None
    for side in (-1, 1):
        for offset in (0.32, 0.21, 0.12):
            via = (
                home[0] + distance * (0.57 * dx - side * offset * dy),
                home[1] + distance * (0.57 * dy + side * offset * dx),
            )
            if not inside(via):
                continue
            for front, lateral in ((3, 7), (-5, 6), (0, 9), (8, 3), (-7, 0)):
                site = (
                    goal[0] + front * dx - side * lateral * dy,
                    goal[1] + front * dy + side * lateral * dx,
                )
                if not inside(site) or not walkable(site) or elevation(site) != level:
                    continue
                gap = min((min(dist(t, via), dist(t, site)) for t in threats), default=22)
                if gap >= 22:
                    return via, site
                if best is None or gap > best[0]:
                    best = gap, via, site
    return best[1:] if best else None


def transport_routes(home, target, inside, walkable):
    """Keep both Medivacs off the center line until they unload on the far side."""
    dx, dy = target[0] - home[0], target[1] - home[1]

    def point(along, side):
        return home[0] + dx * along - dy * side, home[1] + dy * along + dx * side

    for offset in (0.32, 0.26, 0.20, 0.15):
        for side in (-offset, offset):
            via = point(0.44, side)
            if not inside(via):
                continue
            for along in (0.70, 0.75, 0.80):
                site = point(along, side * 0.82)
                if inside(site) and walkable(site):
                    yield via, site


def landing_exits(natural, home, walkable):
    """Test the approaches to the natural. The town hall's footprint can block a path query."""
    distance = dist(home, natural)
    if not distance:
        return
    dx, dy = ((h - n) / distance for h, n in zip(home, natural, strict=True))
    for front, side in ((7, 0), (4, 6), (4, -6), (-5, 5), (-5, -5)):
        end = natural[0] + front * dx - side * dy, natural[1] + front * dy + side * dx
        if walkable(end):
            yield end


def blocking_minerals(site, minerals):
    """Tiny neutral patches under the 5x5 footprint, never the nearby mineral line."""
    for field in minerals:
        x, y = field.position
        if abs(x - site[0]) >= 3.5 or abs(y - site[1]) >= 3:
            continue
        # A snapshot may be used for travel. Only gather a visible, tiny
        # resource and always use its current tag, which changes upon sight.
        if (not field.is_visible and field.type_id.name == "MINERALFIELD450") or (
            field.is_visible and 0 < field.mineral_contents <= 10
        ):
            yield field


def fits_formation(points, kernel):
    """The placement solver needs at least the stencil's full width and height."""
    if not points:
        return False
    xs, ys = zip(*points, strict=True)
    return max(xs) - min(xs) + 1 >= kernel[0] and max(ys) - min(ys) + 1 >= kernel[1]


def escort_site(orders, home, enemy, loop):
    """Protect an exposed SCV until its forward Bunker is complete."""
    for job in orders:
        if job.kind != "BUNKER" or job.done is not None or job.start - loop > 15 * FPS:
            continue
        xy = job.target or job.site
        if xy and dist(xy, enemy) < dist(xy, home):
            return xy
    return None


def landing_target(job, orders):
    """Follow a moved Tech Lab or Reactor through successive production swaps."""
    earlier = orders[: job.index - 1]
    for step in reversed(earlier):
        if step.site != job.site or not step.target:
            continue
        if step.op in {"addon", "build", "land"}:
            return step.target
    return job.site


def product_priority(job, candidates, loop, queued, distance):
    """Prefer a producer that released a real slot, even if a neighbour is closer."""
    early = busy = False
    if job.op == "train":
        # Chrono Boost can shorten training by up to a third. The worker
        # observes both the birth and the freed queue slot on the same step.
        early = 3 * (loop - job.issued + 2) < 2 * (job.end - job.start)
        busy = queued >= sum(j.op == "train" and j.actor == job.actor for j in candidates)
    return early, busy, distance, job.issued, job.index


def reserved_producer(job, orders, link, tag, loop):
    """Avoid borrowing a producer that must lift, morph or build an add-on."""
    for step in orders:
        if (
            step.op not in ("land", "addon", "morph")
            or not step.waiting
            or not step.producer
            or link.get(step.producer) != tag
        ):
            continue
        if step.start < job.start:
            return True
        if (
            job.op == "train"
            and job.producer != step.producer
            and step.start < loop + job.end - job.start
        ):
            return True
    return False


def awaiting_construction(job, orders, loop, *, continuation=False):
    """Hold an add-on or builder briefly behind an earlier missing foundation."""
    # Two independent reactors may be separated by one late Starport cycle.
    # Give the first add-on a chance without blocking on a destroyed producer.
    grace = 16 if continuation and job.op == "addon" else 9
    if job.op not in ("build", "addon") or loop > job.start + grace * FPS:
        return False
    return any(
        step.op in ("build", "addon")
        and "addon" in (step.op, job.op)
        and step.start + 3 * FPS < job.start
        and step.started is None
        and step.done is None
        for step in orders[: job.index - 1]
    )


def waiting_for_lab(job, orders, loop):
    """Reserve gas for a unit whose producer is just about to land on its Tech Lab."""
    return (
        job.op == "train"
        and job.kind in LAB
        and any(
            other.op == "land"
            and other.producer == job.producer
            and other.start <= job.start
            and other.issued is not None
            and other.done is None
            and loop - other.issued < 12 * FPS
            for other in orders
        )
    )


def requires_pad(job, orders):
    # A later Barracks can inherit a Reactor left behind by a Starport.
    # Do not insist on a free add-on tile if the pad is already in use.
    return job.kind in PRODUCTION and any(
        o.op == "addon" and o.site == job.site and o.start >= job.start for o in orders
    )


def first_lifts(orders):
    """A temporary CC or production site may be reused after a planned lift."""
    lifts = {}
    for step in orders:
        if step.op == "land":
            lifts.setdefault(step.producer, step)
    return lifts


def cyclone_labs(orders):
    """Adapt old Cyclones on the original Factory pad before its first swap.

    Prefer an actual planned lab. A supplementary lab is a production cost,
    never a replay step. Keep planned Reactors on their own producers.
    """
    planned, extra = {}, {}
    lifts = first_lifts(orders)
    for factory in orders:
        if factory.op != "build" or factory.kind != "FACTORY":
            continue
        lift = lifts.get(factory.tag)
        first = next(
            (job for job in orders if job.kind == "CYCLONE" and job.producer == factory.tag),
            None,
        )
        if first is None:
            continue
        addon = next(
            (
                step
                for step in orders
                if step.op == "addon"
                and step.producer == factory.tag
                and (lift is None or step.start < lift.start)
            ),
            None,
        )
        if addon is None:
            extra[factory.tag] = first.start
        elif addon.kind == "FACTORYTECHLAB":
            planned[addon.index] = first.start
    return planned, extra


def cyclone_overflow(orders):
    """When does an old single-Factory opening need a second production line?"""
    factories = [j for j in orders if j.op == "build" and j.kind == "FACTORY"]
    batch = [j for j in orders if j.kind == "CYCLONE"]
    if len(factories) != 1 or not batch:
        return None
    factory = factories[0]
    first = batch[0].start
    # A completed swap onto a Reactor leaves no free pad for a Lab.
    # Otherwise keep a single Lab through short batches. A longer run of
    # paired units cannot fit a single queue at current production times.
    reactor_sites = {j.site for j in orders if j.kind.endswith("REACTOR") and j.start < first}
    committed = any(
        j.producer == factory.tag
        and j.start < first
        and (j.kind == "FACTORYREACTOR" or (j.op == "land" and j.site in reactor_sites))
        for j in orders
    )
    crowded = len(batch) >= 6 and batch[-1].start - first < (len(batch) - 2) * 32 * FPS
    # A planned lab after the Cyclones cannot leapfrog intervening
    # foundations. Leave the original pad on schedule for its next unit.
    late_lab = len(batch) >= 2 and any(
        lab.kind == "FACTORYTECHLAB"
        and lab.producer == factory.tag
        and lab.start > first + 42 * FPS
        and any(
            before.op in ("build", "addon")
            and first + 30 * FPS < before.start < lab.start - 3 * FPS
            for before in orders
        )
        for lab in orders
    )
    if committed or crowded or late_lab:
        return max(factory.start, first - round(62 * FPS))
    return None


def keep_cyclone_lab(job, orders, loop):
    """Keep the live lab for a nearby batch, with a bound on delaying the swap."""
    return loop < job.start + 120 * FPS and any(
        step.kind == "CYCLONE"
        and step.producer == job.producer
        and step.waiting
        and step.start <= loop + 35 * FPS
        for step in orders
    )


def replaces_lost_base(job, earlier, units):
    """Release a completed expansion's reservation only after its own tag disappears."""
    return (
        job.op == earlier.op == "build"
        and job.kind == earlier.kind
        and job.kind in BASES
        and job.site == earlier.site
        and job.start > earlier.start
        and earlier.done is not None
        and earlier.actual is not None
        and earlier.actual not in units
    )


def independent_sites(first, second, lifts):
    """The SC2 placement query still checks all physical blockers at build time."""
    if first.start > second.start:
        first, second = second, first
    departure = lifts.get(first.tag)
    return bool(
        departure
        and departure.start < second.start
        and (second.issued is None or departure.started is not None)
    )


def future_pads(job, orders, lifts):
    """Reserve a later landing and add-on if this foundation would still be there."""
    departure = lifts.get(job.tag)
    for landing in orders:
        if (
            landing.op != "land"
            or landing.kind not in PRODUCTION
            or landing.start <= job.start
            or landing.site == job.site
            or landing.done is not None
            or (departure and departure.start <= landing.start)
        ):
            continue
        x, y = landing.target or landing.site
        yield (x, y), 1.5
        if requires_pad(landing, orders):
            yield (x + 2.5, y - 0.5), 1


def blocks_landing(site, needs_pad, future, *, half_size=1.5):
    """Check the proposed foundation and any required add-on."""
    x, y = site
    for (px, py), radius in future:
        if abs(x - px) < half_size + radius and abs(y - py) < half_size + radius:
            return True
        if needs_pad and abs(x + 2.5 - px) < 1 + radius and abs(y - 0.5 - py) < 1 + radius:
            return True
    return False


def incoming_pads(job, orders, loop):
    """Keep a worker from building across a landing or its imminent add-on."""
    for other in orders:
        if (
            other.op != "land"
            or other.kind not in PRODUCTION
            or other.site == job.site
            or other.start > loop + 12 * FPS
            or other.done is not None
            and loop > other.done + 12 * FPS
        ):
            continue
        center = other.target or other.site
        yield center, 1.5
        if requires_pad(other, orders):
            yield (center[0] + 2.5, center[1] - 0.5), 1


def redirected(job, worker_target):
    """An Ares replacement at a different base must return to local search."""
    return (
        job.started is None
        and job.target is not None
        and worker_target is not None
        and dist(worker_target, job.target) > 0.1
        and dist(worker_target, job.site) > 3
    )


def waiting_for_power(job, orders, loop):
    """Wait briefly for the local Pylon before warping the squad back home."""
    return (
        job.op == "warp"
        and loop < job.start + 14 * FPS
        and any(
            order.kind == "PYLON"
            and order.done is None
            and order.start <= job.start
            and dist(order.target or order.site, job.site) <= 9
            for order in orders
        )
    )


def swap_pending(job, target, orders, structures, link, loop, *, recorded=False):
    """A delayed producer can still occupy part of the incoming landing pad."""
    if job.kind not in PRODUCTION or loop > job.start + 48 * FPS:
        return False
    # A Factory can lift well before its Reactor is finished. In a long
    # recorded swap the Barracks may not leave until just before touchdown.
    until = job.start + 14 * FPS
    if recorded:
        until = max(until, job.end + FPS)
    departing = {
        link.get(k.producer)
        for k in orders
        if k.op == "land"
        and k is not job
        and (k.issued is None or recorded)
        and k.done is None
        and k.start <= until
    }
    return any(
        u.tag in departing
        and not u.is_flying
        and abs(u.position[0] - target[0]) < 3
        and abs(u.position[1] - target[1]) < 3
        for u in structures
    )


def departing_footprint(job, orders, link, units, loop):
    """A later foundation can reuse just a corner of a Terran building."""
    if loop > job.start + 18 * FPS:
        return False
    for move in orders:
        if move.op != "land" or move.done is not None or move.start > job.start + FPS:
            continue
        building = units.get(link.get(move.producer))
        if building is None:
            continue
        width = footprint_radius(job.kind) + footprint_radius(move.kind)
        if all(abs(a - b) < width for a, b in zip(move.site, job.site, strict=True)):
            continue
        # Ares can still reject the old site during the lift animation.
        if all(abs(a - b) < width for a, b in zip(building.position, job.site, strict=True)):
            return True
    return False


def awaiting_lift(job, orders, loop, *, relocating=False):
    """Allow a scheduled lift. Retry the original pad briefly before relocating."""
    if job.kind not in PRODUCTION or loop > job.start + 18 * FPS:
        return False
    occupant = next(
        (
            k
            for k in reversed(orders[: job.index - 1])
            if k.op in {"land", "build"} and k.site == job.site and k.kind in PRODUCTION
        ),
        None,
    )
    return occupant is not None and any(
        k.op == "land"
        and k.producer == occupant.tag
        and k.site != job.site
        and occupant.start < k.start <= job.start + FPS
        and k.done is None
        and (k.started is None or (relocating and loop < k.started + 2 * FPS))
        for k in orders
    )


def archon_donors(order, links, roster, busy):
    """Use the two corresponding units, even if other Templars are closer."""
    pair = []
    for source in (order.producer, order.partner):
        u = roster.get(links.get(source))
        if (
            u is None
            or u.tag in busy
            or not u.is_ready
            or u.is_hallucination
            or u.type_id.name not in {"HIGHTEMPLAR", "DARKTEMPLAR"}
            or (pair and pair[0].tag == u.tag)
        ):
            return []
        pair.append(u)
    return pair


def supply_priority(orders, kind, left, cap, loop, cost, *, continuation=False, bases=()):
    """Advance at most one supply provider, including a partial supply block."""
    if cap >= 200 or any(
        j.kind == kind and j.issued is not None and j.done is None for j in orders
    ):
        return False, None
    blocked = left <= 0 or any(
        j.waiting and j.op in {"train", "warp"} and j.start <= loop + FPS and cost(j.kind) > left
        for j in orders
    )
    if not blocked:
        return False, None
    # A nearly finished expansion adds supply on its own. Don't pull a
    # much later Depot or Pylon ahead of several replay foundations.
    supply = next((j for j in orders if j.kind == kind and j.waiting), None)
    # In the last fifth of construction the base will finish before a
    # newly started Pylon or Depot. Keep a distant supply order in place.
    imminent = 0.8 if continuation and supply and supply.start > loop + 24 * FPS else 0.9
    # The stall watchdog deliberately ignores changes below one percentage
    # point. A small change can still cross the supply threshold this frame.
    observed = {base.tag: base.build_progress for base in bases}
    if any(
        j.kind in BASES
        and j.op == "build"
        and j.started is not None
        and j.done is None
        and observed.get(j.actual, j.progress) >= imminent
        and loop < j.end + 12 * FPS
        for j in orders
    ):
        return False, None
    return True, supply


def final_supply_gap(orders, kind, left, cap, loop, cost):
    """Reserve time to build when more units survived than in the replay."""
    if cap >= 200:
        return False
    demand = incoming = 0
    for j in orders:
        if j.done is not None:
            continue
        if j.op == "build" and j.kind == kind:
            if j.issued is None:
                # The normal scheduler can still use the recorded provider.
                return False
            incoming += 8
        elif j.op == "build" and j.kind in BASES and j.end <= loop + 25 * FPS:
            incoming += 15
        elif j.op in {"train", "warp"} and j.waiting and j.start <= loop + 25 * FPS:
            demand += cost(j.kind)
    return cap + incoming < 200 and demand > left + incoming


def needs_extra_supply(supply, orders, left, loop, cost):
    """Survivors can consume the space the replay regained by taking losses."""
    if supply.end - loop < 32 * FPS or any(
        j.op == "build" and j.kind in BASES and j.done is None and j.end < supply.end
        for j in orders
    ):
        return False
    # Only pay for a separate provider to unblock a significant queue.
    demand = sum(
        cost(j.kind)
        for j in orders
        if j.op in {"train", "warp"} and j.waiting and j.start < supply.end - 10 * FPS
    )
    return demand - left >= 5


def preserve_build_order(supply, orders, loop):
    """Don't leapfrog a cluster of imminent buildings to fix a brief supply block."""
    return supply.start > loop + 3 * FPS and any(
        step.op in {"build", "addon"}
        and step.started is None
        and step.done is None
        and loop - 8 * FPS <= step.start <= loop + 16 * FPS
        and step.start + 3 * FPS < supply.start
        for step in orders[: supply.index - 1]
    )
