from types import SimpleNamespace

import httpx
import pytest

from companion.imports import copied_table, events, fetch, parse_page, paste, replay
from companion.model import BYUN, DensityError, layout, precise, seed


def test_paste():
    b = paste(
        "Supply Time Action\n14\t0:17\tSupply Depot\tthen Barracks\n19\xa0 1:26 Reaper, Orbital Command\n55 4:25 Marine, Supply Depot x2\n 2:03.5 Tech Lab\n2:18  Factory Reactor - swap\n5:11 Engineering Bay"
    )[0]
    assert [c.structure for c in b.visible] == [
        "Supply Depot",
        "Orbital Command",
        "Reactor",
        "Supply Depot",
        "Supply Depot",
    ]
    assert b.ignored == 2 and b.cues[2].warning and b.cues[3].parent == "Factory"
    assert b.cues[2].at == 123.5 and b.cues[-1].enabled
    assert b.cues[0].supply == 14
    assert b.cues[4].supply == 55
    assert len(layout(b, 6)) == 4


@pytest.mark.parametrize("separator", ["\t", "  "])
def test_paste_displayed_byun_cues(separator):
    cues = seed().cues
    text = "\n".join(separator.join((str(c.supply), precise(c.at), c.label)) for c in cues)
    (build,) = paste(text)
    assert len(cues) == 21
    assert build.cues == cues
    assert build.ignored == 0
    # Review also numbers expansions in the action column.
    (review,) = paste(text.replace("Command Center", "Command Center #2"))
    assert review.cues == cues


def test_paste_numbered_addons_and_annotations():
    (build,) = paste(
        "1:26 Reaper (Scout), Orbital Command\n"
        "21\t1:59.125\tRax #1 Reactor (swap, Factory)\tBarracks\n"
        "2:37 Factory #2 Tech-Lab + Starport #3 Reactor - then Barracks, Bunker\n"
        "3:20 2x Barracks Reactor # optional, Starport"
    )
    assert [c.label for c in build.visible] == [
        "Orbital Command",
        "Barracks #1 Reactor",
        "Factory #2 Tech Lab",
        "Starport #3 Reactor",
        "Barracks Reactor",
        "Barracks Reactor",
    ]
    assert build.ignored == 1
    assert (build.cues[1].at, build.cues[1].supply) == (119.125, 21)


def test_paste_numbered_addons_keep_aligned_and_inline_notes_out():
    (build,) = paste(
        "2 Rax opening\n"
        "\t1:59\tBarracks   #1 Reactor    then, Factory\n"
        "2:03 Reaper (Scout (enemy base), Depot), CC #note, Bunker\n"
        "2:37 Rax   #2   Tech Lab (swap, Depot)    next, Refinery"
    )
    assert [c.label for c in build.visible] == [
        "Barracks #1 Reactor",
        "Command Center",
        "Barracks #2 Tech Lab",
    ]
    assert build.ignored == 1


def test_paste_uncertain_parent_is_not_a_new_building():
    (build,) = paste("0:17 Depot\n1:59 Barracks #1 Reaktor\n2:37 Factory #? Tech Lab")
    assert [c.label for c in build.visible] == ["Supply Depot"]
    assert len(build.cues) == 3
    assert all(c.warning and not c.enabled for c in build.cues[1:])


@pytest.mark.parametrize(
    "row, field",
    [
        ("20\t1:30\t\tFactory", "action"),
        ("20\t1:30\t   \tFactory", "action"),
        ("1:30\t\tFactory", "action"),
        ("20\t1:30", "action"),
        ("20\t\tBarracks", "time"),
        ("20\t\t1:30\tBarracks", "time"),
        ("20 1:63 Barracks", "time"),
    ],
)
def test_paste_invalid_row_identifies_line_without_shifting_columns(row, field):
    with pytest.raises(ValueError, match=rf"Line 3.*{field}"):
        paste(f"Supply\tTime\tAction\n0:17 Depot\n{row}")


def test_paste_html_empty_action_never_uses_notes():
    rows = copied_table(
        "<table><tr><td>14</td><td>0:17</td><td>Depot</td></tr>"
        "<tr><td>20</td><td>1:30</td><td></td><td>Factory</td></tr></table>"
    )
    with pytest.raises(ValueError, match="Line 2.*action"):
        paste(rows)


@pytest.mark.parametrize(
    "text", ["0:32 Marine", "2:60 Supply Depot", "Depot", "1:00 Reactor", "1:00 Factory x999999"]
)
def test_empty(text):
    with pytest.raises(ValueError):
        paste(text)


def test_density():
    b = paste("14 0:30 Barracks x4")[0]
    assert len(layout(b, 10)) == 1 and len(b.visible) == 4
    b = paste("0:30 Barracks\n0:30 Depot\n0:30 Refinery\n0:30 Factory")[0]
    with pytest.raises(DensityError):
        layout(b, 10)
    b.cues[1].enabled = False
    assert [x[1] for x in layout(b, 10)] == [0, 1, 2]
    b.cues[2].enabled = False
    assert [x[1] for x in layout(b, 10)] == [0, 1]


def table(i, name, race, kind):
    return f'<div id="player-{i}"><h3>{name}<img alt="{race}"></h3><table id="build-{i}"><tr><td>12</td><td>0:10</td><td>{kind}</td><td>Supply Depot</td></tr></table></div>'


def test_page_preserves_explicit_parent_over_byun_fallback():
    html = table(1, "ByuN", "Terran", "Barracks #7 Reactor").replace("0:10", "1:59")
    (build,) = parse_page(html, BYUN)
    assert build.cues[0].label == "Barracks #7 Reactor"


def test_table_isolation():
    html = (
        "<h1>Final</h1><p>18 0:42 Starport</p>"
        + table(1, "A", "Zerg", "Hatchery")
        + table(2, "B", "Terran", "SCV, Refinery")
    )
    (b,) = parse_page(html, BYUN)
    assert b.player == "B" and b.matchup == "TvZ"
    assert len(b.visible) == 1 and b.visible[0].structure == "Refinery"
    assert (
        len(
            parse_page(
                table(1, "A", "Terran", "Factory") + table(2, "B", "Terran", "Starport"), BYUN
            )
        )
        == 2
    )


@pytest.mark.parametrize("host", ["lotv.", "www.", ""])
@pytest.mark.parametrize("path", ["/23543/", "/build/50999", "/build/50999/playable/"])
def test_valid_urls(host, path):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            text='<table id="playable-build-order"><tr><td>15</td><td>0:40</td><td>Barracks</td></tr></table>',
        )
    )
    assert fetch("https://" + host + "spawningtool.com" + path, transport)[0].visible[0].at == 40


@pytest.mark.parametrize(
    "bad",
    [
        "http://spawningtool.com/44/",
        "https://spawningtool.com.evil.com/12/",
        "https://spawningtool.com@localhost/7/",
        "https://lotv.spawningtool.com/1/?url=a",
        "https://spawningtool.com/build/2/../9",
        "file:///tmp/x",
    ],
)
def test_url_and_redirect(bad):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(302, headers={"Location": bad})

    with pytest.raises(ValueError):
        fetch(bad, httpx.MockTransport(handler))
    assert not calls
    with pytest.raises(ValueError):
        fetch(BYUN, httpx.MockTransport(handler))
    assert len(calls) == 1


def event(name, frame, unit_id=1, **kw):
    return SimpleNamespace(name=name, frame=frame, unit_id=unit_id, **kw)


def test_swapped_addons_and_morphs():
    def command(frame, kind="OrbitalCommand"):
        return event(
            "BasicCommandEvent",
            frame,
            pid=0,
            player=SimpleNamespace(pid=1),
            ability_name="UpgradeTo" + kind,
        )

    stream = [
        event("UnitBornEvent", 0, control_pid=1, unit_type_name="CommandCenter"),
        command(33),
        command(50),
        command(51),
        event(
            "UnitInitEvent",
            400,
            2,
            control_pid=1,
            unit_type_name="FactoryReactor",
            unit=SimpleNamespace(name="StarportReactor"),
        ),
        event("UnitTypeChangeEvent", 609, unit_type_name="OrbitalCommand"),
        event("UnitTypeChangeEvent", 700, unit_type_name="OrbitalCommand"),
        event("UnitInitEvent", 710, 3, control_pid=1, unit_type_name="Barracks"),
        event("UnitDiedEvent", 730, 3),
        event("UnitInitEvent", 750, 4, control_pid=2, unit_type_name="Barracks"),
        event("UnitInitEvent", 755, 5, control_pid=1, unit_type_name="CommandCenter"),
        event("UnitDoneEvent", 780, 5),
        command(800, "PlanetaryFortress"),
        event("UnitTypeChangeEvent", 1599, 5, unit_type_name="PlanetaryFortress"),
        event("UnitDoneEvent", 10000, 2),
    ]
    result = events(stream, 1)
    assert [c.label for c in result if c.enabled] == [
        "Orbital Command",
        "Factory Reactor",
        "Command Center",
        "Planetary Fortress",
    ]
    assert result[0].at == 50 / 22.4 and result[-1].at == 800 / 22.4
    assert result[2].warning and not result[2].enabled


@pytest.mark.parametrize("data", [b"MPQinvalid", b""])
def test_invalid_replay(data):
    with pytest.raises(ValueError):
        replay(data)


def test_seed():
    b = seed()
    assert [int(c.at) for c in b.visible] == [
        17,
        39,
        44,
        86,
        99,
        110,
        119,
        123,
        132,
        144,
        157,
        171,
        178,
        195,
        199,
        222,
        228,
        251,
        259,
        263,
        265,
    ]
    assert [c.supply for c in b.visible] == [
        14,
        15,
        16,
        19,
        20,
        20,
        21,
        21,
        22,
        23,
        26,
        27,
        27,
        32,
        32,
        41,
        41,
        51,
        53,
        53,
        55,
    ]
    assert b.cutoff == 275 and b.player == "ByuN"


def test_url_fragment_and_mixed_actions():
    def reply(req):
        assert str(req.url) == "https://lotv.spawningtool.com/build/123/"
        return httpx.Response(200, text=table(1, "A", "Terran", "SCV, Supply Depot"))

    b = fetch(" HTTPS://LOTV.SPAWNINGTOOL.COM/build/123/#build-order ", httpx.MockTransport(reply))[
        0
    ]
    assert b.origin == "https://lotv.spawningtool.com/build/123/"
    b = paste(
        "1:00 Depot    note, Barracks\n1:04 Caduceus Reactor\n1:07 Surveillance Station\n2:00 Marine ×2; Factory_Tech-Lab + 2x Barracks"
    )[0]
    assert [c.label for c in b.visible] == [
        "Supply Depot",
        "Caduceus Reactor",
        "Orbital Command",
        "Factory Tech Lab",
        "Barracks",
        "Barracks",
    ]
    assert b.ignored == 2


def test_notes_after_quantity():
    b = paste(
        "1:00 Marine    follow up, Factory\n1:10 Marine, Supply   Depot x2    then, Barracks\n1:15 2x Barracks    notes, Refinery"
    )[0]
    assert [c.label for c in b.visible] == ["Supply Depot"] * 2 + ["Barracks"] * 2
