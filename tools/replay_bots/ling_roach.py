"""Economic Ling openings with a saved Warren and defensive Queen roles."""

from collections import Counter

from companion.opponents.moves import objective


def eligible(plan):
    if plan["race"] != "Zerg" or plan.get("move") or objective(plan) or plan["style"] == "Proxy":
        return False
    counts = Counter()
    for goal in plan["goals"]:
        counts[goal["kind"]] += goal["count"]
    return (
        12 <= counts["ZERGLING"] <= 16
        and counts["HATCHERY"] >= 2
        and counts["QUEEN"] >= 3
        and counts["SPAWNINGPOOL"] > 0
        and counts["ROACHWARREN"] > 0
        and not counts.keys() & {"BANELINGNEST", "SPIRE", "HYDRALISKDEN", "NYDUSNETWORK"}
    )


def defensive_request(ai, key, opening_only=False):
    """Keep Queens home from the outset when the bot is only reproducing the build."""
    requests = ai.combat_manager.queen_bot_requests_dict
    original = requests[key]

    def aggressive(kwargs):
        return False if opening_only or ai.opening.end_reason else original(kwargs)

    requests[key] = aggressive


def army_options(ready, counts):
    if "SPAWNINGPOOL" not in ready:
        return []
    if "ROACHWARREN" not in ready or 3 * counts["ROACH"] >= counts["ZERGLING"]:
        return ["ZERGLING"]
    return ["ROACH", "ZERGLING"]


def keep_queens_home(motion):
    """Ordinary games and scripted Queen pushes retain their own role decisions."""
    return bool(
        getattr(motion, "committed_swarm", None)
        or (getattr(motion, "zerg", False) and getattr(motion, "groups", None))
    )
