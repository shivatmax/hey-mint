# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The fn key and macOS's "Press 🌐 key to: Show Emoji & Symbols".

A tap of fn (the tap that ends a hands-free dictation) opens the emoji picker on a Mac set that way, and the paste then
lands in the picker's search field: the dictation is lost. Two defences:

    needs_fix(key)        the dictation key is fn and macOS still gives fn another job (AppleFnUsageType != 0)
    fix(done)             the one-click fix, only ever from a click: defaults write ... -int 0, then activateSettings -u
    dismiss_picker(pid)   the paste guard: the picker is open -> Esc it, bring the app dictation started in back

(Nothing here can swallow the tap itself: NSEvent global monitors only watch, and an event tap that filters fn would
need more permission and still not stop the system's own globe handling. So: the fix, then the guard.)

Light on imports (Mint Lite): Foundation / Quartz only when called.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time

log = logging.getLogger("mint.voice.fn_key")

DOMAIN = "com.apple.HIToolbox"
USAGE_KEY = "AppleFnUsageType"            # 0 do nothing, 1 change input source, 2 emoji & symbols, 3 dictation
ACTIVATE = "/System/Library/PrivateFrameworks/SystemAdministration.framework/Resources/activateSettings"
DEFAULTS = "/usr/bin/defaults"
# Who owns the picker (it moved between macOS releases): process names and bundle ids, lower case. Without the Screen
# Recording permission macOS hides window TITLES, so a title is only an extra clue; owner name / bundle id decide.
PICKER_OWNERS = ("characterpalette", "character palette", "emoji & symbols", "emojiandsymbols", "emoji and symbols",
                 "textinputuiagent")
PICKER_BUNDLES = ("com.apple.characterpaletteim", "com.apple.characterpicker", "com.apple.characterpalette",
                  "com.apple.textinputuiagent")
PICKER_TITLES = ("emoji & symbols", "character viewer", "emoji and symbols")
READY, STUCK = "ready", "stuck"            # dismiss_picker: the app is in front again / it could not be brought back


def current_usage():
    """AppleFnUsageType as set now (int), or None when unset (the macOS default, often Emoji)."""
    try:
        import Foundation
        Foundation.CFPreferencesAppSynchronize(DOMAIN)
        value = Foundation.CFPreferencesCopyAppValue(USAGE_KEY, DOMAIN)
        return None if value is None else int(value)
    except Exception:
        log.debug("reading AppleFnUsageType", exc_info=True)
        return None


def needs_fix(key: str, usage="read") -> bool:
    """fn is the dictation key and macOS gives fn a second job. `usage` is read when not passed."""
    if str(key or "") != "fn":
        return False
    return (current_usage() if usage == "read" else usage) != 0


def _run(argv: list[str]) -> bool:
    try:
        return subprocess.run(argv, capture_output=True, timeout=15).returncode == 0
    except Exception:
        log.info("fn fix: %s failed", argv[0], exc_info=True)
        return False


def fix(done=None) -> threading.Thread:
    """Set "Press 🌐 key to" to Do Nothing. Both commands run on a thread of their own; done(state) is called from it:
    "fixed" (written and activated), "relogin" (written, but activateSettings failed: it takes effect after the next
    log out and in) or "failed". Only from a click: never automatic."""
    def work():
        state = "failed"
        if _run([DEFAULTS, "write", DOMAIN, USAGE_KEY, "-int", "0"]):
            state = "fixed" if _run([ACTIVATE, "-u"]) else "relogin"
        if done:
            try:
                done(state)
            except Exception:
                log.debug("fn fix callback", exc_info=True)
    thread = threading.Thread(target=work, daemon=True, name="fn-fix")
    thread.start()
    return thread


# --- the paste guard ----------------------------------------------------------------------------------------------

def _windows() -> list[dict]:
    import Quartz
    return list(Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly
                                                  | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID) or [])


def picker_open(windows=None) -> bool:
    """Is a picker window on screen? By owner name (titles are hidden without Screen Recording). Only a clue: an
    ordinary Character Viewer left open looks the same, so Esc is decided by picker_in_front()."""
    try:
        rows = _windows() if windows is None else windows
    except Exception:
        return False
    for row in rows:
        owner = str(row.get("kCGWindowOwnerName") or "").lower()
        title = str(row.get("kCGWindowName") or "").lower()
        if (owner in PICKER_OWNERS and owner != "textinputuiagent") or title in PICKER_TITLES:
            return True
    return False


def snapshot_pickers(windows=None) -> frozenset:
    """The picker windows on screen now (their window numbers): by owner name, ignoring tiny helper windows (a picker is
    a few hundred points wide). Cheap (one CGWindowList call). Taken when a dictation starts: a picker window that is
    NOT in it at paste time was opened during the dictation, so by our own fn tap."""
    try:
        rows = _windows() if windows is None else windows
    except Exception:
        return frozenset()
    found = set()
    for index, row in enumerate(rows):
        owner = str(row.get("kCGWindowOwnerName") or "").lower()
        if owner not in PICKER_OWNERS:
            continue
        bounds = row.get("kCGWindowBounds") or {}
        try:
            if bounds and (float(bounds.get("Width", 999)) < 150 or float(bounds.get("Height", 999)) < 150):
                continue
        except Exception:
            pass
        found.add(int(row.get("kCGWindowNumber") or -(index + 1)))
    return frozenset(found)


def front() -> tuple[int, str, str]:
    """(pid, name, bundle id) of the frontmost app."""
    import AppKit
    app = AppKit.NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return 0, "", ""
    return int(app.processIdentifier()), str(app.localizedName() or ""), str(app.bundleIdentifier() or "")


def picker_in_front(now) -> bool:
    """The frontmost app is the picker's own process (so an Esc goes to the picker, never to the user's app)."""
    _, name, bundle = now
    return name.lower() in PICKER_OWNERS or bundle.lower() in PICKER_BUNDLES


def _escape() -> None:
    from mint.tools import fastinput
    fastinput.press_key("escape")


def _activate(pid: int) -> bool:
    import AppKit
    app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
    return bool(app and app.activateWithOptions_(AppKit.NSApplicationActivateIgnoringOtherApps))


def dismiss_picker(pid: int | None, before=None, front=None, windows=None, escape=None, activate=None,
                   sleep=time.sleep):
    """The paste guard. Two signals, either one lets ONE Esc go out (then one look, never a loop):
      - the picker is the frontmost app (its Esc goes to it, never to the user's app), or
      - `before` (snapshot_pickers() from when the dictation began) is given and a picker window is on screen now that
        was not in it: our own fn tap opened it (it may be a non-activating panel, so the app in front is still the
        user's). A picker that was already open before is left alone.
    Then, if it is gone, bring app `pid` (where the dictation began; never the picker's own pid) back and wait up to 0.5 s
    for it to be frontmost. -> None (nothing of ours to close: nothing sent), READY (paste now) or STUCK (the picker is
    still there, or the app didn't come back: do not press ⌘V - it would land in the wrong place)."""
    look = front or globals()["front"]
    esc = escape or _escape
    act = activate or _activate
    see = windows or _windows

    def appeared() -> bool:
        return before is not None and bool(snapshot_pickers(see()) - before)
    now = look()
    in_front = picker_in_front(now)
    if not in_front and not appeared():
        return None
    picker_pid = now[0] if in_front else None
    esc()
    sleep(0.15)
    if picker_in_front(look()) or appeared():
        return STUCK
    if not pid or pid == picker_pid:
        return READY
    if look()[0] == pid:
        return READY                                    # (the user's app never left the front)
    try:
        act(pid)
    except Exception:
        log.debug("re-activating the app", exc_info=True)
    for _ in range(10):
        sleep(0.05)
        if look()[0] == pid:
            return READY
    return STUCK
