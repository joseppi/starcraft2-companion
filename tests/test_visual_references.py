"""Test comparison logic and any locally reviewed gallery without changing approvals."""

import os
import sys

import pytest
from PySide6.QtGui import QColor, QImage

from tools import visual_references as visual


def test_local_gallery(monkeypatch):
    key = os.environ.get("SC2_REFERENCE_GALLERY")
    if not key and not (visual.OUTPUT / "approved.txt").is_file():
        pytest.skip("No reviewed gallery or explicit capture ID. See docs/references.md.")
    args = ["visual_references", "check"]
    if key:
        args.append(key)
    monkeypatch.setattr(sys, "argv", args)
    visual.main()


def test_one_pixel_change_fails_with_a_report_and_preserves_approval(tmp_path, monkeypatch):
    monkeypatch.setattr(visual, "OUTPUT", tmp_path)
    monkeypatch.setattr(visual, "DISPLAYS", {"1080p": (2, 1, 1)})
    monkeypatch.setattr(visual, "SCENES", ("library", "setup"))
    image = QImage(2, 1, QImage.Format.Format_RGBA8888)
    image.fill(QColor(0, 0, 0))

    def example(name, change):
        folder = tmp_path / name
        (folder / "1080p").mkdir(parents=True)
        assert image.save(str(folder / "1080p/setup.png"))
        if change:
            image.setPixelColor(1, 0, QColor(0, 0, 1))
        assert image.save(str(folder / "1080p/library.png"))
        images = visual.manifest(folder)
        key = visual.identity(images)
        folder.rename(tmp_path / key)
        return key, images

    old, baseline = example("first", False)
    fresh, current = example("second", True)
    assert old != fresh
    assert not visual.compare(old, baseline, old, baseline)
    monkeypatch.setattr(sys, "argv", ["visual_references", "approve", old])
    visual.main()
    monkeypatch.setattr(sys, "argv", ["visual_references", "check"])
    monkeypatch.setattr(visual, "capture", lambda: (fresh, current))
    with pytest.raises(SystemExit) as exc:
        visual.main()
    assert exc.value.code == 1
    page = (tmp_path / f"{old}-vs-{fresh}.html").read_text(encoding="utf-8")
    assert f"{old}/1080p/library.png" in page and f"{fresh}/1080p/library.png" in page
    assert "setup.png" not in page
    assert (tmp_path / "approved.txt").read_text().strip() == old
    assert image.save(str(tmp_path / old / "1080p/library.png"))
    with pytest.raises(ValueError, match="changed since capture"):
        visual.reference(old)


def test_reference_must_have_a_valid_local_id(tmp_path, monkeypatch):
    monkeypatch.setattr(visual, "OUTPUT", tmp_path)
    with pytest.raises(ValueError, match="16-digit"):
        visual.reference("../new")
    monkeypatch.setattr(sys, "argv", ["visual_references", "check"])
    with pytest.raises(SystemExit) as exc:
        visual.main()
    assert exc.value.code == 2
    assert not list(tmp_path.iterdir())
