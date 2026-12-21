"""Compatibility checks shared by the private trial runner and its worker."""

import json
from hashlib import sha256

from companion.opponents.moves import objective
from tools.replay_bots.committed_swarm import variant
from tools.replay_bots.ling_bane import committed_build
from tools.replay_bots.ling_roach import eligible

ORACLE_GROUND = "Oracle ground"
ORACLE_PLAN = "e090c424e336e007ae6762e321cce28e9c2ce6beefdb57bc3f6e6ba29f8bbe77"


# Private source drills bind the original replay seat to a single immutable opening.
# Slot describes the reference game. A human participant may get a different ID.
ROSTER = (
    {
        "case": "H17F",
        "slot": "1",
        "strategy": "All-in",
        "plan_sha256": "ac2605b826856984ebfc512dc8438b3e24dd226b2f4d4af745fb08c1872d3b05",
    },
    {
        "case": "C06",
        "slot": "2",
        "strategy": "RampEscort",
        "plan_sha256": "98d8f73cf01ab4e51cd6d00785e7f50d8c095ba22dfba2c66f5477ceb3494888",
    },
    {
        "case": "S02",
        "slot": "1",
        "strategy": "NaturalBust",
        "plan_sha256": "a33d06d09e743fb153d63cb3fa6a69f4943af0e449e0aee63e24b3a675b8e2b5",
    },
    {
        "case": "M01B",
        "slot": "1",
        "strategy": "Macro",
        "plan_sha256": "ff79cddb77af2b10cdfa3d45b5284e11e996c9817a084e87b56ef43d26db5a45",
    },
    {
        "case": "M01B",
        "slot": "2",
        "strategy": "Macro",
        "plan_sha256": "7f82689299045d0348c3784309048c0b35358f2c4da092622e01c05cfb1f3d80",
    },
    {
        "case": "M03B",
        "slot": "1",
        "strategy": "Macro",
        "plan_sha256": "7fcce0002be61f1cc53f6412b4bd1d0103a8ff41959e61876300d45aca5980ca",
    },
    {
        "case": "M03B",
        "slot": "2",
        "strategy": "Macro",
        "plan_sha256": "aee71ea9e07df31b3ef98c9420dea11c2166240a44d1bf62213ed0036ef7d78d",
    },
    {
        "case": "H02F",
        "slot": "2",
        "strategy": "Timing",
        "plan_sha256": "aa7158fbf3c9b4b69cb26f973d9443f8f1e580eb6da94794fae5de5bef7e5347",
    },
    {
        "case": "H31F",
        "slot": "1",
        "strategy": "All-in",
        "plan_sha256": "0f134a92c92cd0951d11636c002ae89fd4f3a1dc9577e2f2dcb688524170b085",
    },
    {
        "case": "H44F",
        "slot": "2",
        "strategy": "Standard",
        "plan_sha256": "cd150c23d511375d6e05a94e5df6397f38ce50e894ed9018f0f559ed9fef4777",
    },
    {
        "case": "H45F",
        "slot": "2",
        "strategy": "Standard",
        "plan_sha256": "717593b28848e6a0c1c37496f9a78ac912825a4015bcdaef622de70dc8603b63",
    },
    {
        "case": "H46F",
        "slot": "2",
        "strategy": "All-in",
        "plan_sha256": "4073eef637a161e8f8e9eb46e64ea3fa9324b7a1add94c87441d1c567e0444b0",
    },
    {
        "case": "M02A",
        "slot": "1",
        "strategy": "Macro",
        "plan_sha256": "f65fd793c3ef98dcfb9296bb03465e8c415d09fdf7ade93883c909303318e0f0",
    },
    {
        "case": "H02G",
        "slot": "1",
        "strategy": "OracleGround",
        "plan_sha256": "c5691f7485537ca4a15fa859311a143efed4bc327446279d846b02444089df61",
    },
)


def checked_selection(row, plan):
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if row not in ROSTER or row["plan_sha256"] != sha256(encoded).hexdigest():
        raise ValueError("Unreviewed field opponent or changed plan.")
    return row["strategy"]


def reviewed_oracle(plan):
    """Pin only the reviewed input. This is separate from the opening classification."""
    encoded = json.dumps(plan, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(b"oracle-ground-v1:" + encoded).hexdigest() == ORACLE_PLAN


def inland_third(plan):
    """Only an unscripted transfer is eligible. The actual hall must still be inland."""
    halls = [g for g in plan["goals"] if g["kind"] == "COMMANDCENTER"]
    return len(halls) == 2 and all(g.get("op", "build") == "build" for g in halls)


def compatible(plan, strategy):
    """A strategy is supplied separately. A recorded move alone cannot select one."""
    intent = objective(plan)
    if committed_build(plan) or plan["style"] == "Proxy":
        return False
    if strategy in ("Macro", "Standard"):
        return intent in (None, "hellions", "gateway")
    race = plan["race"]
    if race == "Zerg":
        if strategy == "All-in":
            return variant(plan) is not None
        return strategy == "Pressure" and eligible(plan)
    kinds = {g["kind"] for g in plan["goals"]}
    if race == "Terran" and not intent and {"BARRACKS", "FACTORY"} <= kinds:
        if strategy == "Timing":
            return {"BARRACKSTECHLAB", "STARPORT"} <= kinds
        return strategy == "Pressure" and ({"MEDIVAC", "SIEGETANK"} <= kinds or inland_third(plan))
    if race != "Protoss":
        return False
    if strategy == ORACLE_GROUND:
        return intent == "oracle" and reviewed_oracle(plan)
    if strategy == "Timing":
        return intent == "gateway" and {"GATEWAY", "ROBOTICSFACILITY"} <= kinds
    if strategy == "Pressure":
        return intent == "blink" and "STALKER" in kinds
    return (
        strategy == "All-in"
        and intent == "immortal"
        and "NEXUS" not in kinds
        and {"WARPPRISM", "ADEPT"} <= kinds
        and (plan.get("move") or {}).get("payload") == {"kind": "ADEPT", "count": 2}
    )
