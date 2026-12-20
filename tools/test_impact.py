"""Select pytest files from a Git diff and the current Python dependency graph."""

import argparse
import ast
import json
import subprocess
from collections import defaultdict
from pathlib import Path

from tools.codebase_index import build_repo_index

ROOT = Path(__file__).resolve().parents[1]


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, encoding="utf-8").rstrip("\n")


def changes(root, base):
    start = git(root, "merge-base", base, "HEAD")
    paths = git(root, "diff", "--no-renames", "--name-only", "-z", start, "--")
    extra = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    return set((paths + extra).split("\0")) - {""}


def full(reason):
    return {"mode": "full", "targets": [], "smoke": True, "reason": reason}


def select(root, paths):
    if not paths:
        return full("No changes detected")
    code = set()
    for path in sorted(paths):
        if path.startswith("docs/") and path.endswith(".md"):
            continue
        if path in {"README.md", "CONTRIBUTING.md", "CONTEXT.md", "CHANGELOG.md"}:
            continue
        if (
            not path.endswith(".py")
            or path.endswith(("/__init__.py", "/__main__.py", "/conftest.py"))
            or path.startswith(("tools/", "companion/version.py"))
            or not (root / path).is_file()
        ):
            return full(f"Shared, removed or unknown input: {path}")
        code.add(path)
    if not code:
        return {"mode": "docs", "targets": [], "smoke": False, "reason": "Documentation only"}

    index = build_repo_index(root)
    if any(info.parse_error for info in index.by_path.values()):
        return full("Incomplete import graph")
    users = defaultdict(set)
    for info in index.by_path.values():
        for name in info.imports:
            if name in index.by_module:
                users[index.by_module[name].rel_path].add(info.rel_path)

    # Pytest puts tests/ on sys.path, so sibling helpers also use bare imports.
    for test in index.tests:
        tree = ast.parse((root / test.rel_path).read_bytes())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            elif isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            else:
                continue
            for name in names:
                if name.startswith("test_"):
                    users[f"tests/{name}.py"].add(test.rel_path)

    targets = set()
    for path in sorted(code):
        seen = set()
        todo = [path]
        while todo:
            current = todo.pop()
            if current not in seen:
                seen.add(current)
                todo.extend(users[current])
        if path not in index.by_path or "companion/service.py" in seen:
            return full(f"Unindexed module or shared service fixture: {path}")
        affected = {p for p in seen if index.by_path[p].is_test}
        if not affected:
            return full(f"No known tests for {path}")
        targets.update(affected)
    return {
        "mode": "selected",
        "targets": sorted(targets),
        "smoke": any(p.startswith("companion/") for p in code),
        "reason": f"{len(targets)} of {len(index.tests)} test files affected",
    }


def plan(root, base):
    try:
        return select(root, changes(root, base))
    except (OSError, UnicodeError, subprocess.CalledProcessError, SyntaxError, ValueError) as exc:
        return full(f"Impact analysis unavailable: {exc}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/develop")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    print(json.dumps(full("Full regression") if args.full else plan(ROOT, args.base)))


if __name__ == "__main__":
    main()
