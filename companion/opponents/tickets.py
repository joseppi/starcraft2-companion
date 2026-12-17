"""Local data-only opening tickets. Only a scored private trial can verify a ticket."""

import json
from collections import Counter
from dataclasses import dataclass, field, replace
from functools import cache
from hashlib import sha256
from os import fstat
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import sleep

from companion.imports import MAX_REPLAY
from companion.map_depot import DIGEST, MAX_MAP, cached_archive

from . import controller, game5
from .anchors import prerequisite
from .moves import OUTGOING, PRISM_CAPACITY, objective
from .rules import (
    ADDONS,
    BUILDINGS,
    FLYERS,
    PRODUCER,
    PRODUCTION,
    RESEARCH,
    TAGS,
    TRAIN,
    VERSION,
    facing,
    forward_structure,
    legacy_cyclones,
)
from .tracker import ARMY, BASES, FPS, LIMIT, PATCHES, STARTS
from .zerg import FOUNDATIONS, orient
from .zerg import validate as validate_zerg

UNIT_LABELS = {
    "ROBOTICSFACILITY": "Robotics Facility",
    "COMMANDCENTER": "Command Center",
    "SIEGETANK": "Siege Tank",
    "WIDOWMINE": "Widow Mine",
    "VIKINGFIGHTER": "Viking",
    "WARPPRISM": "Warp Prism",
    "HIGHTEMPLAR": "High Templar",
    "DARKTEMPLAR": "Dark Templar",
    "VOIDRAY": "Void Ray",
    "OVERLORDTRANSPORT": "Transport Overlord",
    "FLEETBEACON": "Fleet Beacon",
    "FACTORYTECHLAB": "Factory Tech Lab",
    "SUPPLYDEPOT": "Supply Depot",
    "SCV": "SCV",
}
MAX_PLAN = 512 * 1024


def digest(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def identity(source, pid, arena, cutoff, version=VERSION):
    """Keep mirrors, map editions, opening lengths and controller versions separate."""
    if not DIGEST.fullmatch(source) or not DIGEST.fullmatch(arena):
        raise ValueError("This opening has no verified replay or map ID.")
    if (
        type(pid) is not int
        or not 1 <= pid <= 16
        or type(cutoff) is not int
        or not 0 < cutoff <= LIMIT
    ):
        raise ValueError("The opening has an invalid participant or duration.")
    return digest(encode([version, source, pid, arena, cutoff]))


def key_for(plan):
    return identity(
        plan["replay_sha256"], plan["pid"], plan["map_sha256"], plan["cutoff"], plan["version"]
    )


def atomic(path, content):
    path.parent.mkdir(exist_ok=True, parents=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as out:
            temporary = Path(out.name)
            out.write(content)
        # A concurrent reader on Windows can hold the old checkpoint open
        # briefly. Keep it intact and bound the wait for the replace.
        for delay in (0.01, 0.02, 0.04, 0.08, None):
            try:
                temporary.replace(path)
                return
            except PermissionError as exc:
                if delay is None or getattr(exc, "winerror", None) not in {5, 32, 33}:
                    raise
                sleep(delay)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def bounded(path, limit):
    with path.open("rb") as stream:
        size = fstat(stream.fileno()).st_size
        if not 0 < size <= limit:
            raise ValueError(f"{path.name} is empty or too large.")
        # A small local proof should not allocate an entire maximum-size
        # replay buffer every time the user browses the opponent cards.
        data = stream.read(size + 1)
    if len(data) != size:
        raise ValueError(f"{path.name} changed while loading.")
    return data


def checked(path, expected, limit):
    try:
        data = bounded(path, limit)
        if digest(data) == expected:
            return data
    except (OSError, ValueError):
        pass
    return None


def units(plan):
    counts = Counter()
    for entry in plan["goals"]:
        kind = entry["kind"]
        if kind in ARMY:
            counts[UNIT_LABELS.get(kind, kind.title())] += entry["count"]
    return tuple(counts.most_common())


def expansion_title(plan, army):
    """Distinguish routine expansions that otherwise share a generic unit name."""
    built = [g["kind"] for g in plan["goals"] if g.get("op", "build") == "build"]
    race = plan["race"]
    if race == "Zerg" and "SPAWNINGPOOL" in built and "HATCHERY" in built:
        opening = (
            "Hatch first" if built.index("HATCHERY") < built.index("SPAWNINGPOOL") else "Pool first"
        )
        units_made = dict(army)
        if units_made.keys() <= {"Queen", "Zergling", "Overseer"}:
            if count := units_made.get("Zergling"):
                return f"{opening} · {count} Lings"
            return opening
    if race == "Protoss" and "GATEWAY" in built and "NEXUS" in built:
        gates = built[: built.index("NEXUS")].count("GATEWAY")
        opening = ("Nexus first", "Gateway expand", "Two-Gate expand")
        if gates < len(opening):
            return opening[gates] + (" · " + army[0][0] if army else "")
    if race == "Terran":
        if all(built.count(k) == 1 for k in PRODUCTION):
            return "1-1-1"
        if "COMMANDCENTER" in built:
            before = built[: built.index("COMMANDCENTER")]
            if "FACTORY" in before:
                return "Factory expand"
            if before.count("BARRACKS") == 1:
                return "Barracks expand"
    return None


def title(plan):
    if plan.get("name"):
        return plan["name"]
    # The most numerous unit is often a Marine or Zergling, even when the
    # opening is defined by a single Oracle, Banshee or transport.
    kinds = Counter(g["kind"] for g in plan["goals"])
    if plan["style"] == "Eco":
        return {
            "Terran": "Fast third Command Center",
            "Protoss": "Fast third Nexus",
            "Zerg": "Fast third Hatchery",
        }[plan["race"]]
    if plan["style"] == "Proxy":
        for g in plan["goals"]:
            if forward_structure(g, plan):
                return "Forward " + UNIT_LABELS.get(g["kind"], g["kind"].title())
    focus = {
        "drop": "Widow Mine drop",
        "mutalisk": "Mutalisk raid",
        "oracle": "Oracle harassment",
        "banshee": "Banshee harassment",
        "blink": "Blink Stalkers",
        "immortal": "Immortal + Warp Prism" if kinds["WARPPRISM"] else "Immortal timing",
        "hellions": "Hellion pressure",
        "speed": "Ling–Bane" if kinds["BANELING"] else "Zergling pressure",
        "roach": "Roach + Ravager" if kinds["RAVAGER"] else "Roach pressure",
    }
    if kinds["STIMPACK"]:
        focus["bio"] = "Stim bio"
    if (plan.get("move") or {}).get("payload"):
        focus["bio"] = "Stim · Two Medivacs" if kinds["STIMPACK"] else "Two-Medivac drop"
    if name := focus.get(objective(plan)):
        return name
    army = units(plan)
    if plan["style"] == "Standard" and (name := expansion_title(plan, army)):
        return name
    names = [name for name, _ in army if name != "Queen"] or [name for name, _ in army]
    return (
        " + ".join(names[:2])
        or {"Terran": "Command Center", "Protoss": "Nexus", "Zerg": "Hatchery"}[plan["race"]]
        + " opening"
    )


def checkpoint(plan):
    """A useful reference time for the card, separate from the production cutoff."""
    move = plan.get("move")
    if move:
        action = {
            "mutalisk": "Raid",
            "drop": "Move out",
            "oracle": "Raid",
            "banshee": "Raid",
            "blink": "Move out",
            "hellions": "Move out",
        }.get(move["intent"], "Push")
        return action, round(move["loop"] / FPS)
    bases = 1
    for goal in plan["goals"]:
        if goal.get("op", "build") != "build" or not goal.get("site"):
            continue
        if goal["kind"] in BASES:
            bases += 1
            if (plan["style"], bases) in {("Standard", 2), ("Eco", 3)}:
                return ("Expand" if bases == 2 else "Third base"), round(goal["start"] / FPS)
        if plan["style"] == "Proxy" and forward_structure(goal, plan):
            return "Proxy", round(goal["start"] / FPS)
    return None


def timing_path(root, proof):
    """Optional labels are specific to one observed run, independent of validation."""
    return root / "timings" / (digest(encode(proof)) + ".json")


@dataclass(frozen=True)
class Trial:
    steps: int
    sites: int
    furthest: float
    delta: float
    move: bool
    within_30s: int | None = None
    largest_delta: float | None = None
    milestone: str = field(default="", compare=False)
    outliers: tuple[tuple[int, str, float], ...] = field(default=(), compare=False)

    def with_timings(self, root, proof, plan):
        """Only decorate a previously validated trial. Never change its grade or timing."""
        if self.within_30s is None or self.within_30s == self.steps:
            return self
        try:
            notes = json.loads(bounded(timing_path(root, proof), 32 * 1024))
            goals = plan["goals"]
            landmark = notes["milestone"]
            if not any(g["kind"] == landmark for g in goals):
                return self
            labels = {}
            for step, delta in notes["steps"]:
                if (
                    type(step) is not int
                    or not 1 <= step <= self.steps
                    or step in labels
                    or type(delta) not in (int, float)
                    or not 30 < abs(delta) <= 3600
                ):
                    return self
                goal = goals[step - 1]
                name = UNIT_LABELS.get(goal["kind"], goal["kind"].title())
                if goal.get("op") == "land":
                    name += " landing"
                labels[step] = (step, name, delta)
            if len(labels) != self.steps - self.within_30s:
                return self
            items = sorted(labels.values(), key=lambda item: -abs(item[2]))
            if items[0][2] != self.largest_delta:
                return self
            return replace(
                self,
                milestone=UNIT_LABELS.get(landmark, landmark.title()),
                outliers=tuple(items),
            )
        except (OSError, ValueError, TypeError, KeyError):
            return self

    @classmethod
    def from_proof(cls, proof):
        """Optional measured details from one local pass, never from imported data."""
        sites = proof.get("placements")
        offset = proof.get("max_offset")
        milestone = proof.get("timing")
        departure = proof.get("launch_delta")
        move = departure is not None
        timing = departure if move else milestone
        within = proof.get("within_30s")
        worst = proof.get("largest_delta")
        if (within is not None or worst is not None) and not (
            type(within) is int
            and 0 <= within <= proof["confirmed"]
            and type(worst) in (float, int)
            and abs(worst) <= 3600
            and (abs(worst) <= 30) == (within == proof["confirmed"])
        ):
            return None
        if (
            type(sites) is int
            and 0 <= sites <= proof["confirmed"]
            and type(offset) in (float, int)
            and 0 <= offset <= 3
            and type(milestone) in (float, int)
            and -30 <= milestone <= 30
            and type(timing) in (float, int)
            and -30 <= timing <= 30
        ):
            return cls(proof["confirmed"], sites, offset, timing, move, within, worst)
        return None


@dataclass(frozen=True)
class Ticket:
    key: str
    race: str
    player: str
    title: str
    style: str
    arena: str
    map_id: str
    against: str
    opponent: str
    duration: int
    army: tuple[tuple[str, int], ...]
    status: str
    proof: str
    root: Path
    checksum: str
    checkpoint: tuple[str, int] | None = None
    legacy_cyclones: bool = False
    trial: Trial | None = None
    needs_retest: bool = False
    adaptive_issue: str = ""

    @property
    def original_only(self):
        return bool(self.adaptive_issue) or self.style == "Proxy" or self.status == "Custom"

    @property
    def matchup(self):
        return f"{self.race[0]}v{self.against[0]}"


def point(value):
    return (
        isinstance(value, (tuple, list))
        and len(value) == 2
        and all(type(n) in (float, int) and 0 <= n <= 512 for n in value)
    )


def validate_goals(plan):
    """Reject malformed cached orders before starting either game process."""
    origin, other = plan["origin"], plan["other"]
    if (
        not point(origin)
        or not point(other)
        or tuple(origin) == tuple(other)
        or type(plan["swap"]) is not bool
        or tuple(plan.get("signs", (-1, -1))) not in {(1, 1), (1, -1), (-1, 1), (-1, -1)}
        or not all(point(a) and point(b) for a, b in plan["opposite_gas"])
    ):
        raise ValueError("Invalid map layout.")
    race = plan["race"]
    previous = 0
    for goal in plan["goals"]:
        start, end = goal["start"], goal["end"]
        if (
            type(start) is not int
            or type(end) is not int
            or not previous <= start < end <= round(540 * FPS)
            or start > plan["cutoff"]
            or type(goal["count"]) is not int
            or (goal["site"] is not None and not point(goal["site"]))
        ):
            raise ValueError("Invalid opening step or placement.")
        previous = start
    if race == "Zerg":
        if len(plan.get("injects", ())) > 64 or not all(
            type(at) is int and 0 <= at <= plan["cutoff"] and point(xy)
            for at, xy in plan.get("injects", ())
        ):
            raise ValueError("Invalid injection schedule.")
        for spawn in (origin, other):
            validate_zerg(orient(plan, spawn))
        return
    if (
        type(plan["main"]) is not int
        or plan["main"] <= 0
        or not all(
            type(at) is int and 0 <= at <= plan["cutoff"] and type(tag) is int
            for at, tag in plan["boosts"]
        )
    ):
        raise ValueError("Invalid production source.")
    kinds = {
        "build": BUILDINGS[race],
        "train": {k for k, parent in PRODUCER.items() if parent in BUILDINGS[race]},
        "research": {
            k
            for k, (parent, _) in RESEARCH.items()
            if parent in BUILDINGS[race] or (race == "Terran" and parent in ADDONS)
        },
        "morph": {"ORBITALCOMMAND" if race == "Terran" else "WARPGATE"},
        "warp": TRAIN["GATEWAY"] if race == "Protoss" else (),
        "merge": {"ARCHON"} if race == "Protoss" else (),
        "land": FLYERS if race == "Terran" else (),
        "addon": ADDONS if race == "Terran" else (),
    }
    for start in (origin, other):
        templars = {}
        for g in facing(plan, start):
            if (
                g["kind"] not in kinds[g["op"]]
                or g["count"] != 1
                or any(type(g[k]) is not int or g[k] < 0 for k in ("producer", "tag"))
                or (g["op"] in {"build", "warp", "addon", "land"} and not point(g["site"]))
            ):
                raise ValueError("Unsupported production or placement.")
            if g["kind"] in {"HIGHTEMPLAR", "DARKTEMPLAR"}:
                templars[g["tag"]] = g["end"]
            if g["op"] == "merge":
                if g["site"] is not None or g["end"] - g["start"] != 192:
                    raise ValueError("Invalid Archon merge.")
                for donor in (g["producer"], g.get("partner")):
                    if (
                        type(donor) is not int
                        or donor <= 0
                        or templars.pop(donor, g["start"] + 1) > g["start"]
                    ):
                        raise ValueError("Missing or unavailable Templar.")


def validate(plan):
    try:
        return validated_key(plan)
    except (AttributeError, KeyError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError("Malformed opening. Prepare it again.") from exc


def validated_key(plan):
    if "adaptive" in plan or "source_map" in plan:
        raise ValueError("An adapted game cannot replace or verify a replay ticket.")
    if (
        plan["version"] != VERSION
        or not (
            plan["release"] in PATCHES
            or game5.matches(plan["release"], plan["replay_sha256"], plan["map_sha256"])
        )
        or plan["race"] not in STARTS
        or plan["against"] not in STARTS
        or plan["style"] not in TAGS
        or not isinstance(plan["goals"], list)
        or not 0 < len(plan["goals"]) <= 512
    ):
        raise ValueError("This opening must be compiled again with the current controller.")
    for name in ("player", "opponent", "map_name"):
        if not isinstance(plan[name], str) or not 0 < len(plan[name]) <= 200:
            raise ValueError("Missing or invalid opening details.")
    key = key_for(plan)
    validate_goals(plan)
    move = plan.get("move")
    if move is not None and (
        not isinstance(move, dict)
        or move["intent"] not in OUTGOING
        or move["intent"] != objective(plan)
        or type(move["loop"]) is not int
        or not 0 < move["loop"] <= min(LIMIT, plan["cutoff"] + round(100 * FPS))
        or type(move["group"]) is not int
        or not 0 < move["group"] <= 200
        or move["ability"] not in {"RightClick", "Attack", "Move"}
    ):
        raise ValueError("Invalid opening movement.")
    if move and "payload" in move:
        crew = move["payload"]
        kinds = Counter(g["kind"] for g in plan["goals"])
        if not isinstance(crew, dict) or type(crew.get("count")) is not int:
            raise ValueError("Invalid transport passengers.")
        if move["intent"] == "bio":
            if (
                crew.get("kind") != "MARINE"
                or move["group"] != 2
                or kinds["MEDIVAC"] < 2
                or not 12 <= crew["count"] <= min(kinds["MARINE"], 16)
            ):
                raise ValueError("Invalid Medivac passengers.")
        elif (
            move["intent"] != "immortal"
            or not kinds["WARPPRISM"]
            or crew.get("kind") not in PRISM_CAPACITY
            or not 1 <= crew["count"] <= min(kinds[crew["kind"]], PRISM_CAPACITY[crew["kind"]])
        ):
            raise ValueError("Invalid Warp Prism passengers.")
    name = title(plan)
    if not isinstance(name, str) or not 0 < len(name) <= 160:
        raise ValueError("Invalid opening title.")
    return key


def save(root, plan, map_data, *, evidence=None):
    """Store the exact map once. Evidence is created by the private scorer only."""
    key = validate(plan)
    arena = plan["map_sha256"]
    if not map_data or len(map_data) > MAX_MAP or digest(map_data) != arena:
        raise ValueError("The replay needs its original map edition.")
    record = {"plan": plan, "checksum": digest(encode(plan))}
    if evidence is not None:
        record["evidence"] = evidence
    payload = encode(record)
    if len(payload) > MAX_PLAN:
        raise ValueError("Opening too large.")
    path = root / "maps" / f"{arena}.s2ma"
    if not checked(path, arena, MAX_MAP):
        atomic(path, map_data)
    ticket = root / "tickets" / f"{key}.json"
    if evidence is not None and ticket.is_file():
        # A later retest replaces the card, but the prior proof and plan
        # still need to refer to their original content-addressed recordings.
        earlier = bounded(ticket, MAX_PLAN)
        if earlier != payload:
            atomic(root / "history" / f"{digest(earlier)}.json", earlier)
    atomic(ticket, payload)
    return key


def ordered(tickets):
    return sorted(
        tickets,
        key=lambda t: (t.status != "Verified", TAGS.index(t.style), t.player.casefold()),
    )


class MapUnavailable(ValueError):
    """Preparation can recover if the player supplies the exact original map."""


class Catalog:
    """The local test library is separate from the profile's import cache."""

    def __init__(self, home, library, build):
        self.home = Path(home)
        self.library = Path(library)
        self.cache = self.home / "opponents"
        self.build = build

    def map_data(self, arena):
        if not DIGEST.fullmatch(arena):
            raise ValueError("Invalid map digest.")
        for root in (self.library, self.cache):
            if content := checked(root / "maps" / f"{arena}.s2ma", arena, MAX_MAP):
                return content
        if data := cached_archive(arena):
            return data
        raise MapUnavailable("Exact map unavailable. Select the original .SC2Map or .s2ma file.")

    def proof(self, root, record):
        if root != self.library or record["plan"].get("custom"):
            return ""
        plan = record["plan"]
        proof = record.get("evidence")
        if not isinstance(proof, dict):
            return ""
        # A Queen's rally point is not a construction site. Count exactly
        # the same structures, landing pads and warp-ins as the scorer.
        sites = sum(
            goal.get("op") in ("build", "addon", "land", "warp")
            or (goal.get("op") is None and goal["kind"] in FOUNDATIONS)
            for goal in plan["goals"]
        )
        if (
            proof.get("status") not in ("Passed", "Historical")
            or proof.get("build") != self.build
            or proof.get("plan") != record["checksum"]
            or proof.get("peer") == proof.get("recording")
            or type(proof.get("confirmed")) is not int
            or proof.get("confirmed") != len(plan["goals"])
            or proof.get("placements") != sites
            or bool(plan.get("move")) != (proof.get("launch_delta") is not None)
            or type(proof.get("passive")) is not bool
        ):
            return ""
        for key in ("recording", "peer"):
            recording = proof.get(key)
            if not isinstance(recording, str) or not DIGEST.fullmatch(recording):
                return ""
            path = root / "recordings" / f"{recording}.SC2Replay"
            if not checked(path, recording, MAX_REPLAY):
                return ""
        return "Passive test" if proof.get("passive") else "Paired test"

    def read(self, root, key, *, current=None):
        if root not in (self.library, self.cache) or not DIGEST.fullmatch(key):
            raise ValueError("Unknown opponent ticket.")
        record = json.loads(bounded(root / "tickets" / f"{key}.json", MAX_PLAN))
        plan = record["plan"]
        checksum = digest(encode(plan))
        if record["checksum"] != checksum or validate(plan) != key:
            raise ValueError("Opening data changed. Compile it again.")
        proof = self.proof(root, record)
        trial = Trial.from_proof(record["evidence"]) if proof else None
        # A previous pass remains useful history. Plan compatibility never
        # certifies that the worker in this installation actually passed.
        tested = record["evidence"].get("controller") if proof else None
        verified = (
            trial is not None
            and trial.within_30s is not None
            and record["evidence"]["status"] == "Passed"
            and isinstance(tested, str)
            and DIGEST.fullmatch(tested)
            and tested == (current or controller.current)()
        )
        status = "Custom" if plan.get("custom") else "Verified" if verified else "Experimental"
        if trial:
            trial = trial.with_timings(root, record["evidence"], plan)
        result = Ticket(
            key,
            plan["race"],
            plan["player"],
            title(plan),
            plan["style"],
            plan["map_name"],
            plan["map_sha256"],
            plan["against"],
            plan["opponent"],
            round(plan["cutoff"] / FPS),
            units(plan),
            status,
            proof if trial else "",
            root,
            checksum,
            checkpoint(plan),
            legacy_cyclones(plan),
            trial,
            trial is not None and not verified,
            prerequisite(plan),
        )
        return result, plan

    def list(self):
        tickets = {}
        errors = []
        # Check the full worker once per refresh, and again on resolve.
        current = cache(controller.current)
        for root in (self.library, self.cache):
            for path in sorted((root / "tickets").glob("*.json")):
                if path.stem in tickets:
                    continue
                try:
                    ticket, _ = self.read(root, path.stem, current=current)
                    tickets[ticket.key] = ticket
                except (
                    OSError,
                    ValueError,
                    TypeError,
                    AttributeError,
                    KeyError,
                    IndexError,
                ) as exc:
                    errors.append(f"{path.stem[:8]} · {exc}")
        return ordered(tickets.values()), errors

    def resolve(self, ticket):
        fresh, plan = self.read(ticket.root, ticket.key)
        if fresh != ticket:
            raise ValueError("This ticket changed. Select the opponent again.")
        return plan, self.map_data(ticket.map_id)
