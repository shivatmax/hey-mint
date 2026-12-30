# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
""""Customize your notch": arranging with the pointer, undo, boards, options, and the ways to open it."""
import json
import threading
import types

import AppKit
import pytest

from mint import widgets
from mint.core import own_settings, prefs
from mint.tools import setup_guide
from mint.ui import notch_board, notch_studio
from mint.widgets import boards


@pytest.fixture
def studio(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_pane", None)
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(        # nothing is read from this Mac
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    for module in (notch_board, notch_studio):
        monkeypatch.setattr(module.AppHelper, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(module.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(notch_studio.AppKit, "NSBeep", lambda: None)
    prefs.set("notch_mode", True)
    one = notch_studio.Studio()
    one._build()
    one.refresh()
    yield one
    one.closed()


def _ids(studio):
    return [i["id"] for i in studio.now["items"]]


def _middle(studio, ident):
    x, y, w, h = studio.box(ident)
    return x + w / 2, y + h / 2


def _drag(studio, a, *way):
    studio.down(*a)
    for point in way:
        studio.dragged(*point)
    studio.up(*way[-1])


def test_dragging_a_widget_changes_the_order_and_undo_brings_it_back(studio):
    before = _ids(studio)
    x, y, w, h = studio.box(before[1])
    _drag(studio, _middle(studio, before[0]), (x + 5, y + 5), (x + w - 5, y + h / 2))
    after = _ids(studio)
    assert after != before and sorted(after) == sorted(before) and after.index(before[0]) > 0
    assert boards.current()["items"] == studio.now["items"]           # saved: the notch has it too
    studio.undo()
    assert _ids(studio) == before                                      # one drag is one step
    studio.undo(True)
    assert _ids(studio) == after
    assert all(one.view.alphaValue() == 1.0 for one in studio.board.items.values()) and studio.ghost is None


def test_dragging_out_of_the_notch_takes_it_off_in_one_step(studio):
    before = _ids(studio)
    x, y, w, _ = studio.box(before[1])
    _drag(studio, _middle(studio, before[0]), (x + w - 5, y + 9), (30, notch_studio.STAGE_H - 20))
    assert sorted(_ids(studio)) == sorted(before[1:])
    studio.undo()
    assert _ids(studio) == before


def test_a_click_only_picks(studio):
    first = _ids(studio)[0]
    before = json.dumps(studio.now)
    _drag(studio, _middle(studio, first), _middle(studio, first))
    assert studio.picked == first and json.dumps(studio.now) == before and not studio.side.isHidden()
    studio.down(20, notch_studio.STAGE_H - 60)
    studio.up(20, notch_studio.STAGE_H - 60)
    assert studio.picked == "" and studio.side.isHidden()


def test_the_cross_and_the_delete_key_take_it_off(studio):
    first, second = _ids(studio)[:2]
    studio.pointed(*_middle(studio, first))
    x, y, _, _ = studio.box(first)
    studio.down(x + 3, y + 3)
    assert first not in _ids(studio)
    studio.select(second)
    studio.take_off(studio.picked)
    assert second not in _ids(studio)
    studio.take_off("nothing")


def test_pulling_a_corner_resizes_the_widget_to_a_size_it_has(studio):
    ident = next(i for i in _ids(studio) if len(studio.board.items[i].widget.sizes) > 2)
    studio.select(ident)
    x, y, w, h = studio.box(ident)
    _drag(studio, (x + w - 6, y + h - 6), (x + 140, y + 60), (x + 600, y + 200))
    size = next(i["size"] for i in studio.now["items"] if i["id"] == ident)
    assert size in studio.board.items[ident].widget.sizes
    past = len(studio.past)
    assert past <= 1


def test_pulling_the_notchs_corner_makes_it_bigger_and_never_too_big(studio):
    corner = studio.corner()
    _drag(studio, corner, (corner[0] + 60, corner[1] + 60), (5000, 5000))
    assert (studio.now["cols"], studio.now["rows"]) == (5, 4)
    w, h = studio.notch_size()
    assert w < notch_studio.W - 100 and h < notch_studio.STAGE_H - 20
    assert notch_board.width() == w                                    # the real notch opens as wide
    studio.undo()
    assert (studio.now["cols"], studio.now["rows"]) == (4, 2)
    studio.resize_notch(cols=0, rows=0)
    assert (studio.now["cols"], studio.now["rows"]) == (3, 1)


def test_a_widget_from_the_gallery_lands_where_it_is_dropped(studio):
    x, y, _, _ = studio.box(_ids(studio)[0])
    counter = widgets.get("counter")
    studio.lift(counter, studio.tiles[0].view)
    studio.carry(AppKit.NSMakePoint(x + 4, notch_studio.H - y - 4))
    studio.put(AppKit.NSMakePoint(x + 4, notch_studio.H - y - 4))
    assert studio.now["items"][0]["w"] == "counter" and studio.picked == studio.now["items"][0]["id"]
    count = len(studio.now["items"])
    studio.lift(counter, studio.tiles[0].view)
    studio.put(AppKit.NSMakePoint(20, 20))                              # let go below the notch: nothing
    assert len(studio.now["items"]) == count and studio.ghost is None


def test_a_full_board_says_so(studio):
    clock = widgets.get("clock")
    for _ in range(boards.MOST_ITEMS + 3):
        studio.put_on(clock)
    assert len(studio.now["items"]) == boards.MOST_ITEMS and "24" in str(studio.hint.stringValue())


def test_boards_new_rename_copy_paste_delete(studio):
    studio.new_board({"name": "Work", "items": []})
    assert studio.now["name"] == "Work" and len(boards.all_boards()) == 2
    studio.rename(studio.now["id"], "  Deep   work ")
    assert studio.now["name"] == "Deep work"
    studio.rename(studio.now["id"], "   ")
    assert studio.now["name"] == "Deep work"
    studio.turn(-1)
    assert studio.now["name"] != "Deep work"
    studio.turn(1)
    studio.delete(studio.now["id"])
    assert len(boards.all_boards()) == 1
    studio.undo()
    assert "Deep work" in [b["name"] for b in boards.all_boards()]


def test_every_widget_shows_its_options(studio):
    for widget in studio.every:
        board = {**studio.now, "items": []}
        board, ident = boards.add(board, widget)
        studio.change_board(board)
        studio.select(ident)
        assert not studio.side.isHidden() and studio.side.subviews()
        for option in widget.options:
            studio.set_option((studio.on, ident), option.key, lambda now, o=option: widget.defaults()[o.key])
        studio.take_off(ident)


def _controls(view, kind):
    out = []
    for one in view.subviews():
        out += [one] if isinstance(one, kind) else []
        out += _controls(one, kind)
    return out


def test_an_option_changes_the_widget_at_once(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "clock", "size": "2x1", "set": {}}]})
    studio.select("w1")
    popup = next(p for p in _controls(studio.side, AppKit.NSPopUpButton) if str(p.accessibilityLabel()) == "Which city")
    popup.selectItemAtIndex_([str(t) for t in popup.itemTitles()].index("Tokyo"))
    popup.target().fire_(popup)
    assert studio.now["items"][0]["set"] == {"city": "Asia/Tokyo"} and studio.board.items["w1"].chosen["city"] == "Asia/Tokyo"
    popup = next(p for p in _controls(studio.side, AppKit.NSPopUpButton) if str(p.accessibilityLabel()) == "Which city")
    assert popup.titleOfSelectedItem() == "Tokyo"


def test_own_buttons_are_edited(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "buttons", "size": "2x1", "set": {}}]})
    studio.select("w1")
    add = next(b for b in _controls(studio.side, AppKit.NSButton) if str(b.title()) == "Add a button")
    add.target().fire_(add)
    mine = studio.now["items"][0]["set"]["mine"]
    assert len(mine) == 3 and mine[-1]["title"] == "New"
    field = next(f for f in _controls(studio.side, AppKit.NSTextField) if f.isEditable() and str(f.stringValue()) == "New")
    field.setStringValue_("Coffee")
    field.delegate().fire_(field)
    assert studio.now["items"][0]["set"]["mine"][-1]["title"] == "Coffee"


def _type(field, words):
    field.setStringValue_(words)
    field.delegate().fire_(field)


def test_a_board_is_renamed_from_its_menu(studio, monkeypatch):
    rows = []
    monkeypatch.setattr(studio, "_menu", lambda every, sender: rows.extend(every))
    studio.dots.target().fire_(studio.dots)
    next(row for row in rows if row and row[0] == "Rename")[1]()
    studio.asking.field.currentEditor().setString_("Mine")
    studio.asking.end(True)
    assert studio.now["name"] == "Mine" and studio.asking is None
    studio.undo()
    assert studio.now["name"] == "Everyday"


def test_editing_one_button_and_adding_another_keeps_both(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "buttons", "size": "2x1", "set": {}}]})
    studio.select("w1")
    names = [f for f in _controls(studio.side, AppKit.NSTextField) if f.isEditable()]
    add = next(b for b in _controls(studio.side, AppKit.NSButton) if str(b.title()) == "Add a button")
    _type(names[0], "Morning")
    assert names[1].window() is not None                               # the next field is still there to type in
    _type(names[1], "What is on today?")
    add.target().fire_(add)
    mine = studio.now["items"][0]["set"]["mine"]
    assert [b["title"] for b in mine] == ["Morning", "Tidy windows", "New"] and mine[0]["what"] == "What is on today?"


def test_what_is_being_typed_is_kept_when_the_window_closes(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]})
    studio.select("w1")
    field = _fields(studio)[0]
    studio.window.makeFirstResponder_(field)
    field.currentEditor().setString_("Half done")
    studio.window.close()
    assert studio.window is None and boards.current()["items"][0]["set"] == {"what": "Half done"}


def test_the_stage_follows_the_notch_and_never_changes_the_wrong_board(studio, monkeypatch):
    monkeypatch.setattr(notch_studio, "studio", studio)
    every, other = boards.add_board(boards.all_boards(), {"name": "Other", "items": [
        {"id": "w1", "w": "clock", "size": "1x1", "set": {}}, {"id": "w2", "w": "timer", "size": "1x1", "set": {}}]})
    boards.save(every)
    studio.refresh()
    first = studio.on
    boards.pick(other)                                                 # a swipe in the notch, not heard of yet
    studio.take_off("w1")
    kept = {b["id"]: [i["id"] for i in b["items"]] for b in boards.all_boards()}
    assert "w1" not in kept[first] and kept[other] == ["w1", "w2"]
    notch_studio._listening.clear()
    notch_studio._follow()
    studio.held = {"what": "item", "id": "w1", "moved": True}
    boards.pick(first)
    assert studio.on == first and studio.held is None
    notch_studio._listening.clear()


def test_a_cross_that_scrolled_away_can_not_be_clicked(studio):
    studio.resize_notch(rows=1)
    first = _ids(studio)[0]
    studio.select(first)
    x, y, _, _ = studio.box(first)
    assert studio._on_cross(x + 3, y + 3) == first
    studio.board.sheet.scrollPoint_(AppKit.NSMakePoint(0, 40))
    x, y, _, _ = studio.box(first)
    assert studio._on_cross(x + 3, y + 3) == ""


def test_eight_boards_with_long_names_fit(studio):
    for n in range(7):
        studio.new_board({"name": f"A rather long name {n}", "items": []})
    frames = sorted((v.frame().origin.x, v.frame().origin.x + v.frame().size.width) for v in studio.bar.subviews())
    assert len(frames) == 1 + 8 + 4 and frames[-1][1] <= notch_studio.W         # the kind, eight boards; +, ..., Versions, Save
    assert all(end <= start + 0.5 for (_, end), (start, _) in zip(frames, frames[1:]))


def test_the_biggest_notch_does_not_reach_the_buttons_under_it(studio):
    studio.resize_notch(5, 4)
    assert studio.corner()[1] + 16 < studio.sizes.frame().origin.y


def test_it_says_when_boards_are_off(studio):
    prefs.set("notch_boards_on", False)
    studio.refresh()
    assert "off" in str(studio.hint.stringValue())


def test_searching_settings_finds_it_only_with_a_notch():
    from mint.ui import settings
    find = next(getattr(settings, n) for n in ("search", "find", "search_settings") if hasattr(settings, n))
    prefs.set("notch_mode", True)
    assert any(settings.NOTCH_LABEL in str(row) for row in find("customize notch"))
    prefs.set("notch_mode", False)
    assert not any(settings.NOTCH_LABEL in str(row) for row in find("customize notch"))


def test_closing_lets_go_of_everything(studio):
    items = list(studio.board.items.values())
    studio.closed()
    assert studio.window is None and studio.board is None and all(i.gone for i in items)
    studio.refresh()                                                   # a late call does nothing


def test_a_widget_that_is_gone_can_still_be_taken_off(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "app:removed", "size": "2x1", "set": {}}]})
    studio.select("w1")
    studio.pointed(*_middle(studio, "w1"))
    rep = studio.catcher.bitmapImageRepForCachingDisplayInRect_(studio.catcher.bounds())
    studio.catcher.cacheDisplayInRect_toBitmapImageRep_(studio.catcher.bounds(), rep)       # (draws its marks)
    studio.take_off("w1")
    assert _ids(studio) == []


# --- the ways in ------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words", ["customize my notch", "notch widgets", "make the notch bigger", "notch board"])
def test_asking_for_it_opens_it(words, monkeypatch):
    opened = []
    monkeypatch.setattr(setup_guide, "_opener", [lambda page, anchor="": opened.append(page)])
    assert setup_guide.open_setup({"feature": words, "reason": words}).startswith("OPENED Customize")
    assert opened == ["notch_board"]


@pytest.mark.parametrize("words", ["notch", "notch settings", "the notch settings", "notch parts", "Mint's notch settings"])
def test_asking_for_the_notch_settings_opens_their_page(words, monkeypatch):
    opened = []
    monkeypatch.setattr(setup_guide, "_opener", [lambda page, anchor="": opened.append(page)])
    assert "Settings ▸ Customize notch" in setup_guide.open_setup({"feature": words, "reason": words})
    assert opened == ["notch"] and not setup_guide._notch_page("claude in the notch")


@pytest.mark.parametrize("words", ["telegram", "music in the notch", "keyboard", "file shelf"])
def test_other_words_do_not(words, monkeypatch):
    opened = []
    monkeypatch.setattr(setup_guide, "_opener", [lambda page, anchor="": opened.append(page)])
    setup_guide.open_setup({"feature": words, "reason": "open " + words, "open_anyway": True})
    assert "notch_board" not in opened


def test_the_switch_can_be_asked_for():
    assert own_settings.named_in("your boards").key == "notch_boards_on"


def test_mints_menu_has_it_only_with_a_notch():
    from mint.ui import menubar

    def titles():
        bar = menubar.MenuBarItem({"customize_notch": lambda: None}, bar=AppKit.NSStatusBar.systemStatusBar())
        try:
            menu = AppKit.NSMenu.alloc().init()
            bar.fill(menu)
            return [str(i.title()) for i in menu.itemArray()]
        finally:
            bar.hide() if hasattr(bar, "hide") else None
    prefs.set("notch_mode", True)
    assert "Customize notch" in titles()
    prefs.set("notch_mode", False)
    assert "Customize notch" not in titles()


# --- a field that still has the cursor --------------------------------------------------------------------------------------------------------

def _typing(studio, field, words):
    """The cursor is in the field and the words are not saved yet."""
    studio.window.makeFirstResponder_(field)
    field.currentEditor().setString_(words)


def _fields(studio):
    return [f for f in _controls(studio.side, AppKit.NSTextField) if f.isEditable()]


@pytest.mark.parametrize("tip, left", [("Take it off", ["B"]), ("Up", ["B", "Typed"])])
def test_typed_words_stay_with_their_button_when_a_row_goes_or_moves(studio, monkeypatch, tip, left):
    monkeypatch.setattr(notch_studio.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    mine = [{"title": t, "symbol": "star.fill", "kind": "ask", "what": t.lower()} for t in "AB"]
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "buttons", "size": "2x1", "set": {"mine": mine}}]})
    studio.select("w1")
    _typing(studio, _fields(studio)[0], "Typed")
    button = next(b for b in _controls(studio.side, AppKit.NSButton) if str(b.toolTip() or "") == tip)
    button.target().fire_(button)
    now = studio.now["items"][0]["set"]["mine"]
    assert [b["title"] for b in now] == left and now[0]["what"] == "b"


@pytest.mark.parametrize("swipe", [False, True])
def test_typed_words_go_to_the_board_they_were_typed_on(studio, monkeypatch, swipe):
    items = [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]
    studio.change_board({**studio.now, "items": items})
    first = studio.on
    every, copy = boards.add_board(boards.all_boards(), {"name": "Copy", "items": items})
    boards.save(every)
    studio.refresh()
    studio.select("w1")
    _typing(studio, _fields(studio)[0], "Coffee")
    if swipe:
        boards.pick(copy)
        studio.from_outside()
    else:
        studio.pick(copy)
    kept = {b["id"]: b["items"][0]["set"] for b in boards.all_boards()}
    assert kept == {first: {"what": "Coffee"}, copy: {}}
    assert studio.on == copy and studio.picked == ""


def test_looking_at_a_field_is_not_a_change(studio):
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]})
    studio.resize_notch(cols=5)
    studio.undo()
    studio.select("w1")
    was = len(studio.past), len(studio.future)
    studio.window.makeFirstResponder_(_fields(studio)[0])
    studio.window.makeFirstResponder_(studio.catcher)
    assert (len(studio.past), len(studio.future)) == was and studio.now["items"][0]["set"] == {}
    field = _fields(studio)[0]
    before = str(field.stringValue())
    _type(field, "Tea")
    _type(field, before)                                               # changed, and changed back: that is saved too
    assert studio.now["items"][0]["set"] == {"what": before}


def test_the_hint_follows_the_switch_for_boards(studio, monkeypatch):
    monkeypatch.setattr(notch_studio, "studio", studio)
    notch_studio._listening.clear()
    notch_studio._follow()
    prefs.set("notch_boards_on", False)
    assert str(studio.hint.stringValue()).startswith("This is off")
    prefs.set("notch_boards_on", True)
    assert not str(studio.hint.stringValue()).startswith("This is off")
    prefs.set("notch_mode", False)
    assert "in the notch yet" in str(studio.hint.stringValue())
    notch_studio._listening.clear()


@pytest.mark.parametrize("which", ["more", "dots"])
def test_the_bar_menus_open_right_after_something_was_typed(studio, monkeypatch, which):
    seen = []
    monkeypatch.setattr(studio, "_menu", lambda rows, sender: seen.append(sender.window()))
    studio.change_board({**studio.now, "items": [{"id": "w1", "w": "counter", "size": "1x1", "set": {}}]})
    studio.select("w1")
    _typing(studio, _fields(studio)[0], "Tea")
    button = getattr(studio, which)
    button.target().fire_(button)
    assert seen == [studio.window]


def test_a_gallery_that_is_drawn_anew_under_the_pointer(studio):
    tile = next(v for v in _controls(studio.gallery, notch_studio.MintGalleryTile))
    event = types.SimpleNamespace(locationInWindow=lambda: AppKit.NSMakePoint(50, 50))
    far = types.SimpleNamespace(locationInWindow=lambda: AppKit.NSMakePoint(90, 90))
    tile.mouseDown_(event)
    studio._fill()
    tile.mouseDragged_(far)
    tile.mouseUp_(far)
    assert studio.ghost is None
