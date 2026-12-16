"""One local bot on private pipes. Only the parent owns SC2 windows and sockets."""

import asyncio
import json
import os
import sys
import traceback
from pathlib import Path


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
    from ares.behaviors.combat.individual.queen_spread_creep import QueenSpreadCreep
    from ares.behaviors.combat.individual.tumor_spread_creep import TumorSpreadCreep
    from ares.behaviors.combat.individual.use_ability import UseAbility
    from ares.behaviors.macro import Mining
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
    from tools.replay_bots.adapt import activate
    from tools.replay_bots.early_supply import TemporaryExtractor
    from tools.replay_bots.evidence import Evidence
    from tools.replay_bots.placement import (
        ExpansionClearance,
        PlacementManager,
        ResourceManager,
        check_denial,
    )
    from tools.replay_bots.production import Production
    from tools.replay_bots.queens import Roles
    from tools.replay_bots.schedule import RejectedSites
    from tools.replay_bots.tactics import Movement

    plan = json.loads((directory / "plan.json").read_bytes())
    session = json.loads((directory / "session.json").read_bytes())
    step = session["step"]
    realtime = not session["stepped"]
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
            self.evidence = Evidence(directory, plan, session["stepped"])
            self.adaptive = None
            self.opening = None
            self.motion = None
            self.last_game_loop = -step
            self.expansion_ability = None
            self._blocked_positions = set()
            self.tumor_retry = {}
            self.rejected = RejectedSites()
            self.next_unload = 0

        async def chat_send(self, message, team_only=False):
            return None

        def get_next_expansion_location(self, mediator, check_location_is_safe=True):
            # Ares can silently redirect a worker from a contested macro
            # Hatchery to the next resource cluster. Releasing this worker
            # lets the opening retry the site or a nearby, legal alternative.
            if self.opening and not self.opening.end_reason:
                self.event("blocked_expansion")
                return None
            return super().get_next_expansion_location(mediator, check_location_is_safe)

        def register_managers(self):
            mediator = ManagerMediator()
            placement = None if zerg else PlacementManager(self, self.config, mediator)
            self.manager_hub = Hub(
                self,
                self.config,
                mediator,
                placement_manager=placement,
                resource_manager=ResourceManager(self, self.config, mediator),
            )
            self.manager_hub.init_managers()

        def register_behavior(self, behavior):
            if isinstance(behavior, Mining) and self.opening and not self.opening.end_reason:
                behavior.workers_per_gas = self.opening.workers_per_gas
            if isinstance(
                behavior, TumorSpreadCreep
            ) and self.state.game_loop < self.tumor_retry.get(behavior.unit.tag, 0):
                return None
            if zerg and self.tumor_retry and isinstance(behavior, CombatManeuver):
                # Combat Queens try a tumor *before* safety and transfusion.
                # Creep Queens try it last. Keep the rest of each maneuver.
                for micro in behavior.micros.copy():
                    if (
                        isinstance(micro, QueenSpreadCreep)
                        or isinstance(micro, UseAbility)
                        and micro.ability == AbilityId.BUILD_CREEPTUMOR_QUEEN
                    ) and self.state.game_loop < self.tumor_retry.get(micro.unit.tag, 0):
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
            if zerg:
                self.queen_manager._queen_role_controller = Roles(self, active)
                self.opening = ReplayOpening(self, active, self.event)
                self.opening.temporary = TemporaryExtractor(
                    self.opening.book.jobs, active.get("excluded")
                )
                intent = objective(active)
                self.combat = ReplayCombat(
                    self.opening,
                    dispatch=dispatch_time(active),
                    prefer_air=intent == "mutalisk",
                    through=(active.get("move") or {}).get("loop"),
                    attack=intent in {"mutalisk", "roach"},
                )
            else:
                self.build_order_runner.set_build_completed()
                self.opening = Production(self, active, self.event)
            self.motion = Movement(self, active, self.event)
            self.clearance = ExpansionClearance(self, active)
            self.evidence.begin(self)

        async def unload_container(self, container_tag, index=0):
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
            # QueenBot normally abandons its build on the first hit to an
            # Overlord. Keep the bounded replay controller alive for a scout hit.
            if zerg and (
                (unit.is_structure and unit.is_ready)
                or (
                    self.opening and not self.opening.end_reason and unit.type_id.name == "OVERLORD"
                )
            ):
                await AresBot.on_unit_took_damage(self, unit, amount_damage_taken)
                return
            await super().on_unit_took_damage(unit, amount_damage_taken)

        async def on_step(self, iteration):
            await super().on_step(iteration)
            self.clearance.update()
            if zerg:
                if self.build_order_runner.build_completed and not self.opening.end_reason:
                    self.opening.finish("interrupted")
                await self.combat.update()
            else:
                await self.opening.run()
                self.register_behavior(Mining(workers_per_gas=self.opening.workers_per_gas))
            await self.motion.update()
            self.evidence.observe(self)

        async def on_end(self, result):
            if self.opening is not None:
                self.event("ended", result=result.name)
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
            bot_pipe.write(stream, sc.Request(**kwargs).SerializeToString())
            reply = sc.Response.FromString(bot_pipe.read(self._ws))
            self._status = Status(reply.status)
            if "data" in kwargs:
                self.transitions = [
                    (a.ability_id, a.link_name, a.button_name)
                    for a in reply.data.abilities
                    if a.link_name
                    in {"MorphBuildingGatewayWarpGateFree", "WorkerStopIdleAbilityVespene"}
                ]
            if not realtime and "data" in kwargs and reply.data.abilities:
                # The installed client can be newer than the worker's enum table.
                metadata = {
                    a.ability_id: [a.link_name, a.button_name, a.remaps_to_ability_id]
                    for a in reply.data.abilities
                    if a.link_name
                }
                (directory / "abilities.json").write_text(json.dumps(metadata), encoding="utf-8")
            if "action" in kwargs:
                for action, code in zip(kwargs["action"].actions, reply.action.result):
                    if code != 1 and action.action_raw.HasField("unit_command"):
                        cmd = action.action_raw.unit_command
                        if bot.opening is not None and (
                            not zerg or (bot.adaptive and not bot.opening.end_reason)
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
                                bot.tumor_retry[tag] = bot.state.game_loop + 48
                        if realtime:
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
    except EOFError:
        return
    except Exception:
        (directory / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
