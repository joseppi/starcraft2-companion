"""Windows locations shared by replay review and Play."""

import ctypes
import os
import re
from contextlib import suppress
from functools import lru_cache
from io import BufferedReader
from pathlib import Path
from stat import FILE_ATTRIBUTE_OFFLINE
from types import SimpleNamespace

from .imports import MAX_REPLAY

CSIDL_PERSONAL = 5
ACCOUNT = re.compile(r"[1-9][0-9]*-S2-[1-9][0-9]*-[1-9][0-9]*", re.IGNORECASE)
MAX_METADATA = 64 * 1024


def documents():
    """Use the current Windows user's Documents location, including folder redirection."""
    path = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, CSIDL_PERSONAL, None, 0, path) == 0:
        return Path(path.value) / "StarCraft II"
    return Path.home() / "Documents" / "StarCraft II"


def _replays(folder):
    with suppress(OSError), os.scandir(folder) as entries:
        for entry in entries:
            if not entry.name.casefold().endswith(".sc2replay"):
                continue
            with suppress(OSError):
                if entry.is_file(follow_symlinks=False):
                    yield entry.name, entry.stat(follow_symlinks=False)


class _MetadataReader(BufferedReader):
    """Bound reads requested by MPQ headers, including the archive tables."""

    def read(self, size=-1):
        if not 0 <= size <= MAX_METADATA:
            raise ValueError("Unexpected replay metadata size.")
        return super().read(size)


def _read_details(path):
    # A full sc2reader Replay hashes the entire file even at load level zero.
    # Read just the archive header, its tables and the match details instead.
    import mpyq
    from sc2reader.decoders import BitPackedDecoder
    from sc2reader.readers import DetailsReader

    with _MetadataReader(path.open("rb", buffering=0)) as stream:
        archive = mpyq.MPQArchive(stream, listfile=False)
        version = BitPackedDecoder(archive.header["user_data_header"]["content"]).read_struct()[1]
        entry = archive.get_hash_table_entry("replay.details")
        if not entry or not 0 < archive.block_table[entry.block_table_index].size <= MAX_METADATA:
            raise ValueError("Missing or oversized replay details.")
        raw = archive.read_file("replay.details")
        if not raw or len(raw) > MAX_METADATA:
            raise ValueError("Invalid replay details.")
        return DetailsReader()(raw, SimpleNamespace(build=version[4], versions=version))


def _human_game_time(details, account):
    """Use SC2's recorded end time only when this account faced another human."""
    played = details["file_time"]
    if type(played) is not int or played <= 0:
        return 0
    teams = {}
    for player in details["players"]:
        if player["control"] != 2 or player["observe"] != 0:
            continue
        bnet = player["bnet"]
        region, realm, uid = bnet["region"], bnet["subregion"], bnet["uid"]
        if not all(type(n) is int and n > 0 for n in (region, realm, uid)):
            continue
        handle = f"{region}-S2-{realm}-{uid}"
        if handle in teams or type(player["team"]) is not int or player["team"] < 0:
            return 0
        teams[handle] = player["team"]
    if account in teams and any(team != teams[account] for team in teams.values()):
        return played
    return 0


@lru_cache(maxsize=8192)
def _played_at(path, account, stamp):
    # Cache only the qualifying time in memory. A changed file gets a new stamp.
    return _human_game_time(_read_details(path), account)


def _latest_multiplayer(pending, cancelled, found):
    # Check recently written files first. The leading folder's remaining games
    # cannot change the destination unless another folder takes the lead.
    for files in pending.values():
        files.sort()
    best, winner = (0, False, 0), None
    while pending and not cancelled():
        folder = max(
            (f for f in pending if f != winner), key=lambda f: pending[f][-1][0], default=None
        )
        if folder is None:
            break
        modified, name, size, created, account = pending[folder].pop()
        if not pending[folder]:
            del pending[folder]
        try:
            played = _played_at(folder / name, account, (modified, size, created))
        except Exception:  # noqa: BLE001 - damaged MPQs raise parser-specific exceptions.
            played = 0
        if cancelled():
            break
        # A manually saved copy can have the same match time as the multiplayer autosave.
        rank = (played, folder.name.casefold() == "multiplayer", modified)
        if played and rank > best:
            best, winner = rank, folder
            found(str(winner))
    return winner


def replay_directory(cancelled=lambda: False, found=lambda folder: None):
    """Prefer a recent human opponent, then the newest file, then the dialog default."""
    try:
        root = documents()
    except (OSError, RuntimeError):
        return ""
    if not root.is_absolute() or root.drive.startswith("\\\\"):
        return ""
    folders = [root / "Replays"]
    with suppress(OSError):
        folders.extend(root.glob("Accounts/*/*/Replays"))
    newest, start = None, ""
    pending = {}
    for folder in folders:
        account = folder.parent.name.upper()
        known = folder.parent != root and ACCOUNT.fullmatch(account)
        for directory in (folder / "Multiplayer", folder):
            for name, info in _replays(directory):
                if cancelled():
                    return str(start)
                modified = info.st_mtime_ns
                if newest is None or modified > newest:
                    newest, start = modified, directory
                    found(str(start))
                if (
                    known
                    and 0 < info.st_size <= MAX_REPLAY
                    and not info.st_file_attributes & FILE_ATTRIBUTE_OFFLINE
                ):
                    pending.setdefault(directory, []).append(
                        (modified, name, info.st_size, info.st_birthtime_ns, account)
                    )
    if not pending or (len(pending) == 1 and start in pending):
        return str(start)
    return str(_latest_multiplayer(pending, cancelled, found) or start)
