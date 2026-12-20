"""Cross-surface invariants for the order, the player, and the saved snapshot."""

import sqlite3
from itertools import pairwise

import pytest
from PySide6.QtCore import QRect, Qt
from test_browsing_ui import opened
from test_engagements import push, split_raid
from test_replay_archive import ORIGIN, RAW, snapshot
from test_ticket_browser import selected

from companion import service as practice
from companion.browsing import extract, index, match_data, opening_ticket
from companion.browsing.archive import CARDS, PAIR
from companion.browsing.benchmarks import benchmark, short_title
from companion.browsing.engagements.evidence import Opener, Selection
from companion.browsing.openings import LOCAL
from companion.browsing.plan_card import PlanItem
from companion.browsing.store import BrowseStore
from companion.browsing.tickets import Deck, Filters
from companion.play.roster import ReadOnlyTickets
from companion.play.session import Opening


def changed(rec, **updates):
    return rec.model_copy(update={"card": rec.card.model_copy(update=updates)})


def drop():
    return Opener(
        role="Drop",
        order=Selection(
            frame=5000,
            index=80,
            ready=4300,
            ability="UnloadTargetMedivac",
            xy=(91, 3),
            members=(("Widow Mine", (800, 801)), ("Medivac", (802,))),
        ),
        load_method="Load target",
        load_frame=4555,
    )


def pair(role="Defense"):
    a, b = extract.extract(push(), ORIGIN)
    evidence = a.card.engagement.model_copy(
        update={
            "role": role,
            "bases": 2,
            "workers": 38,
            "opener": drop(),
            "workers_lost": 16,
            "workers_before": 42,
            "income_before": 2155,
            "income_low": 27,
        }
    )
    return changed(a, engagement=evidence), b


def test_same_player_order_is_used_for_the_plan_play_and_discover(tmp_path):
    store = BrowseStore(tmp_path)
    a, b = pair()
    store.publish([(ORIGIN, LOCAL, "", (a, b))], index.REVISION)
    deck = Deck.read(store, None, {}, saved=False)
    assert not deck.search(Filters(query="Mine drop"), replays=False).matches
    choice = deck.search(
        Filters(include_defenses=True, opener="Drop", query="Mine drop"), replays=False
    )
    assert [r.key for r in choice.rows] == [a.card.id]
    first = choice.rows[0]
    assert "First order" in first.description and "Opener · Drop" in first.description
    assert "Defense" in first.description and "2 bases" in first.description
    assert not store.page("Terran").matches
    assert store.page("Terran", include_defenses=True, tag=a.card.badge).rows == [a.card]
    point = benchmark(first.card)
    assert point == PlanItem.from_card(a.card).point == Opening.shared(a.card).point
    assert point.frame == 7056 and point.counts == (("Marine", 7), ("Medivac", 1))
    assert short_title(a.card).endswith("Mine drop")
    assert b.card.matchup == "PvT" and b.card.player == a.card.opponent


def test_same_players_can_switch_races_between_replays(tmp_path):
    store = BrowseStore(tmp_path)
    other = "b" * 64
    terran = extract.extract(push(), ORIGIN)
    zerg = extract.extract(push("Zerg", "Zergling", "Overseer"), other)
    store.publish([(ORIGIN, LOCAL, "", terran), (other, LOCAL, "", zerg)], index.REVISION)
    deck = Deck.read(store, None, {}, saved=False)
    assert terran[0].card.player == zerg[0].card.player
    for race, pair, unit in (("Terran", terran, "Marine"), ("Zerg", zerg, "Zergling")):
        actor = pair[0].card
        query = Filters(query=f"{actor.opponent} vs {actor.player}", race=race)
        rows = deck.search(query, replays=False).rows
        assert [r.key for r in rows] == [actor.id]
        assert rows[0].card.player == actor.player
        assert benchmark(rows[0].card).counts[0] == (unit, 7)


def test_interrupted_is_accessible_only_through_the_pair_or_a_deliberate_save(tmp_path):
    store = BrowseStore(tmp_path)
    a, b = pair("Interrupted")
    store.publish([(ORIGIN, LOCAL, "", (a, b))], index.REVISION)
    deck = Deck.read(store, None, {}, saved=False)
    assert [item.key for item in deck.openings] == [b.card.id]
    assert deck.replays[0].sides == (a.card, b.card) == tuple(r.card for r in store.pair(ORIGIN))
    assert store.load(a.card.id) == a
    assert store.counts() == {"Protoss": 1} and not store.events("Terran")
    assert not store.page("Terran").total
    roster = ReadOnlyTickets(store).read()
    _, human, bot, games = roster.merged({}, {}, {}, {}, False)
    assert [s.identity for s in games[ORIGIN].sides] == [a.card.id, b.card.id]
    assert set(human) == set(bot) == {b.card.id}
    store.save(a.card.id)
    assert store.library("Terran") == [a.card]
    saved = ReadOnlyTickets(store).read()
    assert a.card.id in saved.saved
    assert a.card.id in saved.merged({}, {}, {}, {}, False)[1]


def test_upgrade_revisits_dropped_replay_once_without_touching_edits(tmp_path, monkeypatch):
    folder = tmp_path / "profile"
    path = tmp_path / "outside.SC2Replay"
    path.write_bytes(RAW)
    g = push()
    calls = []

    def load(*a, **kw):
        calls.append(True)
        return g

    monkeypatch.setattr(extract, "decode_replay", load)
    pair = extract.extract(g, ORIGIN)
    a, b = pair
    store = BrowseStore(folder)
    store.publish(
        [(ORIGIN, LOCAL, "", (changed(a, engagement=None), b))],
        5,
        sources=[index.source_hint(ORIGIN, path)],
    )
    key = a.card.id
    store.save(key)
    store.edit(key, name="My practice · Alpha", favorite=True)
    with store.connect() as db:
        db.execute("UPDATE sides SET card=json_remove(card,'$.engagement')")
        db.execute("UPDATE saved SET card=json_remove(card,'$.engagement','$.frames','$.renamed')")
        db.execute("PRAGMA user_version=5")
    migrated = BrowseStore(folder)
    assert key in {c.id for c in migrated.pending_saved()}
    batches = []
    assert index.scan(migrated, folder, published=batches.append).added == 2
    assert batches == [(a.card, b.card)]
    assert index.scan(migrated, folder).added == 0 and len(calls) == 1
    assert not migrated.pending_saved()
    assert migrated.pair(ORIGIN) == pair
    saved = migrated.load(key, saved=True)
    assert saved.card.engagement == a.card.engagement and saved.steps == a.steps
    assert saved.card.frames == a.card.frames
    assert saved.card.renamed
    assert saved.card.favorite and short_title(saved.card) == "My practice · Alpha"
    (backup,) = (folder / "backups").glob("races-v5-*.sqlite")
    with sqlite3.connect(backup) as previous:
        assert previous.execute("PRAGMA user_version").fetchone() == (5,)
        assert previous.execute(
            "SELECT json_extract(card,'$.engagement') FROM saved"
        ).fetchone() == (None,)


def test_archive_rechecks_by_player_keeps_snapshot_and_survives_missing_sources(
    service, monkeypatch
):
    g = push()
    calls = []

    def load(*a, **kw):
        calls.append(True)
        return g

    monkeypatch.setattr(extract, "decode_replay", load)
    pair = extract.extract(g, ORIGIN)
    saved = tuple(changed(rec, engagement=None) for rec in pair)
    data = snapshot(g, pair)
    archive = service.replays
    archive.save(saved, RAW, data)
    assert archive.load(ORIGIN) == pair
    with archive.connect() as db:
        db.execute(
            "UPDATE saved_replays SET cards=?,recordings=?",
            (CARDS.dump_json(tuple(r.card for r in saved)), PAIR.dump_json(saved)),
        )
        db.execute("PRAGMA user_version=13")
    store = BrowseStore(service.folder)
    store.save(pair[0].card.id, recording=saved[0])
    with store.connect() as db:
        db.execute("PRAGMA user_version=5")
    calls.clear()
    reopened = practice.Service(service.folder / "library.sqlite")
    try:
        assert not calls
        store = BrowseStore(service.folder)
        deck = Deck.read(store, reopened.replays, {}, saved=True)
        assert deck.openings[0].card.engagement == pair[0].card.engagement
        assert deck.replays[0].sides == tuple(r.card for r in pair)
        assert reopened.replays.load(ORIGIN) == pair
        assert reopened.replays.original(ORIGIN) == RAW
        assert reopened.replays.snapshot(ORIGIN) == data
        assert len(calls) == 1
        assert list((service.folder / "backups").glob("library-v13-*.sqlite"))
    finally:
        reopened.engine.dispose()


@pytest.mark.parametrize("width,scale", [(264, 1), (374, 1), (305, 1.2), (720, 1.8)])
def test_ticket_geometry_keeps_every_count_below_the_clock(app, width, scale):
    a, _ = pair()
    layout = opening_ticket.layout(a.card, width, scale)
    top = layout.height - 87
    assert layout.opener_icons.bottom() < top and layout.opener_label.bottom() < top
    assert not layout.opener_icons.intersects(layout.opener_label)
    for count in range(1, 11):
        area = QRect(16, top + 29, layout.width - 32, 50)
        boxes = list(opening_ticket.group_boxes(area, count, 50))
        assert len(boxes) == count
        assert all(area.contains(r) and r.top() > top + 26 for r in boxes)
        assert abs(boxes[0].left() - (layout.width - 1 - boxes[-1].right())) <= 1
        assert all(left.right() < right.left() for left, right in pairwise(boxes))


def test_opening_after_cutoff_seeks_to_exact_loop_in_full_replay(
    app, service, monkeypatch, tmp_path
):
    g = push(at=11500)
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **kw: g)
    monkeypatch.setattr(extract, "decode_replay", lambda *a, **kw: g)
    p = tmp_path / "late.SC2Replay"
    p.write_bytes(RAW)
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.import_build(str(p))
        view = selected(app, window, False, ORIGIN)
        view.details.comparison.axis.setValue(345)
        view.details.comparison.cards[0].click()
        selected(app, window, False, ORIGIN + ":2")
        preview = view.details.preview
        assert preview.goal.frame == 11500 > preview.track.maximum()
        assert "in replay" in preview.target.text()
        assert view.side.list.currentItem().data(Qt.ItemDataRole.UserRole).key == ORIGIN + ":2"
        preview.target.click()
        selected(app, window, False, ORIGIN)
        assert view.details.comparison.axis.value() == 11500


def test_incremental_orders_match_player_slots_and_keep_the_existing_ticket(tmp_path):
    a, b = pair("Interrupted")
    old = changed(a, engagement=None, player="Prior alias")
    store = BrowseStore(tmp_path)
    store.publish([(ORIGIN, LOCAL, "", (old, b))], 5)
    deck = Deck.read(store, None, {}, saved=False)
    assert not deck.apply_orders((changed(a, matchup="ZvP").card, b.card))
    updated = deck.apply_orders((b.card, a.card))
    assert set(updated) == {ORIGIN, a.card.id}
    assert [t.key for t in deck.openings] == [b.card.id]
    first, second = deck.replays[0].sides
    assert first.interrupted and first.player == "Prior alias" and second == b.card
    assert not deck.apply_orders((a.card, b.card))


@pytest.mark.parametrize("replays", [True, False])
def test_opening_before_background_scan_reaches_it_updates_the_visible_row(
    app, service, monkeypatch, tmp_path, replays
):
    g = push()
    monkeypatch.setattr(match_data, "decode_replay", lambda *a, **kw: g)
    original = tmp_path / "outside.SC2Replay"
    original.write_bytes(RAW)
    a, b = extract.extract(g, ORIGIN)
    store = BrowseStore(service.folder)
    store.publish(
        [(ORIGIN, LOCAL, "", (changed(a, engagement=None), b))],
        5,
        sources=[index.source_hint(ORIGIN, original)],
    )
    key = ORIGIN if replays else a.card.id
    with opened(app, service) as window:
        window.scan_replays = False
        window.guide.enable(False)
        window.show_tickets(False, replays=replays, key=key)
        view = selected(app, window, False, key)
        row = view.side.list.currentItem()
        assert row.data(Qt.ItemDataRole.UserRole) == view.selected == view.details.item
        assert view.selected.card.engagement == a.card.engagement
        assert "First order" in row.toolTip() and "First order" in row.data(
            Qt.ItemDataRole.AccessibleTextRole
        )
        assert not store.pair(ORIGIN)[0].card.engagement


@pytest.mark.parametrize("role", ["Defense", "Interrupted"])
def test_order_evidence_keeps_all_stages_readable_on_short_displays(app, role):
    from PySide6.QtWidgets import QLabel, QScrollArea, QWidget

    from companion.browsing.details import OrderEvidence

    root = QWidget()
    rec, _ = pair(role)
    dialog = OrderEvidence(root, rec)
    try:
        dialog.resize(495, 322)
        dialog.show()
        app.processEvents()
        scroll = dialog.findChild(QScrollArea)
        assert scroll.verticalScrollBar().maximum() > 0
        assert scroll.horizontalScrollBar().maximum() == 0
        labels = [v.text() for v in dialog.findChildren(QLabel)]
        text = "\n".join(labels)
        for stage in (
            "Opener · Drop",
            "First order",
            "Chosen order",
            "Economy at the order",
            "Contact and losses",
            "Build label",
        ):
            assert stage in text
        assert ("16 of 42 workers lost" in text) == (role == "Interrupted")
    finally:
        dialog.close()
        root.deleteLater()


@pytest.mark.parametrize(
    "width,scale,total,expected",
    [
        (644, 1.75, 35, "35 selected  ·  4:56"),
        (366, 1, 120, "120 selected  ·  4:56"),
        (170, 1.2, 120, "4:56"),
    ],
)
def test_paired_ticket_keeps_the_complete_order_time(app, width, scale, total, expected):
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    from companion.browsing import ticket_art
    from companion.browsing.icons import BrowseArt
    from companion.timeline import Pack

    rec, _ = extract.extract(push("Zerg", "Zergling", "Overseer", at=6645), ORIGIN)
    e = rec.card.engagement
    order = e.order.model_copy(update={"members": (("Zergling", tuple(range(600, 600 + total))),)})
    card = changed(rec, engagement=e.model_copy(update={"order": order})).card
    clocks = []

    class Painter(QPainter):
        def setFont(self, font):
            # Keep fractional glyph widths even on the offscreen test platform.
            font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
            super().setFont(font)

        def drawText(self, rect, flags, text):
            if self.pen().color() == QColor(ticket_art.GOLD):
                clocks.append(text)
            super().drawText(rect, flags, text)

    image = QImage(width, round(81 * scale), QImage.Format.Format_ARGB32_Premultiplied)
    with Painter(image) as p:
        ticket_art.draw_group(p, image.rect(), card, BrowseArt(Pack(""), "Zerg"), scale)
    assert clocks == [expected]


@pytest.mark.parametrize("width", [234, 343, 590])
def test_paired_ticket_paints_every_opener_and_army_type(app, monkeypatch, width):
    from PySide6.QtGui import QImage, QPainter

    from companion.browsing import ticket_art

    a, _ = pair()
    e = a.card.engagement
    names = (
        "Marine",
        "Cyclone",
        "Medivac",
        "Widow Mine",
        "Raven",
        "Hellion",
        "Liberator",
        "Marauder",
        "Siege Tank",
        "Ghost",
    )
    selection = e.order.model_copy(
        update={"members": tuple((n, (100 + i,)) for i, n in enumerate(names))}
    )
    early = e.opener.order.model_copy(update={"members": selection.members[:6]})
    rec = changed(
        a,
        engagement=e.model_copy(
            update={"order": selection, "opener": e.opener.model_copy(update={"order": early})}
        ),
    )
    painted = []
    bounds = QRect(0, 0, width, 74)

    def icon(p, art, rect, name, n):
        assert bounds.contains(rect)
        painted.append((name, n, rect))

    monkeypatch.setattr(opening_ticket, "paint_icon", icon)
    img = QImage(width, 74, QImage.Format.Format_ARGB32_Premultiplied)
    with QPainter(img) as p:
        ticket_art.draw_group(p, bounds, rec.card, None, 1)
    assert [(k, n) for k, n, _ in painted] == list(early.counts + selection.counts)
    assert all(not a[2].intersects(b[2]) for i, a in enumerate(painted) for b in painted[i + 1 :])


def split_recording():
    from companion.browsing.engagements.openers import opener

    side, wave = split_raid()
    raid = opener(side, wave)
    order = wave.order.selection().model_copy(
        update={
            "members": (
                ("Marine", tuple(range(100, 114))),
                ("Widow Mine", tuple(range(120, 128))),
                ("Medivac", tuple(range(130, 135))),
                ("Reaper", (136,)),
            ),
        }
    )
    a, _ = pair("Attack")
    e = a.card.engagement.model_copy(
        update={
            "first": order.frame,
            "first_complete": order.frame,
            "first_counts": order.counts,
            "complete_counts": order.counts,
            "order": order,
            "opener": raid,
            "first_loss": 8200,
            "selected_loss": 8250,
            "involved_loss": 8200,
        }
    )
    return changed(a, engagement=e, frames=9000)


@pytest.mark.parametrize("width", [220, 360, 660])
def test_split_drop_is_one_opener_on_the_opening_and_replay_tickets(app, monkeypatch, width):
    from PySide6.QtGui import QImage, QPainter

    from companion.browsing import ticket_art

    rec = split_recording()
    order = rec.card.engagement.order
    painted = []

    def icon(p, art, rect, name, n):
        assert rect.isValid()
        painted.append((name, n))

    monkeypatch.setattr(opening_ticket, "paint_icon", icon)
    height = opening_ticket.layout(rec.card, width, 1).height
    img = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    expected = [("Widow Mine", 7), ("Medivac", 2), *order.counts]
    with QPainter(img) as p:
        ticket_art.draw_group(p, QRect(0, 0, width, 74), rec.card, None, 1)
        assert painted == expected
        painted.clear()
        opening_ticket.draw(p, img.rect(), rec.card, None, 1)
        assert painted == expected


def test_a_narrow_timeline_keeps_the_two_drops_together_and_restores_full_context(app, tmp_path):
    from companion.browsing.icons import BrowseArt
    from companion.browsing.preview import ReplayPreview
    from companion.timeline import Pack
    from companion.widgets import desktop_style

    preview = ReplayPreview(tmp_path, "split-preview")
    preview.setStyleSheet(desktop_style(100))
    preview.show()
    try:
        rec = split_recording()
        preview.load(rec, BrowseArt(Pack(""), "Terran"))
        label = preview.context
        full = label.toolTip()
        assert full.startswith("Drops 5:08 and 5:25") and "First loss" in full
        partial = False
        for width in (1600, 1150, 990, 850, 740, 670, 485, 1600):
            preview.resize(width, 700)
            app.processEvents()
            assert label.toolTip() == full
            if label.isVisible():
                assert label.text().startswith("Drops 5:08 and 5:25")
                assert full.startswith(label.text())
                assert label.fitted()[1] == label.text()
                partial |= label.text() != full
        assert partial and label.text() == full
        preview.load(pair()[0], BrowseArt(Pack(""), "Terran"))
        assert "Drops" not in label.toolTip() and "Opener" in label.toolTip()
    finally:
        preview.close()
        preview.deleteLater()
