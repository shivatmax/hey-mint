# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Window layouts in Mint Lite: the shortcuts, the drag to a screen edge, and doing what the notch, the menu bar and the full
Mint ask for (tools/windows.py does the work and remembers where each window was; this process keeps that memory).

Every layout runs on one worker thread, in the order it was asked for: an app that takes a second to answer must not hold the
main thread, which has the dictation key. While Rectangle runs, the shortcuts and the drag are left to it (macOS gives one
shortcut to both apps, and both would move the window); the moment it quits they are Mint's. Nothing here runs on a timer.
"""

from __future__ import annotations

import logging
import queue
import threading
import time

from mint.core import parts, prefs
from mint.tools import windows

log = logging.getLogger("mint.app.lite_windows")

GROUP = "windows"
PAUSE = 30.0                                 # Settings waits for new keys: the shortcuts are let go of, at most this long
KEYS = ("window_keys_on", "window_keys")     # (Lite registers everything again for its own shortcuts, these included)


LOOK_AFTER = 1.0                             # s; one look takes under a millisecond
_Watcher = [None]


def _watcher():
    """The class that hears of a change (made once, when first needed: this file is imported without AppKit too)."""
    if _Watcher[0] is None:
        import AppKit

        class MintRunningAppsWatcher(AppKit.NSObject):
            changed = None

            def observeValueForKeyPath_ofObject_change_context_(self, path, owner, change, context):
                if self.changed is not None:
                    self.changed()
        _Watcher[0] = MintRunningAppsWatcher
    return _Watcher[0]


class Service:
    def __init__(self, hot=None, say=lambda text: None) -> None:
        self.hot = hot                              # hotkeys.HotKeys, shared with Lite's own shortcuts
        self.say = say
        self.taken: list = []                       # layouts whose shortcut macOS or Mint itself already uses
        self.held = 0
        self.keys: dict = {}                        # {layout: shortcut} as last registered
        self.other = False                          # Rectangle runs
        self.paused_until = 0.0                     # Settings is recording a shortcut
        self.drag = None
        self.added = None                           # lite_apps.Service: the added apps' shortcuts come after these, and wait with them
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._worker = None
        self._lock = threading.Lock()
        self._watch = None                          # sees the list of running apps change

    # --- the worker -----------------------------------------------------------------------------------------------------

    def run(self, job) -> None:
        """Do `job()` after what was asked for before it."""
        with self._lock:
            if self._worker is None:
                self._worker = threading.Thread(target=self._work, daemon=True, name="lite-windows")
                self._worker.start()
        self._jobs.put(job)

    def _work(self) -> None:
        import objc
        while True:
            job = self._jobs.get()
            if job is None:
                return
            with objc.autorelease_pool():
                try:
                    job()
                except Exception:
                    log.warning("window layout failed", exc_info=True)

    def press(self, key: str) -> None:
        """A shortcut or a row of the menu (main thread): never waits."""
        app = self.front_pid()                      # the app in front NOW, not when the worker gets to it
        self.run(lambda: self._report(windows.act(key, pid=app)))

    @staticmethod
    def front_pid() -> int:
        import AppKit
        app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
        return int(app.processIdentifier()) if app is not None else 0

    def _report(self, done: dict) -> dict:
        if not done.get("ok"):
            self.say(f"window: {done.get('said')}")
        return done

    # --- the shortcuts (main thread) ------------------------------------------------------------------------------------

    def register(self) -> None:
        """The layouts' shortcuts, then those of the Mint apps that were added: so a layout always gets its keys, and an app
        gets them back when the layout lets go."""
        if self.added is not None:
            self.added.drop()
        self._register()
        if self.added is not None:
            self.added.register()

    def _register(self) -> None:
        """(Re)register the layouts' shortcuts from the settings; none while Rectangle runs or the switch is off."""
        if self.hot is None:
            return
        self.hot.clear(GROUP)
        self.taken, self.held = [], 0
        self.keys = {key: windows.shortcut(key) for key in windows.BY_KEY}
        if not parts.has("windows") or not prefs.get("window_keys_on") or self.other or time.monotonic() < self.paused_until:
            return
        for key in windows.BY_KEY:
            keys = windows.shortcut(key)
            if not keys:
                continue
            if windows.clashes(keys) or not self.hot.register(keys, lambda k=key: self.press(k), group=GROUP):
                self.taken.append(key)
            else:
                self.held += 1
        if self.held:
            self.say(f"{self.held} window shortcuts")

    def pause(self, on: bool) -> None:
        """While Settings waits for a new shortcut, the keys go to it: one a layout has would move the Settings window."""
        self.paused_until = time.monotonic() + PAUSE if on else 0.0
        if self.added is not None:
            self.added.paused = on
        self.register()
        if on:                                      # (Settings may be gone before it says that it is done)
            from PyObjCTools import AppHelper
            AppHelper.callLater(PAUSE + 0.5, lambda: self.paused_until and time.monotonic() >= self.paused_until
                                and self.pause(False))

    # --- the drag to an edge (main thread) ------------------------------------------------------------------------------

    def sync_drag(self) -> None:
        """Follow dragged windows for the screen's edges, or only to give a window its old size back when it is dragged out of its
        place: also one that was let go on the notch (the full Mint's notch_drop), whose old size is remembered here."""
        edges = bool(prefs.get("window_drag"))
        want = parts.has("windows") and not self.other and \
            (edges or bool(prefs.get("notch_mode")) and prefs.get("notch_drag_windows") is not False)
        if want and self.drag is None:
            from mint.ui import window_snap
            self.drag = window_snap.Drag(self.run, self._report)
            self.drag.listen()
        if self.drag is not None:
            self.drag.edges = edges
        if not want and self.drag is not None:
            drag, self.drag = self.drag, None
            drag.stop()

    # --- life ------------------------------------------------------------------------------------------------------------

    def start(self) -> None:
        """Main thread, once, in a running Lite (one without shortcuts, as the tests start it, leaves this Mac's windows and
        settings alone)."""
        if self.hot is not None:
            self.installed()

    def installed(self) -> None:
        """Mint Windows was installed or removed (or Lite starts): without it nothing is registered or watched."""
        if not parts.has("windows"):
            self._unwatch()
            self.other = False
            self.register()
            self.sync_drag()
            return
        if self._watch is not None:
            return
        found = windows.take_over()
        if found:
            self.say("window shortcuts taken over from Rectangle's settings")
            if found.get("window_drag"):
                self.run(lambda: windows.set_drag(True))        # (the setting's change starts it: prefs_changed)
        self.watch_others()
        self.look()

    def look(self) -> None:
        self.other = windows.rectangle_runs()
        self.register()
        self.sync_drag()

    def watch_others(self) -> None:
        """Rectangle started or quit. NSWorkspace's notifications leave out apps without a Dock icon, and it is one: its list
        of running apps is watched instead (it changes with any app, so one look serves a burst of changes)."""
        import AppKit
        from PyObjCTools import AppHelper
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        waiting = []

        def look() -> None:
            waiting.clear()
            if self._watch is not None:
                self.others([str(app.bundleIdentifier() or "") for app in workspace.runningApplications()])

        def changed() -> None:
            if not waiting:
                waiting.append(True)
                AppHelper.callLater(LOOK_AFTER, look)
        self._watch = _watcher().alloc().init()
        self._watch.changed = changed
        workspace.addObserver_forKeyPath_options_context_(self._watch, "runningApplications", 0, None)

    def others(self, running) -> None:
        """Main thread. `running`: the bundle ids of the apps that run."""
        other = any(ident in windows.OTHERS for ident in running)
        if other == self.other:
            return
        try:
            self.other = other
            self.register()
            self.sync_drag()
        except Exception:
            log.warning("Rectangle's start or end", exc_info=True)

    def prefs_changed(self, key: str) -> None:
        """Main thread."""
        if key in KEYS:
            self.register()
        elif key in ("window_drag", "notch_drag_windows", "notch_mode"):
            self.sync_drag()
        elif key == parts.PREF and self.hot is not None:
            self.installed()

    def stop(self) -> None:
        if self.drag is not None:
            self.drag.stop()
            self.drag = None
        self._unwatch()
        self._jobs.put(None)

    def _unwatch(self) -> None:
        watch, self._watch = self._watch, None
        if watch is not None:
            import AppKit
            AppKit.NSWorkspace.sharedWorkspace().removeObserver_forKeyPath_(watch, "runningApplications")

    # --- requests (a socket thread) ----------------------------------------------------------------------------------------

    def handlers(self) -> dict:
        return {"window": self._window, "windows": self._status, "windows_pause": self._pause}

    def _pause(self, request: dict) -> dict:
        from PyObjCTools import AppHelper
        AppHelper.callAfter(self.pause, bool(request.get("on")))
        return {"ok": True}

    def _window(self, request: dict) -> dict:
        key, app = str(request.get("key") or ""), str(request.get("app") or "")
        drop = windows.dropped(request["drop"]) if "drop" in request else {}
        if "drop" in request and not drop:           # (never the front window instead)
            return {"ok": False, "said": "FAILED: that window can't be found any more.", "before": []}
        done, begun, given_up, answer = threading.Event(), threading.Event(), threading.Event(), {}

        def job():
            if given_up.is_set():                     # it was told that nothing happened: then nothing does
                return
            begun.set()
            try:
                answer.update(windows.act(key, app, cycle=bool(request.get("cycle", True)), **drop))
            except Exception as error:
                log.warning("window layout failed", exc_info=True)
                answer.update(ok=False, said=f"FAILED: {error}", before=[])
            finally:
                done.set()
        self.run(job)
        if done.wait(windows.LITE_WAIT - 1):
            return answer
        given_up.set()
        said = "the app is slow to answer; its window may still move." if begun.is_set() else "the window didn't answer in time."
        return {"ok": False, "said": f"FAILED: {said}", "before": []}

    def _status(self, request: dict) -> dict:
        return {"ok": True, "rectangle": self.other, "held": self.held, "taken": list(self.taken), "drag": self.drag is not None and self.drag.edges,
                "paused": time.monotonic() < self.paused_until, "keys": dict(self.keys)}
