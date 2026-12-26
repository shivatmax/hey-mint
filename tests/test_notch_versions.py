# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Versions of the whole notch: saving, going back, the ready ones, resetting, and their pane in "Customize your notch"."""
import copy
import datetime as dt
import json
import threading
import types

import AppKit
import pytest

from mint import widgets
from mint.core import prefs
from mint.ui import notch_board, notch_studio, notch_versions
from mint.widgets import boards, home, moments, versions


@pytest.fixture(autouse=True)
def quiet_mac(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    for module in (notch_board, notch_studio):
        monkeypatch.setattr(module.AppHelper, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(module.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(notch_studio.AppKit, "NSBeep", lambda: None)
    clock = iter(range(1_700_000_000, 1_800_000_000, 60))
    monkeypatch.setattr(versions, "time", types.SimpleNamespace(time=lambda: float(next(clock))))
    prefs.set("notch_mode", True)


@pytest.fixture
def studio():
    one = notch_studio.Studio()
    one._build()
    one.refresh()
    yield one
    one.closed()


def _change():
    """Something of the user's in all three parts."""
    now = versions.now()
    versions.put({**now, "home": {**now["home"], "side": "battery"}, "boards": boards.add_board(now["boards"], {"name": "Mine", "items": []})[0],
                  "moments": moments.without(now["moments"], "web")})


def _answer(studio, words, do=True):
    """Type in the box that asks for a name, and press its button."""
    asking = studio.asking
    asking.field.setStringValue_(words)
    if asking.field.currentEditor() is not None:
        asking.field.currentEditor().setString_(words)
    asking.end(do)


def _look(key):
    return next(look for look in versions.looks() if look["key"] == key)


def _menu(rows):
    return {row[0].strip(): row[1] for row in rows if row is not None}


# --- an arrangement -------------------------------------------------------------------------------------------------------------------

def test_a_version_brings_everything_back():
    first = versions.now()
    ident = versions.save(first, "  My   first ")
    _change()
    changed = versions.now()
    assert not versions.same(first, changed)
    one = versions.get(ident)
    assert one["name"] == "My first" and not one["last"]
    versions.put(one)
    assert versions.now() == first and versions.same(first, versions.now())
    versions.put(changed)
    assert versions.now() == changed


def test_putting_the_same_writes_nothing():
    _change()
    told = []
    prefs.on_change(lambda key, value=None: told.append(key))
    versions.put(versions.now())
    assert told == []


def test_same_does_not_look_at_ids():
    now = versions.now()
    other = {**now, "boards": [{**versions.anew(b), "id": f"x{n}"} for n, b in enumerate(now["boards"])]}
    assert versions.same(now, other)
    assert not versions.same(now, {**now, "home": {**now["home"], "buttons": now["home"]["buttons"][:-1]}})


def test_names_are_given_and_there_is_a_most():
    made = [versions.save(versions.now()) for _ in range(versions.MOST)]
    assert all(made) and len(set(made)) == versions.MOST and versions.full()
    assert versions.save(versions.now(), "One more") == ""
    assert [v["name"] for v in versions.every()] == [*(f"My notch {n}" for n in range(versions.MOST, 1, -1)), "My notch"]    # (the newest first)
    versions.put_back(made[0], None)
    assert not versions.full() and versions.save(versions.now()) and "My notch" in [v["name"] for v in versions.every()]


def test_what_is_replaced_is_kept_by_itself_three_times_and_only_when_it_is_nowhere_else():
    assert versions.keep_last(versions.now()) == ""                    # it is Mint's own look
    for n in range(5):
        _, ident = boards.add_board(boards.all_boards())
        boards.save(boards.add_board(boards.all_boards())[0])
        assert versions.keep_last(versions.now())
        assert versions.keep_last(versions.now()) == ""                # it is there already
    kept = versions.every()
    assert len(kept) == versions.MOST_LAST and all(v["last"] for v in kept)
    assert [len(v["boards"]) for v in kept] == [6, 5, 4]
    for _ in range(versions.MOST):
        versions.save(versions.now())
    assert versions.full() and len(versions.every()) == versions.MOST + versions.MOST_LAST and [v["last"] for v in versions.every()][-3:] == [True] * 3


@pytest.mark.parametrize("stored", [None, 3, {"a": 1}, [None, 3, "x", {}, {"id": 4}, {"id": "a b"}]])
def test_whatever_was_stored_there_are_no_broken_versions(stored):
    prefs.set(versions.PREF, stored)
    assert versions.every() == [] and not versions.is_saved(versions.now())


def test_a_damaged_version_is_made_whole():
    prefs.set(versions.PREF, [{"id": "v1", "name": 7, "at": True, "home": [], "boards": "x", "moments": 3}, {"id": "v1", "name": "Twice"}])
    one, = versions.every()
    assert one["name"] == "Version" and one["at"] == 0.0 and versions.same(one, versions.usual())
    versions.put(one)
    assert versions.same(versions.now(), versions.usual())


def test_a_widget_of_an_app_that_is_gone_stays_in_its_version():
    now = versions.now()
    board = {**now["boards"][0], "items": [{"id": "w1", "w": "some-app.widget", "size": "1x1", "set": {"a": "b"}}]}
    ident = versions.save({**now, "boards": [board]})
    assert versions.get(ident)["boards"][0]["items"][0]["w"] == "some-app.widget"


def test_groups_that_are_as_they_came_are_not_written_down():
    ident = versions.save(versions.now())
    assert "moments" not in prefs.get(versions.PREF)[0] and versions.get(ident)["moments"] == moments.ready()
    _change()
    versions.save(versions.now())
    assert ["moments" in v for v in prefs.get(versions.PREF)] == [False, True]
    assert len(json.dumps(prefs.get(versions.PREF)[0])) < 2500


def test_the_ready_looks_are_whole():
    looks = versions.looks()
    assert len(looks) >= 5 and looks[0]["key"] == versions.FIRST and versions.same(looks[0], versions.usual())
    known = {b["key"] for b in boards.ready()}
    for look in looks:
        raw = json.loads((versions.FOLDER / f"{look['key']}.json").read_text(encoding="utf-8"))
        assert set(raw["boards"]) <= known and len(look["boards"]) == len(raw["boards"]) and look["about"]
        assert [(i["w"], i["size"]) for i in raw.get("items", [])] in ([], [(i["w"], i["size"]) for i in look["home"]["items"]])
        assert all(widgets.get(i["w"]) is not None for i in look["home"]["items"])
        assert look["home"]["side"] == raw.get("side", "calendar") and (not raw.get("buttons") or raw["buttons"] == look["home"]["buttons"])
    assert not any(versions.same(a, b) for n, a in enumerate(looks) for b in looks[n + 1:])


def test_a_look_becomes_the_users_own():
    for look in versions.looks():
        first, second = versions.fresh(look), versions.fresh(look)
        assert versions.same(look, first)
        assert len({b["id"] for b in first["boards"]}) == len(first["boards"])
        assert not {b["id"] for b in first["boards"]} & {b["id"] for b in second["boards"]}          # (what a counter counts stays apart)


# --- in the window -------------------------------------------------------------------------------------------------------------------------

def test_using_a_look_keeps_what_was_and_undo_brings_it_back(studio):
    _change()
    before = versions.now()
    studio.show_versions(True)
    look = _look("calm")
    studio.versions.cards[look["key"]].press()
    assert versions.same(versions.now(), look) and studio.versions.cards[look["key"]].on
    kept, = versions.every()
    assert kept["last"] and versions.same(kept, before)
    studio.versions.cards[look["key"]].press()                          # it is like that already
    assert len(versions.every()) == 1 and len(studio.past) == 1
    studio.undo()
    assert versions.now() == before
    studio.undo(again=True)
    assert versions.same(versions.now(), look)


def test_saving_naming_replacing_and_deleting_can_be_taken_back(studio):
    studio.show_versions(True)
    pane = studio.versions
    pane.cards["save"].press()
    assert versions.every() == [] and studio.asking.words() == "My notch"
    _answer(studio, "First")
    one, = versions.every()
    assert one["name"] == "First" and one["id"] in pane.cards
    studio.rename_version(one["id"])
    assert studio.asking.words() == "First"
    _answer(studio, "  For   work ")
    one, = versions.every()
    assert one["name"] == "For work" and studio.asking is None
    _change()
    pane._replace(one["id"])
    assert versions.same(versions.get(one["id"]), versions.now()) and versions.get(one["id"])["name"] == "For work"
    studio.undo()
    assert versions.same(versions.get(one["id"]), one)
    pane._delete(one["id"])
    assert versions.every() == [] and one["id"] not in pane.cards
    studio.undo()
    assert versions.every()[0]["name"] == "For work"
    studio.undo()
    assert versions.every()[0]["name"] == "First"
    studio.undo()
    assert versions.every() == []
    for _ in range(4):
        studio.undo(again=True)
    assert versions.every() == []                                       # (saved, named, replaced and deleted again)


def test_without_a_name_the_box_stays(studio):
    studio.save()
    asking = studio.asking
    _answer(studio, "   ")
    asking.typed()
    assert studio.asking is asking and not asking.ok.isEnabled() and versions.every() == []
    _answer(studio, "Mine")
    assert studio.asking is None and asking.shade.superview() is None and versions.every()[0]["name"] == "Mine"


def test_one_kept_by_itself_can_stay(studio):
    _change()
    studio.show_versions(True)
    studio.use(versions.fresh(versions.looks()[0]), "Mint’s own")
    one, = versions.every()
    studio.versions._keep(one["id"])
    assert not versions.get(one["id"])["last"] and studio.asking.words() == one["name"]


def test_when_there_are_as_many_as_can_be_nothing_more_is_saved(studio):
    for _ in range(versions.MOST):
        versions.save(versions.now())
    studio.show_versions(True)
    assert studio.versions.cards["save"].press is None


def test_a_version_saved_elsewhere_shows(studio):
    studio.show_versions(True)
    ident = versions.save(versions.now(), "From elsewhere")
    studio.from_outside()
    assert ident in studio.versions.cards


def test_the_versions_come_and_go_without_leaving_anything(studio):
    before = len(studio.low.subviews())
    for _ in range(3):
        studio.show_versions(True)
        assert studio.gallery.isHidden() and len(studio.low.subviews()) == before + 1
        studio.show_versions(False)
        assert not studio.gallery.isHidden() and studio.versions is None and len(studio.low.subviews()) == before


def test_picking_a_widget_while_the_versions_show_is_fine(studio):
    studio.show_versions(True)
    studio.select(studio.now["items"][0]["id"])
    studio.pick(home.ID)
    studio.take_off("w1")
    studio.show_versions(False)


# --- resetting --------------------------------------------------------------------------------------------------------------------------------

def test_resetting_home_leaves_the_rest(studio):
    _change()
    before = versions.now()
    studio.pick(home.ID)
    _menu(studio.reset_rows())["Reset Home"]()
    now = versions.now()
    assert now["home"] == versions.usual()["home"] and now["boards"] == before["boards"] and now["moments"] == before["moments"]
    assert versions.every()[0]["last"] and studio.at_home
    studio.undo()
    assert versions.now() == before


def test_resetting_what_is_as_it_came_does_nothing(studio):
    studio.pick(home.ID)
    for what in ("home", "groups", "all"):
        studio.reset(what)
    assert versions.every() == [] and studio.past == []


def test_nothing_kept_is_lost_when_there_is_nothing_to_reset(studio):
    for _ in range(versions.MOST_LAST):
        boards.save(boards.add_board(boards.all_boards())[0])
        versions.keep_last(versions.now())
    boards.save(boards.add_board(boards.all_boards())[0])
    kept = versions.every()
    studio.pick(home.ID)
    studio.reset("home")
    assert versions.every() == kept


def test_a_board_becomes_a_ready_one_and_keeps_a_name_of_the_users(studio):
    first = studio.now
    ready = next(b for b in boards.ready() if b["name"] != first["name"])
    _menu(studio.reset_rows())[ready["name"]]()
    assert studio.now["id"] == first["id"] and studio.now["name"] == ready["name"]
    assert [(i["w"], i["size"]) for i in studio.now["items"]] == [(i["w"], i["size"]) for i in ready["items"]]
    studio.rename(first["id"], "Mine")
    studio.reset("board", boards.FIRST)
    assert studio.now["name"] == "Mine" and not {i["id"] for i in studio.now["items"]} & {"w1", "w2", "w3"}
    assert [i["w"] for i in studio.now["items"]] == [i["w"] for i in boards.ready_board(boards.FIRST)["items"]]


def test_a_group_and_all_groups(studio):
    now = moments.every()
    music = next(m for m in now if m["id"] == "music")
    coding = next(m for m in now if m["id"] == "coding")
    moved = moments.with_one(now, {**coding, "apps": [*coding["apps"], music["apps"][0]], "name": "Work"})
    moments.save(moments.with_one(moved, {**next(m for m in moved if m["id"] == "chat"), "on": False}))
    studio.pick("coding")
    studio.reset("group")
    every = {m["id"]: m for m in moments.every()}
    assert every["coding"] == coding and not every["chat"]["on"]
    _menu(studio.reset_rows())["Reset all groups of apps"]()
    assert moments.every() == moments.ready() and prefs.get(moments.PREF) == []


def test_a_group_of_the_users_own_has_nothing_to_go_back_to(studio):
    studio.pick("music")
    studio.new_group()
    assert _menu(studio.reset_rows())["Reset “New group”"] is None


def test_everything_as_it_came(studio):
    _change()
    before = copy.deepcopy(versions.now())
    _menu(studio.reset_rows())["Reset everything"]()
    assert versions.same(versions.now(), versions.usual()) and versions.same(versions.every()[0], before)
    versions.put(versions.every()[0])
    assert versions.now() == before


# --- words ----------------------------------------------------------------------------------------------------------------------------------------

def test_when_it_was():
    now = dt.datetime(2026, 12, 26, 9, 5)
    assert notch_versions.when(dt.datetime(2026, 12, 26, 8, 3).timestamp(), now) == "Today 8:03"
    assert notch_versions.when(dt.datetime(2026, 12, 25, 23, 59).timestamp(), now) == "Yesterday 23:59"
    assert notch_versions.when(dt.datetime(2026, 12, 3, 9).timestamp(), now).startswith("3 ")
    assert notch_versions.when(dt.datetime(2025, 12, 3, 9).timestamp(), now).endswith(" 2025") and notch_versions.when(0) == ""


def test_what_it_has():
    three = {"boards": [{"name": n} for n in ("A", "B", "C", "D")], "show": {"boards": True, "apps": True}}
    assert notch_versions.what(three) == "A, B and 2 more" and notch_versions.what({**three, "boards": three["boards"][:1]}) == "A"
    assert notch_versions.what({**three, "show": {"boards": False, "apps": True}}) == "Home only"


def test_every_card_can_be_drawn(studio):
    _change()
    versions.save(versions.now())
    studio.show_versions(True)
    for card in studio.versions.cards.values():
        rep = card.bitmapImageRepForCachingDisplayInRect_(card.bounds())
        card.cacheDisplayInRect_toBitmapImageRep_(card.bounds(), rep)
        assert rep.pixelsWide() > 0 and isinstance(rep, AppKit.NSBitmapImageRep)


# --- found in review ---------------------------------------------------------------------------------------------------------------------------------

def test_closing_with_the_versions_open_and_opening_again(studio):
    studio.show_versions(True)
    studio.versions.cards["save"].press()
    studio.asking.field.setStringValue_("Half typed")
    studio.closed()
    assert versions.every() == [] and studio.versions is None and studio.asking is None      # (closing isn't saving)
    studio._build()
    studio.refresh()
    assert not studio.gallery.isHidden()
    studio.show_versions(True)
    assert studio.versions is not None and studio.gallery.isHidden() and studio.versions.view.superview() is studio.low


def _three_kept(studio):
    for _ in range(versions.MOST_LAST):
        boards.save(boards.add_board(boards.all_boards())[0])
        versions.keep_last(versions.now())
    boards.save(boards.add_board(boards.all_boards())[0])
    studio.refresh()
    return versions.every()


def test_undo_brings_back_the_kept_one_that_a_switch_pushed_out(studio):
    kept = _three_kept(studio)
    studio.use(versions.fresh(_look("calm")), "Calm")
    assert versions.every() != kept and len(versions.every()) == versions.MOST_LAST
    studio.undo()
    assert versions.every() == kept
    studio.undo(again=True)
    assert versions.every() != kept and versions.same(versions.now(), _look("calm"))


def test_a_deleted_one_comes_back_even_after_a_switch(studio):
    kept = _three_kept(studio)
    studio.show_versions(True)
    studio.versions._delete(kept[-1]["id"])
    studio.use(versions.fresh(_look("calm")), "Calm")
    studio.undo()
    studio.undo()
    assert versions.every() == kept


def test_what_another_mint_wrote_is_left_alone():
    prefs.set(versions.PREF, [{"id": f"v{n}", "name": f"N{n}", "at": n + 1, "colour": "blue"} for n in range(versions.MOST + 2)])
    versions.put_back("v13", {**versions.get("v13"), "name": "Mine"})
    stored = {v["id"]: v for v in prefs.get(versions.PREF)}
    assert len(stored) == versions.MOST + 2 and stored["v13"]["name"] == "Mine" and stored["v0"]["colour"] == "blue"
    assert len(versions.every()) == versions.MOST


def test_a_version_without_groups_has_the_ready_ones():
    prefs.set(versions.PREF, [{"id": "v1", "moments": []}])
    versions.put(versions.get("v1"))
    assert versions.same(versions.now(), versions.get("v1"))


def test_the_menu_of_a_version_opens_beside_it(studio, monkeypatch):
    ident = versions.save(versions.now(), "Old one")
    studio.show_versions(True)
    at = []
    monkeypatch.setattr(studio, "_menu", lambda rows, sender: at.append((_menu(rows), sender)))
    studio.versions.dots[ident].target().fire_(studio.versions.dots[ident])
    (rows, sender), = at
    assert sender.window() is studio.window and {"Use it", "Rename", "Save how it is now here", "Delete"} <= set(rows)


def _key(letter, code):
    return AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
        AppKit.NSEventTypeKeyDown, (0, 0), 0, 0, 0, None, letter, letter, False, code)


def test_the_cards_work_with_the_keyboard(studio):
    studio.show_versions(True)
    look = _look("calm")["key"]
    card = studio.versions.cards[look]
    assert card.canBecomeKeyView() and studio.window.makeFirstResponder_(card)
    card.keyDown_(_key(" ", 49))
    now = studio.versions.cards[look]
    assert now is not card and now.on and studio.window.firstResponder() is now           # (drawn anew, the keyboard is still there)
    assert "in use" in now.accessibilityLabel()


def test_escape_ends_the_name_then_closes_the_versions(studio):
    studio.show_versions(True)
    studio.versions.cards["save"].press()
    studio.window.cancelOperation_(None)
    assert studio.versions is not None and studio.asking is None and versions.every() == []
    studio.catcher.keyDown_(_key("\x1b", 53))                             # (the stage has the keyboard)
    assert studio.versions is None
    studio.show_versions(True)
    studio.versions.cards["save"].keyDown_(_key("\x1b", 53))
    assert studio.versions is None


def test_the_arrows_leave_home_alone_while_the_versions_show(studio):
    studio.pick(home.ID)
    studio.ring = home.now()["buttons"][0]
    before = home.now()["buttons"]
    studio.show_versions(True)
    studio.nudge(1)
    assert home.now()["buttons"] == before


def test_the_tab_key_reaches_the_cards(studio):
    studio.show_versions(True)
    studio.window.recalculateKeyViewLoop()
    seen, view = [], studio.window.contentView()
    while view is not None and not any(view is one for one in seen):
        seen.append(view)
        view = view.nextKeyView()
    assert any(view is studio.versions.cards[versions.FIRST] for view in seen), [type(v).__name__ for v in seen]


# --- Save, and the switches ---------------------------------------------------------------------------------------------------------------------------

def test_save_asks_for_a_name_once_and_then_goes_on_with_that_version(studio):
    assert studio.keep.title() == "Save" and studio.keep.isEnabled()
    studio.keep.target().fire_(studio.keep)
    _answer(studio, "Mine")
    one, = versions.every()
    assert studio.keep.title() == "Saved" and not studio.keep.isEnabled() and versions.in_use()["id"] == one["id"]
    studio.take_off(studio.now["items"][0]["id"])
    assert studio.keep.title() == "Save" and studio.keep.isEnabled() and "“Mine”" in str(studio.hint.stringValue())
    studio.keep.target().fire_(studio.keep)
    assert studio.asking is None and studio.keep.title() == "Saved"
    kept, = versions.every()
    assert kept["id"] == one["id"] and versions.same(kept, versions.now()) and not versions.same(kept, one)
    studio.undo()
    assert versions.same(versions.every()[0], one) and studio.keep.title() == "Save"
    studio.undo()
    assert versions.same(versions.now(), one) and studio.keep.title() == "Saved"


def test_save_goes_on_with_the_version_that_was_picked(studio):
    first = versions.save(versions.now(), "First")
    boards.save(boards.add_board(boards.all_boards())[0])
    second = versions.save(versions.now(), "Second")
    studio.refresh()
    studio.use(versions.get(first), "First")
    assert versions.in_use()["id"] == first
    studio.take_off(studio.now["items"][0]["id"])
    studio.save()
    assert versions.same(versions.get(first), versions.now()) and not versions.same(versions.get(second), versions.now())
    studio.undo()
    studio.undo()
    studio.undo()
    assert versions.in_use()["id"] == second and versions.same(versions.now(), versions.get(second))


def test_after_a_ready_one_save_asks_again(studio):
    ident = versions.save(versions.now(), "Mine")
    before = versions.get(ident)
    studio.use(versions.fresh(_look("calm")), "Calm")
    studio.save()
    assert studio.asking is not None
    _answer(studio, "Quiet")
    assert versions.get(ident) == before and [v["name"] for v in versions.every()] == ["Quiet", "Mine"]


def test_saving_into_one_from_its_menu_goes_on_with_it(studio):
    ident = versions.save(versions.now(), "Mine")
    versions.save({**versions.now(), "show": {"boards": False, "apps": True}}, "Other")
    studio.show_versions(True)
    studio.versions._replace(ident)
    assert versions.in_use()["id"] == ident


def test_with_as_many_as_can_be_save_says_so(studio):
    for n in range(versions.MOST):
        versions.save({**versions.now(), "show": {"boards": False, "apps": n % 2 == 0}})
    prefs.set(versions.ON, "")
    studio.save()
    assert studio.asking is None and studio.versions is not None and "most" in str(studio.hint.stringValue())


@pytest.mark.parametrize("on, key", [("everyday", "boards"), ("coding", "apps")])
def test_a_part_is_switched_off_and_on_in_the_window(studio, on, key):
    prefs.set(moments.FOLLOW, True)
    studio.pick(on if key == "apps" else boards.current()["id"])
    before = versions.now()
    studio.power.setState_(0)
    studio.power.target().fire_(studio.power)
    assert prefs.get(versions.SHOW[key]) is False and studio.off and studio.gallery.isHidden() and not studio.nothing.isHidden()
    assert studio.side.isHidden() and studio.dots is None and studio.sizes.isHidden() and "off" in str(studio.hint.stringValue())
    x, y, w, h = studio.box(studio.now["items"][0]["id"])
    studio.down(x + 3, y + 3)                                           # (its × is there, but not now)
    studio.up(x + 3, y + 3)
    assert studio.held is None and studio.picked == "" and versions.now() == {**before, "show": {**before["show"], key: False}}
    button = next(v for v in studio.nothing.subviews() if isinstance(v, AppKit.NSButton))
    button.target().fire_(button)
    assert versions.now() == before and not studio.gallery.isHidden() and studio.nothing.isHidden() and studio.power.state() == 1
    studio.undo()
    assert studio.off
    studio.undo()
    assert not studio.off and versions.now() == before


def test_the_gallery_is_as_wide_as_there_is_room(studio):
    prefs.set(moments.FOLLOW, True)
    wide = studio.gallery.frame().size.width
    studio.pick("coding")
    narrow = studio.gallery.frame().size.width
    studio.switch(False)
    studio.pick(boards.current()["id"])
    assert narrow < wide == studio.gallery.frame().size.width
    studio.select(studio.now["items"][0]["id"])                         # (the options come: the kinds make room)
    assert studio.gallery.frame().size.width == narrow
    kinds = studio.kinds.frame()
    assert kinds.origin.x + kinds.size.width <= studio.side.frame().origin.x
    assert kinds.origin.x >= studio.power_words.frame().origin.x + studio.power_words.attributedStringValue().size().width


def test_just_home_is_the_plain_notch_and_undo_brings_the_rest_back(studio):
    prefs.set(moments.FOLLOW, True)
    studio.refresh()
    before, board = versions.now(), studio.on
    studio.use(versions.fresh(_look("just_home")), "Just Home")
    assert not notch_board.available() and prefs.get(moments.FOLLOW) is False and studio.at_home and studio.icons[1].isHidden()
    studio.undo()
    assert versions.now() == before and studio.on == board and notch_board.available() and not studio.icons[1].isHidden()


def test_as_mint_comes_home_has_the_calendar_with_every_app():
    assert home.now()["side"] == "calendar" and moments.now("com.spotify.client") is None and moments.now("com.apple.Terminal") is None
    assert versions.same(versions.now(), versions.usual())


def test_a_version_from_before_the_switches_leaves_them_alone(studio):
    prefs.set(versions.PREF, [{"id": "v1", "name": "Old", "at": 5}])
    assert versions.get("v1")["show"] == {"boards": True, "apps": False} == versions.usual()["show"] == versions.looks()[0]["show"]
    prefs.set(moments.FOLLOW, True)
    _change()
    studio.use(versions.get("v1"), "Old")
    assert prefs.get(moments.FOLLOW) is True


def test_a_click_elsewhere_ends_the_typing_but_not_the_question(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]})
    studio.select("w1")
    field = next(v for v in studio.side.subviews()[0].documentView().subviews() if isinstance(v, AppKit.NSTextField) and v.isEditable())
    studio.window.makeFirstResponder_(field)
    field.currentEditor().setString_("Coffee")
    inside = field.convertPoint_toView_(AppKit.NSMakePoint(5, 5), None)

    def click(at):
        return types.SimpleNamespace(locationInWindow=lambda: at)
    assert not studio.clicked_away(click(inside)) and studio.clicked_away(click(AppKit.NSMakePoint(500, 500)))
    studio.put_in()
    assert studio.now["items"][0]["set"] == {"what": "Coffee"}
    studio.save()
    assert not studio.clicked_away(click(AppKit.NSMakePoint(5, 5)))


def test_return_saves_and_escape_does_not(studio):
    studio.save()
    asking = studio.asking
    assert asking.keeper.control_textView_doCommandBySelector_(asking.field, None, "cancelOperation:")
    assert studio.asking is None and versions.every() == []
    studio.save()
    asking = studio.asking
    assert asking.keeper.control_textView_doCommandBySelector_(asking.field, None, "insertNewline:")
    assert studio.asking is None and versions.every()[0]["name"] == "My notch"
    asking.end(True)                                                    # (twice: once)
    assert len(versions.every()) == 1


def test_of_two_that_are_the_same_save_goes_on_with_the_one_that_was_clicked(studio):
    work, travel = versions.save(versions.now(), "Work"), versions.save(versions.now(), "Travel")
    studio.show_versions(True)
    studio.versions.cards[work].press()
    assert versions.in_use()["id"] == work and studio.versions.cards[work].on and not studio.versions.cards[travel].on
    studio.show_versions(False)
    studio.take_off(studio.now["items"][0]["id"])
    studio.save()
    assert versions.same(versions.get(work), versions.now()) and not versions.same(versions.get(travel), versions.now())


def test_a_ready_one_that_is_the_same_is_not_saved_into_the_users(studio):
    work = versions.save(versions.now(), "Work")
    before = versions.get(work)
    studio.show_versions(True)
    studio.versions.cards[versions.FIRST].press()
    studio.take_off(studio.now["items"][0]["id"])
    studio.save()
    assert studio.asking is not None and versions.get(work) == before


def test_what_became_like_another_version_can_still_be_saved_into_its_own(studio):
    one = versions.save(versions.now(), "One")
    studio.take_off(studio.now["items"][0]["id"])
    versions.save(versions.now(), "Two")
    studio.use(versions.get(one), "One")
    studio.take_off(studio.now["items"][0]["id"])
    assert studio.keep.title() == "Save"
    studio.save()
    assert versions.same(versions.get(one), versions.now()) and studio.keep.title() == "Saved"


def test_undo_leaves_the_other_switch_as_settings_put_it(studio):
    studio.switch(False)
    prefs.set(moments.FOLLOW, True)
    studio.undo()
    assert notch_board.available() and prefs.get(moments.FOLLOW) is True


def test_a_ready_one_leaves_following_the_apps_alone_unless_it_is_about_that(studio):
    prefs.set(moments.FOLLOW, True)
    studio.show_versions(True)
    studio.versions.cards["calm"].press()
    assert prefs.get(moments.FOLLOW) is True and studio.versions.cards["calm"].on
    prefs.set(moments.FOLLOW, False)
    studio.refresh()
    assert studio.versions.cards["calm"].on
    studio.versions.cards["full"].press()
    assert prefs.get(moments.FOLLOW) is True
    studio.versions.cards[versions.FIRST].press()
    assert prefs.get(moments.FOLLOW) is False


def test_what_is_off_can_not_be_changed_with_the_keyboard_or_voiceover_either(studio):
    boards.save(boards.add_board(boards.all_boards())[0])
    boards.pick("b1")
    studio.refresh()
    first = studio.now["items"][0]["id"]
    assert studio.spoken()
    studio.switch(False)
    before = versions.now(), prefs.get(boards.NOW)
    assert studio.spoken() == []
    studio.select(first)
    assert studio.picked == ""
    studio.take_off(first)
    studio.nudge(1)
    studio.turn(1)
    assert (versions.now(), prefs.get(boards.NOW)) == before


def test_the_keyboard_stays_in_the_question(studio):
    studio.show_versions(True)
    studio.take_off(studio.now["items"][0]["id"])
    studio.save()
    asking, seen, view = studio.asking, [], studio.asking.field
    studio.window.displayIfNeeded()
    for _ in range(6):
        view = view.nextKeyView()
        seen.append(view)
    assert all(any(view is one for one in (asking.field, asking.no, asking.ok)) for view in seen) and studio.spoken() == []
    before = versions.now()
    studio.window.makeFirstResponder_(asking.no)
    undo = AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
        AppKit.NSEventTypeKeyDown, (0, 0), AppKit.NSEventModifierFlagCommand, 0, 0, None, "z", "z", False, 6)
    studio.window.performKeyEquivalent_(undo)
    assert versions.now() == before
    asking.end(False)
    studio.window.performKeyEquivalent_(undo)
    assert versions.now() != before and studio.window.autorecalculatesKeyViewLoop()


def test_a_click_on_the_board_that_is_on_leaves_it_on(studio):
    chip = next(v for v in studio.bar.subviews() if isinstance(v, AppKit.NSButton) and str(v.title()) == studio.now["name"])
    chip.setState_(0)                                                   # (what the click itself does)
    chip.target().fire_(chip)
    assert chip.state() == 1 and chip.window() is not None


def test_the_ready_ones_follow_a_switch_that_settings_turned(studio):
    _change()
    studio.show_versions(True)
    prefs.set(moments.FOLLOW, True)
    studio.from_outside()
    studio.versions.cards["calm"].press()
    assert prefs.get(moments.FOLLOW) is True


def test_a_version_from_before_the_switches_can_be_saved_with_them(studio):
    prefs.set(versions.PREF, [{"id": "v1", "name": "Old", "at": 5}])
    versions.go_on("v1")
    studio.switch(False)
    assert studio.keep.title() == "Save"
    studio.save()
    assert studio.keep.title() == "Saved" and versions.get("v1")["show"]["boards"] is False
    prefs.set("notch_boards_on", True)
    assert versions.get("v1")["show"]["boards"] is False


def test_only_the_one_that_save_goes_on_with_says_in_use(studio):
    one = versions.save(versions.now(), "One")
    studio.take_off(studio.now["items"][0]["id"])
    two = versions.save(versions.now(), "Two")
    studio.show_versions(True)
    assert studio.versions.cards[two].accessibilityLabel() == "Two, in use"
    versions.go_on(one)
    studio.refresh()
    assert studio.versions.cards[two].accessibilityLabel() == "Two, like this now"
