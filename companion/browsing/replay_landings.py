"""Fill confirmed gaps after a lift or uproot using local replay evidence."""

from dataclasses import replace

from ..opponents.compiler import landing_site, player_commands
from ..replay_field import Mark, point


def placement(move, field, orders):
    name = move.name
    kind = name.replace(" ", "").upper()
    simultaneous = {
        other.tag: other
        for other in field.relocations
        if other.owner == move.owner
        and other.name == name
        and other.tag != move.tag
        and other.lifted <= move.frame
        and move.lifted <= other.frame
    }
    if name.endswith("Crawler"):
        roots = [
            event
            for event in orders.get("ROOT" + kind, ())
            if move.lifted <= event.frame <= move.frame
        ]
        if roots and not simultaneous:
            return point(getattr(roots[-1], "location", None))
        return None

    # Landing on a pad changes its recorded type on this loop or the next.
    # A directly queued add-on can likewise supply the producer's center.
    sites = {
        (m.x - 2.5, m.y + 0.5)
        for m in field.structures
        if m.owner == move.owner
        and m.name in (name + " Reactor", name + " Tech Lab")
        and move.frame <= m.frame <= move.frame + 1
    }
    if not simultaneous and len(sites) == 1:
        return point(sites.pop())
    action = "LAND" + kind
    commands = {
        key: orders.get(key, ())
        for key in (action, "BUILD" + kind + "TECHLAB", "BUILD" + kind + "REACTOR")
    }
    if simultaneous:
        # A group order alone cannot put two orbitals on one pad. A separate
        # redirect for each other selected building can disambiguate it.
        orders_in_flight = [c for c in commands[action] if move.lifted <= c.frame <= move.frame]
        latest = next((c for c in reversed(orders_in_flight) if move.tag in c.selected), None)
        if not latest:
            return None
        for tag in latest.selected - {move.tag}:
            other = simultaneous.get(tag)
            if not other or not any(
                c.selected == {tag}
                and latest.frame < c.frame <= other.frame
                and c.location != latest.location
                for c in orders_in_flight
            ):
                return None
        return point(latest.location)
    try:
        return point(landing_site(commands, kind, move.lifted, move.frame, {}, tag=move.tag))
    except ValueError:
        return None


def restore(field, game):
    """Markers start on touchdown, expire on the next lift, sighting or death."""
    commands = {
        p.pid: player_commands(game, p, game.frames)
        for p in game.players
        if any(m.owner == p.pid for m in field.relocations)
    }
    buildings = list(field.structures)
    for move in field.relocations:
        if move.until == move.frame or move.owner not in commands:
            continue
        where = placement(move, field, commands[move.owner])
        if where:
            buildings.append(
                Mark(
                    move.frame,
                    move.owner,
                    move.name,
                    *where,
                    move.role,
                    until=move.until,
                    tag=move.tag,
                )
            )
    return replace(
        field, structures=tuple(sorted(buildings, key=lambda m: m.frame)), relocations=()
    )
