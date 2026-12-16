"""On-demand tournament downloads and offline, read-only catalogs for Discover."""

from dataclasses import dataclass
from functools import lru_cache
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

import httpx

from .imports import MAX_REPLAY, decode_replay, replay_builds
from .map_depot import remember_map
from .planning.benchmarks import fingerprint, observed
from .planning.catalog import opening
from .planning.producers import extract_producers
from .planning.profiles import REPLAY_DEFAULTS
from .planning.spec import LOOPS
from .replay_store import ReplayStore
from .tournament_files import HANGZHOU, HSC27, HSC28, HSC29

# Event-scoped account IDs. Tournament accounts differ from ladder accounts.
HSC = {3141896: "Clem", 2361139: "HeroMarine", 1143713: "uThermal"}
EWC25 = {9691216: "Cure", 9691256: "ByuN", 9691280: "HeroMarine", 9687740: "Maru", 9687776: "Clem"}
EWC24 = {
    10850597: "Cure",
    10850200: "Oliveira",
    10850779: "Maru",
    10850726: "ByuN",
    10850485: "Clem",
    10850780: "GuMiho",
    10850382: "HeroMarine",
    10850450: "Spirit",
    10850547: "Coffee",
}
KATOWICE = {
    10714105: "Maru",
    10713884: "Cure",
    10714106: "ByuN",
    10714128: "Clem",
    10713920: "GuMiho",
    10713649: "HeroMarine",
    10713249: "Spirit",
    10713921: "Bunny",
    10714028: "Oliveira",
    10714158: "Kelazhur",
}
SPRING = {
    13339099: "ByuN",
    13339206: "Cure",
    13339043: "Clem",
    13339168: "Spirit",
    13339205: "Maru",
    13338882: "Oliveira",
    13338827: "GuMiho",
    13339042: "HeroMarine",
    13339270: "Bunny",
    13339100: "Ryung",
    13339208: "Future",
    13339153: "Kelazhur",
}


@dataclass(frozen=True)
class Event:
    name: str
    roster: dict[int, str]
    files: dict[str, str]
    size: str
    archive: bool = False
    region: str = "eu"


EVENTS = {
    "hsc29": Event("HomeStory Cup XXIX · 2026", HSC, HSC29, "10 MB"),
    "hsc28": Event("HomeStory Cup XXVIII · 2026", HSC, HSC28, "9 MB"),
    "hangzhou26": Event(
        "Hangzhou All-Star · 2026",
        {12361211: "Clem", 12361562: "Maru"},
        HANGZHOU,
        "3 MB",
        region="cn",
    ),
    "fel25": Event(
        "FEL Cracow · 2025",
        {3141896: "Clem", 1143713: "uThermal", 5179818: "Spirit"},
        {
            "1Bu5OwUjiPvAXYZuVmkOrq7d_A2WxwNrr": "34b2822fe123b5125b7a28c1bd0f237b0644cc012775f2aca361cd2380ee66d3"
        },
        "12 MB",
        True,
        "eu",
    ),
    "ewc25": Event(
        "Esports World Cup · 2025",
        EWC25,
        {
            "1UhMpPlTQDB78j_afLoCTATkFDWjq7SoQ": "65781db00efc0432541bc18601818737eb408a9dda4ef7ad7e304ad329671353"
        },
        "23 MB",
        True,
    ),
    "hsc27": Event(
        "HomeStory Cup XXVII · 2025",
        {
            4054275: "BabyMarine",
            9608032: "Ryung",
            2361139: "HeroMarine",
            1143713: "uThermal",
            3437982: "Kelazhur",
            5179818: "Spirit",
        },
        HSC27,
        "14 MB",
    ),
    "dallas25": Event(
        "DreamHack Dallas · 2025",
        {5119130: "Maru", 4516738: "Clem", 4170312: "Bunny"},
        {
            "1am1m7Ny5pdVjnet-JbHc4MBybAtBckpE": "cb5b74d1e254fd94edb5f4cee600c2b0b7bf849ff875b0aac14f48e95e56a8b2"
        },
        "18 MB",
        True,
        "us",
    ),
    "hsc26": Event(
        "HomeStory Cup XXVI · 2024",
        {
            3141896: "Clem",
            2361139: "HeroMarine",
            3885137: "GuMiho",
            3437982: "Kelazhur",
            9608032: "Ryung",
            2102879: "Moja",
            4233778: "Maru",
            5179818: "Spirit",
            4054275: "BabyMarine",
            6413702: "BattleB",
        },
        {
            "2024_HomeStory_Cup_XXVI.zip": "9435786ed09138661f4daa158a0ad95f90b712ca49826d93f4f42d7322524f97"
        },
        "34 MB",
        True,
        "eu",
    ),
    "ewc24": Event(
        "Esports World Cup · 2024",
        EWC24,
        {"2024_05_EWC.zip": "7accf3b00894b889957a4923b826690dfe431916483e7d1ebc617433901689bc"},
        "36 MB",
        True,
    ),
    "hsc25": Event(
        "HomeStory Cup XXV · 2024",
        {
            3141896: "Clem",
            2361139: "HeroMarine",
            3885137: "GuMiho",
            3437982: "Kelazhur",
            9608032: "Ryung",
            2102879: "Moja",
            8076443: "CuKu",
            1143713: "uThermal",
        },
        {
            "2024_HomeStory_Cup_XXV.zip": "13c17522fb31d30737ec69df668597ea85627da6779831352b15317975cbccfd"
        },
        "32 MB",
        True,
        "eu",
    ),
    "spring24": Event(
        "ESL Masters Spring · 2024",
        SPRING,
        {
            "2024_03_ESL_SC2_Masters_Spring_Finals.zip": "5850ce4273d8470fdc0394874ec33db31e228f3282b9e01eeb7f40120d6cab4e"
        },
        "49 MB",
        True,
        "us",
    ),
    "kat24": Event(
        "IEM Katowice · 2024",
        KATOWICE,
        {
            "2024_01_IEM_Katowice.zip": "a0bec492008565f9c24c0418fdccd17db04671d7f289d41a244fee82614e1af5"
        },
        "89 MB",
        True,
    ),
    "hsc24": Event(
        "HomeStory Cup XXIV · 2023",
        {
            3141896: "Clem",
            2361139: "HeroMarine",
            4054275: "BabyMarine",
            5179818: "Spirit",
            6705043: "Dolan",
            8076443: "CuKu",
        },
        {
            "2023_HomeStory_Cup_XXIV.zip": "cec0bce9f970d727231e22a8c87d7c218009c16a27056f7f34bd12f30d073546"
        },
        "37 MB",
        True,
        "eu",
    ),
}
MAX_ARCHIVE = 100_000_000
ZENODO = "https://zenodo.org/api/records/14963356"


def cached(path, digest, limit):
    if not path.exists() or path.stat().st_size > limit:
        return False
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest() == digest


def local_source(folder, build):
    """Only revisit files from the verified tournament manifest. Never start a download."""
    for event in EVENTS.values():
        if event.name != build.creator:
            continue
        for digest in event.files.values():
            path = folder / "discover" / "files" / digest
            if (event.archive or build.origin == digest) and path.is_file():
                return path, event.archive
    return None


# Catalogs created before map previews have no map index. Remember only the
# digests seen while scanning each verified ZIP, never the decompressed games.
_member_digests = {}


def verified_replay(path, archive, origin):
    """Look up one exact game in an already downloaded tournament pack."""
    if not cached(path, path.name, MAX_ARCHIVE if archive else MAX_REPLAY):
        return None
    if archive:
        with ZipFile(path) as games:
            for index, entry in enumerate(games.infolist()):
                if entry.file_size > MAX_REPLAY or not entry.filename.lower().endswith(
                    ".sc2replay"
                ):
                    continue
                slot = (path.name, index)
                if _member_digests.get(slot, origin) != origin:
                    continue
                data = games.read(entry)
                digest = sha256(data).hexdigest()
                _member_digests[slot] = digest
                if digest == origin:
                    return data
        return None
    data = path.read_bytes()
    return data if sha256(data).hexdigest() == origin else None


@lru_cache(maxsize=32)
def local_producers(path, archive, origin, pid, last):
    """Restore a legacy timeline in memory from the exact game, off the UI thread."""
    data = verified_replay(path, archive, origin)
    if not data:
        return []
    game = decode_replay(data)
    if not any(p.pid == pid and p.play_race == "Terran" for p in game.players):
        return []
    return extract_producers(game.events, pid, min(game.frames, last))


def chunks(client, url, limit, check):
    size = 0
    with client.stream("GET", url) as r:
        r.raise_for_status()
        for chunk in r.iter_bytes(65536):
            check()
            size += len(chunk)
            if size > limit:
                raise ValueError("Tournament file exceeds the download limit.")
            yield chunk


def cache_file(client, url, path, digest, limit, check):
    path.parent.mkdir(parents=True, exist_ok=True)
    checksum = sha256()
    pending = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            pending = Path(tmp.name)
            for chunk in chunks(client, url, limit, check):
                checksum.update(chunk)
                tmp.write(chunk)
        if checksum.hexdigest() != digest:
            raise ValueError("This download differs from the verified tournament file.")
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def source(client, key, check):
    if key.startswith("/rep/"):
        return "https://sc2rep.ru" + key
    if key.endswith(".zip"):
        import json

        record = json.loads(b"".join(chunks(client, ZENODO, 2_000_000, check)))
        entry = next((x for x in record["files"] if x["key"] == key), None)
        if not entry or entry["size"] > MAX_ARCHIVE:
            raise ValueError("The published replay pack has changed.")
        return f"{ZENODO}/files/{key}/content"
    return f"https://drive.usercontent.google.com/download?id={key}&export=download&confirm=t"


def candidates(data, event, profile=None):
    game = decode_replay(data)
    if (
        len(game.players) != 2
        or not all(p.is_human for p in game.players)
        or game.frames < 180 * LOOPS
    ):
        return
    if game.players[0].team.number == game.players[1].team.number:
        return
    roster = {
        p.team.number: event.roster[p.toon_id]
        for p in game.players
        if p.play_race == "Terran" and p.region == event.region and p.toon_id in event.roster
    }
    if not roster:
        return
    for b in replay_builds(game, data):
        t = b.track
        if not t or t.ready is None or b.team not in roster or b.matchup == "TvX":
            continue
        b.creator = event.name
        b.player = roster[b.team]
        if fingerprint(b) not in REPLAY_DEFAULTS:
            b.cutoff = min(420, int(t.end / LOOPS))
            b.name = opening(b).tournament_name(b.player)
        if observed(b) and b.visible and t.ready < b.cutoff * LOOPS:
            if profile:
                remember_map(profile, b.origin, getattr(game, "map_hash", None))
            yield b


def sync(folder, key, progress, check, *, transport=None):
    """Only publish a new index after a complete, verified scan. Keep raw games for offline use."""
    event = EVENTS[key]
    store = ReplayStore(folder)
    skipped = 0

    def add(data):
        nonlocal skipped
        try:
            yield from candidates(data, event, folder.parent)
        except ValueError:
            skipped += 1

    def openings():
        with httpx.Client(timeout=30, transport=transport) as client:
            for i, (file_id, digest) in enumerate(event.files.items(), 1):
                check()
                path = folder / "files" / digest
                limit = MAX_ARCHIVE if event.archive else MAX_REPLAY
                progress(
                    f"Fetching {event.size}"
                    if event.archive
                    else f"Reading replay {i} of {len(event.files)}"
                )
                if not cached(path, digest, limit):
                    url = source(client, file_id, check)
                    cache_file(client, url, path, digest, limit, check)
                if not event.archive:
                    yield from add(path.read_bytes())
                    continue
                with ZipFile(path) as archive:
                    files = [
                        x for x in archive.infolist() if x.filename.lower().endswith(".sc2replay")
                    ]
                    if len(files) > 1000 or sum(f.file_size for f in files) > 500_000_000:
                        raise ValueError("Unexpected tournament archive size.")
                    for j, item in enumerate(files, 1):
                        check()
                        progress(f"Reading game {j} of {len(files)}")
                        if item.file_size <= MAX_REPLAY:
                            yield from add(archive.read(item))

    count = store.replace(key, event.name, openings(), check)
    return count, skipped
