"""Stable Windows releases use three non-negative, 16-bit integers."""

import re
import sys
import tomllib
from pathlib import Path

REPOSITORY = "joseppi/starcraft2-companion"
ZIP_NAME = "SC2Companion-Windows-x64.zip"


def version_tuple(text):
    if not isinstance(text, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", text
    ):
        raise ValueError("Expected MAJOR.MINOR.PATCH.")
    parts = tuple(map(int, text.split(".")))
    if max(parts) > 65535:
        raise ValueError("Windows version components must be at most 65535.")
    return parts


def current_version():
    here = Path(__file__).resolve().parent
    if getattr(sys, "frozen", False):
        value = (here / "version.txt").read_text(encoding="ascii").strip()
    else:
        with (here.parent / "pyproject.toml").open("rb") as stream:
            value = tomllib.load(stream)["project"]["version"]
    version_tuple(value)
    return value


VERSION = current_version()
