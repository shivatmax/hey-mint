# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Autorelease pools for Mint's own threads.

Every AppKit / Foundation call from a plain Python thread autoreleases a few small objects (an NSArray, an NSNumber,
strings). On the main thread the run loop drains them after each event; a thread has no pool, so they were never
freed: measured 7 Dec 2026 on the clipboard watcher, 30,000 looks (8 hours at one a second) left Mint Lite 11 MB
bigger, and a real copy of a picture or a long text leaves far more per look. A loop that touches AppKit wraps each
pass in `with pool():`; `install_thread_pools()` does the same for the whole life of every other thread.
"""
from __future__ import annotations

import contextlib
import threading


def pool():
    """`with pool():` frees what the AppKit calls inside it autoreleased, when the block ends. A no-op where PyObjC
    is not installed (tests, other systems)."""
    try:
        import objc
    except ImportError:
        return contextlib.nullcontext()
    return objc.autorelease_pool()


def install_thread_pools() -> None:
    """Run every new thread's body inside a pool (once per process): a short job (a notes worker's thread, the
    dictation, the meeting title lookup) frees its autoreleased objects when it ends."""
    if getattr(threading.Thread.run, "pooled", False):
        return
    original = threading.Thread.run

    def run(self):
        with pool():
            return original(self)
    run.pooled = True
    threading.Thread.run = run
