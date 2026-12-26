# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which app is in front, for the notch: Home shows what fits it, and a film keeps the closed notch plain (mint/widgets/moments.py).

macOS tells when another app comes to the front or another Space shows. In between it is looked at again only when the notch opens (has a
call begun in this app?), during a call, and while a browser fills the screen: does a video play there (it keeps the display on)? First
after a few seconds, then ever less often. The app's name stays on this Mac: it is compared with the lists, and kept nowhere.
"""

from __future__ import annotations

import ctypes
import logging
import os
import time

import AppKit
import objc
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.ui import gfx
from mint.widgets import moments

log = logging.getLogger("mint.ui.notch_follow")

AGAIN, SELDOM = 4.0, 20.0                # s until the next look at a browser in full screen: each time twice as long, up to
PAUSED = 120.0                           # s: a film that is paused is still one for so long
BROWSERS = {"com.apple.Safari", "com.google.Chrome", "com.brave.Browser", "company.thebrowser.Browser", "company.thebrowser.dia",
            "org.mozilla.firefox", "com.microsoft.edgemac", "com.vivaldi.Vivaldi", "com.operasoftware.Opera", "com.kagi.kagimacOS",
            "app.zen-browser.zen", "com.openai.atlas"}
WEBKIT = {"com.apple.Safari", "com.kagi.kagimacOS"}               # (a process of macOS's plays their videos)
TALKING = {"com.tinyspeck.slackmacgap", "com.hnc.Discord", "net.whatsapp.WhatsApp", "ru.keepcoder.Telegram", "org.telegram.desktop",
           "org.whispersystems.signal-desktop"}


class MintFrontWatcher(AppKit.NSObject):
    def changed_(self, note):
        try:
            follow.look(changed=True)
        except Exception:
            log.debug("the app in front", exc_info=True)


def _front() -> tuple[str, int]:
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    return (str(app.bundleIdentifier() or ""), int(app.processIdentifier())) if app is not None else ("", 0)


def _fills_screen() -> bool:
    """Is the app in front in full screen (the green button)?"""
    return bool(AppKit.NSApplication.sharedApplication().currentSystemPresentationOptions() & AppKit.NSApplicationPresentationFullScreen)


def _root(app: str) -> str:
    """A web app that a browser made is that browser: com.google.Chrome.app.abc."""
    return app.partition(".app.")[0]


def _call(app: str) -> bool:
    """Is a call on in this app: Google Meet in a browser, a huddle? It uses the microphone then."""
    app = _root(app)
    if app not in BROWSERS | TALKING:
        return False
    from mint.voice import devices
    names = (app, "com.apple.WebKit") if app == "com.apple.Safari" else (app,)
    return any(user["bundle"].startswith(names) for user in devices.mic_users())


_iokit: list = []


def _awake() -> dict:
    """{process: [its assertions that keep the display on]}"""
    if not _iokit:
        lib = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/IOKit.framework/IOKit")
        lib.IOPMCopyAssertionsByProcess.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
        lib.IOPMCopyAssertionsByProcess.restype = ctypes.c_int
        _iokit.append(lib)
    held = ctypes.c_void_p()
    if _iokit[0].IOPMCopyAssertionsByProcess(ctypes.byref(held)) or not held.value:
        return {}
    found = objc.objc_object(c_void_p=held.value)
    out = {int(pid): [str(a.get("AssertionTrueType") or a.get("AssertType") or "") for a in every if a.get("AssertLevel", 255)]
           for pid, every in found.items()}
    _release(held)
    return out


def _release(ref) -> None:
    cf = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFRelease.argtypes, cf.CFRelease.restype = [ctypes.c_void_p], None
    cf.CFRelease(ref)


def _video(app: str, pid: int) -> bool:
    """Does this browser play a video? It keeps the display on then (Safari: its media process does)."""
    webkit = _root(app) in WEBKIT
    for holder, kinds in _awake().items():
        if any("DisplaySleep" in kind for kind in kinds) and (holder == pid or webkit and _is_webkit(holder)):
            return True
    return False


def _is_webkit(pid: int) -> bool:
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
    return app is not None and str(app.bundleIdentifier() or "").startswith("com.apple.WebKit")


class Follow:
    def __init__(self) -> None:
        self.app, self.call, self.film = "", False, False
        self.watcher = None
        self.played = 0.0                                       # when a video was last seen to play
        self.wait, self.turn = 0.0, 0                           # s until the next look by itself, and which one that is
        self.busy = False                                       # is there a reason for it: a call, a browser in full screen?
        self.mine = False                                       # is a window of Mint's own in front?
        self.kept = None, None
        self.open = False                                       # is the notch open? (it says so)

    def start(self) -> None:
        """Main thread, when the notch begins."""
        if self.watcher is not None:
            return
        self.watcher = MintFrontWatcher.alloc().init()
        center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
        for name in (AppKit.NSWorkspaceDidActivateApplicationNotification, AppKit.NSWorkspaceActiveSpaceDidChangeNotification):
            center.addObserver_selector_name_object_(self.watcher, "changed:", name, None)
        self.look()

    def look(self, changed: bool = False) -> None:
        """Main thread: which app is in front, is a call on in it, and is it a film? changed: macOS says it is another one."""
        self.busy = False
        if prefs.get(moments.FOLLOW) is False:
            return
        app, pid = _front()
        was, plain = self.moment(), self.quiet()
        self.mine = pid == os.getpid()
        if self.mine:                                           # (such as its Settings: Home stays as it was, but nobody watches a film)
            if self.quiet() != plain:
                gfx.kick()
            return
        call = _call(app)
        browser = _root(app) in BROWSERS
        full = not call and browser and _fills_screen()
        if full and _video(app, pid):
            self.played, film = time.monotonic(), True
        else:                                                   # (paused for a moment is still a film)
            film = full and self.film and app == self.app and time.monotonic() - self.played < PAUSED
        self.app, self.call, self.film, self.busy = app, call, film, full or call
        if changed or self.busy and not self.wait:
            self._later(AGAIN if browser or call else 0.0)      # (a browser: macOS may say late that it fills the screen)
        if self.quiet() != plain or self.open and self.moment() != was:
            gfx.kick()                                          # (closed, nothing of the rest shows: the notch may sleep on)

    def _later(self, wait: float) -> None:
        """Look again in so many seconds (0: only when something happens), instead of what was meant to be."""
        self.wait, self.turn = wait, self.turn + 1
        if wait:
            AppHelper.callLater(wait, self._again, self.turn)

    def _again(self, turn: int) -> None:
        if turn != self.turn:
            return
        self.busy = False
        try:
            if prefs.get("notch_mode"):
                self.look()
        except Exception:
            log.debug("a video", exc_info=True)
            self.busy = True                                    # (what is on now isn't known: look again)
        self._later(min(SELDOM, self.wait * 2) if self.busy else 0.0)

    def moment(self) -> dict | None:
        """The one that is on now. Cheap: asked for at every tick of the notch."""
        of = (prefs.get(moments.PREF), prefs.get(moments.FOLLOW), self.app, self.call, self.film)
        if self.kept[0] != of:
            self.kept = of, moments.now(*of[2:])
        return self.kept[1]

    def quiet(self) -> bool:
        """Should the closed notch show nothing?"""
        one = self.moment()
        return one is not None and one["quiet"] and not self.mine


follow = Follow()
