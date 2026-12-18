"""Current 1v1 melee editions, with offline measurements from play.map_routes.MapReader."""

from statistics import median
from typing import NamedTuple


class Edition(NamedTuple):
    digest: str
    ground: tuple[int, ...]
    air: tuple[int, ...]
    natural: tuple[int, ...]
    third: tuple[int, ...]


# https://news.blizzard.com/en-us/article/24259080
# One rounded measurement per start pair (main routes) or start (expansions).
# Update the digest and its measurements together when the pool rotates.
POOL = {
    "At Eternity's Edge LE": Edition(
        "d340aff4e6cefd978986f38f8a01d63e7b87e56ca764db706a418d97a4113b34",
        (168,),
        (153,),
        (30, 30),
        (37, 36),
    ),
    "Blackrock LE": Edition(
        "8d36855e0556dfcb38f59b9d7c24c9a959c001a215030d3c8150ad9ea391bfe6",
        (181,),
        (148,),
        (36, 36),
        (34, 34),
    ),
    "Fear and Faith LE": Edition(
        "5f3d3d8f928d06222c2f31028ebf47e2d9124e6222188a259267e3d9851d7e04",
        (163, 163, 163, 163, 191, 191),
        (125, 125, 125, 125, 177, 177),
        (29, 29, 29, 29),
        (40, 40, 40, 40),
    ),
    "Lockdown LE": Edition(
        "c344272e2067890edc8a888e53cbdb52e5186eae953e6891365ee66eb87c37a9",
        (173,),
        (134,),
        (30, 30),
        (35, 35),
    ),
    "Old Sun Temple LE": Edition(
        "7ed558024c008d5ec29e275a93f9210e1c2c9a2aac1344081bf374dd7ec86eb4",
        (165, 165, 165, 165, 212, 212),
        (123, 123, 123, 123, 174, 174),
        (35, 35, 35, 35),
        (37, 37, 37, 37),
    ),
    "Rainfall LE": Edition(
        "a697c6346cf091c062a1c3bb0eebd3b5a63d1b4517a8b1e38b9ea20b6804888b",
        (185,),
        (151,),
        (31, 31),
        (32, 32),
    ),
    "Rorschach LE": Edition(
        "b78623123c7394482d190cc33414844ff7b2fca34e803447a75bf01316ac4c9c",
        (199,),
        (121,),
        (38, 38),
        (28, 28),
    ),
    "Sanctuary III LE": Edition(
        "de8717e3aff6ad5e5a716714e3c70f22f3432a0d9f01b6cfaea09e3acb4e0071",
        (177,),
        (151,),
        (31, 31),
        (29, 29),
    ),
    "Washout LE": Edition(
        "985f80ae0a5f0cb0b9ac9da63325732e4b5a192fe28979f4b2fa3295418a89fd",
        (166,),
        (135,),
        (24, 24),
        (38, 38),
    ),
}
LADDER = {name: edition.digest for name, edition in POOL.items()}
LADDER_MAPS = tuple(POOL)
METRICS = ("ground", "air", "natural", "third")


def relative(values, reference):
    """Use one vote per map. Keep ties straddling a cut in the middle third."""
    count = len(reference) // 3

    def classify(distance):
        if sum(v <= distance for v in reference) <= count:
            return "Short"
        if sum(v >= distance for v in reference) <= count:
            return "Long"
        return "Typical"

    bands = {classify(value) for value in values}
    return next(iter(bands)) if len(bands) == 1 else "Varies"


def map_medians(metric):
    return tuple(round(median(getattr(edition, metric))) for edition in POOL.values())


def distance_label(metric, values):
    return relative(values, map_medians(metric))


def characteristics(name):
    edition = POOL[name]
    return tuple(distance_label(metric, getattr(edition, metric)) for metric in METRICS)
