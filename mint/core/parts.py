# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mint apps that come with Mint: which are installed, and which are on (own_apps.py has their versions and words).

Four are there from the start - Dictation, Clipboard, Files and Meetings. Each can be switched off (`on`): its page stays and nothing
of it runs; or removed: it is gone from Settings and the menus too. Mint Windows and Mint Switches are there only for who installs
them. Settings ▸ Mint apps offers what isn't installed under "Get more", like the apps that are downloaded (tools/mint_apps.py);
the code comes with Mint, so Install is at once and works offline.

What people say works either way for windows and switches ("put Chrome on the left", "dark mode"): that is Mint, not one of these."""

from __future__ import annotations

import logging
import threading

from mint.core import prefs

log = logging.getLogger("mint.core.parts")

OPTIONAL = {"windows": "Mint Windows", "switches": "Mint Switches"}
PREF = "mint_parts"
SWITCHED = {"speech": "dictation_on", "clipboard": "clipboard_on", "files": "file_actions_on", "meetings": "meetings_on"}
NAMES = {"speech": "Mint Dictation", "clipboard": "Mint Clipboard", "files": "Mint Files", "meetings": "Mint Meetings"}


refused: set = set()                                 # Remove was asked for and macOS didn't let it be done
_lock = threading.Lock()                             # PREF: read, change, write
DRAG = "windows_drag"                                # in PREF: dragging was on when Mint Windows was removed


def _chosen() -> dict:
    chosen = prefs.get(PREF)
    return chosen if isinstance(chosen, dict) else {}


def has(key: str) -> bool:
    """Is this page's app installed? (A page that isn't one of them always is there.)"""
    if key in OPTIONAL:
        return _chosen().get(key) is True
    return key not in SWITCHED or _chosen().get(key) is not False


def on(key: str) -> bool:
    """Does it run? Off: no shortcut, no menu row, nothing watched or noted down."""
    pref = SWITCHED.get(key)
    return has(key) and prefs.is_on(pref) if pref else has(key)


def title(key: str) -> str:
    return NAMES.get(key) or OPTIONAL[key]


def off_words(key: str) -> str:
    """What Mint answers when something of one that is off is asked for."""
    if not has(key):
        return f"{NAMES[key]} isn't installed. Settings ▸ Mint apps ▸ Get more has it."
    return f"{NAMES[key]} is off. Turn it on in Settings ▸ Mint apps ▸ {NAMES[key]}."


def _set(key: str, on: bool) -> None:
    with _lock:
        prefs.update(PREF, lambda now: {**(now if isinstance(now, dict) else {}), key: on})


def add(key: str) -> None:
    """Install: it is ready to use at once. (Not on the main thread: Mint Windows may run a command of macOS.)"""
    if key not in OPTIONAL and key not in SWITCHED or has(key):
        return
    if key in SWITCHED:
        _set(key, True)
        prefs.set(SWITCHED[key], True)               # (last: what follows its switch starts it now)
        return
    if key == "windows":
        from mint.tools import windows
        found = windows.take_over()                  # someone's choices in Rectangle
        if not prefs.is_set("window_keys_on"):       # (else as it was left)
            prefs.set("window_keys_on", True)
        prefs.set("notch_windows", True)
        drag = found.get("window_drag") if found else _chosen().get(DRAG)
        _set(key, True)
        if drag:
            try:
                windows.set_drag(True)
            except Exception:                        # its switch says that it is off
                log.warning("dragging to an edge: macOS didn't let it be changed", exc_info=True)
        return
    prefs.set("notch_switches", True)
    _set(key, True)


def _remove(key: str) -> bool:
    if key not in OPTIONAL and key not in SWITCHED or not has(key):
        return True
    if key in SWITCHED:
        prefs.set(SWITCHED[key], False)              # (first: what follows its switch stops it now. An older Mint finds it off too)
        _set(key, False)
        return True
    if key == "windows":
        drag = bool(prefs.get("window_drag"))
        if drag:
            from mint.tools import windows
            try:
                windows.set_drag(False)
            except Exception:
                log.warning("macOS's own dragging to an edge can't be put back now", exc_info=True)
                refused.add(key)
                return False
        _set(DRAG, drag)
    if prefs.get("notch_open_to") == key:
        prefs.set("notch_open_to", "auto")
    _set(key, False)
    refused.discard(key)
    return True


def remove(key: str) -> bool:
    """Gone from Mint; what was chosen is remembered for another time. -> False: macOS didn't let its own dragging to an edge
    be put back, so all stays as it is (try again)."""
    here = has(key)
    if not _remove(key):
        return False
    if here and key in {**OPTIONAL, **SWITCHED}:
        from mint.tools import mac_apps
        mac_apps.forget(key, title(key))             # (its icon in Applications, if it has one)
    return True


def forget(key: str) -> None:
    """What a removed one left on this Mac goes too (own_apps.OwnApp.data): only when it was asked for. Not on the main thread."""
    if has(key):
        return
    if key == "clipboard":
        from mint.tools import clipboard
        clipboard.forget_all()
    elif key == "speech":
        from mint.voice import dictation, local_speech
        dictation.forget()
        if not on("meetings"):                       # (meetings are written down with the same model)
            for model in local_speech.CATALOG + local_speech.HELPERS:
                if local_speech.kept(model["id"]):
                    local_speech.remove(model["id"])
