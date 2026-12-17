"""Bind private SC2 results to the worker and dependencies that actually ran."""

import hashlib
import json

# Separate from the plan schema. Compatible plans survive a controller update.
FORMAT = 1
PLAY_STEP = 4
# Exclude tooling which never runs in the game. New worker modules are included by default.
AUTHORING = frozenset(
    {
        "audit.py",
        "map_audit.py",
        "observe.py",
        "offline.py",
        "prepare.py",
        "review.py",
        "verify.py",
        "measure.py",
    }
)
RUNTIME_FILES = frozenset(
    {
        ".py",
        ".pyd",
        ".dll",
        ".so",
        ".pth",
        ".npy",
        ".npz",
        ".yaml",
        ".yml",
        ".toml",
        ".json",
        ".ini",
        ".cfg",
    }
)


def sources(project):
    """Files copied into the private workers' common, isolated source tree."""
    return sorted(
        {
            *(p for p in (project / "tools/replay_bots").rglob("*.py") if p.name not in AUTHORING),
            *(project / "tools").glob("queenbot*.py"),
            *(project / "companion/opponents").rglob("*.py"),
            project / "companion/__init__.py",
            *(
                project / "companion/play" / f"{name}.py"
                for name in (
                    "__init__",
                    "bot_pipe",
                    "client",
                    "ownership",
                    "paired",
                    "queenbot",
                    "replay_match",
                )
            ),
        },
        key=lambda p: p.relative_to(project).as_posix(),
    )


def manifest(root, files):
    result = []
    for path in files:
        with path.open("rb") as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        result.append([path.relative_to(root).as_posix(), checksum])
    return result


def runtime_files(root):
    """Include actual Ares, QueenBot, BurnySC2, MapAnalyzer, config and native extensions."""
    files = {
        root / "worker-requirements.txt",
        root / "runtime/pyvenv.cfg",
        root / "runtime/Scripts/python.exe",
        *(p for p in root.iterdir() if p.suffix.casefold() in RUNTIME_FILES and p.is_file()),
    }
    for name in ("opening", "vendor", "runtime/Lib/site-packages"):
        for folder, dirs, names in (root / name).walk(on_error=raise_error):
            dirs[:] = [d for d in dirs if d not in {"__pycache__", ".git", ".pytest_cache"}]
            for filename in names:
                path = folder / filename
                if path.suffix.casefold() in RUNTIME_FILES or filename == "METADATA":
                    files.add(path)
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def raise_error(error):
    # A partial directory listing must never match a tested environment.
    raise error


def fingerprint(source, runtime, step):
    data = json.dumps([FORMAT, step, source, runtime], separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode()).hexdigest()


def snapshot(project, runtime, step=PLAY_STEP):
    return fingerprint(
        manifest(project, sources(project)), manifest(runtime, runtime_files(runtime)), step
    )


def current():
    """Called lazily. Old proofs are playable even without an identifiable runtime."""
    from companion.play import queenbot

    try:
        return snapshot(queenbot.PROJECT, queenbot.ROOT)
    except OSError:
        return None
