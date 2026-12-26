# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Window layouts (Dec 2026): halves to sixths, repeats, several windows, the drag to an edge, the shortcuts and coming
from Rectangle. A fake Mac holds the windows: no real window is moved and no real shortcut is taken."""
import json
import threading
import types

import pytest

from mint.app import instant, lite_client, lite_windows
from mint.core import hotkeys, prefs
from mint.tools import mac, undo, windows
from mint.tools.windows import Display, Window

MAIN = Display((0, 0, 1440, 900), (0, 25, 1440, 875))
SIDE = Display((1440, 0, 1920, 1080), (1440, 25, 1920, 1055))
TALL = (0.0, 0.0, 1080.0, 1920.0)


class FakeMac:
    def __init__(self):
        self.screens = [MAIN]
        self.allowed = True
        self.all: list[Window] = []
        self.front_pid = 1
        self.least = {}                    # wid -> (w, h) it can't go below
        self.fixed: set = set()
        self.stuck: set = set()
        self.full: set = set()
        self.raised = []

    def add(self, wid, pid=1, app="Safari", frame=(100.0, 100.0, 800.0, 600.0)):
        self.all.append(Window(f"el{wid}", wid, pid, app, f"Window {wid}", tuple(map(float, frame))))
        return wid

    def at(self, wid):
        return next(tuple(round(v) for v in w.frame) for w in self.all if w.wid == wid)

    def drag(self, wid, frame):
        next(w for w in self.all if w.wid == wid).frame = tuple(map(float, frame))

    def _copy(self, w):
        return Window(w.element, w.wid, w.pid, w.app, w.title, w.frame)

    def trusted(self):
        return self.allowed

    def displays(self):
        return list(self.screens)

    def app(self, name="", pid=0):
        for w in self.all:
            if (name and w.app == name) or (pid and w.pid == pid) or (not name and not pid and w.pid == self.front_pid):
                return w.pid, w.app
        return None

    def focused(self, pid, name=""):
        return next((self._copy(w) for w in self.all if w.pid == pid), None)

    def windows(self, pid, name=""):
        return [self._copy(w) for w in self.all if w.pid == pid and w.wid not in self.full]

    def on_screen(self):
        return [(w.wid, w.pid, w.frame) for w in self.all]

    def frame_of(self, wid):
        return next((w.frame for w in self.all if w.wid == wid), None)

    def by_id(self, pid, wid):
        return next((self._copy(w) for w in self.all if w.wid == wid and w.pid == pid), None)

    def full_screen(self, window):
        return window.wid in self.full

    def raise_all(self, pid):
        self.raised.append(pid)

    def put(self, window, frame, area=None):
        real = next(w for w in self.all if w.wid == window.wid)
        if window.wid in self.stuck:
            return real.frame
        x, y, w, h = frame
        least = self.least.get(window.wid, (0, 0))
        w, h = max(w, least[0]), max(h, least[1])
        real.frame = windows.inside((x, y, w, h), area) if area else (x, y, w, h)
        return real.frame


@pytest.fixture
def pref(monkeypatch):
    values = {"mint_parts": {"windows": True}}               # Mint Windows is installed
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: values[key] if key in values else real(key))
    monkeypatch.setattr(prefs, "set", lambda key, value: values.__setitem__(key, value))
    monkeypatch.setattr(prefs, "is_set", lambda key: key in values)
    return values


@pytest.fixture
def world(monkeypatch, pref):
    fake = FakeMac()
    monkeypatch.setattr(windows, "_mac", fake)
    monkeypatch.setattr(windows, "_past", {})
    return fake


# --- geometry ----------------------------------------------------------------------------------------------------------

AREA = (0.0, 25.0, 1440.0, 875.0)


def test_every_part_layout_stays_on_the_display_and_neighbours_meet():
    for layout in windows.LAYOUTS:
        if layout.part is None:
            continue
        for area in (AREA, SIDE.free, TALL):
            for gap in (0, 10):
                x, y, w, h = windows.rect(layout.key, (0, 0, 10, 10), area, gap)
                assert x >= area[0] - .01 and y >= area[1] - .01, layout.key
                assert x + w <= area[0] + area[2] + .01 and y + h <= area[1] + area[3] + .01, layout.key
    left, right = (windows.rect(k, None, AREA, 10) for k in ("left_half", "right_half"))
    assert left[0] == 10 and left[0] + left[2] + 10 == right[0] and right[0] + right[2] == 1430


def test_thirds_go_top_to_bottom_on_an_upright_display():
    assert windows.rect("left_third", None, TALL) == (0, 0, 1080, 640)
    assert windows.rect("left_half", None, TALL) == (0, 0, 540, 1920)


@pytest.mark.parametrize("kind", ["grid", "columns", "rows", "main", "stack"])
@pytest.mark.parametrize("area", [AREA, SIDE.free, TALL])
def test_arranged_windows_fit_and_only_a_stack_overlaps(kind, area):
    for count in range(1, 13):
        for gap in (0, 8):
            frames = windows.arrange(kind, count, area, gap)
            assert len(frames) == count
            for f in frames:
                assert f[2] > 0 and f[3] > 0 and windows.near(windows.inside(f, area), f, .01), (kind, count)
            if kind != "stack":
                assert all(windows.overlap(a, b) < 1 for n, a in enumerate(frames) for b in frames[n + 1:]), (kind, count)
    assert windows.arrange(kind, 0, area) == []


def test_larger_and_smaller():
    x, y, w, h = windows.resized((400, 300, 600, 400), AREA, 30)
    assert (x, y, w, h) == (385, 285, 630, 430)
    left = windows.resized((0, 25, 720, 875), AREA, 30)          # a left half grows to the right only
    assert left == (0, 25, 750, 875)
    small = (600.0, 400.0, 300.0, 200.0)
    for _ in range(50):
        small = windows.resized(small, AREA, -30)
    assert small[2] >= 299 and small[3] >= 199                   # never made larger, never to nothing
    big = (400, 300, 600, 400)
    for _ in range(100):
        big = windows.resized(big, AREA, 30)
    assert big == AREA


def test_the_edges_of_the_screen():
    screen = (0, 0, 1440, 900)
    assert windows.zone((700, 400), screen) == ""
    assert windows.zone((2, 450), screen) == "left_half" and windows.zone((1438, 450), screen) == "right_half"
    assert windows.zone((2, 60), screen) == "top_half" and windows.zone((1438, 860), screen) == "bottom_half"
    assert windows.zone((3, 3), screen) == "top_left" and windows.zone((1435, 897), screen) == "bottom_right"
    assert windows.zone((700, 1), screen) == "maximize"
    assert windows.zone((200, 898), screen) == "left_third" and windows.zone((700, 898), screen) == "center_third"
    assert windows.zone((700, 898), screen, "left_third") == "left_two_thirds"
    assert windows.zone((700, 898), screen, "right_third") == "right_two_thirds"
    assert windows.zone((2000, 450), screen) == ""


# --- one window ----------------------------------------------------------------------------------------------------------

def test_left_half_then_back_where_it_was(world):
    world.add(7)
    assert windows.act("left_half")["ok"] and world.at(7) == (0, 25, 720, 875)
    windows.act("maximize")
    assert windows.act("restore")["ok"] and world.at(7) == (100, 100, 800, 600)
    again = windows.act("restore")
    assert not again["ok"] and "nothing to put back" in again["said"]


def test_put_back_goes_to_the_place_the_user_last_chose(world):
    world.add(7)
    windows.act("left_half")
    world.drag(7, (300, 200, 500, 500))
    windows.act("right_half")
    windows.act("restore")
    assert world.at(7) == (300, 200, 500, 500)


def test_the_same_shortcut_again_changes_the_size(world):
    world.add(7)
    widths = []
    for _ in range(4):
        windows.act("left_half")
        widths.append(world.at(7)[2])
    assert widths == [720, 960, 480, 720]
    windows.act("restore")
    assert world.at(7) == (100, 100, 800, 600)
    places = []
    for _ in range(4):
        windows.act("left_third")
        places.append(world.at(7)[0])
    assert places == [0, 480, 960, 0]


def test_repeating_counts_only_while_the_window_is_still_there(world):
    world.add(7)
    windows.act("left_half")
    world.drag(7, (300, 200, 500, 500))
    windows.act("left_half")
    assert world.at(7) == (0, 25, 720, 875)


def test_repeating_can_do_nothing_or_go_to_the_next_display(world, pref):
    world.add(7)
    pref["window_repeat"] = "none"
    windows.act("right_half")
    windows.act("right_half")
    assert world.at(7) == (720, 25, 720, 875)
    pref["window_repeat"] = "display"
    windows.act("right_half")                                     # one display: it stays
    assert world.at(7) == (720, 25, 720, 875)
    world.screens = [MAIN, SIDE]
    windows.act("right_half")                                     # on to the left half of the display on the right
    assert world.at(7) == (1440, 25, 960, 1055)
    windows.act("right_half")
    assert world.at(7) == (2400, 25, 960, 1055)
    windows.act("right_half")                                     # the last display
    assert world.at(7) == (2400, 25, 960, 1055)


def test_next_display_keeps_a_layout_and_a_free_size(world):
    world.add(7)
    assert "only one display" in windows.act("next_display")["said"]
    world.screens = [MAIN, SIDE]
    windows.act("left_half")
    windows.act("next_display")
    assert world.at(7) == (1440, 25, 960, 1055)
    windows.act("next_display")
    assert world.at(7) == (0, 25, 720, 875)
    world.drag(7, (320, 200, 800, 500))
    windows.act("previous_display")
    x, y, w, h = world.at(7)
    assert (w, h) == (800, 500) and x >= 1440


def test_a_window_with_a_smallest_size_stays_on_the_display(world):
    world.add(7)
    world.least[7] = (900, 500)
    windows.act("right_half")
    x, _, w, _ = world.at(7)
    assert w == 900 and x + w <= 1440


def test_what_cannot_be_moved_is_said(world):
    assert not windows.act("left_half")["ok"]                     # no app in front
    world.add(7)
    world.full.add(7)
    assert "full screen" in windows.act("left_half")["said"]
    world.full.clear()
    world.stuck.add(7)
    assert "didn't let" in windows.act("left_half")["said"]
    world.allowed = False
    assert "Accessibility" in windows.act("left_half")["said"]
    assert "unknown layout" in windows.act("sideways")["said"]


# --- several windows -----------------------------------------------------------------------------------------------------

def test_all_windows_of_the_app_side_by_side_the_one_in_use_first(world):
    for wid in (30, 10, 20):
        world.add(wid)
    world.add(99, pid=2, app="Notes")
    done = windows.act("app_columns")
    assert done["ok"] and "3 windows" in done["said"] and len(done["before"]) == 3
    assert [world.at(w)[0] for w in (30, 10, 20)] == [0, 480, 960]
    assert world.at(99) == (100, 100, 800, 600) and world.raised == [1]
    windows.act("app_columns")                                    # the same again changes nothing
    assert [world.at(w)[0] for w in (30, 10, 20)] == [0, 480, 960]
    windows.act("restore")                                        # each window remembers its own place
    assert world.at(30) == (100, 100, 800, 600) and world.at(10)[0] == 480


def test_a_named_app_that_is_not_in_front(world):
    world.add(1)
    world.add(5, pid=2, app="Notes")
    world.add(6, pid=2, app="Notes")
    assert windows.act("app_rows", "Notes")["ok"]
    assert world.at(5) == (0, 25, 1440, 438) and world.at(1) == (100, 100, 800, 600)


def test_every_app_and_only_this_display(world):
    world.screens = [MAIN, SIDE]
    world.add(1)
    world.add(2, pid=2, app="Notes")
    world.add(3, pid=3, app="Mail", frame=(1600, 100, 600, 600))
    assert "2 windows" in windows.act("all_columns")["said"]
    assert world.at(1) == (0, 25, 720, 875) and world.at(2) == (720, 25, 720, 875)
    assert world.at(3) == (1600, 100, 600, 600)


def test_one_window_that_will_not_move_is_told(world):
    world.add(1)
    world.add(2)
    world.stuck.add(2)
    done = windows.act("app_columns")
    assert done["ok"] and "1 didn't move" in done["said"]


# --- the drag to an edge ---------------------------------------------------------------------------------------------------

class Sheet:
    def __init__(self):
        self.shown = None
        self.log = []

    def show(self, frame):
        self.shown = tuple(round(v) for v in frame)
        self.log.append(self.shown)

    def hide(self):
        self.shown = None


@pytest.fixture
def drag(world):
    from mint.ui import window_snap
    clock = [0.0]

    def tick():
        clock[0] += 0.1
        return clock[0]
    return window_snap.Drag(lambda job: job(), sheet=Sheet(), mac=world, clock=tick)


def _pull(drag, world, wid, start, *points):
    """Drag window `wid` by its title bar from `start` through `points`; the button stays down."""
    drag.moved(start)
    for point in points:
        x, y, w, h = world.frame_of(wid)
        last = getattr(drag, "_last", start)
        world.drag(wid, (x + point[0] - last[0], y + point[1] - last[1], w, h))
        drag._last = point
        drag.moved(point)


def test_dragging_to_the_left_edge_shows_the_place_and_takes_it(drag, world):
    world.add(7)
    _pull(drag, world, 7, (300, 110), (200, 200), (1, 450))
    assert drag.sheet.shown == (0, 25, 720, 875)
    drag.let_go((1, 450))
    assert world.at(7) == (0, 25, 720, 875) and drag.sheet.shown is None and drag.start is None
    windows.act("restore")
    assert world.at(7) == (100, 100, 800, 600)                    # not the place at the edge it was let go at


def test_moving_away_from_the_edge_takes_the_sheet_away(drag, world):
    world.add(7)
    _pull(drag, world, 7, (300, 110), (1, 450), (400, 450))
    assert drag.sheet.log and drag.sheet.shown is None
    drag.let_go((400, 450))
    assert world.at(7)[2:] == (800, 600)


def test_a_selection_dragged_to_the_edge_moves_nothing(drag, world):
    world.add(7)
    drag.moved((300, 300))
    for n in range(60):
        drag.moved((300 - n * 5, 300))
    assert drag.other and not drag.sheet.log
    drag.let_go((1, 450))
    assert world.at(7) == (100, 100, 800, 600)


def test_a_window_being_made_larger_is_left_alone(drag, world):
    world.add(7, frame=(100, 100, 800, 600))
    drag.moved((100, 400))
    world.drag(7, (1, 100, 899, 600))
    drag.moved((1, 400))
    drag.let_go((1, 400))
    assert world.at(7) == (1, 100, 899, 600) and not drag.sheet.log


def test_dragging_out_of_a_layout_gives_the_old_size_back(drag, world):
    world.add(7)
    windows.act("maximize")
    _pull(drag, world, 7, (720, 30), (720, 200))
    x, _, w, h = world.at(7)
    assert (w, h) == (800, 600) and x <= 720 <= x + w             # still under the pointer
    _pull(drag, world, 7, (720, 200), (1438, 450))
    drag.let_go((1438, 450))
    assert world.at(7) == (720, 25, 720, 875)
    windows.act("restore")
    assert world.at(7) == (100, 100, 800, 600)


# --- the shortcuts -----------------------------------------------------------------------------------------------------------

def test_shortcuts_are_written_the_way_the_menus_do():
    assert hotkeys.display("ctrl+option+left") == "⌃⌥←" and hotkeys.display("ctrl+option+return") == "⌃⌥↩"
    assert hotkeys.display("ctrl+option+space") == "⌃⌥Space" and hotkeys.display("cmd+shift+j") == "⇧⌘J"


def test_the_usual_shortcuts_can_be_read_and_are_all_different(pref):
    for field in ("short", "spectacle"):
        keys = [getattr(layout, field) for layout in windows.LAYOUTS if getattr(layout, field)]
        assert all(hotkeys.parse(k) for k in keys)
        assert len({hotkeys.parse(k) for k in keys}) == len(keys)
    assert not [layout.key for layout in windows.LAYOUTS if layout.short and windows.clashes(layout.short)]


def test_a_shortcut_has_one_job(pref):
    windows.set_shortcut("center_half", "ctrl+option+left")
    assert windows.shortcut("center_half") == "ctrl+option+left" and windows.shortcut("left_half") == ""
    windows.set_shortcut("left_half", "")
    assert windows.shortcut("left_half") == ""
    assert windows.clashes("ctrl+option+f") == "files"
    pref["file_actions_on"] = False
    assert windows.clashes("ctrl+option+f") == ""


class Hot:
    def __init__(self, taken=()):
        self.keys, self.taken = {}, set(taken)

    def register(self, keys, callback, on_release=None, group=""):
        if keys in self.taken:
            return False
        self.keys[keys] = (callback, group)
        return True

    def clear(self, group=None):
        self.keys = {k: v for k, v in self.keys.items() if group is not None and v[1] != group}


def test_the_shortcuts_are_held_only_when_on_and_rectangle_is_closed(pref, monkeypatch):
    hot = Hot(taken=("ctrl+option+u",))
    hot.register("fn+x", lambda: None)
    service = lite_windows.Service(hot)
    service.register()
    assert list(hot.keys) == ["fn+x"]                            # off until switched on
    pref["window_keys_on"] = True
    service.register()
    assert "ctrl+option+left" in hot.keys and service.taken == ["top_left"]
    service.other = True
    service.register()
    assert list(hot.keys) == ["fn+x"]                            # Lite's own shortcuts are not touched


def test_a_lite_without_shortcuts_leaves_this_macs_settings_alone(pref, monkeypatch):
    for name in ("take_over", "rectangle_runs"):
        monkeypatch.setattr(windows, name, lambda: pytest.fail("a test looked at this Mac"))
    lite_windows.Service().start()


def test_rectangle_quitting_hands_the_shortcuts_over(pref, monkeypatch):
    pref.update(window_keys_on=True, window_rectangle_seen=True)
    monkeypatch.setattr(windows, "rectangle_runs", lambda: True)
    import AppKit
    from PyObjCTools import AppHelper
    later = []
    monkeypatch.setattr(AppHelper, "callLater", lambda wait, call: later.append(call))
    hot = Hot()
    service = lite_windows.Service(hot)
    service.start()
    try:
        assert not hot.keys
        service.others(["com.example.other", windows.RECTANGLE])
        assert not hot.keys
        # macOS changes its list of running apps (it sends no notification about an app without a Dock icon).
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        for _ in range(5):
            workspace.willChangeValueForKey_("runningApplications")
            workspace.didChangeValueForKey_("runningApplications")
        assert len(later) == 1                                   # one look for a burst
        later.pop()()                                            # (the real list; the ids below are what counts)
        service.others([])
        assert "ctrl+option+left" in hot.keys
        service.others([windows.RECTANGLE])
        assert not hot.keys
    finally:
        service.stop()
    assert service._watch is None


def test_a_shortcut_moves_the_window_off_the_main_thread(world, pref, monkeypatch):
    world.add(7)
    pref["window_keys_on"] = True
    hot, where, done = Hot(), [], threading.Event()
    service = lite_windows.Service(hot)
    monkeypatch.setattr(service, "front_pid", lambda: 1)
    act = windows.act
    monkeypatch.setattr(windows, "act", lambda *a, **k: (where.append(threading.current_thread()), act(*a, **k), done.set())[1])
    service.register()
    hot.keys["ctrl+option+right"][0]()
    assert done.wait(5) and world.at(7) == (720, 25, 720, 875)
    assert where[0] is not threading.main_thread()
    service.stop()


def test_groups_of_real_shortcuts(monkeypatch):
    calls = []
    monkeypatch.setattr(hotkeys._carbon, "RegisterEventHotKey", lambda *a: 0)
    monkeypatch.setattr(hotkeys._carbon, "UnregisterEventHotKey", lambda ref: calls.append(ref))
    hot = hotkeys.HotKeys()
    monkeypatch.setattr(hot, "_install", lambda: None)
    hot.register("ctrl+option+v", lambda: None)
    hot.register("ctrl+option+left", lambda: None, group="windows")
    hot.clear("windows")
    assert len(calls) == 1 and len(hot._refs) == 1
    hot.clear()
    assert len(calls) == 2 and not hot._refs and not hot._callbacks and not hot._groups


# --- coming from Rectangle -----------------------------------------------------------------------------------------------------

def test_rectangles_settings_become_mints(pref, monkeypatch):
    theirs = {"SUHasLaunchedBefore": 1, "alternateDefaultShortcuts": 1, "subsequentExecutionMode": 1, "gapSize": 8,
              "leftHalf": {"keyCode": 0, "modifierFlags": (1 << 18) | (1 << 20)}, "center": {}}
    found = windows.rectangle_settings(theirs.get)
    assert found["window_keys"] == {"left_half": "ctrl+cmd+a", "center": ""}
    assert found["window_repeat"] == "display" and found["window_gap"] == 8 and found["window_drag"] is True
    assert windows.rectangle_settings({}.get) is None
    old = windows.rectangle_settings({"lastVersion": "90", "windowSnapping": 2}.get)
    assert old["window_keys"]["left_half"] == "option+cmd+left" and old["window_drag"] is False
    monkeypatch.setattr(windows, "rectangle_settings", lambda: found)
    assert windows.take_over() and windows.shortcut("left_half") == "ctrl+cmd+a" and pref["window_keys_on"] is True
    pref["window_keys_on"] = False
    assert not windows.take_over() and pref["window_keys_on"] is False          # only once


def test_without_rectangle_no_shortcut_is_taken(pref, monkeypatch):
    monkeypatch.setattr(windows, "rectangle_settings", lambda: None)
    assert not windows.take_over() and list(pref) == ["mint_parts"] and not prefs.get("window_keys_on") and not prefs.get("window_drag")


def test_macos_own_dragging_steps_aside_and_comes_back(pref, monkeypatch):
    from mint.tools import switches
    here = dict.fromkeys(windows.TILING, True)
    monkeypatch.setattr(switches, "_pref", lambda domain, key, default: here[key])
    monkeypatch.setattr(switches, "_write", lambda domain, key, on: here.__setitem__(key, on))
    windows.set_drag(True)
    assert not any(here.values()) and pref["window_drag"]
    windows.set_drag(False)
    assert all(here.values()) and not pref["window_drag"]
    here = dict.fromkeys(windows.TILING, False)                  # it was off: it stays off
    windows.set_drag(True)
    windows.set_drag(False)
    assert not any(here.values())


# --- from anywhere -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def journal(monkeypatch):
    rows = []
    monkeypatch.setattr(undo, "_load", lambda: rows)
    monkeypatch.setattr(undo, "_save", lambda new: rows.__setitem__(slice(None), new), raising=False)
    return rows


def test_by_voice_through_mint_lite(world, monkeypatch):
    world.add(7)
    service = lite_windows.Service()
    asked, noted = [], []
    monkeypatch.setattr(lite_client, "owns", lambda job: job == "windows")
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout, **a: asked.append(cmd) or service.handlers()[cmd](a))
    monkeypatch.setattr(undo, "record", lambda *a, **k: noted.append(a))
    said = mac.window("left half")
    assert said == "Safari: left half." and asked == ["window"] and world.at(7) == (0, 25, 720, 875)
    back = noted[0][2]
    assert (back["x"], back["y"], back["w"], back["h"], back["wid"]) == (100, 100, 800, 600, 7)
    said, now = mac.put_window(back)
    assert world.at(7) == (100, 100, 800, 600) and now["w"] == 720
    service.stop()


def test_a_lite_that_does_not_answer_in_time_is_not_asked_twice(world, monkeypatch):
    world.add(7)
    monkeypatch.setattr(lite_client, "owns", lambda job: True)
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "TimeoutError: no answer"})
    assert windows.do("left_half").startswith("FAILED") and world.at(7) == (100, 100, 800, 600)
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False, "error": "ConnectionRefusedError: x"})
    assert not windows.do("left_half", undo=False).startswith("FAILED") and world.at(7) == (0, 25, 720, 875)


def test_the_voice_tool_knows_the_layouts(world, monkeypatch):
    world.add(1)
    world.add(2)
    monkeypatch.setattr(lite_client, "owns", lambda job: False)
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    monkeypatch.setattr(mac, "_activate", lambda app: "Safari" if app.lower() == "safari" else "")
    assert "2 windows" in mac.tool({"control": "window", "value": "split", "app": "safari"})       # "side by side"
    assert "not running" in mac.tool({"control": "window", "value": "left_half", "app": "Nope"})
    assert "unknown layout" in mac.tool({"control": "window", "value": "sideways"})
    text = next(d for d in mac.declarations() if d.name == "mac").description
    assert all(key in text for key in ("app_grid", "app_columns", "app_main", "all_grid", "all_stack"))


@pytest.mark.parametrize("said, value", [
    ("tile my windows", "all_grid"), ("arrange all my windows", "all_grid"), ("put all windows side by side", "all_columns"),
    ("move this window to the top left corner", "top_left"), ("put it in the bottom half", "bottom_half"),
    ("center this window", "center"), ("snap this window to the left", "left_half")])
def test_said_and_done_at_once(said, value):
    tool, args, _ = instant.match(said)
    assert tool == "mac" and args == {"control": "window", "value": value}
    assert windows.named(value)


@pytest.mark.parametrize("said", ["show my windows", "put my windows", "move it to the top", "tile the bathroom",
                                  "arrange my windows by date", "please show all windows"])
def test_other_sentences_are_left_to_the_model(said):
    found = instant.match(said)
    assert found is None or found[1].get("control") != "window"


# --- what is shown -------------------------------------------------------------------------------------------------------------

def test_the_menu_has_every_layout_with_its_shortcut(pref, monkeypatch):
    from mint.ui import menubar
    pref["window_keys_on"] = True
    calls = []
    bar = menubar.MenuBarItem({"window": calls.append})
    import AppKit
    menu = AppKit.NSMenu.alloc().init()
    bar.windows_target.menuNeedsUpdate_(menu)

    def rows(m):
        for item in m.itemArray():
            yield item
            if item.submenu() is not None:
                yield from rows(item.submenu())
    hooks = {str(i.representedObject()): i for i in rows(menu) if i.representedObject()}
    assert {f"window:{k}" for k in windows.BY_KEY} | {"window_settings"} == set(hooks)
    left = hooks["window:left_half"]
    assert left.keyEquivalent() == "\uf702" and left.keyEquivalentModifierMask() == (1 << 18) | (1 << 19)
    assert left.image() is not None
    bar.target.fire_(left)
    assert calls == ["left_half"]


@pytest.fixture
def pane(world, monkeypatch):
    from mint.ui import gfx, notch_windows

    class Now:
        def __init__(self, target, args=(), daemon=None, name=""):
            self.job = lambda: target(*args)

        def start(self):
            self.job()
    monkeypatch.setattr(notch_windows, "threading", types.SimpleNamespace(Thread=Now))
    monkeypatch.setattr(notch_windows.AppHelper, "callAfter", lambda fn, *a: fn(*a))
    monkeypatch.setattr(notch_windows.AppHelper, "callLater", lambda s, fn, *a: None)
    monkeypatch.setattr(gfx, "kick", lambda *a: None)
    monkeypatch.setattr(lite_client, "owns", lambda job: False)
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    monkeypatch.setattr(notch_windows, "_pane", None)
    notch_windows.view(616)
    return notch_windows._pane


def test_the_notch_tab_lays_out_the_window_in_front(pane, world):
    from mint.ui import notch_windows
    world.add(1)
    world.add(2)
    pane.update()
    assert str(pane.head.stringValue()) == "Safari  ·  2 windows here"
    pane.press("right_half")
    assert world.at(1) == (720, 25, 720, 875) and not pane.busy
    pane.press("app_columns")
    assert [world.at(1)[0], world.at(2)[0]] == [0, 720]
    before = notch_windows.height()
    pane.press("next_display")
    assert "only one display" in pane.note_text and notch_windows.height() > before
    for tile in pane.tiles.values():                              # nothing hangs out of the tab
        f = tile.frame()
        assert f.origin.x >= 0 and f.origin.x + f.size.width <= 616.5 and f.origin.y >= 0


def test_the_notch_tab_without_a_window(pane, world):
    pane.update()
    assert str(pane.head.stringValue()) == "No window in front"
    pane.press("left_half")
    assert pane.note_text


def test_every_layout_has_a_picture():
    from mint.ui import window_art
    for key in windows.BY_KEY:
        image = window_art.image(key, 18)
        assert image is not None and image.size().width > 0, key


# --- found by the audits -----------------------------------------------------------------------------------------------------

def test_a_layout_asked_for_again_is_not_a_refusal(world, pref):
    world.add(1)
    world.least[1] = (900, 0)                     # it can't get as narrow as a half
    pref["window_repeat"] = "none"
    assert windows.act("right_half")["ok"] and windows.act("right_half")["ok"]
    pref["window_repeat"] = "size"
    world.least[1] = (800, 0)
    assert all(windows.act("left_half")["ok"] for _ in range(5))
    world.add(2)
    world.least[2] = (900, 0)
    assert windows.act("app_columns")["ok"] and windows.act("app_columns")["ok"]
    world.stuck.add(3)
    world.add(3, pid=3, app="Stuck")
    assert not windows.act("left_half", "Stuck")["ok"] and not windows.act("left_half", "Stuck")["ok"]


def test_said_twice_is_the_same_place(world, monkeypatch):
    world.add(1)
    world.add(2, pid=2, app="Slack")
    monkeypatch.setattr(lite_client, "owns", lambda job: False)
    monkeypatch.setattr(mac, "_activate", lambda name: name)
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    for _ in range(3):
        mac.window("split", "Safari", "Slack")
        assert world.at(1) == (0, 25, 720, 875) and world.at(2) == (720, 25, 720, 875)


def test_a_repeat_says_what_it_did(world):
    world.add(1)
    assert [windows.act("left_half")["said"] for _ in range(3)] == [
        "Safari: left half.", "Safari: first two thirds.", "Safari: first third."]
    assert [windows.act("left_third")["said"] for _ in range(2)] == ["Safari: first third.", "Safari: centre third."]


@pytest.mark.parametrize("space", [0, 4, 8, 16])
def test_next_display_keeps_the_layout_and_the_gap(world, pref, space):
    pref["window_gap"] = space
    world.screens = [MAIN, SIDE]
    world.add(1)
    for key in ("maximize", "left_half", "top_right", "almost_maximize"):
        windows.act(key)
        windows.act("next_display")
        assert windows.near(windows._mac.frame_of(1), windows.rect(key, None, SIDE.free, space), 1), key
        windows.act("previous_display")
        assert windows.near(windows._mac.frame_of(1), windows.rect(key, None, MAIN.free, space), 1), key


def test_put_back_that_does_not_move_is_said_and_can_be_tried_again(world):
    world.add(1)
    windows.act("left_half")
    world.stuck.add(1)
    assert not windows.act("restore")["ok"]
    world.stuck.clear()
    assert windows.act("restore")["ok"] and world.at(1) == (100, 100, 800, 600)


def test_sixths_keep_their_names_on_an_upright_display():
    third = 640
    for key, x, y in (("top_left", 0, 0), ("top_right", 540, 0), ("top_center", 0, third), ("bottom_center", 540, third),
                      ("bottom_left", 0, 2 * third), ("bottom_right", 540, 2 * third)):
        assert windows.near(windows.rect(f"{key}_sixth", None, TALL), (x, y, 540, third), .01), key


def test_the_same_keys_by_another_name_have_one_job(pref):
    windows.set_shortcut("center", "ctrl+option+enter")          # how a recorded Return may be called
    assert windows.shortcut("maximize") == ""
    windows.set_shortcut("center", "ctrl+option+backspace")
    assert windows.shortcut("restore") == ""
    from mint.ui import menubar
    assert menubar.KEY_CHARS["enter"] == menubar.KEY_CHARS["return"]
    assert menubar.KEY_CHARS["backspace"] == menubar.KEY_CHARS["delete"]


def _tiling(monkeypatch, **on):
    from mint.tools import switches
    here = dict(zip(windows.TILING, on.values()))
    monkeypatch.setattr(switches, "_pref", lambda domain, key, default: here[key])
    monkeypatch.setattr(switches, "_write", lambda domain, key, value: here.__setitem__(key, value))
    return here


def test_only_the_macos_dragging_that_was_on_comes_back(pref, monkeypatch):
    here = _tiling(monkeypatch, side=True, top=False)
    windows.set_drag(True)
    assert list(here.values()) == [False, False]
    windows.set_drag(False)
    assert list(here.values()) == [True, False]


def test_coming_from_rectangle_macos_own_dragging_steps_aside_too(pref, monkeypatch):
    here = _tiling(monkeypatch, side=True, top=True)
    monkeypatch.setattr(windows, "rectangle_settings", lambda: {"window_keys_on": True, "window_drag": True})
    monkeypatch.setattr(windows, "rectangle_runs", lambda: True)
    service = lite_windows.Service(Hot())
    monkeypatch.setattr(service, "watch_others", lambda: None)
    done = threading.Event()
    service.start()
    service.run(done.set)
    assert done.wait(3)
    service.stop()
    assert pref["window_drag"] is True and not any(here.values())


def test_centre_this_is_not_about_the_window():
    assert instant.match("center this") is None and instant.match("center this window")


def test_a_shortcut_in_use_can_be_recorded(pref, monkeypatch):
    """While Settings waits for keys, Mint Lite lets go of its own: ⌃⌥← went to the Settings window instead."""
    hot = Hot()
    service = lite_windows.Service(hot)
    pref["window_keys_on"] = True
    service.register()
    later = []
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda call, *a: call(*a))
    monkeypatch.setattr(AppHelper, "callLater", lambda wait, call: later.append(call))
    ask = service.handlers()
    ask["windows_pause"]({"on": True})
    assert not hot.keys and ask["windows"]({})["paused"]
    service.register()                                           # another setting changed meanwhile
    assert not hot.keys
    ask["windows_pause"]({"on": False})
    assert "ctrl+option+left" in hot.keys
    ask["windows_pause"]({"on": True})                           # Settings never came back
    monkeypatch.setattr(lite_windows.time, "monotonic", lambda: 1e12)
    later[-1]()
    assert "ctrl+option+left" in hot.keys


def test_the_shortcuts_come_back_however_the_recording_ends(monkeypatch):
    import AppKit

    from mint.ui import settings
    handlers, over, got = [], [], []

    class Events:
        @staticmethod
        def addLocalMonitorForEventsMatchingMask_handler_(mask, handle):
            handlers.append(handle)
            return object()

        @staticmethod
        def removeMonitor_(monitor):
            pass
    real = AppKit.NSEvent
    monkeypatch.setattr(settings.AppKit, "NSEvent", Events)

    monkeypatch.setattr(windows, "pause_shortcuts", over.append)

    def begin(name):
        settings.record_keys(False, lambda text: None, lambda v: got.append((name, v, list(over))))
    begin("a")
    begin("b")                                                   # another row clicked
    assert got.pop(0)[:2] == ("a", None)                         # the first button shows its keys again
    settings.cancel_recording()                                  # the page was left
    assert over == [True, True, False]
    settings.cancel_recording()
    assert len(over) == 3
    begin("c")
    esc = real.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_(
        AppKit.NSEventTypeKeyDown, (0, 0), 0, 0, 0, None, "\x1b", "\x1b", False, 53)
    handlers[-1](esc)
    assert got == [("c", None, [True, True, False, True])]       # kept first, then the shortcuts come back
    assert over[-1] is False


def _texts(view):
    import AppKit
    found = [str(view.stringValue())] if isinstance(view, AppKit.NSTextField) else []
    return found + [t for sub in view.subviews() for t in _texts(sub)]


@pytest.mark.parametrize("access,told", [("ask", True), ("denied", True), ("allowed", False), ("checking", False)])
def test_the_settings_page_says_when_nothing_can_move(pref, access, told):
    import test_settings_pages as pages
    pref.update(window_gap=10, window_keys_on=False)
    window = pages._window()
    window._facts_windows = lambda: {"rectangle": True, "taken": [], "access": access, "helper": True}
    texts = _texts(pages._built(window, "windows", 600).doc)
    assert ("Accessibility is off" in texts) is told
    assert "Rectangle moves your windows now" in texts           # (the shortcuts are off: nothing is "ready")


def test_a_layout_that_was_given_up_on_does_not_happen_later(world, monkeypatch):
    world.add(1)
    monkeypatch.setattr(windows, "LITE_WAIT", 1.05)
    service = lite_windows.Service()
    free = threading.Event()
    service.run(free.wait)                                       # an app that hangs holds the worker
    said = service.handlers()["window"]({"key": "left_half"})
    assert not said["ok"]
    after = threading.Event()
    free.set()
    service.run(after.set)
    assert after.wait(3) and world.at(1) == (100, 100, 800, 600)
    service.stop()


def test_slow_windows_do_not_hold_up_the_rest(world, monkeypatch):
    for wid in (1, 2, 3, 4):
        world.add(wid)
    clock = [0.0]
    monkeypatch.setattr(windows.time, "monotonic", lambda: clock[0])
    put = world.put
    monkeypatch.setattr(world, "put", lambda *a: clock.__setitem__(0, clock[0] + 4) or put(*a))
    done = windows.act("app_columns")
    assert done["ok"] and len(done["before"]) == 2 and "2 windows" in done["said"] and "2 more stayed where they were" in done["said"]


def test_a_window_that_stops_moving_is_not_said_to_have_moved(world, journal, monkeypatch):
    world.add(1)
    assert windows.act("left_half")["ok"]
    world.stuck.add(1)
    for key in ("right_half", "maximize", "app_grid"):
        assert not windows.act(key)["ok"], key
    step = {"kind": "window_frame", "app": "Safari", "title": "", "wid": 1, "pid": 1, "x": 5, "y": 50, "w": 300, "h": 300}
    assert mac.put_window(step).startswith("FAILED")
    world.stuck.clear()
    assert mac.put_window(step)[0].endswith("back where it was.") and world.at(1) == (5, 50, 300, 300)


def test_the_last_click_on_the_drag_switch_stays(pref, monkeypatch):
    import time

    from mint.tools import switches
    here = dict.fromkeys(windows.TILING, True)
    monkeypatch.setattr(switches, "_pref", lambda domain, key, default: here[key])
    monkeypatch.setattr(switches, "_write", lambda domain, key, on: time.sleep(0.03) or here.__setitem__(key, on))
    windows.want_drag(True)
    time.sleep(0.02)
    windows.want_drag(False)
    for thread in [t for t in threading.enumerate() if t.name == "window-drag"]:
        thread.join(5)
    assert pref["window_drag"] is False and all(here.values())


def test_clear_ends_a_recording(pref, monkeypatch):
    import AppKit
    import test_settings_pages as pages

    from mint.ui import settings
    ended = []
    monkeypatch.setattr(settings, "cancel_recording", lambda: ended.append(True))
    monkeypatch.setattr(lite_client, "request", lambda *a, **k: {"ok": False})
    window = pages._window()
    window._facts_windows = lambda: {"rectangle": False, "taken": [], "access": "allowed", "helper": True}
    page = pages._built(window, "windows", 600)

    def buttons(view):
        return ([view] if isinstance(view, AppKit.NSButton) else []) + [b for v in view.subviews() for b in buttons(v)]
    clear = next(b for b in buttons(page.doc) if "Clear" in (str(b.title()), str(b.toolTip()), str(b.accessibilityLabel())))
    ended.clear()
    clear.target().performSelector_withObject_(clear.action(), clear)
    assert ended and pref["window_keys"] == {"left_half": ""}


def test_a_repeat_that_changes_nothing_is_not_said_to_have_worked(world, journal):
    world.add(1)
    assert windows.act("left_half")["ok"]
    world.stuck.add(1)                                           # it no longer listens: two thirds can't have happened
    assert not windows.act("left_half")["ok"] and not windows.act("left_half")["ok"]
    assert windows.act("left_half", cycle=False)["ok"]           # (left half is where it is)
    world.stuck.clear()
    assert windows.act("left_half")["said"] == "Safari: first two thirds." and world.at(1) == (0, 25, 960, 875)


def test_a_drag_switch_macos_refuses_goes_back(pref, monkeypatch):
    from mint.tools import switches
    here = dict.fromkeys(windows.TILING, True)
    refuse = [windows.TILING[1]]

    def write(domain, key, on):
        if key in refuse:
            raise RuntimeError("macOS didn't save it")
        here[key] = on
    monkeypatch.setattr(switches, "_pref", lambda domain, key, default: here[key])
    monkeypatch.setattr(switches, "_write", write)

    def click(on):
        told = []
        windows.want_drag(on, lambda: told.append(True))
        for thread in [t for t in threading.enumerate() if t.name == "window-drag"]:
            thread.join(5)
        return told
    assert click(True) and all(here.values())
    assert not pref.get("window_drag") and not pref.get("window_mac_tiling")
    refuse.clear()
    assert not click(True) and pref["window_drag"] and not any(here.values())
    refuse.append(windows.TILING[1])
    assert click(False) and pref["window_drag"] and not any(here.values())     # still Mint's, whole
    refuse.clear()
    assert not click(False) and not pref["window_drag"] and all(here.values())


def test_side_by_side_with_one_that_will_not_move(world, monkeypatch):
    world.add(1)
    world.add(2, pid=2, app="Notes")
    world.stuck.add(2)
    monkeypatch.setattr(lite_client, "owns", lambda job: False)
    monkeypatch.setattr(mac, "_activate", lambda name: name)
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    for said in (mac.window("split", "Safari", "Notes"), mac.window("split", "Notes", "Safari")):
        assert said.startswith("FAILED: Notes didn't") and said.count("FAILED") == 1 and "Safari: " in said


def _monitors(monkeypatch):
    """Key monitors in place now (none of them real)."""
    from mint.ui import settings
    live = []

    class Events:
        @staticmethod
        def addLocalMonitorForEventsMatchingMask_handler_(mask, handle):
            live.append(handle)
            return handle

        @staticmethod
        def removeMonitor_(monitor):
            live.remove(monitor)
    monkeypatch.setattr(settings.AppKit, "NSEvent", Events)
    monkeypatch.setattr(windows, "pause_shortcuts", lambda on: None)
    monkeypatch.setattr(settings, "_recorder", [None])
    return live


def test_leaving_the_welcome_shortcuts_page_ends_the_recording(pref, monkeypatch):
    from types import SimpleNamespace

    from mint.ui import onboarding
    live = _monitors(monkeypatch)
    monkeypatch.setattr(onboarding, "_pop", lambda view: None)
    for first in ("talk", "dictate"):                            # another keycap, and the same one again
        page = SimpleNamespace(recording=None, key_cards={k: SimpleNamespace(keys=None) for k in ("talk", "dictate")},
                               _paint_keys=lambda key, text="": None, page=onboarding.PAGES.index("shortcuts"), view=True)
        onboarding.Onboarding._record(page, first, False)
        onboarding.Onboarding._record(page, "dictate", False)
        assert len(live) == 1 and page.recording == "dictate"
        onboarding.Onboarding._leave(page)
        assert not live and page.recording is None
    from mint.ui import settings
    ended = []                                                   # a Settings button waits while this page is left
    settings.record_keys(False, lambda text: None, ended.append)
    onboarding.Onboarding._leave(page)
    assert not live and ended == [None]


def test_clear_on_another_row_gives_the_waiting_button_its_keys_back(pref, monkeypatch):
    from types import SimpleNamespace

    from mint.ui import settings
    live = _monitors(monkeypatch)
    pref["shortcuts"] = {"talk": "ctrl+option+space", "hide": "ctrl+option+h"}

    def button():
        made = SimpleNamespace(title="")
        made.setTitle_ = lambda text: setattr(made, "title", text)
        return made
    one, two = button(), button()
    window = settings.SettingsWindow.__new__(settings.SettingsWindow)
    window._record_shortcut(one, "talk", False)
    assert one.title == "Press the keys…"
    window._set_shortcut("hide", "", two)
    assert not live and one.title == "⌃⌥Space" and two.title == "Not set"


def test_a_window_with_a_largest_size_skips_what_it_cannot_do(world, monkeypatch):
    world.add(1)
    put = world.put
    monkeypatch.setattr(world, "put", lambda w, f, area=None: put(w, (f[0], f[1], min(f[2], 715), f[3]), area))
    said = [windows.act("left_half") for _ in range(5)]
    assert all(one["ok"] for one in said), said
    assert [one["said"].partition(": ")[2] for one in said] == ["left half.", "first third.", "left half.", "first third.",
                                                                "left half."]
    assert world.at(1)[2] == 715
    world.stuck.add(1)
    before = len(windows._past), windows._past[1]
    assert not windows.act("left_half")["ok"] and (len(windows._past), windows._past[1]) == before


def test_the_drag_switch_says_no_only_after_a_no(pref, monkeypatch):
    import AppKit
    import test_settings_pages as pages
    from PyObjCTools import AppHelper
    told = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda call, *a: call(*a))
    monkeypatch.setattr(windows, "want_drag", lambda on, failed=None: told.append(failed))
    window = pages._window()
    window._facts_windows = lambda: {"rectangle": False, "taken": [], "access": "allowed", "helper": True}
    window.window = None

    def switches_in(view):
        return ([view] if isinstance(view, AppKit.NSSwitch) else []) + [s for v in view.subviews() for s in switches_in(v)]

    def page():
        doc = pages._built(window, "windows", 600).doc
        return switches_in(doc)[2], any("macOS didn't let" in t for t in _texts(doc))
    switch, says = page()
    assert not says
    switch.target().performSelector_withObject_(switch.action(), switch)
    told[-1]()
    switch, says = page()
    assert says
    switch.target().performSelector_withObject_(switch.action(), switch)
    assert not page()[1]                                         # it was tried again


# --- let go on the notch (mint.ui.notch_drop, in the full Mint; Lite remembers) ----------------------------------------------

def _drop(world, wid, start):
    shown = world.displays()[0]
    pid = next(w.pid for w in world.all if w.wid == wid)
    return {"pid": pid, "wid": wid, "display": [list(shown.whole), list(shown.free)], "start": list(start)}


def test_a_drop_goes_through_lite_which_can_put_it_back(world, monkeypatch):
    world.add(7)
    service = lite_windows.Service()
    asked = []
    monkeypatch.setattr(lite_client, "owns", lambda job: job == "windows")
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout, **a: asked.append(a) or service.handlers()[cmd](json.loads(json.dumps(a))))
    monkeypatch.setattr(undo, "record", lambda *a, **k: None)
    world.drag(7, (400, 40, 800, 600))
    assert windows.do("right_half", drop=_drop(world, 7, (100, 100, 800, 600))) == "Safari: right half."
    assert world.at(7) == (720, 25, 720, 875) and asked[0]["drop"]["wid"] == 7
    windows.act("restore")
    assert world.at(7) == (100, 100, 800, 600)                    # where it was before the drag
    for bad in ({}, {"pid": 1}, {**_drop(world, 7, (1, 2, 3, 4)), "start": [1]}, 5):
        assert windows.do("left_half", drop=bad).startswith("FAILED")
        assert not service.handlers()["window"]({"key": "left_half", "drop": bad})["ok"]
    assert world.at(7) == (100, 100, 800, 600)                    # never another window instead
    service.stop()


def test_lite_follows_drags_for_the_notch_without_the_edges(world, pref, monkeypatch):
    from mint.ui import window_snap
    monkeypatch.setattr(window_snap.Drag, "listen", lambda self: None)
    service = lite_windows.Service()
    pref.update(window_drag=False, notch_mode=False, notch_drag_windows=True)
    service.sync_drag()
    assert service.drag is None
    pref["notch_mode"] = True
    service.prefs_changed("notch_mode")
    assert service.drag is not None and not service.drag.edges and not service._status({})["drag"]
    pref["window_drag"] = True
    service.prefs_changed("window_drag")
    assert service.drag.edges and service._status({})["drag"]
    pref.update(window_drag=False, notch_drag_windows=False)
    service.prefs_changed("notch_drag_windows")
    assert service.drag is None
    service.stop()


def test_without_the_edges_only_the_old_size_comes_back(drag, world):
    drag.edges = False
    world.add(7)
    windows.act("maximize", wid=7, pid=world.all[0].pid, start=(100, 100, 800, 600))
    _pull(drag, world, 7, (720, 40), (720, 200))
    assert world.at(7)[2:] == (800, 600)
    _pull(drag, world, 7, (720, 200), (1, 450))
    drag.let_go((1, 450))
    assert world.at(7)[2:] == (800, 600) and not drag.sheet.log


@pytest.mark.parametrize("start, now", [((720, 30), (420, 95, 800, 600)), ((5, 40), (102, 95, 800, 600)), ((1436, 40), (540, 85, 800, 600)),
                                        ((720, 30), (320, 95, 800, 600))])
def test_a_window_that_gets_its_old_size_back_is_still_being_dragged(drag, world, start, now):
    """Mint's other half did that, before this one had seen the window move. Also taken near its edge, or pulled straight down."""
    world.add(7, frame=(0, 25, 1440, 875))
    drag.moved(start)
    world.drag(7, now)
    drag.moved((820, 100))
    assert drag.moving and not drag.other


@pytest.mark.parametrize("start, before, now", [
    ((103, 400), (100, 100, 800, 600), (60, 100, 840, 600)),       # the left edge
    ((897, 698), (100, 100, 800, 600), (100, 100, 900, 700)),      # the corner
    ((1037, 400), (400, 100, 640, 600), (2, 100, 1436, 600)),      # with Option: both sides at once
    ((1197, 400), (400, 200, 800, 400), (400, 140, 1040, 520)),    # with Shift: in proportion
    ((500, 101), (100, 100, 800, 600), (100, 60, 800, 640)),       # the top
    ((736, 400), (720, 25, 720, 875), (735, 25, 705, 875)),        # pulled in fast: first seen well inside the window
    ((112, 400), (100, 100, 800, 600), (112, 100, 776, 600)),      # the same with Option
    ((500, 300), (100, 100, 800, 600), (100, 100, 700, 500))])     # the app did that itself
def test_a_window_whose_size_is_pulled_is_not_being_dragged(drag, world, start, before, now):
    world.add(7, frame=before)
    drag.moved(start)
    world.drag(7, now)
    drag.moved((1439, 400))
    drag.let_go((1439, 400))
    assert world.at(7) == now and not drag.sheet.log


def test_without_the_edges_a_shortcuts_place_is_left_alone(drag, world):
    drag.edges = False
    world.add(7)
    windows.act("maximize")                                       # by a shortcut
    _pull(drag, world, 7, (720, 40), (720, 200))
    assert world.at(7)[2:] == (1440, 875)
    drag.let_go((720, 200))
    windows.act("right_half", wid=7, pid=world.all[0].pid, start=(100, 100, 800, 600))       # let go on the notch
    drag._last = (900, 40)
    _pull(drag, world, 7, (900, 40), (900, 200))
    assert world.at(7)[2:] == (800, 600)
