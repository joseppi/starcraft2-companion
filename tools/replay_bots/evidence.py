"""Evidence from the player's own observations, independent of production proposals."""

import json
from collections import Counter, defaultdict
from math import dist
from pathlib import Path

from sc2.ids.buff_id import BuffId
from sc2.ids.effect_id import EffectId
from sc2.ids.unit_typeid import UnitTypeId as U
from sc2.ids.upgrade_id import UpgradeId

from companion.opponents.rules import TRAIN
from companion.opponents.tracker import ARMY, standard_economy
from tools.replay_bots.field_economy import capacity_sample

KINDS = {u.value: u.name for u in U}
UPGRADES = {u.value: u.name for u in UpgradeId}
BASIC = {"SCV", "DRONE", "PROBE", "OVERLORD", "MULE", "LARVA", "EGG"}
TRACK = ARMY | {
    "SIEGETANKSIEGED",
    "WIDOWMINEBURROWED",
    "VIKINGASSAULT",
    "WARPPRISMPHASING",
    "HELLIONTANK",
    "THORAP",
    "LURKERMPBURROWED",
    "LIBERATORAG",
}
PRODUCERS = TRAIN.keys() | {"ORBITALCOMMAND", "WARPGATE"}
BUFFS = {
    BuffId.STIMPACK.value: "stim",
    BuffId.STIMPACKMARAUDER.value: "stim",
    BuffId.ORACLEWEAPON.value: "beam",
    BuffId.BANSHEECLOAK.value: "cloak",
    BuffId.QUEENSPAWNLARVATIMER.value: "inject",
    BuffId.CHRONOBOOSTENERGYCOST.value: "boost",
}


class Evidence:
    def __init__(self, folder: Path, plan, stepped):
        self.folder = folder
        self.plan = plan
        self.stepped = stepped
        self.log = (folder / "events.jsonl").open("x", encoding="utf-8", buffering=1)
        self.seen = set()
        self.upgrades = set()
        self.queues = {}
        self.buffs = set()
        self.stalkers = {}
        self.impacts = set()
        self.next = 0
        self.last_reason = None
        self.selection = None
        self.next_sample = 0
        self.counts = Counter()

    def emit(self, loop, event, **data):
        if not self.stepped and event not in {
            "adaptive",
            "adaptive_fallback",
            "initial",
            "handoff",
            "continuation",
            "continuation_unsupported",
            "push",
            "squad",
            "wave",
            "ended",
            "unsupported_panel",
            "stall",
        }:
            return
        self.log.write(
            json.dumps(dict(loop=loop, event=event, **data), separators=(",", ":")) + "\n"
        )

    def begin(self, ai, *, selection=None):
        self.spawn = tuple(ai.start_location)
        raw = ai.state.observation.raw_data
        initial = defaultdict(set)
        for unit in raw.units:
            if unit.owner == ai.player_id:
                initial[KINDS.get(unit.unit_type)].add(unit.tag)
        if not standard_economy(self.plan["race"], initial):
            raise ValueError("Nonstandard live starting economy.")
        ai.event(
            "initial",
            player=ai.player_id,
            spawn=self.spawn,
            race=ai.race.name,
            against=ai.enemy_race.name,
            map=ai.game_info.map_name,
            initial={k: len(v) for k, v in initial.items()},
        )
        # Reaching this point requires both Movement and the opening economy.
        self.selection = selection
        self.observe(ai)

    def observe(self, ai):
        loop = ai.state.game_loop
        ctl = ai.opening
        change = self.last_reason != ctl.end_reason
        if not self.stepped and loop < self.next and not change:
            return
        self.last_reason = ctl.end_reason
        raw = ai.state.observation.raw_data
        sample = loop >= self.next_sample or change
        positions = []
        if self.stepped:
            capacity = [] if ctl.end_reason and (loop >= self.next or change) else None
            buffs = set()
            stalkers = {}
            for u in raw.units:
                kind = KINDS.get(u.unit_type)
                if u.owner != ai.player_id or u.is_hallucination or not kind:
                    continue
                if capacity is not None:
                    site = capacity_sample(u, kind)
                    if site is not None:
                        capacity.append(site)
                tag = u.tag
                ready = u.build_progress >= 1
                # Two producers can release the same unit together. Log only
                # changes in our own queues, including relocations after a lift.
                if ready and kind in PRODUCERS and (not self.last_reason or change):
                    state = (len(u.orders), u.pos.x, u.pos.y, kind)
                    if self.queues.get(tag) != state:
                        self.queues[tag] = state
                        ai.event("producer", tag=tag, kind=kind, queued=state[0], xy=state[1:3])
                if ready and u.buff_ids:
                    buffs.update((tag, BUFFS[b]) for b in u.buff_ids if b in BUFFS)
                if ready and kind == "STALKER":
                    xy = u.pos.x, u.pos.y
                    stalkers[tag] = (loop, xy)
                    prev, start = self.stalkers.get(tag, (loop, xy))
                    # The same unit must be continuously visible. Ordinary
                    # movement cannot travel four tiles in eight game loops.
                    if 0 < loop - prev <= 8 and 4 <= dist(start, xy) <= 8.5:
                        ai.event("effect", kind="blink", tag=tag, start=start, xy=xy)
                key = (tag, kind, ready)
                if key not in self.seen:
                    self.seen.add(key)
                    if ready:
                        self.counts[kind] += 1
                    ai.event("raw", kind=kind, tag=tag, ready=ready, xy=(u.pos.x, u.pos.y))
                if sample and kind in TRACK:
                    positions.append(
                        [
                            tag,
                            kind,
                            round(u.pos.x, 1),
                            round(u.pos.y, 1),
                            round(u.health),
                            round(u.weapon_cooldown),
                            [p.tag for p in u.passengers],
                        ]
                    )
            if capacity is not None:
                ai.event("field_capacity", sites=capacity)
            self.stalkers = stalkers
            for tag, kind in sorted(buffs - self.buffs):
                ai.event("effect", kind=kind, tag=tag)
            self.buffs = buffs
            impacts = {
                (pos.x, pos.y)
                for effect in raw.effects
                if effect.owner == ai.player_id
                and effect.effect_id == EffectId.RAVAGERCORROSIVEBILECP.value
                for pos in effect.pos
            }
            for point in sorted(impacts - self.impacts):
                ai.event("effect", kind="bile", xy=point)
            self.impacts = impacts
            for upgrade in raw.player.upgrade_ids:
                if upgrade not in self.upgrades:
                    self.upgrades.add(upgrade)
                    ai.event("upgrade", kind=UPGRADES.get(upgrade, str(upgrade)))
            if sample:
                self.next_sample = loop + 24
                ai.event("positions", units=positions)
                if getattr(ai, "director", None) and ai.director.goal:
                    goal = ai.director.goal
                    ai.event(
                        "targets",
                        source_loop=ai.director.clock,
                        army=goal.army,
                        tech=goal.tech,
                        workers=goal.workers,
                        queens=goal.queens,
                        gas=goal.gas,
                        bases=goal.bases,
                        recovering=goal.recovering,
                        expired=goal.expired,
                        upgrades=goal.upgrades,
                    )
            if raw.event.dead_units:
                ai.event("deaths", tags=list(raw.event.dead_units))
            for e in ai.state.action_errors:
                ai.event("rejection", code=e.result, actor=e.unit_tag, ability=e.ability_id)
        if loop >= self.next or change:
            self.next = loop + (55 if self.stepped else 224)
            if self.plan["race"] == "Zerg":
                completed = ctl.book.completed
                remaining = [j.kind for j in ctl.book.jobs if j.done is None]
            else:
                completed = sum(j.done is not None for j in ctl.jobs)
                remaining = [j.kind for j in ctl.jobs if j.done is None]
            # Burny adjusts Zerg supply and can subtract costs immediately
            # when submitting commands. Keep the actual game counters so an
            # independent replay viewer can compare the same frame directly.
            common = ai.state.observation.player_common
            info = {
                "loop": loop,
                "player": ai.player_id,
                "spawn": self.spawn,
                "workers": common.food_workers,
                "larvae": len(ai.larva),
                "minerals": common.minerals,
                "gas": common.vespene,
                "cap": common.food_cap,
                "supply": common.food_used,
                "steps": len(self.plan["goals"]),
                "completed": completed,
                "reason": ctl.end_reason,
                "handoff": ctl.end_loop,
                "remaining": remaining[:8],
            }
            ai.event("economy", **{k: v for k, v in info.items() if k != "loop"})
            if self.selection is not None:
                info["field_practice"] = self.selection
            path = self.folder / "status.json"
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(info), encoding="utf-8")
            try:
                temp.replace(path)
            except PermissionError:
                pass  # A reader may briefly hold the prior Windows snapshot.
