"""One optional, smaller action before the first push. Never fill in missing units."""

from dataclasses import dataclass, replace
from math import dist

from ...opponents.tracker import FPS
from ...replay_timeline import WORKERS
from .evidence import Opener, SecondDrop
from .tracker import ATTACK, FIGHTERS, TRANSPORTS, Order, Side, composition
from .waves import Wave, valid

ACTIVATIONS = ATTACK | {"GravitonBeam", "OracleRevelation"}
# Legacy of the Void cargo slots. Only unambiguous passenger types count.
# A replay Viking can be flying or landed under the same display name.
CARGO_SLOTS = {
    "Medivac": {
        "Marine": 1,
        "Reaper": 1,
        "Marauder": 2,
        "Ghost": 2,
        "Hellion": 2,
        "Widow Mine": 2,
        "Hellbat": 4,
        "Siege Tank": 4,
        "Cyclone": 4,
        "Thor": 8,
    },
    "Warp Prism": {
        "Zealot": 2,
        "Stalker": 2,
        "Adept": 2,
        "Sentry": 2,
        "High Templar": 2,
        "Dark Templar": 2,
        "Archon": 4,
        "Immortal": 4,
        "Disruptor": 4,
        "Colossus": 8,
    },
    "Transport Overlord": {
        "Zergling": 1,
        "Baneling": 2,
        "Queen": 2,
        "Roach": 2,
        "Hydralisk": 2,
        "Infestor": 2,
        "Lurker": 4,
        "Ravager": 4,
        "Swarm Host": 4,
        "Ultralisk": 8,
    },
}


def fits(ships, group):
    """Check the whole group. Never trim a selection to make a load plausible."""
    carriers = set(ships.values())
    if len(carriers) != 1 or len(group) <= len(ships):
        return False
    sizes = CARGO_SLOTS.get(next(iter(carriers)), {})
    passengers = [group[tag] for tag in group.keys() - ships.keys()]
    # All slot costs divide capacity, so the aggregate bound is sufficient.
    return all(k in sizes for k in passengers) and sum(sizes[k] for k in passengers) <= 8 * len(
        ships
    )


def payloads(s, order, stop):
    """Match the actual ships. A prior unload ends a previous trip."""
    ships = order.ids
    start = order.frame - round(90 * FPS)
    loads = []
    for earlier in reversed(s.orders):
        if earlier.frame >= order.frame:
            continue
        if earlier.frame <= start:
            break
        if earlier.command.ability.startswith("Unload") and ships.keys() & earlier.ids.keys():
            start = earlier.frame
            break
        if (
            earlier.command.ability in {"RightClick", "LoadMedivac"}
            and earlier.command.target in ships
            and earlier.target_owner == s.pid
            and not earlier.pending
            and FIGHTERS.issuperset(earlier.ids.values())
        ):
            loads.append((earlier.frame, earlier.command.target, earlier.ids, earlier.ready))
            if len(ships) == 1:
                yield earlier.frame, earlier.ids | ships, earlier.ready, "Load target"
    # A target update can inherit an unrelated ability. Accept it only if the
    # exact passenger set receives its own subsequent attack near the unload.
    by_ship = {}
    for frame, tag, group, ready in (*loads, *s.loads):
        if (
            tag in ships
            and start < frame < order.frame
            and (tag not in by_ship or by_ship[tag][0] < frame)
        ):
            by_ship[tag] = (frame, group, ready)
    if by_ship.keys() == ships.keys():
        cargo = {tag: kind for _, group, _ in by_ship.values() for tag, kind in group.items()}
        if fits(ships, cargo | ships) and any(
            order.frame < q.frame < stop
            and valid(s, q)
            and not q.pending
            and q.ids == cargo
            and q.progress >= 0.60
            and dist(q.xy, order.xy) <= 25
            for q in s.orders
        ):
            yield (
                max(f for f, _, _ in by_ship.values()),
                cargo | ships,
                max(t for _, _, t in by_ship.values()),
                "Passenger orders",
            )
    for frame, group, ready in s.groups:
        if (
            start < frame < order.frame
            and {tag: k for tag, k in group.items() if k in TRANSPORTS} == ships
        ):
            yield frame, group, ready, "Joint selection"


def drop(s, order, end, main_size):
    if not TRANSPORTS.issuperset(order.ids.values()):
        return None
    stop = min(end, order.frame + round(35 * FPS))
    nearby = {tag for f, tag, xy in s.seen if order.frame <= f < stop and dist(xy, order.xy) <= 30}
    for d in s.losses:
        if (
            order.frame <= d.frame < stop
            and dist(d.xy, order.xy) <= 30
            and s.progress(d.xy) >= 0.48
        ):
            nearby.update((d.tag, d.killer))
    verified = []
    for frame, group, ready, method in payloads(s, order, stop):
        cargo = group.keys() - order.ids.keys()
        if (
            not fits(order.ids, group)
            or (method != "Passenger orders" and (order.progress < 0.60 or not cargo <= nearby))
            or len(group) >= main_size
            or any(frame <= d.frame < order.frame and d.tag in group for d in s.losses)
            or any(n > order.alive.get(k, 0) for k, n in composition(group))
        ):
            continue
        linked = replace(order, ids=group, ready=max(order.ready, ready))
        verified.append((linked, frame, method))
    return max(
        verified,
        key=lambda item: (item[2] != "Joint selection", len(item[0].ids), item[1]),
        default=None,
    )


@dataclass(slots=True)
class Candidate:
    order: Order
    role: str
    score: tuple[int, int, int]
    participants: set[int]
    contact: int | None
    load_frame: int | None = None
    method: str | None = None
    second: SecondDrop | None = None


def split_landing(s, load, passengers, end):
    """Trace one transport to its first unload and the passengers seen fighting there."""
    ship = load.command.target
    unload = next(
        (
            q
            for q in s.orders
            if load.frame < q.frame < end
            and q.command.ability.startswith("Unload")
            and ship in q.ids
        ),
        None,
    )
    if (
        not unload
        or unload.pending
        or unload.ids != {ship: load.target_kind}
        or unload.progress < 0.60
        or unload.frame - load.frame > 90 * FPS
    ):
        return None
    stop = min(end, unload.frame + round(15 * FPS))
    observed = {
        tag
        for d in s.losses
        if unload.frame <= d.frame < stop and dist(d.xy, unload.xy) <= 16
        for tag in (d.tag, d.killer)
        if tag in passengers
    }
    if not observed <= load.ids.keys():
        return None
    group = {tag: kind for tag, kind in load.ids.items() if tag in observed} | unload.ids
    if (
        not fits(unload.ids, group)
        or any(load.frame <= d.frame < unload.frame and d.tag in group for d in s.losses)
        or any(n > unload.alive.get(k, 0) for k, n in composition(group))
    ):
        return None
    return replace(unload, ids=group, ready=max(unload.ready, load.ready))


def split_drops(s, end, size):
    """Two nearby load orders can divide one oversized selection between two ships."""
    if size <= 4:
        return
    loads = [
        r
        for r in s.orders
        if r.frame < end
        and r.command.ability in {"RightClick", "LoadMedivac"}
        and r.command.target
        and r.target_kind in TRANSPORTS
        and r.target_owner == s.pid
        and not r.pending
        and FIGHTERS.issuperset(r.ids.values())
    ]
    for i, a in enumerate(loads):
        if len(a.ids) + 2 >= size:
            continue
        ship = {a.command.target: a.target_kind}
        if fits(ship, a.ids | ship):
            continue
        for b in loads[i + 1 :]:
            if b.frame - a.frame > 2 * FPS:
                break
            if (
                a.target_kind != b.target_kind
                or b.command.target in ship
                or dist(a.xy, b.xy) > 12
                or not b.ids.items() <= a.ids.items()
            ):
                continue
            left = split_landing(s, a, a.ids, end)
            right = split_landing(s, b, a.ids, end)
            if (
                not left
                or not right
                or left.frame <= b.frame
                or abs(left.frame - right.frame) > 30 * FPS
                or dist(left.xy, right.xy) <= 32
                or left.ids.keys() & right.ids.keys()
                or not a.ids.keys() <= left.ids.keys() | right.ids.keys()
            ):
                continue
            # Order the trips by unload, which can be the reverse of loading.
            first, second = sorted(((left, a.frame), (right, b.frame)), key=lambda t: t[0].frame)
            order, frame = first
            yield Candidate(
                order,
                "Drop",
                (6, -order.frame, len(a.ids) + 2),
                set(),
                None,
                frame,
                "Load target",
                SecondDrop(load_frame=second[1], order=second[0].selection()),
            )


def candidates(s: Side, w: Wave):
    end = min(w.first.frame, w.boundary)
    main = w.order.ids
    yield from split_drops(s, end, len(main))
    for r in s.orders:
        if r.frame >= end:
            break
        if r.progress < 0.48 or r.pending or len(r.ids) >= len(main):
            continue
        cmd = r.command
        if cmd.ability.startswith("Unload"):
            if proof := drop(s, r, end, len(main)):
                group, frame, method = proof
                yield Candidate(
                    group, "Drop", (6, -r.frame, len(group.ids)), set(), None, frame, method
                )
            continue
        if (
            r.progress < 0.60
            or cmd.ability not in ACTIVATIONS
            or not FIGHTERS.intersection(r.ids.values())
            or (cmd.targeted and r.target_owner in (s.pid, None))
            or r.frame > round(450 * FPS)
        ):
            continue
        if end - r.frame < 20 * FPS and len(r.ids.keys() & main.keys()) >= len(r.ids) / 2:
            continue
        stop = min(end, r.frame + round(60 * FPS))
        losses = [
            d
            for d in s.losses
            if r.frame <= d.frame < stop and d.involves(r.ids) and s.progress(d.xy) >= 0.48
        ]
        kills = [d for d in losses if d.owner != s.pid]
        workers = sum(d.kind in WORKERS for d in kills)
        involved = {
            tag
            for f, tag, xy in s.seen
            if r.frame <= f < stop and tag in r.ids and dist(xy, r.xy) <= 32
        }
        involved.update(tag for d in losses for tag in (d.tag, d.killer) if tag in r.ids)
        route = 0
        if workers and (workers > 1 or len(r.ids) > 1):
            grade, role = 5, "Harass"
        elif len(r.ids) > 1 and involved:
            grade, role = 4, "Harass" if kills else "Poke"
        elif workers:
            grade, role = 3, "Harass"
        elif involved:
            grade, role = 2, "Poke"
        else:
            # Combat-capable scouts can establish a distinct trip without a kill.
            # Ordinary vision from a lone detector never qualifies.
            moves = [
                q
                for q in s.orders
                if r.frame <= q.frame < stop and q.ids == r.ids and q.progress >= 0.65
            ]
            if len(moves) < 2 or moves[-1].frame - moves[0].frame < 2 * FPS:
                continue
            grade, role = 1, "Scout" if len(r.ids) == 1 else "Poke"
            route = len({(round(q.xy[0]), round(q.xy[1])) for q in moves})
        yield Candidate(
            r, role, (grade, route, -r.frame), involved, losses[0].frame if losses else None
        )


def superseded(a, b):
    # A Reaper ordered out with Hellions can split off before the raid.
    # Require another actual command covering all participants at the same front.
    return (
        a.contact
        and a.order.frame < b.order.frame < a.contact
        and a.contact == b.contact
        and b.order.ids.keys() < a.order.ids.keys()
        and a.participants <= b.order.ids.keys()
        and all(k in FIGHTERS for tag, k in a.order.ids.items() if tag not in b.order.ids)
        and b.score[0] >= a.score[0]
    )


def opener(s: Side, w: Wave):
    if w.role == "Harass":
        return None
    options = list(candidates(s, w))
    eligible = (
        a for i, a in enumerate(options) if not any(superseded(a, b) for b in options[i + 1 :])
    )
    if pick := max(eligible, key=lambda a: a.score, default=None):
        prior = None
        if pick.role == "Drop":
            # Retain a separate earlier action for the title and evidence. A
            # routine scouting route alone is insufficient to name a second raid.
            passengers = set(pick.order.ids)
            if pick.second:
                passengers.update(t for _, tags in pick.second.order.members for t in tags)
            earlier = (
                a
                for a in options
                if a.contact
                and a.contact < pick.order.frame
                and len(a.order.ids) >= 2
                and a.participants == a.order.ids.keys()
                and a.order.ids.keys().isdisjoint(passengers)
            )
            if lead := max(earlier, key=lambda a: a.score, default=None):
                prior = lead.order.selection()
        return Opener(
            role=pick.role,
            order=pick.order.selection(),
            load_frame=pick.load_frame,
            load_method=pick.method,
            prior=prior,
            second=pick.second,
        )
    return None
