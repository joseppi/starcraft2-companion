"""Trial evidence from Zerg's own unmodified participant observations."""

import json
from pathlib import Path

from s2clientprotocol import raw_pb2 as raw
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId as Unit

TARGET_LOOP = 6720
ACTIONS = 78
WARN_WAIT = 896  # 40 game seconds on Faster
MAX_WAIT = 1680  # 75 game seconds
SAMPLE_INTERVAL = 224
INJECT = BuffId.QUEENSPAWNLARVATIMER.value
BASES = {Unit.HATCHERY.value, Unit.LAIR.value, Unit.HIVE.value}
UNIT_COUNTER = {
    Unit.DRONE.value: "drones",
    Unit.DRONEBURROWED.value: "drones",
    Unit.QUEEN.value: "queens",
    Unit.QUEENBURROWED.value: "queens",
    Unit.ZERGLING.value: "zerglings",
    Unit.ZERGLINGBURROWED.value: "zerglings",
    Unit.LARVA.value: "larvae",
}


class TrialLog:
    """One match per folder. The JSON snapshot is safe to poll between events."""

    def __init__(self, directory: Path):
        self.directory = directory
        self.snapshot = directory / "diagnostics.json"
        self.events = directory / "events.jsonl"
        self.events.touch(exist_ok=False)
        self.snapshot.touch(exist_ok=False)
        self._bases = set()
        self._injected = set()
        self._at_cap = False
        self._held_since = None
        self._stalled = None
        self._handoff_spending = None
        self._next_sample = 0
        self._dirty = True
        self.data = {
            "schema_version": 1,
            "started": False,
            "first_loop": None,
            "last_loop": None,
            "second_hatch_loop": None,
            "third_hatch_loop": None,
            "snapshot_6720": None,
            "latest": None,
            "injects": 0,
            "supply_blocks": [],
            "supply_block_loops": 0,
            "progress": 0,
            "build_end_loop": None,
            "build_end_reason": None,
            "stalls": [],
            "end_loop": None,
            "end_reason": None,
            "action_errors": {},
            "warnings": [],
            "errors": [],
        }
        self.save()

    def save(self):
        if self._dirty:
            pending = self.directory / ".diagnostics.tmp"
            with pending.open("x", encoding="utf-8") as file:
                json.dump(self.data, file, allow_nan=False, sort_keys=True, indent=2)
                file.write("\n")
            pending.replace(self.snapshot)
            self._dirty = False

    def event(self, loop, event, **fields):
        with self.events.open("a", encoding="utf-8") as file:
            entry = {"loop": loop, "event": event, **fields}
            file.write(json.dumps(entry, allow_nan=False, separators=(",", ":")) + "\n")
        self._dirty = True

    def warn(self, loop, message):
        if message not in self.data["warnings"]:
            self.data["warnings"].append(message)
            self.event(loop, "warning", message=message)

    def fail(self, loop, exc):
        detail = f"{type(exc).__name__}: {exc}"
        if detail not in self.data["errors"]:
            self.data["errors"].append(detail)
            self.event(loop, "error", message=detail)
        self.end(loop, "error")

    def end(self, loop, reason):
        if self.data["end_reason"] == "error":
            reason = "error"
        self.data.update(end_loop=loop, end_reason=reason)
        self.event(loop, "match_end", reason=reason)
        self.save()

    def action_error(self, loop, ability, result):
        key = f"{ability}/{result}"
        errors = self.data["action_errors"]
        errors[key] = errors.get(key, 0) + 1
        if errors[key] == 1:
            self.event(loop, "action_error", ability=ability, result=result)

    def build_end(self, loop, reason):
        if self.data["build_end_reason"] is not None:
            return
        if reason == "completed" and self.data["progress"] != ACTIONS:
            raise ValueError("Cannot complete an interrupted opening")
        self.data.update(build_end_loop=loop, build_end_reason=reason)
        if self._stalled and self.data["latest"]:
            self._handoff_spending = self._spent(self.data["latest"])
        self.event(loop, "build_end", reason=reason, progress=self.data["progress"])
        self.save()

    def _base(self, loop, unit):
        if unit.tag in self._bases or unit.build_progress <= 0:
            return
        self._bases.add(unit.tag)
        number = len(self._bases)
        if number == 1:
            if unit.build_progress < 1:
                raise ValueError("No complete initial Hatchery")
            return
        if unit.unit_type == Unit.HATCHERY.value and unit.build_progress < 1:
            if number <= 3:
                self.data[("second_hatch_loop" if number == 2 else "third_hatch_loop")] = loop
            self.event(loop, "hatch_start", number=number, tag=unit.tag)
        elif number <= 3:
            self.warn(loop, f"Hatchery {number} was already complete at first sight")

    def _units(self, obs, player_id):
        loop = obs.game_loop
        counts = dict.fromkeys(("drones", "queens", "zerglings", "hatcheries", "larvae"), 0)
        injected = set()
        for u in obs.raw_data.units:
            if (
                u.owner != player_id
                or u.alliance != raw.Self
                or u.display_type != raw.Visible
                or (u.HasField("health") and u.health <= 0)
            ):
                continue
            if u.unit_type in BASES:
                self._base(loop, u)
                if u.build_progress >= 1:
                    counts["hatcheries"] += 1
                if INJECT in u.buff_ids:
                    injected.add(u.tag)
            elif u.build_progress >= 1 and (name := UNIT_COUNTER.get(u.unit_type)):
                counts[name] += 1
        if not self._bases:
            raise ValueError("Expected the initial own town hall")
        for tag in sorted(injected - self._injected):
            self.data["injects"] += 1
            self.event(loop, "inject", base=tag)
        self._injected = injected
        return counts

    def _supply(self, loop, common):
        previous = self.data["last_loop"]
        intervals = self.data["supply_blocks"]
        if self._at_cap and previous is not None and loop > previous:
            if not intervals or intervals[-1]["end_loop"] != previous:
                intervals.append({"start_loop": previous, "end_loop": loop})
                self.event(previous, "supply_block")
            else:
                intervals[-1]["end_loop"] = loop
            self.data["supply_block_loops"] += loop - previous
        capped = 0 < common.food_cap < 200 and common.food_used >= common.food_cap
        if self._at_cap and not capped:
            self.event(loop, "supply_clear")
        self._at_cap = capped

    @staticmethod
    def _spent(metrics):
        if metrics["spent_minerals"] is None or metrics["spent_vespene"] is None:
            return None
        return metrics["spent_minerals"] + metrics["spent_vespene"]

    def _track_step(self, loop, metrics, command):
        data = self.data
        step = metrics["progress"]
        if not data["progress"] <= step <= ACTIONS:
            raise ValueError("Invalid or regressing opening progress")
        if step != data["progress"]:
            data["progress"] = step
            self._held_since = loop
            self.event(loop, "progress", completed=step, next_command=command)
            if self._stalled:
                self._recover(loop, "progress")
        if data["build_end_reason"] is not None:
            if self._stalled and self._handoff_spending is not None:
                spending = self._spent(metrics)
                if spending is not None and spending > self._handoff_spending:
                    self._recover(loop, "post_handoff_spending")
            return False
        if step == ACTIONS:
            return False
        wait = loop - self._held_since
        if wait >= WARN_WAIT and self._stalled is None:
            self._stalled = {
                "step": step + 1,
                "start_loop": self._held_since,
                "detected_loop": loop,
                "recovered_loop": None,
                "recovery_kind": None,
            }
            data["stalls"].append(self._stalled)
            self.event(loop, "stall", command=command, metrics=metrics)
            self.warn(loop, f"No opening progress for 40 game seconds at step {step + 1}")
        return wait >= MAX_WAIT

    def _recover(self, loop, kind):
        self._stalled.update(recovered_loop=loop, recovery_kind=kind)
        self.event(loop, "recovery", step=self._stalled["step"], kind=kind)
        self._stalled = None

    def observe(self, obs, player_id, progress, command):
        """Return True only for a sustained opening stall requiring a handoff."""
        loop = obs.game_loop
        data = self.data
        c = obs.player_common
        if c.player_id != player_id:
            raise ValueError("Participant ID does not match the worker")
        if data["last_loop"] is not None and loop < data["last_loop"]:
            raise ValueError("Use a fresh worker and trial directory on rematch")
        first = data["first_loop"] is None
        if first:
            self._held_since = loop
            data["first_loop"] = loop
        counts = self._units(obs, player_id)
        self._supply(loop, c)
        score = obs.score.score_details
        metrics = {
            "loop": loop,
            **counts,
            "minerals": c.minerals,
            "vespene": c.vespene,
            "supply_used": c.food_used,
            "supply_cap": c.food_cap,
            "food_workers": c.food_workers if c.HasField("food_workers") else None,
            "spent_minerals": score.spent_minerals if score.HasField("spent_minerals") else None,
            "spent_vespene": score.spent_vespene if score.HasField("spent_vespene") else None,
            "injects": data["injects"],
            "supply_block_loops": data["supply_block_loops"],
            "progress": progress,
        }
        data.update(last_loop=loop, latest=metrics)
        handoff = self._track_step(loop, metrics, command)
        if first:
            data["started"] = True
            self.event(loop, "start", metrics=metrics)
        if loop == TARGET_LOOP and data["snapshot_6720"] is None:
            data["snapshot_6720"] = metrics
            self.event(loop, "five_minutes", metrics=metrics)
        elif loop > TARGET_LOOP and data["snapshot_6720"] is None:
            self.warn(loop, "No observation exactly at loop 6720")
        if loop >= self._next_sample:
            self.event(loop, "sample", metrics=metrics, next_command=command)
            self._next_sample = loop + SAMPLE_INTERVAL
        self.save()
        return handoff
