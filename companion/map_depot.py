"""Resolve melee maps by content hash. Only public map IDs reach Blizzard."""

import os
import re
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic

import httpx

from .maps import LADDER_MAPS

# Reviewed replay digest → map digest. Tournament editions sometimes share a name.
REVIEWED = {
    "ae7e4d9b863e2e379b2777f6e804381c9d2114248c09dc2d993ed1671e3f3076": (
        "King Sejong Station LE",
        "f3614abb9f664e3a1840065e8fde7f94e170bc75a2bd1630e12e3b60085146a7",
    ),
    "26863f8f980a675e560468c1e1fc1b454e973607378ebc75152c624dfe3e1c14": (
        "Lightshade LE",
        "25d76b460f27e3edce1d43939e1f39c6c803566fbf14a2e8bbf796faf85af1dc",
    ),
    "807976930f19f8d9386be2fd5ee7f634dc8c26ec74662ac5ab7ffcd8802fa7e3": (
        "Eternal Empire LE",
        "991c26073eaabf94fbd13aa9d4c2109f5f91ef2e01ab4e0f4cb0143ebbd55ec4",
    ),
    "21cf70c5eb2de7934aa903d8ce4c6bb7fb90916d65d01f1587cdb897b8038a18": (
        "Taito Citadel LE",
        "ea9d28118a7d7253784cc404f4412811896c2b004a31108b987307d1644ea5d3",
    ),
    "f4cf4d76535999b879f9f7ccb98f2c6364f9479a6b61decbba40cb1416102658": (
        "Blueshift LE",
        "9e05f75979e4b8d57e6ecde12510ea25d2d60286d09aa62ee01af309f6782061",
    ),
    "6931d7e414fafa2979d29b4a2cbaf5bd2631d95f7f0b5cad9c8e9da65a08a162": (
        "Lightshade LE",
        "53d02d758ba023e0d145e5e6c20a3013aaf70b41aa80a986cac905f9eb299804",
    ),
    "78a1327ddc7299e0329405bc21eeec489883c7f5d0515145445e366298050e72": (
        "Old Republic LE",
        "7c7c382bb619b7ecb5ebe904c0c1df00854728399889135442101d9fcf7f99ca",
    ),
    "0f4385ffea043511d6aab20713728bb4cbc405444e2752a598f080a3873b9a7c": (
        "[ESL] Gresvan",
        "6f86271a6231409aa75466193713b49ed3481aa7da4b5480e23f99efeceada56",
    ),
    "9cbf1bf3ec45aa376aac115a4e4bbdeea291ac93892382ec38eee0772c22953e": (
        "Pillars of Gold LE",
        "991e96a7b6dbde3a23ba6bad7886a5c0ab852c09f36a9627c326c48d9975ec9c",
    ),
    "2e5e67ec15118b553442875cf5336c39827fbaf42c85ccd84f573e0b52f37b0c": (
        "King Sejong Station LE",
        "8148c5d7978e05f17746384991e189032a42dd2ebd370aef3b9dd14363517c9c",
    ),
    "bae6bcf35c8b2b033182a925478f98df9d22a5ebbc48e53e1f3767554871ded5": (
        "White Rabbit LE",
        "52c09959ab14476749aa72530e2e6f5a4b1f9f7f0e68a7b9fac6eddea0995fdf",
    ),
    "93484bdec5b521f59a8f26ff2f079ec2a393dd74d022b9e7e6a1894b6c452fcc": (
        "World of Sleepers LE",
        "fb4ab2d5a4271b13fef1e7d9c0ca498fb7e8203e09d8da8eac8b8b386340edc6",
    ),
    "4f7e381267be51e423f9c7e149925280e6832b8548fad8276b535b1f4efd32d7": (
        "Eastwatch LE",
        "01216507b5c6160f4c6439254658ff17dbf5b3abdfe3f7f64123e912d16af82c",
    ),
    "e162007409569b33278f3c39000cfce39e044fc7e490ef821746d9daf007cf4c": (
        "Pillars of Gold LE",
        "9640d48186b8db3cd532b638604cc89ca4cd7967536f07b0852f12e3b94e34af",
    ),
    "b2231ea442e3fb9416cdad422bc6ed1dc648fc47808d55c494db8bdc68b10d47": (
        "[ESL] Ancient Cistern",
        "deb11a1d14146f8bba639a5298aeeb1b86e950f4b91a8290343f1989fb9e6e4e",
    ),
    "8cf19fabcd92093cd4c1d174005927d63af06a313ace3ede9d1fe03e3bf5fc10": (
        "[ESL] Oceanborn",
        "685031d06cf6912f489c54e58deaa1a5b0e5de56ae6d277a4cc2c40ba8e5fa7c",
    ),
    "e7433d75a1eb110d89bd9d5d5798be5b2ef803b6cf9266f1e23625e9c4bcb29f": (
        "[ESL] Oceanborn",
        "42f1f42e75835b35341960fbb9e56a436fa31054d03ba24f8bd8fb646a6eee68",
    ),
    "5e5e14d2b4b6d5e4ef3220aaff8de4524382e3a49e1ec3b80c775817abd4a02b": (
        "Waterfall",
        "c4efd42998491da17caaaf87cdb8576958975b544c6baa70bee5c3354ced3de2",
    ),
    "561c0070af1004f7138fe62b7a98d909888daf9822582fd53656345b01779efb": (
        "10000 Feet LE",
        "5699cfd7055c334f7bccce4798a378e25d3453c6294175aca309440f0a9fcb57",
    ),
    "bc62710191d8a55a30743f949ddf01e6517c04dde2fa87e8c139e54e8fb1aedc": (
        "10000 Feet LE",
        "5699cfd7055c334f7bccce4798a378e25d3453c6294175aca309440f0a9fcb57",
    ),
    "a296d97a7b4b4fc246784c94ff276339147c995e00d238aeae308156af1ce9b0": (
        "Tokamak LE",
        "d435849d8dab8b07574749010278dd111bd14a66f7ca7d1c55a49c8d2d287e53",
    ),
}

# Published ladder editions, used only if the original replay is no longer available.
LADDER = {
    "At Eternity's Edge LE": "d340aff4e6cefd978986f38f8a01d63e7b87e56ca764db706a418d97a4113b34",
    "Blackrock LE": "8d36855e0556dfcb38f59b9d7c24c9a959c001a215030d3c8150ad9ea391bfe6",
    "Fear and Faith LE": "5f3d3d8f928d06222c2f31028ebf47e2d9124e6222188a259267e3d9851d7e04",
    "Lockdown LE": "c344272e2067890edc8a888e53cbdb52e5186eae953e6891365ee66eb87c37a9",
    "Old Sun Temple LE": "7ed558024c008d5ec29e275a93f9210e1c2c9a2aac1344081bf374dd7ec86eb4",
    "Rainfall LE": "a697c6346cf091c062a1c3bb0eebd3b5a63d1b4517a8b1e38b9ea20b6804888b",
    "Rorschach LE": "b78623123c7394482d190cc33414844ff7b2fca34e803447a75bf01316ac4c9c",
    "Sanctuary III LE": "de8717e3aff6ad5e5a716714e3c70f22f3432a0d9f01b6cfaea09e3acb4e0071",
    "Washout LE": "985f80ae0a5f0cb0b9ac9da63325732e4b5a192fe28979f4b2fa3295418a89fd",
}


@dataclass(frozen=True)
class MapCard:
    name: str
    origin: str
    creator: str = ""
    detail: str = ""

    @property
    def title(self):
        # Some old timing sheets have no map field. Their reviewed replay does.
        if reviewed := REVIEWED.get(self.origin):
            return reviewed[0]
        return self.name.split(" · ")[0]

    @property
    def in_pool(self):
        # A map can stay on the ladder across revisions. Tournament editions
        # share a title, but still need the exact map archive for their terrain.
        def title(name):
            name = re.sub(r"^\[(?:EWC|ESL|M)\]\s*", "", name.split(" · ")[0], flags=re.IGNORECASE)
            return name.casefold().removesuffix(" le")

        return title(self.title) in {title(name) for name in LADDER_MAPS}


MAX_MAP = 24 * 1024 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")


def remember_map(folder, origin, key):
    """Disposable index for local imports. Never retain a replay path or its contents."""
    if not folder or not DIGEST.fullmatch(origin) or not key or not DIGEST.fullmatch(key):
        return
    try:
        index = folder / "map-previews" / "refs"
        index.mkdir(parents=True, exist_ok=True)
        (index / origin).write_text(key, encoding="ascii")
    except OSError:
        pass


def resolve(folder, card):
    """Prefer the exact edition, including organizer variants and rematches."""
    if reviewed := REVIEWED.get(card.origin):
        return reviewed[1], False
    if DIGEST.fullmatch(card.origin):
        try:
            with (folder / "map-previews" / "refs" / card.origin).open("rb") as stream:
                key = stream.read(65).decode("ascii")
            if DIGEST.fullmatch(key):
                return key, False
        except (OSError, UnicodeError):
            pass

        # Installed catalogs predating map previews still have their original games.
        from .discovery import local_source, verified_replay

        if (source := local_source(folder, card)) and (
            data := verified_replay(*source, card.origin)
        ):
            import sc2reader

            game = sc2reader.load_replay(BytesIO(data), load_level=1, load_map=False)
            if DIGEST.fullmatch(game.map_hash or ""):
                remember_map(folder, card.origin, game.map_hash)
                return game.map_hash, False
    return LADDER.get(card.name), True


def cache_file(key):
    if not DIGEST.fullmatch(key):
        raise ValueError("Invalid map digest.")
    if base := os.environ.get("PROGRAMDATA"):
        cache = Path(base) / "Blizzard Entertainment" / "Battle.net" / "Cache"
        return cache / key[:2] / key[2:4] / f"{key}.s2ma"


def cached_archive(key):
    """Read verified local bytes only. Offline practice must never fetch a map."""
    if path := cache_file(key):
        try:
            with path.open("rb") as stream:
                data = stream.read(MAX_MAP + 1)
            if len(data) <= MAX_MAP and sha256(data).hexdigest() == key:
                return data
        except OSError:
            pass


def archive(key, *, transport=None):
    """Check the existing Battle.net cache first. Never modify it or follow redirects."""
    if data := cached_archive(key):
        return data
    deadline = monotonic() + 15
    with httpx.Client(timeout=5, trust_env=False, transport=transport) as client:
        for region in ("eu", "us"):
            url = f"https://{region}-s2-depot.classic.blizzard.com/{key}.s2ma"
            try:
                with client.stream("GET", url, headers={"Accept-Encoding": "identity"}) as response:
                    if response.status_code != 200:
                        continue
                    data = bytearray()
                    for block in response.iter_bytes(65536):
                        if len(data) + len(block) > MAX_MAP or monotonic() > deadline:
                            raise ValueError("Map too large or slow.")
                        data.extend(block)
                    if sha256(data).hexdigest() != key:
                        raise ValueError("Unexpected map contents.")
                    return bytes(data)
            except httpx.HTTPError:
                continue
    raise ValueError("Map unavailable.")
