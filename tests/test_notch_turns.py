# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Widgets as small as a button, and widgets that take turns in one place of the notch: the rules, the board, "Customize your notch"."""
import datetime as dt
import gc
import json
import threading
import types
import weakref

import AppKit
import objc
import pytest

from mint import widgets
from mint.core import prefs
from mint.ui import card_view, link_editor, notch_board, notch_studio, studio_place, when_rows
from mint.widgets import arrange, boards, home, hours, kit, moments, versions
from mint.widgets import links as quick
from mint.widgets.links import spots

WED = dt.datetime(2026, 9, 9, 10, 0)
SMALL = ("0.5x1", "1x0.5", "0.5x0.5")


def _hours(start, end):
    return {"kind": "hours", "from": start, "to": end, "days": [0, 1, 2, 3, 4, 5, 6]}


def _at(clock):
    return dt.datetime.combine(WED.date(), dt.time.fromisoformat(clock))


def _link(when=None, ident="a"):
    return spots.clean({"id": ident, "title": "Standup", "kind": "link", "what": "example.com", "when": when})


def _item(ident, name, size="1x1", **more):
    return {"id": ident, "w": name, "size": size, "set": {}, **more}


def _board(*items, **more):
    return boards.clean({"id": "b1", "name": "Work", "cols": 4, "rows": 2, "items": list(items), **more})


def _never(one):
    return False


# --- small sizes -----------------------------------------------------------------------------------------------------------

def test_half_a_cell_is_a_size():
    assert [str(kit.Size.of(s)) for s in (*SMALL, "2x1")] == [*SMALL, "2x1"]
    assert kit.Size.of("0.5x1") == (0.5, 1) and kit.Size.of("0.5x1").small and not kit.Size.of("1x1").small
    for wrong in ("0x1", "1.5x1", "0.25x1", ".5x1", "0.5x0"):
        with pytest.raises(ValueError):
            kit.Size.of(wrong)


def test_small_ones_share_a_cell_and_whole_ones_stay_in_line():
    items = [_item("a", "clock", "0.5x1"), _item("b", "clock", "0.5x0.5"), _item("c", "clock", "0.5x0.5"), _item("d", "clock"),
             _item("e", "clock", "1x0.5"), _item("f", "clock", "1x0.5"), _item("g", "clock", "0.5x1"), _item("h", "clock")]
    at = {item["id"]: cell for item, *cell in boards.pack(items, 4)}
    assert at["a"] == [0, 0, 0.5, 1] and at["b"] == [0.5, 0, 0.5, 0.5] and at["c"] == [0.5, 0.5, 0.5, 0.5]     # all in the first cell
    assert at["d"] == [1, 0, 1, 1] and at["e"] == [2, 0, 1, 0.5] and at["f"] == [2, 0.5, 1, 0.5] and at["g"] == [3, 0, 0.5, 1]
    assert at["h"] == [0, 1, 1, 1]                                          # (half a cell is free, but a whole one begins where a cell does)
    assert boards.rows_used(items, 4) == 2 and boards.rows_used(items[:7], 4) == 1 and boards.rows_used([_item("a", "clock", "0.5x0.5")], 4) == 1


def test_nothing_overlaps_and_mints_cells_stay_free():
    order = ("0.5x0.5", "1x1", "1x0.5", "0.5x1", "2x1", "0.5x1", "1x2", "0.5x0.5", "2x2", "1x0.5")
    for taken in ((), home.MINT):
        used = {(2 * c + i, 2 * r + j) for c, r in taken for i in (0, 1) for j in (0, 1)}
        for _, c, r, w, h in boards.pack([_item(str(n), "clock", s) for n, s in enumerate(order)], 4, taken):
            cells = {(int(2 * c) + i, int(2 * r) + j) for i in range(int(2 * w)) for j in range(int(2 * h))}
            assert not cells & used and c + w <= 4
            used |= cells


@pytest.mark.parametrize("name", ("links", "battery", "clock", "weather", "apps", "switches", "buttons", "counter", "timer"))
@pytest.mark.parametrize("cell", (notch_board.CELL_W, notch_board.HOME_CELL))
@pytest.mark.parametrize("empty", (False, True))
def test_small_cards_fit_and_can_be_hit(name, cell, empty):
    widget = widgets.get(name)
    keys = {option.key: [] for option in widget.options if isinstance(option.default, list)}
    for size in (s for s in widget.sizes if kit.Size.of(s).small):
        one = kit.Size.of(size)
        card = kit.check(widget.card({} if empty else widget.sample(), one, widget.chosen(keys if empty else {})))
        w, h = notch_board.board_width(one.w, cell), notch_board.board_height(one.h)
        x, y = card_view.pads(w, h)
        placed = arrange.place(card, w - 2 * x, h - 2 * y, card_view.measure, x, y)
        assert placed, size
        for block in placed:
            assert block.x >= 0 and block.y >= 0 and block.x + block.w <= w + 0.5 and block.y + block.h <= h + 0.5
            assert not block.block.get("do") or block.w >= 24 and block.h >= 20
    assert {s for s in widget.sizes if kit.Size.of(s).small} == set(SMALL)


def test_a_small_card_is_one_link_and_says_so():
    links = [_link(ident="a"), _link(_hours("09:00", "12:00"), "b")]
    card = quick.WIDGET.card({"now": WED, "hidden": {}}, kit.Size.of("0.5x1"), quick.WIDGET.chosen({"links": links}))
    assert card["t"] == "launch" and card["value"] == "b"                   # the one that has its time now
    assert quick.WIDGET.holds(kit.Size.of("0.5x1"), quick.WIDGET.chosen({})) == ("links", 1)
    later = quick.WIDGET.card({"now": _at("08:00"), "hidden": {}}, kit.Size.of("0.5x0.5"), quick.WIDGET.chosen({"links": links[1:]}))
    assert "9" in json.dumps(later)


def test_small_cards_are_drawn_also_with_a_problem():
    for size in SMALL:
        one = kit.Size.of(size)
        view = card_view.MintCardView.make(notch_board.board_width(one.w), notch_board.board_height(one.h), "Quick links")
        view.show(quick.WIDGET.card({"now": WED, "hidden": {}}, one, quick.WIDGET.chosen({"links": [_link(_hours("09:00", "12:00"))]})))
        for words in ("", "This link isn’t here any more."):
            view.words = words
            rep = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
            view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), rep)
        assert view.view_stringForToolTip_point_userData_(view, 0, AppKit.NSMakePoint(9, 9), None) == "This link isn’t here any more."


# --- whose turn it is ----------------------------------------------------------------------------------------------------------

def test_the_first_one_whose_time_it_is_shows():
    item = _item("w1", "clock", when=_hours("09:00", "12:00"), more=[
        {"id": "w2", "w": "weather", "set": {}, "when": _hours("11:00", "14:00")}, {"id": "w3", "w": "battery", "set": {}}])
    seen = [boards.turn(item, _at(clock), _never)["id"] for clock in ("08:00", "09:00", "11:30", "12:00", "14:00")]
    assert seen == ["w3", "w1", "w1", "w2", "w3"]
    assert boards.turn(_item("w1", "clock", when=_hours("09:00", "12:00")), _at("13:00"), _never) is None
    assert boards.turn(_item("w1", "clock"), _at("13:00"), _never)["id"] == "w1"


def test_one_with_nothing_to_show_leaves_its_place_to_the_next(monkeypatch):
    prefs.set(quick.HIDDEN, {})
    item = _item("w1", "links", set={"links": [_link(_hours("09:00", "12:00"))]}, more=[{"id": "w2", "w": "clock", "set": {}}])
    assert notch_board.whose_turn(item, _at("10:00"))["id"] == "w1" and notch_board.whose_turn(item, _at("12:00"))["id"] == "w2"
    alone = {**item, "more": []}
    assert notch_board.whose_turn(alone, _at("12:00"))["id"] == "w1"        # (alone it says what comes next)
    prefs.set(quick.HIDDEN, {"a": _at("12:00").timestamp()})
    assert notch_board.whose_turn(item, _at("10:00"))["id"] == "w2"
    monkeypatch.setattr(type(quick.WIDGET), "idle", lambda self, chosen, now: 1 / 0)
    assert notch_board.whose_turn(item, _at("12:00"))["id"] == "w1"         # (a widget that fails is just there)


def test_a_board_keeps_its_turns_and_drops_what_is_wrong():
    board = _board(_item("w1", "clock", when={"kind": "hours", "from": "25:00"}, more=[
        {"id": "w1", "w": "weather"}, "no", {"w": 5}, {"id": "w3", "w": "battery", "when": {"kind": "always"}}, *({"w": "clock"} for _ in range(9))]))
    first, = board["items"]
    every = boards.turns(first)
    assert first["when"]["from"] == "09:00" and len(every) == boards.MOST_TURNS and len({one["id"] for one in every}) == len(every)
    assert every[1]["w"] == "weather" and "when" not in first["more"][0]
    assert boards.clean(board) == board
    plain = _board(_item("w1", "clock"))
    assert plain["items"] == [_item("w1", "clock")]                         # (as before for who doesn't use it)


def test_adding_leaving_and_going_first():
    board = _board(_item("w1", "clock"), _item("w5", "music", "2x1"))
    board, new = boards.add_turn(board, "w1", widgets.get("weather"))
    assert [one["w"] for one in boards.turns(board["items"][0])] == ["clock", "weather"] and boards.place_of(board, new)["id"] == "w1"
    board = boards.change(board, new, set={"city": "Lisbon"}, when=_hours("09:00", "12:00"))
    assert boards.one_of(board, new) == {"id": new, "w": "weather", "set": {"city": "Lisbon"}, "when": _hours("09:00", "12:00")}
    up = boards.turn_up(board, new)
    assert [one["id"] for one in boards.turns(up["items"][0])] == [new, "w1"] and up["items"][0]["size"] == "1x1" and up["items"][1]["id"] == "w5"
    assert boards.turn_up(up, new) == up
    alone = boards.without_turn(up, new)
    assert alone["items"][0] == _item("w1", "clock")
    assert [i["id"] for i in boards.without_turn(alone, "w1")["items"]] == ["w5"]
    for _ in range(9):
        board, last = boards.add_turn(board, new, widgets.get("clock"))
    assert last == "" and len(boards.turns(board["items"][0])) == boards.MOST_TURNS
    assert boards.change(board, new, when=hours.ALWAYS)["items"][0]["more"][0].get("when") is None


def test_home_groups_versions_and_sharing_keep_them():
    more = [{"id": "w8", "w": "weather", "set": {"city": "Lisbon"}, "when": _hours("09:00", "12:00")}]
    made = home.clean({"items": [_item("w7", "clock", "0.5x1", more=more)], "cols": 4, "side": "widgets"})
    assert made["items"][0]["more"] == more
    home.save(made)
    assert home.now()["items"][0]["more"] == more
    group = moments.with_one(moments.every(), {**moments.every()[0], "items": made["items"]})[0]
    assert group["items"][0]["more"] == more
    board = _board(*made["items"])
    given = boards.read_shared(boards.shared(board))
    assert [one["w"] for one in boards.turns(given["items"][0])] == ["clock", "weather"]
    assert "Lisbon" not in boards.shared(board) and "09:00" in boards.shared(board)
    now = versions.now()
    other = {**now, "home": {**now["home"], "items": [{**made["items"][0], "more": [{**more[0], "when": _hours("09:00", "13:00")}]}]}}
    assert versions.same(now, now) and not versions.same(now, other)
    fresh = versions.anew(board)
    ids = [one["id"] for one in boards.turns(fresh["items"][0])]
    assert len(set(ids)) == 2 and [one["w"] for one in boards.turns(fresh["items"][0])] == ["clock", "weather"]


# --- in the notch --------------------------------------------------------------------------------------------------------------

@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_states", {})
    monkeypatch.setattr(notch_board, "_pane", None)
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(        # nothing is read from this Mac
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    monkeypatch.setattr(notch_board.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch_board.AppHelper, "callLater", lambda *a: None)
    clock = {"now": _at("10:00")}
    real = notch_board.whose_turn
    monkeypatch.setattr(notch_board, "whose_turn", lambda item, now=None: real(item, now or clock["now"]))
    return clock


MEET = _item("w1", "clock", "0.5x1", when=_hours("09:00", "12:00"), more=[{"id": "w2", "w": "weather", "set": {}}])


def test_the_place_changes_when_the_time_does(quiet):
    board = notch_board.Board(lambda: True)
    board.show(_board(MEET, _item("w5", "counter")))
    first, other = board.items["w1"], board.items["w5"]
    assert first.widget.id == "clock" and first.chosen["_id"] == "b1-w1" and first.view.frame().size.width < 80
    first.state = {"at": _at("10:00")}
    board.live.update()
    assert board.items["w1"] is first
    quiet["now"] = _at("12:00")
    board.live.update()
    then = board.items["w1"]
    assert then.widget.id == "weather" and then.chosen["_id"] == "b1-w2" and first.gone and first.view.superview() is None
    assert board.items["w5"] is other and then in board.live.items and first not in board.live.items
    assert then.view.frame() == AppKit.NSMakeRect(0, 0, notch_board.board_width(0.5), notch_board.CELL_H)
    quiet["now"] = _at("09:00")
    board.live.update()
    assert board.items["w1"].state == {"at": _at("10:00")}                  # (it opens with what it knew)
    board.drop()


def test_nobodys_time_leaves_the_place_free(quiet):
    board = notch_board.Board(lambda: True)
    board.show(_board(_item("w1", "clock", when=_hours("09:00", "12:00")), _item("w5", "counter")))
    x = board.items["w5"].view.frame().origin.x
    quiet["now"] = _at("13:00")
    board.live.update()
    assert "w1" not in board.items and board.items["w5"].view.frame().origin.x == x and board.empty is None
    quiet["now"] = _at("10:00")
    board.live.update()
    assert board.items["w1"].widget.id == "clock"
    board.drop()


def test_it_looks_again_only_where_something_takes_turns(quiet, monkeypatch):
    asked = []
    monkeypatch.setattr(notch_board.AppHelper, "callLater", lambda s, *a: asked.append(s))
    board = notch_board.Board(lambda: True)
    board.show(_board(_item("w1", "apps")))
    board.live.update()
    assert asked == []                                                      # (nothing there ever changes: nothing runs)
    board.show(_board(_item("w1", "apps", when=_hours("09:00", "12:00"))))
    board.live.update()
    assert asked == [notch_board.TURNS]
    board.drop()


def test_what_is_pressed_opens_the_options_of_that_one(quiet, monkeypatch):
    said = []
    monkeypatch.setattr(notch_board, "on_customize", lambda item, board: said.append((item, board)))
    quiet["now"] = _at("13:00")
    board = notch_board.Board(lambda: True)
    board.show(_board({**MEET, "more": [{"id": "w2", "w": "links", "set": {}}]}))
    one = board.items["w1"]
    button, = (p.block for p in one.view.placed if p.block.get("do"))
    one.act(button["do"], button.get("value"), True)
    one.act("go", None, True)
    assert said == [("w2/new", "b1"), ("w2", "b1")]
    board.drop()


# --- "Customize your notch" ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def studio(quiet, monkeypatch):
    monkeypatch.setattr(notch_studio.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch_studio.AppHelper, "callLater", lambda *a: None)
    monkeypatch.setattr(link_editor, "pasted", lambda words=None: "")
    monkeypatch.setattr(link_editor.LinkEditor, "ask_accounts", lambda *a: None)
    monkeypatch.setattr(notch_studio.AppKit, "NSBeep", lambda: None)
    prefs.set("notch_mode", True)
    one = notch_studio.Studio()
    one._build()
    one.refresh()
    yield one
    one.closed()


def _put(studio, *items):
    studio.change_board({**studio.now, "items": list(items)})


def _all(view, kind):
    out = []
    for one in view.subviews():
        out += [one] if isinstance(one, kind) else []
        out += _all(one, kind)
    return out


def _press(studio, ident, x=0.5, y=0.5):
    """A click there with the mouse, as the view over the stage gets it."""
    bx, by, w, h = studio.box(ident)
    at = studio.catcher.convertPoint_toView_(AppKit.NSMakePoint(bx + w * x, by + h * y), None)
    event = types.SimpleNamespace(locationInWindow=lambda: at)
    studio.catcher.mouseDown_(event)
    studio.catcher.mouseUp_(event)


def _named(view, kind, name):
    return next(one for one in _all(view, kind) if str(one.accessibilityLabel()) == name)


def _words(studio):
    return " | ".join(str(one.stringValue()) for one in _all(studio.side, AppKit.NSTextField))


@pytest.mark.parametrize("size", ("1x1", "2x1", "2x2", *SMALL))
def test_add_a_link_on_the_stage_opens_the_box(studio, size):
    _put(studio, _item("w1", "clock"), _item("w3", "links", size))
    block = next(p for p in studio.board.items["w3"].view.placed if p.block.get("do"))
    _, _, w, h = studio.box("w3")
    _press(studio, "w3", (block.x + block.w / 2) / w, (block.y + block.h / 2) / h)
    assert studio.picked == "w3" and isinstance(studio.asking, link_editor.LinkEditor) and studio.asking.new
    studio.asking.end(False)
    studio.set_option((studio.on, "w3"), "links", lambda now: [_link({"kind": "until", "until": 1.0})])      # (one that is over)
    studio.board.items["w3"].draw()
    studio.open_link("w3", "new")
    assert studio.asking.new


def test_a_link_on_the_stage_opens_with_the_second_click_and_dragging_never_does(studio):
    _put(studio, _item("w1", "clock"), _item("w3", "links", "0.5x1", set={"links": [_link()]}))
    _press(studio, "w3")
    assert studio.picked == "w3" and studio.asking is None
    x, y, w, h = studio.box("w3")
    studio.down(x + w / 2, y + h / 2)
    studio.dragged(x + w / 2 + 30, y + h / 2)
    studio.up(x + w / 2 + 30, y + h / 2)
    assert studio.asking is None
    _press(studio, "w3")
    assert studio.asking.one["id"] == "a" and not studio.asking.new


def test_the_morning_for_one_and_the_rest_of_the_day_for_another(studio):
    _put(studio, _item("w1", "clock", "0.5x1"), _item("w2", "counter"))
    studio.select("w1")
    place = studio_place.Place(studio, (studio.on, "w1"), studio.now["items"][0], boards.one_of(studio.now, "w1"))
    rows = [row for row in place.rows() if row]
    assert {row[0] for row in rows if row[1]} == {one.title for one in widgets.every() if "0.5x1" in one.sizes}
    next(row for row in rows if row[0] == "Weather")[1]()
    first, second = boards.turns(studio.now["items"][0])
    assert (first["w"], first["when"]["from"], first["when"]["to"]) == ("clock", "09:00", "12:00") and (second["w"], second["when"]) == ("weather", hours.ALWAYS)
    assert studio.which == "w1" and "9 to 12" in str(studio.hint.stringValue())
    said = _words(studio)
    assert "In turns here" in said and "At all other hours" in said and "Shows now, until" not in said.split("In turns here")[1]
    assert _all(studio.side, link_editor.MintDayLine) and len(_all(studio.side, link_editor.MintLinkRow)) == 2
    studio.undo()
    assert studio.now["items"][0] == _item("w1", "clock", "0.5x1")          # one step


def test_the_one_whose_options_show_is_on_the_stage(studio, quiet):
    _put(studio, MEET, _item("w5", "counter"))
    assert studio.board.items["w1"].widget.id == "clock"
    _press(studio, "w1", 0.5, 0.4)
    assert studio.which == "w1"
    studio.next_turn("w1")
    assert (studio.picked, studio.which, studio.board.items["w1"].widget.id) == ("w1", "w2", "weather")
    studio.set_option((studio.on, "w2"), "city", lambda now: "Lisbon")
    assert boards.one_of(studio.now, "w2")["set"] == {"city": "Lisbon"} and studio.now["items"][0]["set"] == {}
    studio.select("w5")
    assert studio.board.items["w1"].widget.id == "clock"                    # (it is ten: the clock's time)
    dots = studio._dots(boards.place_of(studio.now, "w1"))
    studio.down(dots[0] + dots[2] / 2, dots[1] + 5)
    studio.up(dots[0] + dots[2] / 2, dots[1] + 5)
    assert (studio.picked, studio.which) == ("w1", "w2")
    studio.move_up(studio.on, "w2")
    assert studio.now["items"][0]["id"] == "w2" and (studio.picked, studio.which) == ("w2", "w2")
    studio.leave(studio.on, "w2")
    assert studio.now["items"][0]["id"] == "w1" and (studio.picked, studio.which) == ("w1", "w1") and "more" not in studio.now["items"][0]
    studio.undo()
    studio.undo()
    assert [one["id"] for one in boards.turns(studio.now["items"][0])] == ["w1", "w2"]


def _show(studio, item):
    """Studio.show(), without the window coming to the front of this Mac."""
    real, studio.window = studio.window, types.SimpleNamespace(
        makeKeyAndOrderFront_=lambda _: None, makeFirstResponder_=lambda _: True, firstResponder=lambda: None, isVisible=lambda: False,
        isMiniaturized=lambda: False, effectiveAppearance=lambda: None)
    app = types.SimpleNamespace(activateIgnoringOtherApps_=lambda _: None)
    kit_ = notch_studio.AppKit
    notch_studio.AppKit = _Instead(kit_, NSApplication=types.SimpleNamespace(sharedApplication=lambda: app))
    try:
        notch_studio.Studio.show(studio, item)
    finally:
        notch_studio.AppKit, studio.window = kit_, real


class _Instead:
    def __init__(self, real, **other):
        self.__dict__.update(other, _real=real)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_the_notch_opens_the_window_with_that_one(studio, monkeypatch):
    monkeypatch.setattr(studio, "show", lambda item: _show(studio, item))
    _put(studio, _item("w5", "counter"), {**MEET, "more": [{"id": "w2", "w": "links", "set": {"links": [_link()]}}]})
    studio.show("w2/a")
    assert (studio.picked, studio.which) == ("w1", "w2") and studio.asking.one["id"] == "a"
    studio.asking.end(False)
    studio.show("w2/new")
    assert studio.asking.new
    studio.asking.end(False)
    studio.show("w5")
    assert studio.picked == "w5" and studio.asking is None


def test_the_line_of_the_day_shows_another_hour(studio):
    _put(studio, MEET, _item("w5", "counter"))
    studio.select("w1")
    line, = _all(studio.side, link_editor.MintDayLine)
    line.move(15 / 24)
    assert studio.board.items["w1"].widget.id == "weather"
    line.move(None)
    assert studio.board.items["w1"].widget.id == "clock" and studio.peek is None and studio.which == "w1"
    blue, second = studio_place.lanes(studio.now["items"][0], WED.date())
    assert blue[1] == [(9 / 24, 12 / 24)] and second[1] == [(0.0, 9 / 24), (12 / 24, 1.0)] and blue[0] != second[0]


def test_hours_are_set_in_the_options(studio):
    _put(studio, _item("w1", "clock"))
    studio.select("w1")
    popup = _named(studio.side, AppKit.NSPopUpButton, "When it shows")
    popup.selectItemAtIndex_(when_rows.KINDS.index("hours"))
    popup.target().fire_(popup)
    picker = _named(studio.side, AppKit.NSDatePicker, "To")
    picker.setDateValue_(AppKit.NSDate.dateWithTimeIntervalSince1970_(dt.datetime(2024, 1, 1, 23, 30).timestamp()))
    picker.target().fire_(picker)
    assert studio.now["items"][0]["when"]["to"] == "23:30"
    days = _named(studio.side, AppKit.NSSegmentedControl, "On these days")
    days.setSelected_forSegment_(False, 6)
    days.target().fire_(days)
    assert studio.now["items"][0]["when"]["days"] == [0, 1, 2, 3, 4, 5] and studio.now["items"][0]["when"]["to"] == "23:30"
    for kind in ("day", "until", "always"):
        popup = _named(studio.side, AppKit.NSPopUpButton, "When it shows")
        popup.selectItemAtIndex_(when_rows.KINDS.index(kind))
        popup.target().fire_(popup)
        assert studio.now["items"][0].get("when", hours.ALWAYS)["kind"] == kind


def test_the_sizes_are_those_that_all_of_them_have(studio):
    _put(studio, _item("w1", "links", "1x1", more=[{"id": "w2", "w": "clock", "set": {}}]))
    assert studio.sizes_of("w1") == [s for s in quick.WIDGET.sizes if s in widgets.get("clock").sizes]
    studio.select("w1")
    sizes = _named(studio.side, AppKit.NSSegmentedControl, "Size")
    assert sizes.segmentCount() == len(studio.sizes_of("w1"))
    sizes.setSelectedSegment_(1)
    sizes.target().fire_(sizes)
    assert studio.now["items"][0]["size"] == "0.5x1" and "Icon" in _words(studio)
    x, y, w, h = studio.box("w1")
    studio.down(x + w - 6, y + h - 6)
    studio.dragged(x + 60, y + 25)
    studio.up(x + 60, y + 25)
    assert studio.now["items"][0]["size"] == "0.5x0.5"


def test_a_later_one_comes_before_the_one_that_has_the_other_hours():
    board, ident, _ = studio_place.join(_board(MEET), "w1", widgets.get("battery"))
    assert [one["w"] for one in boards.turns(board["items"][0])] == ["clock", "battery", "weather"] and boards.one_of(board, ident)["w"] == "battery"
    assert boards.one_of(board, ident)["when"]["kind"] == "hours"
    timed = _item("w1", "links", set={"links": [_link(_hours("09:00", "12:00"))]})
    board, ident, _ = studio_place.join(_board(timed), "w1", widgets.get("clock"))
    assert "when" not in board["items"][0] and boards.one_of(board, ident)["w"] == "clock"          # (the link's own hours do it)
    words = studio_place.words_for(_item("w1", "clock", more=[{"id": "w2", "w": "weather", "set": {}}]), WED, str)
    assert words["w1"].startswith("All the time") and words["w2"].startswith("Never")


def test_who_stays_alone_has_the_whole_day_again(studio):
    _put(studio, _item("w1", "clock", "0.5x1"))
    studio.join((studio.on, "w1"), widgets.get("weather"))
    studio.leave(studio.on, boards.turns(studio.now["items"][0])[1]["id"])
    assert studio.now["items"][0] == _item("w1", "clock", "0.5x1") and "all the time again" in str(studio.hint.stringValue())
    _put(studio, {**MEET, "when": _hours("08:00", "12:00")})
    studio.leave(studio.on, "w2")
    assert studio.now["items"][0]["when"] == _hours("08:00", "12:00")       # (hours of the user's own stay)
    _put(studio, {**MEET, "more": [{"id": "w2", "w": "weather", "set": {}, "when": _hours("14:00", "15:00")}]})
    studio.leave(studio.on, "w2")
    assert studio.now["items"][0]["when"] == _hours("09:00", "12:00")


def test_the_morning_goes_back_in_whatever_order_the_others_leave(studio):
    def start():
        _put(studio, _item("w1", "clock"))
        for name in ("weather", "battery"):
            studio.join((studio.on, "w1"), widgets.get(name))
        return {one["w"]: one["id"] for one in boards.turns(studio.now["items"][0])}
    ids = start()
    studio.leave(studio.on, ids["weather"])
    left = boards.turns(studio.now["items"][0])
    assert [(one["w"], one["when"]["kind"]) for one in left] == [("battery", "hours"), ("clock", "always")]
    assert "Clock shows at all other hours again" in str(studio.hint.stringValue())
    studio.leave(studio.on, ids["battery"])
    assert studio.now["items"][0] == _item("w1", "clock")
    ids = start()
    studio.leave(studio.on, ids["battery"])
    assert [one["when"]["kind"] for one in boards.turns(studio.now["items"][0])] == ["hours", "always"]
    studio.leave(studio.on, ids["weather"])
    assert studio.now["items"][0] == _item("w1", "clock")
    assert studio_place.leave(studio.now, "nobody") == (studio.now, "")


def test_quick_links_come_before_a_widget_that_is_always_there(studio):
    _put(studio, _item("w1", "clock"))
    studio.join((studio.on, "w1"), quick.WIDGET)
    place, = studio.now["items"]
    assert [(one["w"], one["when"]["kind"]) for one in boards.turns(place)] == [("links", "always"), ("clock", "always")]
    assert studio.which == place["id"] and studio.board.items[place["id"]].widget.id == "links"          # (its options show: a link is added there)
    assert notch_board.whose_turn(place, WED)["w"] == "clock"
    studio.set_option((studio.on, place["id"]), "links", lambda now: [_link(_hours("09:00", "12:00"))])
    place, = studio.now["items"]
    assert [notch_board.whose_turn(place, _at(at))["w"] for at in ("08:00", "10:00", "13:00")] == ["clock", "links", "clock"]
    studio.leave(studio.on, place["id"])
    assert studio.now["items"][0] == _item("w1", "clock")
    board = _board(_item("w1", "clock", when=studio_place.LENT, more=[{"id": "w2", "w": "links", "set": {}}]))
    assert "when" not in studio_place.leave(board, "w2")[0]["items"][0]


def test_a_new_link_in_a_shared_place_has_hours_and_one_without_says_so(studio):
    _put(studio, _item("w1", "clock"))
    studio.join((studio.on, "w1"), quick.WIDGET)
    ident = studio.which
    studio.open_link(ident, "new")
    assert studio.asking.one["when"] == _hours("09:00", "12:00")
    studio.asking.end(False)
    studio.set_option((studio.on, ident), "links", lambda now: [_link(_hours("09:00", "12:00"))])
    assert "never" not in str(studio.hint.stringValue())
    studio.set_option((studio.on, ident), "links", lambda now: [_link()])
    assert "so Clock never shows here" in str(studio.hint.stringValue())
    _put(studio, _item("w1", "links"))
    studio.select("w1")
    studio.open_link("w1", "new")
    assert studio.asking.one["when"] == hours.ALWAYS                        # (it has the place for itself)
    studio.asking.end(False)


@pytest.mark.parametrize("before, own, after, start", [
    ([], None, True, "09:00"), ([_hours("09:00", "12:00")], None, True, "12:00"), ([_hours("11:00", "14:00")], None, True, "14:00"),
    ([], _hours("14:00", "18:00"), True, None), ([_hours("09:00", "12:00")], None, False, None)])
def test_a_new_link_begins_with_hours_in_which_it_shows(before, own, after, start):
    every = [{"id": f"b{n}", "w": "clock", "set": {}, "when": when} for n, when in enumerate(before)]
    every += [{"id": "l", "w": "links", "set": {}, **({"when": own} if own else {})}] + [{"id": "z", "w": "weather", "set": {}}] * after
    item, = _board({**every[0], "size": "1x1", "more": every[1:]})["items"]
    when = studio_place.link_hours(item, "l", WED.date())
    assert (when or {}).get("from") == start
    one = next(one for one in boards.turns(item) if one["id"] == "l")
    one = {**one, "set": {"links": [_link(when)]}}
    item, = _board({**every[0], "size": "1x1", "more": [one if e["id"] == "l" else e for e in every[1:]]} if every[0]["id"] != "l" else
                   {**one, "size": "1x1", "more": every[1:]})["items"]
    shown = {notch_board.whose_turn(item, _at(f"{h:02}:30"))["w"] for h in range(24) if notch_board.whose_turn(item, _at(f"{h:02}:30"))}
    assert "links" in shown and ("weather" in shown or not after)


def test_a_new_link_leaves_the_others_and_their_links_their_hours():
    clock = {"id": "c", "w": "clock", "set": {}, "when": _hours("09:00", "12:00")}
    last = {"id": "z", "w": "weather", "set": {}}
    item, = _board(_item("l", "links", more=[clock, last]))["items"]
    assert studio_place.link_hours(item, "l", WED.date())["from"] == "12:00"
    item, = _board(_item("k", "links", set={"links": [_link(_hours("09:00", "12:00"))]}, more=[{"id": "l", "w": "links", "set": {}}, last]))["items"]
    assert studio_place.link_hours(item, "l", WED.date())["from"] == "12:00"


def test_hours_the_user_chose_are_never_taken_back(studio):
    own = _hours("09:00", "12:00")
    more = [{"id": "w2", "w": "weather", "set": {}, "when": _hours("14:00", "15:00")}, {"id": "w3", "w": "links", "set": {}}]
    _put(studio, _item("w1", "clock", when=own, more=more))
    studio.leave(studio.on, "w3")
    assert [one["when"] for one in boards.turns(studio.now["items"][0])] == [own, _hours("14:00", "15:00")]
    _put(studio, _item("w1", "clock"))
    studio.join((studio.on, "w1"), widgets.get("weather"))
    assert studio.now["items"][0]["when"] == studio_place.LENT == hours.clean_when(studio_place.LENT)
    picker = _named(studio.side, AppKit.NSDatePicker, "To")
    for hour in (13, 12):                                                   # (chosen by hand, though it is noon again)
        picker.setDateValue_(AppKit.NSDate.dateWithTimeIntervalSince1970_(dt.datetime(2024, 1, 1, hour, 0).timestamp()))
        picker.target().fire_(picker)
    assert studio.now["items"][0]["when"] == own
    studio.leave(studio.on, boards.turns(studio.now["items"][0])[1]["id"])
    assert studio.now["items"][0] == _item("w1", "clock", when=own)


def test_quick_links_without_links_wait_for_some():
    item = _item("w1", "links", more=[{"id": "w2", "w": "weather", "set": {}}])
    words = studio_place.words_for(item, WED, str)
    assert words == {"w1": "While it has something to show", "w2": "At all other hours · now"}
    board, *_ = studio_place.join(_board(_item("w1", "links")), "w1", widgets.get("weather"))
    assert [one["when"]["kind"] for one in boards.turns(board["items"][0])] == ["always", "always"]


def test_no_more_links_than_there_is_room_for(studio):
    links = [_link({"kind": "until", "until": 1.0}, f"l{n}") for n in range(spots.MOST)]
    _put(studio, _item("w1", "links", "1x1", set={"links": links}))
    studio.select("w1")
    studio.open_link("w1", "new")
    assert studio.asking is None and str(spots.MOST) in str(studio.hint.stringValue())
    studio.hint.setStringValue_("")
    studio.open_link("w1", "")                                              # (nobody asked for one more)
    assert studio.asking is None and str(studio.hint.stringValue()) == ""


def test_taking_a_shared_place_off_says_how_many_went(studio):
    for kept in (False, True):                                              # (kept: it was moved about before it left the notch)
        _put(studio, MEET, _item("w5", "counter"))
        x, y, w, h = studio.box("w1")
        studio.down(x + w / 2, y + h / 2)
        studio.held.update(moved=True, out=True, **({"kept": True} if kept else {}))
        studio.up(x + w / 2, y + h / 2)
        assert [one["id"] for one in studio.now["items"]] == ["w5"] and "2 widgets" in str(studio.hint.stringValue())


def test_only_the_hours_of_every_week_are_shared():
    day = {"kind": "day", "from": "09:00", "to": "12:00", "date": "2026-09-09"}
    board = _board(_item("w1", "clock", when=day, more=[{"id": "w2", "w": "weather", "set": {}, "when": {"kind": "until", "until": 1.0}},
                                                        {"id": "w3", "w": "battery", "set": {}, "when": _hours("09:00", "12:00")}]))
    given = boards.read_shared(boards.shared(board))["items"][0]
    assert [(one["w"], one["when"]["kind"]) for one in boards.turns(given)] == [("battery", "hours")] and given["size"] == "1x1"
    assert hours.clean_when({**day, "date": "9999-12-31"}) == hours.ALWAYS
    alone = boards.read_shared(boards.shared(_board(_item("w1", "clock", when=day))))["items"][0]
    assert alone["w"] == "clock" and "when" not in alone                    # (nothing else is there: it stays)
    one_day = _board(_item("w1", "battery", when=day, more=[{"id": "w2", "w": "clock", "set": {}}]))
    assert [one["w"] for one in boards.turns(boards.read_shared(boards.shared(one_day))["items"][0])] == ["clock"]


def test_links_that_were_not_shared_leave_their_place_to_the_next():
    mine = _board(_item("w1", "links", set={"links": [_link(_hours("09:00", "12:00"))]}, more=[{"id": "w2", "w": "weather", "set": {}}]))
    given = boards.read_shared(boards.shared(mine))["items"][0]
    assert given["w"] == "links" and given["set"] == {} and notch_board.whose_turn(given, WED)["w"] == "weather"
    assert [spans for _, spans in studio_place.lanes(given, WED.date())] == [[(0.0, 1.0)]]
    assert notch_board.whose_turn(_item("w1", "links"), WED)["w"] == "links"                    # (alone it says "Add a link")


@pytest.mark.parametrize("name", sorted(one.id for one in widgets.every()))
def test_a_look_at_another_hour_leaves_what_was_read_alone(studio, name):
    size = widgets.get(name).sizes[0]
    _put(studio, _item("w1", name, size, when=_hours("00:00", "00:00"), more=[{"id": "w2", "w": name, "set": {}}]))
    studio.select("w1")
    one = studio.board.items["w1"]
    for state in ({}, dict(one.widget.sample())):
        one.state = state
        one.draw()
        before = [str(p.block) for p in one.view.placed]
        studio.look_at_place("w1", dt.datetime(2026, 12, 30, 10, 0))
        assert one.state is state and not any("problem" in str(p.block) for p in one.view.placed)
        if name != "links":
            assert [str(p.block) for p in one.view.placed] == before
        studio.look_at_place("w1", None)
        assert one.at is None and studio.peek is None


def test_the_look_at_another_hour_ends_when_its_line_goes(studio):
    _put(studio, MEET)
    studio.select("w1")
    line, = _all(studio.side, link_editor.MintDayLine)
    line.move(15 / 24)
    assert studio.board.items["w1"].widget.id == "weather"
    studio._inspector()
    assert studio.peek is None and studio.board.items["w1"].widget.id == "clock"


def test_the_rows_and_the_line_follow_the_hours_that_are_set(studio):
    _put(studio, MEET)
    studio.select("w1")
    line, = _all(studio.side, link_editor.MintDayLine)
    row = _all(studio.side, link_editor.MintLinkRow)[0]
    assert "12:00" in str(row.words.stringValue()) and line.lanes[0][1] == [(9 / 24, 12 / 24)]
    picker = _named(studio.side, AppKit.NSDatePicker, "To")
    picker.setDateValue_(AppKit.NSDate.dateWithTimeIntervalSince1970_(dt.datetime(2024, 1, 1, 15, 0).timestamp()))
    picker.target().fire_(picker)
    assert picker.window() is not None                                      # (the options were not made anew under the fingers)
    assert quick.clock(_at("15:00")) in str(row.words.stringValue()) and quick.clock(_at("15:00")) in str(row.accessibilityLabel())
    assert line.lanes[0][1] == [(9 / 24, 15 / 24)]


def test_each_later_one_gets_an_hour_of_its_own():
    board = _board(_item("w1", "clock"))
    for name in ("weather", "battery", "counter"):
        board, *_ = studio_place.join(board, "w1", widgets.get(name))
    assert [(one["w"], one["when"].get("from"), one["when"].get("to")) for one in boards.turns(board["items"][0])] == [
        ("clock", "09:00", "12:00"), ("battery", "12:00", "13:00"), ("counter", "13:00", "14:00"), ("weather", None, None)]

    def hour(start, end):
        return studio_place._free_hour([{"id": "a", "w": "clock", "set": {}, "when": _hours(start, end)}], WED.date())
    assert hour("00:00", "00:00")["from"] == "12:00" and hour("12:00", "23:00")["to"] == "00:00"


def test_one_that_shows_is_never_called_never(monkeypatch):
    item = _item("w1", "links", set={"links": [_link()]}, more=[{"id": "w2", "w": "battery", "set": {}}])
    assert studio_place.words_for(item, WED, str)["w2"].startswith("Never")
    monkeypatch.setattr(quick, "hidden", lambda: {"a": WED.timestamp() + 3600})
    assert studio_place.words_for(item, WED, str)["w2"] == "While Quick links has nothing to show · now"


def test_the_hint_knows_how_many_links_the_look_shows():
    links = [_link(ident=f"l{n}") for n in range(12)]
    for size in quick.WIDGET.sizes:
        for look in ("cards", "icons", ""):
            chosen, one = quick.WIDGET.chosen({"links": links, "look": look}), kit.Size.of(size)
            card = kit.check(quick.WIDGET.card({"now": WED}, one, chosen))
            shown = json.dumps(card).count('"t": "launch"')
            assert quick.WIDGET.holds(one, chosen) == ("links", shown), (size, look)


def test_who_comes_after_a_press_is_read_at_once(quiet, monkeypatch):
    read = []
    monkeypatch.setattr(notch_board.Item, "read", lambda self: read.append(self.widget.id))
    kept = {}
    monkeypatch.setattr(quick, "hidden", lambda: kept)
    board = notch_board.Board(lambda: True)
    board.show(_board(_item("w1", "links", set={"links": [_link()]}, more=[{"id": "w2", "w": "battery", "set": {}}])))
    one = board.items["w1"]
    one.after()
    assert one.widget.id == "links" and read == []                          # (still its turn: nothing is asked for)
    kept["a"] = 4e9
    one.after()
    assert board.items["w1"].widget.id == "battery" and read == ["battery"]
    board.drop()


def test_the_corner_wins_over_the_dots(studio):
    _put(studio, _item("w1", "clock", "0.5x0.5", more=[{"id": f"w{n}", "w": "weather", "set": {}} for n in range(2, 6)]))
    x, y, w, h = studio.box("w1")
    studio.select("w1")
    for dx in range(-8, 9, 4):
        studio.down(x + w - 6 + dx, y + h - 6)
        assert studio.held["what"] == "size"
        studio.up(x + w - 6 + dx, y + h - 6)


def test_a_group_keeps_what_the_user_added_to_a_place(monkeypatch):
    ready = next(one for one in moments.ready() if one["items"])
    first, *rest = ready["items"]
    group = moments.clean({**ready, "items": [{**first, "more": [{"id": "mine", "w": "clock", "set": {}}]}, *rest]})
    monkeypatch.setattr(moments, "_works", lambda widget: False)
    shown = moments.on_home(group, home.now())["items"]
    assert [(one["id"], one["w"], one["size"]) for one in shown] == [("mine", "clock", first["size"])]
    monkeypatch.setattr(moments, "_works", lambda widget: True)
    assert moments.on_home(group, home.now())["items"] == group["items"]


def test_voiceover_hears_about_the_others(studio):
    _put(studio, MEET)
    said, = [str(e.accessibilityLabel()) for e in studio.spoken()]
    assert said == "Clock, Icon, takes turns with Weather"


def test_nothing_of_it_stays_in_memory(quiet, monkeypatch):
    monkeypatch.setattr(notch_studio.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    prefs.set("notch_mode", True)
    with objc.autorelease_pool():
        one = notch_studio.Studio()
        one._build()
        one.refresh()
        _put(one, MEET, _item("w5", "links", "0.5x0.5"))
        one.select("w1")
        one.next_turn("w1")
        kept = [weakref.ref(x) for x in (one.board, one.board.items["w1"])]
        one.closed()
    gc.collect()
    assert [ref() for ref in kept] == [None, None]
