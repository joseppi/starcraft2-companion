"""Move one completed inland hall in an explicitly selected private Terran trial."""

from math import ceil, dist

from companion.opponents.tracker import FPS
from tools.replay_bots.field_economy import mineral_bases

GROUND = {"COMMANDCENTER", "ORBITALCOMMAND"}


# Start outside the original footprint, then cover both parities on each axis.
RECOVERY_OFFSETS = tuple(
    sorted(
        ((x, y) for x in range(-8, 9) for y in range(-8, 9) if x or y),
        key=lambda offset: ((offset[0] - 6) ** 2 + offset[1] ** 2, -offset[0]),
    )
)


def ability(name):
    from sc2.ids.ability_id import AbilityId

    return AbilityId[name]


class ExpansionTransfer:
    """Call after Production.run. Own one hall, never a worker or scripted lift."""

    def __init__(self, ai, emit):
        self.ai = ai
        self.macro = getattr(ai.motion.groups, "strategy", None) == "Macro"
        self.recovery_site = None
        self.holding = False
        self.emit = emit
        self.tag = None
        self.phase = "waiting"
        self.next_check = 0
        self.attempts = 0
        self.moves = 0
        self.returning = False
        self.sent_move = None
        self.reported = set()
        self.gatherers = set()
        self.returns = set()
        # SCV tag -> (patch, first nearby gather loop, last continuous observation).
        self.trips_by_worker = {}
        self.scout = None
        self.trips = 0
        self.next_watch = 0
        self.next_query = 0
        self.next_move = 0
        self.sight = self.idle = None
        self.reserve_until = None
        self.site_index = 0
        self.visits = {}
        self.scout_site = None
        self.lift_attempts = 0
        self.pad_index = 0
        self.scout_goal = None
        self.pad_retry = {}
        self.progress_at = 0
        self.remaining = 0
        self.sent_land = None

    def transition(self, phase, **details):
        self.phase = phase
        self.emit("expansion_transfer", phase=phase, tag=self.tag, **details)

    def defer(self, hall, reason):
        if reason not in self.reported:
            self.reported.add(reason)
            self.emit("expansion_transfer", phase="deferred", tag=hall.tag, reason=reason)

    @property
    def pending(self):
        """Reserve the next expansion while an inland Macro hall can supply it."""
        if not self.macro or self.ai.opening.end_reason != "complete":
            return False
        # Production runs before update, including on the first delayed flight tick.
        if self.phase not in {
            "waiting",
            "rejected",
            "lift_timeout",
            "lifting",
            "flying",
            "landing",
        }:
            return False
        if self.tag is not None:
            return self.tag in self.ai.unit_tag_dict
        return self.candidate() is not None

    def inland_build(self, builds):
        jobs = self.ai.opening.jobs
        for job in sorted(builds, key=lambda j: j.start)[1:]:
            if job.done is None or any(
                j.op in {"land", "lift"} and job.tag in (j.tag, j.producer) for j in jobs
            ):
                continue
            hall = self.ai.unit_tag_dict.get(job.actual)
            if (
                hall
                and hall.type_id.name in GROUND
                and not hall.is_flying
                and all(dist(hall.position, p) >= 6 for p in self.ai.expansion_locations_list)
            ):
                return job
        return None

    def candidate(self):
        opening = self.ai.opening
        builds = [j for j in opening.jobs if j.op == "build" and j.kind == "COMMANDCENTER"]
        if self.macro:
            if opening.relocations or any(j.done is None for j in opening.jobs):
                return None
            build = self.inland_build(builds)
            if not build:
                return None
        else:
            if len(builds) != 2:
                return None
            build = max(builds, key=lambda j: j.start)
            if build.done is None or any(
                j.op == "land" and build.tag in (j.tag, j.producer) for j in opening.jobs
            ):
                return None
        hall = self.ai.unit_tag_dict.get(build.actual)
        if not hall or hall.type_id.name not in GROUND or hall.is_flying:
            return None
        sites = self.ai.expansion_locations_list
        if not sites or any(dist(hall.position, p) < 6 for p in sites):
            return None
        # Never strand the economy after the loss of the main or natural.
        established = {
            p
            for h in self.ai.townhalls
            if h.is_ready and not h.is_flying and h.tag != hall.tag
            for p in sites
            if dist(h.position, p) < 6
        }
        if self.macro:
            # Demand only the workforce that the remaining patches can support.
            productive = len(mineral_bases(self.ai))
            self.worker_floor = min(66, 22 * max(1, productive))
        return hall if len(established) >= 2 else None

    def minerals(self, site):
        return {
            m.tag
            for m in self.ai.mineral_field
            if m.is_visible
            and m.mineral_contents
            and dist(site, m.position) < 10
            and (not self.macro or not getattr(m, "is_snapshot", False))
        }

    def pending_build(self):
        from sc2.ids.unit_typeid import UnitTypeId

        return self.ai.structure_pending(UnitTypeId.COMMANDCENTER)

    def expanding(self):
        return self.pending_build() or any(
            not h.is_ready and h.type_id.name == "COMMANDCENTER" for h in self.ai.townhalls
        )

    def exposed(self, site):
        return any(
            e.is_visible and dist(e.position, site) < 16
            for pool in (self.ai.enemy_units, self.ai.enemy_structures)
            for e in pool
        )

    def safe_route(self, start, end):
        mediator = self.ai.mediator
        length = dist(start, end)
        steps = ceil(length / 2)
        grid = mediator.get_air_grid
        return mediator.is_position_safe(grid=grid, position=end) and all(
            mediator.is_position_safe(grid=grid, position=start.towards(end, i * length / steps))
            for i in range(steps)
        )

    def clear(self, site):
        ai = self.ai
        mediator = ai.mediator
        return (
            ai.is_visible(site)
            and not ai.location_is_blocked(mediator, site)
            and mediator.is_position_safe(grid=mediator.get_ground_grid, position=site)
            and all(h.tag == self.tag or dist(h.position, site) >= 6 for h in ai.townhalls)
            and not any(
                not u.is_flying
                and max(abs(u.position[i] - site[i]) for i in (0, 1)) < 2.5 + u.radius
                for u in ai.units
            )
        )

    def own_side(self, point):
        return all(
            dist(point, self.ai.start_location) < dist(point, enemy)
            for enemy in self.ai.enemy_start_locations
        )

    def sites(self):
        sites = [p for p, _ in self.ai.mediator.get_own_expansions]
        if not self.macro or not sites:
            return sites
        start = self.site_index % len(sites)
        return sites[start:] + sites[:start]

    def watch(self, loop, hall):
        """One short, home-side trip at a time. Never redirect a busy fighter."""
        ai = self.ai
        motion = ai.motion
        busy = motion.picked | ai.unit_tags_received_action
        if motion.groups:
            busy |= motion.groups.active
            if self.macro:
                busy |= motion.groups.recalling
        if motion.pressure:
            busy |= motion.pressure.held | motion.pressure.committed
        if self.scout is not None and (
            self.scout in busy or loop >= self.until or self.scout not in ai.unit_tag_dict
        ):
            self.scout = None
            return
        sites = [
            p
            for p in self.sites()
            if self.own_side(p) and all(dist(h.position, p) >= 6 for h in ai.townhalls)
        ]
        if self.macro:
            if loop < self.next_watch:
                return
            self.next_watch = loop + round(FPS)
            # Known sites are handled by destination(), even if placement fails.
            # Visit unseen sites once each before trying another viewing angle.
            sites = [
                p
                for p in sites
                if p in ai.expansion_locations_list
                and (not ai.is_visible(p) or len(self.minerals(p)) < 3)
                and not self.exposed(p)
                and not ai.location_is_blocked(ai.mediator, p)
                and ai.mediator.is_position_safe(grid=ai.mediator.get_ground_grid, position=p)
                and self.safe_route(hall.position, p)
            ]
            sites.sort(key=lambda p: self.visits.get(p, 0))
            if self.scout is not None:
                if self.scout_site in sites:
                    sites.insert(0, self.scout_site)
                elif (
                    self.scout_site
                    and ai.is_visible(self.scout_site)
                    and len(self.minerals(self.scout_site)) >= 3
                ):
                    return
                else:
                    self.scout = None
        site = next(iter(sites), None)
        if site is None:
            self.scout = None
            return
        visible = ai.is_visible(site)
        patches = len(self.minerals(site)) >= (3 if self.macro else 1)
        status = (site, visible, patches)
        if status != self.sight:
            self.sight = status
            self.emit("expansion_sight", site=tuple(site), visible=visible, minerals=patches)
        if not self.macro and loop < self.next_watch:
            return
        self.next_watch = loop + round(FPS)
        grid = ai.mediator.get_ground_grid
        goal = site.towards(ai.start_location, 5)
        if self.macro and self.scout is not None and not (visible and patches):
            scout = ai.unit_tag_dict[self.scout]
            if scout.is_idle and dist(scout.position, self.scout_goal) < 1:
                self.scout = None
                return
        if self.macro and self.scout is None:
            # Cycle through safe viewpoints outside the landing footprint.
            dx, dy = goal[0] - site[0], goal[1] - site[1]
            offsets = [(dx, dy), (-dy, dx), (dy, -dx)]
            view = self.visits.get(site, 0)
            if view >= len(offsets):
                return
            x, y = offsets[view]
            goal = type(site)((site[0] + x, site[1] + y))
            self.visits[site] = view + 1
            if not ai.in_map_bounds(goal):
                return
        if self.scout is None and ((visible and patches) or (not self.macro and self.trips >= 3)):
            return
        if (
            ai.location_is_blocked(ai.mediator, site)
            or not self.safe_route(hall.position, site)
            or not ai.mediator.is_position_safe(grid=grid, position=site)
        ):
            self.scout = None
            return
        if self.scout is not None:
            unit = ai.unit_tag_dict.get(self.scout)
            if not unit or not ai.mediator.is_position_safe(grid=grid, position=unit.position):
                self.scout = None
            return
        reserves = [
            u
            for u in ai.units
            if u.type_id.name in {"REAPER", "MARINE"}
            and u.is_idle
            and u.is_ready
            and u.tag not in busy
            and self.own_side(u.position)
        ]
        unit = min(reserves, key=lambda u: dist(u.position, goal), default=None)
        if not unit:
            if self.macro:
                self.visits[site] -= 1
            return
        if dist(unit.position, goal) < 1:
            return
        route = ai.mediator.find_raw_path(
            start=unit.position, target=goal, grid=grid, sensitivity=1
        )
        if (
            not route
            or dist(route[-1], goal) > 1
            or not all(
                self.own_side(p) and ai.mediator.is_position_safe(grid=grid, position=p)
                for p in (unit.position, *route, goal)
            )
        ):
            return
        # Limit unsuccessful order attempts too.
        self.trips += 1
        if unit.move(goal):
            self.scout = unit.tag
            self.scout_goal = goal
            self.scout_site = site
            self.until = loop + round((15 if self.macro else 55) * FPS)
            self.emit("expansion_scout", scout=unit.tag, site=tuple(site))

    async def destination(self, hall):
        ai = self.ai
        for site in self.sites():
            if self.macro and (site not in ai.expansion_locations_list or self.exposed(site)):
                continue
            if not self.own_side(site):
                continue
            if (
                self.clear(site)
                and len(self.minerals(site)) >= (3 if self.macro else 1)
                and self.safe_route(hall.position, site)
                and await ai.can_place_single(ability("LAND_" + hall.type_id.name), site)
            ):
                return site
        return None

    async def lift(self, loop, opening):
        hall = self.candidate()
        ai = self.ai
        if (
            not hall
            or not hall.is_ready
            or any(
                e.is_visible and any(dist(e.position, h.position) < 18 for h in ai.townhalls)
                for e in ai.enemy_units
            )
        ):
            self.scout = None
            return
        if self.macro and (self.expanding() or ai.supply_workers < self.worker_floor):
            self.scout = None
            return
        idle = hall.is_idle and not hall.orders
        if idle != self.idle:
            self.idle = idle
            self.emit("expansion_idle", tag=hall.tag, idle=idle)
        self.watch(loop, hall)
        if (
            not idle
            or hall.tag in self.ai.unit_tags_received_action
            or hall.tag in opening.relocations
        ):
            self.defer(hall, "busy")
            return
        # BuildWorkers and UpgradeCCs execute later in the same frame.
        if opening.next_macro == loop + 8:
            self.defer(hall, "production_frame")
            return
        if loop < self.next_query:
            return
        target = await self.destination(hall)
        if target is None:
            self.next_query = loop + round(FPS)
            self.defer(hall, "no_safe_site")
            return
        if not self.macro:
            self.scout = None
        self.tag = hall.tag
        self.origin = hall.position
        self.target = target
        self.kind = hall.type_id.name
        self.deadline = loop + round(6 * FPS)
        accepted = hall(ability("LIFT_" + self.kind))
        self.transition("lifting" if accepted else "rejected", target=tuple(target))
        if self.macro:
            self.lift_attempts += 1
            self.site_index = 1 + [p for p, _ in ai.mediator.get_own_expansions].index(target)
        if self.macro and not accepted:
            self.next_check = loop + round(10 * FPS)

    def owns_orders(self, hall):
        """A command from another controller must not be cancelled by our watchdog."""
        for order in hall.orders:
            kind = getattr(getattr(getattr(order, "ability", None), "id", None), "name", "")
            goal = getattr(order, "target", None)
            if kind in {"MOVE", "MOVE_MOVE"}:
                expected = self.sent_move
            elif kind in {"LAND", "LAND_" + self.kind}:
                expected = self.sent_land
            else:
                return False
            if expected is None or not isinstance(goal, tuple) or dist(goal, expected) > 1:
                return False
        return True

    def safe_pad(self, hall, site, loop):
        return (
            loop >= self.pad_retry.get(site, 0)
            and self.ai.in_map_bounds(site)
            and self.own_side(site)
            and self.clear(site)
            and not self.exposed(site)
            and self.safe_route(hall.position, site)
        )

    async def recovery_pad(self, hall, loop, land):
        ai = self.ai
        origin = self.origin
        preferred = dict.fromkeys((self.recovery_site, origin))
        for site in preferred:
            if (
                site is not None
                and self.safe_pad(hall, site, loop)
                and await ai.can_place_single(land, site)
            ):
                return site
        # Advance even on policy vetoes. A nearest-placement search can repeatedly
        # return an unsafe pad and hide an adjacent legal one.
        for _ in range(2):
            dx, dy = RECOVERY_OFFSETS[self.pad_index]
            self.pad_index = (self.pad_index + 1) % len(RECOVERY_OFFSETS)
            site = type(origin)((origin[0] + dx, origin[1] + dy))
            if site in preferred or not self.safe_pad(hall, site, loop):
                continue
            pad = await ai.find_placement(land, near=site, max_distance=0, random_alternative=False)
            if pad == site or (
                pad is not None and pad not in preferred and self.safe_pad(hall, pad, loop)
            ):
                return pad
        return None

    async def recover(self, hall, loop):
        """Hold responsibility in flight, rotate pads on rejection or lost progress."""
        land = ability("LAND_" + self.kind)
        self.next_check = loop + round(5 * FPS)
        if self.recovery_site is not None:
            distance = dist(hall.position, self.recovery_site)
            if distance < self.remaining - 1:
                self.remaining = distance
                self.progress_at = loop
            elif loop - self.progress_at >= 12 * FPS:
                self.pad_retry[self.recovery_site] = loop + round(30 * FPS)
                self.recovery_site = None
        site = await self.recovery_pad(hall, loop, land)
        if site is None:
            self.next_check = loop + round(FPS)
            if not self.holding and not hall.is_idle:
                self.holding = bool(hall.stop())
            self.recovery_site = None
            return
        self.holding = False
        distance = dist(hall.position, site)
        if site != self.recovery_site:
            self.remaining = distance
            self.progress_at = loop
            self.recovery_site = site
        if distance > 1:
            stalled = loop - self.progress_at >= 8 * FPS
            if (self.sent_move != site or hall.is_idle or stalled) and hall.move(site):
                self.sent_move = site
            return
        if hall(land, site):
            self.sent_land = site
            self.deadline = loop + round(8 * FPS)
            self.transition("landing", site=tuple(site), recovery=True)
        else:
            self.pad_retry[site] = loop + round(30 * FPS)
            self.recovery_site = None

    def observe_mining(self, hall, loop):
        if hall.is_flying or loop >= self.deadline:
            self.transition("done", gathered=len(self.gatherers), returning=len(self.returns))
            return
        patches = {
            m.tag: m.position
            for m in self.ai.mineral_field
            if m.is_visible and m.mineral_contents and dist(self.target, m.position) < 10
        }
        current = {}
        for worker in self.ai.workers:
            tag = worker.tag
            if worker.type_id.name != "SCV" or tag in self.returns:
                continue
            patch = worker.order_target
            previous = self.trips_by_worker.get(tag)
            if previous and loop - previous[2] > 4:
                previous = None
            if (
                worker.is_gathering
                and patch in patches
                and not worker.is_carrying_minerals
                and dist(worker.position, patches[patch]) <= 2
            ):
                start = previous[1] if previous and previous[0] == patch else loop
                current[tag] = (patch, start, loop)
                if loop - start >= round(FPS / 2) and tag not in self.gatherers:
                    self.gatherers.add(tag)
                    self.emit("expansion_gather", tag=self.tag, worker=tag, patch=patch)
            elif (
                previous
                and previous[2] - previous[1] >= round(FPS / 2)
                and worker.is_returning
                and worker.is_carrying_minerals
                and patch == hall.tag
            ):
                # Only a loaded approach. No evidence of a completed deposit.
                current[tag] = (previous[0], previous[1], loop)
                if dist(worker.position, hall.position) < 6:
                    self.returns.add(tag)
                    self.emit("expansion_return", tag=self.tag, worker=tag, patch=previous[0])
        self.trips_by_worker = current

    async def update(self, loop):
        ai = self.ai
        opening = ai.opening
        if opening.end_reason != "complete":
            self.scout = None
            return
        if (
            self.macro
            and self.scout is not None
            and (
                self.phase not in {"waiting", "lifting", "flying", "landing"}
                or loop >= self.until
                or self.returning
                or self.scout not in ai.unit_tag_dict
                or self.scout in ai.motion.groups.active
            )
        ):
            self.scout = None
        if self.macro and self.phase in {"waiting", "rejected", "lift_timeout"}:
            if self.reserve_until is None:
                self.reserve_until = loop + round(90 * FPS)
            if self.tag is not None:
                hall = ai.unit_tag_dict.get(self.tag)
                if hall is None:
                    self.scout = None
                    self.transition("lost")
                    return
                if self.tag in opening.relocations:
                    return
                if hall.is_flying and hall.type_id.name == self.kind + "FLYING":
                    self.transition("lifting")
                    self.next_check = loop
                elif hall.is_flying or hall.type_id.name not in GROUND or not hall.is_ready:
                    return
            if self.phase != "lifting" and (loop >= self.reserve_until or self.lift_attempts >= 3):
                self.scout = None
                self.transition("released")
                return
        if loop < self.next_check:
            return
        if self.macro and self.phase in {"lift_timeout", "rejected"}:
            self.phase = "waiting"
        if self.phase == "waiting":
            await self.lift(loop, opening)
            return
        if self.phase not in {"lifting", "flying", "landing", "landed"}:
            return
        hall = ai.unit_tag_dict.get(self.tag)
        if self.macro and hall and self.tag in opening.relocations:
            return
        if not hall or self.tag in opening.relocations:
            self.transition("lost")
            return
        if self.phase == "landed":
            self.observe_mining(hall, loop)
            return
        if self.phase == "lifting":
            if not hall.is_flying or hall.type_id.name != self.kind + "FLYING":
                if loop >= self.deadline:
                    self.transition("lift_timeout")
                    if self.macro:
                        self.next_check = loop + round(10 * FPS)
                return
            self.transition("flying")
            self.deadline = loop + round(55 * FPS)
        # is_flying clears during the animation, before the grounded type returns.
        if not hall.is_flying and hall.type_id.name in GROUND and hall.is_ready:
            if dist(hall.position, self.target) < 1:
                self.deadline = loop + round(60 * FPS)
                self.transition("landed", site=tuple(hall.position))
            else:
                self.transition("recovered" if dist(hall.position, self.origin) < 1 else "diverted")
            return
        if not self.macro and loop >= self.deadline and (self.returning or not hall.is_flying):
            self.transition("recovery_timeout")
            return
        if not hall.is_flying or self.tag in ai.unit_tags_received_action:
            return
        if self.macro and not self.owns_orders(hall):
            return
        self.next_check = loop + round(FPS / 2)
        if self.macro and self.returning:
            if self.phase != "landing" or hall.is_idle or loop >= self.deadline:
                await self.recover(hall, loop)
            return
        if self.macro and (
            not ai.is_visible(self.target)
            or self.exposed(self.target)
            or self.expanding()
            or any(h.tag != hall.tag and dist(h.position, self.target) < 6 for h in ai.townhalls)
        ):
            self.deadline = loop
        if self.phase == "landing" and not hall.is_idle and loop < self.deadline:
            return
        if not self.returning and (
            loop >= self.deadline
            or self.attempts >= 3
            or (self.moves >= 3 and hall.is_idle and dist(hall.position, self.target) > 1)
            or not self.safe_route(hall.position, self.target)
            or (
                ai.is_visible(self.target)
                and (
                    len(self.minerals(self.target)) < (3 if self.macro else 1)
                    or ai.location_is_blocked(ai.mediator, self.target)
                    or not ai.mediator.is_position_safe(
                        grid=ai.mediator.get_ground_grid, position=self.target
                    )
                )
            )
        ):
            self.returning = True
            self.attempts = 0
            self.moves = 0
            self.deadline = loop + round(55 * FPS)
            self.transition("flying", recovery=True)
        if self.macro and self.returning:
            await self.recover(hall, loop)
            return
        site = self.origin if self.returning else self.target
        if not self.safe_route(hall.position, site):
            return
        if dist(hall.position, site) > 1:
            if (
                loop >= self.next_move
                and self.moves < 3
                and (self.sent_move != site or hall.is_idle)
            ):
                self.moves += 1
                accepted = hall.move(site)
                if accepted or not self.macro:
                    self.sent_move = site
                self.transition("flying", site=tuple(site), accepted=bool(accepted))
                if self.macro:
                    self.next_move = loop + round(3 * FPS)
                else:
                    self.next_check = loop + round(3 * FPS)
            return
        land = ability("LAND_" + self.kind)
        if self.attempts >= 3:
            return
        self.attempts += 1
        self.next_check = loop + round(4 * FPS)
        if self.clear(site) and await ai.can_place_single(land, site):
            accepted = hall(land, site)
            if accepted:
                self.sent_land = site
            self.transition("landing", site=tuple(site), accepted=bool(accepted))
