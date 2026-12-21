"""Own-side observations for a reviewed ground attack in a stepped trial."""

from math import dist

from companion.opponents.continuation import SUPPORT
from companion.opponents.tracker import FPS
from tools.replay_bots.engagement import Engagement
from tools.replay_bots.pressure import targetable

# A single local fight. Separate fronts and later pushes get no credit here.
CONTACT_RADIUS = 12


class FieldWave:
    """Keep the original denominator even when more troops join a fight."""

    def __init__(self, ai, emit):
        self.ai = ai
        self.emit = emit
        self.failures = 0
        self.engagement = None
        self.started = self.contact = None
        self.productive = False

    @property
    def active(self):
        return self.started is not None

    def launch(self, now, group):
        fighters = [u for u in group if u.type_id.name not in SUPPORT]
        if not fighters:
            return
        if not self.active:
            self.started = now
            self.engagement = Engagement(self.ai, self.emit, now)
            self.contact = None
            self.productive = False
            self.original = {u.tag for u in fighters}
            self.cooldowns = {}
            self.crossed = set()
            self.arrivals = {}
            self.shots = {}
            self.first_fire = {}
            self.fired_home = set()
            self.fired_away = set()
            self.lost = set()
            self.pre_contact = 0
            self.at_contact = 0
            self.front = None
            self.seen = {}
            self.kills = {}
        for u in fighters:
            self.cooldowns.setdefault(u.tag, u.weapon_cooldown)

    def observe(self):
        if not self.active:
            return
        ai = self.ai
        now = ai.state.game_loop
        dead = ai.state.dead_units
        self.lost.update(dead.intersection(self.cooldowns))
        self.engagement.deaths(now, dead)
        enemies = [
            u
            for pool in (ai.enemy_units, ai.enemy_structures)
            for u in pool
            if targetable(u) and not u.is_hallucination
        ]
        for tag, cooldown in self.cooldowns.items():
            fighter = ai.unit_tag_dict.get(tag)
            if fighter is None or tag in self.lost:
                # Cargo and transformations can disappear from the unit list.
                continue
            point = fighter.position
            self.cooldowns[tag] = fighter.weapon_cooldown
            home = dist(point, ai.start_location) <= dist(point, ai.enemy_start_locations[0])
            if fighter.weapon_cooldown > cooldown:
                self.engagement.shots[tag] = now
                # A moving fight can start before crossing or leave the contact
                # radius entirely. Firing does not prove a hit or a kill.
                if tag in self.original:
                    self.first_fire.setdefault(tag, now)
                    if home:
                        self.fired_home.add(tag)
                    else:
                        self.fired_away.add(tag)
            if home:
                continue
            self.crossed.add(tag)
            if self.front is None and tag not in self.original:
                continue
            if self.front is not None and dist(point, self.front) > CONTACT_RADIUS:
                continue
            reach = max(8, fighter.ground_range + 2)
            front = self.front if self.front is not None else point
            nearby = [
                u
                for u in enemies
                if dist(u.position, point) <= reach and dist(u.position, front) <= CONTACT_RADIUS
            ]
            if not nearby:
                continue
            if self.contact is None:
                self.contact = now
                self.front = tuple(point)
                self.at_contact = len(self.original & self.lost) - self.pre_contact
                self.emit("field_contact", started=self.started, tag=tag, point=tuple(point))
            if tag in self.original:
                self.arrivals.setdefault(tag, now)
                if fighter.weapon_cooldown > cooldown:
                    self.shots.setdefault(tag, now)
            for enemy in nearby:
                self.seen[enemy.tag] = now, enemy.type_id.name, enemy.is_structure
        if self.contact is None:
            self.pre_contact = len(self.original & self.lost)
        # A vanished target is not a kill. Credit only confirmed deaths close
        # to a recent sighting. These are local outcomes, not individual kills.
        for tag in dead.intersection(self.seen):
            last, kind, structure = self.seen[tag]
            if now - last <= FPS:
                self.kills[tag] = kind
                if structure:
                    self.productive = True
        self.productive |= len(self.kills) >= 3
        if self.lost.issuperset(self.cooldowns):
            self.finish(now, "destroyed")

    def finish(self, now, reason):
        if not self.active:
            return
        if self.productive:
            self.failures = 0
        elif reason in {"destroyed", "timeout", "withdraw"}:
            self.failures += 1
        shots = self.shots.values()
        arrivals = self.arrivals.values()
        self.emit(
            "field_result",
            started=self.started,
            end=now,
            reason=reason,
            intended=len(self.original),
            reinforcements=len(self.cooldowns) - len(self.original),
            crossed=len(self.original & self.crossed),
            contact=self.contact,
            arrived=sum(frame - self.contact <= 4 * FPS for frame in arrivals),
            arrival_spread=max(arrivals) - min(arrivals) if arrivals else None,
            lost_before_contact=self.pre_contact,
            lost_at_contact=self.at_contact,
            first_fire=min(self.first_fire.values(), default=None),
            fired=len(self.first_fire),
            fired_home=len(self.fired_home),
            fired_away=len(self.fired_away),
            fire_spread=max(self.first_fire.values()) - min(self.first_fire.values())
            if self.first_fire
            else None,
            engaged=len(shots),
            spread=max(shots) - min(shots) if shots else None,
            kills=sorted(self.kills.values()),
            productive=self.productive,
            failures=self.failures,
        )
        self.started = None
        self.engagement = None
