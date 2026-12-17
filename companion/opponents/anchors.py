"""Turn a verified opening into map-independent relationships before choosing tiles."""

from dataclasses import asdict, dataclass
from math import dist

from .rules import ADDONS, PRODUCTION, forward_structure
from .tracker import BASES, FPS, GAS

TOWN = BASES | {"ORBITALCOMMAND"}
DEFENSE = {
    "SPINECRAWLER",
    "SPORECRAWLER",
    "BUNKER",
    "SHIELDBATTERY",
    "PHOTONCANNON",
    "MISSILETURRET",
}
PARENTS = PRODUCTION | ADDONS


@dataclass(frozen=True)
class Anchor:
    """A numbered base, a replay step sharing its tile, or a particular Pylon."""

    role: str
    base: int = 0
    shared: int | None = None
    power: int | None = None
    rich: bool = False


@dataclass(frozen=True)
class Blueprint:
    anchors: dict[int, Anchor]
    injects: tuple[int, ...]
    shifted: tuple[int, ...]

    def payload(self):
        return {
            "anchors": {str(i): asdict(a) for i, a in self.anchors.items()},
            "injects": list(self.injects),
            "shifted": list(self.shifted),
        }

    @classmethod
    def load(cls, data):
        return cls(
            {int(i): Anchor(**a) for i, a in data["anchors"].items()},
            tuple(data["injects"]),
            tuple(data["shifted"]),
        )


def prerequisite(plan):
    """Conservative scope. Keep unsupported openings available on their source map."""
    if plan.get("custom"):
        return "Adaptive needs a replay with two verified 12-worker starts."
    if plan["style"] == "Proxy" or any(forward_structure(g, plan) for g in plan["goals"]):
        return "Proxy openings need their original map. Use Replay Accurate."
    if any(g["kind"] in {"NYDUSNETWORK", "NYDUSCANAL"} for g in plan["goals"]):
        return "Nydus openings need their original map. Use Replay Accurate."
    # A concealed production cluster can still be on our half of the map.
    # Flag it in the picker before loading geometry, even under a non-Proxy tag.
    homes = [plan["origin"], *(g["site"] for g in plan["goals"] if g["kind"] in TOWN and g["site"])]
    if any(
        g["site"] and g["kind"] != "PYLON" and all(dist(g["site"], home) > 30 for home in homes)
        for g in plan["goals"]
    ):
        return "A forward position needs the original map. Use Replay Accurate."
    return ""


def blueprint(plan, source):
    """Classify sites once, in source order. No original tile is copied to the new map."""
    if problem := prerequisite(plan):
        raise ValueError(problem)
    origin, enemy = tuple(plan["origin"]), tuple(plan["other"])
    if {origin, enemy} != set(source.starts):
        raise ValueError("The opening does not match the source map's two starts.")
    goals = plan["goals"]
    placed = {i: g for i, g in enumerate(goals) if g["site"] is not None}
    anchors = {}
    bases = [origin]
    town_sites = {}
    # The first mining expansion becomes the destination natural. A CC built in
    # the main for a later lift and a macro Hatchery are separate from this list.
    for i, g in placed.items():
        if g["kind"] not in TOWN:
            continue
        p = tuple(g["site"])
        site = min(source.bases, key=lambda b: dist(p, b.center))
        # A town hall in the replay can sit behind minerals that were cleared,
        # or on the other side of a shared gold line. Count the observed
        # mining arc without asking a target worker to clear anything.
        on_line = sum(5.75 <= dist(p, m) < 10 for m in source.minerals) >= 5
        if dist(p, site.center) <= 3.5 or on_line:
            slot = next((j for j, b in enumerate(bases) if dist(p, b) < 3.5), None)
            if slot is None:
                slot = len(bases)
                bases.append(p)
            # A brief lift (e.g. to clear the foundation) can end on exactly
            # the original resource line. The building still owns that tile.
            if slot in town_sites and g.get("op") != "land":
                raise ValueError("This opening rebuilds a lost expansion. Use Replay Accurate.")
            anchors[i] = Anchor("town", slot, shared=town_sites.get(slot))
            town_sites.setdefault(slot, i)

    def home(p):
        if not source.contains(p):
            raise ValueError("An opening coordinate is outside the source map.")
        level = source.level[source.index(p)]
        return min(
            range(len(bases)),
            key=lambda j: (
                dist(bases[j], p) + (9 if source.level[source.index(bases[j])] != level else 0)
            ),
        )

    pads = {}
    other_halls = {}
    pylons = []
    shifted = []
    ramp = source.sides[origin].ramp
    for i, g in placed.items():
        if i in anchors:
            continue
        kind = g["kind"]
        p = tuple(g["site"])
        slot = home(p)
        distance = dist(p, bases[slot])
        if kind in {"QUEEN", "LAIR", "HIVE"}:
            anchors[i] = Anchor("queen", slot, shared=other_halls.get(p))
            continue
        if kind in GAS:
            if distance > 12 or dist(p, enemy) < dist(p, origin):
                raise ValueError("Forward gas needs the source map. Use Replay Accurate.")
            # Keep source resource evidence in this session's layout. A cached
            # replay ticket already carries the exact site and source map hash.
            rich = plan["race"] == "Zerg" and kind == "EXTRACTOR" and p in source.rich_geysers
            anchors[i] = Anchor("gas", slot, rich=rich)
            continue
        if distance > 30 or dist(p, enemy) < dist(p, origin):
            # A completed, isolated supply Pylon can supply the same army at home.
            # Do not silently relocate proxy production, cannon rushes or warp-ins.
            if kind != "PYLON" or any(
                j > i
                and dist(p, other["site"]) <= 7
                and other["kind"] not in TOWN | GAS | {"PYLON"}
                for j, other in placed.items()
            ):
                raise ValueError("A forward position needs the original map. Use Replay Accurate.")
            slot = 0
            shifted.append(i)
        if kind in TOWN:
            if kind == "NEXUS" or distance > 23:
                raise ValueError("This expansion needs the original terrain. Use Replay Accurate.")
            anchors[i] = Anchor("macro", slot, shared=other_halls.get(p))
            other_halls.setdefault(p, i)
            continue
        if kind in PARENTS and p in pads:
            # Add-ons and every later landing at the same pad follow the first
            # building's *adapted* location, including a second swap.
            anchors[i] = Anchor("pad", anchors[pads[p]].base, shared=pads[p])
            continue
        if kind in ADDONS:
            raise ValueError("Cannot identify the parent of an add-on on this map.")
        if kind in PRODUCTION:
            pads[p] = i
        role = "defense" if kind in DEFENSE else "production"
        if slot == 0 and ramp and dist(p, ramp) < 7:
            role = "ramp"
        if kind == "PYLON":
            pylons.append(i)
        if plan["race"] == "Protoss" and kind != "PYLON":
            powering = [
                j
                for j in pylons
                if goals[j]["end"] <= g["start"] + round(2 * FPS) and j not in shifted
            ]
            if not powering:
                raise ValueError("This opening relies on an unrecorded power source.")
            power = min(powering, key=lambda j: dist(goals[j]["site"], p))
            if g.get("op") == "warp":
                role = "warp"
            anchors[i] = Anchor(role, anchors[power].base, power=power)
        else:
            anchors[i] = Anchor(role, slot)
    return Blueprint(anchors, tuple(home(xy) for _, xy in plan.get("injects", ())), tuple(shifted))
