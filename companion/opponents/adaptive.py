"""Data exchanged between Play and the private bot for one experimental matchup."""

import json
from dataclasses import asdict, dataclass
from hashlib import sha256
from string import hexdigits

from .anchors import Blueprint, prerequisite
from .sites import Sites

MODE = "adaptive"
FORMAT = 1


def checksum(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(data).hexdigest()


def branch(source, target, start, controller):
    """Both spawns have independent layouts, including on the original map."""
    if any(
        not isinstance(v, str) or len(v) != 64 or not all(c in hexdigits for c in v)
        for v in (source, target, controller)
    ):
        raise ValueError("Missing or invalid Adaptive map, source or controller.")
    return checksum([MODE, FORMAT, source, target, tuple(map(float, start)), controller])


def unpack_sites(data):
    return Sites(
        home=tuple(data["home"]),
        enemy=tuple(data["enemy"]),
        bases=tuple(map(tuple, data["bases"])),
        natural=tuple(data["natural"]),
        enemy_natural=tuple(data["enemy_natural"]),
        ramp=tuple(data["ramp"]) if data["ramp"] else None,
        rally=tuple(data["rally"]),
        worker_line=tuple(data["worker_line"]),
        tiles={int(i): tuple(p) for i, p in data["tiles"].items()},
        powered_by={int(i): j for i, j in data["powered_by"].items()},
    )


@dataclass(frozen=True)
class Adaptation:
    source: str
    target: str
    arena: str
    controller: str
    pattern: Blueprint
    variants: dict[str, Sites]

    def check(self, plan):
        if prerequisite(plan) or checksum(plan) != self.source or len(self.variants) != 2:
            raise ValueError("Wrong source opening or missing spawn in Adaptive.")
        homes = {v.home for v in self.variants.values()}
        steps = {i for i, g in enumerate(plan["goals"]) if g["site"] is not None}
        if (
            len(homes) != 2
            or len(self.pattern.injects) != len(plan.get("injects", ()))
            or set(self.pattern.anchors) != steps
            or not self.arena
        ):
            raise ValueError("Incomplete map adaptation.")
        for key, sites in self.variants.items():
            if (
                key != branch(self.source, self.target, sites.home, self.controller)
                or {sites.home, sites.enemy} != homes
                or set(sites.tiles) != steps
                or not sites.bases
                or sites.bases[0] != sites.home
            ):
                raise ValueError("Changed spawn, controller or sites in Adaptive.")

    def for_spawn(self, start, enemy):
        key = branch(self.source, self.target, start, self.controller)
        sites = self.variants.get(key)
        if not sites or sites.enemy != tuple(enemy):
            raise ValueError("The live starts do not match the selected map.")
        return key, sites

    def payload(self):
        return {
            "mode": MODE,
            "version": FORMAT,
            "source": self.source,
            "target": self.target,
            "arena": self.arena,
            "controller": self.controller,
            "pattern": self.pattern.payload(),
            "variants": {k: asdict(s) for k, s in self.variants.items()},
        }

    @classmethod
    def load(cls, data, plan):
        if data.get("mode") != MODE or data.get("version") != FORMAT:
            raise ValueError("Unsupported Adaptive version.")
        value = cls(
            data["source"],
            data["target"],
            data["arena"],
            data["controller"],
            Blueprint.load(data["pattern"]),
            {k: unpack_sites(sites) for k, sites in data["variants"].items()},
        )
        value.check(plan)
        return value
