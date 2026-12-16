"""Turn a verified tracker into two opening records. No client, commands or map files."""

from bisect import bisect_left
from collections import Counter, defaultdict
from copy import copy
from dataclasses import dataclass, field

from ..discovery import EVENTS
from ..imports import decode_replay
from ..opponents.compiler import classify
from ..opponents.rules import ADDONS, BUILDINGS, FLYERS
from ..opponents.tracker import BASES, FPS, LIMIT, participants, products, structure_kind
from ..opponents.zerg import FOUNDATIONS
from .openings import (
    EVENT_BY_ORIGIN,
    FOCUS,
    LOCAL,
    REVIEW,
    Card,
    Recording,
    Step,
    label_for,
    production,
    title,
)

STRUCTURES = (
    set.union(*BUILDINGS.values())
    | FOUNDATIONS
    | {
        "LURKERDENMP",
        "ULTRALISKCAVERN",
        "NYDUSCANAL",
    }
)
MORPH_FROM = {
    "ORBITALCOMMAND": "COMMANDCENTER",
    "PLANETARYFORTRESS": "COMMANDCENTER",
    "LAIR": "HATCHERY",
    "HIVE": "LAIR",
    "GREATERSPIRE": "SPIRE",
    "WARPGATE": "GATEWAY",
}
TERRAN_AIR = {"MEDIVAC", "VIKINGFIGHTER", "RAVEN", "LIBERATOR", "BANSHEE", "BATTLECRUISER"}


class Ineligible(ValueError):
    """A stable reason for omitting both participants from the index."""


def verified_players(game):
    # sc2reader recognizes the singular Russian label but can leave the plural
    # untranslated. Never infer the race from a lobby choice or an account.
    if any(p.play_race == "Зерги" for p in game.players):
        game = copy(game)
        game.players = [copy(p) for p in game.players]
        for player in game.players:
            if player.play_race == "Зерги":
                player.play_race = "Zerg"
    if any(type(p.pid) is not int or not 1 <= p.pid <= 16 for p in game.players):
        raise Ineligible("Invalid participant")
    try:
        return participants(game)
    except ValueError as exc:
        if len(game.players) != 2 or "1v1" in str(exc):
            raise Ineligible("Not a Faster 1v1") from exc
        workers = defaultdict(set)
        for e in game.tracker_events:
            if e.frame:
                break
            if e.name == "UnitBornEvent" and e.unit_type_name.upper() in {"DRONE", "PROBE", "SCV"}:
                workers[e.control_pid].add(getattr(e, "unit_id", None))
        if any(len(workers[p.pid]) == 8 for p in game.players):
            raise Ineligible("Eight-worker start") from exc
        raise Ineligible("Other or unverified start") from exc


def player_name(player, event, origin):
    if event and getattr(player, "region", None) == event.region:
        alias = event.roster.get(getattr(player, "toon_id", None))
        if alias:
            return alias
    # An account is only meaningful in its own region. Prefer the event's
    # roster, and accept other rosters only if all known names agree.
    region, toon = getattr(player, "region", None), getattr(player, "toon_id", None)
    aliases = {e.roster[toon] for e in EVENTS.values() if e.region == region and toon in e.roster}
    if len(aliases) == 1:
        return aliases.pop()
    reviewed = REVIEW.get((origin, player.pid))
    if reviewed and player.name == "GABE" and reviewed[0].startswith("HeroMarine "):
        return "HeroMarine"
    return " ".join(player.name.split())[:100] or f"Player {player.pid}"


@dataclass
class Perspective:
    player: object
    base: tuple | None = None
    samples: list = field(default_factory=list)
    goals: list = field(default_factory=list)
    actions: Counter = field(default_factory=Counter)

    def add(self, frame, raw, action, ready=None, site=None):
        kind = structure_kind(raw.upper())
        name = label_for(raw.removesuffix("Rich"))
        self.actions[frame, name, action, ready] += 1
        # A late group of routine defenders shouldn't label the whole opening
        # as pressure. Give the first Mutalisk group time to actually finish.
        if frame <= (390 * FPS if kind == "MUTALISK" else FOCUS) and action not in {
            "Relocate",
            "Attach",
        }:
            self.goals.append(
                {
                    "kind": kind,
                    "op": "build" if action == "Build" else action,
                    "start": frame,
                    "site": site,
                }
            )

    def supply(self, frame):
        """Show only recorded samples. Mark nearby values as approximate in the UI."""
        i = bisect_left(self.samples, (frame,))
        nearby = self.samples[max(0, i - 1) : i + 1]
        if nearby:
            at, food = min(nearby, key=lambda pair: abs(frame - pair[0]))
            # Samples normally arrive 160 loops apart. Never carry a stale value forward.
            if (
                abs(frame - at) <= FPS
                or len(nearby) == 2
                and nearby[0][1] == nearby[1][1]
                and nearby[1][0] - nearby[0][0] <= 160
            ):
                return food, at
        return None, None

    def steps(self):
        for (frame, name, action, ready), count in sorted(
            self.actions.items(), key=lambda item: item[0][0]
        ):
            food, at = self.supply(frame)
            yield Step(
                frame=frame,
                name=name,
                action=action,
                ready=ready,
                count=count,
                supply=food,
                sample=at,
            )

    def strategy(self, other, frames):
        if not self.goals or frames < 90 * FPS:
            return ""
        pressure = {"ZERGLING": 210, "ADEPT": 240, "STALKER": 240}
        evidence = [
            g
            for g in self.goals
            if g["kind"] not in pressure or g["start"] <= pressure[g["kind"]] * FPS
        ]
        if self.base is None or other.base is None:
            evidence = [dict(g, site=None) for g in evidence]
        plan = {"goals": evidence, "origin": self.base, "other": other.base}
        race = self.player.play_race
        tag = classify(plan, race)
        if tag != "Standard":
            return tag
        if race == "Terran":
            # Match the practice catalog's three-Rax and first-air rules
            # without requiring a practice benchmark or a complete build.
            early = round(180 * FPS)
            if sum(g["kind"] == "BARRACKS" and g["start"] <= early for g in evidence) >= 3:
                return "Timing"
            first = next((g["kind"] for g in evidence if g["kind"] in TERRAN_AIR), None)
            if first == "LIBERATOR":
                return "Harass"
        elif race == "Protoss" and sum(g["kind"] == "DARKTEMPLAR" for g in evidence) >= 2:
            # Require the early units themselves. A Dark Shrine alone is ambiguous.
            return "Harass"
        return tag

    def recording(self, other, game, origin, event):
        p = self.player
        race = p.play_race
        foe = other.player
        steps = tuple(self.steps())
        reviewed = REVIEW.get((origin, p.pid))
        tournament = EVENTS.get(event)
        player = player_name(p, tournament, origin)
        opponent = player_name(foe, tournament, origin)
        if reviewed:
            name, _, tag = reviewed
        else:
            tag = self.strategy(other, game.frames)
            name = f"{title(race, tag, self.goals)} · {player}"[:140]
        end = min(game.frames, LIMIT)
        army = production(steps, min(FOCUS, end))
        card = Card(
            origin=origin,
            pid=p.pid,
            team=p.team_id,
            player=player,
            opponent=opponent,
            aliases=tuple(raw[:100] for raw in (p.name, foe.name) if raw not in (player, opponent)),
            matchup=f"{race[0]}v{foe.play_race[0]}",
            event=event,
            map_name=game.map_name,
            version=game.release_string,
            played=game.date.date().isoformat() if game.date else "",
            name=name,
            tag=tag,
            reviewed=bool(reviewed),
            end=end,
            frames=game.frames,
            army=tuple(army.most_common(4)),
        )
        return Recording(card=card, steps=steps)


def extract(game, origin, event=LOCAL):
    """Keep simultaneous physical products distinct, ignoring repeated protocol events."""
    if event == LOCAL:
        event = EVENT_BY_ORIGIN.get(origin, LOCAL)
    sides = {pid: Perspective(p) for pid, p in verified_players(game).items()}
    limit = min(game.frames, LIMIT)
    # A building started during the opening can complete after the display cutoff.
    done = {e.unit_id: e.frame for e in game.tracker_events if e.name == "UnitDoneEvent"}
    army = {(frame, tag): pid for frame, pid, _, tag in products(game, limit) if pid in sides}
    owners = {}
    kinds = {}
    flights = {}
    eggs = {}
    upgrades = set()
    for e in game.tracker_events:
        at = e.frame
        if at > limit:
            break
        if e.name == "PlayerStatsEvent" and e.pid in sides:
            food = getattr(e, "food_used", None)
            if isinstance(food, (int, float)) and 0 < food <= 200:
                sides[e.pid].samples.append((at, food))
            continue
        if e.name == "UpgradeCompleteEvent":
            raw = e.upgrade_type_name
            if (
                at
                and e.pid in sides
                and not raw.lower().startswith("spray")
                and (e.pid, raw) not in upgrades
            ):
                sides[e.pid].add(at, raw, "Upgrade")
                upgrades.add((e.pid, raw))
            continue

        tag = getattr(e, "unit_id", None)
        if not tag:
            continue
        if e.name in ("UnitBornEvent", "UnitInitEvent"):
            if e.control_pid not in sides or tag in owners:
                continue
            pid = e.control_pid
            owners[tag] = pid
            side = sides[pid]
            raw = e.unit_type_name
            kinds[tag] = raw
            kind = structure_kind(raw.upper())
            if not at:
                if kind in BASES and getattr(e, "location", None):
                    side.base = tuple(e.location[:2])
                continue
            if e.name == "UnitInitEvent" and kind in STRUCTURES | ADDONS:
                end = done.get(tag)
                if end and end >= at:
                    site = tuple(e.location[:2]) if getattr(e, "location", None) else None
                    side.add(at, raw, "Build", end, site)
            elif e.name == "UnitBornEvent" and kind == "OVERLORD":
                start = eggs.pop((pid, getattr(e, "producer_id", None)), None)
                if start and start < at:
                    side.add(start, raw, "Overlord", at)
                else:
                    side.add(at, raw, "Overlord")
            elif e.name == "UnitBornEvent" and kind in {"HELLIONTANK", "MOTHERSHIPCORE"}:
                side.add(at, raw, "Unit")
        elif tag not in owners:
            continue
        elif e.name == "UnitTypeChangeEvent":
            pid = owners[tag]
            side = sides[pid]
            previous = kinds[tag].upper()
            raw = e.unit_type_name
            kind = raw.upper()
            kinds[tag] = raw
            if previous == kind or not at:
                continue
            if kind == "EGG":
                eggs[pid, tag] = at
            elif kind.endswith("FLYING") and previous in FLYERS:
                flights[tag] = at
            elif tag in flights and kind in FLYERS:
                side.add(flights.pop(tag), raw, "Relocate", at)
            elif MORPH_FROM.get(kind) == previous:
                side.add(at, raw, "Morph")
            elif kind in ADDONS and previous in {"TECHLAB", "REACTOR"}:
                side.add(at, raw, "Attach")
        # Warp-ins, Archon merges and Zerg cocoons are products only once
        # complete. Mode toggles and cancelled morphs are filtered by products().
        pid = army.pop((at, tag), None)
        if pid is not None:
            sides[pid].add(at, kinds[tag], "Unit")

    first, second = sides.values()
    return first.recording(second, game, origin, event), second.recording(
        first, game, origin, event
    )


def tracker_reader(checkpoint):
    """Give the UI a chance to pause even in the middle of a long replay."""
    from sc2reader.events.tracker import PlayerStatsEvent
    from sc2reader.readers import TrackerEventsReader
    from sc2reader.resources import Replay

    from ..producer_replay import birth

    def stats(frame, data, build):
        # A stop still lets this replay finish. Aborting its decoder would
        # incorrectly mark a valid game as unreadable on subsequent scans.
        checkpoint()
        return PlayerStatsEvent(frame, data, build)

    class LocalReplay(Replay):
        def register_default_readers(self):
            super().register_default_readers()
            reader = TrackerEventsReader()
            reader.EVENT_DISPATCH[0] = stats
            reader.EVENT_DISPATCH[1] = birth
            self.register_reader("replay.tracker.events", reader)

    return LocalReplay


def read_openings(data, origin, event=LOCAL, *, reader=None):
    from ..producer_replay import ProducerReplay

    game = decode_replay(data, tracker=reader or ProducerReplay)
    return extract(game, origin, event)
