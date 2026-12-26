# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""What something costs, on a busy Mac too: this thread's CPU time (time spent waiting for a core is not counted), the
best of a few tries (a thread on a slow core takes several times longer). Not for code that waits or uses threads."""
import time


def cpu_seconds(fn, tries: int = 5) -> float:
    best = float("inf")
    for _ in range(tries):
        started = time.thread_time()
        fn()
        best = min(best, time.thread_time() - started)
    return best
