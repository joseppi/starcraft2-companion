from types import SimpleNamespace

from companion.imports import events, paste
from companion.model import Settings, seed
from companion.service import Service, prefs
from companion.timeline import Pack, Timeline


def test_research_preview_and_overlay(app):
    b = paste(
        "2:58 Stim, Marine\n3:20 Combat Shields\n3:40 +1 Weapons\n4:10 Terran Infantry Armor Level 2"
    )[0]
    assert [c.label for c in b.visible] == [
        "Stimpack",
        "Combat Shield",
        "Infantry Weapons Level 1",
        "Infantry Armor Level 2",
    ]
    assert b.ignored == 1
    pack = Pack("")
    for overlay in (False, True):
        strip = Timeline(overlay)
        strip.resize(408 if overlay else 1000, 150)
        strip.load(b, pack, Settings())
        for cue in b.visible:
            strip.seek(cue.at)
            rect = next(r for c, r, _ in strip.sprites() if c is cue)
            assert rect.left() == strip.width() / 2
            assert not pack.icon(cue).isNull()
            if not overlay:
                assert strip.hit(rect.center()) is cue


def test_only_confirmed_research_starts():
    def command(frame, ability, queued=False):
        return SimpleNamespace(
            name="BasicCommandEvent",
            frame=frame,
            pid=1,
            ability_name=ability,
            flag={"queued": queued},
        )

    def done(frame, tech, pid=1):
        return SimpleNamespace(
            name="UpgradeCompleteEvent", frame=frame, pid=pid, upgrade_type_name=tech
        )

    result = events(
        [
            command(224, "ResearchStimpack"),
            command(450, "ResearchCombatShield", True),
            command(700, "UpgradeTerranInfantryWeapons1"),
            done(2500, "Stimpack"),
            done(2700, "ShieldWall"),
            done(3200, "TerranInfantryWeaponsLevel1", 2),
            command(3600, "UseStimpack"),
        ],
        1,
    )
    assert [(c.label, c.enabled) for c in result] == [
        ("Stimpack", True),
        ("Combat Shield", False),
        ("Infantry Weapons Level 1", False),
    ]
    assert result[0].at == 10 and all(c.warning for c in result[1:])


def test_upgrade_old_seed_once(service, tmp_path):
    old = seed()
    old.cues = [c for c in old.cues if c.label != "Stimpack"]
    old.cues[1].enabled = False
    old.favorite = True
    service.save(old, 1)
    with service.engine.begin() as conn:
        conn.execute(prefs.delete().where(prefs.c.name == "stim_migrated"))
    copy = service.save(old)
    for _ in range(2):
        reopened = Service(tmp_path / "library.sqlite")
        try:
            b = reopened.get(1)
            assert b.favorite and not b.cues[1].enabled
            assert [(c.at, c.supply) for c in b.visible if c.label == "Stimpack"] == [(178, 27)]
            assert len(reopened.get(copy).cues) == 20
        finally:
            reopened.engine.dispose()
