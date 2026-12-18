"""Ordered opening lists and transient choices for a single SC2 match."""

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PositiveInt

from .ladder import LADDER_MAPS

ALL_MAPS = "All maps"
DEFAULT = "Default"
Race = Literal["Terran", "Protoss", "Zerg"]
OpeningKey = PositiveInt | Annotated[str, Field(pattern=r"^[a-f0-9]{64}:(?:[1-9]|1[0-6])$")]
Group = Literal["Default", "TvP", "TvZ", "TvT", "PvP", "PvZ", "PvT", "ZvP", "ZvZ", "ZvT"]
COMPANION_KEY = "Ctrl+Alt+Shift+C"


def groups_for(race):
    return (DEFAULT, *(race[0] + "v" + opponent for opponent in "PZT"))


GROUPS = groups_for("Terran")


def playing_pair(players):
    return len(players) == 2 and not any(
        p.get("isObserver") or p.get("isSpectator") for p in players
    )


def matchup(players, race="Terran") -> str:
    if not playing_pair(players):
        return DEFAULT
    races = {"terr": "T", "terran": "T", "prot": "P", "protoss": "P", "zerg": "Z"}
    pair = [races.get(str(p.get("race", "")).casefold()) for p in players]
    if race[0] not in pair:
        return DEFAULT
    pair.remove(race[0])
    return race[0] + "v" + pair[0] if pair[0] else DEFAULT


class Presets(BaseModel):
    # The Strategy Default row and individual melee maps each have at most one
    # reference per matchup. Legacy "All maps" entries are ignored.
    race: Race = "Terran"
    by_race: dict[Race, dict[str, dict[Group, list[OpeningKey]]]] = Field(default_factory=dict)
    enabled: bool = True

    @property
    def lists(self):
        return self.by_race.get(self.race, {})

    def entries(self, arena, group, *, race=None):
        return self.by_race.get(race or self.race, {}).get(arena, {}).get(group, [])

    def replace(self, arena, group, keys, *, race=None):
        race = race or self.race
        if arena not in (DEFAULT, *LADDER_MAPS) or group not in groups_for(race)[1:]:
            raise ValueError("Unknown map or group.")
        keys = list(dict.fromkeys(keys))
        if len(keys) > 1:
            raise ValueError("Choose one opening per Strategy matchup.")
        if race != "Terran" and any(isinstance(k, int) for k in keys):
            raise ValueError("Choose an opening for the selected race.")
        if keys:
            self.by_race.setdefault(race, {}).setdefault(arena, {})[group] = keys
        elif arena in (lists := self.by_race.get(race, {})):
            lists[arena].pop(group, None)
            if not lists[arena]:
                del lists[arena]
            if not lists:
                del self.by_race[race]

    def clean(self, builds, cards=None):
        """Keep retired rotations. A temporarily unreadable replay store is not a deletion."""
        for race, lists in list(self.by_race.items()):
            for arena, groups in list(lists.items()):
                if arena in (DEFAULT, *LADDER_MAPS):
                    for group, keys in list(groups.items()):
                        if group not in groups_for(race)[1:]:
                            continue
                        valid = [
                            k
                            for k in keys
                            if (
                                k in builds
                                if isinstance(k, int)
                                else cards is None or k in cards and cards[k].race == race
                            )
                        ]
                        self.replace(arena, group, valid, race=race)
        return self

    def choices(self, arena, group):
        """Inheritance is derived, never copied into editable slots."""
        targets = groups_for(self.race)[1:]
        if arena == DEFAULT and group == DEFAULT:
            return list(dict.fromkeys(k for g in targets for k in self.entries(DEFAULT, g)))
        if arena == DEFAULT and group in targets:
            return list(self.entries(DEFAULT, group))
        if arena in LADDER_MAPS and group in targets:
            return list(dict.fromkeys([*self.entries(arena, group), *self.entries(DEFAULT, group)]))
        return []


@dataclass(frozen=True)
class NextGame:
    keys: tuple[int | str, ...]
    group: str = ""
    arena: str = ""


@dataclass
class Preparation:
    """Shared across manual clock resets, never persisted across restarts."""

    race: str = "Terran"
    next_game: NextGame | None = None


@dataclass
class Match:
    loading: bool = True
    group: str = DEFAULT
    chosen: int | str = 0
    dismissed: bool = False
    frozen: int | str | None = None
    manual_group: bool = False
    awaiting_players: bool = False
    last_loading: float = 0
    random: bool = False
    eligible: bool | None = None
    override: NextGame | None = None
    arena: str = ""

    def observe_players(self, players, race):
        if len(players) >= 2:
            self.eligible = playing_pair(players)
        if self.manual_group:
            return
        if any(str(p.get("race", "")).lower() in ("rand", "random") for p in players):
            self.random = True
        current = matchup(players, race)
        if self.random:
            self.group = DEFAULT
        elif current != DEFAULT or players and all(p.get("race") for p in players):
            self.group = current
