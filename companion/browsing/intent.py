"""Infer a build plan from investments. Keep the actual order and fight independent."""

from dataclasses import dataclass

from ..opponents.tracker import FPS
from ..replay_timeline import WORKERS
from .engagements.evidence import FIGHTERS

STRATEGIES = ("Macro", "Standard", "Timing", "Pressure", "All-in", "Unclear")
REACTIVE = "Reactive all-in"
OPENERS = ("Drop", "Harass", "Poke", "Scout", "No opener")
FORWARD = {"Attack", "Pressure", "All-in"}


@dataclass(frozen=True)
class Pace:
    early: int
    late: int
    workers_at_five: int
    workers_at_seven: int

    def workforce(self, frame):
        elapsed = min(120, max(0, frame / FPS - 300))
        return round(
            self.workers_at_five + (self.workers_at_seven - self.workers_at_five) * elapsed / 120
        )


# Fixed, rounded reference points from verified starts. Use the early and late
# quartiles of third starts (fourth for Zerg) and typical workers around 5/7 min.
# They are context, never a strategy by themselves. Adding a replay must not
# silently change the label of an existing opening.
PACE = {
    "TvP": Pace(329, 401, 37, 49),
    "TvT": Pace(264, 327, 35, 52),
    "TvZ": Pace(158, 188, 41, 61),
    "PvT": Pace(252, 328, 42, 55),
    "PvP": Pace(300, 396, 32, 48),
    "PvZ": Pace(226, 251, 46, 63),
    "ZvT": Pace(311, 378, 41, 67),
    "ZvP": Pace(311, 370, 43, 66),
    "ZvZ": Pace(397, 499, 41, 60),
}

# The selected force has to benefit. Ordinary production tech such as Warp
# Gate and an upgrade to an unrelated unit are not timing evidence.
BIO = {"Marine", "Marauder"}
GATEWAY = {"Stalker", "Zealot", "Adept", "Sentry", "Archon", "Dark Templar"}
AFFECTS = {
    "Stimpack": BIO,
    "Combat Shield": {"Marine"},
    "Concussive Shells": {"Marauder"},
    "Infernal Pre-Igniter": {"Hellion", "Hellbat"},
    "Cloaking Field": {"Banshee"},
    "Blink": {"Stalker"},
    "Charge": {"Zealot"},
    "Resonating Glaives": {"Adept"},
    "Extended Thermal Lance": {"Colossus"},
    "Metabolic Boost": {"Zergling"},
    "Glial Reconstitution": {"Roach"},
    "Centrifugal Hooks": {"Baneling"},
    "Muscular Augments": {"Hydralisk"},
    "Grooved Spines": {"Hydralisk"},
    "Infantry Weapons": BIO | {"Ghost", "Reaper"},
    "Infantry Armor": BIO | {"Ghost", "Reaper"},
    "Vehicle Weapons": {"Hellion", "Hellbat", "Cyclone", "Siege Tank", "Thor"},
    "Protoss Air Weapons": {"Void Ray", "Phoenix", "Carrier", "Tempest"},
    "Zerg Flyer Weapons": {"Mutalisk", "Corruptor", "Brood Lord"},
    "Protoss Ground Weapons": GATEWAY | {"Immortal", "Colossus"},
    "Zerg Melee Weapons": {"Zergling", "Baneling", "Ultralisk"},
    "Zerg Missile Weapons": {"Roach", "Hydralisk", "Ravager", "Lurker"},
}


@dataclass(frozen=True)
class Plan:
    style: str
    reason: str
    upgrade: tuple[str, int] | None = None


def disrupted(e):
    """Do not treat a collapse of the worker line as a voluntary economic cut."""
    v = e.investment
    lost = v.workers_lost_before
    if lost < 4:
        return False
    # Losses that start well into an existing worker pause did not cause it.
    if e.last_worker and v.first_worker_loss and v.first_worker_loss - e.last_worker >= 20 * FPS:
        return False
    return 3 * lost >= e.workers or lost > v.recent_workers


def pulled_workers(e):
    """Count a substantial worker contingent on a forward order, excluding repair escorts."""
    if e.role not in FORWARD or not e.workers:
        return 0
    count = sum(n for kind, n in e.order.counts if kind in WORKERS)
    return count if count >= 8 and 4 * count >= e.workers else 0


def reactive_all_in(e):
    """Distinguish a counterattack after an economic shock from a planned worker cut."""
    v = e.investment
    if not v or not (hold := v.home_fight) or e.role not in FORWARD:
        return False
    if (
        not e.involved_loss
        or hold.end >= e.order.frame
        or not e.last_worker
        or e.last_worker + 20 * FPS <= hold.start
        or e.last_worker > hold.end + 30 * FPS
        or 2 * hold.workers_completed_after >= hold.lost
        or not hold.enemy_fighters_lost
        or hold.earlier_pull
        or e.building
        or e.flying
        or v.following_workers
        # A long cut before departure still counts if the game ends in the fight.
        or v.through - e.last_worker < 45 * FPS
        or v.through - e.order.frame < 25 * FPS
        or v.army_share < 0.75
        or not v.minerals
        or v.minerals.share < 0.60
    ):
        return False
    # The first order can precede the raid. Only a new commitment of workers
    # then supports a change of plan. Otherwise require a major loss of income
    # and workers before even the first order of the counterattack.
    if 5 * hold.income_low > 3 * hold.income_before:
        return False
    if any(
        site and e.order.frame < site.frame <= e.order.frame + 45 * FPS
        for site in (v.second, v.third, v.fourth)
    ):
        return False
    if pulled_workers(e):
        first_workers = sum(n for kind, n in e.first_counts if kind in WORKERS)
        if (
            e.first <= hold.start
            and first_workers >= 8
            and 4 * first_workers >= hold.workers_before
        ):
            return False
        return 8 * hold.lost >= hold.workers_before
    return e.first > hold.end and 4 * hold.lost >= hold.workers_before


def worker_commitment(e):
    # A worker pull is a direct risk to production even if the player keeps
    # a few workers queued. Require contact, the main army and military spending.
    v = e.investment
    return bool(
        pulled_workers(e)
        and e.involved_loss
        and not e.building
        and not disrupted(e)
        and v.army_share >= 0.75
        and v.minerals
        and v.minerals.share >= 0.60
    )


def production_target(e, race):
    """Minimum facilities and two-minute output for this size of economy."""
    small = e.bases == 1 or e.workers < 32
    if race == "Zerg":
        # Larvae make the observed army output more useful than a hatch count.
        return 0, 18 if small else 26
    if race == "Terran":
        return (3, 12) if small else (5, 20)
    return (3, 8) if small else (7, 16)


def limited_economy(e, race):
    """Require a known economy, a forward order and evidence of an intentional cut."""
    v = e.investment
    return (
        e.role in FORWARD
        and e.bases is not None
        and 1 <= e.bases <= (3 if race == "Zerg" else 2)
        and not e.flying
        and not e.building
        and e.last_worker is not None
        and not disrupted(e)
        and (not v.minerals or v.minerals.share >= 0.60)
    )


def sustained(e, race):
    """Look for repeated army batches and a long plateau on a limited economy."""
    v = e.investment
    at = e.order.frame
    if v.army_share < 0.5 or not limited_economy(e, race):
        return False
    expansion = (v.second, v.third, v.fourth)[e.bases - 1]
    if expansion and expansion.frame <= at + 45 * FPS:
        return False
    # A saturated player can finish the last worker as the army departs,
    # or resume workers near the end of a long push. Count the whole pause.
    until = min(v.through, v.next_worker or v.through, expansion.frame if expansion else v.through)
    if until - e.last_worker < 105 * FPS or v.through - at < 25 * FPS:
        return False
    # At the edge of a pause, require measured military investment and slow
    # worker output. Finishing saturation can still mean brisk production
    # before departure if two whole minutes of no growth follow the order.
    at_edge = at - e.last_worker < 20 * FPS or until - at < 25 * FPS
    if at_edge and (
        not v.minerals
        or e.workers < 36
        or v.following_workers > 4
        or (v.recent_workers > 4 and until - at < 120 * FPS)
    ):
        return False
    # A worker cut on one base has a smaller production ceiling. Terran
    # reactors, Protoss warp-ins and Zerg larva are measured by their output.
    small = e.bases == 1 or e.workers < 32
    if small and (at - e.last_worker < 45 * FPS or at > 7 * 60 * FPS):
        return False
    facilities, units = production_target(e, race)
    if not v.minerals and not small and race != "Zerg":
        facilities += 1
    # Expensive units arrive in smaller batches. A full minute of this
    # player's mineral income spent on troops can also establish volume.
    costly = bool(v.minerals and e.income and v.minerals.army >= e.income)
    return (
        sum(n for _, n in v.production) >= facilities
        and (sum(v.output) >= units or costly)
        and sum(n > 0 for n in v.output) >= 3
        and min(sum(v.output[:2]), sum(v.output[2:])) >= units // 3
    )


def closing_push(card):
    """Use only the build-up when the match ends during the first exchange."""
    e = card.engagement
    v = e.investment
    at = e.order.frame
    if (
        v.through != card.frames
        or v.through - at >= 30 * FPS
        or not e.involved_loss
        or not at < e.involved_loss <= v.through
        or at >= 7 * 60 * FPS
        or not limited_economy(e, card.race)
        or at - e.last_worker < 45 * FPS
        or v.next_worker
        or v.army_share < 0.75
        or not e.income
        or not e.army_minerals
        or 60 * e.army_minerals < 45 * e.income
    ):
        return False
    expansion = (v.second, v.third, v.fourth)[e.bases - 1]
    facilities, units = production_target(e, card.race)
    return (
        (not expansion or expansion.abandoned)
        and sum(n for _, n in v.production) >= facilities
        and min(v.output[:2]) > 0
        and sum(v.output[:2]) >= units // 2
    )


def growth(e, pace, race):
    v = e.investment
    site = v.fourth if race == "Zerg" else v.third
    if not site or site.frame > e.first or not e.bases or e.bases < 2:
        return False
    typical = pace.workforce(e.order.frame)
    if e.workers < typical or disrupted(e):
        return False
    if v.recent_workers < 4 and e.workers < 64:
        return False
    # The first attempt may have been cancelled. Only credit that investment
    # if the player subsequently established the economy at actual mineral lines.
    if site.abandoned:
        return (
            e.bases >= (4 if race == "Zerg" else 3)
            and e.workers >= 60
            and e.first - site.frame >= 90 * FPS
        )
    # A fast expansion tied to worker growth outweighs an opportunistic move.
    # Later, require an established economy well before the order.
    return (
        site.frame <= pace.early * FPS
        or (site.frame <= pace.late * FPS and e.first - site.frame >= 75 * FPS)
        or (e.bases >= 3 and e.workers >= 60 and e.first - site.frame >= 90 * FPS)
    )


def relevant_upgrades(e):
    """Completions near departure that benefit a material part of the selected army."""
    if e.investment.army_share < 0.35:
        return
    counts = e.order.counts
    for name, frame in e.investment.upgrades:
        if not e.first - 35 * FPS <= frame <= e.order.frame:
            continue
        kinds = AFFECTS.get(name.partition(" Level ")[0], ())
        beneficiaries = sum(n for kind, n in counts if kind in kinds)
        if beneficiaries >= 2 and 3 * beneficiaries >= e.order.total:
            yield name, frame


def matching_upgrade(e):
    # A completion before departure can explain the first order. Keep upgrades
    # finished on the way as evidence, without letting them replace that cue.
    choices = tuple(relevant_upgrades(e))
    return max(choices, key=lambda pair: (pair[1] <= e.first, pair[1]), default=None)


def drone_commitment(card, pace):
    """Distinguish a Zerg production burst from continuous reinforcements."""
    e = card.engagement
    v = e.investment
    pause = v.drone_pause
    at = e.order.frame
    if (
        card.race != "Zerg"
        or not pause
        or e.role not in FORWARD
        or not e.involved_loss
        or not e.bases
        or e.bases + e.building > 3
        or (v.fourth and v.fourth.frame <= at + 45 * FPS)
        or disrupted(e)
        or e.order.ready < pause.start
        or e.order.total < 4
        or pause.army_before < 4
    ):
        return None
    end = pause.resumed or v.through
    duration = end - pause.start
    # Resuming before local contact is more informative than a high kill count.
    # Measure the size of the investment against this player's own income.
    if (
        pause.drones_before_contact >= 2
        and duration >= 45 * FPS
        and end <= at + 30 * FPS
        and v.following_workers >= 6
        and v.army_share >= 0.5
        and e.income
        and e.army_minerals
        and 60 * e.army_minerals >= 35 * e.income
    ):
        return Plan(
            "Timing",
            "The player delayed Drones for a committed push and resumed making them before contact.",
            matching_upgrade(e),
        )
    # A third Hatchery can support army production through the fight. Require
    # actual reinforcements on a limited workforce, even when the game ends early.
    _, units = production_target(e, card.race)
    ended = not pause.resumed and v.through == card.frames
    if (
        duration >= (75 if ended else 105) * FPS
        and at - pause.start >= 40 * FPS
        and end - at >= 25 * FPS
        and e.workers <= pace.workforce(at)
        and v.minerals
        and v.minerals.share >= 0.5
        and pause.reinforcements >= max(6, pause.army_before // 3)
        and pause.army_before + pause.reinforcements >= units
        and (v.army_share >= 0.5 or pause.reinforcements >= units)
    ):
        return Plan(
            "All-in",
            "The player kept producing reinforcements through the fight while Drone production stayed on hold.",
        )
    return None


def delayed_third(e, pace):
    """A two-base Terran army can have a timing without a particular upgrade."""
    v = e.investment
    if (
        e.bases != 2
        or e.flying
        or v.army_share < 0.5
        or not e.income
        or not e.army_minerals
        or 60 * e.army_minerals < 28 * e.income
        or disrupted(e)
    ):
        return False
    late = round(pace.late * FPS)
    if not v.third:
        # A game ending during the push provides no evidence of a delayed CC.
        return v.through >= max(late, e.order.frame) + 60 * FPS
    return not v.third.abandoned and v.third.frame >= late and v.third.frame >= e.first - 30 * FPS


def balanced_army(e, pace, race):
    """Look for a mature economy, a mixed fighting force and a committed expansion."""
    v = e.investment
    if (
        e.role not in FORWARD
        or not e.bases
        or v.workers_lost_before >= 4
        or v.recent_workers >= 4
        or pulled_workers(e)
        or e.workers < pace.workers_at_seven
        or not v.fourth
        or v.fourth.abandoned
        or v.fourth.frame > e.first
        or not v.minerals
        or not 0.4 <= v.minerals.share <= 0.75
        or not sum(v.output[:2])
        or v.army_share < 0.5
    ):
        return False
    # A transport, detector or repair escort does not make a specialist
    # attack a mixed army. Require two meaningful combat components.
    counts = [n for kind, n in e.order.counts if kind in FIGHTERS]
    if sum(n >= 2 for n in counts) < 2 or 5 * max(counts) > 4 * sum(counts):
        return False
    if race == "Zerg":
        # Require the fourth mining base itself, not just another Hatchery
        # under construction for larvae. Do not mask a long Drone cut.
        return e.bases == 4 and v.recent_workers > 0 and v.following_workers > 0
    return e.bases == 3 and e.building == 1


def expansion_plan(card, pace):
    e = card.engagement
    v = e.investment
    tech = v.terran if card.race == "Terran" else None
    growing = growth(e, pace, card.race)
    if tech and e.bases and e.bases >= 2 and not disrupted(e):
        # The sequence of spending is more informative than a fixed minute.
        # A later SCV pause or a follow-up timing does not undo a fast third.
        if tech.before_111:
            return Plan("Macro", "The third Command Center started before the first Starport.")
        if (
            tech.counts == (1, 1, 1)
            and e.role != "Harass"
            and (growing or not (matching_upgrade(e) or delayed_third(e, pace)))
            and v.recent_workers >= 4
            and sum(v.output[:2])
            and e.workers >= pace.workforce(e.order.frame)
        ):
            return Plan(
                "Standard",
                "The player opened 1-1-1, then started the third Command Center while adding SCVs and troops.",
            )
    if balanced_army(e, pace, card.race) and not matching_upgrade(e):
        return Plan(
            "Standard",
            "The player invested in a fourth base and fielded a mixed army from an established economy.",
        )
    if growing:
        return Plan("Macro", "Expansion and worker growth preceded the engagement.")
    return None


def assess(card):
    e = card.engagement
    if not e:
        return Plan("Unclear", "No qualifying army order was identified.")
    if e.role == "Interrupted":
        return Plan("Interrupted", "The attack disrupted this opening before its plan was clear.")
    if not e.investment:
        return Plan(
            "Unclear", "The replay has no verified expansion and production history for this order."
        )
    if reactive_all_in(e):
        if (
            e.first > e.investment.home_fight.end
            and pulled_workers(e)
            and (upgrade := matching_upgrade(e))
        ):
            return Plan(
                REACTIVE,
                f"{upgrade[0]} suggests a planned timing. After the raid, the player stopped worker production and sent workers with the army.",
                upgrade,
            )
        return Plan(
            REACTIVE,
            "The original plan is unclear. The player stopped making workers and committed the main army after defending at home.",
        )
    pace = PACE[card.matchup]
    if sustained(e, card.race):
        return Plan(
            "All-in",
            "The player kept training troops while worker production and expansion were on hold.",
        )
    if worker_commitment(e):
        return Plan(
            "All-in",
            "The player sent at least a quarter of the workforce with the main army and invested heavily in troops.",
        )
    if closing_push(card):
        return Plan(
            "All-in",
            "The player stopped making workers and committed most of the army. The game ended during that fight.",
        )
    if e.role == "All-in":
        # The encounter detector also recognizes very early commitments
        # that end before two full minutes of production can be measured.
        if disrupted(e):
            return Plan(
                "Unclear",
                "Heavy worker losses make it hard to tell whether the worker stop was planned.",
            )
        return Plan(
            "All-in", "The player committed the main army early and paused workers and expansion."
        )
    if plan := expansion_plan(card, pace):
        return plan
    if e.role == "Defense":
        return Plan("Unclear", "The home defense does not establish a planned attack.")
    if commitment := drone_commitment(card, pace):
        return commitment
    if e.role in FORWARD:
        if upgrade := matching_upgrade(e):
            return Plan("Timing", "A recent upgrade benefits the selected army.", upgrade)
        if card.race == "Terran" and delayed_third(e, pace):
            return Plan(
                "Timing",
                "The player sent at least half the fighting units from two bases and delayed the third CC for this matchup.",
            )
        if e.role == "Pressure" or e.order.frame <= 450 * FPS:
            return Plan(
                "Pressure",
                "The player sent a force forward without a clear upgrade timing or a sustained pause in economic growth.",
            )
    return Plan("Unclear", "This encounter alone is not enough to identify the build plan.")
