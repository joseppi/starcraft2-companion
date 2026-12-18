"""Build, audit and smoke-test the relocatable optional Windows bot worker archive."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import httpx

from companion.play import bot_pipe, bot_runtime, queenbot
from companion.version import VERSION
from tools.bundle import package_lock
from tools.notices import ROOT

PINNED_DIR = ROOT / "tools/bot_worker"
REQUIREMENTS = PINNED_DIR / "requirements.txt"
ZIP_NAME = bot_runtime.BOT_ZIP_NAME
ARCHIVE_LIMIT = 64 * 1024 * 1024

VENDOR_PINS = {
    "queenbot": (
        "AresSC2/QueenBot",
        "6dd547335f10c0e57a7b1dfaa3a94680fdccc698",
        "ed2dcbbd6b831d2e17b1811366bd78c519491bc0c394d1bf3558ac60c4f7265b",
        ("bot/",),
    ),
    "ares": (
        "AresSC2/ares-sc2",
        "bc405fca5c4b4b680038623b9f9db79f37d8405f",
        "4ec02f89237513c3c115be8831c70a866de97f137a273db3819fa6c0ea389fe5",
        ("src/ares/", "sc2_helper/"),
    ),
    "burny": (
        "august-k/python-sc2",
        "194cd34b0ac53aa387fda65c0fc3fc3ed7452697",
        "92c3d3fb9f22fe21cc2209258f39e8288e53bc7347d7ce77db57eb87eccac182",
        ("sc2/",),
    ),
    "mapanalyzer": (
        "spudde123/SC2MapAnalysis",
        "2e1d5bd73a408339f8c1acfb18823247c49ad765",
        "e7d0de227f8779c13b71cc2a23cfc61621ee9d9a52e9c354e6045dd03d1d444e",
        ("map_analyzer/",),
    ),
}

RUNTIME_ROOT_BINARIES = (
    "python.exe",
    "pythonw.exe",
    "python312.dll",
    "python3.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
)
COMPANION_FILES = (
    "companion/__init__.py",
    "companion/ladder.py",
    "companion/map_depot.py",
    "companion/sc2_paths.py",
    "companion/version.py",
    "companion/windows.py",
    "companion/play/__init__.py",
    "companion/play/bot_pipe.py",
    "companion/play/bot_runtime.py",
    "companion/play/client.py",
    "companion/play/ownership.py",
    "companion/play/paired.py",
    "companion/play/profiles.py",
    "companion/play/queenbot.py",
    "companion/play/replay_match.py",
)
REQUIRED = {
    "runtime/Scripts/python.exe",
    "runtime/Scripts/python312.dll",
    "runtime/Lib/os.py",
    "runtime/Lib/site-packages/queenbot_sources.pth",
    "scripts/queenbot_player.py",
    "scripts/replay_bots/player.py",
    "tools/queenbot_player.py",
    "tools/replay_bots/player.py",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "licenses/CPython.txt",
    "licenses/GPL-3.0-only.txt",
    *queenbot.PINS,
}
FORBIDDEN_PATTERNS = (
    re.compile(r"(^|/)pyvenv\.cfg$"),
    re.compile(r"(^|/)__editable__"),
    re.compile(r"(^|/)__pycache__/"),
    re.compile(r"\.pyc$"),
    re.compile(r"\.sc2map$"),
    re.compile(r"(^|/)cache/"),
    re.compile(r"(^|/)recovered-dark-orders\.json$"),
    re.compile(
        r"(^|/)runtime/lib/site-packages/(?:pyside6|shiboken6|pytest|pyinstaller)(?:[-/]|$)"
    ),
)


def _uv_executable() -> str:
    found = shutil.which("uv")
    if found:
        return found
    raise FileNotFoundError("uv is required on PATH to install worker wheels.")


def _copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)


def prepare_runtime(stage: Path, requirements: Path = REQUIREMENTS) -> None:
    """Create a self-contained, relocatable CPython 3.12 runtime without pyvenv.cfg."""
    base = Path(sys.base_prefix).resolve()
    runtime = stage / "runtime"
    scripts = runtime / "Scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    for name in RUNTIME_ROOT_BINARIES:
        src = base / name
        if not src.is_file():
            raise FileNotFoundError(f"Missing CPython binary: {src}")
        shutil.copy2(src, scripts / name)
    shutil.copytree(
        base / "DLLs",
        runtime / "DLLs",
        ignore=shutil.ignore_patterns("tcl*.dll", "tk*.dll", "_tkinter.pyd"),
    )
    shutil.copytree(
        base / "Lib",
        runtime / "Lib",
        ignore=shutil.ignore_patterns(
            "__pycache__",
            "*.pyc",
            "test",
            "tkinter",
            "idlelib",
            "turtledemo",
            "ensurepip",
            "venv",
            "site-packages",
        ),
    )
    site_packages = runtime / "Lib" / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            _uv_executable(),
            "pip",
            "install",
            "--python",
            str(scripts / "python.exe"),
            "--target",
            str(site_packages),
            "--no-deps",
            "--require-hashes",
            "--no-compile",
            "-r",
            str(requirements),
        ],
        check=True,
    )
    shutil.rmtree(site_packages / "bin", ignore_errors=True)
    (site_packages / "queenbot_sources.pth").write_text(
        "".join(
            f"../../../vendor/{path}\n"
            for path in ("queenbot", "burny", "ares", "ares/src", "mapanalyzer")
        ),
        encoding="ascii",
        newline="\n",
    )


def _fetch_pin_archive(name: str, cache_dir: Path | None) -> bytes:
    repo, commit, expected, _ = VENDOR_PINS[name]
    cached = cache_dir / f"{name}-{commit[:12]}.zip" if cache_dir else None
    if cached and cached.is_file():
        data = cached.read_bytes()
        if sha256(data).hexdigest() == expected:
            return data
    url = f"https://codeload.github.com/{repo}/zip/{commit}"
    with httpx.Client(timeout=120, follow_redirects=True) as client:
        response = client.get(url, headers={"User-Agent": f"SC2Companion/{VERSION}"})
        response.raise_for_status()
        data = response.content
    if len(data) > ARCHIVE_LIMIT or sha256(data).hexdigest() != expected:
        raise ValueError(f"Source archive digest mismatch for {name}.")
    if cached:
        cached.parent.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix(".zip.tmp")
        tmp.write_bytes(data)
        tmp.replace(cached)
    return data


def extract_vendors(stage: Path, cache_dir: Path | None) -> None:
    """Materialize only verified, pinned upstream modules into <stage>/vendor/."""
    vendor_root = stage / "vendor"
    for name, (repo, commit, _, modules) in VENDOR_PINS.items():
        archive_bytes = _fetch_pin_archive(name, cache_dir)
        prefix = f"{repo.split('/')[1]}-{commit}/"
        dest_base = (vendor_root / name).resolve()
        from io import BytesIO

        with ZipFile(BytesIO(archive_bytes)) as archive:
            for member in archive.infolist():
                if member.is_dir() or not member.filename.startswith(prefix):
                    continue
                rel = member.filename.removeprefix(prefix)
                if rel not in {
                    "LICENSE",
                    "README.md",
                    "pyproject.toml",
                    "poetry.lock",
                    "config.yml",
                    "zerg_builds.yml",
                } and not (
                    rel.startswith(modules)
                    and rel.endswith((".py", ".yml", ".cp312-win_amd64.pyd"))
                ):
                    continue
                dest = (dest_base / rel).resolve()
                if not dest.is_relative_to(dest_base):
                    raise ValueError(f"Invalid source path in {name}: {rel}")
                data = archive.read(member)
                if rel == "sc2/ids/unit_typeid.py":
                    anchor = b"    COLLAPSIBLEROCKTOWERRAMPRIGHTGREEN = 2004"
                    if data.count(anchor) != 1 or b" = 2009" in data:
                        raise ValueError("Unexpected unit ID table in python-sc2.")
                    data = data.replace(
                        anchor, anchor + b"\n    XELNAGATOWERRANGEINDICATORDUMMY = 2009"
                    )
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)


def stage_workspace_files(stage: Path) -> None:
    """Copy pinned worker scripts, pure-Python companion helpers and notices."""
    for rel, expected in queenbot.PINS.items():
        src = PINNED_DIR / rel
        data = src.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Pinned worker asset changed checksum: {rel}")
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    worker_scripts = [
        *(ROOT / "tools").glob("queenbot_*.py"),
        *(ROOT / "tools/replay_bots").glob("*.py"),
    ]
    for src in worker_scripts:
        rel_tools = src.relative_to(ROOT / "tools")
        _copy_file(src, stage / "scripts" / rel_tools)
        _copy_file(src, stage / "tools" / rel_tools)

    for rel in COMPANION_FILES:
        _copy_file(ROOT / rel, stage / rel)
    for src in (ROOT / "companion/opponents").glob("*.py"):
        _copy_file(src, stage / src.relative_to(ROOT))

    _copy_file(ROOT / "LICENSE", stage / "LICENSE")
    _copy_file(ROOT / "THIRD_PARTY_NOTICES.md", stage / "THIRD_PARTY_NOTICES.md")
    _copy_file(ROOT / "licenses/GPL-3.0-only.txt", stage / "licenses/GPL-3.0-only.txt")
    base = Path(sys.base_prefix).resolve()
    license_file = next(
        (base / p for p in ("LICENSE.txt", "LICENSE") if (base / p).is_file()), None
    )
    if not license_file:
        raise FileNotFoundError("Cannot locate CPython license under sys.base_prefix.")
    _copy_file(license_file, stage / "licenses/CPython.txt")


def audit_names(names: list[str]) -> None:
    """Verify the BotWorker ZIP contains all required runtime files and no host leftovers."""
    seen: set[str] = set()
    missing = set(REQUIRED)
    for name in names:
        parts = PurePosixPath(name).parts
        if (
            not parts
            or ".." in parts
            or "\\" in name
            or ":" in name
            or "/".join(parts) != name
            or name.casefold() in seen
        ):
            raise ValueError(f"Unexpected worker archive path: {name}")
        lowered = name.casefold()
        for pattern in FORBIDDEN_PATTERNS:
            if pattern.search(lowered):
                raise ValueError(f"Forbidden worker archive entry: {name}")
        seen.add(lowered)
        missing.discard(name)
    if missing:
        raise ValueError(f"Missing worker files: {sorted(missing)}")


def make_archive(bundle: Path, archive: Path) -> None:
    """Write a deterministic, audited ZIP archive for BotWorker."""
    files = sorted((p for p in bundle.rglob("*") if p.is_file()), key=Path.as_posix)
    names = [path.relative_to(bundle).as_posix() for path in files]
    audit_names(names)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as out:
        for path, name in zip(files, names, strict=True):
            if path.is_symlink() or not path.resolve().is_relative_to(bundle.resolve()):
                raise ValueError(f"File outside worker staging dir: {name}")
            info = ZipInfo(name)
            info.compress_type = ZIP_DEFLATED
            with path.open("rb") as source, out.open(info, "w") as target:
                shutil.copyfileobj(source, target)


def clean_env(profile: Path) -> dict[str, str]:
    """Build an isolated environment matching a clean Windows user with no dev Python."""
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("SC2_", "PYTHON", "QT_", "VIRTUAL_ENV", "UV_"))
    }
    system = os.environ["SYSTEMROOT"]
    env["PATH"] = os.pathsep.join([system + r"\System32", system])
    env["SC2_COMPANION_HOME"] = str(profile)
    return env


def smoke(archive: Path, stage: Path) -> None:
    """Extract BotWorker cleanly and exercise isolated imports + all-race bot_pipe startup."""
    clean = stage / "Clean BotWorker install"
    bot_runtime.safe_extract_zip(archive, clean)
    if not bot_runtime._has_worker(clean, clean / "scripts"):
        raise RuntimeError("Extracted BotWorker failed _has_worker check.")
    for rel, expected in queenbot.PINS.items():
        if sha256((clean / rel).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Extracted worker hash mismatch for {rel}.")

    profile = stage / "Clean Worker Profile"
    profile.mkdir(parents=True, exist_ok=True)
    env = clean_env(profile)
    python_exe = str(clean / "runtime/Scripts/python.exe")

    import_check = (
        "import importlib.util, pathlib, sys; "
        f"rt = pathlib.Path({str(clean / 'runtime')!r}).resolve(); "
        "assert pathlib.Path(sys.prefix).resolve() == rt, sys.prefix; "
        "assert pathlib.Path(sys.base_prefix).resolve() == rt, sys.base_prefix; "
        "sys.path[:0] = [str(rt.parent)]; "
        "import numpy, scipy.spatial, sklearn, cython_extensions, ares, bot, sc2, map_analyzer; "
        "from candidate_roles import OpeningRoles; "
        "from tools import queenbot_placement; "
        "from tools.replay_bots import adapt, director, queens; "
        "from companion.play import bot_pipe; "
        "spec = importlib.util.spec_from_file_location('qp', "
        f"{str(clean / 'scripts/queenbot_player.py')!r}); "
        "mod = importlib.util.module_from_spec(spec); "
        "spec.loader.exec_module(mod); "
        "assert OpeningRoles and queenbot_placement and hasattr(mod, 'main')"
    )
    probe = subprocess.run(
        [python_exe, "-I", "-B", "-c", import_check],
        cwd=profile,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if probe.returncode:
        raise RuntimeError(
            f"BotWorker isolated import smoke failed ({probe.returncode}):\n"
            f"{probe.stdout}\n{probe.stderr}"
        )

    player_script = str((clean / "scripts/replay_bots/player.py").resolve())
    for race in ("Terran", "Zerg", "Protoss"):
        match_dir = stage / f"match-{race.lower()}"
        match_dir.mkdir(parents=True, exist_ok=True)
        (match_dir / "plan.json").write_text(json.dumps({"race": race}), encoding="utf-8")
        (match_dir / "session.json").write_text(
            json.dumps({"step": 4, "stepped": False, "paced": False}), encoding="utf-8"
        )
        proc = subprocess.Popen(
            [python_exe, "-I", "-B", player_script],
            cwd=match_dir,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            assert proc.stdout is not None and proc.stdin is not None
            ready = bot_pipe.read(proc.stdout)
            proc.stdin.close()
            _, stderr = proc.communicate(timeout=30)
        except Exception:
            proc.kill()
            proc.wait()
            raise
        if ready != bot_pipe.READY or proc.returncode != 0:
            raise RuntimeError(
                f"BotWorker {race} startup smoke failed (rc={proc.returncode}, ready={ready!r}):\n"
                f"{stderr.decode('utf-8', errors='replace')}"
            )
    print("Clean Windows BotWorker ZIP smoke test passed.")


def build(*, zip_only: bool = True, cache_dir: Path | None = None) -> Path:
    """Build, smoke-test and write dist/SC2Companion-BotWorker-Windows-x64.zip + .sha256."""
    if sysconfig.get_platform() != "win-amd64" or sys.version_info[:2] != (3, 12):
        raise RuntimeError("Use 64-bit CPython 3.12 for Windows.")
    build_root = ROOT / "build"
    build_root.mkdir(exist_ok=True)
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    resolved_cache = cache_dir if cache_dir is not None else build_root / "bot-worker-cache"
    with package_lock(build_root), TemporaryDirectory(dir=build_root, prefix="worker-") as temp:
        stage = Path(temp)
        bundle = stage / "worker"
        prepare_runtime(bundle)
        extract_vendors(bundle, resolved_cache)
        stage_workspace_files(bundle)
        archive = stage / ZIP_NAME
        make_archive(bundle, archive)
        smoke(archive, stage)
        with archive.open("rb") as file:
            digest = hashlib.file_digest(file, "sha256").hexdigest()
        checksum = stage / f"{ZIP_NAME}.sha256"
        checksum.write_text(f"{digest}  {ZIP_NAME}\n", encoding="ascii", newline="\n")
        if not zip_only:
            target = dist / bot_runtime.BOT_FOLDER_NAME
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(bundle, target)
        for file in (archive, checksum):
            file.replace(dist / file.name)
        print(f"{ZIP_NAME}  {dist / ZIP_NAME}\nSHA-256  {digest}")
    return dist / ZIP_NAME


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zip-only", action="store_true", help="Write ZIP and checksum only.")
    args = parser.parse_args(argv)
    build(zip_only=args.zip_only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
