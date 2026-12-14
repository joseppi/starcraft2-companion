"""Collect notices from the exact wheels used to build the Windows distribution."""

import shutil
import sys
import tomllib
from importlib.metadata import distribution
from pathlib import Path

from packaging.markers import Marker

ROOT = Path(__file__).resolve().parents[1]


def dependencies():
    with (ROOT / "uv.lock").open("rb") as file:
        packages = {p["name"]: p for p in tomllib.load(file)["package"]}
    pending = ["sc2-companion", "pyinstaller"]
    found = set()
    while pending:
        name = pending.pop()
        if name in found:
            continue
        found.add(name)
        package = packages[name]
        pending.extend(
            d["name"]
            for d in package.get("dependencies", [])
            if "marker" not in d or Marker(d["marker"]).evaluate()
        )
        if name != "sc2-companion":
            yield name, package["version"]


def add_notices(bundle):
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        shutil.copyfile(ROOT / name, bundle / name)
    folder = bundle / "licenses"
    folder.mkdir()
    for name in ("LGPL-3.0-only.txt", "GPL-3.0-only.txt"):
        shutil.copyfile(ROOT / "licenses" / name, folder / name)
    base = Path(sys.base_prefix)
    license_file = next(
        (base / p for p in ("LICENSE.txt", "LICENSE") if (base / p).is_file()), None
    )
    if not license_file:
        raise FileNotFoundError("Cannot locate the CPython license under sys.base_prefix.")
    shutil.copyfile(license_file, folder / "CPython.txt")
    for name, version in dependencies():
        package = distribution(name)
        if package.version != version:
            raise ValueError(f"{name} differs from uv.lock. Run uv sync --locked.")
        if name in {"pyside6-essentials", "shiboken6"}:
            # Their wheels ship a commercial reference. We use the LGPL distribution.
            if version != "6.11.3":
                raise ValueError("Update the Qt source links and notices for this version.")
            continue
        notices = [
            p
            for p in package.files or ()
            if p.parts[0].endswith(".dist-info")
            and p.name.upper().startswith(("LICENSE", "COPYING", "NOTICE", "AUTHORS"))
        ]
        if not any(n.name.upper().startswith(("LICENSE", "COPYING")) for n in notices):
            raise FileNotFoundError(f"No license found for {name} {version}.")
        for notice in notices:
            shutil.copyfile(notice.locate(), folder / f"{name}-{version}-{notice.name}")
