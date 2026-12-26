# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The one-click offer to set the 🌐 (fn) key for dictation, in plain words.

macOS may give fn another job (emoji picker, switch keyboard, its own dictation), so to the user "fn doesn't work".
offer(reason) asks once - "Let Mint set the 🌐 key for dictation?" - and, on a yes, runs voice/fn_key.fix. The memory of
the answer (fn_key.should_offer / record) means a "Not now" is respected; only the problem happening again (reason
"happened") asks again, at most once a day. Main thread. Imported only when an offer is due (Mint Lite stays light).
"""

from __future__ import annotations

import logging

import AppKit
from PyObjCTools import AppHelper

from mint.core import prefs
from mint.voice import fn_key

log = logging.getLogger("mint.ui.fn_offer")

TITLE = "Let Mint set the 🌐 key for dictation?"
WHY = ("On this Mac the 🌐 (fn) key also does something else, like opening emoji, so dictation can end up in the wrong "
       "place. One click and I'll make it dictation only. You can change it back in System Settings ▸ Keyboard.")
FAILED = ("That didn't work. To do it yourself: System Settings ▸ Keyboard ▸ “Press 🌐 key to” ▸ Do Nothing.")
_showing = [False]


def wording(globe: bool, shortcut: bool) -> str:
    if shortcut and not globe:
        return WHY.replace("also does something else, like opening emoji", "is also macOS's dictation shortcut (press twice)")
    return WHY


def offer(reason: str = "auto", key=None, ask=None, fix=None) -> bool:
    """Ask now if it is due (should_offer). -> True when the question was shown. `ask(title, text) -> bool` and
    `fix(done, globe, shortcut)` are the tests' fakes."""
    if _showing[0]:
        return False
    key = key or (prefs.get("shortcuts") or {}).get("dictate")
    if not fn_key.should_offer(key, reason):
        return False
    globe, shortcut = fn_key.problems(key)
    fn_key.record("pending")                 # at once: a trigger queued behind this one (or the other process) must not ask too
    _showing[0] = True
    try:
        answer = (ask or _ask)(TITLE, wording(globe, shortcut))
    except Exception:
        fn_key.clear_pending()               # (no answer was given: the question may come back)
        raise
    finally:
        _showing[0] = False
    if not answer:
        fn_key.record("declined")
        return True

    def done(state: str) -> None:
        if state in ("fixed", "relogin"):
            fn_key.record("done", relogin=state == "relogin")
        else:
            fn_key.record("declined")
            AppHelper.callAfter(lambda: (ask or _tell)(None, FAILED))
    try:
        (fix or fn_key.fix)(done, globe=globe, shortcut=shortcut)
    except Exception:
        fn_key.clear_pending()
        raise
    return True


def _ask(title: str, text: str) -> bool:
    AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(title)
    alert.setInformativeText_(text)
    alert.addButtonWithTitle_("Yes, set it")
    alert.addButtonWithTitle_("Not now")
    return alert.runModal() == AppKit.NSAlertFirstButtonReturn


def _tell(_title, text: str) -> bool:
    alert = AppKit.NSAlert.alloc().init()
    alert.setMessageText_(text)
    alert.addButtonWithTitle_("OK")
    alert.runModal()
    return True


def hook(reason: str) -> None:
    """fn_key.OFFER_HOOK: from any thread, a moment later on the main thread (the paste that tripped it is done)."""
    import threading
    threading.Timer(1.0, lambda: AppHelper.callAfter(lambda: _safe(reason))).start()


def _safe(reason: str) -> None:
    try:
        offer(reason)
    except Exception:
        log.debug("fn offer", exc_info=True)


def _used_before() -> bool:
    """Settings that predate the "onboarded" flag still count as an existing install: its settings file is there."""
    try:
        return bool(prefs.PATH.exists())
    except Exception:
        return False


def at_start() -> None:
    """Main thread, a few seconds after Mint (Lite) starts: fn is the dictation key and macOS still gives it another job."""
    if not prefs.get("onboarded") and not _used_before():
        return                               # (a first run: the welcome window asks, in its Shortcuts step)
    _safe("auto")
