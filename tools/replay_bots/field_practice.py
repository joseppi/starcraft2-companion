"""Source-only, local human drills. Ordinary Play never imports this selector."""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import QLockFile

from companion.map_depot import MAX_MAP
from companion.opponents.tickets import atomic, bounded, checked, digest, encode
from companion.opponents.tracker import FPS
from companion.play import client, field, queenbot, replay_match, watch
from companion.play.client import RACES, sc
from companion.play.spectate import keep_match
from companion.service import Service
from tools.replay_bots.field_strategy import ROSTER, checked_selection

TIPS = {
    "H02G": ("h02-fixed", "Experimental. Cover both mineral lines and scout the ground follow-up."),
    "H17F": ("h17-fixed", "Scout the first wave. Keep the wall repaired for Roaches."),
    "C06": ("crimson-escort", "Keep repair SCVs behind the ramp. Focus the leading Banelings."),
    "S02": ("solaris-wall", "Protect the natural and keep a retreat path up the ramp."),
    "M01B": ("terran-active-match", "Scout the third base before committing your first move-out."),
    "M03B": ("zerg-active-match", "Track expansion timing and check production after trading."),
    "H02F": ("h02-fixed", "Scout production and get vision before the timing hits."),
    "H31F": ("h31-fixed", "Check for a missing expansion. Keep units at the wall."),
    "H44F": ("h44-match", "Cover the main against drops while holding the natural."),
    "H45F": ("h45-match", "Use scans to check siege positions before moving out."),
    "H46F": ("h46-fixed", "Finish the wall early and rally reinforcements behind it."),
    "M02A": ("protoss-active", "Scout tech before choosing the first push."),
}


def key(row):
    return row["case"] + "-" + row["slot"]


def validate_selection(row, plan):
    checked_selection(row, plan)
    source = Path(__file__).resolve()
    if (
        getattr(sys, "frozen", False)
        or replay_match.active_script().resolve() != source.with_name("player.py")
        or queenbot.active_python().resolve()
        != (source.parents[2] / "local/queenbot/worker/runtime/Scripts/python.exe").resolve()
    ):
        raise ValueError("These drills require the reviewed source worker.")


def options(root, race, approved):
    for row in ROSTER:
        if key(row) not in approved:
            continue
        stem, tip = TIPS[row["case"]]
        plan = json.loads(bounded(root / "plans" / f"{stem}-{row['slot']}.json", 4_000_000))
        validate_selection(row, plan)
        if race is None or race == plan["race"]:
            yield key(row), (row, plan, tip)


class Review:
    def __init__(self, row, folder):
        self.selection = dict(row)
        self.folder = folder
        self.confirmed = False

    def check(self, spec):
        validate_selection(self.selection, spec.plan)
        if (
            spec.human != "Terran"
            or spec.paced
            or spec.opening_only
            or spec.adaptation is not None
            or spec.continuation is not None
        ):
            raise ValueError("Use full real-time Terran practice.")

    def attach(self, human, bot, spec, temp):
        expected = {
            human.player: (sc.Participant, RACES[spec.human]),
            bot.player: (sc.Participant, RACES[spec.plan["race"]]),
        }
        self.status = temp / "status.json"
        self.human = watch._Participant(human, expected, temp)
        self.bot = watch._Participant(bot, expected, temp)
        names = field.kinds(human.request("data", unit_type_id=True))
        self.human.projection.names = names
        self.bot.projection.names = names
        return self.bot

    def verify(self, *, required=False):
        if self.confirmed and not required:
            return
        try:
            status = json.loads(self.status.read_bytes())
        except (FileNotFoundError, PermissionError):
            if required and not self.confirmed:
                raise RuntimeError("Missing opponent confirmation.") from None
            return
        if status.get("field_practice") != self.selection or type(status.get("loop")) is not int:
            raise RuntimeError("Worker did not confirm the selected strategy.")
        if self.confirmed:
            return
        atomic(
            self.folder / "confirmed.json",
            encode(
                {
                    "field_practice": self.selection,
                    "loop": status["loop"],
                    "worker": digest(replay_match.active_script().read_bytes()),
                }
            ),
        )
        self.confirmed = True
        print("Confirmed", key(self.selection), self.selection["strategy"], flush=True)

    def play(self, game, monitor, minutes):
        deadline = time.monotonic() + 70
        while True:
            frame = game.observe()
            self.human.update(frame)
            self.human._sample(frame.observation)
            loop = self.human.loop or 0
            ended = game.status == sc.ended or bool(frame.player_result)
            capped = bool(minutes and loop >= minutes * 60 * FPS)
            self.verify(
                required=ended or capped or (not self.confirmed and time.monotonic() > deadline)
            )
            if ended or capped:
                return watch._save(
                    [self.human, self.bot], self.folder / "drill.SC2Replay", not ended
                )
            if game.status != sc.in_game:
                raise RuntimeError("Practice disconnected.")
            monitor(loop)
            time.sleep(0.10)


def run(home, args, entry):
    row, plan, _ = entry
    validate_selection(row, plan)
    if digest(replay_match.active_script().read_bytes()) != args.worker_sha256:
        raise ValueError("Worker changed. Check the reviewed version again.")
    sha = plan["map_sha256"]
    data = checked(args.root / "maps" / (sha + ".s2ma"), sha, MAX_MAP)
    if not data:
        raise ValueError("Missing or changed local map.")
    spec = replay_match.ReplayMatch(plan, data, use_hotkeys=args.custom_hotkeys)
    folder = home / "drills" / uuid4().hex
    folder.mkdir(parents=True)
    review = Review(row, folder)
    before = client.configuration()
    try:
        with replay_match.session(spec, folder, print, lambda: False, review=review) as (
            game,
            monitor,
        ):
            result = review.play(game, monitor, args.minutes)
    finally:
        if before != client.configuration():
            raise RuntimeError("SC2 settings changed. Check display and hotkeys before restarting.")
    history = Service(home / "library.sqlite").practice_history
    origin = keep_match(history, result.replay, positions=result.positions)
    atomic(
        folder / "result.json",
        encode(
            {
                "origin": origin,
                "winner": result.winner,
                "stopped": result.stopped,
                "seconds": result.seconds,
            }
        ),
    )
    print(
        "Time limit" if result.stopped else {1: "Victory", 2: "Defeat"}.get(result.winner, "Ended"),
        "· Review in Practice History",
    )


def menu(args, home):
    last = ""
    race = args.race
    while True:
        choices = dict(options(args.root, race, args.approved))
        print(
            "\nTerran · real time · normal fog ·",
            f"{args.minutes} min cap" if args.minutes else "play to finish",
        )
        for code, (row, plan, _) in sorted(
            choices.items(), key=lambda pair: pair[1][1]["against"] != "Terran"
        ):
            warning = "  WARNING: different matchup" if plan["against"] != "Terran" else ""
            if row["case"] == "H02G":
                warning += "  EXPERIMENTAL"
            print(
                f"{code:8} {plan['race']:7} {plan['player']:15} {row['strategy']:12} "
                f"{plan['map_name']} (source {plan['race']} vs {plan['against']}){warning}"
            )
        answer = input("Opponent ID · Z/P/T filter · A all · R rematch · Q exit > ").strip().upper()
        if answer == "Q":
            return
        if answer in {"Z", "T", "P", "A"}:
            race = {"Z": "Zerg", "T": "Terran", "P": "Protoss"}.get(answer)
            continue
        code = last if answer == "R" else answer
        if code not in choices:
            print("Choose a listed opponent.")
            continue
        print(choices[code][2])
        if input("Enter to play, anything else to return > ").strip():
            continue
        last = code
        run(home, args, choices[code])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--worker-sha256", required=True)
    parser.add_argument(
        "--approved", nargs="+", choices=[key(row) for row in ROSTER], required=True
    )
    parser.add_argument("--race", choices=("Terran", "Protoss", "Zerg"))
    parser.add_argument("--minutes", type=int, choices=range(61), default=0, metavar="0..60")
    parser.add_argument("--custom-hotkeys", action="store_true")
    args = parser.parse_args()
    home = (args.root.resolve(strict=True).parent / "human-review").resolve()
    if (
        not args.root.is_absolute()
        or args.root.name != "field-run"
        or home != args.root.parent.resolve() / "human-review"
        or Path(os.environ.get("SC2_COMPANION_HOME", "")).resolve() != home
    ):
        parser.error("Use the dedicated human-review profile beside field-run.")
    home.mkdir(exist_ok=True)
    lock = QLockFile(str(home / "instance.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        parser.error("Close the isolated review library before playing.")
    try:
        menu(args, home)
    finally:
        lock.unlock()


if __name__ == "__main__":
    main()
