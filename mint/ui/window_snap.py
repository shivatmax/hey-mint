# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Drag a window to a screen edge and let go: it takes that half, corner or third, or the whole screen (windows.zone says
which). While the pointer is at the edge a tinted sheet shows where the window will go. A window dragged out of a place
Mint gave it gets its old size back.

Runs in Mint Lite. It listens only to drags and to the button coming up (no permission needed, nothing between drags), looks
at the window server twice for a drag that isn't a window (a selection, a slider) moving, and never at an app: moving the
window is the worker's job (lite_windows.Service.run).
"""

from __future__ import annotations

import logging
import math
import os
import time

import AppKit
import Quartz

from mint.core import prefs
from mint.tools import windows

log = logging.getLogger("mint.ui.window_snap")

TINT = (0.36, 0.86, 0.72)
START = 6.0                      # points the pointer moves before the drag is looked at
LOOK = 0.05                      # s between looks at whether the window moves with the pointer
LOOKS = 24                       # then it is some other drag
RADIUS = 12.0
FADE = 0.14


class Sheet:
    """The tinted sheet. Made when first needed and let go of when it hides: a window the size of the screen costs memory."""

    def __init__(self) -> None:
        self.panel = None

    @staticmethod
    def still() -> bool:
        return prefs.get("motion") == "minimal" or \
            bool(AppKit.NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion())

    def show(self, frame) -> None:
        """`frame` in Quartz points."""
        top = AppKit.NSScreen.screens()[0].frame().size.height
        x, y, w, h = frame
        rect = AppKit.NSInsetRect(AppKit.NSMakeRect(x, top - y - h, w, h), 5, 5)
        if self.panel is None:
            panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                rect, AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
                AppKit.NSBackingStoreBuffered, False)
            panel.setReleasedWhenClosed_(False)
            panel.setOpaque_(False)
            panel.setBackgroundColor_(AppKit.NSColor.clearColor())
            panel.setHasShadow_(False)
            panel.setIgnoresMouseEvents_(True)
            panel.setHidesOnDeactivate_(False)
            panel.setLevel_(AppKit.NSModalPanelWindowLevel)
            panel.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
                                         | AppKit.NSWindowCollectionBehaviorTransient
                                         | AppKit.NSWindowCollectionBehaviorIgnoresCycle)
            if not prefs.get("share_visible"):                  # (as every Mint window: not in a screen share)
                panel.setSharingType_(AppKit.NSWindowSharingNone)
            view = panel.contentView()
            view.setWantsLayer_(True)
            layer = view.layer()
            layer.setCornerRadius_(RADIUS)
            layer.setBackgroundColor_(Quartz.CGColorCreateSRGB(*TINT, 0.20))
            layer.setBorderWidth_(2.0)
            layer.setBorderColor_(Quartz.CGColorCreateSRGB(*TINT, 0.75))
            panel.setAlphaValue_(0.0)
            panel.orderFrontRegardless()
            self.panel = panel
        panel = self.panel
        if self.still():
            panel.setFrame_display_(rect, True)
            panel.setAlphaValue_(1.0)
            return
        AppKit.NSAnimationContext.beginGrouping()
        AppKit.NSAnimationContext.currentContext().setDuration_(FADE)
        panel.animator().setFrame_display_(rect, True)
        panel.animator().setAlphaValue_(1.0)
        AppKit.NSAnimationContext.endGrouping()

    def hide(self) -> None:
        panel, self.panel = self.panel, None
        if panel is not None:
            panel.orderOut_(None)
            panel.close()


def resized(before, now) -> bool:
    """Has the window got another size because an edge of it is pulled, or by itself? Then something stays, across and down: a side, or
    the middle (Option pulls both sides). One that is dragged out of a layout gets another size too, from Mint's other half, while it
    moves: that is still a drag."""
    if windows.near(now[2:], before[2:], 1):
        return False
    return all(min(abs(now[n] - before[n]), abs(now[n] + now[n + 2] - before[n] - before[n + 2]),
                   abs(now[n] + now[n + 2] / 2 - before[n] - before[n + 2] / 2)) <= 1.5 for n in (0, 1))


class Drag:
    """One drag at a time: moved(point) for each step, let_go(point) at its end. Points are Quartz points."""

    def __init__(self, run, report=lambda done: done, sheet=None, mac=None, clock=time.monotonic) -> None:
        self.run, self.report = run, report
        self.sheet = sheet or Sheet()
        self.mac = mac or windows._mac
        self.clock = clock
        self.monitor = None
        self.edges = True               # False: nothing at the screen's edges, only the old size back (lite_windows.sync_drag)
        self.reset()

    def reset(self) -> None:
        self.start = None               # the pointer where the drag began
        self.window = None              # (number, pid, frame) of the window under it
        self.moving = False
        self.other = False              # not a window being moved: ignore the rest of this drag
        self.looks, self.looked = 0, 0.0
        self.displays: list = []
        self.key, self.display = "", None

    # --- the events ---------------------------------------------------------------------------------------------------------

    def listen(self) -> None:
        def seen(event):
            try:
                spot = AppKit.NSEvent.mouseLocation()
                point = (float(spot.x), float(AppKit.NSScreen.screens()[0].frame().size.height - spot.y))
                if event.type() == AppKit.NSEventTypeLeftMouseUp:
                    self.let_go(point)
                else:
                    self.moved(point)
            except Exception:
                log.warning("window drag", exc_info=True)
                self.drop()
        self.monitor = AppKit.NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            AppKit.NSEventMaskLeftMouseDragged | AppKit.NSEventMaskLeftMouseUp, seen)

    def stop(self) -> None:
        monitor, self.monitor = self.monitor, None
        if monitor is not None:
            AppKit.NSEvent.removeMonitor_(monitor)
        self.drop()

    def drop(self) -> None:
        self.sheet.hide()
        self.reset()

    # --- the drag ------------------------------------------------------------------------------------------------------------

    def moved(self, point) -> None:
        if self.other:
            return
        if self.start is None:
            self.start = point
            self.window = self._under(point)
            self.other = self.window is None
            return
        if not self.moving and not self._moves(point):
            return
        display = next((d for d in self.displays if self._holds(d.whole, point)), None)
        key = self.aim(point, display) if display else ""
        if (key, display) == (self.key, self.display):
            return
        self.key, self.display = key, display
        if key:
            self.sheet.show(windows.rect(key, self.window[2], display.free, windows.gap()))
        else:
            self.sheet.hide()

    def aim(self, point, display) -> str:
        """The layout for a window let go here ('' = none)."""
        return "" if not self.edges else windows.zone(point, display.whole, self.key if display == self.display else "")

    def let_go(self, point) -> None:
        try:
            if self.start is not None and not self.other:
                self.looked = -LOOK                  # (a quick flick: look once more, however soon)
                self.moved(point)
            if not (self.moving and self.key):
                return
            self.lay_out(self.key, self.display, self.window)
        finally:
            self.drop()

    def lay_out(self, key: str, display, window) -> None:
        wid, pid, frame = window
        self.run(lambda: self.report(windows.act(key, pid=pid, wid=wid, display=display, start=frame)))

    @staticmethod
    def _holds(frame, point) -> bool:
        return frame[0] <= point[0] <= frame[0] + frame[2] and frame[1] <= point[1] <= frame[1] + frame[3]

    def _under(self, point):
        own = os.getpid()
        return next((w for w in self.mac.on_screen() if w[1] != own and self._holds(w[2], point)), None)

    def _moves(self, point) -> bool:
        """Does the window under the pointer move with it, at its own size?"""
        if math.hypot(point[0] - self.start[0], point[1] - self.start[1]) < START:
            return False
        now = self.clock()
        if now - self.looked < LOOK:
            return False
        self.looked, self.looks = now, self.looks + 1
        wid, pid, frame = self.window
        here = self.mac.frame_of(wid)
        if here is None or resized(frame, here):       # gone, or being made larger or smaller
            self.other = True
            return False
        if windows.near(here[:2], frame[:2], 1):
            self.other = self.looks >= LOOKS
            return False
        self.moving = True
        self.displays = self.mac.displays()
        if windows.size_before(wid, frame) is not None and (self.edges or windows.was_dropped(wid)):
            began = self.start                       # (not after the button was let go: the window stays where it was put)
            self.run(lambda: windows.unsnap(pid, wid, point) if self.start is began else None)
        return True
