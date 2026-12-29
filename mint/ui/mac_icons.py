# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The picture of a Mint app's icon in Applications (tools/mac_apps.py): the scene of its tile in Settings ▸ Mint apps, on
its colours, in the shape macOS wants. One without a scene gets its first letter. Never its SF Symbol: Apple doesn't allow
those in app icons."""

from __future__ import annotations

import struct

import AppKit
import Quartz

from mint.core import own_apps
from mint.tools import mint_apps
from mint.ui import settings as _sw
from mint.ui import settings_apps

BOX, CORNER = 824 / 1024, 185.4 / 1024       # Apple's grid: how much of the picture the rounded square takes
SCENE = 0.72                                 # how much of its width the scene takes
SIZES = ((b"ic11", 32), (b"ic07", 128), (b"ic13", 256), (b"ic08", 256), (b"ic14", 512), (b"ic09", 512))


def _letter(name: str):
    words = [word for word in name.split() if word.lower() != "mint"] or [name]
    return words[0][:1].upper()


def draw(scene, rgb: tuple, letter: str, size: int):
    """-> a CGImage, `size` points square."""
    space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    context = Quartz.CGBitmapContextCreate(None, size, size, 8, 0, space, Quartz.kCGImageAlphaPremultipliedLast)
    side, corner = size * BOX, size * CORNER
    edge = (size - side) / 2
    Quartz.CGContextAddPath(context, Quartz.CGPathCreateWithRoundedRect(Quartz.CGRectMake(edge, edge, side, side), corner, corner, None))
    Quartz.CGContextClip(context)
    light, dark = tuple(c + (1 - c) * 0.22 for c in rgb), tuple(c * 0.86 for c in rgb)
    colours = Quartz.CGGradientCreateWithColors(space, [Quartz.CGColorCreateSRGB(*light, 1), Quartz.CGColorCreateSRGB(*dark, 1)], None)
    Quartz.CGContextDrawLinearGradient(context, colours, (edge, size - edge), (size - edge, edge), 0)
    if scene is None:
        font = AppKit.NSFont.systemFontOfSize_weight_(size * 0.46, AppKit.NSFontWeightBold)
        words = AppKit.NSAttributedString.alloc().initWithString_attributes_(
            letter, {AppKit.NSFontAttributeName: font, AppKit.NSForegroundColorAttributeName: AppKit.NSColor.whiteColor()})
        AppKit.NSGraphicsContext.saveGraphicsState()
        AppKit.NSGraphicsContext.setCurrentContext_(AppKit.NSGraphicsContext.graphicsContextWithCGContext_flipped_(context, False))
        room = words.size()
        words.drawAtPoint_(AppKit.NSMakePoint((size - room.width) / 2, (size - room.height) / 2))
        AppKit.NSGraphicsContext.restoreGraphicsState()
        return Quartz.CGBitmapContextCreateImage(context)
    wide, high = settings_apps.STAGE
    stage = Quartz.CALayer.layer()
    stage.setFrame_(Quartz.CGRectMake(0, 0, wide, high))
    drawn = settings_apps.Scene(stage)
    scene(drawn, rgb)
    drawn.settle()
    scale = side * SCENE / wide * 1.18           # (the scenes have a little air at their sides)
    Quartz.CGContextTranslateCTM(context, (size - wide * scale) / 2, (size + high * scale) / 2)
    Quartz.CGContextScaleCTM(context, scale, -scale)
    stage.renderInContext_(context)
    return Quartz.CGBitmapContextCreateImage(context)


def icns(ident: str) -> bytes:
    """The .icns of one of Mint's own ("meetings") or of an added one ("studio"). Any thread (a tenth of a second): nothing here
    is on the screen."""
    if ident in own_apps.APPS:
        scene, rgb, name = settings_apps.SCENES.get(ident), _sw.PAGE_TINTS[ident], own_apps.APPS[ident].name
    else:
        app = mint_apps.get(ident)
        scene, rgb, name = settings_apps.ADDED_SCENES.get(_sw.ADDED + ident), app.tint, app.name
    drawn, parts = {}, []
    for kind, size in SIZES:
        if size not in drawn:
            Quartz.CATransaction.begin()
            image = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(draw(scene, rgb, _letter(name), size))
            drawn[size] = bytes(image.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}))
            Quartz.CATransaction.commit()
        parts.append(kind + struct.pack(">I", len(drawn[size]) + 8) + drawn[size])
    whole = b"".join(parts)
    return b"icns" + struct.pack(">I", len(whole) + 8) + whole
