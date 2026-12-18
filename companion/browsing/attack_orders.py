"""One bounded, private read of both players' orders and active selections."""

import struct
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from math import isfinite

from ..opponents import game5
from ..opponents.moves import CONTROL_GROUPS, MOVE_EVENTS
from ..opponents.tracker import FPS, LIMIT
from ..research import LEGACY_COMMANDS, research_command

ORDER_LIMIT = round(13 * 60 * FPS)
_ACTIVE = 10
_CONTROLS = CONTROL_GROUPS | {"DeleteControlGroupEvent"}
_ATTACK = {"Attack", "AttackMove"}
_TARGETS = _ATTACK | {
    "RightClick",
    "Move",
    "Patrol",
    "LoadMedivac",
    "UnloadTargetMedivac",
    "UnloadTargetOverlord",
    "UnloadTargetWarpPrism",
    "GravitonBeam",
    "OracleRevelation",
    "LandCommandCenter",
    "LandOrbitalCommand",
}
_CANCEL = {"Cancel", "CancelBuilding", "CancelLast"}
_DIRECT = MOVE_EVENTS | {"BasicCommandEvent", "DataCommandEvent"}
# Bound work even on a damaged stream of zero-loop events. The protocol uses
# nine-bit selection lengths. No guess about missing units on overflow.
_MAX_EVENTS = 250_000
_MAX_TAGS = 2_000_000
_MAX_SELECTION = 511


@dataclass(frozen=True, slots=True)
class Command:
    """Raw selected tags before filtering ownership, completion, morphs and deaths."""

    pid: int
    frame: int
    index: int
    ability: str
    tags: tuple[int, ...]
    xy: tuple[float, float] | None
    target: int | None
    targeted: bool
    queued: bool


def _mask_bits(data, length):
    """SC2 packs removal bits in words of up to 32 bits, low bit first per byte."""
    if not 0 <= length <= _MAX_SELECTION:
        raise ValueError("Invalid mask length")
    mask = []
    while length:
        width = min(length, 32)
        word = data.read_bits(width)
        length -= width
        while width:
            bits = min(8, width)
            width -= bits
            mask.extend(bool(word & (1 << (width + bit))) for bit in range(bits))
    return mask


def _events(game, pids, end):
    """Match enumerate(game.game_events), including observers but not skipped records."""
    if not getattr(game, "archive", None):
        for index, event in enumerate(getattr(game, "game_events", ())):
            if event.frame > end:
                break
            if index >= _MAX_EVENTS:
                raise ValueError("Too many game events")
            pid = getattr(getattr(event, "player", None), "pid", None)
            if pid in pids:
                yield index, pid, event
        return

    from sc2reader.decoders import BitPackedDecoder
    from sc2reader.events.game import (
        SelectionEvent,
        UpdateTargetUnitCommandEvent,
        create_command_event,
        create_control_group_event,
    )
    from sc2reader.utils import extract_data_file

    # Human slot IDs include observers and need not equal tracker player IDs.
    slots = {uid: p.pid for uid, p in game.human.items() if p.pid in pids}
    key = "replay.game.events"
    # sc2reader 1.9.0 reads long masks as a single number. Fix only our private
    # instance, including for a full decode whose cached masks may already be wrong.
    reader = type(game._get_reader(key))()
    reader.read_selection_bitmask = _mask_bits
    needed = {
        SelectionEvent,
        UpdateTargetUnitCommandEvent,
        create_command_event,
        create_control_group_event,
    }
    data = BitPackedDecoder(extract_data_file(key, game.archive))
    frame = index = records = 0
    while data.tell() < data.length:
        frame += data.read_frames()
        if frame > end:
            break
        records += 1
        if records > _MAX_EVENTS:
            raise ValueError("Too many raw game events")
        uid = data.read_bits(5)
        make, parse = reader.EVENT_DISPATCH[data.read_bits(7)]
        payload = parse(data)
        data.byte_align()
        if make is not None:
            if uid in slots and make in needed:
                yield index, slots[uid], make(frame, uid, payload)
            index += 1


def _keep(tags, event):
    """Apply removal indices to the stored group before adding new tags."""
    mode, mask = event.mask_type, event.mask_data
    if mode in (None, "None"):
        return tags
    if len(mask) > len(tags):
        raise ValueError("Selection mask exceeds group")
    if mode == "Mask":
        return tuple(tag for i, tag in enumerate(tags) if i >= len(mask) or not mask[i])
    if mode not in {"OneIndices", "ZeroIndices"} or any(i < 0 or i >= len(tags) for i in mask):
        raise ValueError("Invalid selection indices")
    indices = set(mask)
    # OneIndices lists removals, ZeroIndices lists survivors. Preserve tag order.
    keep = mode == "ZeroIndices"
    return tuple(tag for i, tag in enumerate(tags) if (i in indices) == keep)


def _apply(groups, event):
    """Retain saved groups as recorded. A recall may mask unavailable passengers."""
    group = event.control_group
    if not 0 <= group <= _ACTIVE:
        raise ValueError("Invalid control group")
    name = event.name
    if name == "DeleteControlGroupEvent":
        groups[group] = ()
    elif name == "GetControlGroupEvent":
        groups[_ACTIVE] = _keep(groups[group], event)
    elif name == "SetControlGroupEvent":
        groups[group] = groups[_ACTIVE]
    else:
        # Steals (updates 4/5) have separate automatic removal events. Removing
        # tags from other groups here would shift the indices of those events.
        tags = set(_keep(groups[group], event))
        if name == "SelectionEvent":
            if any(type(tag) is not int or tag <= 0 for tag in event.new_unit_ids):
                raise ValueError("Invalid selection tag")
            tags.update(event.new_unit_ids)
        else:
            tags.update(groups[_ACTIVE])
        if len(tags) > _MAX_SELECTION:
            raise ValueError("Too many selected units")
        groups[group] = tuple(sorted(tags))


def _ability(game, event):
    ability = getattr(event, "ability_name", "")
    if not ability:
        abilities = getattr(getattr(game, "datapack", None), "abilities", {})
        ability = getattr(abilities.get(getattr(event, "ability_id", None)), "name", "")
    return ability or ""


def _queued(event):
    flags = getattr(event, "flags", None)
    return bool(flags & 2 if flags is not None else getattr(event, "flag", {}).get("queued"))


def _command(ability, pid, index, event, tags):
    if ability not in _CANCEL and (event.name not in MOVE_EVENTS or ability not in _TARGETS):
        return None
    location = getattr(event, "location", None)
    xy = None
    if location:
        xy = (float(location[0]), float(location[1]))
        if not all(map(isfinite, xy)):
            raise ValueError("Invalid command coordinates")
    targeted = event.name == "TargetUnitCommandEvent"
    target = getattr(event, "target_unit_id", None)
    if targeted and target is None:
        target = getattr(getattr(event, "target", None), "id", None)
    # Keep unit targets distinct from ground clicks even for fog-of-war tag 0.
    return Command(pid, event.frame, index, ability, tags, xy, target, targeted, _queued(event))


def _read(game, pids, origin):
    groups = {pid: [()] * (_ACTIVE + 1) for pid in pids}
    commands, selections, targets = [], [], []
    research = []
    reviewed = game5.matches(
        getattr(game, "release_string", ""), origin, getattr(game, "map_hash", "")
    )
    budget = _MAX_TAGS
    for index, pid, event in _events(game, pids, min(ORDER_LIMIT, game.frames)):
        saved = groups[pid]
        tags = saved[_ACTIVE]
        if event.name in _CONTROLS:
            _apply(saved, event)
            active = saved[_ACTIVE]
            if active != tags and len(active) >= 2:
                selections.append((pid, event.frame, active))
                budget -= len(active)
        elif event.name == "ControlGroupEvent":
            raise ValueError("Unknown control group update")
        elif event.name == "UpdateTargetUnitCommandEvent":
            # Some clients encode the passenger-to-ship clicks as target updates.
            # These are only hints for a later verified unload, never new commands.
            target = getattr(event, "target_unit_id", None)
            if target and tags:
                targets.append((pid, event.frame, target, tags))
                budget -= len(tags)
        elif event.name in _DIRECT:
            # UpdateTarget* can inherit an unrelated ability label. It cannot
            # establish an independent order with a new selection.
            ability = _ability(game, event)
            if event.name == "BasicCommandEvent":
                if not ability and reviewed:
                    ability = game5.COMMANDS.get(getattr(event, "ability_id", None), "")
                tech = research_command(ability)
                if not ability and getattr(game, "base_build", None) == 47185:
                    tech = LEGACY_COMMANDS.get(
                        (
                            getattr(event, "ability_link", None),
                            getattr(event, "command_index", None),
                        )
                    )
                if tech:
                    research.append((pid, tech, event.frame, _queued(event)))
            command = _command(ability, pid, index, event, tags)
            if command is not None:
                commands.append(command)
                budget -= len(tags)
        if budget < 0:
            raise ValueError("Too many recorded selection tags")
    return tuple(commands), tuple(selections), tuple(targets), tuple(research)


class AttackOrders:
    """The evidence and legacy Zerg fallback share one lazy decode per replay."""

    def __init__(self, game, pids, *, origin=""):
        self.game = game
        self.pids = frozenset(pids)
        self.origin = origin

    @cached_property
    def _stream(self):
        from sc2reader.exceptions import SC2ReaderError

        if not self.pids or getattr(self.game, "tracker_only", False):
            return (), (), (), ()
        try:
            return _read(self.game, self.pids, self.origin)
        except (
            SC2ReaderError,
            OSError,
            EOFError,
            ValueError,
            TypeError,
            AttributeError,
            LookupError,
            ArithmeticError,
            struct.error,
        ):
            # A damaged optional stream must not reject the tracker or leave
            # either side using a partially decoded selection.
            return (), (), (), ()

    @property
    def commands(self):
        return self._stream[0]

    @property
    def groups(self):
        return self._stream[1]

    @property
    def targets(self):
        return self._stream[2]

    @property
    def research(self):
        return self._stream[3]

    @cached_property
    def selections(self):
        result = defaultdict(list)
        for command in self.commands:
            if command.frame <= LIMIT and command.ability in _ATTACK:
                result[command.pid].append((command.frame, frozenset(command.tags)))
        return result

    def together(self, pid, changes, kinds, start, end):
        """Only support a snapshot if every living member was in the same Attack order."""
        active = set()
        changed = i = 0
        for frame, selected in self.selections.get(pid, ()):
            if frame < start:
                continue
            if frame > end:
                break
            while i < len(changes) and changes[i][0] <= frame:
                at, tag, name = changes[i]
                i += 1
                if name in kinds:
                    active.add(tag)
                    changed = at
                elif tag in active:
                    active.remove(tag)
                    changed = at
            if active and active <= selected:
                yield changed, frame
