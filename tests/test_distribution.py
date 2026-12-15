import json
import shutil
import subprocess
from zipfile import ZipFile

import pytest
from PySide6.QtGui import QColor, QImage

from companion.app import open_profile, unsaved
from companion.dialogs import Preferences
from companion.discovery import EVENTS
from companion.model import STRUCTURES, seed
from companion.planning.benchmarks import milestones
from companion.planning.catalog import army_icons
from companion.planning.counts import counts_for
from companion.service import Service
from companion.starters import starter_openings
from companion.timeline import Pack
from companion.version import VERSION, ZIP_NAME, version_tuple
from companion.window import Window
from tools.bundle import APP, REQUIRED, audit_names, make_archive, package_lock, windows_version
from tools.notices import ROOT, add_notices


def test_starters_are_reviewed_and_ready_for_offline_play():
    collection = [seed(), *starter_openings()]
    assert len({b.origin for b in collection}) == len(collection) == 6
    assert {b.matchup for b in collection} == {"TvZ", "TvP", "TvT"}
    for build in collection:
        assert build.visible and not build.favorite
        assert counts_for(build) and milestones(build) and army_icons(build)
        assert not build.track and not build.plan
    raw = json.loads((ROOT / "companion" / "starters.json").read_text(encoding="utf-8"))
    for entry in raw:
        assert entry.keys() <= {
            "name",
            "matchup",
            "player",
            "team",
            "map_name",
            "version",
            "source",
            "origin",
            "cutoff",
            "cues",
        }
        assert len(bytes.fromhex(entry["origin"])) == 32
    hsc28 = set(EVENTS["hsc28"].files.values())
    assert {b.player for b in collection if b.origin in hsc28} == {"Clem", "HeroMarine"}


def test_starters_are_optional_and_additive_for_an_existing_profile(app, service):
    service.patch(1, {"name": "Custom drop", "favorite": True})
    proxy = next(starter_openings())
    proxy.name = "My proxy timing"
    proxy.cues[0].at += 0.1
    selected = service.save(proxy)
    window = Window(service, False)
    try:
        dialog = Preferences(window)
        assert not dialog.add_starters.isHidden()
        assert len(service.missing_starters()) == 4
        dialog.add_starters.setChecked(True)
        assert unsaved(dialog)
        dialog.reject()
        assert len(service.builds) == 2
        dialog = Preferences(window)
        dialog.add_starters.setChecked(True)
        dialog.apply()
        assert len(service.builds) == 6 and not service.missing_starters()
        assert service.get(selected) == proxy
        assert service.get(1).favorite and service.get(1).name == "Custom drop"
        assert service.selected == selected and service.active == 1
        service.configure(service.settings, add_starters=True)
        reopened = Service(service.folder / "library.sqlite")
        try:
            assert reopened.builds == service.builds and len(reopened.builds) == 6
            assert (reopened.selected, reopened.active) == (selected, 1)
        finally:
            reopened.engine.dispose()
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()


def test_readable_builtins_and_individual_external_overrides(app, tmp_path):
    pack = Pack("")
    assert not pack.warning()
    assert all(not image.isNull() for image in pack.images.values())
    assert len({pack.images[name].cacheKey() for name in STRUCTURES}) == len(STRUCTURES)
    custom = QImage(30, 30, QImage.Format_ARGB32)
    custom.fill(QColor("red"))
    assert custom.save(str(tmp_path / "Supply Depot.png"))
    mixed = Pack(str(tmp_path))
    assert mixed.images["Supply Depot"].pixelColor(5, 5) == QColor("red")
    assert mixed.images["Barracks"] == pack.images["Barracks"]
    assert mixed.warning(seed())


def test_first_launch_distinguishes_selected_and_armed(app, tmp_path):
    service = open_profile(tmp_path)
    window = Window(service, False)
    try:
        window.show()
        app.processEvents()
        assert window.list.count() == 1 and window.guide.panel.isVisible()
        assert window.settings.isVisible() and not hasattr(window, "test_overlay")
        assert not window.warning.isVisible()
        assert VERSION in window.windowTitle()
        assert window.activate.text() == "Using as default"
        service.save(next(starter_openings()))
        window.tick()
        assert service.active == 1
        assert window.activate.text() == "Use this Build Order"
        window.activate.click()
        assert service.active == 2 and window.maps_tab.isChecked()
        window.library_tab.click()
        assert window.activate.text() == "Using as default"
        window.discover_tab.click()
        app.processEvents()
        assert window.discover.event_picker.currentData() is None
        assert window.discover.rows and not window.discover.fetch.isVisible()
        window.discover.event_picker.setCurrentIndex(window.discover.event_picker.findData("hsc28"))
        assert window.discover.fetch.isVisible() and window.discover.fetch.isEnabled()
        assert not (tmp_path / "discover" / "files").exists()
    finally:
        window.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()
        service.engine.dispose()


@pytest.mark.parametrize(
    "bad",
    [
        "1.0",
        "1.0.0.1",
        "v1.0.0",
        "1.-1.0",
        "01.2.3",
        "1.0.0-rc",
        "1.0.0+build",
        "0.65536.0",
        "a.0.0",
        "1.0.0\n",
        " 1.0.0",
        "1.0.0;echo",
        None,
    ],
)
def test_release_versions_are_stable_and_fit_windows_metadata(bad):
    with pytest.raises(ValueError):
        version_tuple(bad)


def test_native_version_matches_the_app_version():
    info = windows_version("1.10.65535")
    assert info.ffi.fileVersionMS == info.ffi.productVersionMS == 65536 + 10
    assert info.ffi.fileVersionLS == info.ffi.productVersionLS == 65535 << 16
    strings = {item.name: item.val for item in info.kids[0].kids[0].kids}
    assert strings["ProductVersion"] == strings["FileVersion"] == "1.10.65535"


def test_release_script_rejects_duplicate_older_and_noncanonical_tags():
    shell = shutil.which("pwsh") or shutil.which("powershell")
    result = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            r"""
            $ErrorActionPreference = 'Stop'
            $tags = @('v1.9.0', 'v1.10.0', 'v2.0.0-beta.1', 'unrelated')
            $check = './tools/check_version.ps1'
            & $check -Version 0.1.0
            $previous = & $check -Version 1.11.0 -Tags $tags
            if ($previous -ne 'v1.10.0') { throw 'Incorrect previous version.' }
            foreach ($value in @('1.10.0','1.9.1','v3.0.0','2.1','2.0.00','2.1.65536','3.0.0-rc')) {
                try { & $check -Version $value -Tags $tags } catch { continue }
                throw "Incorrectly accepted $value"
            }
            try { & $check -Version 1.0.0 } catch { exit 0 }
            throw 'Skipped the first release.'
            """,
        ],
        cwd=ROOT,
        timeout=30,
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_distribution_has_real_notices(tmp_path):
    add_notices(tmp_path)
    assert (tmp_path / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")
    assert (tmp_path / "licenses" / "LGPL-3.0-only.txt").stat().st_size > 5000
    assert (tmp_path / "licenses" / "CPython.txt").stat().st_size > 1000
    assert list((tmp_path / "licenses").glob("sc2reader-*-LICENSE*"))
    assert list((tmp_path / "licenses").glob("pys2clientprotocol-*-LICENSE*"))
    assert list((tmp_path / "licenses").glob("pyinstaller-*-COPYING*"))


def test_packaged_play_allows_only_the_expected_websocket_module_listing():
    names = [f"{APP}/{name}" for name in REQUIRED]
    audit_names([*names, f"{APP}/_internal/websockets-17.4.dist-info/top_level.txt"])
    with pytest.raises(ValueError):
        audit_names([*names, f"{APP}/_internal/unknown-1.0.dist-info/top_level.txt"])


def test_concurrent_builds_cannot_replace_the_same_archive(tmp_path):
    with (
        package_lock(tmp_path),
        pytest.raises(RuntimeError, match="another running package build"),
        package_lock(tmp_path),
    ):
        pytest.fail("A concurrent build acquired the lock.")
    with package_lock(tmp_path):
        assert (tmp_path / "package.lock").exists()
    assert not (tmp_path / "package.lock").exists()


def test_zip_only_uses_the_clean_application_directory(tmp_path):
    bundle = tmp_path / APP
    for name in REQUIRED:
        path = bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    (tmp_path / "private.sqlite").write_text("sample")
    (tmp_path / "icons.local").write_text("sample")
    archive = tmp_path / ZIP_NAME
    make_archive(bundle, archive)
    first = archive.read_bytes()
    make_archive(bundle, archive)
    assert archive.read_bytes() == first
    with ZipFile(archive) as z:
        assert z.namelist() == [f"{APP}/{name}" for name in sorted(REQUIRED)]
        assert z.testzip() is None


@pytest.mark.parametrize(
    "extra",
    [
        "icons.local",
        "icons/unreviewed.png",
        "icons/profile/medivac.png",
        "previous-running.exe",
        "_internal/library.sqlite-wal",
        "_internal/discover/files/game.SC2Replay",
        "licenses/user.png",
        "_internal/api.token",
        "_internal/companion/profile.json",
        "_internal/private.pem",
        "_internal/archives.zip",
        "_internal/preferences.ini",
        "../other.dll",
        "_internal/../../app.dll",
        r"_internal\..\file.dll",
        "_internal/fi:le.dll",
        "license",
    ],
)
def test_private_files_path_traversal_and_duplicate_names_fail_closed(extra):
    names = [f"{APP}/{name}" for name in REQUIRED]
    audit_names(names)
    with pytest.raises(ValueError):
        audit_names(names + [f"{APP}/{extra}"])
    with pytest.raises(ValueError, match="Missing"):
        audit_names(names[1:])
