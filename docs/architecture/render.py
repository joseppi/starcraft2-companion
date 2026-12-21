"""Check the UML reading list and source symbols. Optionally render a local HTML guide."""

import argparse
import hashlib
import re
import subprocess
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from tools.codebase_index import build_repo_index

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# PlantUML 1.2025.4, for reproducible local rendering only.
JAR_SHA256 = "1e7964277a6c3907c640af5d584364d42a2ec86aae7d608ea52d2f45fb281c13"


@dataclass(frozen=True)
class View:
    name: str
    title: str
    summary: str
    sources: list[str]


def source_locations():
    """Resolve names against the working tree, so line shifts need no diagram edits."""
    symbols = {}
    for module in build_repo_index(ROOT).sources:
        for item in (*module.classes, *module.functions):
            symbols[f"{module.rel_path}:{item.name}"] = item.lineno
        for cls in module.classes:
            for method in cls.methods:
                symbols[f"{module.rel_path}:{cls.name}.{method.name}"] = method.lineno
    return symbols


def read_views():
    guide = (HERE / "README.md").read_text(encoding="utf-8")
    names = re.findall(r"\]\(([\w-]+\.puml)\)", guide)
    if not names or names != sorted(file.name for file in HERE.glob("*.puml")):
        raise ValueError("List every .puml file once in the README, in filename order.")

    symbols = source_locations()
    views = []
    for name in names:
        lines = (HERE / name).read_text(encoding="utf-8").splitlines()
        if len(lines) < 6 or lines[0] != "@startuml" or lines[-1] != "@enduml":
            raise ValueError(f"{name} must contain a complete PlantUML view.")
        if any(not line.startswith("' ") for line in lines[1:4]):
            raise ValueError(f"{name} needs title, summary and source comments after @startuml.")
        title, summary, references = (line[2:].strip() for line in lines[1:4])
        if not (title and summary and references):
            raise ValueError(f"Empty header in {name}")
        sources = []
        for reference in references.split():
            if reference not in symbols:
                raise ValueError(f"{name} refers to an unknown symbol: {reference}")
            path, symbol = reference.split(":")
            sources.append(f"{path}:{symbols[reference]}  {symbol}")
        views.append(View(Path(name).stem, title, summary, sources))
    return views


def index_html(views):
    links, sections = [], []
    for view in views:
        name, title = view.name, escape(view.title)
        links.append(f'<a href="#{name}"><b>{name[:2]}</b> {title}</a>')
        sources = "".join(f"<li><code>{escape(src)}</code></li>" for src in view.sources)
        sections.append(f"""
<section id="{name}">
  <a class="back" href="#index">All views ↑</a>
  <h2>{name[:2]} · {title}</h2><p>{escape(view.summary)}</p>
  <a href="{name}.svg"><img src="{name}.svg" alt="{title} — open full size"></a>
  <details><summary>Source locations ({len(view.sources)})</summary><ul>{sources}</ul></details>
</section>""")
    return (
        """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>SC2 Companion · Architecture</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:1220px;padding:2vw;background:#eef4f7;
color:#14354d;font:16px/1.5 "Segoe UI",sans-serif}header,section{background:white;
padding:clamp(16px,3vw,40px);margin-bottom:24px;border-top:4px solid #16665c}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,290px),1fr));gap:10px}
nav a{padding:10px;background:#edf7f6}a,summary,b{color:#145c56;cursor:pointer}
a:hover,summary:hover{color:#963e1a}b{margin-right:8px}.back{float:right}h1,h2{line-height:1.2;
margin:0 0 16px}p{max-width:86ch}img{display:block;max-width:100%;margin:24px auto}
li{overflow-wrap:anywhere}code{white-space:pre-wrap}@media print{section{break-before:page}
img{max-height:70vh}.back{display:none}}
</style>
<body><header id="index"><h1>SC2 Companion architecture</h1>
<p>Start with processes and packages, then follow the data or a player action.
Open a diagram for a full-size view. Expand its source locations to find the code.</p>
<nav>"""
        + "".join(links)
        + "</nav></header>"
        + "".join(sections)
        + "</body></html>"
    )


def render(views, jar, output):
    if output.is_relative_to(ROOT):
        raise ValueError("Choose an output directory outside the checkout.")
    with jar.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != JAR_SHA256:
        raise ValueError("Expected the PlantUML 1.2025.4 JAR listed in the README.")

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        subprocess.run(
            [
                "java",
                "-Djava.awt.headless=true",
                "-DPLANTUML_SECURITY_PROFILE=ALLOWLIST",
                f"-Dplantuml.allowlist.path={HERE}",
                "-jar",
                str(jar),
                "-charset",
                "UTF-8",
                "-failfast2",
                "-nometadata",
                "-tsvg",
                "-o",
                temp,
                "*.puml",
            ],
            cwd=HERE,
            check=True,
        )
        for view in views:
            svg = Path(temp) / f"{view.name}.svg"
            root = ElementTree.parse(svg).getroot()
            if (
                root.tag != "{http://www.w3.org/2000/svg}svg"
                or not root.get("viewBox")
                or root.get("data-diagram-type") == "ERROR"
            ):
                raise ValueError(f"Invalid diagram: {view.name}")
        for view in views:
            (Path(temp) / f"{view.name}.svg").replace(output / f"{view.name}.svg")
    (output / "index.html").write_text(index_html(views), encoding="utf-8")
    print(output / "index.html")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="Local PlantUML JAR")
    parser.add_argument("--out", type=Path, help="Directory for index.html and SVG files")
    args = parser.parse_args()
    if bool(args.jar) != bool(args.out):
        parser.error("Supply both --jar and --out to render, or neither to check sources.")
    views = read_views()
    print(f"Checked {len(views)} views and {sum(len(v.sources) for v in views)} source references.")
    if args.jar:
        render(views, args.jar.resolve(), args.out.resolve())


if __name__ == "__main__":
    main()
