"""Play one original recording in a fresh, offline SC2 spectator client."""

import re
from pathlib import PureWindowsPath
from threading import Event

from PySide6.QtCore import QThread, Signal
from websockets.exceptions import ConnectionClosed

from companion.browsing import index
from companion.browsing.archive import checked_original
from companion.browsing.extract import verified_players
from companion.imports import decode_replay
from companion.map_depot import DIGEST, MAX_MAP
from companion.opponents.sources import ReplayUnavailable
from companion.opponents.tickets import MapUnavailable, bounded, digest
from companion.producer_replay import ProducerReplay

from . import client, queenbot
from .client import sc
from .roster import Catalog
from .simulation import Simulation


def parse_build(version: str) -> int | None:
    part = (version or "").rsplit(".", 1)[-1]
    return int(part) if re.fullmatch(r"[0-9]+", part) else None


def unsupported(version):
    if parse_build(version) is None:
        return "Recorded on an unknown StarCraft II version."
    return ""


class ClientDownloadRequired(Exception):
    def __init__(self, version: str, base_build: int):
        self.version = version
        self.base_build = base_build
        super().__init__(
            f"StarCraft II {version or f'build {base_build}'} is needed to watch this replay."
        )


def replay_map(folder, game, selected):
    key = game.map_hash
    if key:
        if not DIGEST.fullmatch(key):
            raise ValueError("Invalid replay map checksum.")
        if not selected:
            catalog = Catalog(
                folder, queenbot.PROJECT / "local/replay-opponents", client.SUPPORTED_BUILD
            )
            return catalog.map_data(key)
    else:
        # Watch stores the first 20 SHA-256 digits as the filename. Only use
        # that identifier, never the directory embedded in an untrusted replay.
        desc = game.raw_data["replay.initData"]["game_description"]
        path = PureWindowsPath(desc.get("map_file_name", ""))
        if path.suffix.casefold() == ".sc2map" and re.fullmatch(
            "[a-f0-9]{20}|[a-f0-9]{64}", path.stem
        ):
            key = path.stem
            if not selected:
                selected = folder / "practice" / "bot-matches" / "maps" / f"{key}.SC2Map"
    if not selected:
        raise MapUnavailable("This local recording needs its original map file.")
    try:
        if (
            not selected.is_absolute()
            or selected.drive.startswith("\\")
            or selected.is_symlink()
            or selected.suffix.casefold() not in {".sc2map", ".s2ma"}
        ):
            raise ValueError()
        data = bounded(selected, MAX_MAP)
    except (ValueError, OSError) as exc:
        raise MapUnavailable("Choose the original .SC2Map or .s2ma file on this PC.") from exc
    if not data.startswith(b"MPQ") or (key and not digest(data).startswith(key)):
        raise MapUnavailable("That file isn't the original map edition.")
    return data


def prepare(folder, card, store, archive, source, selected):
    try:
        raw = archive.original(card.origin)
        if raw is None and (store is not None or source is not None):
            raw = index.original(store, card.origin, path=source)
        checked_original(raw, card.origin)
    except (OSError, ValueError) as exc:
        raise ReplayUnavailable("The original replay is missing or changed.") from exc
    game = decode_replay(raw, tracker=ProducerReplay)
    verified_players(game)
    expected = parse_build(card.version)
    if not expected or game.base_build != expected or game.release_string != card.version:
        raise ValueError("The replay needs a different version of StarCraft II.")
    return raw, replay_map(folder, game, selected), game.base_build


def fetch_client(game, raw) -> tuple[int, str]:
    """Ask the retail SC2 client to download the replay's matching build and game data."""
    if game.status != sc.launched or game.player is not None:
        raise RuntimeError("Downloading client data requires a new SC2 client.")
    info = game._exchange("replay_info", {"replay_data": raw, "download_data": True}).replay_info
    if info.HasField("error"):
        raise RuntimeError(
            info.error_details or "StarCraft II could not download the required game version."
        )
    if not info.base_build or not info.data_version:
        raise RuntimeError("StarCraft II did not report the required client version.")
    return info.base_build, info.data_version


def play(game, raw, data, stop, ready):
    """Keep replay-only requests out of the participant command list."""
    if game.status != sc.launched or game.player is not None:
        raise RuntimeError("Spectating requires a new SC2 client.")
    ping = game.request("ping")
    info = game._exchange("replay_info", {"replay_data": raw, "download_data": False}).replay_info
    if (
        game.status != sc.launched
        or info.base_build != ping.base_build
        or not info.data_version
        or info.data_version.casefold() != ping.data_version.casefold()
    ):
        raise ValueError("The replay and installed SC2 game data are from different versions.")
    game._exchange(
        "start_replay",
        {
            "replay_data": raw,
            "map_data": data,
            "observed_player_id": 0,
            "disable_fog": True,
            "options": {"raw": True, "score": False, "raw_affects_selection": False},
            "realtime": False,
        },
    )
    if game.status != sc.in_replay:
        raise RuntimeError("SC2 did not enter replay mode.")
    if info.map_name and game.request("game_info").map_name != info.map_name:
        raise MapUnavailable("SC2 loaded a different map. Choose the original edition.")
    observer = game.request("observation").observation.player_common
    if game.status != sc.in_replay or observer.player_id != 0:
        raise RuntimeError("SC2 did not confirm spectator mode.")
    ready()
    # On build 98745 a realtime replay stays at loop zero. Pace single
    # simulation steps at Faster speed, without issuing any player commands.
    clock = Simulation(True)
    try:
        while game.status == sc.in_replay and clock.wait(stop):
            game._exchange("step", {"count": 1})
    except ConnectionClosed:
        # Closing the spectator window can disconnect before the process exits.
        return
    except RuntimeError:
        if game.child.poll() is None:
            raise


class ReplayViewer(QThread):
    """One spectator session shared by Discover, Library and Practice history."""

    changed = Signal()
    downloading_client = Signal()
    opened = Signal()
    failed = Signal(str, object)

    def __init__(self, window):
        super().__init__(window)
        self.folder = window.service.folder
        self.current = None
        self.stop_requested = Event()
        self.is_downloading = False
        self.allow_download = False
        self.downloading_client.connect(self.downloading)
        self.opened.connect(self.playing)
        self.finished.connect(self.done)

    def begin(self, card, store, archive, source, selected=None, *, allow_download=False):
        if self.current or unsupported(card.version):
            return
        self.current = card
        self.inputs = (store, archive, source, selected)
        self.allow_download = allow_download
        self.error = None
        self.is_downloading = False
        self.started_playback = False
        self.stop_requested.clear()
        self.changed.emit()
        self.start()

    def downloading(self):
        self.is_downloading = True
        self.changed.emit()

    def playing(self):
        self.is_downloading = False
        self.started_playback = True
        self.changed.emit()

    def stop(self):
        self.stop_requested.set()
        self.changed.emit()

    def done(self):
        origin = self.current.origin
        error = self.error
        self.current = self.inputs = self.error = None
        self.is_downloading = False
        self.allow_download = False
        self.changed.emit()
        if error and not self.stop_requested.is_set():
            self.failed.emit(origin, error)

    def run(self):
        try:
            client.ensure_idle()
            raw, data, base_build = prepare(self.folder, self.current, *self.inputs)
            if self.stop_requested.is_set():
                return
            if base_build == client.SUPPORTED_BUILD and not self.allow_download:
                with client.single_client(
                    None, self.folder, None, self.stop_requested.is_set
                ) as game:
                    play(game, raw, data, self.stop_requested, self.opened.emit)
                return
            if not self.allow_download:
                if client.locate_build(base_build) is None:
                    raise ClientDownloadRequired(self.current.version, base_build)
                try:
                    with client.single_client(
                        None, self.folder, None, self.stop_requested.is_set, build=base_build
                    ) as game:
                        play(game, raw, data, self.stop_requested, self.opened.emit)
                except ValueError as exc:
                    if "different versions" in str(exc):
                        raise ClientDownloadRequired(self.current.version, base_build) from exc
                    raise
                return
            self.downloading_client.emit()
            with client.single_client(None, self.folder, None, self.stop_requested.is_set) as game:
                target_build, data_version = fetch_client(game, raw)
            if self.stop_requested.is_set():
                return
            if client.locate_build(target_build) is None:
                raise RuntimeError(
                    f"StarCraft II did not install build {target_build}. "
                    "Open StarCraft II via Battle.net once and try again."
                )
            with client.single_client(
                None,
                self.folder,
                None,
                self.stop_requested.is_set,
                build=target_build,
                data_version=data_version,
            ) as game:
                play(game, raw, data, self.stop_requested, self.opened.emit)
        except Exception as exc:  # noqa: BLE001 - return launch errors to the originating ticket
            self.error = exc
