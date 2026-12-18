"""Turn verified replay data into a display benchmark for each player."""

import logging
from collections import Counter, defaultdict
from itertools import chain, pairwise
from math import dist

from ...opponents.tracker import FPS
from ...replay_timeline import WORKERS
from .evidence import (
    DRONE_WINDOW,
    DronePause,
    Engagement,
    Expansion,
    HomeFight,
    Investment,
    MineralInvestment,
)
from .openers import opener
from .tracker import FIGHTERS, composition, read_sides
from .waves import LOOK, RADIUS, commitments

log = logging.getLogger(__name__)
INCOMPLETE = (AttributeError, ArithmeticError, LookupError, TypeError, ValueError)


def mineral_investment(samples, frame):
    # The tracker reports *current* holdings. Add cumulative losses on each
    # side of the window so a wiped army still counts as a military investment.
    readings = [
        s
        for s in samples
        if abs(s.frame - frame) <= 2 * LOOK
        and None not in (s.minerals, s.army_lost, s.assets, s.assets_lost)
    ]
    if len(readings) < 2:
        return None
    first, last = readings[0], readings[-1]
    if last.frame - first.frame < 75 * FPS or not first.frame < frame < last.frame:
        return None
    army = last.minerals + last.army_lost - first.minerals - first.army_lost
    total = last.assets + last.assets_lost - first.assets - first.assets_lost
    # Refunds and category changes can invalidate the denominator.
    if not 0 <= army <= total or total <= 0:
        return None
    return MineralInvestment(start=first.frame, end=last.frame, army=army, total=total)


def home_fight(side, order, lost):
    """Anchor a worker raid to a mining base, separately from the army's next fight."""
    if len(lost) < 4:
        return None

    def near_base(event):
        bases = [side.home, *side.locations(event.frame)[0]]
        return any(dist(event.xy, xy) <= 18 for xy in bases)

    local = [d for d in lost if near_base(d)]
    if len(local) < 4:
        return None
    # Require a concentration at one mineral line, but include simultaneous
    # deaths at a second base (e.g. Adepts split between main and natural).
    bursts = ([d for d in local if hit.frame <= d.frame <= hit.frame + 20 * FPS] for hit in local)

    def concentrated(group):
        return any(sum(dist(a.xy, b.xy) <= 22 for b in group) >= 4 for a in group)

    burst = max(filter(concentrated, bursts), key=len, default=())
    if not burst:
        return None
    first, last = burst[0], burst[-1]
    prior = next((s for s in reversed(side.samples) if s.frame < first.frame), None)
    if not prior or not prior.workers or not prior.income:
        return None
    rates = [
        s.income
        for s in side.samples
        if first.frame <= s.frame <= min(order.frame, first.frame + 25 * FPS)
        and s.income is not None
    ]
    if not rates:
        return None
    enemies = sum(
        d.owner != side.pid
        and d.kind in FIGHTERS
        and first.frame - 20 * FPS <= d.frame <= min(order.frame, last.frame + 15 * FPS)
        and any(dist(d.xy, hit.xy) <= 22 for hit in burst)
        for d in side.losses
    )
    # A worker force that was already moving forward before the loss is
    # evidence of a commitment that predated the raid.
    workers = {tag for tag, name in order.ids.items() if name in WORKERS}
    earlier = len(workers) >= 8 and any(
        first.frame - 60 * FPS <= r.frame < first.frame
        and r.progress >= 0.48
        and 2 * len(workers.intersection(r.ids)) >= len(workers)
        for r in chain(side.orders, side.worker_orders)
    )
    return HomeFight(
        start=first.frame,
        end=last.frame,
        lost=len(burst),
        workers_before=prior.workers,
        enemy_fighters_lost=enemies,
        income_before=prior.income,
        income_low=min(rates),
        earlier_pull=earlier,
        workers_completed_after=sum(last.frame < t <= order.frame for t in side.workers),
    )


def drone_pause(side, frame, contact):
    """A Drone batch can finish while the army is still crossing the map."""
    if side.race != "Zerg" or frame > DRONE_WINDOW:
        return None
    # Compare only the part of each pause already visible at the order.
    # This avoids using a later interruption to reinterpret the build-up.
    periods = (
        (a, b)
        for a, b in pairwise([*side.workers, None])
        if a <= frame and (b is None or b >= frame - LOOK)
    )
    start, resumed = max(
        periods, key=lambda gap: min(gap[1] or frame, frame) - gap[0], default=(0, None)
    )
    end = resumed or side.end
    if not start or min(end, frame) - start < LOOK:
        return None
    return DronePause(
        start=start,
        resumed=resumed,
        army_before=sum(start < t <= min(end, frame) for t in side.output),
        reinforcements=sum(frame < t <= min(end, frame + 4 * LOOK) for t in side.output),
        drones_before_contact=(
            sum(resumed <= t < contact for t in side.workers) if resumed and contact else 0
        ),
    )


def investment(side, order, contact=None):
    """Keep the original expansion decision, even if a player later cancels it."""
    starts = {}
    active = []
    for hall in side.halls:
        # A Terran can build a CC at home and float it out later. For Zerg,
        # exclude production Hatcheries beside an existing mineral line.
        if (
            side.race != "Terran"
            and side.minerals
            and hall.start
            and sum(dist(m, hall.xy) <= 12 for m in side.minerals) < 6
        ):
            continue
        active = [h for h in active if h.gone is None or h.gone > hall.start]
        if side.race != "Terran" and any(dist(h.xy, hall.xy) < 14 for h in active):
            continue
        # A cancelled third still shows the initial investment. It cannot
        # promote its replacement to a fourth base if construction overlapped.
        active = [h for h in active if h.ready is not None or h.gone is None]
        active.append(hall)
        if len(active) in (2, 3, 4) and hall.start and len(active) not in starts:
            starts[len(active)] = Expansion(
                frame=hall.start, abandoned=hall.ready is None and hall.gone is not None
            )
    f = order.frame
    # A facility already committed when the order was issued may be finishing
    # during the push. Count only those that actually completed. A lifted Rax
    # or a Gateway becoming a Warp Gate retains the same physical identity.
    production = Counter(
        kind
        for tag, (kind, start) in side.production.items()
        if start <= f and tag in side.completed and side.destroyed.get(tag, f + 1) > f
    )
    output = tuple(
        sum(f + (i - 1) * LOOK < t <= f + i * LOOK for t in side.output) for i in (-1, 0, 1, 2)
    )
    workers = [d for d in side.losses if d.kind in WORKERS]
    own = [d for d in workers if d.owner == side.pid and d.frame <= f]
    lost = [d for d in own if f - 2 * LOOK < d.frame]
    following = sum(f < t <= f + 2 * LOOK for t in side.workers)
    last = next((t for t in reversed(side.workers) if t <= f), None)
    # A worker cut can start well before departure. Look for a 20s raid
    # ending within 30s of that cut. Keep the one-minute totals literal.
    raid_losses = lost
    if not following and last and f - last <= 120 * FPS:
        raid_losses = [d for d in own if last - 50 * FPS <= d.frame < last + 20 * FPS]
    killed = [d for d in workers if d.owner != side.pid and f < d.frame <= f + 3 * LOOK]
    return Investment(
        through=side.end,
        second=starts.get(2),
        third=starts.get(3),
        fourth=starts.get(4),
        upgrades=tuple(
            (name, f) for name, f in side.upgrades if order.frame - 90 * FPS <= f <= order.frame
        ),
        recent_workers=sum(f - 2 * LOOK < t <= f for t in side.workers),
        army_share=min(1.0, order.share),
        production=tuple(sorted(production.items())),
        output=output,
        minerals=mineral_investment(side.samples, f),
        next_worker=next((t for t in side.workers if t > f), None),
        following_workers=following,
        workers_lost_before=len(lost),
        first_worker_loss=lost[0].frame if lost else None,
        home_fight=home_fight(side, order, raid_losses),
        drone_pause=drone_pause(side, f, contact),
        workers_killed=len(killed),
        workers_killed_by_group=sum(d.killer in order.ids for d in killed),
    )


def result(side, wave):
    order = wave.order
    first = wave.first
    involvement = loss = sample = None
    sampled = 0
    if wave.losses:
        anchor = wave.losses[0]
        for d in side.losses:
            if (
                order.frame < d.frame <= anchor.frame + 60 * FPS
                and d.involves(order.ids)
                and min(dist(d.xy, anchor.xy), dist(d.xy, order.xy)) <= RADIUS
            ):
                if involvement is None:
                    involvement = d.frame
                if d.tag in order.ids:
                    loss = d.frame
                    break
        nearby = defaultdict(set)
        for frame, tag, xy in side.seen:
            if (
                first.frame <= frame < order.frame
                and tag in order.ids
                and dist(xy, anchor.xy) <= RADIUS
            ):
                nearby[frame].add(tag)
        for frame, tags in nearby.items():
            if len(tags) >= max(2, len(order.ids) / 2):
                sample, sampled = frame, len(tags)
                break
    context = wave.economy
    previous = next(
        (v for v in reversed(side.samples) if order.frame - LOOK < v.frame <= order.frame), None
    )
    mules = None
    if side.race == "Terran":
        mules = sum(
            start <= order.frame and (end is None or order.frame < end)
            for start, end in side.mules.values()
        )
    boundary = wave.boundary if wave.losses else None
    contact = min((t for t in (boundary, involvement) if t), default=None)
    return Engagement(
        role=wave.role,
        final_fight=wave.final_fight,
        order=order.selection(),
        first=first.frame,
        first_counts=composition(first.ids),
        first_pending=composition(first.pending),
        first_complete=wave.complete.frame if wave.complete else None,
        complete_counts=composition(wave.complete.ids) if wave.complete else (),
        opener=opener(side, wave),
        first_loss=boundary,
        involved_loss=involvement,
        selected_loss=loss,
        objective_cancelled=wave.cancelled,
        cancellation=wave.cancellation,
        nearby_sample=sample,
        nearby_units=sampled,
        bases=context.sites,
        building=context.building,
        flying=context.flying,
        workers=context.workers,
        income=context.income,
        army_minerals=previous.minerals if previous else None,
        last_worker=next((f for f in reversed(side.workers) if f <= order.frame), None),
        mules=mules,
        workers_lost=wave.lost,
        workers_before=wave.before or (context.workers if wave.final_fight and wave.lost else None),
        income_before=wave.rate_before,
        income_low=wave.rate_low,
        investment=investment(side, order, contact),
    )


def detect(game, origin, perspectives, stream):
    """An incomplete optional command stream must never cost a valid tracker opening."""
    try:
        sides = read_sides(game, origin, perspectives, stream)
        if not sides:
            return {}
        waves = tuple(commitments(sides))
    except INCOMPLETE:
        log.debug("Unavailable opening order evidence for %s", origin, exc_info=True)
        return {}
    found = {}
    for side, wave in zip(sides, waves, strict=True):
        if wave:
            try:
                found[side.pid] = result(side, wave)
            except INCOMPLETE:
                log.debug("Incomplete opening order for %s/%s", origin, side.pid, exc_info=True)
    return found
