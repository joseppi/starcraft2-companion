"""SC2 5.0.17.98745 icons. Only pinned byte ranges and checksums ship."""

import hashlib
import struct
import zlib
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Thread

import httpx
from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QImage

from .artwork import ICON_FILES
from .timeline import Pack

# Liberty.SC2Mod/Base.SC2Assets, btn-{building,unit}-terran-*.dds.
# Archive, offset, encoded length and SHA-256 from the installed CASC indexes and files.
ARCHIVE_0 = "dba393c28d84c77f42fefd4b8dbe1581"
ARCHIVE_1 = "8cf3d8a1467ff587dc21bd289cfdf822"
ICONS = {
    "Supply Depot": (
        ARCHIVE_0,
        46153118,
        1790,
        "12a841e1ec1027d68ede582f042fa327d2c15c5010f526c74ef7fe8cab6e91ca",
    ),
    "Barracks": (
        ARCHIVE_0,
        46061296,
        2126,
        "b903b1254291823d944c36161c20f7e4d1690daeb11a57f578f02c188604fc48",
    ),
    "Refinery": (
        ARCHIVE_0,
        46133081,
        2081,
        "cdd18fab04c551efe34e61393250a13efb27843afd0b182f6c2791b22b3ffc0b",
    ),
    "Command Center": (
        ARCHIVE_0,
        46077487,
        2951,
        "414049555baaf46f94ca5a0930eab5ed5cb14d48157d4635c8628ff1c7532d58",
    ),
    "Orbital Command": (
        ARCHIVE_0,
        46167574,
        2372,
        "cada289e3ee2e9fb87548912a92acf08d2554cafe97f01725f12441a1259c784",
    ),
    "Reactor": (
        ARCHIVE_0,
        46128691,
        1997,
        "472d4c1b3d23484525d04bbaa86221ff4231325e55f322d7580197bad4d3b69d",
    ),
    "Factory": (
        ARCHIVE_0,
        46095686,
        2510,
        "982acaeea559d3ee00b21d088c4c16d9e8c376c2ffa991570dce7cabef1ae375",
    ),
    "Tech Lab": (
        ARCHIVE_0,
        46171835,
        2088,
        "0e46539f3643d1143e0253f79eb6a4b12203288595cbbd25c44ad32f94cf9ae3",
    ),
    "Starport": (
        ARCHIVE_0,
        46143258,
        2501,
        "6ab087686bbbe8a2e1a86e9022b22c31a939612963f81429091cb78e5d634353",
    ),
    "Engineering Bay": (
        ARCHIVE_0,
        46088179,
        2129,
        "33fd203721b8e07a8694e7ae2be8481e63f5acaaf946231893974c0a265b58ee",
    ),
    "Bunker": (
        ARCHIVE_0,
        46068285,
        1888,
        "fc4ab03399d61bbf2898309c29f37af5a5b0f46a4ffda0662db279599f853218",
    ),
    "Armory": (
        ARCHIVE_0,
        46049389,
        2501,
        "8a65a04480a7bc35b8c2e3ab81dc32535cd5b27bb715293fc3de20fae099f529",
    ),
    "Missile Turret": (
        ARCHIVE_0,
        46118449,
        2100,
        "cdb9df62697a8b59aacfb891c9525336222c0991ddb35896b366256122fb542b",
    ),
    "Sensor Tower": (
        ARCHIVE_0,
        46137871,
        1626,
        "0207b770fb40b0f9c5a8459410ea203a70bcf986a7365b061691abc4e3b1583a",
    ),
    "Ghost Academy": (
        ARCHIVE_1,
        160136365,
        2177,
        "c8d068e69b845bc2bc17db036599f58da0688d1af7531c2c7bb77db85a349495",
    ),
    "Fusion Core": (
        ARCHIVE_0,
        46083866,
        2160,
        "19b64ef27792b608cc6b7cbb7eb0239a740d2ea5ef8020ae143c6402db88f276",
    ),
    "Planetary Fortress": (
        ARCHIVE_0,
        46124380,
        2405,
        "1f05a5be21913d167945c47ccd986f15b49aaf07e31e03007478fb8b2db3f285",
    ),
    "Marine": (
        ARCHIVE_1,
        160175844,
        2033,
        "997d095b6018a64585fc2d7ee15f950ecdd955d618d99b2677cc01770ae4eb12",
    ),
    "Marauder": (
        ARCHIVE_0,
        51908982,
        2213,
        "7f462a4e0fa38e3f97dca9d4f3cd02e44098fdc58056dd2113f0d7d20d30b19d",
    ),
    "Reaper": (
        ARCHIVE_0,
        52110937,
        2002,
        "93e6622cf17f6baa9f33bc51a0b94a0f64a6e9384904b7a5a1a0c89cff33911f",
    ),
    "Ghost": (
        ARCHIVE_0,
        51822216,
        1924,
        "65b236016e0310ce03c95636e9daf4d168ae040959f543189a9487aad321f7d5",
    ),
    "SCV": (
        ARCHIVE_0,
        52135575,
        2332,
        "a307b1f85e0830a1ee959e5e659ab9be8adc9f8f1be584188bf14dd8fa460171",
    ),
    "MULE": (
        ARCHIVE_0,
        52077324,
        2395,
        "18f4b3dc1c1d7189732aef09e4a4de2db8ab25eb804e8cb47f5a5f2409a24bac",
    ),
    "Hellion": (
        ARCHIVE_0,
        51859640,
        1752,
        "d93b37d126064614fb16440cc7dda178f4a289860781fa602d59d422a5039efd",
    ),
    "Hellbat": (
        ARCHIVE_0,
        51861392,
        2619,
        "51b064bb785b4625aad803756405017e6c9a760dbe4db89b78649034f5dc376c",
    ),
    "Siege Tank": (
        ARCHIVE_1,
        160177877,
        2393,
        "a4f98106659aaa5e4dd9ec25a8724e93c4db882f91f56e73a39647a9e0359038",
    ),
    "Widow Mine": (
        ARCHIVE_0,
        52444833,
        1884,
        "7af58e4faaa09a9dd4fe8222de0931e7e56593c79ddfe5fe441d239bcdf6e2a7",
    ),
    "Cyclone": (
        ARCHIVE_0,
        51778649,
        2491,
        "ebaf96394542922f5e7ab8e803b443edfc6364d0237ada507e522465d4a5e4ba",
    ),
    "Thor": (
        ARCHIVE_0,
        52191744,
        2834,
        "30e0b9d04b4b56a2b0afd0116d1bbe69a9029daaf60b6d6ed184e4656dfe1697",
    ),
    "Medivac": (
        ARCHIVE_0,
        51792028,
        2390,
        "04d4c7ecd6891f04cf9242b2616f520756123d884a1dd0ca8a11b256724148c8",
    ),
    "Viking": (
        ARCHIVE_0,
        52431112,
        2412,
        "433a62c88e951c8ea31cd82248b43c09352b8e57378bd630d1a5dd0a12dd41a5",
    ),
    "Liberator": (
        ARCHIVE_0,
        43216113,
        7545,
        "ab40e458956b46c283a5662caab1d7756c4f50d00a0ff1181eb778980155c9bb",
    ),
    "Banshee": (
        ARCHIVE_1,
        160170541,
        2229,
        "938d6ea740d24e1af5e6a7c0f6c9bb2fd92ac941ec8836beb8cd17ad091b3876",
    ),
    "Raven": (
        ARCHIVE_0,
        52079719,
        1977,
        "e84a9939183b7779adb73a8da1b84e77e119ef64a3ed54d54bba67b0328fde31",
    ),
    "Battlecruiser": (
        ARCHIVE_1,
        160172770,
        3074,
        "9768ec24e30b3add0c7041ad4df19dbaa72f3174972e78a9d8fa34c74ce2a75b",
    ),
}


def rgb565(value):
    return ((value >> 11) * 255 // 31, ((value >> 5) & 63) * 255 // 63, (value & 31) * 255 // 31)


def dxt5(pixels):
    """Expand 4x4 BC3 blocks from the pinned 76px textures, including transparent edges."""
    rgba = bytearray(76 * 76 * 4)
    for block, (a, b, indices, c, d, colors) in enumerate(struct.iter_unpack("<BB6sHHI", pixels)):
        steps = 7 if a > b else 5
        alpha = [a, b] + [(a * (steps - i) + b * i) // steps for i in range(1, steps)]
        if steps == 5:
            alpha.extend((0, 255))
        bits = int.from_bytes(indices, "little")
        left, right = rgb565(c), rgb565(d)
        palette = [left, right]
        for weight in (2, 1):
            palette.append(tuple((x * weight + y * (3 - weight)) // 3 for x, y in zip(left, right)))
        for i in range(16):
            x = block % 19 * 4 + i % 4
            y = block // 19 * 4 + i // 4
            offset = (y * 76 + x) * 4
            rgba[offset : offset + 4] = bytes((*palette[colors & 3], alpha[bits & 7]))
            colors >>= 2
            bits >>= 3
    return QImage(rgba, 76, 76, QImage.Format.Format_RGBA8888).copy()


def decode(data):
    """Only called after SHA-256 verification. One or two zlib BLTE chunks per DDS."""
    start = int.from_bytes(data[4:8], "big")
    dds = bytearray()
    for pos in range(12, start, 24):
        size = int.from_bytes(data[pos : pos + 4], "big")
        dds.extend(zlib.decompress(data[start + 1 : start + size]))
        start += size
    if dds[84:88] == b"DXT5":
        return dxt5(dds[128:])
    # Uncompressed BGRA icons are 76px except for Tectonic Destabilizers.
    if len(dds) < 128:
        return QImage()
    height, width = struct.unpack_from("<II", dds, 12)
    if height != width or width not in (76, 256) or len(dds) < 128 + width * height * 4:
        return QImage()
    return QImage(dds[128:], width, height, QImage.Format.Format_ARGB32).copy()


def fetch(client, archive, offset, length, digest):
    url = f"https://eu.cdn.blizzard.com/tpr/sc2/data/{archive[:2]}/{archive[2:4]}/{archive}"
    span = f"{offset}-{offset + length - 1}"
    headers = {"Range": f"bytes={span}", "Accept-Encoding": "identity"}
    with client.stream("GET", url, headers=headers) as response:
        if response.status_code != 206 or not response.headers.get("content-range", "").startswith(
            f"bytes {span}/"
        ):
            raise ValueError("Unexpected SC2 archive response.")
        data = bytearray()
        for chunk in response.iter_raw(chunk_size=length):
            data.extend(chunk)
            if len(data) > length:
                raise ValueError("Oversized icon.")
    if len(data) != length or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Icon checksum mismatch.")
    return bytes(data)


def download(folder, progress, cancelled, refresh=False):
    folder.mkdir(exist_ok=True)
    with httpx.Client(timeout=8, trust_env=False) as client:
        for i, (name, entry) in enumerate(ICONS.items(), 1):
            if cancelled.is_set():
                return None
            target = folder / ICON_FILES[name]
            cache = folder / (entry[-1] + ".blte")
            data = (
                cache.read_bytes() if cache.is_file() and cache.stat().st_size == entry[2] else b""
            )
            if refresh or hashlib.sha256(data).hexdigest() != entry[-1]:
                verified = fetch(client, *entry)
                if cancelled.is_set():
                    return None
                if data != verified:
                    cache.write_bytes(verified)
                data = verified
            # PNG readers normally use ARGB32, while the DXT decoder returns RGBA8888.
            # QImage equality also compares format, so normalize before deciding to rewrite.
            image = decode(data).convertToFormat(QImage.Format.Format_ARGB32)
            if (
                not target.is_file()
                or QImage(str(target)).convertToFormat(QImage.Format.Format_ARGB32) != image
            ):
                with NamedTemporaryFile(dir=folder, delete=False) as temp:
                    path = Path(temp.name)
                try:
                    if not image.save(str(path), "PNG"):
                        raise OSError("Cannot save icon.")
                    path.replace(target)
                finally:
                    path.unlink(missing_ok=True)
            progress(i)
    return folder


class GameIcons(QObject):
    changed = Signal()
    progress = Signal(int)
    finished = Signal(str)
    ready = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        profile = window.service.folder
        self.folder = profile / "SC2-icons-98745"
        self.settings = QSettings(str(profile / "icons.ini"), QSettings.Format.IniFormat)
        self.cancelled = Event()
        self.busy = False
        self.manual = False
        self.message = ""
        self.progress.connect(self.report)
        self.finished.connect(self.receive)

    @property
    def automatic(self):
        return self.settings.value("automatic", True, type=bool)

    @property
    def upscale(self):
        return self.settings.value("upscale", True, type=bool)

    def pack(self, folder, *, upscale=None):
        enabled = self.upscale if upscale is None else upscale
        return Pack(folder, upscale=enabled and Path(folder) == self.folder)

    def set_upscale(self, enabled):
        self.settings.setValue("upscale", enabled)
        self.settings.sync()

    def set_automatic(self, enabled):
        self.settings.setValue("automatic", enabled)
        self.settings.sync()
        if not enabled and self.busy and not self.manual:
            self.cancelled.set()

    def check(self, manual=False, refresh=False):
        pack = self.window.pack
        if self.busy or self.window.closing:
            return
        if not manual:
            managed = Path(pack.folder) == self.folder
            if not self.automatic or (pack.custom and not managed) or pack.custom.issuperset(ICONS):
                return
        self.manual = manual
        self.initial = self.window.service.settings.icons
        self.busy = True
        self.cancelled.clear()
        self.report(0)

        def run():
            try:
                error = ""
                try:
                    download(self.folder, self.progress.emit, self.cancelled, refresh)
                except httpx.HTTPError:
                    error = "Blizzard unavailable. Retry later."
                except OSError:
                    error = "Cannot save icons. Check disk access."
                except (ValueError, zlib.error):
                    error = "Blizzard icon verification failed."
                self.finished.emit(error)
            except RuntimeError:
                pass  # Qt shut down while the worker was active.

        Thread(target=run, daemon=True, name="sc2-icons").start()

    def report(self, count):
        self.message = f"Checking icons… {count}/{len(ICONS)}"
        self.changed.emit()

    def receive(self, error):
        self.busy = False
        self.message = error or f"{len(ICONS)} icons verified"
        if self.cancelled.is_set():
            self.message = "Cancelled"
        elif not error:
            path = str(self.folder)
            if not self.manual and self.window.service.settings.icons == self.initial:
                self.window.use_game_icons(path)
            self.ready.emit(path)
        self.changed.emit()
