# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The fn key and macOS's "Press 🌐 key to: Show Emoji & Symbols".

A tap of fn (the tap that ends a hands-free dictation) opens the emoji picker on a Mac set that way, and the paste then
lands in the picker's search field: the dictation is lost. Two defences:

    needs_fix(key)        the dictation key is fn and macOS still gives fn another job (AppleFnUsageType != 0)
    fix(done)             the one-click fix, only ever from a click: defaults write ... -int 0, then activateSettings -u
    dismiss_picker(pid)   the paste guard: the picker is open -> Esc it, bring the app dictation started in back
    should_offer / record the "ask once" memory behind the one-click offer (mint/ui/fn_offer.py asks, in plain words)
    shortcut_conflict()   macOS's own Dictation shortcut set to "Press 🌐 twice" also fires on Mint's double tap of fn

(Nothing here can swallow the tap itself: NSEvent global monitors only watch, and an event tap that filters fn would
need more permission and still not stop the system's own globe handling. So: the fix, then the guard.)

Light on imports (Mint Lite): Foundation / Quartz only when called.
"""

from __future__ import annotations

import logging
import os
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


SYMBOLIC = "com.apple.symbolichotkeys"     # System Settings ▸ Keyboard ▸ Dictation ▸ Shortcut lives here, as hot key 164
DICTATION_HOTKEY = "164"
FN_MASK = 1 << 23                          # NSEventModifierFlagFunction: the third parameter of an fn-based shortcut
OFFER_KEY = "fn_offer"                     # settings.json: {"answer": "" | "declined" | "done", "at": epoch seconds}
REOFFER_AFTER = 24 * 3600.0                # after a "Not now", the picker opening again may ask once more, at most daily


def dictation_shortcut(hotkeys="read"):
    """macOS's Dictation shortcut as stored: {"enabled": bool, "parameters": [...]} or None when unset/unreadable."""
    try:
        if hotkeys == "read":
            import Foundation
            Foundation.CFPreferencesAppSynchronize(SYMBOLIC)
            hotkeys = Foundation.CFPreferencesCopyAppValue("AppleSymbolicHotKeys", SYMBOLIC)
        entry = (hotkeys or {}).get(DICTATION_HOTKEY) or (hotkeys or {}).get(int(DICTATION_HOTKEY))
        if not entry:
            return None
        params = [int(x) for x in ((entry.get("value") or {}).get("parameters") or [])]
        return {"enabled": bool(int(entry.get("enabled", 0))), "parameters": params,
                "type": str((entry.get("value") or {}).get("type") or "standard")}
    except Exception:
        log.debug("reading the dictation shortcut", exc_info=True)
        return None


def shortcut_conflict(key: str = "fn", hotkeys="read") -> bool:
    """fn is the dictation key and macOS's own Dictation shortcut is on and uses fn (Press 🌐 twice): Mint's tap-twice
    for hands-free would also start macOS dictation. Only an enabled shortcut with the fn flag counts."""
    if str(key or "") != "fn":
        return False
    found = dictation_shortcut(hotkeys)
    return bool(found and found["enabled"] and len(found["parameters"]) >= 3 and found["parameters"][2] & FN_MASK)


def problems(key: str, usage="read", hotkeys="read") -> tuple[bool, bool]:
    """(the globe key has another job, macOS's Dictation shortcut uses fn too) for the dictation key `key`."""
    return needs_fix(key, usage), shortcut_conflict(key, hotkeys)


PENDING_FRESH = 3600.0     # s: a "pending" answer counts this long while the process that wrote it lives (a dialog can stay open)


def _raw_offer() -> dict:
    from mint.core import prefs
    value = prefs.get(OFFER_KEY)
    return value if isinstance(value, dict) else {}


def _number(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _alive(pid) -> bool:
    try:
        if int(pid) <= 0:                 # (kill(0) is our own process group, kill(-1) everyone)
            return False
        os.kill(int(pid), 0)
        return True
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False


def _offer(now=None) -> dict:
    """The remembered answer. A "pending" one (a dialog is open or the fix is running) counts only while it is fresh and
    the process that wrote it is still alive; otherwise it is dropped and the record from before it is the answer."""
    value = _raw_offer()
    if str(value.get("answer") or "") != "pending":
        return value
    try:
        age = (time.time() if now is None else now) - float(value.get("at"))
    except (TypeError, ValueError):
        age = -1.0                        # (an unreadable time: stale)
    if 0 <= age < PENDING_FRESH and _alive(value.get("pid")):
        return value
    prev = value.get("prev")
    return prev if isinstance(prev, dict) else {}


def should_offer(key: str, reason: str = "auto", now=None, usage="read", hotkeys="read") -> bool:
    """Ask the user (one click, in plain words) now? reason "auto" (onboarding, Lite's start, a permission step): only
    while nothing was answered yet. reason "happened" (the picker opened after an fn tap): ask again after a "Not now"
    (at most once a day) and after an earlier fix that was undone. A "Not now" is otherwise respected: no nagging."""
    if not any(problems(key, usage, hotkeys)):
        return False
    state = _offer(now)
    answer = str(state.get("answer") or "")
    if not answer:
        return True
    if answer == "pending":
        return False                  # (fresh, by _offer: another dialog or fix is in progress)
    if reason != "happened":
        return False
    if state.get("boot") and str(state["boot"]) == str(boot_time()):
        return False                  # fixed, but it only takes effect after the next log out and in: wait for that
    return (time.time() if now is None else now) - _number(state.get("at")) >= REOFFER_AFTER


def boot_time() -> str:
    """When this Mac started (kern.boottime), "" when unknown. A log out and in does not change it, so a "relogin" fix is
    only waited for until the next restart; after that the daily limit is the only guard."""
    try:
        out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.boottime"], capture_output=True, text=True, timeout=3).stdout
        return out.split("sec =")[1].split(",")[0].strip()
    except Exception:
        return ""


def record(answer: str, now=None, relogin: bool = False) -> None:
    """Remember the answer ("declined" / "done") in settings.json. relogin: the fix needs a log out and in: remember this
    boot, so the picker opening meanwhile does not ask again."""
    from mint.core import prefs
    value = {"answer": answer, "at": time.time() if now is None else now}
    if relogin:
        value["boot"] = boot_time()
    if answer == "pending":
        value["pid"] = os.getpid()
        value["prev"] = _offer()          # kept whole (at, boot...): what comes back if this attempt dies or is cancelled
    prefs.set(OFFER_KEY, value)


def clear_pending() -> None:
    """The attempt failed before an answer (the dialog raised): put the earlier record back."""
    from mint.core import prefs
    raw = _raw_offer()
    if str(raw.get("answer") or "") == "pending" and raw.get("pid") == os.getpid():
        prev = raw.get("prev")
        prefs.set(OFFER_KEY, prev if isinstance(prev, dict) else {})


OFFER_HOOK = None      # set by the process that owns dictation (Lite, the full Mint): hook(reason) asks, on the main thread


def picker_seen() -> None:
    """The paste guard found the picker that our own fn tap opened: the problem is happening, so offer the fix."""
    hook = OFFER_HOOK
    if hook is not None:
        try:
            hook("happened")
        except Exception:
            log.debug("fn offer hook", exc_info=True)


def _run(argv: list[str]) -> bool:
    try:
        return subprocess.run(argv, capture_output=True, timeout=15).returncode == 0
    except Exception:
        log.info("fn fix: %s failed", argv[0], exc_info=True)
        return False


def _shortcut_off_argv(hotkeys="read") -> list[str] | None:
    """The defaults command that turns macOS's fn-based Dictation shortcut off, keeping the keys it was set to."""
    found = dictation_shortcut(hotkeys)
    if not found or not found["parameters"]:
        return None
    numbers = ", ".join(str(n) for n in found["parameters"])          # (every parameter, not only the first three)
    entry = f"{{ enabled = 0; value = {{ parameters = ({numbers}); type = {found.get('type') or 'standard'}; }}; }}"
    return [DEFAULTS, "write", SYMBOLIC, "AppleSymbolicHotKeys", "-dict-add", DICTATION_HOTKEY, entry]


def fix(done=None, globe: bool = True, shortcut: bool = False) -> threading.Thread:
    """Set "Press 🌐 key to" to Do Nothing (globe) and, when asked for (shortcut), turn off macOS's own "Press 🌐 twice"
    Dictation shortcut. All of it runs on a thread of its own; done(state) is called from it: "fixed" (written and
    activated), "relogin" (written, but activateSettings failed: it takes effect after the next log out and in) or
    "failed". Only from a click: never automatic."""
    def work():
        state = "failed"
        wrote = True
        if globe:
            wrote = _run([DEFAULTS, "write", DOMAIN, USAGE_KEY, "-int", "0"])
        if wrote and shortcut:
            argv = _shortcut_off_argv()
            wrote = argv is not None and _run(argv)
        if wrote:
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
