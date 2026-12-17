"""Offline observations and assignments at a real opening-to-continuation boundary."""

from asyncio import run
from collections import Counter
from types import SimpleNamespace as Record
from unittest.mock import patch

from companion.opponents.continuation import Goal
from tools.replay_bots import replay_production as production
from tools.replay_bots.replay_production import Recipe, ReplayProduction, requirements


class Name(str):
    name = value = property(str)


class Ids:
    __getitem__ = __getattr__ = staticmethod(Name)


def sample_catalogue(terran):
    """A small slice of the worker's SC2 metadata. Desktop tests need no game runtime."""
    worker = "SCV" if terran else "PROBE"
    recipes = {
        "COMMANDCENTER": Recipe("build", worker),
        "REFINERY": Recipe("build", worker),
        "SUPPLYDEPOT": Recipe("build", worker),
        "BARRACKS": Recipe("build", worker, "SUPPLYDEPOT"),
        "FACTORY": Recipe("build", worker, "BARRACKS"),
        "ARMORY": Recipe("build", worker, "FACTORY"),
        "ENGINEERINGBAY": Recipe("build", worker, "COMMANDCENTER"),
        "FACTORYREACTOR": Recipe("addon", "FACTORY", ability="REACTOR"),
        "BARRACKSREACTOR": Recipe("addon", "BARRACKS", ability="REACTOR"),
        "FACTORYTECHLAB": Recipe("addon", "FACTORY", ability="LAB"),
        "ORBITALCOMMAND": Recipe("morph", "COMMANDCENTER", "BARRACKS", ability="ORBITAL"),
        "SCV": Recipe("train", "COMMANDCENTER"),
        "MARINE": Recipe("train", "BARRACKS"),
        "HELLION": Recipe("train", "FACTORY"),
        "HELLIONTANK": Recipe("train", "FACTORY", "ARMORY", ability="TRAIN_HELLBAT"),
        "THOR": Recipe("train", "FACTORY", "ARMORY", lab=True),
        "SIEGETANK": Recipe("train", "FACTORY", lab=True),
        "TERRANINFANTRYWEAPONSLEVEL1": Recipe("research", "ENGINEERINGBAY", ability="LEVEL1"),
        "TERRANINFANTRYWEAPONSLEVEL2": Recipe(
            "research", "ENGINEERINGBAY", "ARMORY", "TERRANINFANTRYWEAPONSLEVEL1", ability="LEVEL2"
        ),
        "PROBE": Recipe("train", "NEXUS"),
        "NEXUS": Recipe("build", worker),
        "PYLON": Recipe("build", worker),
        "ASSIMILATOR": Recipe("build", worker),
        "GATEWAY": Recipe("build", worker, "PYLON"),
        "CYBERNETICSCORE": Recipe("build", worker, "GATEWAY"),
        "STARGATE": Recipe("build", worker, "CYBERNETICSCORE"),
        "FLEETBEACON": Recipe("build", worker, "STARGATE"),
        "STALKER": Recipe("train", "GATEWAY", "CYBERNETICSCORE", warp="WARP_STALKER"),
        "CARRIER": Recipe("train", "STARGATE", "FLEETBEACON"),
        "DARKTEMPLAR": Recipe("train", "GATEWAY", "DARKSHRINE", warp="WARP_DT"),
        "HIGHTEMPLAR": Recipe("train", "GATEWAY", "TEMPLARARCHIVE", warp="WARP_HT"),
        "TEMPLARARCHIVE": Recipe("build", worker, "TWILIGHTCOUNCIL"),
        "PSISTORMTECH": Recipe("research", "TEMPLARARCHIVE", ability="STORM"),
        "DARKSHRINE": Recipe("build", worker, "TWILIGHTCOUNCIL"),
        "TWILIGHTCOUNCIL": Recipe("build", worker, "CYBERNETICSCORE"),
    }
    return Ids(), Ids(), Ids(), recipes


class Point(tuple):
    position = property(lambda self: self)

    def offset(self, delta):
        return Point((self[0] + delta[0], self[1] + delta[1]))


class Unit(Record):
    def __call__(self, ability, *args, **kwargs):
        self.command = ability, args, kwargs
        return self.accept

    def train(self, kind, queue=False):
        return self(kind, queue=queue)

    def research(self, upgrade):
        return self(upgrade)

    def warp_in(self, kind, point):
        return self(kind, point)


class Match:
    def __init__(self, terran=True):
        self.race = Record(name="Terran" if terran else "Protoss")
        self.start_location = Point((20.5, 20.5))
        self.state = Record(
            game_loop=8000,
            upgrades=set(),
            psionic_matrix=Record(sources=[], covers=lambda p: True),
        )
        self.minerals = self.vespene = 500
        self.supply_cap, self.supply_left = 100, 50
        self.events, self.structures, self.units = [], [], []
        self.pending = Counter()
        self.researching = set()
        self.unit_tags_received_action = set()
        self.unit_tag_dict = {}
        self.motion = Record(picked=set(), pressure=None)
        self.townhalls, self.vespene_geyser, self.all_gas_buildings = [], [], []
        self.depleted = set()
        self.opening = Record(
            terran=terran,
            relocations={},
            supply="SUPPLYDEPOT" if terran else "PYLON",
            placement=Record(pad_available=self.pad_available),
        )
        self.mediator = Record(
            get_building_tracker_dict={},
            get_own_expansions=[],
            get_ground_grid=None,
            select_worker=lambda **kwargs: self.builder,
            request_building_placement=lambda **kwargs: None,
            can_place_structure=self.placeable,
            build_with_specific_worker=self.build,
            is_position_safe=lambda **kwargs: True,
        )
        self.client = Record(query_pathings=self.paths)
        self.rejected = Record(blocked=lambda *a: False)
        self.rejected_sites = set()
        self.allow_build = self.free_pad = self.legal = True
        with patch.object(production, "catalogue", sample_catalogue):
            self.production = ReplayProduction(self, self.opening)
        self.U, self.R = self.production.units, self.production.upgrades
        self.recipes = self.production.recipes
        self.game_data = Record(units={}, upgrades={})
        for kind, recipe in self.recipes.items():
            if recipe.op == "research":
                ability = Record(id=recipe.ability, exact_id=recipe.ability)
                self.game_data.upgrades[self.R[kind].value] = Record(research_ability=ability)
            else:
                cost = Record(minerals=50, vespene=0)
                self.game_data.units[self.U[kind].value] = Record(cost=cost)
        self.townhalls.append(self.add(self.production.base))
        self.add(self.opening.supply)
        self.builder = self.add(self.production.worker, structure=False)

    def add(self, name, *, structure=True, **values):
        tag = max(self.unit_tag_dict, default=0) + 1
        actor = Unit(
            type_id=self.U[name],
            tag=tag,
            is_hallucination=False,
            has_cargo=False,
            is_flying=False,
            is_ready=True,
            is_idle=True,
            is_powered=True,
            orders=[],
            has_techlab=False,
            has_reactor=False,
            add_on_tag=0,
            abilities=set(),
            position=self.start_location,
            radius=0.5,
            accept=True,
            vespene_contents=2000,
        )
        vars(actor).update(values)
        self.unit_tag_dict[tag] = actor
        (self.structures if structure else self.units).append(actor)
        return actor

    @property
    def all_own_units(self):
        return self.structures + self.units

    @property
    def mineral_field(self):
        return [
            Record(position=site, is_visible=True, mineral_contents=1500)
            for site in [self.start_location, *(p for p, _ in self.mediator.get_own_expansions)]
            if site not in self.depleted
        ]

    def event(self, name, **data):
        assert name == "continuation_order"
        self.events.append((data["op"], data["kind"], data["actor"]))

    def already_pending(self, item):
        return self.pending[item.name]

    def pending_or_complete_upgrade(self, item):
        return item in self.state.upgrades or item in self.researching

    def calculate_cost(self, item):
        return Record(minerals=100, vespene=0)

    def calculate_supply_cost(self, item):
        return 2

    def location_is_blocked(self, mediator, p):
        return p in self.rejected_sites

    def in_map_bounds(self, p):
        return True

    def placeable(self, position, structure_type, include_addon=False):
        assert structure_type.name not in {"ASSIMILATOR", "REFINERY"}
        return position not in self.rejected_sites

    async def paths(self, pairs):
        return [1 for _ in pairs]

    async def can_place(self, item, sites):
        return [self.legal and p not in self.rejected_sites for p in sites]

    async def pad_available(self, producer):
        return self.free_pad

    def build(self, worker, structure_type, pos):
        self.assignment = worker, structure_type, pos
        return self.allow_build

    def request_archon_morph(self, pair):
        self.merged = [u.tag for u in pair]

    def step(
        self,
        army=None,
        tech=None,
        upgrades=(),
        *,
        workers=1,
        bases=1,
        gas=0,
        recovering=False,
        expired=False,
        advance=24,
    ):
        self.state.game_loop += advance
        goal = Goal(army or {}, tech or {}, upgrades, workers, bases, gas, 0, recovering, expired)
        before = len(self.events)
        run(self.production.update(goal))
        assert len(self.events) <= before + 1
        return self.events[-1][:2] if len(self.events) > before else None


def test_rebuild_derived_prerequisites_and_separate_incompatible_pads():
    book = sample_catalogue(True)[-1]
    tech, _ = requirements(book, {"FACTORYREACTOR": 2}, {"THOR": 1}, (), set())
    assert tech["FACTORY"] == 3
    assert tech["FACTORYTECHLAB"] == tech["ARMORY"] == tech["BARRACKS"] == 1
    m = Match()
    assert m.step({"THOR": 1}) == ("build", "BARRACKS")
    m.add("BARRACKS")
    assert m.step({"THOR": 1}) == ("build", "FACTORY")
    factory = m.add("FACTORY")
    assert m.step({"THOR": 1}) == ("addon", "FACTORYTECHLAB")
    lab = m.add("FACTORYTECHLAB", is_ready=False)
    factory.has_techlab, factory.add_on_tag = True, lab.tag
    assert m.step({"THOR": 1}) == ("build", "ARMORY")
    m.add("ARMORY")
    assert not m.step({"THOR": 1})
    lab.is_ready = True
    assert m.step({"THOR": 1}) == ("train", "THOR")


def test_reactor_capacity_pending_units_pacing_and_rejected_commands():
    m = Match()
    reactor = m.add("BARRACKSREACTOR")
    u = m.add("BARRACKS", has_reactor=True, add_on_tag=reactor.tag, orders=[1], is_idle=False)
    m.pending["MARINE"] = 1
    assert not m.step({"MARINE": 1})
    assert m.step({"MARINE": 2}) == ("train", "MARINE")
    assert u.command[2]["queue"]
    assert not m.step({"MARINE": 2}, advance=1)
    u.orders.append(2)
    assert not m.step({"MARINE": 3})
    u.orders.clear()
    u.is_idle = True
    u.accept = False
    assert not m.step({"MARINE": 2})
    u.accept = True
    m.unit_tags_received_action.add(u.tag)
    assert not m.step({"MARINE": 2})


def test_transformed_and_loaded_units_survive_expired_goal_and_real_losses_resume():
    m = Match()
    m.add("BARRACKS")
    lab = m.add("FACTORYTECHLAB")
    m.add("FACTORY", has_techlab=True, add_on_tag=lab.tag)
    m.add("ARMORY")
    marine = Record(type_id=m.U.MARINE, tag=99)
    transport = m.add("MEDIVAC", structure=False, has_cargo=True, passengers=[marine])
    m.add("SIEGETANKSIEGED", structure=False)
    m.add("HELLION", structure=False)
    desired = {"SIEGETANK": 1, "MARINE": 1, "HELLIONTANK": 1}
    assert not m.step(desired, expired=True)
    transport.has_cargo = False
    m.add("MARINE", structure=False, is_hallucination=True)
    assert m.step(desired, expired=True) == ("train", "MARINE")
    assert m.step({"HELLION": 1, "HELLIONTANK": 1}) == ("train", "HELLIONTANK")


def test_supply_budget_and_worker_recovery_use_real_pending_orders():
    m = Match()
    m.add("BARRACKS")
    m.supply_left = 0
    assert m.step({"MARINE": 2}) == ("build", "SUPPLYDEPOT")
    m.mediator.get_building_tracker_dict[9] = {"id": m.U.SUPPLYDEPOT, "target": Point((31, 31))}
    m.minerals = 100
    assert not m.step({"MARINE": 2})
    m.supply_left = 12
    assert not m.step({"MARINE": 2})
    m.minerals = 150
    assert m.step({"MARINE": 2}, workers=3, recovering=True) == ("train", "SCV")
    m.pending["SCV"] = 2
    assert m.step({"MARINE": 2}, workers=3, recovering=True) == ("train", "MARINE")


def test_worker_supply_includes_workers_hidden_in_geysers_and_excludes_pending():
    m = Match()
    m.supply_workers = 12
    m.pending["SCV"] = 1
    assert not m.step(workers=13)
    m.supply_workers = 11
    assert m.step(workers=13) == ("train", "SCV")


def test_denied_expansion_uses_safe_remaining_site_and_rejected_build_is_not_logged():
    m = Match()
    for _ in range(11):
        m.add("SCV", structure=False)
    blocked, alternate = Point((42.5, 42.5)), Point((61.5, 22.5))
    m.rejected_sites.add(blocked)
    m.mediator.get_own_expansions = [(blocked, 20)]
    assert not m.step(bases=2)
    m.mediator.get_own_expansions.append((alternate, 30))
    m.allow_build = False
    assert not m.step(bases=2)
    m.allow_build = True
    assert m.step(bases=2, advance=40) == ("build", "COMMANDCENTER")
    assert m.assignment[-1] == alternate


def test_exhausted_town_hall_needs_another_mining_location_after_expiry():
    for terran in (True, False):
        m = Match(terran)
        spent, fresh = Point((41.5, 41.5)), Point((65.5, 24.5))
        m.mediator.get_own_expansions = [(spent, 20), (fresh, 40)]
        assert not m.step(expired=True)
        m.depleted.update([m.start_location, spent])
        assert m.step(expired=True) == ("build", m.production.base)
        assert m.assignment[-1] == fresh
        m.pending[m.production.base] = 1
        assert not m.step(expired=True)


def test_gas_passes_a_visible_neutral_unit_and_never_uses_structure_placement():
    for terran in (True, False):
        m = Match(terran)
        for _ in range(8):
            m.add(m.production.worker, structure=False)
        gas = Record(position=Point((26.5, 22.5)), is_visible=False, vespene_contents=2000)
        m.vespene_geyser.append(gas)
        assert not m.step(gas=1)
        gas.is_visible = True
        assert m.step(gas=1) == ("build", m.production.well)
        assert m.assignment[-1] is gas
        m.all_gas_buildings.append(gas)
        assert not m.step(gas=1)


def test_lift_checked_before_relocating_and_handoff_relocations_left_alone():
    m = Match()
    m.add("BARRACKS")
    factory = m.add("FACTORY")
    m.free_pad = False
    m.rejected_sites.add(factory.position)
    assert not m.step({"SIEGETANK": 1})
    m.legal = False
    assert not m.step({"SIEGETANK": 1}, advance=55)
    m.legal = True
    assert m.step({"SIEGETANK": 1}) == ("lift", "FACTORY")
    factory.type_id, factory.is_flying = m.U.FACTORYFLYING, True
    m.opening.relocations[factory.tag] = True
    assert not m.step({"SIEGETANK": 1})
    m.opening.relocations.clear()
    assert m.step({"SIEGETANK": 1}) == ("land", "FACTORY")


def test_research_orders_follow_lower_tiers_and_do_not_repeat():
    m = Match()
    m.add("BARRACKS")
    m.add("FACTORY")
    m.add("ARMORY")
    lower = "TERRANINFANTRYWEAPONSLEVEL1"
    higher = "TERRANINFANTRYWEAPONSLEVEL2"
    m.add("ENGINEERINGBAY", abilities={m.recipes[k].ability for k in (lower, higher)})
    assert m.step(upgrades=(higher,)) == ("research", lower)
    m.researching.add(m.R[lower])
    assert not m.step(upgrades=(higher,))
    m.state.upgrades.add(m.R[lower])
    assert m.step(upgrades=(higher,)) == ("research", higher)
    m.state.upgrades.add(m.R[higher])
    assert not m.step(upgrades=(higher,))


def test_due_storm_saves_gas_ahead_of_repeat_templar_but_only_while_research_is_possible():
    m = Match(False)
    m.supply_workers = 25
    for kind in ("GATEWAY", "ASSIMILATOR", "CYBERNETICSCORE", "TWILIGHTCOUNCIL"):
        m.add(kind)
    archive = m.add("TEMPLARARCHIVE")
    m.add("HIGHTEMPLAR", structure=False)
    m.game_data.units["HIGHTEMPLAR"].cost.vespene = 150
    m.calculate_cost = lambda kind: Record(
        minerals=100, vespene=200 if kind == "PSISTORMTECH" else 0
    )
    m.vespene = 150

    def update(advance=24):
        return m.step(
            {"HIGHTEMPLAR": 6}, upgrades=("PSISTORMTECH",), workers=25, gas=1, advance=advance
        )

    assert update() == ("train", "HIGHTEMPLAR")
    assert update(560) == ("train", "HIGHTEMPLAR")
    archive.abilities = {"STORM"}
    # A new income cycle starts with army production first in the rotation.
    m.production.next_group = 0
    assert update() is None
    m.vespene = 200
    assert update() == ("research", "PSISTORMTECH")
    m.researching.add(m.R["PSISTORMTECH"])
    assert update() == ("train", "HIGHTEMPLAR")


def test_research_uses_offered_ladder_ability_when_game_data_points_at_a_campaign_alias():
    m = Match()
    m.add("BARRACKS")
    name = "TERRANINFANTRYWEAPONSLEVEL1"
    study = m.recipes[name].ability
    lab = m.add("ENGINEERINGBAY", abilities={study})
    m.game_data.upgrades[m.R[name].value].research_ability = Record(id="OLD", exact_id="OLD")
    assert m.step(upgrades=(name,)) == ("research", name)
    assert lab.command[0] == study
    lab.orders = [Record(ability=Record(exact_id=study))]
    m.add("ENGINEERINGBAY", abilities={study})
    assert not m.step(upgrades=(name,))


def test_restore_power_then_warp_only_with_charge_and_legal_vacant_tile():
    m = Match(False)
    gate = m.add("WARPGATE", is_powered=False, position=Point((26.5, 26.5)))
    m.add("CYBERNETICSCORE")
    assert m.step({"STALKER": 1}) == ("build", "PYLON")
    gate.is_powered = True
    m.state.psionic_matrix.sources.append(Record(position=m.start_location))
    assert not m.step({"STALKER": 1})
    gate.abilities.add(m.recipes["STALKER"].warp)
    m.legal = False
    assert not m.step({"STALKER": 1})
    m.legal = True
    assert m.step({"STALKER": 1}) == ("warp", "STALKER")
    assert gate.command[1][0] != m.builder.position
    m.add("STALKER", structure=False, is_ready=False)
    m.pending["STALKER"] = 1
    assert not m.step({"STALKER": 1})


def test_protoss_transition_from_gateway_to_stargate_with_recorded_fleet_tech():
    m = Match(False)
    gate = m.add("GATEWAY", abilities={m.production.abilities.MORPH_WARPGATE})
    m.state.upgrades.add(m.R.WARPGATERESEARCH)
    assert m.step({"CARRIER": 1}) == ("morph", "WARPGATE")
    gate.type_id = m.U.WARPGATE
    for kind in ("CYBERNETICSCORE", "STARGATE", "FLEETBEACON"):
        assert m.step({"CARRIER": 1}) == ("build", kind)
        m.add(kind)
    assert m.step({"CARRIER": 1}) == ("train", "CARRIER")


def test_archon_reserves_two_available_donors_without_consuming_the_recorded_templar():
    m = Match(False)
    for name in ("GATEWAY", "CYBERNETICSCORE", "TWILIGHTCOUNCIL", "TEMPLARARCHIVE"):
        m.add(name)
    keep = m.add("HIGHTEMPLAR", structure=False)
    m.motion.picked.add(keep.tag)
    first = m.add("HIGHTEMPLAR", structure=False)
    army = {"ARCHON": 1, "HIGHTEMPLAR": 1}
    assert m.step(army) == ("train", "HIGHTEMPLAR")
    assert m.production.reserved_tags == {first.tag}
    second = m.add("DARKTEMPLAR", structure=False)
    assert m.step(army) == ("request_morph", "ARCHON")
    assert m.merged == [first.tag, second.tag]
    assert not m.step(army)
    for donor in (first, second):
        m.units.remove(donor)
        m.unit_tag_dict.pop(donor.tag)
    m.pending["ARCHON"] = 1
    assert not m.step(army)
    assert not m.production.reserved_tags


def test_extra_capacity_expands_existing_lines_without_adding_unrelated_tech():
    book = sample_catalogue(True)[-1]
    original = Counter(FACTORY=5, FACTORYREACTOR=2, FACTORYTECHLAB=3, BARRACKS=1)
    desired = original.copy()
    army = {"HELLION": 24, "SIEGETANK": 10, "MARINE": 2}
    production.reinforce_production(desired, army, book, 0)
    assert desired == original
    production.reinforce_production(desired, army, book, 3)
    assert desired == Counter(FACTORY=8, FACTORYREACTOR=3, FACTORYTECHLAB=5, BARRACKS=1)
    production.reinforce_production(desired, {"HELLION": 1}, book, 5)
    assert desired["FACTORY"] == 8
    gateways = Counter(GATEWAY=4)
    production.reinforce_production(gateways, {"STALKER": 34}, sample_catalogue(False)[-1], 2)
    assert gateways == Counter(GATEWAY=6)
    # Grow past twice the initial count for short, well-funded recordings.
    pair = Counter(GATEWAY=2)
    production.reinforce_production(pair, {"STALKER": 34}, sample_catalogue(False)[-1], 5)
    assert pair == Counter(GATEWAY=7)
    production.reinforce_production(pair, {"STALKER": 4}, sample_catalogue(False)[-1], 5)
    assert pair == Counter(GATEWAY=7)


def test_bank_for_new_technology_preserves_a_rebuild_and_never_issues_it_early():
    m = Match(False)
    m.supply_workers = 25
    m.vespene = 220
    for kind in ("GATEWAY", "ASSIMILATOR", "CYBERNETICSCORE", "TWILIGHTCOUNCIL"):
        m.add(kind)
    m.add("STALKER", structure=False)
    m.game_data.units["STALKER"].cost.vespene = 50
    m.calculate_cost = lambda kind: Record(
        minerals=100, vespene=200 if kind == "TEMPLARARCHIVE" else 0
    )
    goal = Goal({"STALKER": 4}, {}, (), 25, 1, 1, 0, False, False, ("TEMPLARARCHIVE",))
    run(m.production.update(goal))
    assert m.events == []
    assert m.step({"STALKER": 4}, recovering=True) == ("train", "STALKER")
    assert m.step({"STALKER": 4}, {"TEMPLARARCHIVE": 1}) == ("build", "TEMPLARARCHIVE")


def test_an_incomplete_first_archon_finishes_once_after_a_short_recording():
    m = Match(False)
    for name in ("GATEWAY", "CYBERNETICSCORE", "TWILIGHTCOUNCIL", "TEMPLARARCHIVE"):
        m.add(name)
    assert m.step({"ARCHON": 1}) == ("train", "HIGHTEMPLAR")
    one = m.add("HIGHTEMPLAR", structure=False)
    assert m.step(expired=True) == ("train", "HIGHTEMPLAR")
    two = m.add("HIGHTEMPLAR", structure=False)
    assert m.step(expired=True) == ("request_morph", "ARCHON")
    assert m.merged == [one.tag, two.tag]
    m.add("ARCHON", structure=False)
    assert not m.step(expired=True)
    assert not m.production.deferred


def test_short_first_product_waits_for_a_busy_producer_but_never_revives_old_tech():
    for reason in ("ready", "lost", "late", "expired"):
        m = Match()
        producer = m.add("BARRACKS", is_idle=False, orders=[1])
        assert not m.step({"MARINE": 2})
        producer.is_idle, producer.orders = True, []
        if reason == "lost":
            m.structures.remove(producer)
        order = m.step(expired=reason == "expired", advance=900 if reason == "late" else 60)
        if reason == "ready":
            assert order == ("train", "MARINE")
            m.pending["MARINE"] = 1
            assert not m.step()
        else:
            assert not order


def test_first_product_survives_delayed_reconstruction_of_its_recorded_producer():
    m = Match()
    producer = m.add("BARRACKS", is_idle=False, orders=[1])
    assert not m.step({"MARINE": 2})
    m.structures.remove(producer)
    assert m.step(tech={"BARRACKS": 1}, recovering=True, advance=1600) == ("build", "BARRACKS")
    m.add("BARRACKS")
    assert m.step(tech={"BARRACKS": 1}) == ("train", "MARINE")


def test_morph_never_claims_an_attackers_templar_and_does_not_repeat_consumed_donors():
    m = Match(False)
    for name in ("GATEWAY", "CYBERNETICSCORE", "TWILIGHTCOUNCIL", "TEMPLARARCHIVE"):
        m.add(name)
    moving = m.add("HIGHTEMPLAR", structure=False)
    ready = m.add("HIGHTEMPLAR", structure=False)
    m.motion.pressure = Record(committed={moving.tag})
    assert m.step({"ARCHON": 1}) == ("train", "HIGHTEMPLAR")
    assert m.production.reserved_tags == {ready.tag}
    third = m.add("HIGHTEMPLAR", structure=False)
    assert m.step({"ARCHON": 1}) == ("request_morph", "ARCHON")
    assert m.merged == [ready.tag, third.tag]
    assert not m.step()


def test_crowded_power_field_can_extend_at_max_supply_once():
    m = Match(False)
    m.supply_cap = 200
    m.state.psionic_matrix.covers = lambda p: False
    assert m.step({"STALKER": 1}) == ("build", "PYLON")
    m.pending["PYLON"] = 1
    assert not m.step({"STALKER": 1}, advance=40)


def test_save_for_legal_expensive_unit_without_freezing_on_unavailable_gas():
    m = Match()
    m.add("BARRACKS")
    m.add("ARMORY")
    lab = m.add("FACTORYTECHLAB")
    m.add("FACTORY", has_techlab=True, add_on_tag=lab.tag)
    m.game_data.units[m.U.THOR.value].cost = Record(minerals=300, vespene=200)
    m.minerals = 100
    assert not m.step({"THOR": 2, "MARINE": 1})
    m.vespene = 0
    assert m.step({"THOR": 2, "MARINE": 1}) == ("train", "MARINE")


def test_morphed_base_still_counts_and_can_train_workers():
    m = Match()
    m.add("BARRACKS")
    assert m.step(tech={"ORBITALCOMMAND": 1}) == ("morph", "ORBITALCOMMAND")
    m.townhalls[0].type_id = m.U.ORBITALCOMMAND
    assert not m.step(tech={"ORBITALCOMMAND": 1})
    assert m.step(workers=3, recovering=True) == ("train", "SCV")


def test_surplus_hellion_switches_mode_only_when_available_and_not_committed():
    m = Match()
    m.add("BARRACKS")
    m.add("FACTORY")
    m.add("ARMORY")
    a = m.production.abilities
    unit = m.add("HELLION", structure=False, abilities={a.MORPH_HELLBAT})
    m.motion.pressure = Record(committed={unit.tag})
    assert not m.step({"HELLIONTANK": 1})
    m.motion.pressure.committed.clear()
    assert m.step({"HELLIONTANK": 1}) == ("mode", "HELLIONTANK")
    assert unit.command[0] == a.MORPH_HELLBAT
    assert m.production.reserved_tags == {unit.tag}
    assert not m.step({"HELLIONTANK": 1})
    unit.type_id = m.U.HELLIONTANK
    unit.abilities = {a.MORPH_HELLION}
    assert not m.step({"HELLIONTANK": 1})
    assert not m.production.reserved_tags
    assert m.step({"HELLION": 1}) == ("mode", "HELLION")
