"""Score observed products against the plan, with SC2's recorded tracker as witness."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from math import dist
from pathlib import Path
from types import SimpleNamespace

import mpyq
from sc2reader.readers import TrackerEventsReader

from companion.opponents.moves import OUTGOING, gateway_size, hellion_size
from companion.opponents.rules import RESEARCH, facing, forward_structure
from companion.opponents.tickets import digest, encode, validate
from companion.opponents.tracker import ARMY, BASES, FPS, standard_economy, structure_kind
from companion.producer_replay import birth
from tools.queenbot_combat import WINDOW
from tools.queenbot_replay import FOUNDATIONS
from tools.queenbot_replay import RESEARCH as Z_RESEARCH


def load(path):
    return json.loads(Path(path).read_bytes())


def seconds(loop):
    return round(loop / FPS, 2)


def paired_inputs(folder, game):
    """Verify both plans even when scoring only one side or an idle opponent."""
    plans = [load(folder / str(slot) / "plan.json") for slot in (1, 2)]
    if [digest(encode(p)) for p in plans] != game.get("plans"):
        raise ValueError("Missing or changed pre-match inputs.")
    for i, plan in enumerate(plans):
        validate(plan)
        if (
            plan.get("custom")
            or plan["map_sha256"] != game["map_sha256"]
            or plan["against"] != plans[1 - i]["race"]
        ):
            raise ValueError("Expected replay inputs from the recorded map and matchup.")
    return plans


def recording(here, report, *, peer=False):
    path = here / ("peer.SC2Replay" if peer else "trial.SC2Replay")
    data = path.read_bytes()
    if sha256(data).hexdigest() != report.get("peer" if peer else "recording"):
        raise ValueError("Recording checksum changed.")
    archive = mpyq.MPQArchive(str(path), listfile=False)
    if sum(b.size for b in archive.block_table) > 128 * 1024 * 1024:
        raise ValueError("Unexpected replay size.")
    reader = TrackerEventsReader()
    reader.EVENT_DISPATCH[1] = birth
    return reader(
        archive.read_file("replay.tracker.events"), SimpleNamespace(build=report["build"])
    )


def producers(tracker, pid):
    """Real creator tags for queue diagnostics. Warp-ins and morphs are separate."""
    return {
        (e.unit_id, e.unit_type_name.upper()): (e.frame, e.producer_id)
        for e in tracker
        if e.name == "UnitBornEvent"
        and e.frame
        and e.control_pid == pid
        and getattr(e, "producer_id", None)
    }


def queue_check(events, goals, births, other, step):
    """Check assignments of identical products without changing their observed counts."""
    actors = {}
    compared = 0
    unknown, differences = [], []
    for event in events:
        index = event.get("step")
        kind = event["event"]
        if not index or kind not in {"issued", "retry", "product"}:
            continue
        if goals[index - 1].get("op") != "train":
            continue
        if kind == "issued":
            actors[index] = event.get("actor")
        elif kind == "retry":
            actors.pop(index, None)
        else:
            actor = actors.get(index)
            key = event["tag"] & 0xFFFFFFFF, event["kind"]
            actual = births.get(key)
            if (
                not actor
                or not actual
                or other.get(key) != actual
                or not 0 <= event["loop"] - actual[0] <= step + 2
            ):
                unknown.append(index)
                continue
            compared += 1
            if actor & 0xFFFFFFFF != actual[1]:
                differences.append(index)
    return {"compared": compared, "unknown": unknown, "different_producer": differences}


def history(tracker, pid, race):
    owners = {}
    types = {}
    first = defaultdict(set)
    completed = defaultdict(list)
    research = {}
    losses = []
    kills = []
    for e in tracker:
        tag = getattr(e, "unit_id", None)
        kind = structure_kind(getattr(e, "unit_type_name", "").upper())
        if e.name in ("UnitBornEvent", "UnitInitEvent"):
            # Sentry hallucinations look like births in the tracker. They must
            # never prove a production step, a later reinforcement or a kill.
            if types.get(getattr(e, "producer_id", None)) == "SENTRY":
                continue
            owners[tag] = e.control_pid
            types[tag] = kind
            if owners[tag] == pid and e.name == "UnitBornEvent":
                if e.frame:
                    completed[(kind, tag)].append(e.frame)
                else:
                    first[kind].add(tag)
        elif e.name == "UnitDoneEvent" and owners.get(tag) == pid:
            completed[(types[tag], tag)].append(e.frame)
        elif e.name == "UnitTypeChangeEvent":
            types[tag] = kind
            if owners.get(tag) == pid:
                completed[(kind, tag)].append(e.frame)
        elif e.name == "UpgradeCompleteEvent" and e.pid == pid and e.frame:
            research[e.upgrade_type_name.upper()] = e.frame
        elif (
            e.name == "UnitDiedEvent"
            and e.killer_pid in {1, 2}
            and owners.get(tag) in {1, 2}
            and e.killer_pid != owners[tag]
        ):
            side = kills if e.killer_pid == pid else losses
            side.append(
                {
                    "loop": e.frame,
                    "kind": types[tag],
                    "tag": tag,
                    "by": types.get(e.killing_unit_id),
                    "actor": e.killing_unit_id,
                    "site": e.location,
                }
            )
    if not standard_economy(race, first):
        raise ValueError("Unverified starting economy in the saved game.")
    return completed, research, kills, losses


def construction(tracker, pid, until):
    """Keep actual tracker tiles so a claimed site must agree with the recording."""
    return {
        e.unit_id: (e.frame, structure_kind(e.unit_type_name.upper()), tuple(e.location[:2]))
        for e in tracker
        if e.frame <= until and e.name == "UnitInitEvent" and e.control_pid == pid
    }


def recorded_site(observed, kind, tracker_sites, step):
    # SC2 records integer tiles, while observations retain sub-tile coordinates.
    found = tracker_sites.get(observed["tag"] & 0xFFFFFFFF)
    if not found:
        return False
    loop, actual, tile = found
    return (
        kind == actual
        and 0 <= observed["loop"] - loop <= step + 2
        and tuple(int(v) for v in observed["site"]) == tile
    )


def signature(plan, targets):
    """Use the defining launch technology, group or economic site as the timing anchor."""
    style = plan["style"]
    if style == "Proxy":
        facing_map = {"origin": plan["spawn"], "other": plan["enemy_start"]}
        for i, goal in enumerate(targets, 1):
            if forward_structure(goal, facing_map):
                return i, "start"
        raise ValueError("The chosen proxy has no forward production structure.")
    if style == "Eco":
        expansions = [
            i
            for i, g in enumerate(targets, 1)
            if g["kind"] in BASES and g.get("op", "build") == "build"
        ]
        if len(expansions) < 2:
            raise ValueError("A fast third needs two new bases.")
        return expansions[1], "start"
    if style == "Pressure" and plan["race"] == "Terran":
        batch = sorted((g["end"], i) for i, g in enumerate(targets, 1) if g["kind"] == "HELLION")
        if len(batch) >= 3:
            return batch[hellion_size(plan) - 1][1], "end"
    if style == "Standard":
        keys = {
            "Terran": {"SIEGETANK", "STARPORT", "RAVEN", "VIKINGFIGHTER", "FACTORY"},
            "Protoss": {"STALKER", "NEXUS", "ADEPT", "PHOENIX", "IMMORTAL", "OBSERVER"},
            "Zerg": {"QUEEN", "HATCHERY"},
        }[plan["race"]]
    else:
        keys = {
            "Terran": {
                "Harass": {"WIDOWMINE", "MEDIVAC", "BANSHEE"},
                "Pressure": {"HELLION", "MARINE"},
                "Timing": {"STIMPACK", "MEDIVAC"},
            },
            "Protoss": {
                "Harass": {"ORACLE", "ADEPT"},
                "Pressure": {"STALKER", "ADEPT", "ZEALOT"},
                "Timing": {"BLINKTECH", "IMMORTAL"},
            },
            "Zerg": {
                "Harass": {"MUTALISK"},
                "Pressure": {"ROACH", "RAVAGER"},
                "Timing": {"BANELING", "ZERGLINGMOVEMENTSPEED"},
            },
        }[plan["race"]][style]
    matches = [(g["end"], i) for i, g in enumerate(targets, 1) if g["kind"] in keys]
    if not matches:
        matches = [(g["end"], i) for i, g in enumerate(targets, 1) if g["kind"] in ARMY]
    return (max(matches)[1] if matches else len(targets)), "end"


def economy_sites(tracker, pid):
    """Track sites for scoring only, after the match. Include bases under construction."""
    sites = {}
    for e in tracker:
        if e.name in {"UnitInitEvent", "UnitBornEvent"} and e.control_pid == pid:
            if e.unit_type_name.upper() in BASES:
                sites[e.unit_id] = [e.frame, float("inf"), e.location]
        elif (
            e.name in {"UnitDiedEvent", "UnitTypeChangeEvent"}
            and e.unit_id in sites
            and (e.name == "UnitDiedEvent" or e.unit_type_name.upper().endswith("FLYING"))
        ):
            sites[e.unit_id][1] = min(sites[e.unit_id][1], e.frame)
    return tuple(sites.values())


def operation(events, plan, kills, enemy_bases=()):
    if plan["style"] in {"Proxy", "Eco", "Standard"}:
        # The placement or development itself is the objective here. assess()
        # checks its site and the recorded completion, even for macro openers.
        return {
            "action": "placement" if plan["style"] != "Standard" else "development",
            "passed": True,
        }
    wave = next((x for x in events if x["event"] == "wave"), None)
    if not wave:
        return {"action": "none", "passed": False}
    group = set(wave["tags"])
    cutoff = wave["loop"] + WINDOW
    mode = wave.get("intent") or ("mutalisk" if wave.get("raid") else "roach")
    payload = (plan.get("move") or {}).get("payload")
    dispatch = wave["loop"]
    effects = Counter()
    casts = []
    for event in events:
        if not wave["loop"] <= event["loop"] < cutoff:
            continue
        if (
            event["event"] == "cargo" and (mode == "drop" or payload) and event["tag"] in group
        ) or (event["event"] == "wave_phase" and event["phase"] in {"push", "raid"}):
            dispatch = event["loop"]
        if event["event"] == "bile" and event["actor"] in group:
            casts.append((event["loop"], event["at"]))
        if event["event"] != "effect":
            continue
        if event.get("tag") in group or (
            event["kind"] == "bile"
            and any(0 <= event["loop"] - at <= 64 and dist(xy, event["xy"]) < 1 for at, xy in casts)
        ):
            effects[event["kind"]] += 1
    distance = dist(plan["other"], plan["origin"])
    closest = distance
    crossed = set()
    contact = set()
    cargo_tags = set()
    arriving_ships = set()
    delivered = set()
    burrowed = False
    first_cross = None
    for sample in events:
        if sample["event"] != "positions" or not wave["loop"] <= sample["loop"] < cutoff:
            continue
        for tag, k, x, y, hp, cooldown, cargo in sample["units"]:
            if tag not in group:
                continue
            remaining = dist((x, y), plan["enemy_start"])
            closest = min(closest, remaining)
            if remaining < distance * 0.52:
                if first_cross is None:
                    first_cross = seconds(sample["loop"])
                crossed.add(tag)
            if cooldown > 0 and remaining < distance * 0.6:
                contact.add(tag)
            # Empty transports crossing with the infantry walking behind
            # them cannot satisfy a recorded two-Medivac delivery.
            if (
                k in {"MEDIVAC", "WARPPRISM"}
                and (mode != "bio" or remaining < distance * 0.52)
                and cargo
                and (aboard := group.intersection(cargo))
            ):
                arriving_ships.add(tag)
                cargo_tags.update(aboard)
            reach = distance * 0.48 if mode == "bio" else 21
            if payload and k == payload["kind"] and tag in cargo_tags and remaining < reach:
                delivered.add(tag)
            if k == "WIDOWMINEBURROWED" and tag in cargo_tags and remaining < 20:
                burrowed = True
    actors = {tag & 0xFFFFFFFF for tag in group}
    strikes = [k for k in kills if k["actor"] in actors and wave["loop"] <= k["loop"] < cutoff]
    hits = len(strikes)
    workers = sum(
        k["kind"] in {"SCV", "PROBE", "DRONE"}
        and any(
            start <= k["loop"] <= end and dist(k["site"], xy) <= 12
            for start, end, xy in enemy_bases
        )
        for k in strikes
    )
    if mode == "drop":
        success = burrowed
    elif payload:
        success = len(delivered) == payload["count"]
        if mode == "bio":
            success = success and len(arriving_ships) == 2
    elif mode in ("oracle", "banshee", "mutalisk"):
        # A confirmed worker kill at a natural or third is a raid, too. A
        # kill after handoff by a unit doing ordinary defense cannot count.
        success = bool(crossed) and bool(workers or (closest < 16 and (contact or hits)))
    else:
        success = len(crossed) >= max(1, (len(group) + 1) // 2) and bool(
            closest < distance / 3 or contact or hits
        )
    if plan.get("move"):
        expected = {g["kind"] for g in plan["goals"]}
        if mode == "bio" and "STIMPACK" in expected:
            success = success and bool(effects["stim"])
        if mode == "blink":
            success = success and bool(effects["blink"])
        if mode == "roach" and "RAVAGER" in expected:
            success = success and bool(effects["bile"])
    return {
        "action": mode,
        "passed": success,
        "started": seconds(dispatch if plan.get("move") else wave["loop"]),
        "grouped": seconds(wave["loop"]),
        "effects": dict(effects),
        "group": len(group),
        "crossed": len(crossed),
        "nearest": round(closest, 1),
        "contact": len(contact),
        "kills": hits,
        "workers": workers,
        "loaded": bool(cargo_tags),
        "transports": len(arriving_ships),
        "delivered": len(delivered),
        "burrowed": burrowed,
        "first_cross": first_cross,
    }


def launch_reference(plan, move, default):
    """Keep the timing of the first squad separate from the last reinforcement."""
    if reference := plan.get("move"):
        return reference["loop"]
    if move["action"] == "gateway":
        # Computer players can lack selection and movement commands. The
        # controller then launches as soon as the first group is available.
        count = gateway_size(plan)
        if count:
            batch = sorted(g["end"] for g in plan["goals"] if g["kind"] in OUTGOING["gateway"][0])
            return batch[count - 1]
    return default


def disrupted(events, losses, targets, missing, end, move, sustained, reference=None):
    """A lost tumor or a distant scout alone cannot explain a stalled attack."""
    if not losses:
        return False
    wave = next((e for e in events if e["event"] == "wave"), {})
    group = {tag & 0xFFFFFFFF for tag in wave.get("tags", ())}
    if not wave and not move["passed"] and reference:
        # A defender can die before the recording's departure time. Require
        # evidence that every produced member of the planned group was lost.
        kinds = OUTGOING[reference["intent"]][0]
        troops = {
            e["tag"] & 0xFFFFFFFF
            for e in events
            if e["event"] == "product" and e["kind"] in kinds and e.get("tag")
        }
        if troops and troops <= {
            item["tag"] for item in losses if item["loop"] <= reference["loop"]
        }:
            return True
    assigned = {
        e[key] & 0xFFFFFFFF
        for e in events
        if e["event"] in {"depart", "issued", "foundation"} and e.get("step") in missing
        for key in ("actor", "tag")
        if e.get(key)
    }
    facilities = BASES | {
        g["kind"] for g in targets if g.get("op") == "build" or g["kind"] in FOUNDATIONS
    }
    workers = {"PROBE", "SCV", "DRONE"}
    for loss in losses:
        if not move["passed"] and loss["tag"] in group and loss["loop"] >= wave["loop"]:
            return True
        if (
            missing
            and loss["loop"] <= end
            and (loss["tag"] in assigned or loss["kind"] in facilities)
        ):
            return True
        if not sustained and loss["kind"] in BASES:
            return True
    return (
        bool(missing or not sustained)
        and sum(loss["kind"] in workers and loss["loop"] <= end for loss in losses) >= 3
    )


def assess(here, number):
    here = Path(here)
    report = load(here / "result.json")
    folder = here / str(number)
    plan = load(folder / "plan.json")
    status = load(folder / "status.json") if (folder / "status.json").exists() else {}
    result = {
        "pair": report["pair"],
        "attempt": report["attempt"],
        "slot": number,
        "source": plan["replay_sha256"],
        "pid": plan["pid"],
        "race": plan["race"],
        "against": plan["against"],
        "player": plan["player"],
        "style": plan["style"],
        "opening": plan.get("name"),
        "map": plan["map_name"],
        "total": len(plan["goals"]),
        "completed": status.get("completed", 0),
        "status": "Failed",
        "reason": status.get("reason"),
        "passive": report["passive"],
    }
    if report["passive"] == number:
        return None
    if "plans" in report and digest(encode(plan)) != report["plans"][number - 1]:
        raise ValueError("The opening changed after this trial.")
    if plan["map_sha256"] != report["map_sha256"] or not report["normal_fog"]:
        raise ValueError("Recording settings do not match this ticket.")
    if report["stage"] != "Complete" or not report["unchanged"] or not report["clients_exited"]:
        reason = report.get("trial_error") or report.get("error", "Incomplete match")
        if (folder / "error.txt").exists():
            reason = (folder / "error.txt").read_text(encoding="utf-8")
        result["issues"] = [reason.strip().splitlines()[-1]]
        return result
    events = [
        json.loads(line)
        for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    initial = next((e for e in events if e["event"] == "initial"), None)
    if initial is None:
        raise ValueError("Missing initial player observation.")
    pid = initial["player"]
    if (
        pid != report["participants"][number - 1]
        or initial["race"] != plan["race"]
        or initial["against"] != plan["against"]
    ):
        raise ValueError("Participant does not match the ticket.")
    tracker = recording(here, report)
    completed, upgrades, kills, losses = history(tracker, pid, plan["race"])
    history(tracker, report["participants"][2 - number], plan["against"])
    peer = ()
    if report.get("peer"):
        peer = recording(here, report, peer=True)
        # Clients can save on adjacent frames. Their shared history must agree.
        until = min(report["loops"]) - report["step"] - 2
        for owner, race in (
            (pid, plan["race"]),
            (report["participants"][2 - number], plan["against"]),
        ):
            left = history((e for e in tracker if e.frame <= until), owner, race)
            right = history((e for e in peer if e.frame <= until), owner, race)
            if left != right or construction(tracker, owner, until) != construction(
                peer, owner, until
            ):
                result["issues"] = ["Client recordings disagree"]
                return result
    tracker_sites = construction(tracker, pid, report["last"])
    spawn = initial["spawn"]
    plan["spawn"] = spawn
    plan["enemy_start"] = plan["other"] if tuple(spawn) == tuple(plan["origin"]) else plan["origin"]
    if tuple(spawn) not in (tuple(plan["origin"]), tuple(plan["other"])):
        raise ValueError("Unknown starting position.")
    targets = facing(plan, spawn)
    result["queues"] = queue_check(
        events, targets, producers(tracker, pid), producers(peer, pid), report["step"]
    )
    products = defaultdict(list)
    foundations = {}
    landings = {}
    for e in events:
        if e["event"] == "product" and e["step"]:
            products[e["step"]].append(e)
        if e["event"] == "foundation" and e["step"]:
            foundations[e["step"]] = e
        if e["event"] == "landing":
            landings[e["step"]] = e
    handoff = next((e for e in events if e["event"] == "handoff"), {})
    end = handoff.get("loop", report["last"])
    anchor, edge = signature(plan, targets)
    sites = []
    pads = []
    warps = []
    missing = []
    details = []
    used = set()
    timing = None
    for i, goal in enumerate(targets, 1):
        kind = goal["kind"]
        op = goal.get("op")
        valid = []
        for p in products[i]:
            tag = p["tag"] & 0xFFFFFFFF
            if kind in RESEARCH or kind in Z_RESEARCH:
                candidates = [upgrades[kind]] if kind in upgrades else []
            else:
                candidates = completed.get((kind, tag), [])
            proof = next((t for t in candidates if abs(t - p["loop"]) <= report["step"] + 2), None)
            key = (kind, tag, proof)
            if proof is not None and key not in used and p["kind"] == kind:
                valid.append(p)
                used.add(key)
        ok = len(valid) == goal["count"]
        if not ok:
            missing.append(i)
        rec = {"step": i, "kind": kind, "end": seconds(goal["end"]), "confirmed": ok}
        if valid:
            rec.update(
                actual=seconds(valid[-1]["loop"]), delta=seconds(valid[-1]["loop"] - goal["end"])
            )
        if op == "build" or (op is None and kind in FOUNDATIONS):
            f = foundations.get(i)
            placed = bool(
                f
                and ok
                and f["tag"] == valid[-1]["tag"]
                and recorded_site(f, kind, tracker_sites, report["step"])
            )
            site = {
                "step": i,
                "kind": kind,
                "expected": goal["site"],
                "placed": placed,
                "start": goal["start"],
            }
            if placed:
                site.update(
                    xy=f["site"],
                    offset=round(dist(goal["site"], f["site"]), 3),
                    loop=f["loop"],
                    delta=seconds(f["loop"] - goal["start"]),
                )
            sites.append(site)
        elif op in {"addon", "land", "warp"}:
            f = landings.get(i) if op == "land" else foundations.get(i)
            placed = bool(
                f
                and ok
                and f["tag"] == valid[-1]["tag"]
                and (op == "land" or recorded_site(f, kind, tracker_sites, report["step"]))
            )
            x, y = goal["site"]
            expected = (x + 2.5, y - 0.5) if op == "addon" else (x, y)
            pad = {"step": i, "kind": kind, "op": op, "expected": expected, "placed": placed}
            if placed:
                pad.update(xy=f["site"], offset=round(dist(expected, f["site"]), 3))
                if op == "addon":
                    pad.update(
                        start=goal["start"],
                        loop=f["loop"],
                        delta=seconds(f["loop"] - goal["start"]),
                    )
            (warps if op == "warp" else pads).append(pad)
        if i == anchor:
            witness = foundations.get(i) if edge == "start" else valid[-1] if valid else None
            if witness:
                timing = seconds(witness["loop"] - goal[edge])
        details.append(rec)
    out_of_order = []
    construction_order = sorted(
        sites + [p for p in pads if p["op"] == "addon"], key=lambda s: s["step"]
    )
    for pos, left in enumerate(construction_order):
        for right in construction_order[pos + 1 :]:
            if left["placed"] and right["placed"] and left["loop"] > right["loop"]:
                out_of_order.append(
                    [left["step"], right["step"], seconds(right["start"] - left["start"])]
                )
    after = [
        (k, min(times))
        for (k, _), times in completed.items()
        if k in ARMY | {"SCV", "PROBE", "DRONE", "OVERLORD"} and min(times) > end
    ]
    follow = Counter(k for k, _ in after)
    sustained = Counter(k for k, t in after if t > end + 30 * FPS)
    move = operation(
        events, plan, kills, economy_sites(tracker, report["participants"][2 - number])
    )
    if "started" in move:
        reference = plan.get("move")
        benchmark = launch_reference(plan, move, targets[anchor - 1][edge])
        move["compared_to"] = "replay order" if reference else "readiness"
        move["reference"] = seconds(benchmark)
        move["launch_delta"] = round(move["started"] - benchmark / FPS, 2)
        if reference and reference["intent"] != move["action"]:
            move["passed"] = False
    else:
        move["passed"] = move["passed"] and anchor not in missing and timing is not None
    issues = []
    if missing or handoff.get("reason") != "complete":
        issues.append("Incomplete production")
    if any(not s["placed"] or s["offset"] > 3 for s in sites):
        issues.append("Placement")
    if any(not s["placed"] or s["offset"] > 3 for s in pads):
        issues.append("Add-on or landing")
    if any(not s["placed"] or s["offset"] > 3 for s in warps):
        issues.append("Warp-in placement")
    if any(gap > 3 for _, _, gap in out_of_order):
        issues.append("Construction order")
    if timing is None or abs(timing) > 30 or abs(move.get("launch_delta", 0)) > 30:
        issues.append("Defining timing")
    if not move["passed"]:
        issues.append("First move")
    interrupted = disrupted(
        events, losses, targets, missing, end, move, sustained, plan.get("move")
    )
    if not sustained:
        if not issues and report.get("finished") and min(report["loops"]) <= end + 30 * FPS:
            issues.append("Match ended before follow-up check")
            interrupted = True
        else:
            issues.append("No observed follow-up")
    result.update(
        status=("Disrupted" if interrupted else "Failed") if issues else "Passed",
        issues=issues,
        missing=missing,
        sites=sites,
        pads=pads,
        warps=warps,
        order_changes=out_of_order,
        exact=sum(s.get("offset") == 0 for s in sites),
        confirmed=len(targets) - len(missing),
        signature=targets[anchor - 1]["kind"],
        timing=timing,
        move=move,
        follow=dict(follow),
        sustained=dict(sustained),
        kills=kills,
        losses=losses,
        goals=details,
        spawn=spawn,
        handoff=seconds(end) if handoff else None,
        landings=list(landings.values()),
        rejections=dict(Counter(e["ability"] for e in events if e["event"] == "rejection")),
    )
    return result
