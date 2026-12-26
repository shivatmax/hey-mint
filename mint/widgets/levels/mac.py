# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The Mac's sound and brightness as numbers from 0 to 1 (None: this output or screen has none).

The sound goes through CoreAudio, so a slider can move it many times a second without starting a program each time.
"""

import ctypes
import struct
import threading

_lib: list = []
_lock = threading.Lock()


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32), ("element", ctypes.c_uint32)]


def _code(four: str) -> int:
    return struct.unpack(">I", four.encode())[0]


def _audio():
    with _lock:
        if not _lib:
            _lib.append(ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreAudio.framework/CoreAudio"))
    return _lib[0]


def _get(device: int, selector: str, scope: str, kind):
    address, value = _Address(_code(selector), _code(scope), 0), kind()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    wrong = _audio().AudioObjectGetPropertyData(ctypes.c_uint32(device), ctypes.byref(address), 0, None, ctypes.byref(size),
                                                ctypes.byref(value))
    return None if wrong else value.value


def _set(device: int, selector: str, scope: str, value) -> bool:
    address, settable = _Address(_code(selector), _code(scope), 0), ctypes.c_uint8()
    lib = _audio()
    if lib.AudioObjectIsPropertySettable(ctypes.c_uint32(device), ctypes.byref(address), ctypes.byref(settable)) or not settable.value:
        return False
    return lib.AudioObjectSetPropertyData(ctypes.c_uint32(device), ctypes.byref(address), 0, None,
                                          ctypes.c_uint32(ctypes.sizeof(value)), ctypes.byref(value)) == 0


def _speaker() -> int:
    """The output that plays now."""
    return _get(1, "dOut", "glob", ctypes.c_uint32) or 0


def sound() -> float | None:
    device = _speaker()
    return _get(device, "vmvc", "outp", ctypes.c_float) if device else None


def set_sound(value: float) -> bool:
    """Above 0 it is also not muted any more, as with the keys."""
    device = _speaker()
    if not device or not _set(device, "vmvc", "outp", ctypes.c_float(max(0.0, min(1.0, float(value))))):
        return False
    if value > 0 and muted():
        set_muted(False)
    return True


def muted() -> bool:
    device = _speaker()
    return bool(device and _get(device, "mute", "outp", ctypes.c_uint32))


def set_muted(on: bool) -> bool:
    device = _speaker()
    return bool(device) and _set(device, "mute", "outp", ctypes.c_uint32(1 if on else 0))


def _screen() -> int:
    """The main display. (Not through PyObjC: two threads that ask it for a name the first time can get a KeyError.)"""
    ask = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics").CGMainDisplayID
    ask.restype = ctypes.c_uint32
    return ask()


def light() -> float | None:
    try:
        from mint.tools import mac
        value = ctypes.c_float()
        return None if mac._ds().DisplayServicesGetBrightness(_screen(), ctypes.byref(value)) else float(value.value)
    except (OSError, AttributeError):
        return None


def set_light(value: float) -> bool:
    """Never quite dark: the slider has to stay readable."""
    try:
        from mint.tools import mac
        return mac._ds().DisplayServicesSetBrightness(_screen(), ctypes.c_float(max(0.03, min(1.0, float(value))))) == 0
    except (OSError, AttributeError):
        return False
