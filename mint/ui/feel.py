# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How Settings feels under the hand: haptic taps, small icon buttons, a short "done" confirmation.

* haptic(kind) - a tap on a Force Touch trackpad (NSHapticFeedbackManager); nothing anywhere else. Off with the
  "Haptic feedback" switch (pref `haptics`).
* icon_button(symbol, tip, handler) - a 26 pt borderless SF Symbol button for an obvious action (copy, delete,
  open folder…): pointing-hand cursor, a soft round highlight on hover, a darker one while pressed, a tooltip and an
  accessibility label (the symbol alone says nothing to VoiceOver).
* confirm(button) - the button's symbol turns into a green check for a moment ("Copied"), then goes back. It is a
  swap, not an animation, so Reduce Motion needs nothing special.

Nothing here runs while idle: hover uses a tracking area, the confirmation is one one-shot timer. Main thread only.
"""

from __future__ import annotations

import logging

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import prefs

log = logging.getLogger("mint.feel")

# Buttons whose words are obvious from a symbol: title -> (SF Symbol, tooltip). Settings turns these into icon
# buttons by itself (settings._button); a primary (filled) button keeps its words.
ICONS = {
    "Copy": ("doc.on.doc", "Copy"),
    "Delete": ("trash", "Delete"),
    "Remove": ("trash", "Remove"),
    "Again": ("arrow.clockwise", "Transcribe again"),
    "Refresh": ("arrow.clockwise", "Refresh"),
    "Check again": ("arrow.clockwise", "Check again"),
    "New code": ("arrow.clockwise", "Get a new code"),
    "Open folder": ("folder", "Open the folder"),
    "Show in Finder": ("folder", "Show in Finder"),
    "Open log": ("doc.text.magnifyingglass|doc.text", "Open the log"),
    "Show recording log": ("doc.text.magnifyingglass|doc.text", "Show the recording log"),
    "Edit": ("pencil", "Edit"),
    "Clear": ("xmark.circle", "Clear"),
}
PATTERNS = {"generic": 0, "alignment": 1, "level": 2}      # NSHapticFeedbackPattern
SIZE = 26.0                                                  # an icon button, square
SHOWN_FOR = 1.3                                              # seconds the green check stays


def haptic(kind: str = "generic") -> None:
    """A tap on the trackpad: "generic" (a press), "alignment" (a switch snapping on or off), "level" (done)."""
    try:
        if prefs.get("haptics") is False:
            return
        performer = AppKit.NSHapticFeedbackManager.defaultPerformer()
        performer.performFeedbackPattern_performanceTime_(PATTERNS.get(kind, 0),
                                                          AppKit.NSHapticFeedbackPerformanceTimeDefault)
    except Exception:
        log.debug("haptic failed", exc_info=True)


def icon_for(title) -> tuple | None:
    """(symbol, tooltip) when a button titled `title` is better as an icon, else None."""
    words = str(title or "").strip()
    for tail in ("…", "..."):
        if words.endswith(tail):
            words = words[: -len(tail)].rstrip()
    return ICONS.get(words)


def symbol(name: str, point: float = 13.0, weight=None):
    """An SF Symbol as an image (the first of "a|b" that exists); None if none does."""
    for one in name.split("|"):
        image = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(one, None)
        if image is not None:
            config = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
                point, AppKit.NSFontWeightMedium if weight is None else weight)
            return image.imageWithSymbolConfiguration_(config)
    return None


def _shade(view, alpha: float) -> None:
    import Quartz
    layer = view.layer()
    if layer is None:
        return
    rgb = AppKit.NSColor.labelColor().colorUsingColorSpace_(AppKit.NSColorSpace.sRGBColorSpace())
    layer.setBackgroundColor_(Quartz.CGColorCreateGenericRGB(rgb.redComponent(), rgb.greenComponent(),
                                                              rgb.blueComponent(), alpha) if alpha else None)


class IconButton(AppKit.NSButton):
    """A small symbol button that reacts to the pointer: hand cursor, hover and pressed shades."""

    def resetCursorRects(self):
        if self.isEnabled():
            self.addCursorRect_cursor_(self.bounds(), AppKit.NSCursor.pointingHandCursor())

    def setEnabled_(self, on):
        objc.super(IconButton, self).setEnabled_(on)
        if self.window() is not None:
            self.window().invalidateCursorRectsForView_(self)

    def updateTrackingAreas(self):
        objc.super(IconButton, self).updateTrackingAreas()
        for area in list(self.trackingAreas()):
            if area.owner() is self:
                self.removeTrackingArea_(area)
        self.addTrackingArea_(AppKit.NSTrackingArea.alloc().initWithRect_options_owner_userInfo_(
            self.bounds(), AppKit.NSTrackingMouseEnteredAndExited | AppKit.NSTrackingActiveInKeyWindow
            | AppKit.NSTrackingInVisibleRect, self, None))

    def mouseEntered_(self, event):
        self.hover = True
        if self.isEnabled():
            _shade(self, 0.08)

    def mouseExited_(self, event):
        self.hover = False
        _shade(self, 0)

    def mouseDown_(self, event):
        if self.isEnabled():
            _shade(self, 0.16)
        objc.super(IconButton, self).mouseDown_(event)          # (tracks until the mouse goes up)
        _shade(self, 0.08 if getattr(self, "hover", False) and self.isEnabled() else 0)


def icon_button(symbol_name: str, tip: str, size: float = SIZE, tint=None, title: str | None = None):
    """A symbol button; `tip` is its tooltip and its accessibility label, `title` (default: the tip) its title -
    not drawn while the symbol shows, but what the button is called. The caller sets the target and action
    (SettingsWindow._on) and the frame's origin."""
    button = IconButton.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, size, size))
    button.setBordered_(False)
    button.setButtonType_(AppKit.NSButtonTypeMomentaryPushIn)
    button.setImageScaling_(AppKit.NSImageScaleNone)
    button.setTitle_(title or tip)
    image = symbol(symbol_name)
    if image is not None:
        button.setImage_(image)
        button.setImagePosition_(AppKit.NSImageOnly)      # (after the image: setting it resets the position)
    else:                                       # no symbol on this macOS: the words, so it is never blank
        button.setImagePosition_(AppKit.NSNoImage)
    button.setContentTintColor_(tint or AppKit.NSColor.secondaryLabelColor())
    button.setWantsLayer_(True)
    button.layer().setCornerRadius_(size * 0.3)
    button.setToolTip_(tip)
    button.setAccessibilityLabel_(tip)
    button.symbol_name, button.tip, button.hover = symbol_name, tip, False
    return button


def confirm(button, symbol_name: str = "checkmark", tip: str = "") -> None:
    """The button shows a green check (and its tooltip `tip`, e.g. "Copied") for a moment, then goes back."""
    if getattr(button, "confirming", False):
        return
    button.confirming = True
    was = (button.image(), button.contentTintColor(), button.toolTip())
    done = symbol(symbol_name, weight=AppKit.NSFontWeightBold)
    if done is not None:
        button.setImage_(done)
        button.setImagePosition_(AppKit.NSImageOnly)
    button.setContentTintColor_(AppKit.NSColor.systemGreenColor())
    if tip:
        button.setToolTip_(tip)
        button.setAccessibilityValue_(tip)

    def back():
        button.confirming = False
        button.setImage_(was[0])
        button.setImagePosition_(AppKit.NSImageOnly if was[0] is not None else AppKit.NSNoImage)
        button.setContentTintColor_(was[1])
        button.setToolTip_(was[2])
        button.setAccessibilityValue_(None)
    AppHelper.callLater(SHOWN_FOR, back)
