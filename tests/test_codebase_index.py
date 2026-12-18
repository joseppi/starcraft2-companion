"""Tests for the AST codebase index and navigation CLI."""

from pathlib import Path

from tools import codebase_index

ROOT = Path(__file__).resolve().parent.parent


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")


def _make_sample_repo(tmp_path: Path) -> Path:
    _write(tmp_path / "companion" / "__init__.py", "")
    _write(
        tmp_path / "companion" / "core.py",
        '"""Core domain helpers."""\n\n\nclass Registry:\n    def register(self, item):\n        return item\n\n\ndef load_state():\n    return {}\n',
    )
    _write(tmp_path / "companion" / "sub" / "__init__.py", "")
    _write(
        tmp_path / "companion" / "sub" / "worker.py",
        '"""Background worker."""\n\nfrom ..core import Registry\n\n\ndef run_job():\n    return Registry()\n',
    )
    _write(
        tmp_path / "tools" / "helper.py",
        '"""CLI helper."""\n\nfrom companion.sub.worker import run_job\n\n\ndef main():\n    return run_job()\n',
    )
    _write(
        tmp_path / "tests" / "test_sample.py",
        "from companion.core import load_state\nfrom companion.sub import worker\n\n\ndef test_ok():\n    assert load_state() == {}\n    assert worker\n",
    )
    return tmp_path


def test_build_and_check_roundtrip(tmp_path, capsys):
    repo = _make_sample_repo(tmp_path)

    assert codebase_index.main(["--root", str(repo), "check"]) == 1
    assert "MISSING" in capsys.readouterr().out

    assert codebase_index.main(["--root", str(repo), "build"]) == 0
    capsys.readouterr()

    index_file = repo / "docs" / "codebase-index.md"
    raw = index_file.read_bytes()
    assert b"\r\n" not in raw
    content = raw.decode("utf-8")
    assert "`core.py`" in content
    assert "`Registry`" in content
    assert "`test_sample.py`" in content

    assert codebase_index.main(["--root", str(repo), "check"]) == 0
    assert "OK:" in capsys.readouterr().out

    index_file.write_text(content + "\nstale\n", encoding="utf-8", newline="\n")
    assert codebase_index.main(["--root", str(repo), "check"]) == 1
    assert "STALE:" in capsys.readouterr().out


def test_find_returns_file_and_line_checkpoints(tmp_path, capsys):
    repo = _make_sample_repo(tmp_path)

    assert codebase_index.main(["--root", str(repo), "find", "register"]) == 0
    out = capsys.readouterr().out
    assert "companion/core.py:5" in out
    assert "Registry.register" in out

    assert codebase_index.main(["--root", str(repo), "find", "run_job"]) == 0
    out = capsys.readouterr().out
    assert "companion/sub/worker.py:6" in out


def test_outline_supports_path_and_dotted_module(tmp_path, capsys):
    repo = _make_sample_repo(tmp_path)

    assert codebase_index.main(["--root", str(repo), "outline", "companion/core.py"]) == 0
    out_path = capsys.readouterr().out
    assert "class Registry  L4-L6" in out_path
    assert "def register  L5-L6" in out_path
    assert "def load_state  L9-L10" in out_path

    assert codebase_index.main(["--root", str(repo), "outline", "companion.core"]) == 0
    out_mod = capsys.readouterr().out
    assert out_mod == out_path


def test_deps_resolves_relative_imports_importers_and_tests(tmp_path, capsys):
    repo = _make_sample_repo(tmp_path)

    assert codebase_index.main(["--root", str(repo), "deps", "companion/sub/worker.py"]) == 0
    out = capsys.readouterr().out
    assert "companion.core (companion/core.py)" in out
    assert "tools/helper.py" in out
    assert "tests/test_sample.py" in out


def test_checked_in_codebase_index_is_current():
    assert codebase_index.main(["--root", str(ROOT), "check"]) == 0
