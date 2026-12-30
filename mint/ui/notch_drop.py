# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What the notch offers for something dragged to it.

    a window    ┌▌ ┐┌ ▐┐┌▀▀┐┌▄▄┐┌██┐…      let it go on a layout; a tinted sheet shows where it will be
    a file      ╎ Keep it here ╎ [AirDrop] [Smaller] [To JPG] [Zip] …     the shelf, and what can be done with it (mint/drops)

window_tiles(w, h) and file_drop(w, h, paths) make the notch's scenes: (view, controller), as in notch_fx. WindowDrag follows a window
that is being dragged (window_snap has the same for the screen's edges, in Mint Lite) and asks the notch what is under the pointer.
Main thread; the window itself is moved on a thread of its own.
"""

from __future__ import annotations

import logging
import threading

import AppKit
import objc
from PyObjCTools import AppHelper

from mint import drops
from mint.core import prefs
from mint.tools import windows
from mint.ui import card_view, notch_fx, window_snap
from mint.widgets import kit

log = logging.getLogger("mint.ui.notch_drop")

LAYOUTS, WINDOWS, FILES = "notch_drag_layouts", "notch_drag_windows", "notch_drag_files"
USUAL = ("left_half", "right_half", "top_half", "bottom_half", "maximize", "almost_maximize",
         "left_third", "center_third", "right_third", "left_two_thirds", "right_two_thirds", "center_half")
MOST = 16                           # layouts in the notch: two rows of eight
GAP, SHELF_W = 8.0, 190.0
FILE_ACROSS, TILE_H = 4, 71.0       # a file's tiles: four next to each other, then one more row (the notch grows for the third)
SHORT = {"left_half": "Left", "right_half": "Right", "top_half": "Top", "bottom_half": "Bottom", "center_half": "Middle",
         "maximize": "Full", "almost_maximize": "Almost full", "left_third": "1st third", "center_third": "2nd third",
         "right_third": "3rd third", "left_two_thirds": "Left ⅔", "center_two_thirds": "Middle ⅔", "right_two_thirds": "Right ⅔",
         "first_three_fourths": "Left ¾", "last_three_fourths": "Right ¾", "first_fourth": "1st quarter", "second_fourth": "2nd quarter",
         "third_fourth": "3rd quarter", "last_fourth": "4th quarter"}


def places() -> list[str]:
    """Every layout that is a place on the screen: what can be chosen."""
    return [layout.key for layout in windows.LAYOUTS if layout.part is not None]


def chosen_layouts() -> list[str]:
    """The layouts the notch offers. (All of them switched off: the usual ones; the switch above turns the whole thing off.)"""
    saved, known = prefs.get(LAYOUTS), set(places())
    keys = [k for k in saved if isinstance(k, str) and k in known] if isinstance(saved, list) else []
    return list(dict.fromkeys(keys))[:MOST] or list(USUAL)


class MintDropTiles(AppKit.NSView):
    """Tiles to let something go on: [(key, words, picture, tint)] in one or more rows."""

    def initWithFrame_(self, frame):
        self = objc.super(MintDropTiles, self).initWithFrame_(frame)
        if self is not None:
            self.tiles, self.lit = [], ""
        return self

    def isFlipped(self):
        return True

    def hitTest_(self, point):
        return None                                 # (only something that is being dragged comes here)

    @objc.python_method
    def show(self, tiles, widest: float = 116.0, rows: int = 0) -> None:
        size = self.bounds().size
        rows = rows or (1 if len(tiles) <= 4 else 2)
        across = max(1, -(-len(tiles) // rows))
        w = min(widest, (size.width - GAP * (across - 1)) / across)
        h = (size.height - GAP * (rows - 1)) / rows
        left = (size.width - across * w - GAP * (across - 1)) / 2
        self.tiles = [(tile, AppKit.NSMakeRect(left + (n % across) * (w + GAP), (n // across) * (h + GAP), w, h))
                      for n, tile in enumerate(tiles)]
        self.setNeedsDisplay_(True)

    @objc.python_method
    def at(self, point) -> str:
        """The tile under a point of this view."""
        return next((tile[0] for tile, box in self.tiles if AppKit.NSPointInRect(point, box)), "")

    @objc.python_method
    def light(self, key: str) -> None:
        if key != self.lit:
            self.lit = key
            self.setNeedsDisplay_(True)
            if key:
                from mint.ui import feel
                feel.haptic("alignment")

    def drawRect_(self, rect):
        for (key, words, picture, tint), box in self.tiles:
            x, y, w, h = box.origin.x, box.origin.y, box.size.width, box.size.height
            lit, rgb = key == self.lit, kit.rgb(tint, "mint")
            card_view.fill(x, y, w, h, 13, AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 0.30) if lit else
                           AppKit.NSColor.colorWithWhite_alpha_(1.0, 0.075))
            if lit:
                edge = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
                    AppKit.NSMakeRect(x + .75, y + .75, w - 1.5, h - 1.5), 12.25, 12.25)
                edge.setLineWidth_(1.5)
                AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 0.95).set()
                edge.stroke()
            two = " " in words and card_view.measure(words, "s") > w - 10        # ("Remove background": on two lines)
            middle = y + h / 2 - (13 if two else 9)
            app, side = picture.startswith("app:"), 28.0 if h < 90 else 36.0
            if app:
                card_view.fill(x + (w - side) / 2, middle - side / 2 - 1, side, side, side * 0.25, AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, 1.0))
            art = card_view.symbol(picture.removeprefix("app:"), side * 0.5 if app else 19 if h < 90 else 24, (1, 1, 1) if lit or app else rgb)
            if art is not None:
                size = art.size()
                card_view.draw_image(art, x + (w - size.width) / 2, middle - size.height / 2 - app, size.width, size.height)
            card_view.draw_words(words, x + 4, y + h / 2 + (5 if two else 11), w - 8, 29 if two else 15, "s", align="center", lines=2 if two else 1,
                                 color=AppKit.NSColor.colorWithWhite_alpha_(1.0, 1.0 if lit else 0.72))


class _Scene:
    """What the notch needs of a scene."""

    def __init__(self, w: float, h: float) -> None:
        self.view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))
        self.view.setWantsLayer_(True)

    def under(self, point) -> str:
        """The tile under a point of the notch's window; it lights up. (Not while the notch shows something else.)"""
        if self.view.isHidden():
            return ""
        key = self.tiles.at(self.tiles.convertPoint_fromView_(point, None))
        self.tiles.light(key)
        return key

    def close(self) -> None:
        self.view.removeFromSuperview()


class WindowTiles(_Scene):
    def __init__(self, w: float, h: float) -> None:
        super().__init__(w, h)
        self.tiles = MintDropTiles.alloc().initWithFrame_(self.view.bounds())
        self.tiles.show([(key, SHORT.get(key, windows.title(key)), f"layout:{key}", "mint") for key in chosen_layouts()])
        self.view.addSubview_(self.tiles)


class FileDrop(_Scene):
    """The shelf on the left (letting go anywhere outside a tile is the shelf too), the actions on the right."""

    def __init__(self, w: float, h: float, offers) -> None:
        rows = -(-len(offers) // FILE_ACROSS)
        h = max(h, rows * (TILE_H + GAP) - GAP)
        super().__init__(w, h)
        self.offers = {f"{drop.id} {choice.key}": (drop, choice) for drop, choice in offers}
        _, self.shelf = notch_fx.drop_zone(SHELF_W, h, "Keep it here")
        self.view.addSubview_(self.shelf.view)
        self.tiles = MintDropTiles.alloc().initWithFrame_(AppKit.NSMakeRect(SHELF_W + GAP, 0, w - SHELF_W - GAP, h))
        self.tiles.show([(key, choice.label, ("app:" if choice.app else "") + choice.symbol, choice.tint)
                         for key, (_, choice) in self.offers.items()], 130, rows)
        self.view.addSubview_(self.tiles)

    def over(self, point) -> None:
        self.shelf.hover(not self.under(point))

    def hover(self, on: bool) -> None:
        self.shelf.hover(on)
        if not on:
            self.tiles.light("")

    def dropped(self) -> None:
        self.shelf.dropped()

    def close(self) -> None:
        self.shelf.close()
        super().close()


def window_tiles(w: float, h: float):
    scene = WindowTiles(w, h)
    return scene.view, scene


def file_drop(w: float, h: float, paths: list[str]):
    """The scene for files coming to the notch: with their actions, or (none, or switched off) the shelf alone, as it was."""
    offers = drops.offers(paths) if prefs.get(FILES) is not False else []
    if not offers:
        return notch_fx.drop_zone(w, h)
    scene = FileDrop(w, h, offers)
    return scene.view, scene


class WindowDrag(window_snap.Drag):
    """A window that is being dragged, anywhere: near the notch, the notch offers its layouts."""

    def __init__(self, notch, **parts) -> None:
        self.notch = notch
        super().__init__(self._away, **parts)

    def aim(self, point, display) -> str:
        top = AppKit.NSScreen.screens()[0].frame().size.height
        return self.notch.window_near(point[0], top - point[1])

    def drop(self) -> None:
        was = self.moving
        super().drop()
        if was:
            self.notch.window_gone()

    def lay_out(self, key: str, display, window) -> None:
        """Through windows.do: Mint Lite remembers where a window was, for "Put it back" and for dragging it out again."""
        wid, pid, frame = window
        drop = {"pid": pid, "wid": wid, "display": [list(display.whole), list(display.free)], "start": list(frame)}
        self._away(lambda: self._said(windows.do(key, drop=drop)))

    @staticmethod
    def _away(job) -> None:
        def work():
            try:
                job()
            except Exception:
                log.warning("a window dropped on the notch", exc_info=True)
        threading.Thread(target=work, daemon=True, name="notch-window").start()

    def _said(self, said: str) -> None:
        from mint.ui import notch_windows
        wrong = notch_windows.plain(said)
        if wrong:
            AppHelper.callAfter(self.notch.show_error, "The window stayed where it was", wrong)
