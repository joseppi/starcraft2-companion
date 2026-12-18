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
a PyInstaller bootloader and Python dependencies (`uv` for environment
management and `PyInstaller` for packaging):

- [FastAPI](https://fastapi.tiangolo.com/) (MIT), [Uvicorn](https://www.uvicorn.org/) (BSD 3-Clause), and [Pydantic](https://docs.pydantic.dev/) (MIT) power the local loopback service and data validation.
- [SQLAlchemy](https://www.sqlalchemy.org/) (MIT) manages local SQLite persistence.
- [httpx](https://www.python-httpx.org/) (BSD 3-Clause) and [BeautifulSoup4](https://www.crummy.com/software/BeautifulSoup/) (MIT) handle verified downloads and HTML parsing.
- [sc2reader](https://github.com/ggtracker/sc2reader) (MIT) and [mpyq](https://github.com/eagleflo/mpyq) (BSD 3-Clause) decode `.SC2Replay` and `.SC2Map` archives.
- [Pillow](https://python-pillow.org/) (HPND / MIT-CMU) provides local icon resampling and image processing.
- [certifi](https://github.com/certifi/python-certifi) provides the public CA bundle from [Mozilla's certificate data](https://curl.se/docs/caextract.html).

The release builder copies their license files from the interpreter and locked
packages into `licenses/`. PyInstaller's license includes a bootloader exception.
The Microsoft runtime DLLs remain subject to Microsoft's redistribution terms.

## Local practice

Play uses [pys2clientprotocol](https://github.com/maxnus/py-s2client-proto)
(MIT) for Python bindings, [protobuf](https://github.com/protocolbuffers/protobuf)
(BSD 3-Clause), [websockets](https://github.com/python-websockets/websockets)
(BSD 3-Clause) and [psutil](https://github.com/giampaolo/psutil) (BSD 3-Clause).
Their license texts are collected from the locked wheels. The bindings also use
the [StarCraft II protocol definitions](https://github.com/Blizzard/s2client-proto/blob/master/PROTOCOL_LICENSE)
under the following terms. These terms cover the protocol code only.

> Copyright (c) 2017 Blizzard Entertainment
>
> Permission is hereby granted, free of charge, to any person obtaining a copy
> of this software and associated documentation files (the "Software"), to deal
> in the Software without restriction, including without limitation the rights
> to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
> copies of the Software, and to permit persons to whom the Software is
> furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
> THE SOFTWARE.

### Optional Experimental Bot Runtime (`SC2Companion-BotWorker-Windows-x64.zip`)

The separate, optional bot worker subprocess uses [QueenBot](https://github.com/AresSC2/QueenBot/blob/6dd547335f10c0e57a7b1dfaa3a94680fdccc698/LICENSE),
[Ares](https://github.com/AresSC2/ares-sc2/blob/bc405fca5c4b4b680038623b9f9db79f37d8405f/LICENSE)
and [python-sc2 (`BurnySc2` / `august-k`)](https://github.com/august-k/python-sc2/blob/194cd34b0ac53aa387fda65c0fc3fc3ed7452697/LICENSE)
under MIT (with Zerg behavior inspired by [WilldZergBot](https://github.com/willeli/WilldZergBot)),
plus [SC2MapAnalysis](https://github.com/spudde123/SC2MapAnalysis/blob/2e1d5bd73a408339f8c1acfb18823247c49ad765/LICENSE)
and [cython-extensions-sc2 0.18.0](https://pypi.org/project/cython-extensions-sc2/0.18.0/)
under GPLv3. The bot worker is distributed separately as `SC2Companion-BotWorker-Windows-x64.zip`
and runs strictly as an isolated child process over standard pipes; its archive includes
GPLv3 notices and source links, while `SC2Companion-Windows-x64.zip` remains free of GPLv3 dependencies.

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
