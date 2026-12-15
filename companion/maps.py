"""Ordered opening lists and transient choices for a single SC2 match."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, PositiveInt

# Published 1v1 pool, https://news.blizzard.com/en-us/article/24259080
LADDER_MAPS = (
    "At Eternity's Edge LE",
    "Blackrock LE",
    "Fear and Faith LE",
    "Lockdown LE",
    "Old Sun Temple LE",
    "Rainfall LE",
    "Rorschach LE",
    "Sanctuary III LE",
    "Washout LE",
)
ALL_MAPS = "All maps"
DEFAULT = "Default"
GROUPS = (DEFAULT, "TvP", "TvZ", "TvT")
Group = Literal["Default", "TvP", "TvZ", "TvT"]
COMPANION_KEY = "Ctrl+Alt+Shift+C"


def matchup(players) -> str:
    if len(players) != 2 or any(p.get("isObserver") or p.get("isSpectator") for p in players):
        return DEFAULT
    races = {"terr": "T", "terran": "T", "prot": "P", "protoss": "P", "zerg": "Z"}
    pair = [races.get(str(p.get("race", "")).casefold()) for p in players]
    if "T" not in pair:
        return DEFAULT
    pair.remove("T")
    return "Tv" + pair[0] if pair[0] else DEFAULT


class Presets(BaseModel):
    # The first entry in each group is the no-input choice. Only references, never copies.
    lists: dict[str, dict[Group, list[PositiveInt]]] = Field(default_factory=dict)
    enabled: bool = True

    def entries(self, arena, group):
        return self.lists.get(arena, {}).get(group, [])

    def replace(self, arena, group, keys):
        if arena not in (ALL_MAPS, *LADDER_MAPS) or group not in GROUPS:
            raise ValueError("Unknown map or group.")
        if keys:
            self.lists.setdefault(arena, {})[group] = list(dict.fromkeys(keys))
        elif arena in self.lists:
            self.lists[arena].pop(group, None)
            if not self.lists[arena]:
                del self.lists[arena]

    def clean(self, builds):
        for arena, groups in list(self.lists.items()):
            # Leave lists from earlier seasons intact, but ignore unknown maps at runtime.
            if arena in (ALL_MAPS, *LADDER_MAPS):
                for group, keys in list(groups.items()):
                    self.replace(arena, group, [k for k in keys if k in builds])
        return self

    def choices(self, arena, group):
        """Map-specific list wins, then the global list for the same matchup."""
        return self.entries(arena, group) or self.entries(ALL_MAPS, group)

    def preferred(self, arena, group, armed):
        return next(iter(self.choices(arena, group) or self.choices(arena, DEFAULT)), armed)


@dataclass
class Match:
    loading: bool = True
    group: str = DEFAULT
    arena: str = ALL_MAPS
    chosen: int = 0
    dismissed: bool = False
    locked: int = 0
    frozen: int | None = None
    manual_group: bool = False
    awaiting_players: bool = False
    last_loading: float = 0
    random: bool = False

    def observe_players(self, players):
        """Only the matchup is automatic. A map is chosen in the picker for one game."""
        if self.manual_group:
            return
        if any(str(p.get("race", "")).lower() in ("rand", "random") for p in players):
            self.random = True
        current = matchup(players)
        if self.random:
            self.group = DEFAULT
        elif current != DEFAULT or all(p.get("race") for p in players):
            self.group = current

    def resolve(self, presets, armed, builds):
        if self.frozen is not None:
            return self.frozen if self.frozen in builds else 0
        if not armed or not presets.enabled:
            return armed
        if self.chosen in builds:
            return self.chosen
        if self.locked:
            return self.locked if self.locked in builds else armed
        key = presets.preferred(self.arena, self.group, armed)
        if not self.loading and not self.awaiting_players:
            self.locked = key
        return key if key in builds else armed
