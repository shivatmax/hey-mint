# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Windows that must be seen wherever the user is: the meeting pill ("On a call?", the recording), the Copilot card and the
notes review. On every desktop (Space), over full-screen apps (a full-screen Zoom or Meet), on the display the user is
looking at, and brought back to the front when the user switches Space.

    configure(panel)      the collection behaviour, the level and the "never hide" flags every such window gets
    target_screen()       the display with the call window (the front app's), else the one under the mouse, else the main one
    SpaceWatcher          calls back on a Space change or a display change: notifications only, no timer, no polling

Main thread only.
"""

from __future__ import annotations

import logging

try:
    import AppKit
except ImportError:                                    # (not macOS: the pure parts below still work)
    AppKit = None

log = logging.getLogger("mint.ui.spaces")


def behavior() -> int:
    """On every Space, over full-screen apps, fixed in place when Spaces slide, kept out of Cmd-Tab and Mission Control."""
    return int(AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary
               | AppKit.NSWindowCollectionBehaviorStationary | AppKit.NSWindowCollectionBehaviorIgnoresCycle)


def level(extra: int = 1) -> int:
    """Above normal and floating windows and the menu bar's items, below the screen saver: shows over a full-screen call."""
    return int(AppKit.NSStatusWindowLevel + extra)


def dialog(window) -> None:
    """A window the user asked for from something that floats over every app (a card, the file ring): it comes to
    the Space they are on, over a full-screen app too, not to the desktop behind it."""
    window.setCollectionBehavior_(AppKit.NSWindowCollectionBehaviorMoveToActiveSpace
                                  | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)


def configure(panel, extra: int = 1) -> None:
    """Make `panel` visible on every Space and over full-screen apps; it is never hidden when Mint is not the front app."""
    panel.setCollectionBehavior_(behavior())
    panel.setLevel_(level(extra))
    panel.setHidesOnDeactivate_(False)
    if hasattr(panel, "setCanHide_"):
        panel.setCanHide_(False)                        # (an accessory app's panels vanish with "Hide" otherwise)
    panel.setReleasedWhenClosed_(False)


def pick_screen(frames: list, window, mouse):
    """Which of `frames` (x, y, w, h in Cocoa coordinates; index returned) holds the call window (the most overlap), else
    the mouse, else 0. `window` is (x, y, w, h) or None; `mouse` is (x, y) or None. Pure: the tests call it."""
    if not frames:
        return None
    if window:
        wx, wy, ww, wh = window
        best, best_area = None, 0.0
        for i, (x, y, w, h) in enumerate(frames):
            ox = min(wx + ww, x + w) - max(wx, x)
            oy = min(wy + wh, y + h) - max(wy, y)
            if ox > 0 and oy > 0 and ox * oy > best_area:
                best, best_area = i, ox * oy
        if best is not None:
            return best
    if mouse:
        for i, (x, y, w, h) in enumerate(frames):
            if x <= mouse[0] < x + w and y <= mouse[1] < y + h:
                return i
    return 0


def _front_window_rect(primary_height: float):
    """The biggest on-screen window of the front app, in Cocoa coordinates, or None. One look when a window is shown."""
    try:
        import Quartz
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        if app is None or app.processIdentifier() == AppKit.NSProcessInfo.processInfo().processIdentifier():
            return None
        pid, best, area = app.processIdentifier(), None, 0.0
        for info in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly
                                                      | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or []:
            if info.get(Quartz.kCGWindowOwnerPID) != pid or info.get(Quartz.kCGWindowLayer) != 0:
                continue
            b = info.get(Quartz.kCGWindowBounds) or {}
            w, h = float(b.get("Width", 0)), float(b.get("Height", 0))
            if w * h > area:
                best, area = (float(b.get("X", 0)), primary_height - float(b.get("Y", 0)) - h, w, h), w * h
        return best
    except Exception:
        log.debug("front window", exc_info=True)
        return None


def target_screen():
    """The NSScreen to show on: the display with the call window, else the one the mouse is on, else the main one."""
    if AppKit is None:
        return None
    screens = list(AppKit.NSScreen.screens() or [])
    if not screens:
        return AppKit.NSScreen.mainScreen()
    if len(screens) == 1:
        return screens[0]
    frames = [(float(s.frame().origin.x), float(s.frame().origin.y), float(s.frame().size.width),
               float(s.frame().size.height)) for s in screens]
    mouse = AppKit.NSEvent.mouseLocation()
    index = pick_screen(frames, _front_window_rect(frames[0][3]), (float(mouse.x), float(mouse.y)))
    return screens[index or 0]


class SpaceWatcher:
    """Calls `callback()` (main thread) when the user switches Space or the displays change. Watch only while the window is
    on screen: nothing is registered, and nothing runs, otherwise."""

    NAMES = ("NSWorkspaceActiveSpaceDidChangeNotification", "NSApplicationDidChangeScreenParametersNotification")

    def __init__(self, callback, center=None, names=None) -> None:
        self.callback = callback
        self._center = center
        self._names = names
        self._tokens: list = []

    @property
    def watching(self) -> bool:
        return bool(self._tokens)

    def start(self) -> None:
        if self._tokens or (self._center is None and AppKit is None):
            return
        names = self._names or (AppKit.NSWorkspaceActiveSpaceDidChangeNotification,
                                AppKit.NSApplicationDidChangeScreenParametersNotification)
        for name in names:
            if name == self.NAMES[0] or (AppKit is not None and name == AppKit.NSWorkspaceActiveSpaceDidChangeNotification):
                center = self._center or AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
            else:
                center = self._center or AppKit.NSNotificationCenter.defaultCenter()
            token = center.addObserverForName_object_queue_usingBlock_(
                name, None, AppKit.NSOperationQueue.mainQueue() if AppKit is not None else None, self._fire)
            self._tokens.append((center, token))

    def stop(self) -> None:
        tokens, self._tokens = self._tokens, []
        for center, token in tokens:
            try:
                center.removeObserver_(token)
            except Exception:
                log.debug("remove observer", exc_info=True)

    def _fire(self, note=None) -> None:
        try:
            self.callback()
        except Exception:
            log.debug("space change", exc_info=True)
