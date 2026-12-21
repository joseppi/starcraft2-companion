"""Army preparation and investment for reviewed Terran and Protoss openings."""

from math import dist

from companion.opponents.tracker import FPS
from tools.queenbot_combat import center


def stage_immortal(motion, free):
    """Bring the first Immortal to the waiting escorts without moving the Prism or its cargo."""
    ai = motion.ai
    heavy = next((u for u in free if u.type_id.name == "IMMORTAL"), None)
    if heavy is None or not heavy.is_idle or heavy.tag in ai.unit_tags_received_action:
        return False
    cargo = {u.tag for u in motion.squad()}
    escorts = [
        u
        for u in free
        if u.tag not in cargo
        and u.type_id.name in {"ADEPT", "STALKER", "SENTRY", "ZEALOT"}
        and dist(u.position, motion.home) <= 30
    ]
    if len(escorts) < 3:
        return False
    middle = center(escorts)
    site = min(escorts, key=lambda u: dist(u.position, middle)).position
    if dist(heavy.position, site) <= 6 or not motion.exits.reachable(site):
        return False
    grid = ai.mediator.get_ground_grid
    path = ai.mediator.find_raw_path(start=heavy.position, target=site, grid=grid, sensitivity=2)
    if not path or dist(path[-1], site) > 2:
        return False
    if not all(ai.mediator.is_position_safe(grid=grid, position=p) for p in [*path, site]):
        return False
    if not motion.send(heavy, "move", site):
        return False
    motion.emit("escort", actor=heavy.tag, site=tuple(site))
    return True


def investment(terran, counts):
    """Include units already in production before reserving another batch."""
    if terran:
        target = min(8, max(2, (counts["MARINE"] + 7) // 8))
        return "MEDIVAC", "STARPORT", max(0, target - counts["MEDIVAC"])
    target = min(8, 1 + (counts["STALKER"] + counts["ZEALOT"]) // 5)
    return "IMMORTAL", "ROBOTICSFACILITY", max(0, target - counts["IMMORTAL"])


def bio_research(plan):
    """Use only the planned facilities of a Terran bio opening against Zerg."""
    if plan["race"] != "Terran" or plan.get("against") != "Zerg":
        return ()
    kinds = {goal["kind"] for goal in plan["goals"]}
    if not {"MARINE", "BARRACKSTECHLAB"} <= kinds:
        return ()
    if "ENGINEERINGBAY" not in kinds:
        return ("STIMPACK", "SHIELDWALL")
    return ("STIMPACK", "TERRANINFANTRYWEAPONSLEVEL1", "TERRANINFANTRYARMORSLEVEL1", "SHIELDWALL")


def research(terran, strategy):
    if strategy == "Timing":
        return ("SHIELDWALL", "STIMPACK") if terran else ("WARPGATERESEARCH",)
    return ()


def allow_expansion(groups, elapsed):
    return groups.strategy != "Timing" or groups.launched or elapsed >= 150 * FPS


class Saving:
    """Give an idle producer a chance to afford a large purchase, then resume spending."""

    def __init__(self):
        self.started = None

    def hold(self, loop, needed):
        if not needed:
            self.started = None
            return False
        if self.started is None or loop - self.started >= 20 * FPS:
            self.started = loop
        return loop - self.started < 8 * FPS


def addon_goal(kind, total, labs, reactors):
    """Leave a research Lab, then scale parallel production on free pads."""
    if kind == "BARRACKS":
        if labs < 1 + (total >= 6):
            return "TECHLAB"
        if reactors < total - labs:
            return "REACTOR"
    if kind == "FACTORY":
        if labs < min(2, total):
            return "TECHLAB"
        if not reactors:
            return "REACTOR"
    if kind == "STARPORT" and not reactors:
        return "REACTOR"
    return None


def terran_choices(producer, lab, counts, air):
    """Ordered fallbacks for one available production slot, including pending units."""
    if producer == "BARRACKS":
        if lab and counts["MARAUDER"] < min(10, counts["MARINE"] // 5):
            return ("MARAUDER", "MARINE")
        return ("MARINE",)
    if producer == "FACTORY":
        if lab:
            return ("SIEGETANK",)
        return ("HELLION",) if counts["HELLION"] < 10 else ()
    bio = counts["MARINE"] + counts["MARAUDER"]
    options = []
    if counts["MEDIVAC"] < min(10, max(2, (bio + 6) // 7)):
        options.append("MEDIVAC")
    if air and counts["VIKINGFIGHTER"] < min(6, air + 1):
        options.append("VIKINGFIGHTER")
    return options


def hall_orders(idle, claimed, missing, room, upgrade):
    """Use upgraded halls first so an idle CC can still become an Orbital."""
    needed = min(missing, room)
    for hall in sorted(idle, key=lambda h: h.type_id.name == "COMMANDCENTER"):
        if hall.tag in claimed or hall.is_flying:
            continue
        if needed > 0:
            needed -= 1
            yield hall, "SCV"
        elif upgrade and hall.type_id.name == "COMMANDCENTER":
            yield hall, "ORBITALCOMMAND"
            break
