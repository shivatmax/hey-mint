# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The notch's Switches tab: the Mac's quick switches as tiles, four to a row.

    (☾) Dark mode      (☕) Keep awake     (👁) Hidden files   (▭) Hide Dock
        On                  42 min left         Off                 Off
    ...                                                        (⚙) Choose

A click switches one, the tile says what the Mac really is now (read back, not assumed), and a failure is said in a
line under the tiles. Right-click: how long to keep awake, or take the tile off the tab. Which tiles show is chosen
in Settings ▸ Mint apps ▸ Switches (mint.tools.switches holds the list and does the work, on a background thread).

The API the notch uses: view(width) -> (NSView, update), height() for the body, available(), and on_settings /
on_fold set by the notch. States are read when the tab shows and every LOOK_EVERY s while it does; never otherwise.
"""

from __future__ import annotations

import logging
import threading
import time

import AppKit
import objc
import Quartz
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.tools import switches
from mint.ui import gfx, kinetics

log = logging.getLogger("mint.ui.notch_switches")

COLS, TILE_H, GAP, TOP = 4, 42.0, 8.0, 4.0
DOT = 28.0                       # the round icon
NOTE_H = 24.0                    # the line under the tiles that says what went wrong
NOTE_FOR = 9.0                   # s it stays
LOOK_EVERY = 3.0
MIN_H = 150.0                    # the notch's usual body (notch.BODY_H)
AMBER = (1.0, 0.72, 0.26)
AWAKE = ((30, "For 30 minutes"), (60, "For 1 hour"), (120, "For 2 hours"), (300, "For 5 hours"),
         (0, "Until I turn it off"))

on_settings = None               # set by the notch: opens Settings ▸ Mint apps ▸ Switches
on_fold = None                   # set by the notch: folds it (before the screen locks or sleeps)
_pane = None


def _cg(rgb, alpha=1.0):
    return Quartz.CGColorCreateGenericRGB(rgb[0], rgb[1], rgb[2], alpha)


def _white(alpha):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1, 1, 1, alpha)


def available() -> bool:
    return prefs.get("notch_switches") is not False


def rows(count: int) -> int:
    """Rows of tiles for `count` switches and the "Choose" tile."""
    return (count + 1 + COLS - 1) // COLS


def height() -> float:
    """The body's height for what is on the tab now."""
    n = rows(len(switches.shown()))
    note = NOTE_H if _pane is not None and _pane.note_text else 0.0
    return max(MIN_H, TOP + n * TILE_H + (n - 1) * GAP + 4 + note)


def words(key: str, on, busy: bool = False, left: float | None = None) -> str:
    """The small line on a tile."""
    if busy:
        return "One moment…"
    if switches.BY_KEY[key].action:
        return "Now"
    if key == "keep_awake" and on and left:
        return f"{left:g} min left" if left < 90 else f"{left / 60:.1f}".removesuffix(".0") + " h left"
    return "" if on is None else "On" if on else "Off"


def plain(said: str) -> str:
    """What a failed switch says to a person ("" when it worked)."""
    if said.startswith("NOT DONE YET"):
        return "Shortcuts is open: click Add Shortcut (once for each), then press this again."
    if said.startswith("FAILED"):
        return said.partition(":")[2].strip() or "That didn't work."
    return said.partition(switches.NOTE)[2]


class MintSwitchTile(AppKit.NSView):
    def acceptsFirstMouse_(self, event):
        return True

    def hitTest_(self, point):
        return self if objc.super(MintSwitchTile, self).hitTest_(point) is not None else None

    def updateTrackingAreas(self):
        for area in list(self.trackingAreas()):
            self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveAlways
            | AppKit.NSTrackingInVisibleRect, self, None))
        objc.super(MintSwitchTile, self).updateTrackingAreas()

    def mouseEntered_(self, event):
        self.owner.hover(self, True)

    def mouseExited_(self, event):
        self.owner.hover(self, False)

    def mouseDown_(self, event):
        if event.modifierFlags() & AppKit.NSEventModifierFlagControl:
            menu = self.owner.menu(self.key)
            if menu is not None:
                AppKit.NSMenu.popUpContextMenu_withEvent_forView_(menu, event, self)
            return
        self.layer().setOpacity_(0.7)

    def mouseUp_(self, event):
        self.layer().setOpacity_(1.0)
        point = self.convertPoint_fromView_(event.locationInWindow(), None)
        if AppKit.NSPointInRect(point, self.bounds()) and not event.modifierFlags() & AppKit.NSEventModifierFlagControl:
            self.owner.press(self.key)

    def menuForEvent_(self, event):
        return self.owner.menu(self.key)

    def accessibilityPerformShowMenu(self):
        menu = self.owner.menu(self.key)
        if menu is None:
            return False
        AppHelper.callAfter(menu.popUpMenuPositioningItem_atLocation_inView_, None, AppKit.NSMakePoint(0, 0), self)
        return True

    def accessibilityPerformPress(self):
        self.owner.press(self.key)
        return True


class MintSwitchTarget(AppKit.NSObject):
    def pick_(self, sender):
        fn = self.jobs.get(int(sender.tag()))
        if fn is not None:
            fn()


CHOOSE = "choose"


class Pane:
    def __init__(self, width: float) -> None:
        self.w = float(width)
        self.view = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, self.w, MIN_H))
        self.view.setWantsLayer_(True)
        self.target = MintSwitchTarget.alloc().init()
        self.target.jobs = {}
        self.tiles: dict = {}                 # key -> {"view", "dot", "icon", "title", "sub", "look"}
        self.keys: tuple = ()
        self.on: dict = {}                    # key -> True / False / None, as last read
        self.left: float | None = None        # keep awake: minutes left (0 = no limit)
        self.busy: set = set()
        self.changed_at: dict = {}            # key -> when a press last ended: an older reading must not undo it
        self.note_text, self.note_until = "", 0.0
        self.note = AppKit.NSTextField.labelWithString_("")
        self.note.setFont_(AppKit.NSFont.systemFontOfSize_weight_(11, AppKit.NSFontWeightMedium))
        self.note.setTextColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*AMBER, 1.0))
        self.note.setAlignment_(AppKit.NSTextAlignmentCenter)
        self.note.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        self.view.addSubview_(self.note)
        self.reading = self.looping = False
        self.build()

    # --- the tiles ------------------------------------------------------------------------------------------

    def build(self) -> None:
        """Lay the tiles out for the switches that show now (kept while nothing changed)."""
        shown = switches.shown()
        keys = (*(s.key for s in shown), CHOOSE)
        h = height()
        if self.view.frame().size.height != h:
            self.view.setFrameSize_(AppKit.NSMakeSize(self.w, h))
        if keys != self.keys:
            for tile in self.tiles.values():
                tile["view"].removeFromSuperview()
            self.tiles, self.keys = {}, keys
            for s in shown:
                self._tile(s.key, s.title, s.hint)
            self._tile(CHOOSE, "Choose", "Pick which switches show here")
        w = (self.w - GAP * (COLS - 1)) / COLS
        for n, key in enumerate(keys):
            r, c = divmod(n, COLS)
            self.tiles[key]["view"].setFrame_(AppKit.NSMakeRect(c * (w + GAP), h - TOP - (r + 1) * TILE_H - r * GAP,
                                                                w, TILE_H))
        self.note.setStringValue_(self.note_text)
        self.note.setToolTip_(self.note_text)
        self.note.setFrame_(AppKit.NSMakeRect(4, 2, self.w - 8, 16))
        self.note.setHidden_(not self.note_text)
        self.paint()

    def _tile(self, key: str, title: str, tip: str) -> None:
        w = (self.w - GAP * (COLS - 1)) / COLS
        tile = MintSwitchTile.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, w, TILE_H))
        tile.owner, tile.key = self, key
        tile.setWantsLayer_(True)
        tile.layer().setCornerRadius_(12)
        tile.layer().setBackgroundColor_(_cg((1, 1, 1), 0.07))
        tile.setToolTip_(tip)
        dot = AppKit.NSView.alloc().initWithFrame_(AppKit.NSMakeRect(8, (TILE_H - DOT) / 2, DOT, DOT))
        dot.setWantsLayer_(True)
        dot.layer().setCornerRadius_(DOT / 2)
        icon = AppKit.NSImageView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, DOT, DOT))
        icon.setImageScaling_(AppKit.NSImageScaleNone)
        dot.addSubview_(icon)
        tile.addSubview_(dot)
        x = 8 + DOT + 8
        labels = []
        for size, weight, alpha, y in ((11, AppKit.NSFontWeightSemibold, 0.95, 20), (10, AppKit.NSFontWeightMedium, 0.55, 6)):
            label = AppKit.NSTextField.labelWithString_("")
            label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(size, weight))
            label.setTextColor_(_white(alpha))
            label.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
            label.setFrame_(AppKit.NSMakeRect(x, y, w - x - 4, 15))
            tile.addSubview_(label)
            labels.append(label)
        labels[0].setStringValue_(title)
        action = key == CHOOSE or switches.BY_KEY[key].action
        tile.setAccessibilityElement_(True)
        tile.setAccessibilityRole_(AppKit.NSAccessibilityButtonRole if action else AppKit.NSAccessibilityCheckBoxRole)
        tile.setAccessibilityLabel_(title)
        tile.setAccessibilityHelp_(tip)
        self.view.addSubview_(tile)
        self.tiles[key] = {"view": tile, "dot": dot, "icon": icon, "title": labels[0], "sub": labels[1], "look": None}

    def paint(self) -> None:
        for key, tile in self.tiles.items():
            if key == CHOOSE:
                look = (False, "In Settings", "slider.horizontal.3", False)
            else:
                s = switches.BY_KEY[key]
                on, busy = self.on.get(key), key in self.busy
                look = (bool(on), words(key, on, busy, self.left), s.symbol if on or s.action else s.symbol_off, busy)
            if look == tile["look"]:
                continue
            tile["look"] = look
            lit, sub, symbol, busy = look
            rgb = switches.BY_KEY[key].rgb if key != CHOOSE else switches.GREY
            tile["dot"].layer().setBackgroundColor_(_cg(rgb) if lit else _cg((1, 1, 1), 0.13))
            tile["icon"].setImage_(gfx.symbol(symbol, 12))
            tile["icon"].setContentTintColor_(_white(1.0 if lit else 0.75))
            tile["sub"].setStringValue_(sub)
            if key == CHOOSE or switches.BY_KEY[key].action:
                tile["view"].setAccessibilityValue_(sub)
            else:                                       # a check box says 1 / 0; the words go with its name
                tile["view"].setAccessibilityValue_(AppKit.NSNumber.numberWithInt_(int(lit)))
                extra = sub if sub not in ("On", "Off", "") else ""
                tile["view"].setAccessibilityLabel_(switches.BY_KEY[key].title + (f", {extra}" if extra else ""))
            layer = tile["dot"].layer()
            if busy and not kinetics.reduce_motion():
                kinetics.pulse(layer, "busy", 0.9)
            else:
                layer.removeAnimationForKey_("busy")

    def hover(self, tile, on: bool) -> None:
        tile.layer().setBackgroundColor_(_cg((1, 1, 1), 0.13 if on else 0.07))
        if not on:
            tile.layer().setOpacity_(1.0)

    # --- pressing one -----------------------------------------------------------------------------------------

    def press(self, key: str) -> None:
        if key == CHOOSE:
            if on_settings is not None:
                on_settings()
            return
        if key in self.busy:
            return
        from mint.ui import feel
        feel.haptic("alignment")
        s = switches.BY_KEY[key]
        if s.action:
            if on_fold is not None:
                on_fold()
            self._work(key, lambda: switches.run(key))
        else:
            want = not self.on.get(key)
            self._work(key, lambda: switches.turn(key, want))

    def awake_for(self, minutes: float) -> None:
        if "keep_awake" not in self.busy:
            self._work("keep_awake", lambda: switches.turn("keep_awake", True, minutes))

    def _work(self, key: str, fn) -> None:
        self.busy.add(key)
        self._say("")
        self.paint()

        def work():
            try:
                said = str(fn())
            except Exception as error:
                log.exception("switch %s failed", key)
                said = f"FAILED: {error}"
            AppHelper.callAfter(self._done, key, said, switches.state(key), _left())
        threading.Thread(target=work, daemon=True, name=f"switch-{key}").start()

    def _done(self, key: str, said: str, now, left) -> None:
        self.busy.discard(key)
        self.changed_at[key] = time.monotonic()
        self.on[key], self.left = now, left
        wrong = plain(said)
        if wrong:
            self._say(wrong)
            tile = self.tiles.get(key)
            if tile is not None and not kinetics.reduce_motion():
                kinetics.shake(tile["view"].layer(), 4, 0.4)
        self.paint()

    def _say(self, text: str) -> None:
        """The line under the tiles; the body grows for it and shrinks back after NOTE_FOR."""
        if text == self.note_text:
            return
        self.note_text, self.note_until = text, time.monotonic() + NOTE_FOR
        self.build()
        gfx.kick()                           # (the notch takes the new height at once)
        if text:
            AppHelper.callLater(NOTE_FOR + 0.1, lambda: time.monotonic() >= self.note_until and self._say(""))

    # --- the right-click menu ----------------------------------------------------------------------------------

    def menu(self, key: str):
        if key == CHOOSE:
            return None
        menu = AppKit.NSMenu.alloc().initWithTitle_("")
        menu.setAutoenablesItems_(False)
        jobs = self.target.jobs = {}

        def add(title, fn):
            item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "pick:", "")
            item.setTarget_(self.target)
            jobs[len(jobs) + 1] = fn
            item.setTag_(len(jobs))
            menu.addItem_(item)
        if key == "keep_awake":
            for minutes, title in AWAKE:
                add(title, lambda m=minutes: self.awake_for(m))
            menu.addItem_(AppKit.NSMenuItem.separatorItem())
        add("Take off this tab", lambda: (switches.show(key, False), self.build(), gfx.kick()))
        add("Choose switches", lambda: self.press(CHOOSE))
        return menu

    # --- reading the Mac -----------------------------------------------------------------------------------------

    def visible(self) -> bool:
        window = self.view.window()
        return window is not None and window.isVisible() and not self.view.isHiddenOrHasHiddenAncestor()

    def update(self, *_) -> None:
        """Main thread, when the tab shows: lay out what is chosen now, read the states, and keep reading while it shows."""
        self.build()
        self.read()
        if not self.looping:
            self.looping = True
            AppHelper.callLater(LOOK_EVERY, self._again)

    def _again(self) -> None:
        self.looping = False
        if self.visible():
            self.update()

    def read(self) -> None:
        if self.reading:
            return
        self.reading, started = True, time.monotonic()
        keys = [k for k in self.keys if k != CHOOSE]

        def work():
            found = {}
            try:
                found = switches.states(keys)
            finally:
                AppHelper.callAfter(self._read_done, found, _left(), started)
        threading.Thread(target=work, daemon=True, name="switch-states").start()

    def _read_done(self, found: dict, left, started: float) -> None:
        self.reading = False
        for key, on in found.items():
            if key not in self.busy and self.changed_at.get(key, -1.0) < started:
                self.on[key] = on
        if "keep_awake" not in self.busy:
            self.left = left
        self.paint()


def _left():
    try:
        from mint.tools import mac
        return mac.awake_left()
    except Exception:
        return None


def view(width: float):
    """For the notch: (NSView, update). Main thread; built once and kept."""
    global _pane
    _pane = Pane(width)
    return _pane.view, _pane.update
