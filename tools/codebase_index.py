"""Zero-dependency AST-based codebase index and navigation CLI for SC2 Companion."""

from __future__ import annotations

import argparse
import ast
import shutil
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_OUTPUT = "docs/codebase-index.md"
SOURCE_ROOTS = ("companion", "tools")
TEST_ROOT = "tests"


@dataclass(frozen=True)
class FuncInfo:
    name: str
    lineno: int
    end_lineno: int


@dataclass(frozen=True)
class ClassInfo:
    name: str
    lineno: int
    end_lineno: int
    methods: tuple[FuncInfo, ...] = ()


@dataclass(frozen=True)
class ModuleInfo:
    rel_path: str
    module_name: str
    group: str
    loc: int
    summary: str
    classes: tuple[ClassInfo, ...] = ()
    functions: tuple[FuncInfo, ...] = ()
    imports: tuple[str, ...] = ()
    parse_error: str = ""
    is_init: bool = False
    is_test: bool = False


@dataclass
class RepoIndex:
    root: Path
    sources: list[ModuleInfo] = field(default_factory=list)
    tests: list[ModuleInfo] = field(default_factory=list)
    by_path: dict[str, ModuleInfo] = field(default_factory=dict)
    by_module: dict[str, ModuleInfo] = field(default_factory=dict)
    imported_by_source: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))
    covered_by_test: dict[str, list[str]] = field(default_factory=lambda: defaultdict(list))


def _path_to_module(rel_path: str) -> tuple[str, bool]:
    parts = list(Path(rel_path).with_suffix("").parts)
    is_init = bool(parts and parts[-1] == "__init__")
    if is_init:
        parts.pop()
    return ".".join(parts), is_init


def _first_docstring_line(tree: ast.AST) -> str:
    doc = ast.get_docstring(tree, clean=True)
    if not doc:
        return "-"
    for line in doc.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return "-"


def _extract_symbols(tree: ast.Module) -> tuple[tuple[ClassInfo, ...], tuple[FuncInfo, ...]]:
    classes: list[ClassInfo] = []
    functions: list[FuncInfo] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods: list[FuncInfo] = []
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.append(
                        FuncInfo(
                            name=child.name,
                            lineno=child.lineno,
                            end_lineno=child.end_lineno or child.lineno,
                        )
                    )
            classes.append(
                ClassInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=node.end_lineno or node.lineno,
                    methods=tuple(methods),
                )
            )
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.append(
                FuncInfo(
                    name=node.name,
                    lineno=node.lineno,
                    end_lineno=node.end_lineno or node.lineno,
                )
            )
    return tuple(classes), tuple(functions)


def _resolve_relative_base(module_name: str, is_init: bool, level: int, mod: str | None) -> str:
    parts = module_name.split(".") if module_name else []
    if not is_init and parts:
        parts = parts[:-1]
    drop = max(0, level - 1)
    if drop:
        parts = parts[:-drop] if drop <= len(parts) else []
    if mod:
        parts.extend(mod.split("."))
    return ".".join(parts)


def _extract_imports(
    tree: ast.Module,
    module_name: str,
    is_init: bool,
    known_modules: set[str],
) -> tuple[str, ...]:
    found: set[str] = set()
    internal_prefixes = (*SOURCE_ROOTS, TEST_ROOT)

    def _is_internal(name: str) -> bool:
        return any(name == p or name.startswith(f"{p}.") for p in internal_prefixes)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_internal(alias.name):
                    found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                base = _resolve_relative_base(module_name, is_init, node.level, node.module)
            else:
                base = node.module or ""
            if not base or not _is_internal(base):
                continue
            added_submodule = False
            for alias in node.names:
                if alias.name == "*":
                    continue
                candidate = f"{base}.{alias.name}"
                if candidate in known_modules:
                    found.add(candidate)
                    added_submodule = True
            if not added_submodule or base in known_modules:
                found.add(base)

    found.discard(module_name)
    return tuple(sorted(found))


def _filter_gitignored(root: Path, paths: list[Path]) -> list[Path]:
    if not paths or not (root / ".git").exists() or not shutil.which("git"):
        return paths
    proc = subprocess.run(
        [
            "git",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            *SOURCE_ROOTS,
            TEST_ROOT,
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return paths
    tracked = set(proc.stdout.splitlines())
    return [p for p in paths if p.relative_to(root).as_posix() in tracked]


def _scan_files(root: Path) -> tuple[list[Path], list[Path]]:
    source_files: list[Path] = []
    for folder in SOURCE_ROOTS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            source_files.append(path)

    test_files: list[Path] = []
    tests_dir = root / TEST_ROOT
    if tests_dir.is_dir():
        for path in sorted(tests_dir.glob("test_*.py")):
            if "__pycache__" in path.parts:
                continue
            test_files.append(path)
    return _filter_gitignored(root, source_files), _filter_gitignored(root, test_files)


def _parse_module(path: Path, root: Path, known_modules: set[str], is_test: bool) -> ModuleInfo:
    rel_path = path.relative_to(root).as_posix()
    module_name, is_init = _path_to_module(rel_path)
    group = Path(rel_path).parent.as_posix()
    text = path.read_text(encoding="utf-8", errors="replace")
    loc = len(text.splitlines())
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return ModuleInfo(
            rel_path=rel_path,
            module_name=module_name,
            group=group,
            loc=loc,
            summary=f"[parse error: line {exc.lineno or 0}]",
            parse_error=str(exc),
            is_init=is_init,
            is_test=is_test,
        )

    summary = _first_docstring_line(tree)
    classes, functions = _extract_symbols(tree)
    imports = _extract_imports(tree, module_name, is_init, known_modules)
    return ModuleInfo(
        rel_path=rel_path,
        module_name=module_name,
        group=group,
        loc=loc,
        summary=summary,
        classes=classes,
        functions=functions,
        imports=imports,
        is_init=is_init,
        is_test=is_test,
    )


def build_repo_index(root: Path) -> RepoIndex:
    root = root.resolve()
    source_files, test_files = _scan_files(root)
    known_modules: set[str] = set()
    for path in [*source_files, *test_files]:
        rel_path = path.relative_to(root).as_posix()
        mod_name, _ = _path_to_module(rel_path)
        if mod_name:
            known_modules.add(mod_name)

    index = RepoIndex(root=root)
    for path in source_files:
        info = _parse_module(path, root, known_modules, is_test=False)
        if (
            info.is_init
            and info.loc <= 2
            and not info.classes
            and not info.functions
            and info.summary == "-"
        ):
            continue
        index.sources.append(info)
        index.by_path[info.rel_path] = info
        if info.module_name:
            index.by_module[info.module_name] = info

    for path in test_files:
        info = _parse_module(path, root, known_modules, is_test=True)
        index.tests.append(info)
        index.by_path[info.rel_path] = info
        if info.module_name:
            index.by_module[info.module_name] = info

    for info in index.sources:
        for imp in info.imports:
            index.imported_by_source[imp].append(info.rel_path)

    for info in index.tests:
        for imp in info.imports:
            index.covered_by_test[imp].append(info.rel_path)

    return index


def _escape_md(text: str) -> str:
    return text.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _format_symbols(info: ModuleInfo, max_items: int = 5) -> str:
    names: list[str] = [c.name for c in info.classes]
    names.extend(f.name for f in info.functions if not f.name.startswith("_"))
    if not names:
        names.extend(f.name for f in info.functions)
    if not names:
        return "-"
    if len(names) <= max_items:
        return ", ".join(f"`{n}`" for n in names)
    shown = ", ".join(f"`{n}`" for n in names[:max_items])
    return f"{shown} +{len(names) - max_items}"


def _format_tests(test_paths: list[str], max_items: int = 3) -> str:
    if not test_paths:
        return "-"
    names = [Path(p).name for p in sorted(set(test_paths))]
    if len(names) <= max_items:
        return ", ".join(f"`{n}`" for n in names)
    shown = ", ".join(f"`{n}`" for n in names[:max_items])
    return f"{shown} +{len(names) - max_items}"


def render_index(root: Path) -> str:
    index = build_repo_index(root)
    groups: dict[str, list[ModuleInfo]] = defaultdict(list)
    for info in index.sources:
        groups[info.group].append(info)

    lines: list[str] = [
        "# Codebase Index",
        "",
        "> Auto-generated by `uv run --locked python tools/codebase_index.py build`. Do not edit by hand.",
        "> For targeted navigation, prefer `uv run --locked python tools/codebase_index.py find|outline|deps`.",
        "",
        (
            f"Indexed **{len(index.sources)}** source modules across `companion/` and `tools/` "
            f"(mapped against **{len(index.tests)}** test files in `tests/`)."
        ),
        "",
        "## Packages",
        "",
        "| Package | Modules | LOC |",
        "| --- | ---: | ---: |",
    ]

    for group in sorted(groups):
        mods = groups[group]
        total_loc = sum(m.loc for m in mods)
        anchor = group.replace("/", "")
        lines.append(f"| [`{group}/`](#{anchor}) | {len(mods)} | {total_loc} |")

    for group in sorted(groups):
        mods = sorted(groups[group], key=lambda m: m.rel_path)
        lines.extend(
            [
                "",
                f"## `{group}/`",
                "",
                "| Module | LOC | Summary | Key Symbols | Tests |",
                "| --- | ---: | --- | --- | --- |",
            ]
        )
        for info in mods:
            name = Path(info.rel_path).name
            summary = _escape_md(info.summary)
            if len(summary) > 100:
                summary = summary[:97].rstrip() + "..."
            symbols = _format_symbols(info)
            tests = _format_tests(index.covered_by_test.get(info.module_name, []))
            lines.append(f"| `{name}` | {info.loc} | {summary} | {symbols} | {tests} |")

    lines.append("")
    return "\n".join(lines)


def _resolve_target(index: RepoIndex, target: str) -> ModuleInfo | None:
    norm = target.strip().replace("\\", "/").lstrip("./")
    if norm in index.by_path:
        return index.by_path[norm]
    if norm in index.by_module:
        return index.by_module[norm]
    dotted = norm.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
    if dotted in index.by_module:
        return index.by_module[dotted]
    suffix_matches = [
        info for path, info in index.by_path.items() if path.endswith(f"/{norm}") or path == norm
    ]
    if len(suffix_matches) == 1:
        return suffix_matches[0]
    return None


def cmd_build(root: Path, output: str) -> int:
    out_path = root / output
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rendered = render_index(root)
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(rendered)
    print(f"Wrote {out_path.relative_to(root).as_posix()} ({len(rendered.splitlines())} lines).")
    return 0


def cmd_check(root: Path, output: str) -> int:
    out_path = root / output
    rel = out_path.relative_to(root).as_posix()
    if not out_path.is_file():
        print(
            f"MISSING: {rel} does not exist. Run: uv run --locked python tools/codebase_index.py build"
        )
        return 1
    with out_path.open("r", encoding="utf-8", newline="") as handle:
        existing = handle.read()
    expected = render_index(root)
    if existing.replace("\r\n", "\n") == expected.replace("\r\n", "\n"):
        print(f"OK: {rel} is up to date.")
        return 0
    print(f"STALE: {rel} is out of date. Run: uv run --locked python tools/codebase_index.py build")
    old_lines = existing.splitlines()
    new_lines = expected.splitlines()
    shown = 0
    for idx in range(max(len(old_lines), len(new_lines))):
        old_line = old_lines[idx] if idx < len(old_lines) else "<EOF>"
        new_line = new_lines[idx] if idx < len(new_lines) else "<EOF>"
        if old_line != new_line:
            print(f"  L{idx + 1}:")
            print(f"    - {old_line}")
            print(f"    + {new_line}")
            shown += 1
            if shown >= 5:
                break
    return 1


def cmd_outline(root: Path, target: str) -> int:
    index = build_repo_index(root)
    info = _resolve_target(index, target)
    if info is None:
        print(f"Module not found: {target}", file=sys.stderr)
        return 1
    print(f"{info.rel_path} ({info.loc} LOC) [{info.module_name}]")
    if info.summary != "-":
        print(f"  Doc: {info.summary}")
    if info.parse_error:
        print(f"  Parse error: {info.parse_error}")
        return 1
    for cls in info.classes:
        print(f"  class {cls.name}  L{cls.lineno}-L{cls.end_lineno}")
        for method in cls.methods:
            print(f"    def {method.name}  L{method.lineno}-L{method.end_lineno}")
    for func in info.functions:
        print(f"  def {func.name}  L{func.lineno}-L{func.end_lineno}")
    if not info.classes and not info.functions:
        print("  (no top-level classes or functions)")
    return 0


def cmd_deps(root: Path, target: str) -> int:
    index = build_repo_index(root)
    info = _resolve_target(index, target)
    if info is None:
        print(f"Module not found: {target}", file=sys.stderr)
        return 1
    print(f"{info.rel_path} [{info.module_name}]")
    print("  Imports (internal):")
    if info.imports:
        for imp in info.imports:
            resolved = index.by_module.get(imp)
            suffix = f" ({resolved.rel_path})" if resolved else ""
            print(f"    - {imp}{suffix}")
    else:
        print("    (none)")

    importers = sorted(set(index.imported_by_source.get(info.module_name, [])))
    print("  Imported by (source):")
    if importers:
        for path in importers:
            print(f"    - {path}")
    else:
        print("    (none)")

    tests = sorted(set(index.covered_by_test.get(info.module_name, [])))
    print("  Covered by (tests):")
    if tests:
        for path in tests:
            print(f"    - {path}")
    else:
        print("    (none)")
    return 0


def cmd_find(root: Path, query: str, limit: int) -> int:
    index = build_repo_index(root)
    needle = query.strip().casefold()
    if not needle:
        print("Query must not be empty.", file=sys.stderr)
        return 1

    matches: list[tuple[int, str]] = []

    for info in [*index.sources, *index.tests]:
        if needle in info.rel_path.casefold() or needle in info.summary.casefold():
            score = 0 if needle in Path(info.rel_path).stem.casefold() else 2
            matches.append(
                (score, f"{info.rel_path}:1  module  {info.module_name}  ({info.summary})")
            )
        for cls in info.classes:
            if needle in cls.name.casefold():
                score = 0 if cls.name.casefold() == needle else 1
                matches.append(
                    (
                        score,
                        f"{info.rel_path}:{cls.lineno}  class  {cls.name}  (L{cls.lineno}-L{cls.end_lineno})",
                    )
                )
            for method in cls.methods:
                full = f"{cls.name}.{method.name}"
                if needle in method.name.casefold() or needle in full.casefold():
                    score = 1 if method.name.casefold() == needle else 2
                    matches.append(
                        (
                            score,
                            f"{info.rel_path}:{method.lineno}  method  {full}  (L{method.lineno}-L{method.end_lineno})",
                        )
                    )
        for func in info.functions:
            if needle in func.name.casefold():
                score = 0 if func.name.casefold() == needle else 1
                matches.append(
                    (
                        score,
                        f"{info.rel_path}:{func.lineno}  def  {func.name}  (L{func.lineno}-L{func.end_lineno})",
                    )
                )

    matches.sort(key=lambda item: (item[0], item[1]))
    if not matches:
        print(f"No matches for '{query}'.")
        return 0
    for _, line in matches[:limit]:
        print(line)
    if len(matches) > limit:
        print(f"... ({len(matches) - limit} more matches; pass --limit {len(matches)} to see all)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="AST codebase index and navigation tool.")
    parser.add_argument(
        "--root",
        default=str(Path(__file__).resolve().parent.parent),
        help="Repository root directory.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Regenerate docs/codebase-index.md.")
    p_build.add_argument("--output", default=DEFAULT_OUTPUT)

    p_check = sub.add_parser("check", help="Verify docs/codebase-index.md is up to date.")
    p_check.add_argument("--output", default=DEFAULT_OUTPUT)

    p_find = sub.add_parser("find", help="Search modules, classes, methods, and functions.")
    p_find.add_argument("query")
    p_find.add_argument("--limit", type=int, default=30)

    p_outline = sub.add_parser("outline", help="Show classes, methods, and line ranges for a file.")
    p_outline.add_argument("target")

    p_deps = sub.add_parser("deps", help="Show internal imports, reverse importers, and tests.")
    p_deps.add_argument("target")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "build":
        return cmd_build(root, args.output)
    if args.command == "check":
        return cmd_check(root, args.output)
    if args.command == "find":
        return cmd_find(root, args.query, args.limit)
    if args.command == "outline":
        return cmd_outline(root, args.target)
    if args.command == "deps":
        return cmd_deps(root, args.target)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
