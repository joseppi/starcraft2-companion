"""Use the active SC2 hotkey profile temporarily without changing the original."""

import re
from contextlib import contextmanager
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISREG


def plain(path):
    status = path.lstat()
    if status.st_file_attributes & FILE_ATTRIBUTE_REPARSE_POINT:
        raise RuntimeError("Cannot use a redirected hotkey profile.")
    return status


def source(root):
    plain(root)
    variables = (root / "Variables.txt").read_text(encoding="utf-8-sig")
    match = re.search(
        r"^hotkeyprofile=([a-z0-9][a-z0-9 _-]{0,40})$",
        variables,
        re.IGNORECASE | re.MULTILINE | re.ASCII,
    )
    if not match:
        raise RuntimeError("No compatible active custom profile.")
    name = match[1] + ".SC2Hotkeys"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", match[1].rstrip(), re.IGNORECASE):
        raise RuntimeError("Invalid hotkey profile name.")
    candidates = list(root.glob("Accounts/*/Hotkeys/" + name))
    if len(candidates) != 1:
        raise RuntimeError("No unique account profile for these hotkeys.")
    path = candidates[0]
    for part in (path.parents[2], path.parents[1], path.parent):
        plain(part)
    status = plain(path)
    if not S_ISREG(status.st_mode) or not 1 <= status.st_size <= 100000:
        raise RuntimeError("Unrecognised personal profile.")
    return path


def available(root):
    if (root / "Hotkeys").exists():
        raise RuntimeError("Keeping the existing offline hotkeys.")
    return source(root)


BUILD_KEYS = {
    "Terran": ("SCV", ("SupplyDepot", "Barracks", "Refinery")),
    "Protoss": ("Probe", ("Pylon", "Gateway", "Assimilator")),
    "Zerg": ("Drone", ("Hatchery", "SpawningPool", "Extractor")),
}


def controls(data, race="Terran"):
    """Compare simple build shortcuts with SC2 ability metadata."""
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        return {}
    values = {
        k: v for line in lines for k, _, v in [line.partition("=")] if re.fullmatch("[A-Z]", v)
    }
    worker, commands = BUILD_KEYS[race]
    base = values.get(f"{race}Build/{worker}")
    if not base:
        return {}
    return {
        key: base + values[f"{key}/{worker}"] for key in commands if f"{key}/{worker}" in values
    }


@contextmanager
def temporary(root, race="Terran"):
    original = available(root)
    data = original.read_bytes()
    target = root / "Hotkeys"
    profile = target / original.name
    # Do not open or delete any pre-existing directory or file.
    target.mkdir()
    folder_id = plain(target).st_ino
    file_id = None
    try:
        with profile.open("xb") as output:
            file_id = plain(profile).st_ino
            output.write(data)
        yield controls(data, race)
    finally:
        if plain(target).st_ino != folder_id:
            raise RuntimeError("The temporary profile folder changed. Preserving it.")
        if file_id is not None:
            if plain(profile).st_ino != file_id or profile.read_bytes() != data:
                raise RuntimeError("The offline profile changed. Preserving it.")
            profile.unlink()
        target.rmdir()
