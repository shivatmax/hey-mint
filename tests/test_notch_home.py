# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Home in the notch as the user made it: what is stored, what the notch shows, and arranging it in "Customize your notch"."""
import datetime as dt
import itertools
import json
import threading
import types

import AppKit
import pytest

from mint import widgets
from mint.core import own_settings, prefs
from mint.ui import home_stage, notch, notch_battery, notch_board, notch_calendar, notch_studio, settings
from mint.widgets import boards, home


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """Nothing is read from this Mac, and changes are heard at once."""
    monkeypatch.setattr(prefs, "_listeners", [])
    monkeypatch.setattr(prefs, "_notify", prefs._tell)
    monkeypatch.setattr(notch_board, "_listening", [])
    monkeypatch.setattr(notch_board, "_home_pane", None)
    monkeypatch.setattr(notch_board, "_home_kept", {"of": None, "home": None})
    monkeypatch.setattr(notch_board, "threading", types.SimpleNamespace(
        Lock=threading.Lock, Thread=lambda target, **k: types.SimpleNamespace(start=lambda: None)))
    for module in (notch_board, notch_studio):
        monkeypatch.setattr(module.AppHelper, "callAfter", lambda fn, *a: fn(*a))
        monkeypatch.setattr(module.AppHelper, "callLater", lambda *a: None)
    may = {"calendar": False, "battery": True}
    monkeypatch.setattr(notch_calendar, "available", lambda: may["calendar"])
    monkeypatch.setattr(notch_battery, "available", lambda: may["battery"])
    for module in (notch_calendar, notch_battery):
        monkeypatch.setattr(module, "view", lambda w, h: (AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h)), lambda *a: None))
    monkeypatch.setattr(notch_calendar, "make", lambda w, h: (*notch_calendar.view(w, h), lambda: None))
    prefs.set("notch_mode", True)
    return may


@pytest.fixture
def studio():
    one = notch_studio.Studio()
    one._build()
    one.on = home.ID
    one.refresh()
    yield one
    one.closed()


def _item(w, size, n):
    return {"id": f"w{n}", "w": w, "size": size, "set": {}}


# --- what is stored ----------------------------------------------------------------------------------------------------------------

def test_home_is_as_it_always_was_until_it_is_changed():
    now = home.now()
    assert now["side"] == "calendar" and now["buttons"] == [key for key, _, _ in home.BUTTONS]
    home.save(now)
    assert prefs.get(home.PREF) == {} and prefs.get(home.ROUND) is None       # nothing is written for nothing


@pytest.mark.parametrize("stored", [
    None, [], "x", {"cols": 9}, {"cols": [3]}, {"cols": True, "items": "x"}, {"items": [1, {"w": "clock"}], "side": ["none"], "buttons": "mic"},
    {"items": [], "buttons": ["mic", "mic", 5, "gone", ["x"]], "side": "moon"}])
def test_whatever_was_stored_is_a_home(stored):
    now = home.clean(stored)
    assert now["cols"] in home.COLS and 2 <= now["rows"] <= home.MOST_ROWS and home.fits(now)
    assert now["side"] in dict(home.SIDES) and set(now["buttons"]) <= {key for key, _, _ in home.BUTTONS}
    assert len(now["buttons"]) == len(set(now["buttons"])) and json.dumps(now)


def test_no_widget_is_ever_on_mints_place_and_too_many_are_left_out():
    now = home.clean({"cols": 3, "items": [_item("clock", size, n) for n, size in enumerate(["2x1", "1x1", "1x2", "3x1", "2x2", "1x1", "4x1"])]})
    cells = [(c + i, r + j) for _, c, r, w, h in notch_board.pack(now) for i in range(w) for j in range(h)]
    assert not set(cells) & home.MINT and len(cells) == len(set(cells)) and max(r for _, r in cells) < home.MOST_ROWS
    assert len(now["items"]) < 7


def test_the_calendar_switch_that_was_off_becomes_the_battery():
    old = {"notch_calendar": False, "display_version": prefs.DISPLAY_VERSION, prefs.UNLOAD_NEVER_KEY: True, "mint_parts": {}}
    assert prefs._migrate(old) and old["notch_home_side"] == "battery"
    old["notch_home_side"] = "calendar"                                        # chosen since: it stays
    assert not prefs._migrate(old) and old["notch_home_side"] == "calendar"
    new = {}
    prefs._migrate(new)
    assert "notch_home_side" not in new


def test_settings_and_voice_know_what_can_be_beside_mint():
    assert [row[0] for row in settings.HOME_SIDES] == [key for key, _ in home.SIDES]
    assert [row[1] for row in settings.HOME_SIDES] == [title for _, title in home.SIDES]
    assert own_settings.find("calendar in the notch").key == home.SIDE


# --- the notch ---------------------------------------------------------------------------------------------------------------------------

def _notch(monkeypatch):
    one = notch.Notch()
    one.hud = types.SimpleNamespace(_state="sleeping", _activity=None)
    one.nh, one.nw, one.tab = 32.0, 185.0, "home"
    one.face_center = (330.0, 844.0)
    monkeypatch.setattr(one, "_scene_shown", False, raising=False)
    one.buttons = [("stop.fill", "stop"), *((symbol, key) for key, symbol, _ in home.BUTTONS)]
    return one


def test_the_notch_is_as_big_as_home_needs(monkeypatch, quiet):
    one = _notch(monkeypatch)
    assert one._side_kind() == "battery" and one._home_w() == notch.HOME_W and one._body_h() == notch.BODY_H
    quiet["calendar"] = True
    one._side_to_calendar()                                                    # just allowed: at once
    assert one._side_kind() == "calendar" and one._home_w() == notch.HOME_W
    prefs.set(home.SIDE, "none")
    assert one._side_kind() == "none" and one._home_w() == one.alone_w() > notch.PLAYER_W + 32
    prefs.set(home.SIDE, "widgets")
    prefs.set(home.PREF, {"cols": 3, "items": [_item("clock", "1x1", 1)]})
    assert one._home_w() == 3 * notch_board.HOME_CELL + 2 * notch_board.GAP + 32 and one._body_h() == notch.BODY_H
    narrow = one._home_w()
    prefs.set(home.PREF, {"cols": 4, "items": [_item("clock", "4x1", 1), _item("clock", "2x2", 2)]})
    assert narrow < one._home_w() < notch.WIN_W and one._body_h() == notch.BODY_H + notch_board.CELL_H + notch_board.GAP
    one.tab = "search"
    assert one._home_w() == notch.HOME_W and one._body_h() == notch.BODY_H


@pytest.mark.parametrize("side", ["battery", "widgets", "none"])
def test_mints_pane_and_the_widgets_beside_it_do_not_touch(monkeypatch, side):
    one = _notch(monkeypatch)
    prefs.set(home.SIDE, side)
    left, edge = one._home_left(), (notch.WIN_W - one._home_w()) / 2
    assert edge + 15 <= left and left + notch.PLAYER_W <= notch.WIN_W - edge - 15
    assert one._face_target("pane")[0] > left
    if side == "widgets":
        first = min(c for _, c, r, _, _ in notch_board.pack(home.now()) if r < 2)
        assert left + notch.PLAYER_W < edge + 16 + first * (notch_board.HOME_CELL + notch_board.GAP)


def test_the_round_buttons_are_the_chosen_ones_in_their_order(monkeypatch):
    one = _notch(monkeypatch)
    assert [key for _, key in one._row()] == [key for key, _, _ in home.BUTTONS]
    prefs.set(home.ROUND, ["settings", "chat", "mic"])
    assert [key for _, key in one._row()] == ["settings", "chat", "mic"]
    one.hud._state = "speaking"
    assert [key for _, key in one._row()] == ["stop", "settings", "chat", "mic"]          # stop can't be taken away
    prefs.set(home.ROUND, [])
    assert [key for _, key in one._row()] == ["stop"]
    one.hud._state = "sleeping"
    assert one._row() == []


def test_the_buttons_symbols_are_the_ones_the_notch_has():
    import inspect
    built = inspect.getsource(notch.Notch)
    assert all(f'("{symbol}", ' in built for _, symbol, _ in home.BUTTONS)


def test_a_click_beside_the_widgets_goes_through_to_mints_buttons():
    prefs.set(home.SIDE, "widgets")
    pane = notch_board.HomePane()
    box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 900, 300))
    box.addSubview_(pane.view)
    h = pane.view.frame().size.height
    assert pane.view.hitTest_(AppKit.NSMakePoint(40, h - 100)) is None                        # over Mint
    assert pane.view.hitTest_(AppKit.NSMakePoint(2 * (notch_board.HOME_CELL + notch_board.GAP) + 30, h - 30)) is not None
    pane.board.drop()


def test_homes_widgets_follow_the_setting():
    prefs.set(home.SIDE, "widgets")
    view, update = notch_board.home_view()
    pane = notch_board._home_pane
    assert [one.widget.id for one in pane.board.items.values()] == [i["w"] for i in home.USUAL]
    prefs.set(home.PREF, {"cols": 3, "items": [_item("clock", "1x1", 9)]})
    assert [one.widget.id for one in pane.board.items.values()] == ["clock"]
    assert view.frame().size.width == notch_board.home_width()
    prefs.set(home.PREF, {"cols": 3, "items": []})
    assert pane.board.empty.frame().origin.x >= notch.PLAYER_W                                 # the words are not over Mint
    pane.board.drop()


# --- arranging it --------------------------------------------------------------------------------------------------------------------------

def _middle(studio, ident):
    x, y, w, h = studio.box(ident)
    return x + w / 2, y + h / 2


def test_home_is_the_first_in_the_bar_and_has_no_name_to_change(studio):
    names = [str(v.title()) for v in studio.bar.subviews() if isinstance(v, AppKit.NSButton) and v.title() not in ("", "Button")]
    assert names == ["Save", "Versions"] and studio.dots is None
    assert not any(isinstance(v, AppKit.NSTextField) and v.isEditable() for v in studio.bar.subviews())
    assert not studio.side.isHidden() and not studio.mint.view.isHidden() and studio.board.view.isHidden()
    studio.pick(boards.all_boards()[0]["id"])
    assert studio.mint.view.isHidden() and not studio.board.view.isHidden() and studio.side.isHidden() and studio.dots is not None


@pytest.mark.parametrize("side", [key for key, _ in home.SIDES])
@pytest.mark.parametrize("battery", [True, False])
def test_the_stage_is_as_wide_as_the_notch(studio, monkeypatch, quiet, side, battery):
    quiet["battery"] = battery
    studio.set_home("side", lambda _: side)
    assert prefs.get(home.SIDE) == side or side == "calendar"
    assert studio.notch_size()[0] == _notch(monkeypatch)._home_w()
    assert studio.notch_size()[0] < notch_studio.W - 100
    assert studio._can_pull() == (side == "widgets")


@pytest.mark.parametrize("calendar, stays", [(True, "week"), (False, "battery")])
def test_the_first_widget_comes_beside_what_was_there_and_undo_takes_it_back(studio, quiet, calendar, stays):
    quiet["calendar"] = calendar
    studio.put_on(widgets.get("clock"))
    assert studio.now["side"] == "widgets" and [i["w"] for i in studio.now["items"]] == [stays, "clock"]
    assert boards.all_boards()[0]["items"] and prefs.get(boards.PREF) == []                    # the boards were not touched
    studio.undo()
    assert studio.now["side"] == "calendar" and studio.on == home.ID
    studio.undo(True)
    assert studio.now["side"] == "widgets" and [i["w"] for i in studio.now["items"]] == [stays, "clock"]


def test_the_week_stays_large_while_what_is_added_has_room(studio, quiet):
    quiet["calendar"] = True
    studio.put_on(widgets.get("week"))                                      # the week itself: no second one
    assert [(i["w"], i["size"]) for i in studio.now["items"]] == [("week", "2x2")]
    studio.undo()
    prefs.set(home.PREF, {"cols": 4, "items": [_item("clock", "2x1", 1), _item("clock", "2x1", 2), _item("clock", "2x1", 3)]})
    studio.put_on(widgets.get("timer"))
    assert [(i["w"], i["size"]) for i in studio.now["items"]][0] == ("week", "2x2")
    assert studio.now["items"][-1]["w"] == "timer" and home.fits(studio.now)


def test_on_a_narrow_home_the_week_stays_beside_mint(studio, quiet):
    quiet["calendar"] = True
    prefs.set(home.PREF, {"cols": 3})
    studio.put_on(widgets.get("clock"))
    assert studio.now["cols"] == 3 and [i["w"] for i in studio.now["items"]] == ["week", "clock"]
    assert boards.pack(studio.now["items"], 3, home.MINT)[0][1:] == (2, 0, 1, 2)


@pytest.mark.parametrize("cols, there, place", [
    (3, [], (2, 0, 1, 2)), (4, [], (2, 0, 2, 2)),
    (4, [("clock", "1x1"), ("clock", "1x1")], (2, 1, 2, 2)),               # no size has room at the top: it comes large
    (4, [("clock", "2x1"), ("clock", "2x1")], (0, 2, 2, 2))])
def test_the_week_comes_beside_mint_when_it_can(studio, quiet, cols, there, place):
    quiet["calendar"] = True
    kept = {"items": [_item(w, size, n + 1) for n, (w, size) in enumerate(there)]} if there else {}
    prefs.set(home.PREF, {"cols": cols, **kept})
    studio.put_on(widgets.get("week"))
    packed = boards.pack(studio.now["items"], cols, home.MINT)
    assert [tuple(p[1:]) for p in packed if p[0]["w"] == "week"] == [place]


def test_the_week_and_the_battery_are_only_left_out_when_there_is_no_room(studio, quiet):
    prefs.set(home.PREF, {"cols": 3, "items": [_item("clock", "2x1", 1)]})                    # the battery is beside Mint
    quiet["calendar"] = False
    studio.put_on(widgets.get("week"))
    assert sorted(i["w"] for i in studio.now["items"]) == ["battery", "clock", "week"] and home.fits(studio.now)
    for sizes in itertools.product(["1x1", "2x1", "3x1"], repeat=3):
        now = home.clean({"side": "widgets", "cols": 3, "items": [_item("clock", size, n + 1) for n, size in enumerate(sizes)]})
        new, ident = home.add(now, widgets.get("week"))
        possible = [boards.add(now, widgets.get("week"), None, size)[0] for size in ("2x2", "1x2")]
        assert ident and home.fits(new) == any(map(home.fits, possible)), sizes


@pytest.mark.parametrize("cols", [3, 4])
@pytest.mark.parametrize("shown", ["calendar", "battery"])
def test_what_was_beside_mint_only_goes_for_something_else(monkeypatch, cols, shown):
    """Every way the widgets kept from earlier can fill Home, and a new one of each kind of size."""
    was, stored = home.AS_WIDGET[shown], []
    monkeypatch.setattr(home, "own_items", lambda: stored)
    base = home.clean({"side": shown, "cols": cols, "items": []})
    for sizes in itertools.chain.from_iterable(itertools.product(["1x1", "2x1", "3x1", "2x2"], repeat=n) for n in range(5)):
        stored = [_item("clock", size, n + 1) for n, size in enumerate(sizes)]
        plain = {**base, "side": "widgets", "items": stored}
        if not home.fits(plain):
            continue
        with_was = [b for b in (boards.add(plain, widgets.get(was), 0, size)[0] for size in home._sizes(widgets.get(was))) if home.fits(b)]
        for new in ("clock", "calendar", "counter"):
            new = widgets.get(new)
            kept, said = home.with_widgets(base, shown, new)
            after, there = home.add(kept, new)[0], was in [i["w"] for i in kept["items"]]
            assert said == there and home.fits(kept), sizes
            if any(home.fits(home.add(b, new)[0]) for b in with_was):
                assert there and home.fits(after), sizes                    # both have room: both are there
            elif not home.fits(home.add(plain, new)[0]):
                assert there == bool(with_was), sizes                       # the new one has none: what was there stays if it can
            else:
                assert not there and home.fits(after), sizes                # only the new one has: it says so


@pytest.mark.parametrize("cols", [3, 4])
@pytest.mark.parametrize("shown", ["calendar", "battery"])
def test_what_was_beside_mint_can_be_added_itself_whenever_it_fits(studio, quiet, cols, shown):
    quiet["calendar"] = shown == "calendar"
    was = widgets.get(home.AS_WIDGET[shown])
    for sizes in itertools.chain.from_iterable(itertools.product(["1x1", "2x1", "3x1", "2x2"], repeat=n) for n in range(1, 4)):
        stored = [_item("clock", size, n + 1) for n, size in enumerate(sizes)]
        plain = home.clean({"side": "widgets", "cols": cols, "items": stored})
        if not home.fits(plain):
            continue
        prefs.set(home.PREF, {"cols": cols, "items": stored})
        prefs.set(home.SIDE, shown)
        studio.put_on(was)
        fits = any(home.fits(boards.add(plain, was, at, size)[0]) for at in (0, None) for size in home._sizes(was))
        assert (was.id in [i["w"] for i in studio.now["items"]] and studio.now["side"] == "widgets") == fits, sizes
        assert home.fits(studio.now) if fits else studio.now["side"] == shown, sizes


def test_dragged_to_a_place_the_week_is_as_large_as_it_can_be_there(studio, quiet):
    quiet["calendar"] = True
    now = home.clean({"side": "widgets", "cols": 4, "items": [_item("clock", "1x1", 1)]})
    assert home.add(now, widgets.get("week"), 0)[0]["items"][0]["size"] == "2x2"
    assert home.add(now, widgets.get("week"))[0]["items"][1]["size"] == "1x2"


@pytest.mark.parametrize("cols, items, there", [
    (4, [("clock", "4x1"), ("clock", "4x1")], ["week", "clock", "clock", "clock"]),         # the last rows are full: beside the week
    (3, [("clock", "3x1"), ("clock", "3x1")], ["clock", "clock", "clock"])])                # no room for both: it says so
def test_the_calendar_never_goes_away_without_a_word(studio, quiet, cols, items, there):
    quiet["calendar"] = True
    prefs.set(home.PREF, {"cols": cols, "items": [_item(w, size, n + 1) for n, (w, size) in enumerate(items)]})
    studio.put_on(widgets.get("clock"))
    assert [i["w"] for i in studio.now["items"]] == there and home.fits(studio.now)
    assert (studio.hint.stringValue() == notch_studio.NO_ROOM["calendar"]) == ("week" not in there)
    assert "week" not in there or studio.now["items"][0]["size"] == "1x2"                       # (it got smaller for that)


def test_the_gallery_shows_the_week_with_its_dates(studio):
    studio._fill("")
    week = next(tile for tile in studio.tiles if tile.widget.id == "week")
    said = [p.block.get("words") for p in week.view.placed]
    assert {"7", "8", "9", "10", "13"} <= set(said) and "W" in said


def test_a_calendar_that_cannot_be_made_says_so(quiet, monkeypatch):
    quiet["calendar"] = True

    def broken(w, h):
        raise RuntimeError("no")
    monkeypatch.setattr(notch_calendar, "make", broken)
    board = notch_board.Board()
    board.show(home.clean({"side": "widgets", "cols": 4, "items": [_item("week", "2x2", 1)]}))
    assert any("problem" in str(p.block.get("words")) for p in board.items["w1"].view.placed)


class _Swipe:
    def __init__(self, dx, dy, phase=AppKit.NSEventPhaseChanged):
        self.x, self.y, self.p = dx, dy, phase

    scrollingDeltaX = lambda self: self.x                                    # noqa: E731
    scrollingDeltaY = lambda self: self.y                                    # noqa: E731
    phase = lambda self: self.p                                              # noqa: E731
    momentumPhase = lambda self: 0                                           # noqa: E731
    hasPreciseScrollingDeltas = lambda self: True                            # noqa: E731


@pytest.mark.parametrize("tall", [True, False])
def test_scrolling_over_the_week_scrolls_a_board_that_is_taller_than_the_notch(monkeypatch, tall):
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    one, got = notch_calendar.CalendarView(338.0, 128.0), []
    board = types.SimpleNamespace(tall=tall, scrollWheel_=got.append)
    monkeypatch.setattr(one, "view", types.SimpleNamespace(enclosingScrollView=lambda: board))
    first, began = one.first, AppKit.NSEventPhaseBegan
    for event in (_Swipe(0, 0, began), _Swipe(0, 30), _Swipe(3, 30)):        # up and down over the days
        one.wheel(event)
    assert (len(got) == 3) is tall and (one.first == first) is tall
    got.clear()
    first = one.first
    for event in (_Swipe(0, 0, began), _Swipe(30, 1), _Swipe(30, 1)):        # sideways: other days, whatever the board is
        one.wheel(event)
    assert len(got) == 1 and one.first != first                              # (the board only heard that a swipe began)
    got.clear()
    events = _Swipe(0, 0, began), _Swipe(-30, 1), _Swipe(-30, 1)             # sideways over the events: the next board
    assert [one.for_board(e, False) for e in events] == [False, True, True] and got == list(events)
    got.clear()
    events = _Swipe(0, 0, began), _Swipe(0, 9)
    assert [one.for_board(e, True) for e in events] == [False, False] and got == [events[0]]       # more events than fit: the list's own
    got.clear()
    assert one.for_board(_Swipe(0, 9, began), True) is False and not got     # begun with a movement: only one of them moves


def test_a_swipe_to_the_next_board_does_not_stop_the_scrolling_after_it(monkeypatch):
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    one, board = notch_calendar.CalendarView(338.0, 128.0), notch_board.Board(swiped=lambda way: None)
    board.view.tall = True
    monkeypatch.setattr(one, "view", types.SimpleNamespace(enclosingScrollView=lambda: board.view))
    monkeypatch.setattr(notch_board.objc, "super", lambda *a: types.SimpleNamespace(scrollWheel_=lambda e: None))
    began = AppKit.NSEventPhaseBegan
    for event in (_Swipe(0, 0, began), _Swipe(60, 0)):
        board.view.scrollWheel_(event)
    assert board.view.told and board.view.sideways
    for event in (_Swipe(0, 0, began), _Swipe(0, 9)):
        one.wheel(event)
    assert not board.view.told and not board.view.sideways


def test_the_days_and_the_events_can_be_pressed_with_voiceover(monkeypatch):
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    opened = []
    monkeypatch.setattr(notch_calendar, "open_event", opened.append)
    one = notch_calendar.CalendarView(338.0, 128.0)
    day = one.today + dt.timedelta(days=1)
    start = dt.datetime.combine(day, dt.time(10))
    row = {"id": "1", "title": "Design review", "start": start, "end": start + dt.timedelta(minutes=45), "all_day": False,
           "rgb": (1.0, 0.4, 0.4), "place": ""}
    one.cache = {day: [row]}
    cell = next(c for c, *_ in one.cells if c.day == day)
    assert cell.accessibilityPerformPress() and one.selected == day
    shown = one.document.subviews()[0]
    assert "Design review" in shown.accessibilityLabel() and shown.accessibilityPerformPress() and opened == [row]


def test_nothing_beside_mint_stays_nothing(studio):
    studio.set_home("side", lambda _: "none")
    studio.put_on(widgets.get("clock"))
    assert [i["w"] for i in studio.now["items"]] == ["clock"]


def test_the_week_is_a_widget_with_the_notchs_own_view(quiet, monkeypatch):
    made, dropped = [], []

    def make(w, h):
        made.append((w, h))
        return AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h)), lambda *a: None, lambda: dropped.append((w, h))
    monkeypatch.setattr(notch_calendar, "make", make)
    board = notch_board.Board()
    now = home.clean({"side": "widgets", "cols": 4, "items": [_item("week", "2x2", 1)]})
    board.show(now)
    one = board.items["w1"]
    assert not made and one.view.own is None and any(p.block.get("do") == "allow" or p.block.get("words") for p in one.view.placed)
    one.got({"allowed": False}, 0.0)
    assert any(p.block.get("do") == "allow" for p in one.view.placed)        # not allowed yet: it says so, with the button
    quiet["calendar"] = True
    one.got({"allowed": True}, 0.0)
    assert len(made) == 1 and one.view.own.superview() is one.view and not one.view.placed
    one.got({"allowed": True}, 0.0)
    assert len(made) == 1                                                   # (made once, not at every reading)
    board.show(home.clean({**now, "items": [_item("week", "1x2", 1)]}))
    assert len(made) == 2 and dropped == made[:1] and made[1][0] < made[0][0]
    quiet["calendar"] = False
    one.got({"allowed": False}, 0.0)
    assert one.view.own is None and dropped == made and any(p.block.get("do") == "allow" for p in one.view.placed)
    quiet["calendar"] = True
    one.got({"allowed": True}, 0.0)
    board.show(home.clean({**now, "items": []}))
    assert dropped == made and len(made) == 3


def test_a_week_that_was_taken_off_is_not_kept_up_to_date(monkeypatch):
    monkeypatch.undo()
    monkeypatch.setattr(notch_calendar, "_views", [])
    monkeypatch.setattr(notch_calendar, "_attach", lambda: None)
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    _, _, drop = notch_calendar.make(338.0, 128.0)
    assert len(notch_calendar._views) == 1
    drop()
    drop()
    assert notch_calendar._views == []


def test_weeks_that_were_taken_off_leave_the_memory(monkeypatch):
    import gc
    import weakref

    import objc
    monkeypatch.undo()
    monkeypatch.setattr(notch_calendar, "_views", [])
    monkeypatch.setattr(notch_calendar, "_attach", lambda: None)
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    monkeypatch.setattr(notch_calendar, "available", lambda: True)
    left = []
    for _ in range(6):
        with objc.autorelease_pool():
            one = notch_board.Item(_item("week", "2x2", 1), 360.0, 140.0)
            one.draw()
            left.append(weakref.ref(notch_calendar._views[0]))
            one.drop()
            del one
    gc.collect()
    assert [ref() for ref in left] == [None] * 6


@pytest.mark.parametrize("size", ["1x1", "2x1"])
def test_a_shared_board_with_the_week_in_one_row_shows_the_days(quiet, size):
    quiet["calendar"] = True
    one = notch_board.Item(_item("week", size, 1), 148.0 * int(size[0]), 66.0)
    one.state = one.widget.read({})
    one.draw()
    assert one.view.own is None and len([p for p in one.view.placed if str(p.block.get("words", "")).isdigit()]) >= 5


@pytest.mark.parametrize("w, narrow", [(338.0, False), (154.0, True)])
def test_a_narrow_week_has_the_time_under_the_events_name(monkeypatch, w, narrow):
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    one = notch_calendar.CalendarView(w, 128.0)
    day = one.today + dt.timedelta(days=1)
    start = dt.datetime.combine(day, dt.time(10))
    one.cache = {day: [{"id": "1", "title": "Design review", "start": start, "end": start + dt.timedelta(minutes=45), "all_day": False,
                        "rgb": (1.0, 0.4, 0.4), "place": "Room 4"}]}
    one.select(day)
    assert bool(one.month.isHidden()) is narrow and one.count >= 5
    row = one.document.subviews()[0]
    said = [str(v.stringValue()) for v in row.subviews()]
    times = notch_calendar._time(start), notch_calendar._time(start + dt.timedelta(minutes=45))
    assert sorted(said) == sorted(["Design review", " – ".join(times)] if narrow else ["Room 4", "Design review", *times])
    assert all(v.frame().origin.x + v.frame().size.width <= w + 0.5 for v in row.subviews())


def _week(monkeypatch, w=154.0, h=128.0):
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    return notch_calendar.CalendarView(w, h)


def _event(start, minutes=30, rgb=(1.0, 0.4, 0.4), title="Design review"):
    return {"id": title, "title": title, "start": start, "end": start + dt.timedelta(minutes=minutes), "all_day": False, "rgb": rgb, "place": ""}


@pytest.mark.parametrize("w", [126.0, 154.0, 268.0, 506.0])
def test_the_dates_of_the_week_are_never_cut_off(monkeypatch, w):
    one = _week(monkeypatch, w)
    for cell, _, _, number in one.cells:
        number.setStringValue_("28")
        assert number.frame().size.width >= number.cell().cellSize().width
        assert cell.pill.frame().size.width <= notch_calendar.PILL and not cell.layer().masksToBounds()


def test_a_day_has_a_dot_for_each_calendar_it_has_events_in(monkeypatch):
    one, red, blue = _week(monkeypatch), (1.0, 0.2, 0.2), (0.1, 0.5, 1.0)
    at = dt.datetime.combine(one.today + dt.timedelta(days=1), dt.time(10))
    many = [(n / 10, 0.5, 0.5) for n in range(6)]
    one.cache = {one.today: [], at.date(): [_event(at, rgb=red), _event(at, rgb=red), _event(at, rgb=blue)],
                 at.date() + dt.timedelta(days=1): [_event(at, rgb=rgb) for rgb in many]}
    one.paint()
    shown = [sum(not mark.isHidden() for mark in cell.marks) for cell, *_ in one.cells]
    assert shown == [0, 0, 0, 2, notch_calendar.DOTS]


def test_an_event_lights_up_when_it_begins_while_the_week_shows(monkeypatch):
    one = _week(monkeypatch)
    one.cache = {one.today: [_event(dt.datetime.combine(one.today, dt.time(10)))]}
    live = []
    monkeypatch.setattr(notch_calendar, "_live", lambda row, now: bool(live))
    monkeypatch.setattr(one, "_rows", lambda: one.cache[one.today])
    one.paint()
    before = one.document.subviews()[0]
    one.tick(True)
    one._paint_list()
    assert one.document.subviews()[0] is before                     # (nothing new: nothing is drawn again)
    live.append(True)
    one.tick(True)
    assert one.document.subviews()[0] is not before


def test_an_event_that_begins_leaves_the_list_where_it_was_scrolled(monkeypatch):
    one = _week(monkeypatch)
    at = dt.datetime.combine(one.today + dt.timedelta(days=1), dt.time(10))
    one.cache = {at.date() + dt.timedelta(days=d): [_event(at, title=str(n)) for n in range(9)] for d in (0, 1)}
    one.select(at.date())
    one.scroll.contentView().scrollToPoint_(AppKit.NSMakePoint(0, 96))
    monkeypatch.setattr(notch_calendar, "_live", lambda row, now: True)
    one._paint_list()
    assert one.scroll.contentView().bounds().origin.y == 96
    del one.cache[at.date()][0]                                             # one ended: the fourth is still at the top
    one._paint_list()
    assert one.scroll.contentView().bounds().origin.y == 96 - notch_calendar.ROW
    del one.cache[at.date()][3:]                                            # nearly all gone: no empty space
    one._paint_list()
    assert one.scroll.contentView().bounds().origin.y == 3 * notch_calendar.ROW - notch_calendar.BETWEEN - one.list_h
    one.select(at.date() + dt.timedelta(days=1))
    assert one.scroll.contentView().bounds().origin.y == 0
    one.scroll.contentView().scrollToPoint_(AppKit.NSMakePoint(0, 96))
    one.select(at.date() + dt.timedelta(days=2))                           # nothing known of it yet; then its events come
    one.cache[one.selected] = [_event(at + dt.timedelta(days=2), title=str(n)) for n in range(9)]
    one.paint()
    assert one.scroll.contentView().bounds().origin.y == 0


@pytest.mark.parametrize("at, change, then", [
    (0, lambda rows: [_event(rows[0]["start"], title="new"), *rows], 0),                # not scrolled: the new one shows
    (96, lambda rows: [_event(rows[0]["start"], title="new"), *rows], 128),             # scrolled: the fourth stays at the top
    (100, lambda rows: rows[1:], 68),
    (96, lambda rows: rows[:2] + rows[4:], 64),                                         # the third and the fourth went: the fifth is next
    (96, lambda rows: [], 0)])
def test_the_list_stays_at_the_event_that_was_at_its_top(monkeypatch, at, change, then):
    one = _week(monkeypatch)
    day = one.today + dt.timedelta(days=1)
    rows = [_event(dt.datetime.combine(day, dt.time(10)), title=str(n)) for n in range(12)]
    one.cache = {day: rows}
    one.select(day)
    one.scroll.contentView().scrollToPoint_(AppKit.NSMakePoint(0, at))
    one.cache = {day: change(rows)}
    one._paint_list()
    assert one.scroll.contentView().bounds().origin.y == then


def test_a_new_week_is_looked_after_at_once(monkeypatch):
    monkeypatch.undo()
    paces = []
    monkeypatch.setattr(notch_calendar, "_views", [])
    monkeypatch.setattr(notch_calendar, "_timer", ["target", None])             # (made earlier, and slow since then)
    monkeypatch.setattr(notch_calendar.gfx, "pace", lambda holder, name, target, action, every, **k: paces.append(every))
    monkeypatch.setattr(notch_calendar.CalendarView, "refresh", lambda self: None)
    notch_calendar.make(154.0, 128.0)
    assert paces == [1.0]


def test_a_narrow_week_says_where_a_month_begins(monkeypatch):
    one = _week(monkeypatch)
    one.first = dt.date(2027, 1, 30)
    one._paint_header()
    said = [str(letter.stringValue()) for _, letter, *_ in one.cells]
    assert said[2] == dt.date(2027, 2, 1).strftime("%b")[:3] and all(len(s) == 1 for s in said[:2] + said[3:])
    letter = one.cells[2][1]
    assert letter.frame().size.width >= letter.cell().cellSize().width


@pytest.mark.parametrize("w, h", [(154.0, 128.0), (338.0, 128.0), (268.0, 134.0), (154.0, 202.0)])
def test_whole_events_are_not_faded(monkeypatch, w, h):
    one = _week(monkeypatch, w, h)
    at = dt.datetime.combine(one.today + dt.timedelta(days=1), dt.time(10))
    one.cache = {at.date(): [_event(at, title=str(n)) for n in range(9)]}
    one.select(at.date())
    assert one.overflows() and one.scroll.layer().mask() is not None
    faded = one.list_fade.locations()[1] * one.list_h
    whole = int(one.list_h // notch_calendar.ROW) * notch_calendar.ROW - notch_calendar.BETWEEN
    assert 6 <= one.list_h - whole and one.list_h - faded >= whole


def test_widgets_on_home_are_moved_resized_and_taken_off_like_on_a_board(studio):
    studio.set_home("side", lambda _: "widgets")
    ids = [i["id"] for i in studio.now["items"]]
    x, y, w, h = studio.box(ids[2])
    studio.down(*_middle(studio, ids[1]))
    studio.dragged(x + 5, y + 5)
    studio.dragged(x + w - 5, y + h / 2)
    studio.up(x + w - 5, y + h / 2)
    assert [i["id"] for i in studio.now["items"]] == [ids[0], ids[2], ids[1]]
    studio.select(ids[0])
    studio.resize_item(ids[0], "2x2")
    assert studio.now["rows"] == 3 and home_stage.TALL > 0
    studio.take_off(ids[0])
    assert len(studio.now["items"]) == 2 and studio.now["rows"] == 2
    studio.resize_notch(cols=3, rows=4)
    assert studio.now["cols"] == 3
    studio.resize_notch(cols=9)
    assert studio.now["cols"] == 4


def test_a_full_home_says_so_and_stays_as_it_is(studio):
    studio.set_home("side", lambda _: "widgets")
    for _ in range(20):
        studio.put_on(widgets.get("clock"))
    now = studio.now
    assert home.fits(now) and studio.hint.stringValue() == notch_studio.FULL_HOME
    studio.resize_notch(cols=3)                                                               # it doesn't fit there: nothing is lost
    assert studio.now == now and studio.hint.stringValue() == notch_studio.FULL_HOME
    big = next(i["id"] for i in now["items"] if i["size"] == "1x1")
    studio.resize_item(big, "2x2")
    assert studio.now == now


def test_dragging_a_round_button_puts_them_in_order_in_one_step(studio):
    def spot(n):
        a, b = studio.mint.view.frame().origin, studio.mint.pane.frame().origin
        return a.x + b.x + n * notch.STEP + notch.BTN / 2, a.y + b.y + home_stage.ROUND_Y
    before = studio.now["buttons"]
    assert studio.mint.under(*spot(0)) == before[0] and studio.mint.under(spot(0)[0], 5) == ""
    studio.down(*spot(0))
    studio.dragged(*spot(1))
    studio.dragged(*spot(3))
    studio.up(*spot(3))
    assert studio.now["buttons"] == [*before[1:4], before[0], *before[4:]] and studio.held is None
    studio.undo()
    assert studio.now["buttons"] == before
    studio.down(*spot(1))                                                                      # held far outside: the last place
    studio.dragged(5000, 10)
    studio.up(5000, 10)
    assert studio.now["buttons"][-1] == before[1]


def test_a_round_button_is_taken_off_and_put_back(studio):
    boxes = [v for v in studio.side.subviews()[0].documentView().subviews() if isinstance(v, AppKit.NSButton) and not isinstance(v, AppKit.NSPopUpButton)]
    assert [str(b.title()) for b in boxes] == [title for _, _, title in home.BUTTONS]
    boxes[3].performClick_(None)
    assert "sleep" not in studio.now["buttons"] and set(studio.mint.rounds) == set(studio.now["buttons"])
    studio.set_home("buttons", lambda now: [])
    assert studio.now["buttons"] == [] and studio.mint.under(300, 150) == "" and prefs.get(home.ROUND) == []


def test_a_swipe_in_the_notch_does_not_take_the_stage_from_home(studio):
    notch_studio._listening.clear()
    every, ident = boards.add_board(boards.all_boards(), {"name": "Two", "items": []})
    boards.save(every)
    boards.pick(ident)
    studio.from_outside()
    assert studio.on == home.ID and studio.at_home


def test_the_ways_to_home_open_it_there(monkeypatch):
    shown = []
    monkeypatch.setattr(notch_studio.studio, "show", lambda item, board="": shown.append((item, board)))
    settings.SettingsWindow._customize_notch(None, "home")
    notch_studio.open_studio("w1", "home")
    assert shown == [("", "home"), ("w1", "home")]
    asked = []
    monkeypatch.setattr(notch_board, "on_customize", lambda item, board: asked.append((item, board)))
    item = notch_board.Item(_item("clock", "1x1", 1), 100, 66, home.ID)
    item.act("go", None, True)
    assert asked == [("w1", "home")]


# --- found by a review --------------------------------------------------------------------------------------------------------------------

def test_widgets_arranged_earlier_are_kept_when_one_is_added_while_the_week_shows(studio, quiet):
    kept = [_item("clock", "1x1", 1), _item("counter", "1x1", 2)]
    prefs.set(home.PREF, {"cols": 4, "items": kept})
    studio.set_home("side", lambda _: "calendar")
    studio.put_on(widgets.get("timer"))
    assert studio.now["side"] == "widgets" and [i["w"] for i in studio.now["items"]] == ["battery", "clock", "counter", "timer"]
    full = [_item("clock", "2x2", 1), _item("clock", "4x1", 2), _item("clock", "4x1", 3)]
    prefs.set(home.PREF, {"cols": 4, "items": full})
    studio.set_home("side", lambda _: "calendar")
    for calendar, new in ((False, "timer"), (True, "timer"), (True, "week")):
        quiet["calendar"] = calendar
        before = studio.now
        studio.put_on(widgets.get(new))                                     # no room: nothing comes, so nothing goes, and it says why
        assert studio.now == before and studio.now["side"] == "calendar"
        assert studio.hint.stringValue() == notch_studio.FULL_BEFORE.format(prefs.name())
    studio.set_home("side", lambda _: "widgets")
    studio.put_on(widgets.get("timer"))
    assert len(studio.now["items"]) == 3 and studio.hint.stringValue() == notch_studio.FULL_HOME


def test_a_drag_with_a_step_that_was_refused_can_be_taken_back(studio):
    prefs.set(home.SIDE, "widgets")
    prefs.set(home.PREF, {"cols": 4, "items": [_item("clock", "2x1", 1), _item("clock", "2x1", 2), _item("clock", "4x1", 3), _item("clock", "4x1", 4)]})
    studio.refresh()
    before, held = studio.now, {"what": "size", "id": "w1"}
    studio.resize_item("w1", "2x2", held)
    assert studio.now == before and not studio.past
    studio.resize_item("w1", "1x1", held)
    studio.resize_item("w1", "2x1", held)
    studio.resize_item("w1", "1x1", held)
    assert studio.now != before and len(studio.past) == 1
    studio.undo()
    assert studio.now == before


def test_undo_takes_back_only_what_was_done_here(studio):
    first = boards.all_boards()[0]
    studio.pick(first["id"])
    studio.rename(first["id"], "Mine")
    prefs.set(home.SIDE, "none")                                            # in Settings, meanwhile
    studio.undo()
    assert boards.all_boards()[0]["name"] == first["name"] and home.now()["side"] == "none"
    studio.undo(True)
    assert boards.all_boards()[0]["name"] == "Mine" and home.now()["side"] == "none"


def test_battery_switched_off_shows_no_battery(quiet):
    old = {"notch_calendar": False, "notch_battery": False}
    prefs._migrate(old)
    assert old["notch_home_side"] == "none"
    assert notch.beside("battery") == "battery"
    prefs.set("notch_battery", False)
    assert notch.beside("battery") == notch.beside("calendar") == "none"


@pytest.mark.parametrize("tabs", [3, 8])
def test_nothing_beside_mint_loses_no_tab_of_the_header(monkeypatch, tabs):
    one = _notch(monkeypatch)
    one._tabs_shown = tabs
    prefs.set(home.SIDE, "none")
    wide = one._home_w()
    room = (notch.WIN_W / 2 - one.nw / 2 - notch.WING / 2 + 3 - notch.FACE / 2) - 4 - (notch.WIN_W / 2 - wide / 2 + 16)
    names = ("home", "board", "search", "compose", "shelf", "agents", "switches", "windows")
    here = {name: n < tabs for n, name in enumerate(names)}
    assert sum(notch.tabs_that_fit(here, "home", room).values()) >= min(tabs, 7) and wide <= notch.HOME_W    # (as many as Home always had)


def test_the_stage_follows_the_battery_and_the_voice_switch(studio):
    studio.set_home("side", lambda _: "battery")
    notch_studio._listening.clear()
    prefs.set("notch_battery", False)
    studio.from_outside()
    assert studio.mint.side == "none" and studio.notch_size()[0] < notch.HOME_W + 1
    prefs.set("voice_on", False)
    studio.from_outside()
    boxes = [str(v.title()) for v in studio.side.subviews()[0].documentView().subviews()
             if isinstance(v, AppKit.NSButton) and not isinstance(v, AppKit.NSPopUpButton)]
    assert "Microphone" not in boxes and "Chat" in boxes and "mic" not in studio.mint.rounds
    before = studio.now["buttons"]
    studio.move_round("chat", 1)                                             # those that don't show stay where they are
    after = studio.now["buttons"]
    assert [k for k in after if k in home.VOICE] == [k for k in before if k in home.VOICE] and home.seen(home.now())[:2] == ["share", "chat"]
    assert [after.index(k) for k in home.VOICE] == [before.index(k) for k in home.VOICE]


def test_the_round_buttons_can_be_moved_without_a_mouse(studio):
    told = [one for one in studio.spoken() if "round button" in str(one.accessibilityLabel())]
    assert len(told) == len(home.BUTTONS) and str(told[0].accessibilityLabel()) == "Microphone, round button 1 of 7"
    left, right = told[0].accessibilityCustomActions()
    assert (str(left.name()), str(right.name())) == ("Move left", "Move right")
    studio.move_round("mic", 1)
    assert studio.now["buttons"][:2] == ["voice", "mic"]
    studio.down(*[a + b for a, b in zip(_round_at(studio, 1), (0, 0))])
    studio.up(*_round_at(studio, 1))
    studio.nudge(-1)                                                         # clicked, then an arrow key
    assert studio.now["buttons"][:2] == ["mic", "voice"]


def _round_at(studio, n):
    a, b = studio.mint.view.frame().origin, studio.mint.pane.frame().origin
    return a.x + b.x + n * notch.STEP + notch.BTN / 2, a.y + b.y + home_stage.ROUND_Y


def test_home_is_not_worked_out_again_while_nothing_changed(monkeypatch):
    made = []
    real = home.now
    monkeypatch.setattr(home, "now", lambda: made.append(1) or real())
    prefs.set(home.PREF, {"cols": 3, "items": [_item("clock", "1x1", 1)]})
    keep = [(notch_board.home_now(), dict(a=n)) for n in range(50)]
    assert len(made) == 1 and all(one is keep[0][0] for one, _ in keep)


def test_the_calendar_in_the_notch_can_be_switched_by_voice(quiet):
    setting = own_settings.find("notch calendar")
    assert "already on" in own_settings.change(setting, "on")
    assert own_settings.change(setting, "off").startswith("The week no longer") and prefs.get(home.SIDE) == "battery"
    assert "already off" in own_settings.change(setting, "off")
    assert "can't see the calendar yet" in own_settings.change(setting, "on") and prefs.get(home.SIDE) == "calendar"
    quiet["calendar"] = True
    prefs.set(home.SIDE, "none")
    assert own_settings.change(setting, "on").startswith("The week now")


def test_what_voice_changed_beside_mint_can_be_undone(monkeypatch):
    from mint.tools import undo
    told = []
    own_settings.take_calendar_was()
    monkeypatch.setattr(undo, "record", lambda *a, **k: told.append(a))
    prefs.set(home.SIDE, "widgets")                                          # by hand: nothing to undo by voice
    undo.after_preference({"setting": "notch calendar", "value": "?"}, "")
    assert not told
    own_settings.change(own_settings.find("notch calendar"), "on")
    undo.after_preference({"setting": "notch calendar", "value": "on"}, "")
    assert told[0][2] == {"kind": "prefs", "values": {home.SIDE: "widgets"}}


def test_undo_in_the_middle_of_a_drag_keeps_the_steps_apart(studio):
    studio.set_home("side", lambda _: "none")
    before = studio.now["buttons"]
    studio.down(*_round_at(studio, 0))
    studio.dragged(*_round_at(studio, 2))
    studio.undo()
    studio.dragged(*_round_at(studio, 3))
    studio.up(*_round_at(studio, 3))
    assert studio.now["buttons"] == before and studio.now["side"] == "none" and studio.held is None
    studio.undo()
    assert studio.now["side"] == "calendar"


def test_the_arrow_keys_forget_a_round_button_after_something_else(studio):
    for after in (lambda: (studio.pick(boards.all_boards()[0]["id"]), studio.pick(home.ID)),
                  lambda: studio.put_on(widgets.get("clock")) or studio.select("")):
        studio.down(*_round_at(studio, 0))
        studio.up(*_round_at(studio, 0))
        after()
        before = studio.now["buttons"]
        studio.nudge(1)
        assert studio.now["buttons"] == before


def test_the_stage_says_what_the_notch_says_about_the_microphone(studio, monkeypatch):
    monkeypatch.setattr(notch_studio, "studio", studio)
    monkeypatch.setattr(notch_studio, "_listening", [])
    notch_studio._follow()
    prefs.set("mic", True)
    assert str(studio.mint.title.stringValue()) == "Listening"
    prefs.set("mic", False)                                                  # (the notch's button, or "mute the mic")
    assert str(studio.mint.title.stringValue()) == "Mic off"
    prefs.set("voice_on", False)
    assert str(studio.mint.title.stringValue()) == "Ready"


def test_the_tabs_are_counted_before_the_first_opening(monkeypatch):
    one = _notch(monkeypatch)
    for name in ("_shelf_ok", "_agents_ok", "_search_ok"):
        monkeypatch.setattr(one, name, lambda: False)
    for name in ("_switches_mod", "_windows_mod"):
        monkeypatch.setattr(one, name, lambda: None)
    assert one.alone_w() == notch.ALONE_W                                   # home, the boards, +
    for name in ("_shelf_ok", "_agents_ok", "_search_ok"):
        monkeypatch.setattr(one, name, lambda: True)
    for name in ("_switches_mod", "_windows_mod"):
        monkeypatch.setattr(one, name, lambda: True)
    assert one.alone_w() == notch.HOME_W                                    # (all switched on since, and still not opened)
