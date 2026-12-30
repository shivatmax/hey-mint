# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Windows and files dragged to the notch: the tiles, what they do, and the drops (mint/drops)."""
import ast
import re
import types
from pathlib import Path

import AppKit
import pytest

from mint import drops
from mint.core import own_settings, prefs
from mint.drops import kit
from mint.tools import file_ops, windows
from mint.ui import notch, notch_drop, notch_shelf
from mint.widgets.kit import _HEX, TINTS


def _file(tmp_path, *names):
    out = []
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"x" * 100)
        out.append(str(path))
    return out


# --- the drops --------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ident", drops.ids())
def test_every_drop_describes_itself_and_offers_real_tiles(ident, tmp_path):
    drop = drops.get(ident)
    assert drop is not None and drop.title and drop.about.endswith(".")
    for names in (["a.png"], ["a.pdf"], ["a.png", "b.png"], ["a.zip"], ["a.xyz"], ["a.mp4"]):
        for choice in drop.choices(_file(tmp_path, *names)):
            assert choice.key and 0 < len(choice.label) <= 20 and (choice.tint in TINTS or _HEX.fullmatch(choice.tint))
            assert AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(choice.symbol, None) is not None, choice.symbol
    source = Path(drops.__path__[0], ident, "__init__.py").read_text(encoding="utf-8")
    top = [n for n in ast.parse(source).body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert all(getattr(n, "module", "") == "mint.drops.kit" for n in top)           # (an unused one costs nothing)


def test_the_guides_example_works(tmp_path):
    words = Path(drops.__path__[0], "README.md").read_text(encoding="utf-8")
    space: dict = {}
    exec(re.search(r"```python\n(.*?)```", words, re.S)[1], space)
    drop = space["DROP"]
    assert isinstance(drop, kit.Drop) and drop.choices(["/a"])[0].label == "Copy name" and drop.id not in drops.ids()


def test_offers_leaves_out_what_is_off_and_what_fails(monkeypatch, tmp_path):
    class One(kit.Drop):
        id, title, about = "one", "One", "One."

        def choices(self, paths):
            return [kit.Choice(str(n), "Tile", "star") for n in range(9)]

    class Bad(One):
        id = "bad"

        def choices(self, paths):
            raise RuntimeError("no")

    class Two(One):
        id, order = "two", 60
    monkeypatch.setattr(drops, "every", lambda: [One(), Bad(), Two()])
    got = drops.offers(["/a"])
    assert len(got) == drops.MOST and [d.id for d, _ in got] == ["one"] * 6 + ["two"] * 6
    assert [c.key for _, c in got] == ["0", "1", "2", "3", "4", "8"] * 2          # (the last one of each stays: "All actions")
    drops.turn("one", False)
    assert not drops.is_on("one") and {d.id for d, _ in drops.offers(["/a"])} == {"two"}
    drops.turn("one", True)
    assert drops.is_on("one") and prefs.get(drops.OFF) == []
    assert drops.offers([]) == []


def test_file_actions_offers_the_wheel_and_a_way_to_all_the_others(tmp_path, monkeypatch):
    monkeypatch.setattr(file_ops, "enabled", lambda: True)
    keys = [c.key for c in drops.get("file_actions").choices(_file(tmp_path, "a.png"))]
    wheel = [w.key for w in file_ops.wheel_ops([Path(p) for p in _file(tmp_path, "a.png")]) if w.op]
    assert keys == [*wheel, "all"] and "compress:target" in keys
    monkeypatch.setattr(file_ops, "enabled", lambda: False)
    assert drops.get("file_actions").choices(_file(tmp_path, "a.png")) == []


def test_file_actions_runs_the_action_that_was_picked(tmp_path, monkeypatch):
    from mint.ui import file_order, file_wheel
    ran, asked = [], []
    monkeypatch.setattr(file_ops, "enabled", lambda: True)
    monkeypatch.setattr(file_wheel.wheel, "run", lambda item, paths, point, **k: ran.append((item.key, [p.name for p in paths], point)))
    monkeypatch.setattr(file_order, "ask", lambda paths, done: asked.append(done(paths[::-1])))
    drop = drops.get("file_actions")
    drop.do("zip", _file(tmp_path, "a.png"), "here")
    drop.do("merge", _file(tmp_path, "a.png", "b.png"), "here")
    drop.do("no such action", _file(tmp_path, "a.png"), "here")
    panels, opened, values = [], [], []
    monkeypatch.setattr(file_ops, "open_panel", lambda files: panels.append([p.name for p in files]))
    monkeypatch.setattr(file_wheel.wheel, "close", lambda *a, **k: None)
    monkeypatch.setattr(file_wheel.wheel, "open", lambda paths, point: opened.append(([p.name for p in paths], point)))
    monkeypatch.setattr(file_wheel.wheel, "view", object(), raising=False)
    monkeypatch.setattr(file_wheel.wheel, "_ask", lambda item: values.append(item.key))
    drop.do("all", _file(tmp_path, "a.png"), "here")
    drop.do("compress:target", _file(tmp_path, "a.png"), "here")        # needs a number: the wheel opens there, with its box
    assert panels == [["a.png"]] and opened == [(["a.png"], "here")] and values == ["compress:target"]
    assert ran == [("zip", ["a.png"], "here"), ("merge", ["b.png", "a.png"], "here")] and len(asked) == 1


# --- the scenes ------------------------------------------------------------------------------------------------------------------------------

def _pane(scene_view):
    root = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 900, 400))
    scene_view.setFrameOrigin_(AppKit.NSMakePoint(100, 50))
    root.addSubview_(scene_view)
    return root


@pytest.mark.parametrize("count", [1, 4, 5, 12, 16])
def test_every_tile_can_be_hit_and_none_overlaps(count):
    tiles = notch_drop.MintDropTiles.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 616, 150))
    tiles.show([(str(n), "Left", "star", "mint") for n in range(count)])
    for tile, box in tiles.tiles:
        middle = AppKit.NSMakePoint(AppKit.NSMidX(box), AppKit.NSMidY(box))
        assert tiles.at(middle) == tile[0] and box.size.width > 60
        assert box.origin.x >= 0 and AppKit.NSMaxX(box) <= 616.01 and AppKit.NSMaxY(box) <= 150.01
    assert tiles.at(AppKit.NSMakePoint(-5, 5)) == ""


def test_the_layouts_are_the_chosen_ones():
    assert notch_drop.chosen_layouts() == list(notch_drop.USUAL) and set(notch_drop.USUAL) <= set(notch_drop.places())
    prefs.set(notch_drop.LAYOUTS, ["top_left", "gone", 5, "left_half", "top_left", "restore"])
    assert notch_drop.chosen_layouts() == ["top_left", "left_half"]
    view, scene = notch_drop.window_tiles(616, 150)
    assert [t[0][0] for t in scene.tiles.tiles] == ["top_left", "left_half"]
    prefs.set(notch_drop.LAYOUTS, list(notch_drop.places()))
    assert len(notch_drop.chosen_layouts()) == notch_drop.MOST
    for bad in (None, "x", {}):
        prefs.set(notch_drop.LAYOUTS, bad)
        assert notch_drop.chosen_layouts() == list(notch_drop.USUAL)


def test_a_file_lights_its_tile_and_the_shelf_everywhere_else(monkeypatch, tmp_path):
    monkeypatch.setattr(file_ops, "enabled", lambda: True)
    view, scene = notch_drop.file_drop(616, 150, _file(tmp_path, "a.png"))
    _pane(view)
    view.setHidden_(False)
    tile, box = scene.tiles.tiles[0]
    spot = scene.tiles.convertPoint_toView_(AppKit.NSMakePoint(AppKit.NSMidX(box), AppKit.NSMidY(box)), None)
    scene.over(spot)
    assert scene.tiles.lit == tile[0] and not scene.shelf._hover
    scene.over(AppKit.NSMakePoint(120, 100))
    assert scene.tiles.lit == "" and scene.shelf._hover
    scene.close()
    prefs.set(notch_drop.FILES, False)
    _, plain = notch_drop.file_drop(616, 150, _file(tmp_path, "a.png"))
    assert not hasattr(plain, "under")                                  # switched off: the drop zone as it was
    plain.close()


@pytest.mark.parametrize("count", [1, 4, 5, 8, 9, 12])
def test_the_card_grows_so_that_every_tile_for_a_file_has_room(monkeypatch, tmp_path, count):
    class Many(kit.Drop):
        id, title, about = "many", "Many", "Many."

        def choices(self, paths):
            return [kit.Choice(str(n), "Remove background", "star", "#22B07D", app=n % 2 == 0) for n in range(count)]
    monkeypatch.setattr(drops, "every", lambda: [Many()])
    view, scene = notch_drop.file_drop(616, 150, _file(tmp_path, "a.png"))
    room, boxes = scene.tiles.bounds().size, [box for _, box in scene.tiles.tiles]
    assert len(boxes) == count and view.frame().size.height == max(150, -(-count // 4) * 79 - 8) == room.height
    for n, box in enumerate(boxes):
        assert box.size.width >= 97 and box.size.height >= 70.9 and box.origin.x >= 0
        assert AppKit.NSMaxX(box) <= room.width + .01 and AppKit.NSMaxY(box) <= room.height + .01
        assert not any(AppKit.NSIntersectsRect(box, other) for other in boxes[n + 1:])
    scene.tiles.light(scene.tiles.tiles[0][0][0])
    picture = scene.tiles.bitmapImageRepForCachingDisplayInRect_(scene.tiles.bounds())
    scene.tiles.cacheDisplayInRect_toBitmapImageRep_(scene.tiles.bounds(), picture)      # (it draws)
    first, side = boxes[0], picture.pixelsWide() / room.width
    colour = picture.colorAtX_y_(int((AppKit.NSMidX(first) - 11) * side), int((AppKit.NSMidY(first) - 24) * side))
    assert colour.greenComponent() > colour.redComponent() + 0.2                         # the app's icon has the app's colour
    scene.close()


# --- in the notch --------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def mint(monkeypatch):
    """A notch without a screen: 200 x 32 at (1000, 900), its window 900 x 860 around it."""
    one = notch.Notch()
    one.phase, one.cx, one.top, one.nw, one.nh = "on", 1000.0, 900.0, 200.0, 32.0
    one.box = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, notch.WIN_W, notch.WIN_H))
    one.panel = types.SimpleNamespace(convertPointFromScreen_=lambda p: AppKit.NSMakePoint(p.x - 1000 + notch.WIN_W / 2, p.y - 900 + notch.WIN_H))
    monkeypatch.setattr(one, "_composing", lambda: False)
    monkeypatch.setattr(one, "_conceal", lambda view: None)
    monkeypatch.setattr(notch.gfx, "kick_soon", lambda *a: None)
    later = []
    monkeypatch.setattr(notch.AppHelper, "callLater", lambda s, fn, *a: later.append(fn))
    one.later = later
    return one


def test_a_window_opens_the_notch_only_at_the_notch(mint):
    assert mint.window_near(1000, 700) == "" and mint._scene is None
    assert mint.window_near(400, 890) == "" and mint._scene is None     # the menu bar, far to the side
    assert mint.window_near(1000, 850) == "" and mint._scene is None    # just under it
    mint.window_near(1000, 890)
    assert mint._scene[0] == "windows" and mint._window_here
    view = mint._scene[1]
    view.setFrameOrigin_(AppKit.NSMakePoint((notch.WIN_W - 616) / 2, notch.WIN_H - 32 - 8 - 150))
    mint._scene[2].view.setHidden_(False)
    first, box = mint._scene[2].tiles.tiles[0]
    assert mint.window_near(1000 - 308 + AppKit.NSMidX(box), 900 - 40 - AppKit.NSMidY(box)) == "left_half"
    assert mint.window_near(1000, 500) == "" and not mint._window_here  # away again: it folds with the next look
    mint.window_gone()
    assert mint._scene is None and not mint.st.armed


def test_letting_a_window_go_lays_it_out(mint, monkeypatch):
    done, sheets, frames = [], [], {7: (100.0, 100.0, 800.0, 500.0)}
    display = windows.Display((0.0, 0.0, 2000.0, 900.0), (0.0, 32.0, 2000.0, 868.0))
    mac = types.SimpleNamespace(on_screen=lambda: [(7, 4242, frames[7])], frame_of=lambda wid: frames.get(wid), displays=lambda: [display])
    sheet = types.SimpleNamespace(show=sheets.append, hide=lambda: sheets.append(None))
    ticks = iter(range(1000))
    drag = notch_drop.WindowDrag(mint, sheet=sheet, mac=mac, clock=lambda: next(ticks))
    monkeypatch.setattr(drag, "_away", lambda job: job())
    monkeypatch.setattr(notch_drop.WindowDrag, "aim", lambda self, p, d: mint.window_near(p[0], 900 - p[1]))
    monkeypatch.setattr(windows, "do", lambda key, drop: done.append((key, drop["wid"], tuple(drop["start"]))) or "Safari: right half.")
    drag.moved((500, 110))
    frames[7] = (560.0, 95.0, 800.0, 500.0)
    drag.moved((960, 105))
    assert mint._scene is None
    drag.moved((1000, 10))
    mint._scene[1].setHidden_(False)
    mint._scene[1].setFrameOrigin_(AppKit.NSMakePoint((notch.WIN_W - 616) / 2, notch.WIN_H - 32 - 8 - 150))
    _, box = mint._scene[2].tiles.tiles[1]
    spot = (1000 - 308 + AppKit.NSMidX(box), 40 + AppKit.NSMidY(box))
    drag.moved(spot)
    assert sheets[-1] == (1000.0, 32.0, 1000.0, 868.0)                  # the right half, shown before it is let go
    drag.let_go(spot)
    assert done == [("right_half", 7, (100.0, 100.0, 800.0, 500.0))] and mint._scene is None and sheets[-1] is None


def test_files_let_go_on_a_tile_go_there_and_not_on_the_shelf(mint, monkeypatch, tmp_path):
    got, parked = [], []

    class Take(kit.Drop):
        id, title, about = "take", "Take", "Takes."

        def choices(self, paths):
            return [kit.Choice("it", "Take it", "star")]

        def do(self, key, paths, point):
            got.append((key, paths))
    monkeypatch.setattr(drops, "every", lambda: [Take()])
    monkeypatch.setattr(notch_shelf, "add_paths", lambda paths: parked.append(paths) or 1)
    monkeypatch.setattr(notch_shelf, "set_drag_over", lambda on: None)
    paths = _file(tmp_path, "a.png")
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    board.clearContents()
    board.writeObjects_([AppKit.NSURL.fileURLWithPath_(paths[0])])
    assert mint.dragged_in(board, AppKit.NSMakePoint(5, 5)) and mint._scene[0] == "drop"
    scene = mint._scene[2]
    scene.view.setHidden_(False)
    _, box = scene.tiles.tiles[0]
    spot = scene.tiles.convertPoint_toView_(AppKit.NSMakePoint(AppKit.NSMidX(box), AppKit.NSMidY(box)), None)
    assert mint.dropped(board, spot) and not parked and mint._scene is None and mint.drag_until == 0.0
    assert not got                                                      # (after the drag is over)
    [fn() for fn in list(mint.later)]
    assert [(k, [Path(p).name for p in ps]) for k, ps in got] == [("it", ["a.png"])]
    mint.dragged_in(board, AppKit.NSMakePoint(5, 5))
    assert mint.dropped(board, AppKit.NSMakePoint(5, 5)) and len(parked) == 1 and len(got) == 1
    board.releaseGlobally()


def test_windows_are_followed_only_when_that_can_do_something(mint, monkeypatch):
    calls = []
    monkeypatch.setattr(notch_drop.WindowDrag, "listen", lambda self: calls.append("on"))
    monkeypatch.setattr(notch_drop.WindowDrag, "stop", lambda self: calls.append("off"))
    monkeypatch.setattr(notch, "_live", [True])
    monkeypatch.setattr(notch.parts, "has", lambda key: True)
    mint.watch_windows()
    mint.watch_windows()
    prefs.set(notch_drop.WINDOWS, False)
    mint.watch_windows()
    prefs.set(notch_drop.WINDOWS, True)
    monkeypatch.setattr(notch.parts, "has", lambda key: False)          # Mint Windows isn't installed
    mint.watch_windows()
    assert calls == ["on", "off"]


def test_the_switches_can_be_named():
    assert own_settings.named_in("drag to the notch").key == "notch_drag_windows"
    assert own_settings.named_in("actions for a dragged file").key == "notch_drag_files"


# --- the review ----------------------------------------------------------------------------------------------------------------------------------

def test_a_window_on_a_display_above_leaves_the_notch_alone(mint):
    assert mint.window_near(1000, 1500) == "" and mint._scene is None
    mint.window_near(1000, 900)                                         # its own very top line counts
    assert mint._scene is not None
    mint.window_near(1000, 1900)
    assert not mint._window_here


def test_tiles_that_are_not_on_show_can_not_be_hit(mint):
    mint.window_near(1000, 890)
    scene = mint._scene[2]
    _, box = scene.tiles.tiles[0]
    spot = scene.tiles.convertPoint_toView_(AppKit.NSMakePoint(AppKit.NSMidX(box), AppKit.NSMidY(box)), None)
    assert scene.view.isHidden() and scene.under(spot) == ""
    scene.view.setHidden_(False)
    assert scene.under(spot) == "left_half"


@pytest.mark.parametrize("scene", ["windows", "drop"])
def test_nothing_takes_the_tiles_away_in_the_middle_of_a_drag(mint, monkeypatch, scene):
    monkeypatch.setattr(notch, "_live", [True])
    shown = []
    mint.hud, mint.mode, mint._window_here, mint.drag_until = types.SimpleNamespace(_activity=None), "home", True, 1e12
    mint._show_scene(scene, notch_drop.window_tiles)
    monkeypatch.setattr(mint, "show_error", lambda *a: shown.append(a))
    mint.set_progress(0.4, "Working")
    now = notch.time.monotonic()
    mint._failed = (now, "It broke.", "")
    mint._scenes(now, AppKit.NSMakePoint(0, 0), False, "sleeping", None)
    assert mint._scene[0] == scene and not shown
    mint._hide_scene(scene)
    mint._scenes(now + 1, AppKit.NSMakePoint(0, 0), False, "sleeping", None)
    assert len(shown) == 1                                              # after the drag


def test_the_next_drag_gets_tiles_for_its_own_files(mint, monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(drops, "offers", lambda paths: seen.append([Path(p).name for p in paths]) or [])
    monkeypatch.setattr(notch_shelf, "set_drag_over", lambda on: None)
    monkeypatch.setattr(notch_shelf, "add_paths", lambda paths: 1)
    board = AppKit.NSPasteboard.pasteboardWithUniqueName()
    for name in ("a.png", "b.mp4"):
        board.clearContents()
        board.writeObjects_([AppKit.NSURL.fileURLWithPath_(_file(tmp_path, name)[0])])
        for _ in range(3):
            assert mint.dragged_in(board, AppKit.NSMakePoint(5, 5))
        assert mint.dropped(board, AppKit.NSMakePoint(5, 5))
    assert seen == [["a.png"], ["b.mp4"]]
    prefs.set("notch_shelf", False)
    assert not mint.dragged_in(board, AppKit.NSMakePoint(5, 5))         # no shelf: the notch takes no files
    board.releaseGlobally()


def test_a_name_that_ends_in_a_space_is_its_own_file(tmp_path):
    plain, spaced = _file(tmp_path, "n.txt", "n.txt ")
    assert [str(p) for p in file_ops.clean_paths([spaced])[0]] == [spaced]
    assert [str(p) for p in file_ops.clean_paths([f" {plain} ", plain])[0]] == [plain]


def test_more_files_than_one_job_takes_are_not_cut_short(tmp_path, monkeypatch):
    monkeypatch.setattr(file_ops, "enabled", lambda: True)
    paths = _file(tmp_path, *[f"{n}.png" for n in range(file_ops.MAX_FILES + 1)])
    drop = drops.get("file_actions")
    assert drop.choices(paths) == [] and drop.choices(paths[:-1])
    assert len(file_ops.clean_paths(paths)[0]) == file_ops.MAX_FILES


def test_an_order_that_is_no_number_leaves_out_only_that_drop(monkeypatch):
    import sys

    class Odd(kit.Drop):
        id, title, about, order = "odd", "Odd", "Odd.", "5"
    monkeypatch.setitem(sys.modules, "mint.drops.odd", types.SimpleNamespace(DROP=Odd()))
    monkeypatch.setattr(drops, "_found", {})
    monkeypatch.setattr(drops, "ids", lambda: ["airdrop", "odd"])
    assert [d.id for d in drops.every()] == ["airdrop"]


def test_the_layout_boxes_show_what_the_notch_offers(monkeypatch):
    from mint.ui import settings
    monkeypatch.setattr(settings.AppKit, "NSBeep", lambda: None)
    window = settings.SettingsWindow({"audio_status": lambda: "ok"})
    window.target = settings._SettingsTarget.alloc().initWithOwner_(window)
    doc = settings._SettingsFlipped.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 640, 10))
    page = settings._Page(window, doc, 600)
    page.section()
    window._notch_layout_rows(page)
    boxes = [b for b in _all(doc) if isinstance(b, AppKit.NSButton)]
    assert len(boxes) == len(notch_drop.places())

    def ticked():
        return {k for k, b in zip(notch_drop.places(), boxes) if b.state() == 1}

    def click(box):
        box.setState_(0 if box.state() else 1)
        AppKit.NSApplication.sharedApplication().sendAction_to_from_(box.action(), box.target(), box)
    for box in boxes:
        if box.state() == 0:
            click(box)
        assert ticked() == set(notch_drop.chosen_layouts())
    assert len(ticked()) == notch_drop.MOST
    for box in boxes:
        if box.state() == 1:
            click(box)
        assert ticked() == set(notch_drop.chosen_layouts())


def _all(view):
    out = [view]
    for one in view.subviews():
        out += _all(one)
    return out
