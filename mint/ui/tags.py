# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The numbered tags and the outline drawn on the click-through overlay (ui/effects.py): where each tag goes and
its layers. A tag is dark ink on yellow with a dark rim, so it reads on light and dark windows alike, and sits
beside its control's corner, off the words."""

from __future__ import annotations

import AppKit
import Quartz

YELLOW, INK, ACCENT = (1.0, 0.83, 0.16), (0.07, 0.07, 0.09), (1.0, 0.27, 0.23)
HEIGHT = 18.0


def width(n: int) -> float:
    return 18.0 if n < 10 else 25.0


def _cg(rgb, alpha=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*rgb, alpha).CGColor()


def _over(a, b) -> float:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def place(boxes: list, others: list, areas: list) -> list:
    """(x, y, w, h) for each tag, in the same coordinates as `boxes` (y down): left of its control, else above,
    right, below, else on its corner - whichever covers least, inside the display the control is on."""
    taken, out = [], []
    for n, (x, y, w, h) in enumerate(boxes, 1):
        tw, th = width(n), HEIGHT
        cx, cy = x + w / 2, y + h / 2
        ax, ay, aw, ah = next((a for a in areas if a[0] <= cx < a[0] + a[2] and a[1] <= cy < a[1] + a[3]), areas[0])
        spots = [(x - tw - 3, cy - th / 2), (x - tw * 0.7, y - th * 0.75), (x, y - th - 2), (x + w + 3, cy - th / 2),
                 (x, y + h + 2), (x + w - tw * 0.3, y - th * 0.75), (x, y)]

        def cost(item):
            order, spot = item
            tag = (*spot, tw, th)
            return (_over(tag, (x, y, w, h)) * 3 + sum(_over(tag, b) * 2 for b in boxes if b != (x, y, w, h))
                    + sum(_over(tag, b) for b in others) + sum(_over(tag, t) * 20 for t in taken), order)

        clamped = [(min(max(px, ax + 1), ax + aw - tw - 1), min(max(py, ay + 1), ay + ah - th - 1))
                   for px, py in spots]
        _, best = min(enumerate(clamped), key=cost)
        taken.append((*best, tw, th))
        out.append((*best, tw, th))
    return out


def outline(rect) -> object:
    """A red outline with a white line round it (layer coordinates, y up)."""
    x, y, w, h = rect
    group = Quartz.CALayer.layer()
    group.setFrame_(Quartz.CGRectMake(x - 2, y - 2, w + 4, h + 4))
    for inset, rgb, line in ((0, (1, 1, 1), 1.5), (1.5, ACCENT, 3.0)):
        edge = Quartz.CALayer.layer()
        edge.setFrame_(Quartz.CGRectMake(inset, inset, w + 4 - 2 * inset, h + 4 - 2 * inset))
        edge.setBorderColor_(_cg(rgb))
        edge.setBorderWidth_(line)
        edge.setCornerRadius_(8 - inset)
        group.addSublayer_(edge)
    group.setZPosition_(19)
    return group


def layers(n: int, box, spot, origin, primary: float, scale: float) -> list:
    """The layers for tag `n` on one screen's overlay. `box`, `spot`: Quartz (y down); `origin`: that screen's
    Cocoa origin; `primary`: the main screen's height."""
    def local(r):
        return Quartz.CGRectMake(r[0] - origin.x, primary - r[1] - r[3] - origin.y, r[2], r[3])

    ring = Quartz.CALayer.layer()
    ring.setFrame_(local((box[0] - 2, box[1] - 2, box[2] + 4, box[3] + 4)))
    ring.setBorderColor_(_cg(YELLOW))
    ring.setBorderWidth_(1.5)
    ring.setCornerRadius_(6)
    ring.setZPosition_(18)

    tag = Quartz.CALayer.layer()
    tag.setFrame_(local(spot))
    tag.setBackgroundColor_(_cg(YELLOW))
    tag.setBorderColor_(_cg(INK, 0.85))
    tag.setBorderWidth_(1.2)
    tag.setCornerRadius_(5)
    tag.setShadowOpacity_(0.45)
    tag.setShadowRadius_(3)
    tag.setShadowOffset_(Quartz.CGSizeMake(0, -1))
    tag.setZPosition_(20)
    text = Quartz.CATextLayer.layer()
    text.setFrame_(Quartz.CGRectMake(0, 1.5, spot[2], 15))
    font = AppKit.NSFont.systemFontOfSize_weight_(12, AppKit.NSFontWeightBold)
    text.setString_(AppKit.NSAttributedString.alloc().initWithString_attributes_(
        str(n), {AppKit.NSFontAttributeName: font,
                 AppKit.NSForegroundColorAttributeName: AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*INK, 1)}))
    text.setAlignmentMode_(Quartz.kCAAlignmentCenter)
    text.setContentsScale_(scale)
    tag.addSublayer_(text)
    return [ring, tag]
