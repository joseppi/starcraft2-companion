"""One local bot on private pipes. Only the parent owns SC2 windows and sockets."""

import asyncio
import json
import os
import sys
import traceback
from hashlib import sha256
from math import dist
from pathlib import Path

WALL_TRIAL = "raised-wall"
NATURAL_WALL_TRIAL = "natural-wall"
NATURAL_BUST_TRIAL = "natural-bust"
RAMP_ESCORT_TRIAL = "ramp-escort"
GROUP_TRIAL = "group-dispatch.json"
HOLD_RAID = "hold-early-hellions"


def group_strategy(folder, session, plan):
    marker = folder / GROUP_TRIAL
    if not marker.exists():
        return None
    from tools.replay_bots.field_strategy import compatible

    data = json.loads(marker.read_bytes())
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if (
        session["stepped"] is not True
        or session.get("paced")
        or "continuation" in session
        or "adaptive" in session
        or data["slot"] != folder.name
        or data["plan_sha256"] != sha256(encoded).hexdigest()
        or not compatible(plan, data["strategy"])
        or any(
            (folder / name).exists()
            for name in (NATURAL_BUST_TRIAL, NATURAL_WALL_TRIAL, RAMP_ESCORT_TRIAL, WALL_TRIAL)
        )
    ):
        raise ValueError("Invalid group dispatch participant.")
    return data["strategy"]


def ramp_escort_enabled(folder, session, plan):
    marker = folder / RAMP_ESCORT_TRIAL
    if not marker.exists():
        return False
    if (
        not marker.is_file()
        or marker.stat().st_size
        or session["stepped"] is not True
        or session.get("paced")
        or "adaptive" in session
        or "continuation" in session
        or plan["race"] != "Zerg"
        or plan["against"] != "Terran"
        or folder.name not in {"1", "2"}
        or not (folder.parent / str(3 - int(folder.name)) / WALL_TRIAL).is_file()
        or any(
            (folder / name).exists()
            for name in (NATURAL_BUST_TRIAL, NATURAL_WALL_TRIAL, WALL_TRIAL)
        )
    ):
        raise ValueError("Invalid ramp-escort trial participant.")
    return True


def raised_wall_enabled(folder, session, plan):
    """Only a private, stepped Terran participant can opt into this experiment."""
    return (
        session["stepped"] is True
        and "continuation" not in session
        and plan["race"] == "Terran"
        and plan["against"] == "Zerg"
        and (folder / WALL_TRIAL).is_file()
    )


def natural_wall_enabled(folder, session, plan):
    """Keep the one-Depot control separate from the main ramp and the attacking seat."""
    marker = folder / NATURAL_WALL_TRIAL
    if not marker.exists():
        return False
    if (folder / WALL_TRIAL).exists() or (folder / NATURAL_BUST_TRIAL).exists():
        raise ValueError("Conflicting private trial markers on the natural defender.")
    if (
        not marker.is_file()
        or marker.stat().st_size
        or session["stepped"] is not True
        or session.get("paced")
        or "adaptive" in session
        or "continuation" in session
        or plan["race"] != "Terran"
        or plan["against"] != "Zerg"
    ):
        raise ValueError("Invalid natural-wall trial participant.")
    return True


def natural_bust_enabled(folder, session, plan):
    """A private Zerg trial can request the additional natural attack objective."""
    return (
        session["stepped"] is True
        and "continuation" not in session
        and plan["race"] == "Zerg"
        and plan["against"] == "Terran"
        and (folder / NATURAL_BUST_TRIAL).is_file()
    )


def practice_orders(folder, session, plan):
    """Keep live reviews separate from stepped trials and ordinary Play."""
    if "field_practice" not in session:
        return (
            group_strategy(folder, session, plan),
            ramp_escort_enabled(folder, session, plan),
            natural_bust_enabled(folder, session, plan),
        )
    from companion.opponents.controller import PLAY_STEP
    from tools.replay_bots.field_strategy import ORACLE_GROUND, checked_selection

    markers = (
        GROUP_TRIAL,
        HOLD_RAID,
        WALL_TRIAL,
        NATURAL_WALL_TRIAL,
        NATURAL_BUST_TRIAL,
        RAMP_ESCORT_TRIAL,
    )
    if (
        set(session) != {"stepped", "step", "field_practice"}
        or session["stepped"] is not False
        or type(session["step"]) is not int
        or session["step"] != PLAY_STEP
        or any((folder / name).exists() for name in markers)
    ):
        raise ValueError("Field practice needs a standalone real-time opponent.")
    strategy = checked_selection(session["field_practice"], plan)
    if strategy in ("RampEscort", "NaturalBust"):
        return None, strategy == "RampEscort", strategy == "NaturalBust"
    if strategy == "OracleGround":
        strategy = ORACLE_GROUND
    return strategy, False, False


def replay_costs(defaults, units):
    """Use this game's prices where they differ from the pinned Ares table."""
    prices = defaults.copy()
    for kind in defaults:
        if kind.name not in {"SPIRE", "GREATERSPIRE", "ARMORY", "CYCLONE", "VIKINGFIGHTER"}:
            continue
        data = units.get(kind.value)
        if data is None:
            continue
        # A Spire consumes a Drone. The Greater Spire charge is the
        # difference between the two structures, not the full building.
        if kind.name == "GREATERSPIRE":
            price = data.morph_cost
        elif kind.name == "SPIRE":
            price = data.cost_zerg_corrected
        else:
            price = data.cost
        if price is not None and price.minerals > 0 and price.vespene >= 0:
            prices[kind] = price
    return prices


def redundant_queen_route(maneuver, loop, routes):
    """Only throttle the final travel fallback, never safety, aiming or spells."""
    from companion.opponents.tracker import FPS

    if len(maneuver.micros) != 1:
        return False
    move = maneuver.micros[0]
    if getattr(getattr(move, "ability", None), "name", "") != "MOVE_MOVE":
        return False
    unit = move.unit
    if unit.type_id.name != "QUEEN" or not isinstance(move.target, tuple):
        return False
    if unit.orders and unit.orders[0].ability.exact_id.name in {
        "BUILD_CREEPTUMOR_QUEEN",
        "EFFECT_INJECTLARVA",
    }:
        return True
    if isinstance(unit.order_target, tuple) and dist(unit.order_target, move.target) < 2.5:
        return True
    if loop < routes.get(unit.tag, 0):
        return True
    routes[unit.tag] = loop + round(FPS)
    return False


def rejected_expansion(command, result, ability):
    """SC2 can reject a base as too close to resources immediately in ResponseAction."""
    from s2clientprotocol import error_pb2

    if (
        result == error_pb2.CantBuildTooCloseToResources
        and ability == command.ability_id
        and command.HasField("target_world_space_pos")
    ):
        point = command.target_world_space_pos
        return point.x, point.y
    return None


def release_stranded_builder(ai, command, result):
    """Recover workers when SC2 cannot find a local drop-off for their cargo."""
    from s2clientprotocol import error_pb2

    if result != error_pb2.CantFindDropOff:
        return
    if any(h.is_ready and not h.is_flying for h in ai.townhalls):
        ai.mining.stranded.update(command.unit_tags)
        return
    # Ares can inherit a dead builder's task on a worker carrying minerals.
    manager = ai.manager_hub.building_manager
    for tag in command.unit_tags:
        worker = ai.unit_tag_dict.get(tag)
        if tag in manager.building_tracker and worker and worker.is_carrying_resource:
            manager.remove_unit(tag)
            ai.event("release_builder", actor=tag)


def release_invalid_site(ai, error, kind, target):
    """SC2 can accept a command and only reject the tile once the worker arrives."""
    from s2clientprotocol import error_pb2

    if (
        not target
        or kind == ai.gas_type
        or error.result
        not in {
            error_pb2.CantFindPlacementLocation,
            error_pb2.CantBuildOnThat,
            error_pb2.CantBuildLocationInvalid,
            error_pb2.CantBuildOnDenseTerrain,
            error_pb2.CantBuildTooFarFromBuildPowerSource,
        }
    ):
        return
    tag = error.unit_tag
    ability = ai.game_data.units[kind.value].creation_ability
    if not ability or error.ability_id not in {ability.id.value, ability.exact_id.value}:
        return
    site = target.position
    if tag not in ai.unit_tag_dict or any(
        u.type_id == kind and dist(u.position, site) < 1 for u in ai.structures
    ):
        return
    # Observation errors carry no coordinates. Require three matching
    # reports for a single tracked worker, structure and unstarted tile.
    if ai.rejected.failed(ai.state.game_loop, tag, kind, site, interval=10):
        ai.manager_hub.building_manager.remove_unit(tag)
        ai.event("invalid_site", actor=tag, kind=kind.name, site=tuple(site), code=error.result)


def bind_observed_orders(abilities, transitions, worker):
    """Translate only known retail order names missing from the pinned reader."""
    alternate = {
        ("MorphBuildingGatewayWarpGateFree", "UpgradeToWarpGate"): "UpgradeToWarpGate",
        ("WorkerStopIdleAbilityVespene", "Gather"): worker + "Harvest",
    }
    known = {(v.link_name, v.button_name): v for v in abilities.values()}
    for key, link, button in transitions:
        target = alternate.get((link, button))
        if target and (normal := known.get((target, button))) is not None:
            abilities.setdefault(key, normal)


def exit_cargo(kind, offered):
    """Translate a QueenBot exit request to a raw, currently available game action."""
    if kind not in {"NYDUSNETWORK", "NYDUSCANAL"}:
        return None
    for action in offered:
        if action.name in {"UNLOADALL", "UNLOADALL_NYDUSWORM", "UNLOADALL_NYDASNETWORK"}:
            return action
    return None


def gas_quota(opening, director, production):
    """Worker allocation follows the active economy, even with a base still building."""
    if director and director.goal is not None:
        return production.workers_per_gas
    if opening and not opening.end_reason:
        if director and production and not opening.workers_per_gas:
            ai = production.ai
            if director.bank_for_handoff(ai.state.game_loop, ai.supply_workers, ai.vespene):
                return 3
        return opening.workers_per_gas
    return None


class MiningPace:
    """Keep opening income, then manage workers in batches about twice a second."""

    def __init__(self):
        self.locked = {}
        self.stranded = set()
        self.next = 0

    def return_cargo(self, ai):
        """One targeted return on the next observation after a failed automatic one."""
        if not self.stranded:
            return
        carriers, self.stranded = self.stranded, set()
        halls = [h for h in ai.townhalls if h.is_ready and not h.is_flying]
        if not halls:
            return
        for tag in carriers:
            worker = ai.unit_tag_dict.get(tag)
            if (
                not worker
                or not worker.is_carrying_resource
                or worker.is_returning
                or tag in ai.unit_tags_received_action
                or tag in ai.manager_hub.building_manager.building_tracker
            ):
                continue
            home = min(halls, key=lambda h: dist(worker.position, h.position))
            if worker.smart(home):
                ai.event("redirect_cargo", actor=tag, base=home.tag)

    def accept(self, behavior, director, loop):
        if not director or director.goal is None:
            return True
        if loop < self.next:
            return False
        self.next = loop + 12
        # Ares can individually accelerate every mineral trip with two
        # commands. Use regular mining once the replay sequence takes over.
        # A new Mining behavior is registered each frame. Share its existing
        # half-second retry timers within this one player and game.
        behavior.mineral_boost = False
        behavior.locked_action_tags = self.locked
        return True


# Field number zero cannot start a protobuf. This payload is private to stepped trials.
TRIAL_STOP = b"\x00QueenBot/stop/"


class TrialStop(BaseException):
    """Unwind past Burny's on_start exception-to-defeat handler."""

    def __init__(self, reason, result):
        self.reason = reason
        self.result = result


class TrialPipeError(BaseException):
    """Transport failures also have to bypass Burny, but must fail the worker."""


def pipe_exchange(stream, source, request, stepped):
    from s2clientprotocol import sc2api_pb2 as sc

    from companion.play import bot_pipe

    try:
        bot_pipe.write(stream, request.SerializeToString())
        payload = bot_pipe.read(source)
        if stepped and payload.startswith(TRIAL_STOP):
            reason, result = json.loads(payload[len(TRIAL_STOP) :])
            if reason not in ("ended", "peer-ended", "limit") or (
                result is not None
                and (reason != "ended" or result not in ("Victory", "Defeat", "Tie"))
            ):
                raise ValueError("Invalid trial stop.")
            raise TrialStop(reason, result)
        return sc.Response.FromString(payload)
    except Exception as exc:
        if stepped:
            raise TrialPipeError() from exc
        raise


def finish_trial(bot, reason, result):
    if getattr(bot, "_trial_finalized", False):
        return
    bot._trial_finalized = True
    loop = getattr(getattr(bot, "state", None), "game_loop", None)
    if bot.motion and bot.motion.wave:
        bot.motion.wave.finish(loop, reason)
    bot.evidence.emit(loop, "ended", reason=reason, result=result)
    bot.evidence.log.flush()


def main():
    # Keep both Python and native stdout away from the length-prefixed protocol.
    stream = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    directory = Path.cwd()
    root = Path(sys.prefix).resolve().parent
    os.environ.update(SC2PATH=str(directory / "no-auto-start"), LOGURU_LEVEL="WARNING")
    sys.path[:0] = [str(root), str(Path(__file__).resolve().parents[2])]

    from ares import AresBot
    from ares.behaviors.combat import CombatManeuver
    from ares.behaviors.combat.individual import (
        AttackTarget,
        ShootTargetInRange,
        StutterUnitBack,
        StutterUnitForward,
    )
    from ares.behaviors.combat.individual.queen_spread_creep import QueenSpreadCreep
    from ares.behaviors.combat.individual.tumor_spread_creep import TumorSpreadCreep
    from ares.behaviors.combat.individual.use_ability import UseAbility
    from ares.behaviors.macro import Mining
    from ares.consts import ID, TARGET
    from ares.managers.hub import Hub
    from ares.managers.manager_mediator import ManagerMediator
    from bot.main import MyBot
    from s2clientprotocol import sc2api_pb2 as sc
    from sc2.client import Client
    from sc2.data import Status
    from sc2.ids.ability_id import AbilityId
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.main import _play_game_ai
    from sc2.position import Point2

    from companion.opponents.moves import dispatch_time, objective
    from companion.opponents.tracker import STARTS
    from companion.play import bot_pipe
    from tools.queenbot_ares import ReplayOpening
    from tools.queenbot_combat_ares import ReplayCombat
    from tools.replay_bots import zerg_growth
    from tools.replay_bots.adapt import activate
    from tools.replay_bots.director import Director
    from tools.replay_bots.early_supply import TemporaryExtractor
    from tools.replay_bots.evidence import Evidence
    from tools.replay_bots.expansion_transfer import ExpansionTransfer
    from tools.replay_bots.field_economy import expansion_site, field_growth
    from tools.replay_bots.field_strategy import inland_third
    from tools.replay_bots.ling_roach import defensive_request, keep_queens_home
    from tools.replay_bots.placement import (
        BuildingManager,
        ExpansionClearance,
        FieldMining,
        PlacementManager,
        ResourceManager,
        check_denial,
    )
    from tools.replay_bots.pressure import Pressure, targetable
    from tools.replay_bots.production import Production
    from tools.replay_bots.queens import Roles
    from tools.replay_bots.schedule import RejectedSites
    from tools.replay_bots.tactics import Movement
    from tools.replay_bots.zerg_macro import ZergMacro

    plan = json.loads((directory / "plan.json").read_bytes())
    session = json.loads((directory / "session.json").read_bytes())
    step = session["step"]
    trial = session["stepped"]
    strategy, escort, bust = practice_orders(directory, session, plan)
    natural_wall = natural_wall_enabled(directory, session, plan)
    # Paced practice uses Burny's stepped protocol but keeps Play's light logging.
    realtime = not trial and not session.get("paced", False)
    race = plan["race"]
    zerg = race == "Zerg"
    worker = next(iter(STARTS[race])).lower()

    class Participant(MyBot if zerg else AresBot):
        def __init__(self):
            super().__init__(game_step_override=step)
            self.config.update(
                MyBotName="Companion",
                MyBotRace=race,
                UseData=False,
                Debug=False,
                GameStep=step,
                BuildSelection="Cycle",
                BuildChoices={
                    name: {"BotName": name + "Race", "Cycle": ["ReplayTrial"]} for name in STARTS
                },
                Builds={
                    "ReplayTrial": {
                        "ConstantWorkerProductionTill": 0,
                        "OpeningBuildOrder": ["12 " + worker],
                    }
                },
            )
            self.config["DebugOptions"].update(
                ChatDebug=False, DebugSpawn=False, ResourceDebug=False
            )
            self.config["Building"]["CancelOrder"] = 45
            self.sent_bm = True
            self.evidence = Evidence(directory, plan, trial)
            self.adaptive = None
            self.opening = None
            self.motion = None
            self.expansion_transfer = None
            self.expansion_retry = {}
            self.director = (
                Director(session["continuation"], plan) if "continuation" in session else None
            )
            self.replay_production = None
            self.last_game_loop = -step
            self.expansion_ability = None
            self._blocked_positions = set()
            self.tumor_retry = {}
            self.tumor_rejects = {}
            self.queen_routes = {}
            self.spread = None
            if zerg and "creep" in session.get("continuation", {}):
                from tools.replay_bots.replay_zerg import CreepPace

                self.spread = CreepPace(session["continuation"])
            self.mining = MiningPace()
            self.rejected = RejectedSites()
            self.next_unload = 0

        async def chat_send(self, message, team_only=False):
            return None

        async def find_placement(self, building, near, *args, **kwargs):
            point = await super().find_placement(building, near, *args, **kwargs)
            if (
                point is not None
                and self.motion
                and self.motion.exits
                and building.name.startswith("WARPGATETRAIN_")
            ):
                # Ares can try another power source when this destination fails.
                groups = self.motion.groups
                if self.opening.end_reason and groups and groups.strategy == "Macro":
                    if not self.motion.exits.reserve_warp(point):
                        return None
                elif not self.motion.exits.reachable(point):
                    return None
            return point

        def get_next_expansion_location(
            self, mediator, check_location_is_safe=True, *, field_retry=False
        ):
            # Ares can silently redirect a worker from a contested macro
            # Hatchery to the next resource cluster. Releasing this worker
            # lets the opening retry the site or a nearby, legal alternative.
            if self.opening and not self.opening.end_reason:
                self.event("blocked_expansion")
                return None
            if zerg and zerg_growth.active(self):
                # Keep Ares redirects under the original site's safety policy.
                return zerg_growth.next_site(self, mediator)
            if field_growth(self):
                # Untagged Ares callbacks can belong to a leftover scripted order.
                return expansion_site(self, mediator) if field_retry else None
            return super().get_next_expansion_location(mediator, check_location_is_safe)

        def register_managers(self):
            mediator = ManagerMediator()
            placement = None if zerg else PlacementManager(self, self.config, mediator)
            self.manager_hub = Hub(
                self,
                self.config,
                mediator,
                building_manager=BuildingManager(self, self.config, mediator)
                if race == "Terran" or (race == "Protoss" and strategy is not None)
                else None,
                placement_manager=placement,
                resource_manager=ResourceManager(self, self.config, mediator),
            )
            self.manager_hub.init_managers()

        def register_behavior(self, behavior):
            if isinstance(behavior, Mining):
                if not self.mining.accept(behavior, self.director, self.state.game_loop):
                    return None
                quota = gas_quota(
                    self.opening, self.director if zerg else None, self.replay_production
                )
                if quota is not None:
                    behavior.workers_per_gas = quota
            elif (
                self.replay_production
                and zerg
                and isinstance(behavior, CombatManeuver)
                and any(
                    getattr(getattr(micro, "unit", None), "tag", None)
                    in self.replay_production.reserved_tags
                    or (
                        self.motion.pressure
                        and getattr(getattr(micro, "unit", None), "tag", None)
                        in self.motion.pressure.held
                    )
                    for micro in behavior.micros
                )
            ):
                return None
            if isinstance(behavior, TumorSpreadCreep):
                tag = behavior.unit.tag
                if self.state.game_loop < self.tumor_retry.get(tag, 0):
                    return None
                if self.spread and (
                    not self.mediator.should_calculate_tumor_spread
                    or AbilityId.BUILD_CREEPTUMOR_TUMOR not in behavior.unit.abilities
                    or not self.spread.offer(tag, self.state.game_loop)
                ):
                    return None
                if self.spread and self.opening and not self.opening.end_reason:
                    site = self.spread.toward_build(self, behavior.unit)
                    if site and behavior.unit(AbilityId.BUILD_CREEPTUMOR_TUMOR, site):
                        self.event("opening_creep", actor=tag, site=site)
                        return None
            if zerg and isinstance(behavior, CombatManeuver):
                # Combat Queens try a tumor *before* safety and transfusion.
                # Creep Queens try it last. Keep the rest of each maneuver.
                for micro in behavior.micros.copy():
                    if self.director and self.director.goal:
                        if isinstance(micro, CombatManeuver) and redundant_queen_route(
                            micro, self.state.game_loop, self.queen_routes
                        ):
                            behavior.micros.remove(micro)
                            continue
                        # QueenBot's stutter can retain an undetected Mine
                        # as a direct target. Keep safety, inject and movement.
                        if isinstance(micro, ShootTargetInRange):
                            micro.targets = [unit for unit in micro.targets if targetable(unit)]
                        elif (
                            isinstance(micro, (AttackTarget, StutterUnitBack, StutterUnitForward))
                            and hasattr(micro.target, "tag")
                            and not targetable(micro.target)
                        ):
                            behavior.micros.remove(micro)
                            continue
                    if (
                        isinstance(micro, QueenSpreadCreep)
                        or isinstance(micro, UseAbility)
                        and micro.ability == AbilityId.BUILD_CREEPTUMOR_QUEEN
                    ):
                        tag = micro.unit.tag
                        if self.state.game_loop < self.tumor_retry.get(tag, 0) or (
                            self.spread
                            and (
                                micro.unit.energy < 25
                                or not self.spread.offer(tag, self.state.game_loop)
                            )
                        ):
                            behavior.micros.remove(micro)
            return super().register_behavior(behavior)

        async def on_before_start(self):
            if self.base_build != 98745 or self.race.name != race:
                raise ValueError("Unexpected SC2 build or participant.")
            await super().on_before_start()
            if (
                self.config["UseData"]
                or self.config["Debug"]
                or self.config["DebugOptions"]["ChatDebug"]
            ):
                raise ValueError("History, debugging and chat must stay disabled.")

        def event(self, event, **kwargs):
            self.evidence.emit(self.state.game_loop, event, **kwargs)

        async def on_start(self):
            await super().on_start()
            self.client.game_step = step
            if self.director:
                self.cost_dict = replay_costs(self.cost_dict, self.game_data.units)
            base = self.game_data.units[self.base_townhall_type.value]
            self.expansion_ability = base.creation_ability.exact_id.value
            active = plan
            if "adaptive" in session:
                self.adaptive = activate(self, plan, session["adaptive"])
                active = self.adaptive.plan
                self.evidence.plan = active
            if (
                self.build_order_runner.chosen_opening != "ReplayTrial"
                or len(self.workers) != 12
                or len(self.townhalls) != 1
                or tuple(self.start_location)
                not in (tuple(active["origin"]), tuple(active["other"]))
            ):
                raise ValueError("Expected the verified two-spawn map and 12-worker opening.")
            opening_only = session.get("opening_only", False) or strategy == "Pressure"
            if zerg:
                self.queen_manager._queen_role_controller = Roles(self, active)
                self.opening = ReplayOpening(self, active, self.event)
                self.macro_manager.update = ZergMacro(self).update
                self.opening.temporary = TemporaryExtractor(
                    self.opening.book.jobs, active.get("excluded")
                )
                intent = objective(active)
                self.combat = ReplayCombat(
                    self.opening,
                    dispatch=dispatch_time(active),
                    prefer_air=intent == "mutalisk",
                    through=(active.get("move") or {}).get("loop"),
                    attack=not opening_only
                    and strategy != "All-in"
                    and intent in {"mutalisk", "roach"},
                )
            else:
                self.build_order_runner.set_build_completed()
                self.opening = Production(
                    self,
                    active,
                    self.event,
                    raised_wall=raised_wall_enabled(directory, session, plan),
                    natural_wall=natural_wall,
                )
            self.motion = Movement(
                self,
                active,
                self.event,
                natural_bust=bust,
                ramp_escort=escort,
                group_strategy=strategy,
                hold_raid=strategy == "Macro" and (directory / HOLD_RAID).exists(),
                opening_only=opening_only,
            )
            if race == "Terran" and (
                strategy == "Macro" or (strategy == "Pressure" and inland_third(plan))
            ):
                self.expansion_transfer = ExpansionTransfer(self, self.event)
            if keep_queens_home(self.motion):
                from bot.consts import RequestType

                defensive_request(self, RequestType.GET_SHOULD_BE_AGGRESSIVE, opening_only)
            if zerg and (self.director or opening_only):
                # Never spend this opening's gas on an unsolicited Nydus operation.
                self.nydus_manager.update = self.skip_nydus
            if self.director:
                if zerg:
                    from tools.replay_bots.replay_zerg import ReplayZerg

                    self.replay_production = ReplayZerg(self)
                else:
                    from tools.replay_bots.replay_production import ReplayProduction

                    self.replay_production = ReplayProduction(self, self.opening)
                # Production keeps following the recording even without its raids.
                if not opening_only:
                    self.motion.pressure = Pressure(self.motion, self.director, race)
            self.clearance = ExpansionClearance(self, active)
            self.evidence.begin(self, selection=session.get("field_practice"))

        async def skip_nydus(self):
            return None

        async def unload_container(self, container_tag, index=0, *, replay_trip=False):
            # Ares treats riders outside its routing table as stranded and
            # unloads them at home. Leave the shared queue to the recorded
            # trip until its exit is destroyed or the trip is over.
            if (
                zerg
                and not replay_trip
                and self.director
                and self.motion
                and self.motion.pressure
                and self.motion.pressure.tunnels.worm is not None
            ):
                return
            # Ares' individual unload uses the UI cargo panel. After handoff
            # QueenBot may have passengers inside a Nydus. Empty that group
            # via the exit its own manager chose, without any UI commands.
            unit = self.unit_tag_dict.get(container_tag)
            if (
                zerg
                and self.opening
                and self.opening.end_reason
                and unit
                and unit.is_mine
                and unit.is_ready
                and unit.type_id in {UnitTypeId.NYDUSNETWORK, UnitTypeId.NYDUSCANAL}
            ):
                if self.state.game_loop < self.next_unload or not unit.passengers:
                    return
                self.next_unload = self.state.game_loop + 24
                actions = (await self.client.query_available_abilities([unit]))[0]
                if ability := exit_cargo(unit.type_id.name, actions):
                    if unit(ability):
                        self.event(
                            "unload_group",
                            tag=container_tag,
                            riders=sorted(unit.passengers_tags),
                            ability=ability.value,
                        )
                    return
            if not getattr(self, "warned_unload", False):
                self.event("unsupported_panel", tag=container_tag)
                self.warned_unload = True

        async def on_unit_took_damage(self, unit, amount_damage_taken):
            if (
                race == "Terran"
                and self.director
                and self.opening
                and self.opening.end_reason
                and self.motion
                and self.motion.pressure
            ):
                self.motion.pressure.scanner.hurt(self.state.game_loop, unit, amount_damage_taken)
            # QueenBot normally abandons its build on the first hit to an
            # Overlord. Keep the bounded replay controller alive for a scout hit.
            if zerg and (
                (unit.is_structure and unit.is_ready)
                # SC2 rejects the generic construction cancel while a
                # Nydus is emerging. Let it finish even under fire.
                or (self.director and unit.type_id == UnitTypeId.NYDUSCANAL)
                or (self.spread and unit.type_id.name.startswith("CREEPTUMOR"))
                or (
                    self.opening and not self.opening.end_reason and unit.type_id.name == "OVERLORD"
                )
            ):
                await AresBot.on_unit_took_damage(self, unit, amount_damage_taken)
                return
            await super().on_unit_took_damage(unit, amount_damage_taken)

        async def on_step(self, iteration):
            if self.director and self.director.goal and self.state.action_errors:
                tasks = self.manager_hub.building_manager.building_tracker
                for error in self.state.action_errors:
                    if task := tasks.get(error.unit_tag):
                        release_invalid_site(self, error, task[ID], task[TARGET])
            if self.spread:
                clock = self.director.clock if self.director.goal else self.state.game_loop
                self.spread.observe(self.structures, clock)
            await super().on_step(iteration)
            self.clearance.update()
            if zerg:
                if self.build_order_runner.build_completed and not self.opening.end_reason:
                    self.opening.finish("interrupted")
                await self.combat.update()
            else:
                await self.opening.run()
                if self.expansion_transfer:
                    await self.expansion_transfer.update(self.state.game_loop)
                self.register_behavior(FieldMining(workers_per_gas=self.opening.workers_per_gas))
            if self.motion.wave:
                self.motion.wave.observe()
            await self.motion.update()
            self.mining.return_cargo(self)
            self.evidence.observe(self)
            if self.motion.exits and self.motion.groups and self.motion.groups.strategy == "Macro":
                self.motion.exits.prepare_warps()

        async def on_end(self, result):
            if trial:
                # Burny also calls on_end(Defeat) on initialization errors.
                own = (client._game_result or {}).get(client._player_id)
                finish_trial(self, "ended", own.name if own else None)
            elif self.opening is not None:
                self.event("ended", result=result.name)
            if self.opening is not None:
                await super().on_end(result)

    class PipeClient(Client):
        async def query_available_abilities_with_tag(
            self, units, ignore_resource_requirements=False
        ):
            available = await super().query_available_abilities_with_tag(
                units, ignore_resource_requirements
            )
            # Burny asks for structure abilities ignoring resources. That
            # also ignores Warp Gate and Creep Tumor charges. Check these
            # structures again so Ares does not cast while on cooldown.
            if ignore_resource_requirements and race in {"Protoss", "Zerg"}:
                kind = UnitTypeId.CREEPTUMORBURROWED if zerg else UnitTypeId.WARPGATE
                charged = [u for u in units if u.type_id == kind and u.is_ready]
                if charged:
                    available.update(
                        await super().query_available_abilities_with_tag(charged, False)
                    )
            return available

        async def get_game_data(self):
            data = await super().get_game_data()
            unit = {"Zerg": "Drone", "Protoss": "Probe", "Terran": "SCV"}[race]
            bind_observed_orders(data.abilities, self.transitions, unit)
            return data

        async def _execute(self, **kwargs):
            reply = pipe_exchange(stream, self._ws, sc.Request(**kwargs), trial)
            self._status = Status(reply.status)
            if "data" in kwargs:
                self.transitions = [
                    (a.ability_id, a.link_name, a.button_name)
                    for a in reply.data.abilities
                    if a.link_name
                    in {"MorphBuildingGatewayWarpGateFree", "WorkerStopIdleAbilityVespene"}
                ]
            if trial and "data" in kwargs and reply.data.abilities:
                # The installed client can be newer than the worker's enum table.
                metadata = {
                    a.ability_id: [a.link_name, a.button_name, a.remaps_to_ability_id]
                    for a in reply.data.abilities
                    if a.link_name
                }
                (directory / "abilities.json").write_text(json.dumps(metadata), encoding="utf-8")
            if "action" in kwargs:
                for action, code in zip(kwargs["action"].actions, reply.action.result):
                    if code == 1 and zerg and bot.director and bot.director.goal:
                        # The game can keep offering spread while an accepted
                        # placement is still resolving. Let it finish first.
                        cmd = action.action_raw.unit_command
                        if cmd.ability_id == AbilityId.BUILD_CREEPTUMOR.value:
                            for tag in cmd.unit_tags:
                                bot.tumor_retry[tag] = bot.state.game_loop + 48
                    if code != 1 and action.action_raw.HasField("unit_command"):
                        cmd = action.action_raw.unit_command
                        if bot.director and bot.director.goal:
                            release_stranded_builder(bot, cmd, code)
                        if bot.opening is not None and (
                            not zerg
                            or (bot.adaptive and not bot.opening.end_reason)
                            or (bot.director and bot.director.goal)
                        ):
                            check_denial(bot, cmd, code)
                        if site := rejected_expansion(cmd, code, bot.expansion_ability):
                            # Ares only sees later observation errors. Feed
                            # immediate denials to its normal expansion retry.
                            bot._blocked_positions.add(Point2(site))
                            bot.event("blocked_expansion", site=site)
                        if cmd.ability_id in (
                            AbilityId.BUILD_CREEPTUMOR.value,
                            AbilityId.BUILD_CREEPTUMOR_QUEEN.value,
                        ):
                            for tag in cmd.unit_tags:
                                delay = 48
                                if bot.director and bot.director.goal:
                                    from tools.replay_bots.replay_zerg import creep_backoff

                                    delay = creep_backoff(
                                        bot.tumor_rejects, tag, cmd.target_world_space_pos
                                    )
                                bot.tumor_retry[tag] = bot.state.game_loop + delay
                        if not trial:
                            continue
                        point = cmd.target_world_space_pos
                        target = bot.unit_tag_dict.get(cmd.target_unit_tag)
                        bot.event(
                            "action_result",
                            ability=cmd.ability_id,
                            code=code,
                            tags=list(cmd.unit_tags),
                            at=(point.x, point.y)
                            if cmd.HasField("target_world_space_pos")
                            else None,
                            target=cmd.target_unit_tag or None,
                            kind=target.type_id.name if target else None,
                        )
            return reply

        async def _send_debug(self):
            return None

    bot = Participant()
    client = PipeClient(sys.stdin.buffer)
    client.raw_affects_selection = False
    client.game_step = step
    bot_pipe.write(stream, bot_pipe.READY)
    try:
        joined = sc.ResponseJoinGame.FromString(bot_pipe.read(sys.stdin.buffer))
        if not joined.player_id:
            raise ValueError("Missing opponent slot.")
        client._player_id = joined.player_id
        client._status = Status.in_game
        asyncio.run(
            _play_game_ai(client, joined.player_id, bot, realtime=realtime, game_time_limit=None)
        )
    except TrialStop as stop:
        finish_trial(bot, stop.reason, stop.result)
    except TrialPipeError as error:
        raise error.__cause__ from None
    except EOFError:
        if trial:
            raise
        return
    except Exception:
        (directory / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
