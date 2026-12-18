"""Local QueenBot opponent for the private Game 5 trial harness.

Use one make_bot() per trial. The caller owns both SC2 clients and validates
the archive digest before startup. This module never starts or attaches to SC2.
"""

import hashlib
import json
import os
import sys
from pathlib import Path

import yaml
from ares import AresBot
from ares.config_parser import ConfigParser
from bot.main import MyBot
from sc2.data import Race
from sc2.ids.unit_typeid import UnitTypeId as Unit
from sc2.player import Bot

from dark_telemetry import ACTIONS, TrialLog

ROOT = Path(__file__).resolve().parent
VENDOR = ROOT / "vendor"
ORDERS = ROOT.parent / "recovered-dark-orders.json"
ORDERS_SHA256 = "adeb0056412bfcb2f9926d8c3aa7d88d42ef0f271e92ee2a4cc45e12da04deea"
MAP_SHA256 = "f3614abb9f664e3a1840065e8fde7f94e170bc75a2bd1630e12e3b60085146a7"
BUILD = 98745
OPENING = "DarkGame5"
CRITICAL_OVERLORD_HEALTH = 0.35


def _orders():
    data = ORDERS.read_bytes()
    if hashlib.sha256(data).hexdigest() != ORDERS_SHA256:
        raise ValueError("The recovered Game 5 opening changed")
    decoded = json.loads(data)
    if decoded["name"] != OPENING or decoded["mapSHA256"] != MAP_SHA256:
        raise ValueError("Wrong opening or map edition")
    return decoded["OpeningBuildOrder"]


def _expected_steps(orders):
    aliases = {"GAS": "EXTRACTOR", "EXPAND": "HATCHERY"}
    expected = []
    for line in orders:
        supply, action, *repeat = line.upper().split()
        count = int(repeat[0].removeprefix("*")) if repeat else 1
        expected.extend([(int(supply), aliases.get(action, action))] * count)
    return expected


def _validate_runner(runner):
    actual = [(step.start_at_supply, step.command.name) for step in runner.build_order]
    if (
        runner.chosen_opening != OPENING
        or runner.build_completed
        or runner.build_step != 0
        or len(actual) != ACTIONS
        or actual != _expected_steps(_orders())
    ):
        raise ValueError("Ares did not select the 78 ordered Game 5 actions")


def prepare_session(session_dir, *, game_step=2):
    """Write a fresh trial configuration without changing the caller's working directory."""
    if Path(sys.prefix).resolve() != ROOT / "runtime":
        raise RuntimeError("Run under queenbot/runtime/Scripts/python.exe")
    if type(game_step) is not int or game_step <= 0:
        raise ValueError("game_step must be a positive whole number")
    folder = Path(session_dir).expanduser().resolve()
    if (
        folder == ROOT
        or not folder.is_relative_to(ROOT)
        or folder.relative_to(ROOT).parts[0].lower() in {"runtime", "vendor", "cache"}
    ):
        raise ValueError("Use a new private trial folder within queenbot")
    os.environ["SC2_COMPANION_HOME"] = str(ROOT / "home")
    (ROOT / "home").mkdir(exist_ok=True)
    config = yaml.safe_load((VENDOR / "queenbot/config.yml").read_text(encoding="utf-8"))
    config.update(Debug=False, UseData=False, GameStep=game_step)
    config["DebugOptions"].update(ChatDebug=False, DebugSpawn=False)
    builds = {
        "UseData": False,
        "BuildSelection": "Cycle",
        "BuildChoices": {"Terran": {"BotName": "TerranRace", "Cycle": [OPENING]}},
        "Builds": {
            OPENING: {
                "ConstantWorkerProductionTill": 0,
                "OpeningBuildOrder": _orders(),
            }
        },
    }
    folder.mkdir(parents=True, exist_ok=True)
    if any(
        (folder / name).exists()
        for name in (
            "config.yml",
            "zerg_builds.yml",
            "diagnostics.json",
            "events.jsonl",
            ".diagnostics.tmp",
        )
    ):
        raise FileExistsError("Use a fresh trial folder for each match")
    for filename, values in (("config.yml", config), ("zerg_builds.yml", builds)):
        with (folder / filename).open("x", encoding="utf-8") as file:
            yaml.safe_dump(values, file, sort_keys=False)
    return folder


class DarkQueenBot(MyBot):
    """Keep QueenBot's managers and switch to its macro only for a documented reason."""

    def __init__(self, directory, game_step):
        # Ares' constructor checks ./config.yml. Do not consume a third-party profile.
        if (Path.cwd() / "config.yml").exists() and Path.cwd().resolve() != directory:
            raise RuntimeError("Run the private worker from a clean working directory")
        super().__init__(game_step_override=game_step)
        self.__user_config_location__ = str(directory)
        self.config = ConfigParser(
            str(VENDOR / "ares/src/ares"), str(directory), "config.yml"
        ).parse()
        # Ares reloads this exact file during on_before_start.
        self.config.update(
            yaml.safe_load((directory / "zerg_builds.yml").read_text(encoding="utf-8"))
        )
        self.sent_bm = True
        self.trial = TrialLog(directory)
        self.diagnostics = self.trial.data

    async def chat_send(self, message, team_only=False):
        """Suppress unsolicited opponent chat in this private practice mode."""
        return None

    def _validate_match(self):
        if self.base_build != BUILD or self.race != Race.Zerg or self.enemy_race != Race.Terran:
            raise ValueError("Expected build 98745 with Zerg facing Terran")
        if "kingsejongstation" not in "".join(self.game_info.map_name.casefold().split()):
            raise ValueError("Unexpected map title for Game 5")
        if (
            self.config["UseData"]
            or self.config["Debug"]
            or self.config["DebugOptions"]["ChatDebug"]
        ):
            raise ValueError("History, debugging and chat must stay disabled")
        marker = self.game_data.units.get(2009)
        if marker and "".join(ch for ch in marker.name.upper() if ch.isalnum()) != Unit(2009).name:
            raise ValueError("Unexpected SC2 map marker for ID 2009")

    async def _prepare_step(self, state, proto_game_info):
        # Burny can turn preparation errors into a defeat before on_start.
        try:
            return await super()._prepare_step(state, proto_game_info)
        except Exception as exc:
            self.trial.fail(state.game_loop, exc)
            raise

    async def on_before_start(self):
        try:
            self._validate_match()
            await super().on_before_start()
            self._validate_match()
        except Exception as exc:
            self.trial.fail(self.state.game_loop, exc)
            raise

    async def on_start(self):
        try:
            await super().on_start()
            _validate_runner(self.build_order_runner)
            self._observe()
        except Exception as exc:
            self.trial.fail(self.state.game_loop, exc)
            raise

    def _handoff(self, reason):
        runner = self.build_order_runner
        if not runner.build_completed:
            runner.set_build_completed()
            self.trial.build_end(self.state.game_loop, reason)

    async def on_unit_took_damage(self, unit, amount_damage_taken):
        if unit.type_id != Unit.OVERLORD or self.build_order_runner.build_completed:
            # Includes QueenBot's cancellation of critically damaged structures.
            return await super().on_unit_took_damage(unit, amount_damage_taken)
        # QueenBot normally ends its opening for any Overlord damage. Retain the
        # Ares manager callback, then distinguish a graze from severe disruption.
        await AresBot.on_unit_took_damage(self, unit, amount_damage_taken)
        critical = unit.health_max > 0 and unit.health <= unit.health_max * CRITICAL_OVERLORD_HEALTH
        self.trial.event(
            self.state.game_loop,
            "overlord_damage",
            critical=critical,
            health=unit.health,
            damage=amount_damage_taken,
        )
        if critical and amount_damage_taken > 0:
            self._handoff("disruption")

    async def on_unit_destroyed(self, unit_tag):
        previous = self._units_previous_map.get(unit_tag)
        await super().on_unit_destroyed(unit_tag)
        if previous is not None and previous.type_id == Unit.OVERLORD:
            self.trial.event(self.state.game_loop, "overlord_loss")
            self._handoff("disruption")

    def _observe(self):
        runner = self.build_order_runner
        progress = runner.build_step
        command = runner.build_order[progress].command.name if progress < ACTIONS else None
        stalled = self.trial.observe(self.state.observation, self.player_id, progress, command)
        if runner.build_completed and self.diagnostics["build_end_reason"] is None:
            if progress != ACTIONS:
                self.trial.warn(self.state.game_loop, "Unexpected early opening exit")
            self.trial.build_end(
                self.state.game_loop, "completed" if progress == ACTIONS else "disruption"
            )
        elif stalled:
            self._handoff("stall")

    async def on_step(self, iteration):
        try:
            # Mining, scouting, creep, Queen control, defence and the adaptive
            # follow-up all remain QueenBot's. No commands are sent by the logger.
            await super().on_step(iteration)
            for error in self.state.action_errors:
                self.trial.action_error(self.state.game_loop, error.ability_id, error.result)
            self._observe()
        except Exception as exc:
            self.trial.fail(self.state.game_loop, exc)
            raise

    async def _after_step(self):
        # Ares executes the registered behaviours here, after on_step.
        try:
            return await super()._after_step()
        except Exception as exc:
            self.trial.fail(self.state.game_loop, exc)
            raise

    async def on_end(self, game_result):
        loop = getattr(getattr(self, "state", None), "game_loop", None)
        if self.diagnostics["end_reason"] == "error":
            return
        if not self.diagnostics["started"]:
            # The pinned Burny version reports failed initialization as defeat.
            self.trial.fail(loop, RuntimeError("Worker ended before the first valid observation"))
            return
        try:
            await super().on_end(game_result)
            self.trial.end(loop, game_result.name.lower())
        except Exception as exc:
            self.trial.fail(loop, exc)
            raise


def make_bot(session_dir, *, game_step=2):
    """Return one participant. The paired harness is responsible for normal fog and resources."""
    directory = prepare_session(session_dir, game_step=game_step)
    return Bot(Race.Zerg, DarkQueenBot(directory, game_step), name="QueenBot")
