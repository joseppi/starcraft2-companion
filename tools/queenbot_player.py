"""Private Zerg brain. Only the desktop owns SC2 windows and game connections."""

import asyncio
import json
import os
import sys
from pathlib import Path

STEP = 4  # Ares refreshes the real-time unit cache every four game loops.


def hints(placement, reference, steps, start):
    """Use the verified Game 5 start or its rotation on King Sejong Station."""
    base = (30.5, 135.5)
    if start not in (base, (137.5, 28.5)):
        raise ValueError("Unexpected King Sejong Station start.")

    def rotate(xy):
        return tuple(xy) if start == base else (168 - xy[0], 164 - xy[1])

    structures = reference["structures"]
    natural = rotate(next(s["command_xy"] for s in structures if s["type"] == "Hatchery"))
    kinds = placement.TECH | {"EXTRACTOR"}
    sites = [s for s in structures if s["type"].upper() in kinds]
    orders = [(i, k) for i, (_, k) in enumerate(steps, 1) if k in kinds]
    result = {}
    for (number, kind), site in zip(orders, sites, strict=True):
        if site["type"].upper() != kind:
            raise ValueError("Incompatible QueenBot opening.")
        anchor = start if number in (7, 9) else natural
        result[number] = placement.SiteHint(kind, anchor, rotate(site["command_xy"]))
    if tuple(result) != (7, 9, 49, 54, 55, 74):
        raise ValueError("Unexpected QueenBot placement steps.")
    return result


def main():
    # Keep library prints, including native stdout, out of the protocol.
    output = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    root = Path(sys.prefix).resolve().parent
    folder = Path.cwd()
    os.environ.update(SC2PATH=str(folder / "no-auto-start"), LOGURU_LEVEL="WARNING")
    sys.path[:0] = [str(root), str(Path(__file__).resolve().parents[1])]

    from candidate_roles import OpeningCandidate
    from dark_worker import _expected_steps, _orders
    from s2clientprotocol import sc2api_pb2 as sc
    from sc2.client import Client
    from sc2.data import Status
    from sc2.main import _play_game_ai

    from companion.play import bot_pipe
    from tools import queenbot_placement as placement

    reference = json.loads((root / "replay_sites.json").read_bytes())
    steps = _expected_steps(_orders())
    sites = {
        start: hints(placement, reference, steps, start) for start in ((30.5, 135.5), (137.5, 28.5))
    }

    class Opponent(OpeningCandidate):
        async def on_start(self):
            await super().on_start()
            self.client.game_step = STEP
            self.placement = placement.OpeningPlacement(
                self, sites[tuple(self.start_location)], self.trial.event
            )
            self.placement.install()

    class ZergClient(Client):
        async def _execute(self, **kwargs):
            bot_pipe.write(output, sc.Request(**kwargs).SerializeToString())
            response = sc.Response.FromString(bot_pipe.read(self._ws))
            self._status = Status(response.status)
            return response

        async def _send_debug(self):
            pass

    bot = Opponent(folder, STEP)
    bot.last_game_loop = -STEP  # The first snapshot can arrive on loop 1 or 2.
    if bot.config["UseData"] or bot.config["Debug"] or bot.config["DebugOptions"]["ChatDebug"]:
        raise ValueError("QueenBot requires the private practice configuration.")
    client = ZergClient(sys.stdin.buffer)
    client.raw_affects_selection = False
    client.game_step = STEP
    bot_pipe.write(output, bot_pipe.READY)
    try:
        joined = sc.ResponseJoinGame.FromString(bot_pipe.read(sys.stdin.buffer))
        if not joined.player_id:
            raise ValueError("Missing QueenBot participant.")
        client._player_id = joined.player_id
        client._status = Status.in_game
        asyncio.run(
            _play_game_ai(client, joined.player_id, bot, realtime=True, game_time_limit=None)
        )
        if not bot.diagnostics["started"] or bot.diagnostics["errors"]:
            raise RuntimeError("QueenBot did not initialize correctly.")
    except EOFError:
        # The owner closed this private practice session.
        return


if __name__ == "__main__":
    main()
