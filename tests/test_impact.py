"""Exercise selection without depending on the developer's branch or profile."""

import subprocess

import pytest

from tools import test_impact as impact


@pytest.fixture
def repo(tmp_path):
    for path, source in {
        "companion/core.py": "from . import feature",
        "companion/feature.py": "from .core import value",
        "companion/orphan.py": "",
        "tests/test_first.py": "from companion import feature",
        "tests/test_second.py": "from test_first import helper",
        "tests/test_third.py": "import test_second",
        "tests/test_other.py": "",
    }.items():
        file = tmp_path / path
        file.parent.mkdir(exist_ok=True)
        file.write_text(source)
    return tmp_path


def test_transitive_cycles_and_test_helpers(repo):
    result = impact.select(repo, {"companion/core.py", "docs/codebase-index.md"})
    assert result["mode"] == "selected" and result["smoke"]
    assert result["targets"] == [
        "tests/test_first.py",
        "tests/test_second.py",
        "tests/test_third.py",
    ]
    tests = impact.select(repo, {"tests/test_second.py"})
    assert tests["targets"] == result["targets"][1:]
    assert not tests["smoke"]


@pytest.mark.parametrize(
    "path",
    [
        "uv.lock",
        "tools/test_impact.py",
        "companion/deleted.py",
        "companion/orphan.py",
        "tests/conftest.py",
        ".github/workflows/windows.yml",
        "companion/__init__.py",
    ],
)
def test_one_unmapped_change_forces_full_even_with_selected_tests(repo, path):
    result = impact.select(repo, {"tests/test_first.py", path})
    assert result["mode"] == "full" and result["smoke"]


def test_shared_fixture_and_invalid_graph(repo):
    (repo / "companion/service.py").write_text("from . import core")
    assert impact.select(repo, {"companion/core.py"})["mode"] == "full"
    (repo / "companion/service.py").write_text("from ???")
    assert impact.select(repo, {"tests/test_other.py"})["mode"] == "full"


def test_docs_and_unknown_base(repo, monkeypatch):
    docs = impact.select(repo, {"README.md", "docs/testing.md"})
    assert docs["mode"] == "docs" and not docs["smoke"]
    assert impact.select(repo, set())["mode"] == "full"

    def missing(*args):
        raise subprocess.CalledProcessError(1, "git merge-base")

    monkeypatch.setattr(impact, "git", missing)
    assert impact.plan(repo, "missing")["mode"] == "full"


def test_diff_includes_both_rename_paths_and_untracked_files(repo, monkeypatch):
    calls = []

    def git(root, *args):
        calls.append(args)
        return {"merge-base": "abc", "diff": "old.py\0new.py\0", "ls-files": "extra.py\0"}[args[0]]

    monkeypatch.setattr(impact, "git", git)
    assert impact.changes(repo, "base") == {"old.py", "new.py", "extra.py"}
    assert calls[0] == ("merge-base", "base", "HEAD")
    assert "--no-renames" in calls[1] and "abc" in calls[1]
    assert "--others" in calls[2]
