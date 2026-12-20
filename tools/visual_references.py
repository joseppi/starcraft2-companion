"""Render and compare local Companion screenshots, without accessing the Windows desktop."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from tools import replay_references as refs

OUTPUT = refs.ROOT / "previews/reference"
DISPLAYS = {
    "1080p": (1920, 1080, 1),
    "1440p": (2560, 1440, 1),
    "4k": (3840, 2160, 1),
    "4k-150": (3840, 2160, 1.5),
}
SCENES = (
    "discover",
    "library",
    "expanded",
    "loss",
    "recall",
    "setup",
    "import",
    "review",
    "settings",
    "overlay",
    "loading",
)


def seed_catalog(folder):
    """Use the same two-player verification and index as the live ticket list."""
    from companion.browsing.extract import Ineligible
    from companion.browsing.match_data import import_file
    from companion.browsing.store import BrowseStore
    from companion.discovery import EVENTS

    store = BrowseStore(folder)
    for event_id in ("hsc28", "hsc29"):
        for digest in sorted(set(EVENTS[event_id].files.values()) & refs.PLAYERS.keys()):
            try:
                import_file(store, refs.checked(digest), expected=digest)
            except Ineligible:
                # The reference set also contains a rejected eight-worker game.
                continue


def render(display, dest):
    """Run in a fresh process per display. Qt reads screen metrics at initialization."""
    width, height, scale = DISPLAYS[display]
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        screen = {
            "name": "QA",
            "x": 0,
            "y": 0,
            "width": width,
            "height": height,
            "logicalDpi": 96,
            "logicalBaseDpi": 96,
            "dpr": 1,
        }
        (folder / "display.json").write_text(json.dumps({"screens": [screen]}))
        # The platform plugin splits options at colons, including a Windows drive prefix.
        previous = Path.cwd()
        try:
            os.chdir(folder)
            os.environ.update(
                SC2_COMPANION_HOME=str(folder),
                QT_QPA_PLATFORM="offscreen:configfile=display.json",
                QT_QPA_FONTDIR=str(Path(os.environ["WINDIR"]) / "Fonts"),
                QT_SCALE_FACTOR=str(scale),
            )
            render_window(folder, dest, width, height)
        finally:
            os.chdir(previous)


def render_window(folder, dest, width, height):
    from PySide6.QtGui import QPainter
    from PySide6.QtWidgets import QApplication

    from companion.app import wait_for_tickets
    from companion.browsing.match_data import import_file
    from companion.dialogs import Preferences, Review
    from companion.planning.reference import original
    from companion.planning.spec import LOOPS
    from companion.service import Service
    from companion.starters import starter_openings
    from companion.window import Window

    app = QApplication([])
    if app.platformName() != "offscreen":
        raise RuntimeError("The offscreen platform is required")
    app.setApplicationName("SC2 Companion")
    app.setStyle("Fusion")
    app.setCursorFlashTime(0)
    seed_catalog(folder)
    service = Service(folder / "library.sqlite", starters=starter_openings())
    window = Window(service, False)
    window.scan_replays = False
    window.timer.stop()
    window.resize(app.primaryScreen().size())
    window.show()
    preview = window.preview

    def settle():
        for _ in range(4):
            app.processEvents()
        window.timer.stop()

    def grab(name, base=window, *layers):
        settle()
        # Compose just the app's own widgets, including any modal dialog.
        image = base.grab()
        if (image.width(), image.height()) != (width, height):
            raise ValueError(f"{name}: unexpected resolution {image.size()}")
        with QPainter(image) as painter:
            for layer in layers:
                painter.drawPixmap(layer.pos() - base.pos(), layer.grab())
        if not image.save(str(dest / f"{name}.png")):
            raise OSError(f"Cannot save {name}")

    def dialog(widget, name):
        widget.show()
        settle()
        widget.move(
            (window.width() - widget.width()) // 2, (window.height() - widget.height()) // 2
        )
        grab(name, window, widget)
        widget.reject()
        settle()

    try:
        settle()
        page = window.show_tickets(False, replays=True)
        wait_for_tickets(app, page)
        if not page.selected or page.stack.currentWidget() != page.details:
            raise ValueError("No matching tournament game")
        grab("discover")
        window.show_library()
        window.goal.click()
        preview.production.clear_flash()
        preview.history.fade()
        grab("library")
        preview.bases.click()
        window.library.toggle.click()
        grab("expanded")
        window.library.reopen.click()
        preview.bases.click()
        # Select the actual seven-minute game so the header and the 6:45
        # casualty frame describe the same recording and practice cutoff.
        extended = service.save(original())
        window.tick()
        settle()
        preview.jump_time(9078 / LOOPS)
        preview.production.clear_flash()
        preview.history.fade()
        preview.history.horizontalScrollBar().setValue(0)
        if "Marine" not in preview.production.losses:
            raise ValueError("Missing loss indicator in Game 5")
        grab("loss")
        service.choose(1)
        service.delete(extended)
        window.tick()
        settle()
        preview.recall.click()
        grab("recall")
        preview.drill.exit.click()
        window.activate.click()
        settle()
        window.maps.finish_transfer()
        for key, build in service.builds.items():
            window.maps.transfer(key, "", build.matchup)
        grab("setup")
        match = import_file(window.browsing.store, refs.checked(refs.GAME5_HASH))
        replays = window.show_tickets(False, replays=True, key=match.origin, preview=match)
        wait_for_tickets(app, replays)
        grab("import")
        window.show_library()
        settle()
        review = Review(window, [service.get(1)], 1)
        review.resize(round(window.width() * 0.83), round(window.height() * 0.82))
        dialog(review, "review")
        settings = Preferences(window)
        settings.show()
        settle()
        settings.move(
            (window.width() - settings.width()) // 2, (window.height() - settings.height()) // 2
        )
        grab("settings", window, settings)
        settings.move(40, 40)
        settings.test.click()
        settle()
        window.overlay.seek(123)
        grab("overlay", settings.backdrop, window.overlay, settings)
        settings.test_loading.click()
        settle()
        grab("loading", window.match_overlay.scene)
        window.match_overlay.stop_test()
        settings.reject()
    finally:
        window.shutdown()
        window.close()
        service.engine.dispose()


def pixel_digest(file):
    """Compare rendered pixels, independent of PNG compression and metadata."""
    from PySide6.QtGui import QImage

    image = QImage(str(file)).convertToFormat(QImage.Format.Format_RGBA8888)
    if image.isNull():
        raise ValueError(f"Missing or invalid image: {file}")
    digest = hashlib.sha256(f"{image.width()}x{image.height()}:".encode())
    digest.update(image.constBits())
    return digest.hexdigest()


def manifest(folder):
    return {
        f"{display}/{scene}.png": pixel_digest(folder / display / f"{scene}.png")
        for display in DISPLAYS
        for scene in SCENES
    }


def identity(images):
    return hashlib.sha256(json.dumps(images, sort_keys=True).encode()).hexdigest()[:16]


def review_page(folder, key):
    links = []
    for scene in SCENES:
        shots = "".join(
            f'<a href="{d}/{scene}.png"><img loading="lazy" src="{d}/{scene}.png" alt="{scene} {d}">{d}</a>'
            for d in DISPLAYS
        )
        links.append(f"<h2>{scene.title()}</h2><section>{shots}</section>")
    (folder / "index.html").write_text(
        f"""<!doctype html><meta charset="utf-8">
<title>Companion · {key}</title>
<style>body{{margin:3%;background:#0d141e;color:#eef6ff;font:16px Segoe UI,sans-serif}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(380px,100%),1fr));gap:16px}}
img{{width:100%;display:block;border:1px solid #354960;margin-bottom:8px}}
a{{color:#69e3cb}}h2{{margin:2em 0 .4em}}</style>
<h1>SC2 Companion · {key}</h1>Open a screenshot to inspect it at full resolution.
{"".join(links)}""",
        encoding="utf-8",
    )


def capture():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp:
        folder = Path(tmp) / "screens"
        for display in DISPLAYS:
            dest = folder / display
            subprocess.run(
                [sys.executable, "-m", "tools.visual_references", "_render", display, str(dest)],
                check=True,
                cwd=refs.ROOT,
                timeout=120,
            )
        images = manifest(folder)
        key = identity(images)
        target = OUTPUT / key
        if not target.exists():
            review_page(folder, key)
            folder.rename(target)
        elif manifest(target) != images:
            raise ValueError(f"Existing reference was modified: {target}")
        print(f"Captured {len(images)} screenshots: {target / 'index.html'}")
        return key, images


def reference(key):
    if not re.fullmatch("[0-9a-f]{16}", key):
        raise ValueError("Expected the 16-digit screenshot ID printed by capture")
    images = manifest(OUTPUT / key)
    if identity(images) != key:
        raise ValueError("Stored images have changed since capture")
    return images


def compare(key, baseline, new, images):
    """Keep the original image available for a direct visual comparison."""
    changed = [name for name in baseline if images[name] != baseline[name]]
    if not changed:
        return None
    page = OUTPUT / f"{key}-vs-{new}.html"
    sections = []
    for name in changed:
        sections.append(
            f'<h2>{name}</h2><section tabindex="0">'
            f'<img src="{key}/{name}" alt="Reference"><img src="{new}/{name}" alt="New">'
            f'</section><a href="{key}/{name}">Reference</a> · <a href="{new}/{name}">New</a>'
        )
    page.write_text(
        f"""<!doctype html><meta charset="utf-8"><title>Changed screens</title>
<style>body{{margin:3%;background:#0d141e;color:#eef6ff;font:16px Segoe UI,sans-serif}}
section{{display:grid}}img{{grid-area:1/1;width:100%}}
section:is(:hover,:focus) img:last-child{{visibility:hidden}}a{{color:#69e3cb}}</style>
<h1>{len(changed)} changed screenshots</h1>
Showing the new images. Hover or focus to see the reference.
{"".join(sections)}""",
        encoding="utf-8",
    )
    return page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("capture")
    commands.add_parser("check").add_argument("key", nargs="?")
    commands.add_parser("approve").add_argument("key")
    worker = commands.add_parser("_render")
    worker.add_argument("display", choices=DISPLAYS)
    worker.add_argument("dest", type=Path)
    args = parser.parse_args()
    pointer = OUTPUT / "approved.txt"
    if args.action == "_render":
        args.dest.mkdir(parents=True, exist_ok=False)
        render(args.display, args.dest.resolve())
    elif args.action == "capture":
        capture()
    elif args.action == "approve":
        reference(args.key)
        pointer.write_text(args.key + "\n", encoding="ascii")
        print(f"Approved {args.key}")
    else:
        if not args.key and not pointer.exists():
            parser.error("Choose a capture ID or approve a reviewed set first.")
        key = args.key or pointer.read_text(encoding="ascii").strip()
        baseline = reference(key)
        new, images = capture()
        if page := compare(key, baseline, new, images):
            parser.exit(1, f"Changed screenshots: {page}\n")
        print(f"Matched {len(images)} screenshots against {key}")


if __name__ == "__main__":
    main()
