"""Build, audit and exercise the same portable Windows ZIP that players receive."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from companion.artwork import EXPORT_SIZE, ICON_FILES, render_icon
from companion.version import VERSION, ZIP_NAME, version_tuple
from tools.notices import ROOT, add_notices

APP = "SC2Companion"
EXE = APP + ".exe"
LOADING_ART = ("loading-space.png", "loading-arena.png", "loading-portraits.png")
APP_DATA = ("starters.json", "openings.jsonl.gz", *LOADING_ART)
REQUIRED = {
    EXE,
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "licenses/CPython.txt",
    "licenses/LGPL-3.0-only.txt",
    "licenses/GPL-3.0-only.txt",
    "_internal/python312.dll",
    "_internal/companion/version.txt",
    *(f"_internal/companion/{filename}" for filename in APP_DATA),
    *(f"icons/{filename}" for filename in ICON_FILES.values()),
}


def windows_version(version):
    from PyInstaller.utils.win32 import versioninfo as v

    numbers = (*version_tuple(version), 0)
    strings = {
        "ProductName": "SC2 Companion",
        "FileDescription": "SC2 Companion",
        "OriginalFilename": EXE,
        "FileVersion": version,
        "ProductVersion": version,
    }
    block = v.StringTable("040904B0", [v.StringStruct(k, val) for k, val in strings.items()])
    return v.VSVersionInfo(
        ffi=v.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[v.StringFileInfo([block]), v.VarFileInfo([v.VarStruct("Translation", [1033, 1200])])],
    )


def export_icons(folder):
    """Write only original designs to a new directory. Never copy a developer's PNGs."""
    from PySide6.QtGui import QFont, QFontMetrics

    metrics = QFontMetrics(QFont("Segoe UI", 10, QFont.Weight.Bold))
    if not all(metrics.inFont(c) for c in "AZaz09"):
        raise RuntimeError("The offscreen renderer needs a font for the icon labels.")
    folder.mkdir()
    for name, filename in ICON_FILES.items():
        if not render_icon(name, EXPORT_SIZE).save(str(folder / filename)):
            raise RuntimeError(f"Could not export the icon for {name}.")


def freeze(stage, version):
    from PySide6.QtWidgets import QApplication

    from companion.timeline import emblem

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_QPA_FONTDIR"] = str(Path(os.environ["WINDIR"]) / "Fonts")
    app = QApplication([])
    icon = stage / "app.ico"
    if not emblem().pixmap(128, 128).save(str(icon)):
        raise RuntimeError("Could not create the application icon.")
    info = stage / "version-info.txt"
    info.write_text(str(windows_version(version)), encoding="utf-8")
    stamp = stage / "version.txt"
    stamp.write_text(version, encoding="ascii")
    # Explicit project data only. Never collect screenshots or the entire checkout.
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--noupx",
            "--windowed",
            "--onedir",
            "--name",
            APP,
            "--icon",
            str(icon),
            "--version-file",
            str(info),
            "--specpath",
            str(stage),
            "--workpath",
            str(stage / "work"),
            "--distpath",
            str(stage),
            "--add-data",
            f"{stamp}:companion",
            *(
                arg
                for name in APP_DATA
                for arg in ("--add-data", f"{ROOT / 'companion' / name}:companion")
            ),
            "--collect-data",
            "sc2reader",
            "--collect-submodules",
            "sc2reader",
            "--hidden-import",
            "uvicorn.loops.asyncio",
            "--hidden-import",
            "uvicorn.protocols.http.h11_impl",
            "--hidden-import",
            "uvicorn.lifespan.off",
            # Keep development tooling out of the player executable, including local builds.
            "--exclude-module",
            "tools",
            "--exclude-module",
            "tests",
            "--exclude-module",
            "PySide6.QtQml",
            "--exclude-module",
            "PySide6.QtQuick",
            "--exclude-module",
            "PySide6.QtWebEngineCore",
            str(ROOT / "launch.pyw"),
        ],
        check=True,
        cwd=ROOT,
        env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(stage / "cache")},
    )
    bundle = stage / APP
    export_icons(bundle / "icons")
    app.quit()
    add_notices(bundle)
    return bundle


# Changes to the frozen runtime's data files deserve a deliberate distribution review.
RUNTIME_FILES = (
    r"licenses/[\w.-]+-(?:AUTHORS|COPYING|LICENSE|NOTICE)(?:\.\w+)?",
    r"_internal/[\w./-]+\.(?:dll|pyd)",
    r"_internal/base_library\.zip",
    r"_internal/certifi/(?:cacert\.pem|py\.typed)",
    r"_internal/PySide6/translations/[\w-]+\.qm",
    r"_internal/sc2reader/data/(?:[\w-]+/)*[\w.-]+\.(?:csv|json)",
    r"_internal/setuptools/_vendor/jaraco/text/Lorem ipsum\.txt",
    r"_internal/websockets-\d+(?:\.\d+)+\.dist-info/top_level\.txt",
    (
        r"_internal/[\w.-]+\.dist-info/(?:INSTALLER|METADATA|RECORD|REQUESTED|WHEEL|"
        r"entry_points\.txt|licenses/LICENSE(?:\.\w+)?)"
    ),
)


def audit_names(names):
    seen = set()
    missing = REQUIRED.copy()
    for name in names:
        parts = PurePosixPath(name).parts
        if (
            len(parts) < 2
            or parts[0] != APP
            or ".." in parts
            or "\\" in name
            or ":" in name
            or "/".join(parts) != name
            or name.casefold() in seen
        ):
            raise ValueError(f"Unexpected archive path: {name}")
        seen.add(name.casefold())
        relative = "/".join(parts[1:])
        if relative in REQUIRED:
            missing.remove(relative)
        elif not any(re.fullmatch(pattern, relative) for pattern in RUNTIME_FILES):
            raise ValueError(f"Private or unexpected distribution file: {name}")
    if missing:
        raise ValueError(f"Missing files: {sorted(missing)}")


def make_archive(bundle, archive):
    files = sorted((p for p in bundle.rglob("*") if p.is_file()), key=Path.as_posix)
    names = [path.relative_to(bundle.parent).as_posix() for path in files]
    audit_names(names)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as out:
        for path, name in zip(files, names, strict=True):
            if path.is_symlink() or not path.resolve().is_relative_to(bundle.resolve()):
                raise ValueError(f"File outside package: {name}")
            # Use a fixed date and stable ordering, independent of local extraction times.
            info = ZipInfo(name)
            info.compress_type = ZIP_DEFLATED
            with path.open("rb") as source, out.open(info, "w") as target:
                shutil.copyfileobj(source, target)


def smoke(archive, version, stage):
    from PyInstaller.utils.win32.versioninfo import read_version_info_from_executable

    clean = stage / "Clean Windows install"
    with ZipFile(archive) as package:
        audit_names(package.namelist())
        package.extractall(clean)
    folder = clean / APP
    stamp = folder / "_internal/companion/version.txt"
    exe = folder / EXE
    info = read_version_info_from_executable(str(exe))
    if (
        stamp.read_text(encoding="ascii") != version
        or info.ffi.toRaw() != windows_version(version).ffi.toRaw()
    ):
        raise ValueError("The executable and app must match the release version.")
    output = clean / "Test results"
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("SC2_", "PYTHON", "QT_", "VIRTUAL_ENV"))
    }
    system = os.environ["SYSTEMROOT"]
    env["PATH"] = os.pathsep.join([system + r"\System32", system])
    result = subprocess.run(
        [str(exe), "--smoke", str(output)],
        check=False,
        cwd=clean,
        env=env,
        timeout=120,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    report = output / "result.txt"
    message = report.read_text(encoding="utf-8") if report.exists() else "No smoke test result."
    if result.returncode or message != "PASS":
        raise RuntimeError(f"Packaged smoke test failed ({result.returncode}): {message}")
    print("Clean Windows ZIP smoke test passed.")


@contextmanager
def package_lock(folder):
    """Keep simultaneous builds from replacing one another's files."""
    from PySide6.QtCore import QLockFile

    lock = QLockFile(str(folder / "package.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        raise RuntimeError("Cannot lock the build folder. Check for another running package build.")
    try:
        yield
    finally:
        lock.unlock()


def build(version, zip_only):
    version_tuple(version)
    if sysconfig.get_platform() != "win-amd64" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use 64-bit CPython 3.12 for Windows.")
    build_root = ROOT / "build"
    build_root.mkdir(exist_ok=True)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    with package_lock(build_root), TemporaryDirectory(dir=build_root, prefix="package-") as temp:
        stage = Path(temp)
        bundle = freeze(stage, version)
        archive = stage / ZIP_NAME
        make_archive(bundle, archive)
        smoke(archive, version, stage)
        with archive.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        checksum = stage / (ZIP_NAME + ".sha256")
        checksum.write_text(f"{digest}  {ZIP_NAME}\n", encoding="ascii", newline="\n")
        if not zip_only:
            # Preserve developer-only files in dist. They are never used as ZIP inputs.
            shutil.copytree(bundle, dist / APP, dirs_exist_ok=True)
        for file in (archive, checksum):
            file.replace(dist / file.name)
        print(f"SC2 Companion {version}  {dist / ZIP_NAME}\nSHA-256  {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--zip-only", action="store_true")
    args = parser.parse_args()
    build(args.version, args.zip_only)
