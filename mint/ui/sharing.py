# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Whether Mint shows up in screen sharing, recordings and screenshots.

Hidden by default: every Mint window - the orb, its bubble, the chat, the
click sparks, the marks it draws - is excluded from screen capture, so a Google
Meet or Zoom share shows the user's screen without Mint on it. Turn visibility
on ("Mint, be visible", the eye button in the chat, or the menu) and all of
them appear in the share, for showing someone what Mint does.

Two details make that work:

* It applies to every window Mint has, including ones opened later: each
  module sets its own windows to hidden when it creates them, so a light timer
  brings any window that disagrees back in line.
* Mint still must not see itself. When it takes a screenshot to read or click
  something, its own orb and captions would be in it. So while visible, Mint
  hides itself for the split second of each capture (mss.grab is wrapped),
  then reappears - in a share it blinks out for a moment, and its reading of
  the screen stays clean.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
import time
import types

import AppKit
from PyObjCTools import AppHelper

from mint.core import prefs

log = logging.getLogger("mint.ui.sharing")

PREF = "share_visible"
_private = 0                 # captures in progress (Mint hidden for them)
_lock = threading.Lock()
_installed = False


def visible() -> bool:
    """True when Mint should appear in screen shares."""
    return bool(os.environ.get("MINT_CAPTURE")) or bool(prefs.get(PREF))


def _desired():
    if _private:
        return AppKit.NSWindowSharingNone
    return AppKit.NSWindowSharingReadOnly if visible() else AppKit.NSWindowSharingNone


_applied = {"key": None}


def apply(force: bool = False) -> None:
    """Main thread: give every Mint window the sharing type it should have. Once a second (_SharingKeeper) it
    looks only whether the windows or the wish changed - the full pass over every window was 1 ms each time."""
    want = _desired()
    if not force:
        try:
            key = (want, tuple(w.windowNumber() for w in AppKit.NSApplication.sharedApplication().windows()))
        except Exception:
            key = None
        if key is not None and key == _applied["key"]:
            return
        _applied["key"] = key
    chat = _chat_window()
    _dressed.clear()
    for window in AppKit.NSApplication.sharedApplication().windows():
        _dress(window, want, chat)
        try:
            if int(window.windowNumber()) > 0:
                _dressed[int(window.windowNumber())] = want
        except Exception:
            pass
    _indicator(visible() and not _private)


def _chat_window():
    try:
        from mint.screen import ground
        return getattr(ground.OWN_CHAT, "window", None)
    except Exception:
        return None


def _dress(window, want, chat=None) -> None:
    """One window: its sharing type, and that an app hide leaves Mint's always-on panels alone."""
    if str(window.className()).startswith("NSStatusBar"):
        return                    # the menu bar icon belongs to the menu bar, shared or not
    # Mint's always-on panels (the orb, the notch, the island, overlays) never go with an app hide
    # (⌘H, or a hide_ somewhere): hidden, Mint looked crashed. Titled windows and the chat still may.
    try:
        titled = window.styleMask() & AppKit.NSWindowStyleMaskTitled
        if not titled and window is not chat and window.canHide():
            window.setCanHide_(False)
    except Exception:
        pass
    try:
        if window.sharingType() != want:
            window.setSharingType_(want)
    except Exception:
        log.debug("could not set sharing on a window", exc_info=True)


def dress(window) -> None:
    """Dress one window now, before it is ordered front: a panel that fades in from alpha 0 gets no occlusion
    notification, so it would wait for the keeper's next look."""
    try:
        want = _desired()
        _dress(window, want, _chat_window())
        number = int(window.windowNumber())
        if number > 0:
            _dressed[number] = want
    except Exception:
        log.debug("could not dress a window", exc_info=True)


_dressed: dict = {}           # windowNumber -> the sharing type it was dressed with (apply() renews it)


def _window_seen(note) -> None:
    """Any Mint window, the moment it first comes on screen, becomes key or is exposed (the notifications fire on a
    real change only; NSWindowDidUpdate fires for every window on every display pass and is NOT used) - Settings,
    the chat, a card, a panel built anywhere, with or without a sharing type of its own - is dressed before the
    keeper's next look (a safety net every few seconds). Known windows return at once."""
    window = note.object()
    if window is None:
        return
    want = _desired()
    try:
        number = int(window.windowNumber())
    except Exception:
        number = -1
    if number > 0 and _dressed.get(number) == want:
        return                    # already dressed for this wish: nothing to do (no per-window work on repeats)
    _dress(window, want, _chat_window())
    if number > 0:
        _dressed[number] = want


def set_visible(on: bool) -> str:
    prefs.set(PREF, bool(on))
    AppHelper.callAfter(apply)
    if on:
        return ("Mint is now VISIBLE in screen sharing and recordings: the orb, the chat and anything "
                "it marks will show in Google Meet or Zoom. A small red dot on the orb shows this.")
    return "Mint is hidden from screen sharing again: people you share with will not see it."


def _on_main(fn, wait: float = 0.5) -> None:
    if AppKit.NSThread.isMainThread():
        fn()
        return
    done = threading.Event()

    def run():
        try:
            fn()
        finally:
            done.set()
    AppHelper.callAfter(run)
    done.wait(wait)


@contextlib.contextmanager
def private():
    """Hide Mint for the duration of a screen capture, if it is visible."""
    global _private
    if not visible() or os.environ.get("MINT_CAPTURE"):
        yield
        return
    with _lock:
        _private += 1
        first = _private == 1
    if first:
        _on_main(apply)
        time.sleep(0.03)            # let the window server take it before the grab
    try:
        yield
    finally:
        with _lock:
            _private -= 1
            last = _private == 0
        if last:
            AppHelper.callAfter(apply)


# --- the little "you are on air" dot ------------------------------------------------

_dot = None


def _indicator(on: bool) -> None:
    """A small red dot on the orb while Mint is visible to screen sharing."""
    global _dot
    if os.environ.get("MINT_CAPTURE_CLEAN"):       # the guide's recordings: visible, without the dot
        on = False
    try:
        from mint.ui.emotes import emotes
        orb = emotes.orb
    except Exception:
        orb = None
    if orb is None:
        return
    import Quartz

    from mint.ui import gfx
    if on and _dot is None:
        bx, by = orb._bc
        dot = Quartz.CALayer.layer()
        dot.setBounds_(Quartz.CGRectMake(0, 0, 8, 8))
        dot.setCornerRadius_(4)
        dot.setBackgroundColor_(gfx.cg((1.0, 0.25, 0.3)))
        dot.setBorderWidth_(1.2)
        dot.setBorderColor_(AppKit.NSColor.whiteColor().CGColor())
        dot.setPosition_(Quartz.CGPointMake(bx + orb.d * 0.38, by + orb.d * 0.38))
        orb.body.addSublayer_(dot)
        # Still, not pulsing: an endless animation redraws the screen 60 times a second for as long as Mint is
        # visible to screen sharing - all day for some (Dec 2026, battery).
        _dot = dot
    elif not on and _dot is not None:
        _dot.removeFromSuperlayer()
        _dot = None


def _refresh_chat() -> None:
    try:
        from mint.ui.emotes import emotes
        chat = getattr(emotes.hud, "chat", None)
        if chat is not None:
            chat.refresh()
    except Exception:
        log.debug("chat refresh failed", exc_info=True)


# --- installation -------------------------------------------------------------------

class _SharingKeeper(AppKit.NSObject):
    def tick_(self, timer):
        if not _private:
            from mint.ui.hud import _PROFILE, _profiled
            started = time.perf_counter() if _PROFILE else 0.0
            apply()
            if _PROFILE:
                _profiled("sharing", time.perf_counter() - started)
        from mint.ui import gfx
        # A window of Mint's own appears with something to show (a kick): a look a second then, every KEEP_EVERY s
        # after that (Dec 2026, battery: a look every second, all day).
        gfx.pace(_pace, "timer", self, "tick:", 1.0 if gfx.lively() else KEEP_EVERY, common=True)


_keeper = None
_observers: list = []     # the window notifications (kept alive)
_pace = types.SimpleNamespace(timer=None)      # the keeper's ticker (gfx.pace)
KEEP_EVERY = 5.0


def install() -> None:
    """Main thread, once: wrap screen capture, keep windows in line, follow the setting."""
    global _installed, _keeper
    if _installed:
        return
    _installed = True
    try:
        import mss.base
        original = mss.base.MSSBase.grab

        def grab(self, *args, **kwargs):
            with private():
                return original(self, *args, **kwargs)
        mss.base.MSSBase.grab = grab
    except Exception:
        log.warning("could not wrap screen capture; Mint may see itself while visible", exc_info=True)
    _keeper = _SharingKeeper.alloc().init()
    center = AppKit.NSNotificationCenter.defaultCenter()
    for name in (AppKit.NSWindowDidBecomeKeyNotification, AppKit.NSWindowDidExposeNotification,
                 AppKit.NSWindowDidChangeOcclusionStateNotification):
        _observers.append(center.addObserverForName_object_queue_usingBlock_(name, None, None, _window_seen))
    from mint.ui import gfx
    gfx.pace(_pace, "timer", _keeper, "tick:", 1.0, common=True)      # (a tolerance, so macOS may group the wake-ups)
    def changed(key, value):
        if key == PREF:
            AppHelper.callAfter(apply)
            AppHelper.callAfter(_refresh_chat)
    prefs.on_change(changed)
    apply()
