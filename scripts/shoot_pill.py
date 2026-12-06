# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Render the live dictation pill (mint/voice/dictation_live.py) offscreen to PNGs, light and dark, for looking at. Nothing is
shown on screen and no app is launched: the panel is built but never ordered front, its content view is drawn with
NSView.cacheDisplayInRect:toBitmapImageRep: (the technique of shoot_file_ui.py) and composited under a mock notch over a
desktop-like gradient (light / dark desktop). The capsule itself is always dark, like on screen.

    cd jarvis && .venv/bin/python scripts/shoot_pill.py [--out /tmp/mint-x/shots] [--only hold-empty,done,...]

Pictures: <out>/pill-<state>-<mode>.png (mode = light | dark).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import AppKit
import Quartz

AppKit.NSApplication.sharedApplication()
AppKit.NSApp.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)

from mint.voice import dictation_live as live

SCALE = 2
CANVAS_W, NOTCH_W, NOTCH_H, BAR_H = 560.0, 176.0, 30.0, 0.0
SHORT = "Can you send me the deck by tonight"
MEDIUM = "so I was thinking we could move the review to Thursday and then send the notes around after"
LONG = ("so the plan for next week is to finish the onboarding changes on Monday, then send the build to the team "
        "on Tuesday for testing, fix whatever comes back on Wednesday, and ship it on Thursday if nothing breaks")

# name: (mode, hands_free, text, level, pasted, reason)
STATES = {
    "hold-empty": ("listening", False, "", 0.0, True, ""),
    "hold-quiet": ("listening", False, "", 0.12, True, ""),
    "hold-short": ("listening", False, SHORT, 0.5, True, ""),
    "hold-medium": ("listening", False, MEDIUM, 0.7, True, ""),
    "hold-long": ("listening", False, LONG, 0.9, True, ""),
    "handsfree-empty": ("handsfree", True, "", 0.0, True, ""),
    "handsfree-short": ("handsfree", True, SHORT, 0.5, True, ""),
    "handsfree-long": ("handsfree", True, LONG, 0.8, True, ""),
    "writing": ("writing", False, LONG, 0.0, True, ""),
    "writing-empty": ("writing", False, "", 0.0, True, ""),
    "done": ("done", False, "Can you send me the deck by tonight?", 0.0, True, ""),
    "done-long": ("done", False, LONG + ".", 0.0, True, ""),
    "not-typed": ("done", False, "Can you send me the deck by tonight?", 0.0, False, ""),
    "failed": ("failed", False, "", 0.0, True, "Didn't hear anything"),
    "failed-long": ("failed", False, "", 0.0, True, "Gemini is busy - try again in a minute"),
}


def backdrop(ctx, w: float, h: float, dark: bool) -> None:
    space = Quartz.CGColorSpaceCreateDeviceRGB()
    colours = ([0.10, 0.12, 0.22, 1, 0.30, 0.20, 0.42, 1, 0.12, 0.30, 0.42, 1] if dark else
               [0.80, 0.86, 0.97, 1, 0.93, 0.84, 0.95, 1, 0.82, 0.93, 0.95, 1])
    gradient = Quartz.CGGradientCreateWithColorComponents(space, colours, [0.0, 0.5, 1.0], 3)
    Quartz.CGContextDrawLinearGradient(ctx, gradient, (0, h), (w, 0), 0)


def draw_view(view):
    bounds = view.bounds()
    view.layoutSubtreeIfNeeded()
    view.displayIfNeeded()
    rep = view.bitmapImageRepForCachingDisplayInRect_(bounds)
    AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua).performAsCurrentDrawingAppearance_(
        lambda: view.cacheDisplayInRect_toBitmapImageRep_(bounds, rep))
    return rep.CGImage()


def build(state: tuple):
    mode, hands_free, text, level, pasted, reason = state
    view = live._View()
    view._begin(hands_free)
    view.text, view.level, view.pasted, view.reason, view.mode = text, level, pasted, reason, mode
    view._layout(animated=False)
    view.xpanel.setFrame_display_(AppKit.NSMakeRect(0, 0, 24, 24), False)
    return view


def shoot(name: str, state: tuple, dark: bool, out: Path) -> Path:
    view = build(state)
    root = view.panel.contentView()
    canvas_h = NOTCH_H + live.H_MAX + 6
    ctx = Quartz.CGBitmapContextCreate(None, int(CANVAS_W * SCALE), int(canvas_h * SCALE), 8, 0,
                                       Quartz.CGColorSpaceCreateDeviceRGB(), Quartz.kCGImageAlphaPremultipliedFirst)
    Quartz.CGContextScaleCTM(ctx, SCALE, SCALE)
    backdrop(ctx, CANVAS_W, canvas_h, dark)
    # the notch: a black tab with round bottom corners at the top middle
    Quartz.CGContextSetRGBFillColor(ctx, 0, 0, 0, 1)
    path = Quartz.CGPathCreateWithRoundedRect(Quartz.CGRectMake((CANVAS_W - NOTCH_W) / 2, canvas_h - NOTCH_H, NOTCH_W,
                                                                NOTCH_H + 12), 12, 12, None)
    Quartz.CGContextAddPath(ctx, path)
    Quartz.CGContextFillPath(ctx)
    left, bottom = (CANVAS_W - live.W) / 2, canvas_h - NOTCH_H + 2 - live.H_MAX
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(left, bottom, live.W, live.H_MAX), draw_view(root))
    if state[0] in ("listening", "handsfree"):                    # the x lives in a window of its own
        x, y, w, h = view.x_frame()
        Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(left + x, bottom + y, w, h), draw_view(view.xbutton))
    image = AppKit.NSBitmapImageRep.alloc().initWithCGImage_(Quartz.CGBitmapContextCreateImage(ctx))
    path_out = out / f"pill-{name}-{'dark' if dark else 'light'}.png"
    path_out.parent.mkdir(parents=True, exist_ok=True)
    image.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {}).writeToFile_atomically_(str(path_out), True)
    return path_out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="/tmp/mint-x/shots")
    parser.add_argument("--only", default="")
    args = parser.parse_args()
    only = {n for n in args.only.split(",") if n}
    for name, state in STATES.items():
        if only and name not in only:
            continue
        for dark in (False, True):
            print(shoot(name, state, dark, Path(args.out)))


if __name__ == "__main__":
    main()
