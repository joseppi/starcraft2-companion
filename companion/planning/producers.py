"""One timeline per physical production building. All times are replay frames."""

from ..model import Producer
from .extract import BUILDINGS, TROOPS
from .spec import TRAIN

# A Hellbat can be trained directly as well as transformed from a Hellion.
PRODUCTION_UNITS = TRAIN | {"Factory": (*TRAIN["Factory"], "Hellbat")}
UPGRADE_LOOPS = {"OrbitalCommand": 560, "PlanetaryFortress": 800}
UPGRADES = {"OrbitalCommand": "Orbital Command", "PlanetaryFortress": "Planetary Fortress"}


def extract_producers(events, pid, last, *, reviewed=None):
    rows = {}
    locations = {}
    modules = {}
    attached = {}
    landed = {}
    upgrade_orders = {name: [] for name in UPGRADES}
    incomplete = set()
    trained = {}

    def detach(tag, frame):
        if (parent := attached.pop(tag, None)) is not None:
            rows[parent].attachments.append((frame, "", None))

    def attach(tag, raw, frame):
        module, loc, done = modules[tag]
        kind = raw.removesuffix(module.replace(" ", ""))
        if not kind:
            detach(tag, frame)
            return
        # The add-on pad is exactly three tracker cells to the right of a stationary
        # producer. After a flight only a unique, confirmed landing can rebind a pad.
        valid = [
            k
            for k, r in rows.items()
            if r.kind == kind
            and r.lost is None
            and r.ready is not None
            and not (r.flights and r.flights[-1][1])
        ]
        matches = [k for k in valid if loc and locations.get(k) == (loc[0] - 3, loc[1])]
        if not matches:
            matches = [k for k in valid if 0 <= frame - landed.get(k, -5) <= 2]
        if not matches and len(valid) == 1:
            matches = valid
        if len(matches) == 1:
            parent = matches[0]
            if attached.get(tag) == parent:
                return
            detach(tag, frame)
            attached[tag] = parent
            rows[parent].attachments.append((frame, module, done))
            if loc:
                locations[parent] = loc[0] - 3, loc[1]

    for e in events:
        frame = e.frame
        if frame > last:
            break
        tag = getattr(e, "unit_id", None)
        raw = getattr(e, "unit_type_name", "")
        if e.name in ("UnitBornEvent", "UnitInitEvent") and e.control_pid == pid:
            ready = frame if e.name == "UnitBornEvent" else None
            kind = BUILDINGS.get(raw)
            if kind in PRODUCTION_UNITS:
                rows[tag] = Producer(kind=kind, start=frame, ready=ready)
                locations[tag] = getattr(e, "location", None)
            elif raw.endswith(("Reactor", "TechLab")):
                module = "Tech Lab" if raw.endswith("TechLab") else "Reactor"
                modules[tag] = module, getattr(e, "location", None), ready
                attach(tag, raw, frame)
            elif frame and ready is not None and (unit := TROOPS.get(raw)) and unit != "MULE":
                row = rows.get(getattr(e, "producer_id", None))
                if reviewed is not None:
                    # The older Game 5 recording has no creator tags. Its checked
                    # location data identifies a single producer for each batch.
                    row = list(rows.values())[reviewed[frame, unit]]
                if (
                    row
                    and unit in PRODUCTION_UNITS[row.kind]
                    and row.ready is not None
                    and row.lost is None
                ):
                    if tag is not None:
                        trained[tag] = row, len(row.births)
                    row.births.append((frame, unit))
                else:
                    incomplete.update(k for k, units in PRODUCTION_UNITS.items() if unit in units)
        elif e.name == "UnitDoneEvent":
            if tag in rows:
                rows[tag].ready = frame
            elif tag in modules:
                module, loc, _ = modules[tag]
                modules[tag] = module, loc, frame
                if tag in attached:
                    changes = rows[attached[tag]].attachments
                    start, name, _ = changes[-1]
                    changes[-1] = start, name, frame
        elif e.name == "UnitDiedEvent":
            if tag in trained:
                row, index = trained.pop(tag)
                row.deaths[index] = frame
            elif tag in rows:
                rows[tag].lost = frame
            elif tag in modules:
                detach(tag, frame)
        elif e.name == "UnitTypeChangeEvent":
            if tag in modules:
                attach(tag, raw, frame)
            elif tag in rows:
                row = rows[tag]
                flying = raw.endswith("Flying")
                if flying:
                    row.flights.append((frame, True))
                    locations.pop(tag, None)
                    for key, parent in tuple(attached.items()):
                        if parent == tag:
                            detach(key, frame)
                elif row.flights and row.flights[-1][1]:
                    row.flights.append((frame, False))
                    landed[tag] = frame
                elif raw in UPGRADES:
                    target = frame - UPGRADE_LOOPS[raw]
                    orders = upgrade_orders[raw]
                    start = next((f for f in orders if abs(f - target) <= 4), frame)
                    if start != frame:
                        orders.remove(start)
                    row.attachments.append((start, UPGRADES[raw], frame))
        elif (
            getattr(e, "ability_name", "")
            and getattr(getattr(e, "player", None), "pid", None) == pid
        ):
            name = e.ability_name.removeprefix("UpgradeTo")
            if name in upgrade_orders:
                upgrade_orders[name].append(frame)
    for row in rows.values():
        row.complete_history = row.kind not in incomplete
    return list(rows.values())
