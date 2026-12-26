# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's Windows tab: one click lays out the window in front, or all the windows of its app.

    (icon) Safari  ·  3 windows here                                      Shortcuts
    [▌ ][ ▐][▀ ][▄ ] …  halves, corners, whole screen
    [▌ ][▐ ][ ▌] …      thirds, larger, smaller, centre, put it back, next display
    All 3 Safari windows  [▚][|||][≡][▌:][stack]      Every app  [▚][|||][stack]

Each is a small picture of the screen (mint.ui.window_art) and its name; the tooltip has its shortcut. mint.tools.windows does
the work, on a background thread; what went wrong is said in a line under the tiles.

The API the notch uses: view(width) -> (NSView, update), height(), available(), and on_settings set by the notch. The front
app is read when the tab shows and every LOOK_EVERY s while it does; never otherwise.
"""

from __future__ import annotations

import logging
import threading
import time

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.tools import windows
from mint.ui import gfx, kinetics, window_art

log = logging.getLogger("mint.ui.notch_windows")

COLS, CELL_H, GAP = 11, 44.0, 4.0
HEAD_H, LABEL_H, ART_W = 24.0, 16.0, 30.0
NOTE_H, NOTE_FOR = 20.0, 9.0
LOOK_EVERY = 2.0
AMBER = (1.0, 0.72, 0.26)
FIRST = ("left_half", "right_half", "top_half", "bottom_half", "center_half", "top_left", "top_right", "bottom_left",
         "bottom_right", "maximize", "almost_maximize")
SECOND = ("left_third", "center_third", "right_third", "left_two_thirds", "right_two_thirds", "larger", "smaller", "center",
          "maximize_height", "restore", "next_display")
APP = ("app_grid", "app_columns", "app_rows", "app_main", "app_stack")
ALL = ("all_grid", "all_columns", "all_stack")
SHORT = {"left_half": "Left", "right_half": "Right", "top_half": "Top", "bottom_half": "Bottom", "center_half": "Middle",
         "maximize": "Full", "almost_maximize": "Almost",
         "left_third": "1st third", "center_third": "2nd third", "right_third": "3rd third", "left_two_thirds": "Left ⅔",
         "right_two_thirds": "Right ⅔", "maximize_height": "Tall", "restore": "Put back", "next_display": "Next display",
         "app_columns": "Side by side", "app_rows": "Rows", "app_main": "Big + rest", "all_columns": "Side by side"}

on_settings = None               # set by the notch: opens Settings ▸ Mint apps ▸ Windows
_pane = None


def _white(alpha):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1, 1, 1, alpha)


def available() -> bool:
    return prefs.get("notch_windows") is not False


def height() -> float:
    note = NOTE_H if _pane is not None and _pane.note_text else 0.0
    return HEAD_H + 2 * (CELL_H + GAP) + 6 + LABEL_H + CELL_H + 6 + note


def plain(said: str) -> str:
    """What a layout that didn't work says to a person ('' when it worked)."""
    if not said.startswith("FAILED"):
        return ""
    words = said.partition(":")[2].strip()
    return words[:1].upper() + words[1:] or "That didn't work."


class MintWindowTile(AppKit.NSView):
    def acceptsFirstMouse_(self, event):
        return True

    def hitTest_(self, point):
        return self if objc.super(MintWindowTile, self).hitTest_(point) is not None else None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None))
        objc.super(MintWindowTile, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.owner.hover(self, True)

    def mouseExited_(self, event):
        self.owner.hover(self, False)

    def mouseDown_(self, event):
        self.layer().setOpacity_(0.6)

    def mouseUp_(self, event):
        self.layer().setOpacity_(1.0)
        if AppKit.NSPointInRect(self.convertPoint_fromView_(event.locationInWindow(), None), self.bounds()):
            self.owner.press(self.key)

    def accessibilityPerformPress(self):
        self.owner.press(self.key)
        return True


SETTINGS = "settings"


class Pane:
    def __init__(self, width: float) -> None:
        self.w = float(width)
        self.view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, self.w, 200))
        self.view.setWantsLayer_(True)
        self.front = {"app": "", "pid": 0, "title": "", "count": 0}
        self.tiles: dict = {}
        self.note_text, self.note_until = "", 0.0
        self.busy = self.reading = self.looping = False
        self.icon = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 18, 18))
        self.view.addSubview_(self.icon)
        self.head = self._label(12, AppKit.NSFontWeightSemibold, 0.95)
        self.of_app = self._label(10.5, AppKit.NSFontWeightMedium, 0.55)
        self.of_all = self._label(10.5, AppKit.NSFontWeightMedium, 0.55)
        self.of_all.setStringValue_("Every app's windows")
        self.note = self._label(11, AppKit.NSFontWeightMedium, 1.0)
        self.note.setTextColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*AMBER, 1.0))
        self.note.setAlignment_(AppKit.NSTextAlignmentCenter)
        for key in (*FIRST, *SECOND, *APP, *ALL):
            self._tile(key)
        self._settings_tile()
        self.build()
        self.paint()

    # --- the views ------------------------------------------------------------------------------------------------------

    def _label(self, size, weight, alpha):
        label = AppKit.NSTextField.labelWithString_("")
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
        label.setTextColor_(_white(alpha))
        label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        self.view.addSubview_(label)
        return label

    def _cell(self, key: str, w: float, h: float, name: str, tip: str):
        tile = MintWindowTile.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, h))
        tile.owner, tile.key = self, key
        tile.setWantsLayer_(True)
        tile.layer().setCornerRadius_(8)
        tile.setToolTip_(tip)
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole)
        tile.setAccessibilityLabel_(name)
        self.view.addSubview_(tile)
        self.tiles[key] = tile
        return tile

    def _tile(self, key: str) -> None:
        w = self.w / COLS
        if windows.many(key):
            w = 66.0
        tile = self._cell(key, w, CELL_H, windows.title(key), "")
        art = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect((w - ART_W) / 2, 17, ART_W, 23))
        art.setImage_(window_art.image(key, ART_W))
        art.setImageScaling_(AppKit.NSImageScaleProportionallyDown)
        art.setContentTintColor_(_white(0.88))
        tile.addSubview_(art)
        label = AppKit.NSTextField.labelWithString_(SHORT.get(key, windows.BY_KEY[key].title))
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(8.8, AppKit.NSFontWeightMedium))
        label.setTextColor_(_white(0.55))
        label.setAlignment_(AppKit.NSTextAlignmentCenter)
        label.setFrame_(AppKit.NSMakeRect(-3, 2, w + 6, 13))
        tile.addSubview_(label)

    def _settings_tile(self) -> None:
        tile = self._cell(SETTINGS, 88, 20, "Window shortcuts", "Keyboard shortcuts, dragging to an edge, space between windows")
        label = AppKit.NSTextField.labelWithString_("Shortcuts")
        label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightMedium))
        label.setTextColor_(_white(0.7))
        label.setAlignment_(AppKit.NSTextAlignmentCenter)
        label.setFrame_(AppKit.NSMakeRect(0, 2, 88, 15))
        tile.addSubview_(label)

    def build(self) -> None:
        """Lay everything out from the top (the body grows for the line that says what went wrong)."""
        h = height() if _pane is self else HEAD_H + 2 * (CELL_H + GAP) + 6 + LABEL_H + CELL_H + 6
        self.view.setFrameSize_(AppKit.NSMakeSize(self.w, h))
        make = AppKit.NSMakeRect
        self.icon.setFrame_(make(4, h - 21, 18, 18))
        self.head.setFrame_(make(28, h - 20, self.w - 130, 16))
        self.tiles[SETTINGS].setFrame_(make(self.w - 88, h - 22, 88, 20))
        top = h - HEAD_H
        w = self.w / COLS
        for row in (FIRST, SECOND):
            for n, key in enumerate(row):
                self.tiles[key].setFrame_(make(n * w, top - CELL_H, w, CELL_H))
            top -= CELL_H + GAP
        top -= 6
        right = self.w - len(ALL) * 66.0
        self.of_app.setFrame_(make(6, top - LABEL_H + 1, right - 24, 14))
        self.of_all.setFrame_(make(right + 6, top - LABEL_H + 1, len(ALL) * 66.0 - 6, 14))
        top -= LABEL_H
        for n, key in enumerate(APP):
            self.tiles[key].setFrame_(make(n * 66.0, top - CELL_H, 66, CELL_H))
        for n, key in enumerate(ALL):
            self.tiles[key].setFrame_(make(right + n * 66.0, top - CELL_H, 66, CELL_H))
        self.note.setStringValue_(self.note_text)
        self.note.setToolTip_(self.note_text)
        self.note.setFrame_(make(4, 2, self.w - 8, 16))
        self.note.setHidden_(not self.note_text)

    def paint(self) -> None:
        """What is in front, in words; the tooltips say the shortcuts (they may have changed in Settings)."""
        app, count = self.front["app"], self.front["count"]
        said = app or "No window in front"
        if app and count > 1:
            said += f"  ·  {count} windows here"
        self.head.setStringValue_(said)
        self.of_app.setStringValue_(f"All {count} {app} windows" if app and count > 1 else f"All {app} windows" if app
                                    else "All windows of the app")
        for key in APP:
            self.tiles[key].setAlphaValue_(1.0 if count > 1 else 0.4)
        on = bool(prefs.get("window_keys_on"))
        from mint.core import hotkeys
        for key, tile in self.tiles.items():
            if key == SETTINGS:
                continue
            keys = windows.shortcut(key) if on else ""
            tip = windows.title(key) + (f"  {hotkeys.display(keys)}" if keys else "")
            if str(tile.toolTip() or "") != tip:
                tile.setToolTip_(tip)

    def hover(self, tile, on: bool) -> None:
        tile.layer().setBackgroundColor_(_white(0.13 if on else 0.0).CGColor())
        if not on:
            tile.layer().setOpacity_(1.0)

    # --- doing it ---------------------------------------------------------------------------------------------------------

    def press(self, key: str) -> None:
        if key == SETTINGS:
            if on_settings is not None:
                on_settings()
            return
        if self.busy:
            return
        from mint.ui import feel
        feel.haptic("alignment")
        self.busy = True
        self._say("")

        def work():
            try:
                said = windows.do(key)
                front = windows.front()
            except Exception as error:
                log.exception("window layout %s", key)
                said, front = f"FAILED: {error}", None
            AppHelper.callAfter(self._done, key, said, front)
        threading.Thread(target=work, daemon=True, name=f"window-{key}").start()

    def _done(self, key: str, said: str, front) -> None:
        self.busy = False
        if front is not None:
            self._seen(front)
        wrong = plain(said)
        if wrong:
            self._say(wrong)
            if not kinetics.reduce_motion():
                kinetics.shake(self.tiles[key].layer(), 4, 0.4)

    def _say(self, text: str) -> None:
        if text == self.note_text:
            return
        self.note_text, self.note_until = text, time.monotonic() + NOTE_FOR
        self.build()
        gfx.kick()                           # (the notch takes the new height at once)
        if text:
            AppHelper.callLater(NOTE_FOR + 0.1, lambda: time.monotonic() >= self.note_until and self._say(""))

    # --- reading what is in front -------------------------------------------------------------------------------------------

    def _seen(self, front: dict) -> None:
        if front["pid"] != self.front["pid"] or self.icon.image() is None:
            app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(front["pid"]) if front["pid"] else None
            self.icon.setImage_(app.icon() if app is not None else None)
        self.front = front
        self.paint()

    def visible(self) -> bool:
        window = self.view.window()
        return window is not None and window.isVisible() and not self.view.isHiddenOrHasHiddenAncestor()

    def update(self, *_) -> None:
        """Main thread, when the tab shows; again every LOOK_EVERY s while it does."""
        self.build()
        self.paint()
        self.read()
        if not self.looping:
            self.looping = True
            AppHelper.callLater(LOOK_EVERY, self._again)

    def _again(self) -> None:
        self.looping = False
        if self.visible():
            self.looping = True
            self.read()
            AppHelper.callLater(LOOK_EVERY, self._again)

    def read(self) -> None:
        if self.reading or self.busy:
            return
        self.reading = True

        def work():
            front = None
            try:
                front = windows.front()
            except Exception:
                log.debug("front window", exc_info=True)
            finally:
                AppHelper.callAfter(self._read_done, front)
        threading.Thread(target=work, daemon=True, name="window-front").start()

    def _read_done(self, front) -> None:
        self.reading = False
        if front is not None and not self.busy:
            self._seen(front)


def view(width: float):
    """For the notch: (NSView, update). Main thread; built once and kept."""
    global _pane
    _pane = Pane(width)
    return _pane.view, _pane.update
