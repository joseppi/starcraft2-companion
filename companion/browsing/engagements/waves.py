"""Find a player's first commitment. Cut off reinforcements at local contact."""

from dataclasses import dataclass, replace
from itertools import pairwise
from math import dist

from ...opponents.tracker import FPS
from ...replay_timeline import ARMY, WORKERS
from .evidence import FINAL_WINDOW, HORIZON, Role
from .tracker import ATTACK, FIGHTERS, STRUCTURES, VISION, Loss, Order, Side

# These bounds associate evidence with a front. Counts always come from one command.
RADIUS = 32
WINDOW = round(18 * FPS)
LOOK = round(30 * FPS)
BREAK = round(21 * FPS)
SHARED = 0.5
BULK = 0.5
RELOCATE = {"RightClick", "Move"}


@dataclass(slots=True)
class Economy:
    sites: int | None
    workers: int
    building: int
    flying: int
    income: int | None
    committed: bool
    stopped: bool


def economy(s: Side, order: Order):
    f = order.frame
    sites, building, flying, unknown = s.locations(f)
    workers = sum(n for k, n in order.alive.items() if k in WORKERS)
    sample = [v for v in s.samples if f - LOOK < v.frame <= f]
    rates = [a.income for a in sample if a.income is not None]
    income = round(sum(rates) / len(rates)) if rates else None
    minerals = sample[-1].minerals if sample else None
    # Compare army investment with this player's own recent collection, including
    # temporary income. A third Zerg hatchery alone says little about commitment.
    pause = not any(f - LOOK < t <= f for t in s.workers) and any(
        f - LOOK < t <= f for t in s.trained
    )
    stable = bool(sites) and not (unknown or building or flying)
    limited = stable and (pause if s.race == "Zerg" else len(sites) <= 2)
    seconds = round(60 * minerals / income, 1) if income and minerals else 0
    committed = f < 7 * 60 * FPS and seconds >= (28 if limited else 35)
    last_worker = max((t for t in s.workers if t <= f), default=None)
    stopped = bool(
        committed
        and stable
        and pause
        and last_worker
        and f - last_worker >= 45 * FPS
        and s.end >= f + LOOK
        and sum(f < t <= f + LOOK for t in s.workers) < 2
        and not any(f < b.start <= f + LOOK for b in s.halls)
    )
    return Economy(
        None if unknown else len(sites), workers, building, flying, income, committed, stopped
    )


def fronts(losses):
    """Anchor a front to its original location, so a base trade stays separate."""
    groups = []
    for d in losses:
        if d.frame > HORIZON + WINDOW:
            break
        near = [
            g
            for g in groups
            if d.frame - g[-1].frame <= 10 * FPS
            and dist(d.xy, g[0].xy) <= RADIUS
            and not (d.frame - g[-1].frame > 4 * FPS and all(m.kind in VISION for m in g))
        ]
        if near:
            min(near, key=lambda g: dist(d.xy, g[0].xy)).append(d)
        else:
            groups.append([d])
    for g in groups:
        if g[0].frame <= HORIZON:
            yield [d for d in g if d.frame <= g[0].frame + WINDOW]


def roles(sides, loss):
    distances = [
        min(dist(loss.xy, xy) for xy in [s.home, *s.locations(loss.frame)[0]]) for s in sides
    ]
    if abs(distances[0] - distances[1]) < 10:
        return "Contest", "Contest"
    return ("Defense", "Attack") if distances[0] < distances[1] else ("Attack", "Defense")


def valid(s, r):
    cmd = r.command
    return r.attack and (not cmd.targeted or r.target_owner not in (None, s.pid))


def links(order, losses):
    return {tag for d in losses for tag in (d.tag, d.killer) if tag in order.ids}


def family(s, group, role):
    """Track a continuous push through repeat orders and newly ready units."""
    f, xy = group[0].frame, group[0].xy
    distance = dist(s.home, s.away)

    def appropriate(r):
        if not valid(s, r) or dist(r.xy, xy) > 0.30 * distance:
            return False
        return (
            role != "Attack"
            or r.progress >= 0.48
            or (r.progress >= 0.35 and dist(r.xy, xy) < 0.18 * distance)
        )

    pool = [r for r in s.orders if f - LOOK <= r.frame < f and appropriate(r) and links(r, group)]
    reply = False
    military = next((d.frame for d in group if d.kind in ARMY), f)
    if role == "Defense" and military > f:
        responses = [
            r
            for r in s.orders
            if f <= r.frame < min(military, f + 8 * FPS) and appropriate(r) and links(r, group)
        ]
        if pool and responses:
            last = pool[-1]
            if f - last.frame > BREAK and any(
                last.frame < q.frame < f
                and q.command.ability in RELOCATE
                and dist(q.xy, xy) <= 0.30 * distance
                and len(q.ids.keys() & last.ids.keys()) >= SHARED * len(last.ids)
                and len(q.ids) >= len(responses[0].ids)
                and len(q.ids) > len(last.ids)
                for q in s.orders
            ):
                pool = []
        if not pool and responses:
            pool = responses
            reply = True
    if not pool:
        return [], f, False
    anchor = max(pool, key=lambda r: (len(links(r, group)), len(r.ids), -r.frame))
    orders = [r for r in pool if r.overlap(anchor) >= SHARED]
    if not reply and role != "Defense":
        for r in reversed(s.orders):
            if r.frame >= orders[0].frame:
                continue
            if r.frame < f - 2 * LOOK or orders[0].frame - r.frame > LOOK:
                break
            if r.overlap(orders[0]) < SHARED:
                continue
            if role == "Attack" and r.progress < 0.35:
                break
            if not appropriate(r) or not links(r, group):
                continue
            if any(
                r.frame <= d.frame < orders[0].frame
                and d.kind in ARMY
                and dist(xy, d.xy) <= RADIUS
                and d.tag in r.ids
                for d in s.losses
            ):
                break
            orders.insert(0, r)
    first = 0
    for i, (before, after) in enumerate(pairwise(orders), 1):
        if after.frame - before.frame > BREAK or (
            role == "Attack"
            and any(
                before.frame < q.frame < after.frame
                and q.progress < 0.35
                and q.command.ability in ATTACK | RELOCATE
                and q.overlap(before) >= SHARED
                for q in s.orders
            )
        ):
            first = i
    orders = orders[first:]
    if reply:
        return orders, f, True
    # A picket can fall before the dense part of the same engagement.
    for d in s.losses:
        if d.frame >= f:
            break
        if d.frame < orders[0].frame or f - d.frame > BREAK or dist(d.xy, xy) > 1.35 * RADIUS:
            continue
        if d.owner != s.pid and d.kind in VISION:
            continue
        last = next((r for r in reversed(orders) if r.frame <= d.frame), None)
        if (
            last
            and dist(last.xy, d.xy) <= RADIUS
            and any(r.frame <= d.frame and d.involves(r.ids) for r in orders)
        ):
            return [r for r in orders if r.frame < d.frame], d.frame, False
    return orders, f, False


@dataclass(slots=True)
class Wave:
    role: Role
    order: Order
    first: Order
    economy: Economy
    boundary: int
    losses: list[Loss]
    impact: list[Loss]
    targets: list[Order]
    linked: int
    reply: bool = False
    cancelled: bool = False
    major: bool = False
    raid: bool = False
    lost: int = 0
    before: int | None = None
    rate_before: int | None = None
    rate_low: int | None = None
    complete: Order | None = None
    cancellation: int | None = None
    final_fight: bool = False


def wave(s, group, role):
    orders, boundary, reply = family(s, group, role)
    if not orders:
        return None
    # A pending unit cannot be backdated. When the same complete group is
    # ordered again it wins by size. Ties prefer a fully ready, earlier order.
    pick = max(orders, key=lambda r: (len(r.ids), not r.pending, -r.frame))
    first = orders[0]
    warp = next(
        (
            r
            for r in s.orders
            if r.pending
            and valid(s, r)
            and (role != "Attack" or r.progress >= 0.48)
            and 0 < pick.frame - r.frame <= BREAK
            and r.ids | r.pending == pick.ids
            and dist(r.xy, pick.xy) <= 0.30 * dist(s.home, s.away)
        ),
        None,
    )
    if warp and warp.frame < first.frame:
        first = warp
    f, xy = group[0].frame, group[0].xy
    losses = [
        d for d in s.losses if boundary <= d.frame < f and dist(d.xy, xy) <= 1.35 * RADIUS
    ] + group
    impact = [d for d in losses if d.owner != s.pid and d.involves(pick.ids)]
    targets = [
        r
        for r in s.orders
        if first.frame <= r.frame <= f + 2 * FPS
        and r.command.targeted
        and valid(s, r)
        and r.overlap(pick) >= SHARED
        and dist(r.xy, xy) <= RADIUS
    ]
    return Wave(
        role,
        pick,
        first,
        economy(s, pick),
        boundary,
        group,
        impact,
        targets,
        len(links(pick, losses)),
        reply,
        complete=next((r for r in orders if not r.pending), None),
    )


def interrupted(s, w, other):
    """An established defense survives. Only an emergency response can be hidden."""
    start = w.losses[0]
    at = start.frame
    before = next((v for v in reversed(s.samples) if v.frame < at), None)
    after = [v.income for v in s.samples if at <= v.frame <= at + 25 * FPS and v.income is not None]
    w.lost = sum(
        d.kind in WORKERS
        and d.owner == s.pid
        and at <= d.frame <= at + 20 * FPS
        and dist(d.xy, start.xy) <= RADIUS
        for d in s.losses
    )
    if not before or not after:
        return False
    w.before = before.workers
    w.rate_before = before.income
    w.rate_low = min(after)
    return bool(
        other
        and other.role == "All-in"
        and w.reply
        and not w.economy.committed
        and w.before
        and w.lost / w.before >= 0.25
        and w.rate_before
        and w.rate_low <= 0.5 * w.rate_before
    )


def representative(side, group, w):
    """A large enemy force cannot turn a lone picket into this player's army."""
    if len(w.order.ids) < 2:
        return False
    participants = {d.tag if d.owner == side.pid else d.killer for d in group}
    participants.discard(None)
    return w.order.share >= BULK or (w.linked >= 2 and w.linked >= BULK * len(participants))


def military_losses(losses):
    return sum(0.5 if d.kind in {"Zergling", "Baneling"} else 1 for d in losses if d.kind in ARMY)


def attack_damage(w, minutes):
    """Count combat losses inflicted by several members of the selected main force."""
    if w.role != "Attack" or w.order.share < BULK or w.linked < max(3, 0.75 * minutes):
        return 0
    return military_losses(d for d in w.impact if d.kind not in VISION)


def classify(sides, group):
    pair = [wave(s, group, role) for s, role in zip(sides, roles(sides, group[0]), strict=True)]
    paired = len({d.owner for d in group if d.kind in ARMY}) == 2
    minutes = group[0].frame / FPS / 60
    big = (
        paired
        and military_losses(group) >= 1.5 * minutes
        and any(w and w.order.share >= BULK and w.linked >= 2 for w in pair)
    )
    for i, w in enumerate(pair):
        if not w:
            continue
        other = pair[1 - i]
        r = w.order
        infrastructure = any(d.kind in STRUCTURES for d in w.impact)
        direct = {a.command.target for a in w.targets if a.target_kind in STRUCTURES}
        for b in sides[1 - i].halls:
            if not b.cancelled or not w.first.frame <= b.gone <= group[0].frame + WINDOW:
                continue
            if b.tag in direct:
                w.cancelled, w.cancellation = True, b.gone
                break
            if (
                w.role == "Attack"
                and dist(b.xy, r.xy) <= RADIUS / 2
                and dist(b.xy, group[0].xy) <= RADIUS
            ):
                # Useful context, but proximity cannot prove why a base was cancelled.
                w.cancellation = b.gone
        response = bool(other and other.order.share >= BULK and other.linked >= 2)
        exposed = other and any(a.command.target in r.ids for a in other.targets)
        objective = w.cancelled or infrastructure or (direct and (paired or response))
        pressure = bool(
            w.role == "Attack"
            and len(r.ids) > 1
            and r.share >= BULK
            and (objective or (paired and response and (w.economy.committed or exposed)))
        )
        # A main force can win outright. Use the same loss rate as a two-sided
        # battle, or a confirmed worker stop with both military and economic damage.
        damage = attack_damage(w, minutes)
        decisive_attack = damage >= 1.5 * minutes or (
            damage > 0
            and w.economy.stopped
            and len(w.impact) >= minutes
            and any(d.kind in WORKERS for d in w.impact)
        )
        w.major = pressure or decisive_attack or (big and representative(sides[i], group, w))
        if w.role == "Attack":
            if (
                w.economy.stopped
                and r.share >= BULK
                and w.major
                and (big or decisive_attack or (pressure and response and infrastructure))
            ):
                w.role = "All-in"
            elif pressure and not (big or decisive_attack):
                w.role = "Pressure"
            elif not w.major:
                w.raid = bool(
                    w.impact
                    and (
                        len(w.impact) >= 2
                        or objective
                        or (any(d.kind in ARMY for d in w.impact) and w.economy.committed)
                    )
                )
                # This exchange can outrank a worker raid if the game never
                # shows a stronger commitment. It cannot displace a later push.
                if damage < 0.5 * minutes:
                    w.role = "Harass"
        elif big and not w.major:
            # A small defense can still define a short game, but cannot take
            # precedence over a later, established engagement.
            w.raid = w.linked >= 2 or len(w.impact) >= 2
    for i, w in enumerate(pair):
        if w and w.role == "Defense":
            other = pair[1 - i]
            if other and other.role == "All-in" and representative(sides[i], group, w):
                w.major = True
            if interrupted(sides[i], w, other) and big:
                w.role = "Interrupted"
                w.major = True
    return pair


def cancelled_base(s, enemy):
    """Targeted expansion denied, with corroboration even if no unit died."""
    distance = dist(s.home, s.away)
    for r in s.orders:
        if not r.command.targeted or not valid(s, r) or r.progress < 0.48 or r.pending:
            continue
        if r.frame > HORIZON or len(r.ids) < 2 or r.share < BULK:
            continue
        base = next(
            (
                b
                for b in enemy.halls
                if b.tag == r.command.target
                and b.cancelled
                and b.start <= r.frame < b.gone <= r.frame + WINDOW
            ),
            None,
        )
        if not base:
            continue
        xy = base.xy
        end = base.gone
        if any(
            abs(d.frame - end) < WINDOW and dist(d.xy, xy) <= RADIUS and d.involves(r.ids)
            for d in s.losses
        ):
            continue
        orders = [
            a
            for a in s.orders
            if r.frame - LOOK <= a.frame < end
            and valid(s, a)
            and a.progress >= 0.48
            and dist(a.xy, xy) <= distance * 0.30
            and a.overlap(r) >= SHARED
            and not a.pending
        ]
        if not orders:
            continue
        best = max(orders, key=lambda q: (len(q.ids), -q.frame))
        if any(
            r.frame - 8 * FPS <= f <= end + 4 * FPS and tag in best.ids and dist(loc, xy) <= RADIUS
            for f, tag, loc in s.seen
        ) or any(
            valid(enemy, a)
            and a.command.target in best.ids
            and dist(a.xy, xy) <= RADIUS
            and orders[0].frame <= a.frame < end
            for a in enemy.orders
        ):
            return Wave(
                "Pressure",
                best,
                orders[0],
                economy(s, best),
                end,
                [],
                [],
                [r],
                0,
                cancelled=True,
                major=True,
                complete=orders[0],
                cancellation=end,
            )
    return None


def army_exchange(pair, group):
    """Two committed armies can disengage with few casualties on either side."""
    minutes = group[0].frame / FPS / 60
    return (
        all(
            w
            and w.order.share >= BULK
            and w.linked >= max(2, minutes / 2)
            and military_losses(w.impact)
            for w in pair
        )
        and military_losses(group) >= minutes
    )


def closing_fight(s, w):
    """Rescue an actual pre-contact army order if the game ends during the fight."""
    # Fronts start at or before 12:00. The tracker covers a further minute,
    # so reaching its cutoff in a long replay cannot simulate a game ending.
    if (
        w.reply
        or w.order.pending
        or w.order.frame >= w.boundary
        or w.order.share < BULK
        or s.end - w.boundary > FINAL_WINDOW
        or s.end - w.losses[-1].frame > 10 * FPS
    ):
        return False
    fighters = {tag for tag, kind in w.order.ids.items() if kind in FIGHTERS}
    if len(fighters) < 3:
        return False
    # A cloaked attack can destroy a mineral line while losing just one
    # attacker. Require the selected troops to have actually fought there.
    combat = [d for d in w.losses if d.kind in FIGHTERS and d.involves(fighters)]
    if not combat:
        return False
    workers = w.before or w.economy.workers
    if w.role == "Defense" and workers and w.lost >= max(4, workers / 4):
        return True
    # A one-sided loss can also end the game before a mutual exchange.
    # An attack needs losses from the attacking group itself. Finishing
    # with a successful worker raid is not evidence of another army push.
    minutes = w.losses[0].frame / FPS / 60
    if w.role != "Defense":
        combat = [d for d in combat if d.tag in fighters]
        if len(combat) * 4 < len(fighters):
            return False
    return military_losses(combat) >= max(3, minutes / 2) and len(links(w.order, combat)) >= 2


def commitments(sides):
    chosen = [None, None]
    closing = [None, None]
    raids = [None, None]
    exchange = [None, None]
    for group in fronts(sides[0].losses):
        pair = classify(sides, group)
        if not any(exchange) and army_exchange(pair, group):
            exchange = pair
        for i, w in enumerate(pair):
            if w and not chosen[i] and not w.major and closing_fight(sides[i], w):
                last = closing[i]
                if not last or w.losses[-1].frame > last.losses[-1].frame:
                    closing[i] = w
            if w and w.major and not chosen[i]:
                chosen[i] = w
            elif (
                w
                and w.raid
                and (not raids[i] or (w.role == "Attack" and raids[i].role == "Harass"))
            ):
                raids[i] = w
        if all(chosen):
            break
    for i, s in enumerate(sides):
        quiet = cancelled_base(s, sides[1 - i])
        pick = chosen[i]
        if quiet and (not pick or quiet.boundary < pick.boundary):
            pick = quiet
        # A smaller exchange can rescue a missing benchmark or a harassment-only
        # fallback. It must not move an established order back to an early skirmish.
        fallback = raids[i]
        if not pick and exchange[i] and (not fallback or fallback.role == "Harass"):
            fallback = exchange[i]
            if fallback.role == "Harass":
                fallback = replace(fallback, role="Attack")
        last = closing[i]
        if (
            not pick
            and last
            and (
                not fallback
                or (
                    fallback.role == "Harass"
                    and fallback.order.frame < last.first.frame
                    and len(fallback.order.ids) < len(last.order.ids)
                )
            )
        ):
            role = "Attack" if last.role == "Harass" else last.role
            fallback = replace(last, role=role, final_fight=True)
        yield pick or fallback
