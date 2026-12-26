# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The little picture of each window layout: a screen with the part the window takes filled in. Template images, drawn by
AppKit when shown, so the menu bar, the notch and Settings each colour and scale them. image(key, width)."""

from __future__ import annotations

import AppKit

from mint.tools import windows

SYMBOLS = {"larger": "arrow.up.left.and.arrow.down.right", "smaller": "arrow.down.right.and.arrow.up.left",
           "restore": "arrow.uturn.backward", "maximize_height": "arrow.up.and.down", "move_left": "arrow.left.to.line",
           "move_right": "arrow.right.to.line", "move_up": "arrow.up.to.line", "move_down": "arrow.down.to.line",
           "next_display": "rectangle.righthalf.inset.filled.arrow.right",
           "previous_display": "rectangle.lefthalf.inset.filled.arrow.left"}
_made: dict = {}


def parts(key: str) -> list:
    """The filled parts of the picture, as parts of the screen, front window first."""
    if key == "center":
        return [(.25, .22, .5, .56)]
    if windows.many(key):
        return windows.arrange(key.partition("_")[2], 3 if key.endswith(("columns", "rows", "stack")) else 4, (0, 0, 1, 1))
    part = windows.BY_KEY[key].part
    return [part] if part is not None else []


def _stack():
    return [(.36, .36, .52, .52), (.22, .22, .52, .52), (.08, .08, .52, .52)]


def image(key: str, width: float = 18.0):
    """An NSImage, `width` wide and two thirds as high. Kept: there are few, and they hold no pixels."""
    made = _made.get((key, width))
    if made is not None:
        return made
    height = round(width * 0.68)
    symbol = SYMBOLS.get(key)
    if symbol:
        made = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol, windows.title(key))
        if made is not None:
            made = made.imageWithSymbolConfiguration_(AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(
                height * 0.86, AppKit.NSFontWeightMedium))
    if made is None:
        filled = _stack() if key.endswith("_stack") else parts(key)

        def draw(_rect):
            line = max(1.0, width / 22)
            edge = AppKit.NSMakeRect(line / 2, line / 2, width - line, height - line)
            frame = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(edge, width * .11, width * .11)
            frame.setLineWidth_(line)
            AppKit.NSColor.blackColor().colorWithAlphaComponent_(0.55).set()
            frame.stroke()
            pad = line + max(1.0, width / 24)
            w, h = width - 2 * pad, height - 2 * pad
            space = max(0.5, width / 40) if len(filled) > 1 else 0.0
            for n, (x, y, pw, ph) in enumerate(reversed(filled)):       # (the one in front is drawn last)
                AppKit.NSColor.blackColor().colorWithAlphaComponent_(
                    1.0 if n == len(filled) - 1 or not key.endswith(("_stack", "_main")) else 0.45).set()
                box = AppKit.NSMakeRect(pad + x * w + space, pad + y * h + space, pw * w - 2 * space, ph * h - 2 * space)
                AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(box, width * .05, width * .05).fill()
            return True
        made = AppKit.NSImage.imageWithSize_flipped_drawingHandler_(AppKit.NSMakeSize(width, height), True, draw)
        made.setTemplate_(True)
        made.setAccessibilityDescription_(windows.title(key))
    _made[(key, width)] = made
    return made
