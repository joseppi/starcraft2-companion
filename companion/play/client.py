"""Own retail SC2 processes and expose a read-only human participant."""

import ctypes
import os
import re
import shutil
import socket
import subprocess
import sys
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter as now
from time import sleep

import psutil
from s2clientprotocol import common_pb2 as common
from s2clientprotocol import sc2api_pb2 as sc
from websockets.sync.client import connect

from companion.map_depot import LADDER, cached_archive
from companion.sc2_paths import documents

from . import ownership, profiles

RACES = {"Zerg": common.Zerg, "Protoss": common.Protoss, "Terran": common.Terran}
LEVELS = {
    "Very Easy": sc.VeryEasy,
    "Easy": sc.Easy,
    "Medium": sc.Medium,
    "Medium Hard": sc.MediumHard,
    "Hard": sc.Hard,
    "Harder": sc.Harder,
    "Very Hard": sc.VeryHard,
}
CLIENTS = {"sc2.exe", "sc2_x64.exe", "sc2switcher.exe", "sc2switcher_x64.exe"}
# ExecuteInfo is a discovery hint. Only launch the reviewed, signed Windows build.
SUPPORTED_BUILD = 98745
RETAIL_SHA256 = "2400f6a90e082320238c01c9f812649366b6597ea528cd4c79372eade5fd5aa8"
COMMANDS = frozenset(
    {
        "ping",
        "create_game",
        "join_game",
        "game_info",
        "data",
        "observation",
        "restart_game",
        "quit",
    }
)


@dataclass(frozen=True)
class MatchSpec:
    arena: str = "Fear and Faith LE"
    opponent: str = "Zerg"
    difficulty: str = "Very Easy"
    use_hotkeys: bool = True
    human: str = "Terran"
    paced: bool = False

    def __post_init__(self):
        if (
            self.arena not in LADDER
            or self.human not in RACES
            or self.opponent not in RACES
            or self.difficulty not in LEVELS
            or type(self.use_hotkeys) is not bool
            or type(self.paced) is not bool
        ):
            raise ValueError("Choose a cached ladder map, a race and a standard AI difficulty.")


def participants(info):
    """A mirror still has two different player IDs. Reject conflicting race reports."""
    slots = {}
    for player in info.player_info:
        requested = getattr(player, "race_requested", 0)
        actual = getattr(player, "race_actual", 0)
        if requested and actual and actual != requested:
            raise RuntimeError("The participant joined with a different race.")
        slots[player.player_id] = (player.type, actual or requested)
    return slots


def versions(root):
    return {
        int(path.parent.name[4:]): path
        for path in (root / "Versions").glob("Base*/SC2_x64.exe")
        if re.fullmatch(r"Base[0-9]+", path.parent.name) and path.is_file()
    }


def _profile_dir(profile_dir=None):
    if profile_dir is not None:
        return Path(profile_dir)
    env_home = os.environ.get("SC2_COMPANION_HOME", "").strip()
    if env_home:
        return Path(env_home)
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData/Local")
    return Path(local_app) / "SC2 Companion"


def custom_install_root(profile_dir=None):
    """Return the user-selected StarCraft II installation folder, if configured."""
    ini = _profile_dir(profile_dir) / "windows.ini"
    if not ini.is_file():
        return None
    from PySide6.QtCore import QSettings

    value = str(
        QSettings(str(ini), QSettings.Format.IniFormat).value("play/sc2InstallPath", "") or ""
    ).strip()
    return Path(value) if value else None


def set_custom_install_root(path, profile_dir=None):
    """Persist or clear the user-selected StarCraft II folder in windows.ini."""
    from PySide6.QtCore import QSettings

    folder = _profile_dir(profile_dir)
    folder.mkdir(parents=True, exist_ok=True)
    settings = QSettings(str(folder / "windows.ini"), QSettings.Format.IniFormat)
    text = str(path).strip() if path else ""
    if text:
        settings.setValue("play/sc2InstallPath", text)
    else:
        settings.remove("play/sc2InstallPath")
    settings.sync()


def validate_install_root(path):
    """Validate that a folder is a supported StarCraft II installation root."""
    root = Path(path)
    if not root.is_dir() or not (root / "Support64").is_dir():
        raise FileNotFoundError(
            "Select your StarCraft II installation folder (containing Support64 and Versions)."
        )
    builds = versions(root)
    if not builds:
        raise FileNotFoundError(
            "No StarCraft II Versions/Base* executable was found in that folder."
        )
    if max(builds) != SUPPORTED_BUILD:
        raise RuntimeError(f"This version of Play supports SC2 build {SUPPORTED_BUILD} only.")
    return root


def install_roots(profile_dir=None):
    candidates = []
    custom = custom_install_root(profile_dir)
    if custom is not None:
        candidates.append(custom)
    try:
        info = (documents() / "ExecuteInfo.txt").read_text(encoding="utf-8-sig")
        for line in info.splitlines():
            key, _, value = line.partition("=")
            if key.strip().lower() == "executable":
                path = Path(value.strip(' \t\0"'))
                if (
                    path.is_absolute()
                    and not path.drive.startswith("\\")
                    and path.name.lower() in CLIENTS
                    and path.parent.parent.name.lower() == "versions"
                ):
                    candidates.append(path.parent.parent.parent)
    except (OSError, UnicodeError):
        pass
    candidates.extend(
        Path(os.environ[k]) / "StarCraft II"
        for k in ("ProgramFiles(x86)", "ProgramFiles")
        if k in os.environ
    )
    return candidates


def locate():
    for root in install_roots():
        builds = versions(root)
        if builds and (root / "Support64").is_dir():
            if max(builds) != SUPPORTED_BUILD:
                raise RuntimeError(
                    f"This version of Play supports SC2 build {SUPPORTED_BUILD} only."
                )
            return builds[SUPPORTED_BUILD]
    raise FileNotFoundError("Open StarCraft II normally once, then close it and retry.")


def locate_build(build: int) -> Path | None:
    """Find a specific SC2 base build under the local installation, or None if missing."""
    found_install = False
    for root in install_roots():
        builds = versions(root)
        if builds and (root / "Support64").is_dir():
            found_install = True
            if build in builds:
                return builds[build]
    if found_install:
        return None
    raise FileNotFoundError("Open StarCraft II normally once, then close it and retry.")


def has_build(build: int) -> bool:
    try:
        return locate_build(build) is not None
    except FileNotFoundError:
        return False


def installed_builds() -> list[tuple[int, Path, int, bool]]:
    """Return installed SC2 builds as (build, folder, size_bytes, is_active)."""
    for root in install_roots():
        builds = versions(root)
        if builds and (root / "Support64").is_dir():
            active = max(builds)
            result = []
            for build, exe in sorted(builds.items(), reverse=True):
                folder = exe.parent
                total_bytes = 0
                for item in folder.rglob("*"):
                    try:
                        if item.is_file() and not item.is_symlink():
                            total_bytes += item.stat().st_size
                    except OSError:
                        pass
                is_active = build == SUPPORTED_BUILD or build == active
                result.append((build, folder, total_bytes, is_active))
            return result
    return []


def replay_builds() -> list[tuple[int, Path, int]]:
    """Return installed older SC2 replay builds as (build, folder, size_bytes)."""
    return [(b, p, s) for b, p, s, is_active in installed_builds() if not is_active]


def remove_build(build: int) -> None:
    """Delete an older SC2 Base<build> folder when SC2 is closed."""
    if build == SUPPORTED_BUILD:
        raise ValueError("Cannot remove the active StarCraft II build.")
    ensure_idle()
    for root in install_roots():
        builds = versions(root)
        if builds and (root / "Support64").is_dir():
            if build == max(builds):
                raise ValueError("Cannot remove the active StarCraft II build.")
            if build not in builds:
                raise FileNotFoundError(f"SC2 build {build} is not installed.")
            target = builds[build].parent
            if (
                not target.is_dir()
                or target.is_symlink()
                or target.parent != root / "Versions"
                or target.name != f"Base{build}"
            ):
                raise ValueError("Unexpected StarCraft II build folder.")
            shutil.rmtree(target)
            return
    raise FileNotFoundError("Open StarCraft II normally once, then close it and retry.")


def verify_binary(exe):
    with exe.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != RETAIL_SHA256:
            raise RuntimeError("The installed SC2 executable does not match the tested version.")


def verify_signature(exe: Path) -> None:
    """Verify Windows Authenticode signature and Blizzard Entertainment signer."""
    from ctypes import wintypes as wt

    class GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wt.DWORD),
            ("Data2", wt.WORD),
            ("Data3", wt.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class WINTRUST_FILE_INFO(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wt.DWORD),
            ("pcwszFilePath", wt.LPCWSTR),
            ("hFile", wt.HANDLE),
            ("pgKnownSubject", ctypes.POINTER(GUID)),
        ]

    class WINTRUST_DATA(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wt.DWORD),
            ("pPolicyCallbackData", wt.LPVOID),
            ("pSIPClientData", wt.LPVOID),
            ("dwUIChoice", wt.DWORD),
            ("fdwRevocationChecks", wt.DWORD),
            ("dwUnionChoice", wt.DWORD),
            ("pFile", ctypes.POINTER(WINTRUST_FILE_INFO)),
            ("dwStateAction", wt.DWORD),
            ("hWVTStateData", wt.HANDLE),
            ("pwszURLReference", wt.LPCWSTR),
            ("dwProvFlags", wt.DWORD),
            ("dwUIContext", wt.DWORD),
            ("pSignatureSettings", wt.LPVOID),
        ]

    class CRYPTOAPI_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wt.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    class CMSG_SIGNER_INFO_HEADER(ctypes.Structure):
        _fields_ = [
            ("dwVersion", wt.DWORD),
            ("Issuer", CRYPTOAPI_BLOB),
            ("SerialNumber", CRYPTOAPI_BLOB),
        ]

    class CERT_INFO_PARTIAL(ctypes.Structure):
        _fields_ = [
            ("dwVersion", wt.DWORD),
            ("SerialNumber", CRYPTOAPI_BLOB),
            ("SignatureAlgorithm_pszObjId", wt.LPSTR),
            ("SignatureAlgorithm_Parameters", CRYPTOAPI_BLOB),
            ("Issuer", CRYPTOAPI_BLOB),
        ]

    wintrust = ctypes.WinDLL("wintrust", use_last_error=True)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    wintrust.WinVerifyTrust.argtypes = [
        wt.HWND,
        ctypes.POINTER(GUID),
        ctypes.POINTER(WINTRUST_DATA),
    ]
    wintrust.WinVerifyTrust.restype = wt.LONG

    crypt32.CryptQueryObject.argtypes = [
        wt.DWORD,
        wt.LPCVOID,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(wt.DWORD),
        ctypes.POINTER(wt.HANDLE),
        ctypes.POINTER(wt.HANDLE),
        ctypes.POINTER(wt.LPVOID),
    ]
    crypt32.CryptQueryObject.restype = wt.BOOL
    crypt32.CryptMsgGetParam.argtypes = [
        wt.HANDLE,
        wt.DWORD,
        wt.DWORD,
        wt.LPVOID,
        ctypes.POINTER(wt.DWORD),
    ]
    crypt32.CryptMsgGetParam.restype = wt.BOOL
    crypt32.CertFindCertificateInStore.argtypes = [
        wt.HANDLE,
        wt.DWORD,
        wt.DWORD,
        wt.DWORD,
        wt.LPCVOID,
        wt.LPVOID,
    ]
    crypt32.CertFindCertificateInStore.restype = wt.LPVOID
    crypt32.CertGetNameStringW.argtypes = [
        wt.LPVOID,
        wt.DWORD,
        wt.DWORD,
        wt.LPVOID,
        wt.LPWSTR,
        wt.DWORD,
    ]
    crypt32.CertGetNameStringW.restype = wt.DWORD
    crypt32.CertFreeCertificateContext.argtypes = [wt.LPVOID]
    crypt32.CertFreeCertificateContext.restype = wt.BOOL
    crypt32.CertCloseStore.argtypes = [wt.HANDLE, wt.DWORD]
    crypt32.CertCloseStore.restype = wt.BOOL
    crypt32.CryptMsgClose.argtypes = [wt.HANDLE]
    crypt32.CryptMsgClose.restype = wt.BOOL

    action = GUID(
        0x00AAC56B,
        0xCD44,
        0x11D0,
        (ctypes.c_ubyte * 8)(0x8C, 0xC2, 0x00, 0xC0, 0x4F, 0xC2, 0x95, 0xEE),
    )
    file_info = WINTRUST_FILE_INFO(ctypes.sizeof(WINTRUST_FILE_INFO), str(exe), None, None)
    trust_data = WINTRUST_DATA(
        cbStruct=ctypes.sizeof(WINTRUST_DATA),
        dwUIChoice=2,  # WTD_UI_NONE
        fdwRevocationChecks=0,  # WTD_REVOKE_NONE
        dwUnionChoice=1,  # WTD_CHOICE_FILE
        pFile=ctypes.pointer(file_info),
        dwStateAction=1,  # WTD_STATEACTION_VERIFY
    )
    try:
        status = wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(trust_data))
    finally:
        trust_data.dwStateAction = 2  # WTD_STATEACTION_CLOSE
        wintrust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(trust_data))

    if status != 0:
        raise RuntimeError("The installed SC2 executable does not have a valid Blizzard signature.")

    store = wt.HANDLE()
    msg = wt.HANDLE()
    cert = None
    try:
        # CERT_QUERY_OBJECT_FILE=1, CONTENT_FLAG_PKCS7_SIGNED_EMBEDDED=1<<10, FORMAT_FLAG_BINARY=2
        if not crypt32.CryptQueryObject(
            1,
            str(exe),
            1 << 10,
            2,
            0,
            None,
            None,
            None,
            ctypes.byref(store),
            ctypes.byref(msg),
            None,
        ):
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
        size = wt.DWORD(0)
        # CMSG_SIGNER_INFO_PARAM = 6
        if not crypt32.CryptMsgGetParam(
            msg, 6, 0, None, ctypes.byref(size)
        ) or size.value < ctypes.sizeof(CMSG_SIGNER_INFO_HEADER):
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
        buf = ctypes.create_string_buffer(size.value)
        if not crypt32.CryptMsgGetParam(msg, 6, 0, buf, ctypes.byref(size)):
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
        signer = CMSG_SIGNER_INFO_HEADER.from_buffer(buf)
        query = CERT_INFO_PARTIAL(Issuer=signer.Issuer, SerialNumber=signer.SerialNumber)
        # X509_ASN_ENCODING | PKCS_7_ASN_ENCODING = 0x10001, CERT_FIND_SUBJECT_CERT = 11 << 16
        cert = crypt32.CertFindCertificateInStore(
            store, 0x00010001, 0, 11 << 16, ctypes.byref(query), None
        )
        if not cert:
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
        name_buf = ctypes.create_unicode_buffer(256)
        # CERT_NAME_SIMPLE_DISPLAY_TYPE = 4
        if not crypt32.CertGetNameStringW(cert, 4, 0, None, name_buf, len(name_buf)):
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
        if name_buf.value != "Blizzard Entertainment, Inc.":
            raise RuntimeError(
                "The installed SC2 executable does not have a valid Blizzard signature."
            )
    finally:
        if cert:
            crypt32.CertFreeCertificateContext(cert)
        if msg:
            crypt32.CryptMsgClose(msg)
        if store:
            crypt32.CertCloseStore(store, 0)


def map_bytes(arena):
    data = cached_archive(LADDER[arena])
    if not data:
        raise ValueError(f"{arena} is missing or changed. Choose another cached map.")
    return data


def ensure_idle():
    for process in psutil.process_iter(["name"]):
        if (process.info["name"] or "").lower() in CLIENTS:
            raise RuntimeError("StarCraft II is already open. Close it and try again.")


def external_environment(bundle):
    """Keep PyInstaller's private DLLs and Qt plugins out of the game's environment."""
    env = os.environ.copy()
    for key in ("PATH", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH", "PYTHONPATH"):
        if key in env:
            parts = env[key].split(os.pathsep)
            env[key] = os.pathsep.join(
                part for part in parts if not Path(part.strip('"')).is_relative_to(bundle)
            )
    return env


def launch(args, cwd, **options):
    # Reload can switch from PyInstaller to pythonw.exe while inheriting
    # _internal as the DLL directory. SC2 needs its own Support64 working
    # directory in the standard search order in both launch paths.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.SetDllDirectoryW.argtypes = [ctypes.c_wchar_p]
    saved = ctypes.create_unicode_buffer(32768)
    if kernel.GetDllDirectoryW(len(saved), saved) >= len(saved):
        raise RuntimeError("Cannot read the practice runtime path.")
    bundle = getattr(sys, "_MEIPASS", None) or saved.value
    env = external_environment(Path(bundle)) if bundle else None
    if not kernel.SetDllDirectoryW(None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return subprocess.Popen(args, cwd=cwd, env=env, **options)
    finally:
        kernel.SetDllDirectoryW(saved.value or None)


def configuration():
    """Fingerprint settings and key bindings without recording their actual contents."""
    root = documents()
    files = [
        root / "Variables.txt",
        *root.glob("Accounts/**/*.SC2Hotkeys"),
        *root.glob("Hotkeys/*.SC2Hotkeys"),
    ]
    return {
        str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
        for path in files
        if path.is_file()
    }


@contextmanager
def shared_settings():
    """Keep the original file readable. Retail overwrites window positions on exit.

    An ordinary Windows file handle with FILE_SHARE_READ. No changes to contents,
    file attributes, directory permissions, registry, or the game installation.
    """
    from ctypes import wintypes as wt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        wt.DWORD,
        wt.LPVOID,
        wt.DWORD,
        wt.DWORD,
        wt.HANDLE,
    ]
    kernel.CreateFileW.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    path = documents() / "Variables.txt"
    handle = kernel.CreateFileW(str(path), 0x80000000, 1, None, 3, 0, None)
    if handle == wt.HANDLE(-1).value:
        raise RuntimeError("Cannot protect SC2 settings. Open SC2 normally once, then close it.")
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def wait_for_socket(child, port, cancelled):
    deadline = now() + 55
    while now() < deadline:
        if cancelled():
            raise InterruptedError("Start cancelled.")
        if child.poll() is not None:
            raise RuntimeError(
                "SC2 closed during startup. Check that the display is active and SC2 opens normally."
            )
        process = psutil.Process(child.pid)
        if any(
            c.status == psutil.CONN_LISTEN and c.laddr == ("127.0.0.1", port)
            for c in process.net_connections(kind="tcp4")
        ):
            try:
                ws = connect(
                    f"ws://127.0.0.1:{port}/sc2api",
                    proxy=None,
                    compression=None,
                    open_timeout=4,
                    close_timeout=1,
                    ping_interval=None,
                    max_size=32 * 1024 * 1024,
                )
            except OSError:
                sleep(0.1)
                continue
            if child.poll() is None and any(
                c.laddr == ("127.0.0.1", port) and c.raddr == ws.local_address
                for c in process.net_connections(kind="tcp4")
            ):
                return ws
            ws.close()
            raise RuntimeError("SC2 session could not be verified.")
        sleep(0.075)
    raise TimeoutError("SC2 did not open its local API in time.")


class LocalGame:
    def __init__(self, child, ws, spec, cancelled=lambda: False):
        self.cancelled = cancelled
        self.child = child
        self.ws = ws
        self.spec = spec
        self.player = None
        self.status = sc.unknown
        self.serial = 0
        self.expected_keys = {}
        self._paced = False
        self._frame = None

    def request(self, name, **values):
        if name not in COMMANDS or (name == "observation" and values):
            raise ValueError("Outside the practice request list.")
        response = self._exchange(name, values)
        if response is not None:
            return getattr(response, name)

    def _exchange(self, name, values):
        serial = self._send(name, values)
        if name != "quit":
            return self._receive(name, serial)

    def _send(self, name, values):
        if name != "quit" and self.cancelled():
            raise InterruptedError("Practice cancelled.")
        if self.child.poll() is not None:
            raise RuntimeError("StarCraft II closed.")
        self.serial += 1
        req = sc.Request(id=self.serial, **{name: values})
        self.ws.send(req.SerializeToString())
        return self.serial

    def _receive(self, name, serial):
        timeout = 65 if name in {"create_game", "join_game", "restart_game", "start_replay"} else 10
        deadline = now() + timeout
        while not self.cancelled():
            try:
                response = sc.Response.FromString(self.ws.recv(timeout=0.25))
                break
            except TimeoutError:
                if now() >= deadline:
                    raise TimeoutError(f"SC2 timed out during {name}.") from None
        else:
            raise InterruptedError("Practice cancelled.")
        self.status = response.status
        if response.HasField("id") and response.id != serial:
            raise RuntimeError("SC2 replied out of sequence.")
        if response.error or not response.HasField(name):
            raise RuntimeError(f"SC2 rejected {name}: {' '.join(response.error)[:180]}")
        answer = getattr(response, name)
        if hasattr(answer, "error") and answer.HasField("error"):
            raise RuntimeError(f"{name}: {answer.Error.Name(answer.error)} {answer.error_details}")
        return response

    def profile(self):
        if self.spec.use_hotkeys:
            return profiles.temporary(documents(), self.spec.human)
        return nullcontext({})

    def create(self, data):
        if self.status != sc.launched:
            raise RuntimeError("Expected a fresh local SC2 instance.")
        with self.profile() as self.expected_keys:
            self.join(data)
        self.verify()

    def join(self, data):
        self.request(
            "create_game",
            local_map={"map_data": data},
            player_setup=[
                {"type": sc.Participant},
                {
                    "type": sc.Computer,
                    "race": RACES[self.spec.opponent],
                    "difficulty": LEVELS[self.spec.difficulty],
                },
            ],
            disable_fog=False,
            realtime=not self.spec.paced,
        )
        self.player = self.request(
            "join_game",
            race=RACES[self.spec.human],
            options={
                "raw": True,
                "score": False,
                "raw_affects_selection": False,
                "show_cloaked": False,
                "show_burrowed_shadows": False,
                "show_placeholders": False,
            },
        ).player_id

    def check_keys(self):
        if not self.expected_keys:
            return
        abilities = self.request("data", ability_id=True).abilities
        actual = {(a.button_name, a.hotkey) for a in abilities}
        if not all(item in actual for item in self.expected_keys.items()):
            raise RuntimeError(
                "SC2 did not load your custom hotkeys. Check the profile or use offline defaults."
            )

    def verify(self):
        info = self.request("game_info")
        slots = info.player_info
        if (
            self.status != sc.in_game
            or info.map_name != self.spec.arena
            or info.options.raw_affects_selection
            or not self.player
            or len(slots) != 2
            or not any(
                p.type == sc.Participant
                and p.player_id == self.player
                and p.race_actual == RACES[self.spec.human]
                and (not p.race_requested or p.race_requested == p.race_actual)
                for p in slots
            )
            or not any(
                p.type == sc.Computer
                and p.player_id != self.player
                and p.race_requested == RACES[self.spec.opponent]
                and (not p.race_actual or p.race_actual == p.race_requested)
                and p.difficulty == LEVELS[self.spec.difficulty]
                for p in slots
            )
        ):
            raise RuntimeError("Practice requires the selected human race and built-in AI.")
        self.check_keys()
        self._paced = self.spec.paced
        return info.map_name

    def restart(self):
        # A restart reads the profile again, even if the same client stays open.
        self._paced = False
        self._frame = None
        with self.profile() as self.expected_keys:
            self.request("restart_game")
        self.verify()

    def advance_one(self):
        """One fixed step after verification. Never expose a general human step command."""
        if not self._paced or self.player is None or self.status != sc.in_game:
            raise RuntimeError("No verified paced practice match.")
        return self._advance_observe()

    def _advance_observe(self):
        # SC2 processes requests in order. Queue just the observation behind
        # this step. Drain and validate both replies before another command.
        if self._frame is not None:
            raise RuntimeError("The previous practice frame has not been read.")
        tick = self._send("step", {"count": 1})
        frame = self._send("observation", {})
        result = self._receive("step", tick)
        self._frame = self._receive("observation", frame).observation
        return result

    def observe(self):
        if self.player is None or self.status not in (sc.in_game, sc.ended):
            raise RuntimeError("No verified practice match.")
        if self._frame is not None:
            response, self._frame = self._frame, None
            return response
        return self.request("observation")


@contextmanager
def open_client(exe, folder, port, spec, cancelled, *, bot=False, data_version=""):
    """Only the bot gets a window override. The human inherits SC2's display settings."""
    root = exe.parents[2]
    if data_version and not re.fullmatch(r"[0-9A-Fa-f]{32}", data_version):
        raise ValueError("Invalid SC2 data version.")
    with TemporaryDirectory(dir=folder, prefix="match-", ignore_cleanup_errors=True) as temp:
        args = [
            str(exe),
            "-listen",
            "127.0.0.1",
            "-port",
            str(port),
            "-dataDir",
            root.as_posix() + "/",
            "-tempDir",
            Path(temp).as_posix() + "/",
        ]
        if data_version:
            args.extend(["-dataVersion", data_version])
        options = {}
        if bot:
            args.extend(["-displayMode", "0", "-windowwidth", "800", "-windowheight", "600"])
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = 7  # SW_SHOWMINNOACTIVE
            options["startupinfo"] = startup
        if cancelled():
            raise InterruptedError("Start cancelled.")
        child = launch(args, root / "Support64", **options)
        game = None
        try:
            ws = wait_for_socket(child, port, cancelled)
            game = LocalGame(child, ws, spec, cancelled)
            ping = game.request("ping")
            if game.status != sc.launched or ping.base_build != int(exe.parent.name[4:]):
                raise RuntimeError("The installed client and SC2 API build differ.")
            yield game
        finally:
            close_client(child, game)


@contextmanager
def session(spec, folder, progress, cancelled):
    """Own one verified retail game for the lifetime of a built-in AI match."""
    ensure_idle()
    data = map_bytes(spec.arena)
    with single_client(spec, folder, progress, cancelled) as game:
        progress("Loading map")
        game.create(data)
        yield game


@contextmanager
def single_client(spec, folder, progress, cancelled, *, build=None, data_version=""):
    """Reserve a fresh local client for either practice or replay playback."""
    if build is None or build == SUPPORTED_BUILD:
        exe = locate()
        verify_binary(exe)
    else:
        exe = locate_build(build)
        if exe is None:
            raise FileNotFoundError(f"SC2 build {build} is not installed.")
        verify_signature(exe)
    with ownership.claim(), shared_settings():
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        ensure_idle()
        if progress:
            progress("Starting SC2")
        with open_client(exe, folder, port, spec, cancelled, data_version=data_version) as game:
            yield game


def close_client(child, game):
    if game:
        with suppress(Exception):
            game.request("quit")
    # SC2 can drop a queued quit if we close its socket immediately.
    # Keep the connection alive until the game has shut itself down.
    try:
        if child.poll() is None:
            child.wait(timeout=12 if game else 1)
    except subprocess.TimeoutExpired:
        # Only the child we launched, by held process handle. Never a name/PID search.
        child.terminate()
        child.wait(timeout=10)
        if game:
            raise RuntimeError(
                "The practice client was unresponsive and had to be closed."
            ) from None
    finally:
        if game:
            with suppress(Exception):
                game.ws.close()
