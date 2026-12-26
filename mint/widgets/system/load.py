# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""How busy the Mac is, 0 to 1, from the kernel's own counters (no program is started)."""

import ctypes
import os
import shutil
import threading
import time

_libc = ctypes.CDLL(None)
_lock = threading.Lock()
_last: list = [None, 0.0]                               # the processor's counters at the last look, and what it said then
CPU, MEMORY = 3, 4                                      # HOST_CPU_LOAD_INFO, HOST_VM_INFO64


def _host(kind: int, words: int):
    out, count = (ctypes.c_uint32 * words)(), ctypes.c_uint32(words)
    ask = _libc.host_statistics64
    ask.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
    _libc.mach_host_self.restype = ctypes.c_uint32
    if not _port:
        _port.append(_libc.mach_host_self())            # (each call would count as one more use of the port)
    return None if ask(_port[0], kind, out, ctypes.byref(count)) else out


_port: list = []


def cpu() -> float | None:
    """All processors together, since the last look. (The first time: over a third of a second, or it would say 0.)"""
    if _last[0] is None and _look() is not None:
        time.sleep(0.35)
    return _look()


def _look() -> float | None:
    with _lock:
        now = _host(CPU, 4)
        if now is None:
            return None
        now, was = tuple(now), _last[0]
        if was is not None:
            user, system, idle, nice = ((a - b) % 2 ** 32 for a, b in zip(now, was))
            whole = user + system + idle + nice
            if whole > 20:                              # (two widgets asking at once: the last answer is still good)
                _last[1] = (user + system + nice) / whole
            else:
                return _last[1]
        _last[0] = now
        return _last[1]


def memory() -> float | None:
    """What apps and macOS hold (as Activity Monitor counts it), without what is only kept in case it is wanted again."""
    found = _host(MEMORY, 38)
    if found is None:
        return None
    wired, purgeable, compressed, internal = found[3], found[22], found[32], found[35]
    whole = os.sysconf("SC_PHYS_PAGES")
    return max(0.0, min(1.0, (wired + compressed + max(0, internal - purgeable)) / whole))


def disk() -> float | None:
    try:
        use = shutil.disk_usage("/System/Volumes/Data")
    except OSError:
        return None
    return 1 - use.free / use.total
