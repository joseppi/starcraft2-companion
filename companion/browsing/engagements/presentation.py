"""Readable, player-specific evidence for tickets and the opening inspector."""

from ...model import precise, stamp
from ...opponents.tracker import FPS
from ...planning.catalog import TAGS
from ..intent import (
    PACE,
    REACTIVE,
    STRATEGIES,
    assess,
    balanced_army,
    pulled_workers,
    relevant_upgrades,
)

WORKERS = {"Terran": "SCV", "Zerg": "Drone", "Protoss": "Probe"}
ROLES = {
    "Attack": ("#86e7fc", "#0d3546", "The selected group went forward to engage the opponent."),
    "Defense": ("#c7d9ff", "#102849", "The player fought a substantial force close to home."),
    "Interrupted": ("#ffd9bb", "#50261d", "The opening was interrupted by a costly early all-in."),
    "Harass": ("#78dbff", "#143545", "A confirmed raid with no stronger opening engagement."),
    "Contest": ("#fbda85", "#493726", "Both sides fought away from a clear home advantage."),
}
STYLES = {
    **TAGS,
    "Pressure": ("#7fe6d7", "#0a3540", "An early force sent to pressure the opponent."),
    "Macro": ("#a5e5bb", "#13392d", "The player invested in an expanding economy before contact."),
    "Standard": (
        "#e2d6ff",
        "#352c50",
        "Balanced investment in the economy, production and a flexible army.",
    ),
    "Timing": (
        "#ffd28c",
        "#452b0f",
        "The push lines up with an upgrade, a delayed expansion or a pause in Drone production.",
    ),
    "All-in": ("#ffbaa5", "#54251d", "Heavy army production with little economic follow-up."),
    "Unclear": ("#d5deed", "#29394f", "The replay gives too little evidence of the intended plan."),
    "Interrupted": ROLES["Interrupted"],
    REACTIVE: (
        "#ffd9bb",
        "#50261d",
        "The player committed after a costly defense. The original plan is unclear.",
    ),
}
# The separate practice catalog keeps its existing curated tags.
PRACTICE_FILTERS = tuple(dict.fromkeys((*STRATEGIES, *TAGS)))


def clock(frame):
    # Floor elapsed seconds, avoiding rounding a loop up to the next minute.
    return stamp(frame * 10 // round(FPS * 10))


def exact(frame):
    return precise(round(frame / FPS, 6))


def units(counts):
    return " · ".join(f"{n} × {name}" for name, n in counts)


def workforce(card):
    count = card.engagement.workers
    worker = WORKERS[card.race]
    return f"{count} {worker}{'' if count == 1 else 's'}"


def economy(card, *, compact=False):
    e = card.engagement
    bases = ""
    if e.bases is not None:
        bases = f"{e.bases} {'base' if e.bases == 1 else 'bases'}"
    extra = ""
    if not compact:
        if e.bases == 2 and e.building == 1 and not e.flying:
            extra = "3rd started"
        elif e.building or e.flying:
            extra = " · ".join(
                filter(
                    None,
                    (
                        f"{e.building} building" if e.building else "",
                        f"{e.flying} flying" if e.flying else "",
                    ),
                )
            )
    return "  ·  ".join(filter(None, (bases, extra, workforce(card))))


def title(card, name):
    """Refine generated names only. Reviewed labels and saved edits take precedence."""
    e = card.engagement
    if not e or card.reviewed or card.renamed or not card.name.endswith(" · " + card.player):
        return name
    if card.interrupted:
        return "Interrupted defense"
    v = e.investment
    if (
        card.race == "Terran"
        and v
        and v.third
        and not v.third.abandoned
        and v.third.frame <= e.first
        and (v.terran.before_111 if v.terran else v.third.frame <= 185 * FPS)
    ):
        _, separator, suffix = name.partition(" · ")
        name = "Fast 3 CC" + separator + suffix
    kinds = dict(e.order.counts)
    if card.race == "Zerg" and card.badge == "All-in" and e.bases and not e.building:
        if "Roach" in kinds and "Ravager" in kinds:
            return f"{e.bases} Hatch · Roach–Ravager"
        if kinds.keys() == {"Zergling"}:
            return f"{e.bases} Hatch · Zerglings"
    if (early := e.opener) and early.role == "Drop":
        cargo = dict(early.counts)
        if "Widow Mine" in cargo and "Medivac" in cargo:
            hellion = early.prior and "Hellion" in dict(early.prior.counts)
            text = "Hellion → Mine drop" if hellion else "Mine drop"
            return name.partition(" · ")[0] + " · " + text
    return name


def strategy_evidence(card):
    """Distinguish an inferred plan from the observed encounter and its outcome."""
    plan = assess(card)
    yield f"{plan.style} · {plan.reason}"
    e = card.engagement
    v = e.investment
    if not v:
        return
    if plan.style == REACTIVE:
        hold = v.home_fight
        yield (
            f"{hold.lost} of {hold.workers_before} workers lost at home · "
            f"{exact(hold.start)}–{exact(hold.end)}"
        )
        yield f"Enemy combat units lost nearby · {hold.enemy_fighters_lost}"
        yield f"Workers completed between the raid and the attack order · {hold.workers_completed_after}"
        yield f"Collection rate fell from {hold.income_before:,} to {hold.income_low:,} minerals/min."
        yield "Available from the paired replay and any saved copy."
    if e.encounter == "Attack":
        upgrades = tuple(relevant_upgrades(e))
        before = [f"{name} {exact(f)}" for name, f in upgrades if f <= e.first]
        during = [f"{name} {exact(f)}" for name, f in upgrades if f > e.first]
        if before:
            yield "Upgrades ready for the first order · " + " · ".join(before)
        if during:
            yield "Upgrades completed during the push · " + " · ".join(during)
    base = {"Terran": "Command Center", "Protoss": "Nexus", "Zerg": "Hatchery"}[card.race]
    for number, (rank, site) in enumerate((("Third", v.third), ("Fourth", v.fourth)), 3):
        if site:
            if site.abandoned:
                yield f"{rank} {base} started at {exact(site.frame)} and was lost or cancelled before completion."
                if e.bases and e.bases >= number:
                    yield f"The player had {e.bases} bases at mineral lines by the chosen order."
            else:
                yield f"{rank} {base} started at {exact(site.frame)}."
        elif rank == "Third":
            yield f"No third {base} start recorded through {clock(v.through)}."
    if tech := v.terran:
        counts = "-".join(map(str, tech.counts))
        yield f"Production before third CC · {counts} · First Starport started at {exact(tech.first_starport)}."
        if (
            tech.before_111
            and plan.style == "Macro"
            and balanced_army(e, PACE[card.matchup], card.race)
        ):
            yield "Standard follow-up · The player added a fourth CC and a mixed army while SCV production slowed."
    if card.race == "Terran" and plan.style == "Timing" and not plan.upgrade:
        yield f"Late third CC reference for {card.matchup} · {stamp(PACE[card.matchup].late)}"
    if v.production:
        yield f"Production buildings by the order · {units(v.production)}"
    if m := v.minerals:
        yield (
            f"Army share of new mineral investment · {m.share:.0%} "
            f"({m.army:,} of {m.total:,} minerals, {clock(m.start)}–{clock(m.end)}, including losses)"
        )
    worker = WORKERS[card.race]
    if pulled := pulled_workers(e):
        first = dict(e.first_counts).get(worker, 0)
        earlier = f" · {first} on the first order" if e.first < e.order.frame else ""
        yield f"{worker}s selected for the attack · {pulled} of {e.workers} ({pulled / e.workers:.0%}){earlier}"
    pause = v.drone_pause
    if pause and plan.style in ("Timing", "All-in"):
        end = pause.resumed or v.through
        length = round((end - pause.start) / FPS)
        if pause.resumed:
            yield f"Drone completions paused for {length}s · {exact(pause.start)}–{exact(end)}"
        else:
            yield f"No new Drones for {length}s · {exact(pause.start)} through {exact(end)}"
        if pause.drones_before_contact:
            yield f"Drones completed after the pause and before contact · {pause.drones_before_contact}"
        if pause.reinforcements:
            until = min(end, e.order.frame + round(120 * FPS))
            yield f"Army completed after the order during the Drone pause · {pause.reinforcements} through {exact(until)}"
    if e.last_worker:
        last = f"Last {worker} before the order · {exact(e.last_worker)}"
        next_one = (
            f"next at {exact(v.next_worker)}"
            if v.next_worker
            else f"none since, through {clock(v.through)}"
        )
        yield f"{last} · {next_one}"
    end = min(v.through, e.order.frame + round(60 * FPS))
    if end > e.order.frame:
        after = (
            "in the next minute"
            if end == e.order.frame + round(60 * FPS)
            else f"afterward through {clock(end)}"
        )
        yield f"{worker} completions · {v.recent_workers} in the previous minute · {v.following_workers} {after}"
        if e.order.frame >= 60 * FPS:
            yield (
                f"Army completions · {sum(v.output[:2])} in the previous minute · "
                f"{sum(v.output[2:])} {after}"
            )
    if v.workers_lost_before and (
        plan.style != REACTIVE or v.workers_lost_before != v.home_fight.lost
    ):
        first = f" · first at {exact(v.first_worker_loss)}" if v.first_worker_loss else ""
        yield f"Workers lost in the minute before the order · {v.workers_lost_before}{first}"


def sections(card):
    """Keep the text in the inspector and the ticket's accessible description together."""
    e = card.engagement
    order = e.order
    heading = "Change of plan" if card.badge == REACTIVE else "Likely strategy"
    yield heading, list(strategy_evidence(card))
    if early := e.opener:
        rows = []
        if lead := early.prior:
            rows.append(f"Earlier group {exact(lead.frame)}    {units(lead.counts)}")
        if extra := early.second:
            rows.append(f"Opener · Split drop    {units(early.counts)}")
            for number, (at, trip) in enumerate(
                ((early.load_frame, early.order), (extra.load_frame, extra.order)), 1
            ):
                rows.append(
                    f"Drop {number} · Load order {exact(at)} · Unload {exact(trip.frame)}    {units(trip.counts)}"
                )
            rows.append(
                "Passenger groups are inferred from the load orders and combat at each landing."
            )
        else:
            rows.append(
                f"Opener · {early.role} {exact(early.order.frame)}    {units(early.counts)}"
            )
        if early.load_frame and not early.second:
            rows.append(
                f"{early.load_method} {exact(early.load_frame)} · Unload {exact(early.order.frame)}"
            )
        elif early.role in ("Poke", "Scout"):
            rows.append("The forward route suggests a separate trip. Its purpose is inferred.")
        yield "Earlier action", rows
    rows = [f"First order {exact(e.first)}    {units(e.first_counts)}"]
    if e.first_pending:
        rows.append(f"Still in production at the first order    {units(e.first_pending)}")
        if e.first_complete:
            rows.append(
                f"First fully ready order {exact(e.first_complete)}    {units(e.complete_counts)}"
            )
    rows.append(
        f"Group ready {exact(order.ready)} · Chosen order {exact(order.frame)} · Loop {order.frame}"
    )
    rows.append(f"{order.total} selected    {units(order.counts)}")
    if order.pending and e.first != order.frame:
        rows.append(f"Excluded unfinished units    {units(order.pending)}")
    yield "Army selection", rows
    economy_text = economy(card)
    if e.mules is not None:
        economy_text += f"  ·  {e.mules} active MULE{'s' if e.mules != 1 else ''}"
    rows = [economy_text]
    if e.last_worker and not e.investment:
        rows.append(f"Last {WORKERS[card.race]} completed {exact(e.last_worker)}")
    if e.income is not None:
        rows.append(f"Recent collection rate · {e.income:,} minerals/min")
    if e.army_minerals is not None:
        rows.append(
            f"Minerals invested in the entire army at the last sample · {e.army_minerals:,}"
        )
    yield "Economy at the order", rows
    rows = []
    if e.nearby_sample:
        rows.append(
            f"{e.nearby_units} selected units already near the fight at {exact(e.nearby_sample)}. Combat may have begun earlier."
        )
    if e.first_loss:
        rows.append(f"First local loss {exact(e.first_loss)}")
    if e.involved_loss and e.involved_loss != e.selected_loss:
        rows.append(f"First kill by this selection {exact(e.involved_loss)}")
    if e.selected_loss:
        rows.append(f"First loss from this selection {exact(e.selected_loss)}")
    if (v := e.investment) and v.workers_killed:
        end = min(v.through, order.frame + round(90 * FPS))
        rows.append(
            f"Enemy workers lost from {clock(order.frame)} to {clock(end)} · {v.workers_killed}"
            f"    Killed by this selection · {v.workers_killed_by_group}"
        )
    if e.objective_cancelled:
        at = f" at {exact(e.cancellation)}" if e.cancellation else ""
        rows.append(f"The opponent cancelled a targeted expansion{at}.")
    elif e.cancellation:
        rows.append(
            f"The opponent cancelled a nearby expansion at {exact(e.cancellation)}. The reason is unknown."
        )
    if e.final_fight:
        rows.append("The game ended during this fight. No earlier main push was confirmed.")
    if card.interrupted or (e.final_fight and e.workers_lost and e.workers_before):
        rows.append(f"{e.workers_lost} of {e.workers_before} workers lost in 20 seconds")
    if card.interrupted:
        rows.append(f"Collection rate fell from {e.income_before} to {e.income_low} minerals/min.")
        rows.append("Available in replay details. The player's intended build is unclear.")
    if rows:
        yield "Contact and losses", rows


def describe(card):
    role = card.engagement.encounter
    lines = [f"{role} · {ROLES[role][2]}"]
    lines.extend(line for _, rows in sections(card) for line in rows)
    return "\n".join(lines)
