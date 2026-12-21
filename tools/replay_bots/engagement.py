"""Short local observations for an active ground engagement in private trials."""

from collections import deque
from dataclasses import dataclass
from math import dist

from companion.opponents.continuation import SUPPORT
from companion.opponents.tracker import FPS
from tools.replay_bots.director import WEIGHT
from tools.replay_bots.pressure import incapacitated, targetable

WORKERS = {"SCV", "DRONE", "PROBE", "MULE"}
CASTERS = {"VIPER", "INFESTOR", "DISRUPTOR", "HIGHTEMPLAR", "GHOST"}
SEVERE = {"LOSS_EMPHATIC", "LOSS_OVERWHELMING", "LOSS_DECISIVE"}


def simulate(ai, own, enemies):
    from sc2.units import Units

    result = ai.mediator.can_win_fight(own_units=Units(own, ai), enemy_units=Units(enemies, ai))
    return result.name if result is not None else None


def power(u):
    kind = u.type_id.name
    if kind in WORKERS:
        return 1
    return WEIGHT.get("SIEGETANK" if kind == "SIEGETANKSIEGED" else kind, 2)


def remaining(u):
    # Include Protoss shields. A fallback is useful for partial observations.
    total = getattr(u, "health_max", 0) + getattr(u, "shield_max", 0)
    if total:
        return (u.health + u.shield) / total
    return getattr(u, "health_percentage", 1.0)


def fighter(u):
    return (
        u.can_attack_ground
        and not u.is_flying
        and not u.is_transforming
        and u.type_id.name not in SUPPORT
        and not incapacitated(u)
    )


@dataclass(frozen=True, slots=True)
class Assessment:
    action: str
    forecast: str | None
    front: float
    home: float
    transit: float
    arriving: float
    danger: bool

    @property
    def pressing(self):
        return self.action == "press"


class Engagement:
    """Track a moving fight separately from the opening's fixed contact radius."""

    def __init__(self, ai, emit, now):
        self.ai = ai
        self.emit = emit
        self.last_progress = now
        self.objective = None
        self.closest = None
        self.shots = {}
        self.previous = {}
        self.trades = deque()
        self.distances = {}
        self.last_contact = self.losing_since = self.regroup_since = None
        self.next_prediction = self.next_report = 0
        self.prediction = self.predicted_power = self.last_action = None

    def deaths(self, now, dead):
        # A disappearance can mean fog, transport or morph. Use only a reported
        # death of a unit actually observed at this fight within the last second.
        for tag in dead.intersection(self.previous):
            last, own, hp = self.previous.pop(tag)
            if now - last <= FPS:
                self.trades.append((now, own, hp))

    def exchange(self, now, local, targets):
        recent = {tag: row for tag, row in self.previous.items() if now - row[0] <= FPS}
        for own, group in ((True, local), (False, targets)):
            for u in group:
                # Supply-equivalent health lost. Healing and vanished targets
                # grant no credit. This measures local trades, not kill credit.
                hp = power(u) * remaining(u)
                if old := recent.get(u.tag):
                    loss = old[2] - hp
                    if loss > 0 and own == old[1]:
                        self.trades.append((now, own, loss))
                recent[u.tag] = (now, own, hp)
        self.previous = recent
        while self.trades and now - self.trades[0][0] > 4 * FPS:
            self.trades.popleft()
        lost = sum(loss for _, own, loss in self.trades if own)
        dealt = sum(loss for _, own, loss in self.trades if not own)
        return lost, dealt

    def reinforcements(self, now, point, others, inbound):
        home = transit = arriving = 0
        positions = {}
        for u in others:
            if dist(u.position, self.ai.start_location) <= 25:
                home += power(u)
                continue
            transit += power(u)
            if u.tag not in inbound:
                continue
            gap = dist(u.position, point)
            positions[u.tag] = (now, u.position)
            if previous := self.distances.get(u.tag):
                last, position = previous
                elapsed = (now - last) / FPS
                # Estimate closing speed against the same point. An advancing
                # front or a stationary reserve must not create an arrival.
                if 0 < elapsed <= 2 and gap * elapsed <= 6 * (dist(position, point) - gap):
                    arriving += power(u)
        self.distances = positions
        return home, transit, arriving

    def predict(self, now, local, threats, front, enemy):
        # The installed simulator cannot reliably model spells, bunker cargo,
        # or asymmetric air/ground targeting. Do not invent favorable odds.
        if (
            not threats
            or not local
            or any(u.is_flying or u.type_id.name in CASTERS | {"BUNKER"} for u in threats)
            or any(u.type_id.name in CASTERS for u in local)
        ):
            self.prediction = self.predicted_power = None
            return None
        # A sudden reinforcement or collapse invalidates the previous odds.
        current = (front, enemy)
        changed = not self.predicted_power or any(
            2 * min(old, new) <= max(old, new)
            for old, new in zip(self.predicted_power, current, strict=True)
        )
        if changed or now >= self.next_prediction:
            self.predicted_power = current
            self.next_prediction = now + round(FPS)
            try:
                self.prediction = simulate(self.ai, local, threats)
            except (TypeError, ValueError, KeyError, RuntimeError, OverflowError):
                self.prediction = None
        return self.prediction

    def redirect(self, now, point, objective):
        """Measure the new leg without forgetting damage, danger or recent contact."""
        self.objective = objective
        self.closest = dist(point, objective)
        self.last_progress = now

    def active_contact(self, now, point, advancing, fighting):
        gap = dist(point, self.objective or self.ai.enemy_start_locations[0])
        if self.closest is None:
            self.closest = gap
        if advancing and gap <= self.closest - 3:
            self.last_progress = now
            self.closest = gap
        if fighting:
            self.last_contact = self.last_progress = now
        return self.last_contact is not None and now - self.last_contact <= 2 * FPS

    def decide(self, now, severe, narrow, incoming, trading_up, recent):
        if not (severe or narrow):
            self.losing_since = self.regroup_since = None
        elif self.losing_since is None:
            self.losing_since = now
        if severe and now - self.losing_since >= 1.5 * FPS:
            return "withdraw"
        if now - self.last_progress >= 20 * FPS:
            return "stalled"
        if narrow and not severe:
            if incoming and self.regroup_since is None:
                self.regroup_since = now
            if self.regroup_since is not None and now - self.regroup_since < 6 * FPS:
                return "regroup"
            if now - self.losing_since >= 6 * FPS and not trading_up:
                return "withdraw"
        if recent and not severe and (not narrow or trading_up):
            return "press"
        return "advance"

    def assess(self, now, point, active, army, visible, inbound):
        local = [u for u in active if fighter(u) and dist(point, u.position) <= 14]
        tags = {u.tag for u in local}
        others = [u for u in army if u.tag not in tags and fighter(u)]
        home, transit, arriving = self.reinforcements(now, point, others, inbound)
        targets = [
            u
            for u in visible
            if targetable(u)
            and not u.is_hallucination
            and dist(u.position, point) <= 17
            and u.type_id.name not in SUPPORT
        ]
        threats = [
            u
            for u in targets
            if u.type_id.name not in WORKERS
            and (u.can_attack_ground or u.type_id.name in CASTERS or u.type_id.name == "BUNKER")
        ]
        front = sum(map(power, local))
        enemy = sum(map(power, threats))
        strength = sum(power(u) * remaining(u) for u in local)
        lost, dealt = self.exchange(now, local, targets)
        result = self.predict(now, local, threats, front, enemy)
        shots = sum(now - self.shots.get(tag, -1000) <= 3 * FPS for tag in tags)
        # A larger reserve can make the main force less representative. It
        # cannot turn a firing squad into a stalled one. Confirmed local
        # damage also counts when the final visible target has just died.
        fighting = dealt >= 1 or (targets and shots >= min(6, max(2, len(tags) // 6)))
        substantial = front >= 4
        advancing = substantial and front * 3 >= front + home + transit
        recent = (
            self.active_contact(now, point, advancing, substantial and fighting) and substantial
        )
        collapse = lost >= max(3, 0.3 * (front + lost)) and lost > 2 * dealt
        exposed = any(u.is_flying for u in threats) and not any(
            getattr(u, "can_attack_air", False) for u in local
        )
        severe = result in SEVERE or exposed or (enemy > 2 * strength and lost > dealt)
        narrow = result in {"LOSS_CLOSE", "LOSS_MARGINAL"} or (
            lost >= 3 and lost > 1.3 * dealt and enemy >= strength
        )
        if collapse or (front and strength < 0.4 * front):
            action = "withdraw"
        else:
            incoming = arriving >= max(3, front / 5)
            action = self.decide(now, severe, narrow, incoming, dealt > lost, recent)
        if action != self.last_action or now >= self.next_report:
            self.emit(
                "engagement",
                action=action,
                forecast=result,
                front=front,
                home=home,
                transit=transit,
                arriving=arriving,
                enemy=enemy,
                shots=shots,
                lost=round(lost, 2),
                dealt=round(dealt, 2),
            )
            self.last_action = action
            self.next_report = now + round(4 * FPS)
        return Assessment(action, result, front, home, transit, arriving, severe or collapse)
