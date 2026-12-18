"""Turn a verified tracker and both players' orders into two opening records."""

from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import partial

from ..discovery import EVENTS
from ..imports import decode_replay, is_practice_match
from ..opponents.compiler import classify
from ..opponents.rules import ADDONS, BUILDINGS, FLYERS
from ..opponents.tracker import BASES, FPS, LIMIT, MORPHS, participants, products, structure_kind
from ..opponents.zerg import FOUNDATIONS
from ..planning.readiness import REVIEWED
from ..research import completion_name, completions
from .attack_orders import ORDER_LIMIT, AttackOrders
from .engagements.detect import detect
from .estimates import estimate
from .openings import (
    EVENT_BY_ORIGIN,
    FOCUS,
    LOCAL,
    REVIEW,
    Card,
    Recording,
    ResearchOrder,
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


def research_orders(game, orders):
    """Require one unqueued command before the first matching completion.

    Check retries beyond the opening cutoff too. A cancelled order during the
    opening cannot claim a later successful attempt outside it.
    """
    results = defaultdict(list)
    if not orders.research:
        return results
    ready = {
        (pid, name): frame
        for pid, name, frame in completions(
            game.tracker_events, orders.pids, min(game.frames, ORDER_LIMIT)
        )
    }
    attempts = defaultdict(list)
    for pid, name, frame, queued in orders.research:
        key = pid, name
        if 0 < frame < ready.get(key, 0):
            attempts[key].append((frame, queued))
    for (pid, name), clicks in attempts.items():
        frame, queued = clicks[0]
        if len(clicks) == 1 and not queued and frame <= LIMIT:
            results[pid].append(ResearchOrder(name=name, frame=frame, ready=ready[pid, name]))
    return results


@dataclass
class Perspective:
    player: object
    base: tuple | None = None
    samples: list = field(default_factory=list)
    goals: list = field(default_factory=list)
    actions: Counter = field(default_factory=Counter)
    units: dict = field(default_factory=lambda: defaultdict(lambda: ([], [])))
    live: dict = field(default_factory=dict)
    losses: dict = field(default_factory=lambda: defaultdict(list))
    changes: list = field(default_factory=list)

    def change_unit(self, tag, frame, raw=None, *, died=False):
        """Track a physical unit separately from the cumulative production count."""
        if old := self.live.pop(tag, None):
            self.units[old][1].append(frame)
            if died:
                self.losses[old].append(frame)
        if raw:
            name = self.live[tag] = label_for(raw)
            self.units[name][0].append(frame)
        if self.player.play_race == "Zerg" and (old or raw):
            self.changes.append((frame, tag, self.live.get(tag)))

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

    def recording(self, other, game, origin, event, orders, engagements, research):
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
        practice = is_practice_match(game)
        point = None
        if not practice and (origin, p.pid) not in REVIEWED:
            upgrades = {s.name: s.frame for s in steps if s.action == "Upgrade"}
            point = estimate(
                race,
                tag,
                self.units,
                upgrades,
                losses=self.losses,
                attacks=partial(orders.together, p.pid, self.changes),
            )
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
            estimate=point,
            engagement=engagements.get(p.pid),
            research=research[p.pid],
            practice_match=practice,
        )
        return Recording(card=card.with_terran_production(steps), steps=steps)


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
            if completion_name(e, sides, upgrades):
                sides[e.pid].add(at, e.upgrade_type_name, "Upgrade")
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
                side.change_unit(tag, at, raw)
        elif tag not in owners:
            continue
        elif e.name == "UnitDiedEvent":
            sides[owners[tag]].change_unit(tag, at, died=True)
        elif e.name == "UnitTypeChangeEvent":
            pid = owners[tag]
            side = sides[pid]
            previous = kinds[tag].upper()
            raw = e.unit_type_name
            kind = raw.upper()
            kinds[tag] = raw
            if previous == kind or not at:
                continue
            if kind in MORPHS:
                # The source stops being available as soon as the cocoon starts.
                side.change_unit(tag, at)
            elif (at, tag) not in army and (
                previous in MORPHS or kind in {"HELLION", "HELLIONTANK"} and tag in side.live
            ):
                # A cancelled morph or mode change restores the same unit.
                side.change_unit(tag, at, raw)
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
            sides[pid].change_unit(tag, at, kinds[tag])

    first, second = sides.values()
    orders = AttackOrders(game, sides, origin=origin)
    evidence = detect(game, origin, sides, orders)
    research = research_orders(game, orders)
    return (
        first.recording(second, game, origin, event, orders, evidence, research),
        second.recording(first, game, origin, event, orders, evidence, research),
    )


def tracker_reader(checkpoint):
    """Give the UI a chance to pause even in the middle of a long replay."""
    from sc2reader.events.tracker import PlayerStatsEvent

    from ..producer_replay import ProducerReplay

    def stats(frame, data, build):
        # A stop still lets this replay finish. Aborting its decoder would
        # incorrectly mark a valid game as unreadable on subsequent scans.
        checkpoint()
        return PlayerStatsEvent(frame, data, build)

    class LocalReplay(ProducerReplay):
        def tracker_reader(self):
            reader = super().tracker_reader()
            reader.EVENT_DISPATCH[0] = stats
            return reader

    return LocalReplay


def decode_openings(data, origin, event=LOCAL, *, reader=None):
    from ..producer_replay import ProducerReplay

    game = decode_replay(data, tracker=reader or ProducerReplay)
    return game, extract(game, origin, event)


def read_openings(data, origin, event=LOCAL, *, reader=None):
    return decode_openings(data, origin, event, reader=reader)[1]
