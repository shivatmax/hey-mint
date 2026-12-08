# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Which processes run, asked of the kernel in this process (libproc): no `pgrep` to start.

Starting a process costs a fork, a pipe, a reaper and about half a dozen wake-ups of this one - the agent watcher did
it every 10 s and the music watcher every 5-10 s, all day (Dec 2026, battery: ~0.3 wake-ups a second for two answers
the kernel gives in ~2 ms). Any thread. `names()` is None when libproc can't be used: callers fall back to pgrep."""

from __future__ import annotations

import ctypes

_lib: list = []


def _libproc():
    if not _lib:
        try:
            lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
            lib.proc_listallpids.restype = ctypes.c_int
            lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            lib.proc_name.restype = ctypes.c_int
            _lib.append(lib)
        except (OSError, AttributeError):
            _lib.append(None)
    return _lib[0]


def names() -> set[str] | None:
    """The names of all running processes (what `pgrep -x` matches), or None when they can't be listed."""
    lib = _libproc()
    if lib is None:
        return None
    try:
        count = lib.proc_listallpids(None, 0)
        if count <= 0:
            return None
        pids = (ctypes.c_int * (count + 64))()
        count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
        if count <= 0:
            return None
        buf = ctypes.create_string_buffer(64)
        found: set[str] = set()
        for pid in pids[:count]:
            if pid > 0 and lib.proc_name(pid, buf, 64) > 0:
                found.add(buf.value.decode("utf-8", "replace"))
        return found
    except (OSError, ValueError, ctypes.ArgumentError):
        return None


def any_running(*wanted: str) -> bool | None:
    """Is a process with one of these exact names running? None when that can't be told."""
    found = names()
    return None if found is None else any(name in found for name in wanted)
