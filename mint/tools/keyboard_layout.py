# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which key types which character on the user's keyboard layout (AZERTY, QWERTZ, Dvorak...).

A key event carries a position, not a letter: the US code for "a" is "q" on a French keyboard, so Cmd+A sent by
position quits the app. macOS is asked what each key gives with the modifiers held (UCKeyTranslate), so
"Dvorak - QWERTY Command" stays right; for a layout of another script (and behind a Chinese, Japanese or Korean
input method) the ASCII-capable layout answers. The Text Input Source calls can crash off the main thread, so they
run only there; when that isn't possible (no main loop, a busy one) the last answer is used, else nothing and the
caller keeps its US table.
"""

from __future__ import annotations

import ctypes
import logging
import threading

log = logging.getLogger("mint.keyboard_layout")

# The modifier state as UCKeyTranslate takes it (Carbon's event modifiers, shifted right by 8).
CMD, SHIFT, OPTION = 1, 2, 8
_STATES = [c | s | o for c in (0, CMD) for s in (0, SHIFT) for o in (0, OPTION)]
_CODES = [*range(51), 93, 94]          # the typing keys (ISO and Japanese extras too), not the keypad
_DIGIT_CODES = {"1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29}
MAIN_WAIT = 0.5                        # seconds for the main thread to answer
FIRST_WAIT = 2.0                       # ...as long as nothing has been read yet

NO_KEY: tuple = ()                     # the layout has no key for the character

_cache: dict = {}                      # layout id -> {state: {code: character}}
_last: tuple | None = None             # (current, ascii_capable) from the last read
_carbon = None
no_answer = False                      # the main thread was asked and never said


def prime() -> None:
    """Read once as the app starts, on the main thread: the first shortcut need not wait for it."""
    _layouts()


def find(char: str, *, command: bool, held: bool):
    """The key for `char`: (code, extra modifier names), NO_KEY, or None when the layout can't be read.

    `command`: Command is held. `held`: Command or Control is held - a shortcut, where only Shift may be added
    (an Option combination is another shortcut)."""
    layouts = _layouts()
    if layouts is None:
        return None
    current, ascii_capable = layouts
    found = _search(current, char, command, held)
    if found is None and not _latin(current):
        found = _search(ascii_capable, char, command, held)
    return found if found is not None else NO_KEY


def char_for(code: int, command: bool = False) -> str | None:
    """The character on key `code` as a shortcut sees it (None when the layout can't be read or it has none)."""
    layouts = _layouts()
    if layouts is None:
        return None
    for tables in layouts:
        ch = tables.get(CMD if command else 0, {}).get(code)
        if ch and ch.isascii() and ch.isprintable() and not ch.isspace():
            return ch
    return None


def _latin(tables: dict) -> bool:
    return any(ch == "a" for ch in tables.get(0, {}).values())


def _search(tables: dict, char: str, command: bool, held: bool):
    base = CMD if command else 0

    def at(extra: int):
        return next((code for code, ch in sorted(tables.get(base | extra, {}).items()) if ch == char), None)

    code = at(0)
    if code is not None:
        return code, ()
    digit = _DIGIT_CODES.get(char)
    if held and digit is not None and tables.get(base | SHIFT, {}).get(digit) == char:
        return digit, ()      # a French number key: the shortcut is that key without Shift (Cmd+Shift+3 is another)
    for extra, names in ((SHIFT, ("shift",)), (OPTION, ("option",)), (SHIFT | OPTION, ("shift", "option"))):
        if held and extra != SHIFT:
            break
        code = at(extra)
        if code is not None:
            return code, names
    return None


def build(translate) -> dict:
    """{state: {code: character}} from translate(code, state) -> str."""
    return {state: {code: ch for code in _CODES if len(ch := translate(code, state)) == 1} for state in _STATES}


# --- reading it from macOS ------------------------------------------------------------------------------------

def _main_loop_running() -> bool:
    from CoreFoundation import CFRunLoopCopyCurrentMode, CFRunLoopGetMain
    return CFRunLoopCopyCurrentMode(CFRunLoopGetMain()) is not None


def _layouts() -> tuple | None:
    global _last, no_answer
    try:
        if threading.current_thread() is threading.main_thread():
            _last = _read() or _last
            return _last
        if not _main_loop_running():
            return _last
        from PyObjCTools import AppHelper
        done = threading.Event()

        def run():
            global _last
            try:
                _last = _read() or _last
            except Exception:
                log.debug("keyboard layout", exc_info=True)
            finally:
                done.set()
        AppHelper.callAfter(run)
        done.wait(MAIN_WAIT if _last else FIRST_WAIT)
        no_answer = _last is None                      # (a guess by US places could be Command-Q on a French keyboard)
    except Exception:
        log.debug("keyboard layout", exc_info=True)
    return _last


def _load():
    carbon = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/Carbon.framework/Carbon")
    for name, restype, argtypes in (
            ("TISCopyCurrentKeyboardLayoutInputSource", ctypes.c_void_p, []),
            ("TISCopyCurrentASCIICapableKeyboardLayoutInputSource", ctypes.c_void_p, []),
            ("TISGetInputSourceProperty", ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_void_p]),
            ("LMGetKbdType", ctypes.c_uint8, []),
            ("UCKeyTranslate", ctypes.c_int32,
             [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32,
              ctypes.POINTER(ctypes.c_uint32), ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
              ctypes.POINTER(ctypes.c_uint16)]),
            ("CFDataGetBytePtr", ctypes.c_void_p, [ctypes.c_void_p]),
            ("CFStringGetCString", ctypes.c_bool, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]),
            ("CFRelease", None, [ctypes.c_void_p])):
        function = getattr(carbon, name)
        function.restype, function.argtypes = restype, argtypes
    return carbon


def _tables(carbon, source) -> dict | None:
    """The tables of one input source, cached by its id."""
    def prop(name: str):
        return carbon.TISGetInputSourceProperty(source, ctypes.c_void_p.in_dll(carbon, name))

    named = ctypes.create_string_buffer(256)
    ident = prop("kTISPropertyInputSourceID")
    if not ident or not carbon.CFStringGetCString(ident, named, 256, 0x08000100):     # UTF-8
        return None
    keyboard = carbon.LMGetKbdType()
    key = (named.value, keyboard)
    if key not in _cache:
        data = prop("kTISPropertyUnicodeKeyLayoutData")
        if not data:
            return None
        pointer = carbon.CFDataGetBytePtr(data)

        def translate(code: int, state: int) -> str:
            dead, length, out = ctypes.c_uint32(0), ctypes.c_ulong(0), (ctypes.c_uint16 * 4)()
            # action 0: key down; option 1: a dead key gives its own character
            if carbon.UCKeyTranslate(pointer, code, 0, state, keyboard, 1, ctypes.byref(dead), 4,
                                     ctypes.byref(length), out):
                return ""
            return "".join(chr(out[i]) for i in range(length.value))
        _cache[key] = build(translate)
    return _cache[key]


def _read() -> tuple | None:
    """(current layout, ASCII-capable layout). Main thread only."""
    global _carbon
    _carbon = _carbon or _load()
    found = []
    for copy in (_carbon.TISCopyCurrentKeyboardLayoutInputSource,
                 _carbon.TISCopyCurrentASCIICapableKeyboardLayoutInputSource):
        source = copy()
        if not source:
            found.append(None)
            continue
        try:
            found.append(_tables(_carbon, source))
        finally:
            _carbon.CFRelease(source)
    current, ascii_capable = found
    current = current or ascii_capable
    return (current, ascii_capable or current) if current else None
