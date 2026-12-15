"""One replay-based description for Discover, Library and Game Plan."""

from collections import Counter
from dataclasses import dataclass, replace

from .army import ARMY, composition
from .benchmarks import fingerprint, milestones, observed
from .counts import counts_for
from .profiles import TANK_DROP, TANK_DROP_SHEET
from .reference import is_game5
from .spec import LOOPS

TAGS = {
    "Eco": (
        "#ffe55c",
        "#3d3512",
        "Prioritizes a third Command Center. Fast 3 CC marks the greediest openings.",
    ),
    "Standard": ("#e0e3e7", "#30343b", "Balanced or defensive macro opening."),
    "Harass": ("#62e1ff", "#0c394a", "Early harassment into a transition."),
    "Pressure": ("#ce9bff", "#352054", "Force a response with an early push or drop."),
    "Timing": ("#ff943e", "#4b260c", "Attack with a specific army or upgrade timing."),
    "Proxy": ("#ff5b69", "#4b101c", "Forward production near the opponent."),
}

# Original name, previous searchable label and strategy for each reviewed cue sequence.
CATALOG = {
    "0b7a857352796cb5f06cd183b27bf593d0c8f814bb4380aa7d62a18cdf17dd0a": (
        "ByuN · 2-1-1 vs Dark",
        "16 Marines + 2 Medivacs",
        "Timing",
    ),
    "18a6290bae1582031027fdd8ab411bb99477f9a7a6bb50c191a5d05452dcedd0": (
        "Kas - 1-1-1 > 3CC > 2-1-1",
        "3 CC · 4 Hellions + Banshee",
        "Eco",
    ),
    "e6620b53213bd9c8a28f56dbca5655db518d6041d5fcb9ed2c83a88fbd1ac01f": (
        "TvP Triple Prong - TY (Maxilicious)",
        "Mines + Liberator + Tanks",
        "Pressure",
    ),
    "20a022b5e71519ea4ebd7fb59e21e2dd3ab1eeed32174627326726f89dd78f89": (
        "HeroMarine - 3CC Banshee",
        "Fast 3 CC · 2 Banshees",
        "Eco",
    ),
    "332e572006ac0e215a3f9202464d098c27943e44eb53b49df2359e06de27fcf3": (
        "Clem - Hellion Liberator",
        "Fast 3 CC · Hellions + Liberator",
        "Eco",
    ),
    "a17c6e7ae5ace2db5c89554f898a060c0127524f6c6de385fb602dedd753613e": (
        "BC into Battle Mech",
        "Battlecruiser + Hellions",
        "Harass",
    ),
    "b4a4342eb81282c516fc80d62eefdda23e8d4937ca6d7bd8281728d47248f974": (
        "Six Hellbat Timing",
        "6 Hellbats + Medivac",
        "Timing",
    ),
    "8a00e603bad2eaf858829eacd0a343b0c87debcb3ef697390ceaac354c8e625d": (
        "3 Rax - Stim +1 (Nicoract)",
        "12 Marines + 6 Marauders",
        "Timing",
    ),
    "f93e53571604e72992eb2f04ae4a9dd84676c106bc69f717296c82762d01a293": (
        "HeroMarine - Raven Bio",
        "1 Raven + 2 Tanks",
        "Standard",
    ),
    "75d4120da4c4b0cb16d30fb02dc63f52e87e2471745b3aed8d0a9cf225a43735": (
        "Widow Mine Drop into 3 CC (Vindicta)",
        "2 Mines + Medivac → 3 CC",
        "Harass",
    ),
    "739cd63646caecd79c20445b43e8d3f517428da8a6e75f620aa8c1031f0b4f18": (
        "Pokebunny - Tank Push",
        "10 Marines + Tank + Medivac",
        "Pressure",
    ),
    "0ea4594e6a6930ffbd593b174ce17dbc7f8b2e306323d5b2879bc3ad2764d086": (
        "Proxy Marauder (ByuN)",
        "3 Marines + 2 Marauders",
        "Proxy",
    ),
    "06215f05144fa92e6222c0daee7d0fd7d4eff02d4dac1988ebfc78b41846e609": (
        "HeroMarine - 2 Ravens",
        "2 Ravens + Matrix",
        "Standard",
    ),
    "aafd3f7ef9ea44394488b387c24dd2e5815d75c3f74ed104280c728c34b807ca": (
        "PiG - Bunker Expand",
        "3 CC · Bunker expand",
        "Eco",
    ),
    "375b933d510e53711b89891bc9eb6cb250c99e2aec71c5ced4b6ce8b74b5ec37": (
        "Three-Base Turtle Mech (Dolan)",
        "3 CC · 3 Tanks + 2 Ravens",
        "Standard",
    ),
    "b8c2d0766f994da12bf4ee0d4460c9f694ea2d431c928714400bd9f3aa720591": (
        "Cloaked Banshee",
        "Cloaked Banshee → Tank",
        "Harass",
    ),
    TANK_DROP_SHEET: (
        "One-Base Tank Drop",
        "4 Marines + 1 Tank drop",
        "Pressure",
    ),
    "7ed748034b0e847e3e47522270f52dc28049e7f3084fa429f7426182b4a08b60": (
        "Clem · Mine drop vs ShoWTimE",
        "3 Mines + Medivac",
        "Harass",
    ),
    "82104da0023ee37cfef4b61212c9731d5867cdfe1d1fb367b407f885b0e9bfdb": (
        "HeroMarine · 3 CC vs Serral",
        "3 CC · 6 Hellions + Banshee",
        "Eco",
    ),
    "ff840bf22a00bd36eb0063f2fa1b0bb99440c3c4b242523c10a07300fe9c9e6b": (
        "Maru · Raven vs Cure",
        "Tank + Cyclone + Raven",
        "Standard",
    ),
}
CATALOG[TANK_DROP] = CATALOG[TANK_DROP_SHEET]


def reviewed(build, key=None):
    entry = CATALOG.get(key or fingerprint(build))
    if not entry and is_game5(build):
        entry = CATALOG["0b7a857352796cb5f06cd183b27bf593d0c8f814bb4380aa7d62a18cdf17dd0a"]
    return entry


@dataclass(frozen=True)
class Opening:
    title: str
    tag: str
    army: tuple[tuple[str, int], ...] = ()
    primary: str = ""
    original: str = ""
    alias: str = ""
    ready: int | None = None

    @property
    def units(self):
        return tuple(kind for kind, _ in self.army)

    def tournament_name(self, player):
        return f"{self.title} · {player}"[:140] if player and self.primary else self.title


def opening(build, *, marks=None):
    if build.plan:
        orders = (
            order.unit
            for queue in build.plan.queues.values()
            if not queue.paused
            for order in queue.orders
            if order.unit in ARMY
        )
        return Opening(build.name, "", tuple(Counter(orders).items())[:4])

    key = fingerprint(build)
    entry = reviewed(build, key)
    track = observed(build)
    if not entry and not track:
        return Opening(build.name, "")
    original, alias, tag = entry or ("", "", track.tag if track.tag in TAGS else "")
    if marks is None:
        marks = milestones(build)
    if not marks or marks[0].at >= build.cutoff:
        return Opening(alias if entry and not marks else build.name, tag, original=original)
    recording = counts_for(build)
    group = composition(
        [m for m in marks if m.at < build.cutoff], recording, key, proxy=tag == "Proxy"
    )
    if not group.army:
        return Opening(build.name, tag, original=original, alias=alias)

    title = group.title
    third = recording.third_start
    if third and third < build.cutoff and (tag == "Eco" or alias.startswith("3 CC · ")):
        title = ("Fast 3 CC · " if third < 180 else "3 CC · ") + title
    elif third and third < build.cutoff and alias.endswith("→ 3 CC"):
        title += " → 3 CC"
    elif not entry and tag == "Proxy":
        title = f"Proxy · {title}"
    elif (
        not entry
        and sum(c.structure == "Barracks" and c.at <= 180 and c.enabled for c in build.cues) >= 3
    ):
        title = f"3 Rax · {title}"
    return Opening(
        title, tag, group.army, group.primary, original, alias, round(marks[0].at * LOOPS)
    )


def timeline_goals(build):
    """Keep the original time, evidence and color. Leave economic milestones explicit."""
    marks = tuple(m for m in milestones(build) if m.at < build.cutoff)
    if (
        not marks
        or not marks[0].recorded
        or marks[0].title in ("Third CC online", "Three forces ready")
    ):
        return marks
    card = opening(build, marks=marks)
    if not card.primary or marks[0].title == card.primary:
        return marks
    return (replace(marks[0], title=card.primary), *marks[1:])


def presentation(build, *, prefer_target=False):
    card = opening(build)
    if prefer_target or build.name == card.original:
        return card.title, card.tag
    return build.name, card.tag


def opening_title(build):
    return opening(build).title


def army_icons(build):
    return opening(build).units
