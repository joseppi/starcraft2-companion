"""Choose an installed target edition and prepare an Adaptive layout for each start."""

from collections import Counter, OrderedDict
from dataclasses import dataclass

from companion.map_depot import LADDER

from . import starts
from .adaptive import Adaptation, branch, checksum
from .anchors import blueprint, prerequisite
from .atlas import read_terrain
from .sites import Allocator
from .tickets import digest as sha


@dataclass(frozen=True)
class Edition:
    name: str
    digest: str
    label: str
    ladder: bool


def editions(catalog, tickets):
    """Offer installed pool maps and exact local editions previously used in a game."""
    choices = {}
    for name, digest in LADDER.items():
        try:
            terrain = read_terrain(digest, catalog.map_data(digest))
            if len(terrain.sides) == 2:
                choices[digest] = name
        except (OSError, ValueError):
            continue
    local = {
        ticket.map_id: ticket.arena
        for ticket in tickets
        if ticket.root == catalog.library and ticket.trial and ticket.map_id not in choices
    }
    # An imported file may supply an opening. It cannot register itself as a
    # trusted ladder edition. Recheck exact map bytes before every launch.
    for digest, name in sorted(local.items(), key=lambda pair: (pair[1].casefold(), pair[0])):
        if (catalog.library / "maps" / f"{digest}.s2ma").is_file():
            choices[digest] = name
    names = Counter(choices.values())
    return tuple(
        Edition(
            name,
            digest,
            name if names[name] == 1 else f"{name} · {digest[:6]}",
            digest in LADDER.values(),
        )
        for digest, name in choices.items()
    )


def retain(items, key, build, maximum):
    if key not in items:
        items[key] = build()
        if len(items) > maximum:
            items.popitem(last=False)
    items.move_to_end(key)
    return items[key]


class Transfers:
    """Bound the session cache. Never write these layouts into the ticket library."""

    def __init__(self):
        self.maps = OrderedDict()
        self.sites = OrderedDict()

    def terrain(self, digest, data):
        if sha(data) != digest:
            raise ValueError("The selected map changed.")
        return retain(self.maps, digest, lambda: read_terrain(digest, data), 5)

    def prepare(self, catalog, ticket, edition, controller):
        plan, raw = catalog.resolve(ticket)
        if reason := prerequisite(plan):
            raise ValueError(reason)
        starts.require(catalog, plan)
        source = self.terrain(ticket.map_id, raw)
        pattern = blueprint(plan, source)
        target = self.terrain(edition.digest, catalog.map_data(edition.digest))
        return self.layout(plan, pattern, edition, target, controller)

    def layout(self, plan, pattern, edition, target, controller):
        """Use the same per-spawn cache in Play and in read-only map audits."""
        original = checksum(plan)
        variants = {}
        for start in target.starts:
            key = branch(original, edition.digest, start, controller)
            variants[key] = retain(
                self.sites,
                key,
                lambda start=start: Allocator(plan, pattern, target, start).allocate(),
                64,
            )
        result = Adaptation(original, edition.digest, edition.name, controller, pattern, variants)
        result.check(plan)
        return result
