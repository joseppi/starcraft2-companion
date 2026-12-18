"""Full replay comparison. All times are tracker loops, including window edges."""

import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion.browsing.extract import verified_players
from companion.imports import decode_replay
from companion.planning.reference import GAME5_HASH
from companion.producer_replay import ProducerReplay
from companion.replay_timeline import PlayerTimeline, Upgrade, build_timelines


def event(frame, action, tag, raw="", *, owner=7, killer=None, producer=None):
    return SimpleNamespace(
        frame=frame,
        name=f"Unit{action}Event",
        unit_id=tag,
        unit_type_name=raw,
        control_pid=owner,
        killer_pid=killer,
        producer_id=producer,
    )


def pair(*events, end=2000):
    return build_timelines(events, origin="a" * 64, players=(7, 3), end=end)


def counts(row):
    return {entry.kind: (entry.count, entry.lost) for entry in row}


def upgrade(frame, name, pid=7):
    return SimpleNamespace(
        name="UpgradeCompleteEvent", frame=frame, pid=pid, upgrade_type_name=name
    )


def test_research_uses_completion_loops_and_keeps_each_level_and_owner():
    a, b = pair(
        upgrade(0, "StartupTech"),
        event(10, "Init", 1, "Barracks"),
        upgrade(11, "Stimpack"),
        upgrade(11, "Stimpack", 3),
        upgrade(12, "StimPack"),
        upgrade(13, "SprayTerran"),
        upgrade(13, "ShieldWall", 0),
        event(14, "Done", 1),
        upgrade(14, "TerranInfantryWeaponsLevel1"),
        upgrade(14, "TerranInfantryArmorsLevel1"),
        upgrade(10081, "TerranInfantryWeaponsLevel2"),
        upgrade(10082, "TerranInfantryWeaponsLevel3"),
        upgrade(10083, "PunisherGrenades"),
        end=10082,
    )
    assert a.upgrades == (
        Upgrade("Stimpack", 11),
        Upgrade("Infantry Weapons Level 1", 14),
        Upgrade("Infantry Armor Level 1", 14),
        Upgrade("Infantry Weapons Level 2", 10081),
        Upgrade("Infantry Weapons Level 3", 10082),
    )
    assert b.upgrades == (a.upgrades[0],)
    assert a.markers(0, a.end, width=320) == (*a.buildings, *a.upgrades)
    assert a.markers(14, 14, width=320) == a.upgrades[1:3]
    assert a.markers(10081, 10082, width=320, group_bases=True) == a.upgrades[-2:]
    assert counts(a.at(14).facilities) == {"Barracks": (1, 0)}
    assert not a.losses and not b.at(b.end).units
    assert PlayerTimeline.from_dict(json.loads(json.dumps(a.to_dict()))) == a
    legacy = a.to_dict()
    legacy.pop("upgrades")
    assert PlayerTimeline.from_dict(legacy).upgrades == ()


def test_research_aliases_and_unknown_upgrades_remain_readable():
    a, b = pair(
        upgrade(20, "WarpGateResearch"),
        upgrade(21, "BlinkTech"),
        upgrade(22, "ProtossShieldsLevel3"),
        upgrade(23, "FutureUpgrade"),
        upgrade(24, "zerglingattackspeed", 3),
        upgrade(25, "ZergGroundArmorsLevel2", 3),
    )
    assert [m.kind for m in a.upgrades] == [
        "Warp Gate research",
        "Blink",
        "Protoss Shields Level 3",
        "Future Upgrade",
    ]
    assert [m.kind for m in b.upgrades] == ["Adrenal Glands", "Zerg Ground Armor Level 2"]
    for bad in ({"frame": 19}, {"frame": 2001}, {"kind": "blink"}, {"kind": "SprayZerg"}):
        data = a.to_dict()
        data["upgrades"][-1].update(bad)
        with pytest.raises(ValueError, match="Invalid replay upgrade"):
            PlayerTimeline.from_dict(data)


def test_mirror_uses_real_slots_and_seeks_are_independent():
    a, b = pair(
        event(0, "Born", 10, "CommandCenter"),
        event(0, "Born", 11, "CommandCenter", owner=3),
        event(2, "Born", 12, "Marine"),
        event(2, "Born", 13, "Marine", owner=3),
        event(2, "Born", 14, "Marine", owner=3),
        event(2, "Born", 15, "Marine", owner=0),
        event(11, "Died", 13, killer=7),
        event(11, "Died", 14, killer=7),
        event(12, "Died", 14, killer=7),
        event(20, "Died", 12, killer=7),
    )
    assert (a.id, b.id) == ("a" * 64 + ":7", "a" * 64 + ":3")
    assert a.losses == ()
    assert b.losses == (11, 11)
    assert counts(a.at(11).units) == {"Marine": (1, 0)}
    assert not a.at(20).units
    for t in (11, 234, 235, 2000, 234, 10, 11):
        expected = {"Marine": (2, 0)} if t < 11 else {"Marine": (0, 2)} if t < 235 else {}
        assert counts(b.at(t).units) == expected
    assert b.at(0).units == ()


def test_grouped_starts_keep_their_times_and_totals_on_zoom_and_loss():
    a, _ = pair(
        event(0, "Born", 1, "CommandCenter"),
        event(10, "Init", 2, "Barracks"),
        event(11, "Init", 3, "CommandCenter"),
        event(12, "Init", 4, "Barracks"),
        event(13, "Init", 5, "CommandCenter"),
        event(14, "Done", 4),
        event(15, "Done", 2),
        event(16, "Done", 3),
        event(17, "Done", 5),
        event(25, "TypeChange", 1, "OrbitalCommand"),
        event(27, "TypeChange", 2, "BarracksFlying"),
        event(29, "TypeChange", 2, "Barracks"),
        event(30, "Died", 2, killer=3),
        event(31, "Died", 4, killer=3),
        event(32, "Init", 6, "Barracks"),
        event(33, "Died", 6, killer=3),
        event(300, "Init", 7, "Barracks"),
        event(310, "Done", 7),
        event(311, "Done", 7),
        event(450, "Init", 8, "Barracks"),
        event(510, "Done", 8),
        event(550, "Init", 9, "Barracks"),
    )
    groups = a.markers(0, 2000, width=864)
    assert [(m.kind, m.frame, m.total) for m in groups] == [
        ("Command Center", 11, 2),
        ("Barracks", 12, 2),
        ("Command Center", 13, 3),
        ("Barracks", 300, 3),
        ("Barracks", 450, 4),
    ]
    assert [(s.frame, s.ready) for s in groups[1].starts] == [(10, 15), (12, 14)]
    assert [(m.frame, m.total) for m in a.markers(10, 12, width=864)] == [
        (10, 1),
        (11, 2),
        (12, 2),
    ]
    assert not a.losses
    assert "Barracks" not in counts(a.at(13).facilities)
    assert counts(a.at(14).facilities)["Barracks"] == (1, 0)
    assert counts(a.at(29).facilities) == {
        "Orbital Command": (1, 0),
        "Command Center": (2, 0),
        "Barracks": (2, 0),
    }
    for t, expected in [
        (30, (1, 1)),
        (31, (0, 2)),
        (309, (0, 2)),
        (310, (1, 1)),
        (510, (2, 0)),
        (33, (0, 2)),
    ]:
        assert counts(a.at(t).facilities)["Barracks"] == expected


def test_replay_does_not_count_modes_supply_defences_or_research_as_starts():
    a, _ = pair(
        event(0, "Born", 1, "Nexus"),
        event(1, "Init", 2, "Gateway"),
        event(2, "Init", 3, "Pylon"),
        event(3, "Init", 4, "PhotonCannon"),
        event(4, "Init", 5, "Zealot"),
        event(5, "Done", 2),
        event(6, "Done", 3),
        event(7, "Done", 4),
        event(8, "Done", 5),
        event(9, "TypeChange", 2, "WarpGate"),
        event(10, "Born", 6, "Sentry"),
        event(11, "Born", 7, "Phoenix", producer=6),
        event(12, "Born", 8, "SiegeTank", owner=3),
    )
    assert [m.kind for m in a.markers(0, 2000, width=864)] == ["Gateway"]
    assert a.at(7).units == ()
    assert counts(a.at(12).units) == {"Zealot": (1, 0), "Sentry": (1, 0)}
    assert counts(a.at(12).facilities) == {"Nexus": (1, 0), "Warp Gate": (1, 0)}


def test_zerg_morphs_and_drone_construction_are_not_losses():
    a, _ = pair(
        event(0, "Born", 1, "Drone"),
        event(0, "Born", 2, "Drone"),
        event(1, "Init", 3, "SpawningPool"),
        event(2, "Init", 4, "Extractor"),
        event(3, "Died", 4),
        event(4, "Done", 3),
        event(4, "Died", 1),
        event(5, "Born", 5, "Zergling"),
        event(6, "TypeChange", 5, "BanelingCocoon"),
        event(7, "TypeChange", 5, "Zergling"),
        event(7, "Died", 5),
        event(7, "Born", 6, "Baneling"),
        event(8, "Born", 7, "Overlord"),
        event(9, "TypeChange", 7, "OverlordCocoon"),
        event(10, "TypeChange", 7, "Overseer"),
    )
    assert not a.losses
    assert counts(a.at(1).units)["Drone"] == (1, 0)
    assert not a.at(2).units
    assert counts(a.at(3).units)["Drone"] == (1, 0)
    assert counts(a.at(6).units) == {"Drone": (1, 0)}
    assert counts(a.at(10).units) == {"Drone": (1, 0), "Baneling": (1, 0), "Overseer": (1, 0)}
    assert [m.kind for m in a.markers(0, 2000, width=864)] == ["Spawning Pool"]


def test_same_loop_drone_loss_and_cancellation_share_one_end_of_loop_state():
    a, _ = pair(
        event(0, "Born", 1, "Drone"),
        event(0, "Born", 2, "Drone"),
        event(1, "Init", 3, "SpineCrawler"),
        event(5, "Died", 1, killer=3),
        SimpleNamespace(frame=5, name="PlayerStatsEvent", pid=7, workers_active_count=0),
        event(5, "Died", 3, killer=7),
    )
    assert counts(a.at(4).units) == {"Drone": (1, 0)}
    assert counts(a.at(5).units) == {"Drone": (1, 1)}
    assert a.losses == (5,)
    assert sum(state.frame == 5 for state in a.history) == 1


def test_hidden_foundations_reserve_one_drone_without_creating_troops_or_kills():
    a, _ = pair(
        event(0, "Born", 1, "Drone"),
        event(0, "Born", 2, "Drone"),
        event(2, "Init", 3, "ExtractorRich"),
        event(3, "Init", 4, "LurkerDenMP"),
        event(4, "Died", 3),
        event(5, "Init", 5, "SporeCrawler"),
        event(6, "Done", 4),
        event(6, "Died", 1),
        event(7, "Died", 2),
        event(7, "Done", 5),
        event(9, "TypeChange", 5, "SporeCrawlerUprooted"),
        event(10, "TypeChange", 5, "SporeCrawler"),
        event(11, "Died", 5, killer=3),
        event(12, "Born", 6, "Drone"),
        event(13, "TypeChange", 6, "DroneBurrowed"),
        event(14, "TypeChange", 6, "Drone"),
    )
    assert a.workers == (0, 0, 12)
    assert not a.losses
    assert counts(a.at(4).units) == {"Drone": (1, 0)}
    for frame in (3, 5, 6, 7, 9, 10, 11):
        assert not a.at(frame).units
    assert counts(a.at(14).units) == {"Drone": (1, 0)}
    assert counts(a.at(11).facilities) == {"Lurker Den": (1, 0)}
    assert [m.kind for m in a.buildings] == ["Lurker Den"]


@pytest.mark.parametrize(
    "raw,mode,kind",
    [
        ("VikingFighter", "VikingAssault", "Viking"),
        ("SiegeTank", "SiegeTankSieged", "Siege Tank"),
        ("WidowMine", "WidowMineBurrowed", "Widow Mine"),
        ("Liberator", "LiberatorAG", "Liberator"),
        ("Thor", "ThorAP", "Thor"),
        ("Observer", "ObserverSiegeMode", "Observer"),
        ("WarpPrism", "WarpPrismPhasing", "Warp Prism"),
        ("SwarmHostMP", "SwarmHostBurrowedMP", "Swarm Host"),
        ("LurkerMP", "LurkerMPBurrowed", "Lurker"),
        ("Overseer", "OverseerSiegeMode", "Overseer"),
    ],
)
def test_mode_switches_keep_tag_until_enemy_death(raw, mode, kind):
    killed = event(4, "Died", 1)
    killed.killing_player_id = 3
    a, _ = pair(
        event(1, "Born", 1, raw),
        event(2, "TypeChange", 1, mode),
        event(3, "Born", 1, raw),
        killed,
        event(5, "Born", 1, raw),
    )
    assert counts(a.at(3).units) == {kind: (1, 0)}
    assert counts(a.at(4).units) == {kind: (0, 1)}
    assert a.losses == (4,)
    assert not a.at(228).units
    assert not a.buildings


def test_replacements_pay_down_family_losses_only_once_and_only_when_complete():
    a, _ = pair(
        event(0, "Born", 1, "Nexus"),
        event(1, "Born", 2, "Gateway"),
        event(2, "Born", 3, "Gateway"),
        event(3, "TypeChange", 2, "WarpGate"),
        event(4, "Died", 2, killer=3),
        event(5, "TypeChange", 3, "WarpGate"),
        event(6, "Init", 4, "Gateway"),
        event(7, "Done", 4),
        event(7, "Died", 3, killer=3),
        event(8, "TypeChange", 4, "WarpGate"),
        event(9, "TypeChange", 4, "Gateway"),
        event(10, "Init", 5, "Gateway"),
        event(12, "Done", 5),
    )
    assert counts(a.at(5).facilities)["Gateway"] == (0, 1)
    assert counts(a.at(6).facilities)["Warp Gate"] == (1, 0)
    assert counts(a.at(7).facilities)["Gateway"] == (1, 1)
    assert counts(a.at(11).facilities)["Gateway"] == (1, 1)
    assert counts(a.at(12).facilities)["Gateway"] == (2, 0)
    assert [m.total for m in a.buildings] == [1, 2, 3, 4]
    assert not a.losses


def test_saved_timeline_keeps_worker_births_complete_producers_and_exact_loops():
    events = [
        event(0, "Born", 1, "CommandCenter"),
        event(0, "Born", 2, "SCV"),
        event(0, "Born", 3, "Nexus", owner=3),
        event(0, "Born", 4, "Probe", owner=3),
        event(100, "Born", 5, "SCV", producer=1),
        event(110, "Init", 6, "Barracks"),
        event(150, "Done", 6),
        event(175, "Born", 7, "Marine", producer=6),
        event(176, "Done", 6),
        event(190, "Died", 7, killer=3),
        event(201, "Born", 8, "Probe", owner=3),
        event(10080, "Born", 9, "SCV", producer=1),
        event(10081, "Born", 10, "SCV", producer=1),
        event(10082, "Died", 10, killer=3),
    ]
    a, b = build_timelines(iter(events), origin="a" * 64, players=[7, 3], end=10081)
    assert a.workers == (0, 100, 10080, 10081)
    assert b.workers == (0, 201)
    assert not b.producers
    cc, barracks = a.producers
    assert cc.births == [(100, "SCV"), (10080, "SCV")]
    assert barracks.ready == 150
    assert barracks.births == [(175, "Marine")] and barracks.deaths == {0: 190}
    assert counts(a.at(a.end).units) == {"SCV": (4, 0)}
    assert a.losses == (190,)
    for timeline in (a, b):
        payload = timeline.to_dict()
        assert json.loads(json.dumps(payload)) == payload
        restored = PlayerTimeline.from_dict(payload)
        assert restored == timeline
        assert restored.to_dict() == payload
        payload["history"].reverse()
        with pytest.raises(ValueError):
            PlayerTimeline.from_dict(payload)
        payload = timeline.to_dict()
        payload["history"][0]["units"][0]["kind"] = "Barracks"
        with pytest.raises(ValueError):
            PlayerTimeline.from_dict(payload)
    events[7].producer_id = None
    assert not pair(*events)[0].producers


def test_alternate_ghost_uses_the_same_creator_and_name_without_mutating_the_tracker():
    birth = event(3, "Born", 3, "GhostAlternate", producer=2)
    a, _ = pair(
        event(0, "Born", 1, "CommandCenter"),
        event(1, "Init", 2, "Barracks"),
        event(2, "Done", 2),
        birth,
        event(4, "Born", 4, "Ghost", producer=2),
        event(5, "Died", 3, killer=3),
    )
    assert birth.unit_type_name == "GhostAlternate"
    assert counts(a.at(4).units) == {"Ghost": (2, 0)}
    assert counts(a.at(5).units) == {"Ghost": (1, 1)}
    assert a.producers[1].births == [(3, "Ghost"), (4, "Ghost")]
    assert a.producers[1].deaths == {0: 5}


def test_reject_invalid_slots_windows_and_decreasing_event_loops():
    for players in ((), (3,), (3, 3), (3, 7, 3)):
        with pytest.raises(ValueError):
            build_timelines([], origin="a" * 64, players=players, end=0)
    with pytest.raises(ValueError):
        pair(event(4, "Born", 1, "Marine"), event(3, "Died", 1))
    a, _ = pair(end=0)
    assert a.at(0).units == ()
    for frame in (-1, 1):
        with pytest.raises(ValueError):
            a.at(frame)
    for start, stop, width in ((-1, 0, 10), (0, 1, 10), (0, 0, 0)):
        with pytest.raises(ValueError):
            a.markers(start, stop, width=width)


@pytest.mark.skipif(not os.getenv("SC2_TEST_REPLAY"), reason="Optional user-owned Game 5 fixture")
def test_game5_full_replay_order_loss_and_rebuild_match_approved_comparison():
    raw = Path(os.environ["SC2_TEST_REPLAY"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == GAME5_HASH
    game = decode_replay(raw, tracker=ProducerReplay)
    players = verified_players(game)
    assert game.frames == 30874
    byun, dark = build_timelines(
        game.tracker_events, origin=GAME5_HASH, players=players, end=game.frames
    )
    for side in (byun, dark):
        assert side.workers[:12] == (0,) * 12
        assert PlayerTimeline.from_dict(json.loads(json.dumps(side.to_dict()))) == side
    assert not byun.producers  # No creator IDs in this build. The opening has reviewed evidence.
    assert len(byun.upgrades) == 10 and len(dark.upgrades) == 9
    assert byun.upgrades[0] == Upgrade("Stimpack", 6704)
    assert byun.upgrades[-1] == Upgrade("Ship Weapons Level 1", 20757)
    assert dark.upgrades[-1] == Upgrade("Adrenal Glands", 20903)
    full = byun.markers(0, game.frames, width=864)
    assert [m.total for m in full if m.kind == "Barracks"] == [2, 5, 8]
    early = byun.markers(0, 5376, width=864)
    assert [m.frame for m in early if m.kind == "Barracks"] == [895, 2466]
    assert "Medivac" not in counts(byun.at(6126).units)
    assert [(x.kind, x.count) for x in byun.at(6127).units] == [
        ("SCV", 34),
        ("Reaper", 1),
        ("Marine", 16),
        ("Medivac", 2),
    ]
    assert counts(dark.at(6726).units)["Zergling"] == (18, 0)
    assert counts(dark.at(6726).units)["Queen"] == (5, 0)
    assert [m.total for m in full if m.kind == "Barracks" and m.frame <= 9184] == [2, 5]
    assert counts(byun.at(9184).facilities)["Barracks"] == (2, 0)
    assert counts(byun.at(9184).units)["Marine"] == (30, 6)
    assert counts(dark.at(9184).units)["Zergling"] == (38, 17)
    assert counts(dark.at(9184).units)["Baneling"] == (15, 2)
    last = dark.buildings[-1]
    assert (last.kind, last.frame, last.starts[0].ready) == ("Hatchery", 28586, 30186)
    for frame in (28409, 28410, 28586, 30185, 30186, game.frames, 28410, 28409):
        expected = (5, 1) if 28410 <= frame < 30186 else (6, 0)
        facilities = counts(dark.at(frame).facilities)
        assert facilities["Hatchery"] == expected
        assert facilities["Hive"] == (1, 0)
