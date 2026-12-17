"""Small, participant-only decisions for the replay continuation."""

from math import dist

from companion.opponents.tracker import FPS


def cast(u, names, target=None):
    """Only try a command which SC2 currently offers to this participant."""
    for action in u.abilities:
        if action.name in names:
            return u(action, target) if target is not None else u(action)
    return False


def channeling(unit):
    return bool(unit.orders) and unit.orders[0].ability.link_name in {
        "ViperConsumeStructure",
        "ChannelSnipe",
        "NeuralParasite",
    }


def scan_reserve(orbitals):
    """Leave a single scan after the second Orbital, preserving early MULE income."""
    if len(orbitals) < 2:
        return None
    return max(orbitals, key=lambda cc: (cc.energy, cc.tag)).tag


class Scanner:
    """Respond to a hit the player could hear, without reading hidden attackers."""

    def __init__(self):
        self.hit = None
        self.ready_at = 0

    def hurt(self, now, unit, damage):
        if now < self.ready_at or damage < 10:
            return
        if (
            unit.type_id.name in {"MARINE", "MARAUDER"}
            and damage in {10, 20}
            and any(b.name.startswith("STIMPACK") for b in unit.buffs)
        ):
            return
        if self.hit and now - self.hit[0] < 4 * FPS:
            return
        self.hit = now, unit.position

    def reveal(self, ai, now, visible):
        if not self.hit:
            return False
        since, point = self.hit
        if now - since < round(0.55 * FPS):
            return False
        if (
            now - since >= 4 * FPS
            or any(dist(e.position, point) <= 11 and (e.can_attack or e.energy) for e in visible)
            or any(
                unit.type_id.name in {"RAVEN", "MISSILETURRET"}
                and unit.is_ready
                and dist(unit.position, point) < 10
                for unit in ai.all_own_units
            )
        ):
            self.hit = None
            return False
        for cc in ai.townhalls.ready:
            if (
                cc.type_id.name == "ORBITALCOMMAND"
                and cc.energy >= 50
                and cc.tag not in ai.unit_tags_received_action
                and cast(cc, {"SCANNERSWEEP_SCAN"}, point)
            ):
                self.hit = None
                self.ready_at = now + round(16 * FPS)
                return True
        return False


def consume(ai, reserve, busy, visible):
    """Charge one idle Viper on a healthy local base away from the fight."""
    for unit in reserve:
        if (
            unit.type_id.name != "VIPER"
            or unit.energy >= 100
            or not unit.is_idle
            or unit.tag in busy
            or unit.tag in ai.unit_tags_received_action
        ):
            continue
        for base in ai.townhalls.ready:
            if (
                base.health_percentage > 0.85
                and base.health > 900
                and dist(unit.position, base.position) < 9
                and not any(dist(base.position, e.position) < 16 for e in visible)
                and cast(unit, {"VIPERCONSUMESTRUCTURE_VIPERCONSUME"}, base)
            ):
                return unit.tag
    return None
