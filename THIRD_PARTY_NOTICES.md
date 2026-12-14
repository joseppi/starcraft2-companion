# Third-party notices

The [MIT license](LICENSE) covers SC2 Companion's original code, documentation
and pictograms. Each third-party component retains its own terms. The Windows
ZIP includes license texts in `licenses/`. The dependency versions and wheel
hashes are recorded in [uv.lock](https://github.com/joseppi/starcraft2-companion/blob/main/uv.lock).

## Qt

This application uses unmodified Qt, Qt for Python (PySide6 Essentials) and
Shiboken 6.11.3 under the GNU Lesser General Public License, version 3.
See [LGPLv3](licenses/LGPL-3.0-only.txt) and [GPLv3](licenses/GPL-3.0-only.txt).
The libraries are dynamically linked. You may replace the shared libraries
with compatible modified versions and reverse engineer the application for
debugging those modifications. Quit the app, keep a backup and replace the
matching files in `_internal/PySide6` and `_internal/shiboken6`. The app does
not enforce signatures on those files.

Download the corresponding unmodified source from
[Qt 6.11.3](https://download.qt.io/archive/qt/6.11/6.11.3/single/qt-everywhere-src-6.11.3.tar.xz)
and [PySide6 and Shiboken 6.11.3](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.3-src/pyside-setup-everywhere-src-6.11.3.tar.xz).
See the [Qt attribution notices](https://doc.qt.io/qt-6/licenses-used-in-qt.html)
for third-party components in Qt. If source links become unavailable,
[request the corresponding source from the distributor](https://github.com/joseppi/starcraft2-companion/issues/new)
with the Companion release number. Keep access to matching source when redistributing.

## Other software

The Windows distribution includes CPython and its bundled libraries,
a PyInstaller bootloader and Python dependencies. The release builder
copies their license files from the interpreter and locked packages.
PyInstaller's license includes a bootloader exception. The Microsoft
runtime DLLs remain subject to Microsoft's redistribution terms.
The public CA bundle is provided by [certifi](https://github.com/certifi/python-certifi)
from [Mozilla's certificate data](https://curl.se/docs/caextract.html).

## Game and replay sources

StarCraft and StarCraft II are trademarks of Blizzard Entertainment, Inc.
This independent fan project has no affiliation with or endorsement from
Blizzard, tournament organizers, players or Spawning Tool.

The starter collection records factual gameplay events and timings.
[Benchmark notes](https://github.com/joseppi/starcraft2-companion/blob/main/BENCHMARKS.md)
identify the reference games and measurement criteria. Replay archives, game
files, third-party icon packs and player profiles are excluded from the ZIP.
The optional imports use external services and content subject to their own
terms. Only import and share files you have permission to use.
