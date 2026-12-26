# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The focus timer itself. It goes on while the notch is closed: one sleeping thread, only while it runs, by the wall clock
(so it is right again after the Mac slept)."""

import threading
import time

_lock = threading.Lock()
_now = {"rest": False, "ends": 0.0, "left": 0.0, "whole": 0.0, "run": 0}      # ends: 0 = it stands still
LOOK = 20.0                                             # s; the Mac may have slept meanwhile


def _length(rest: bool, work: int, pause: int) -> float:
    return 60.0 * (pause if rest else work)


def now(work: int, pause: int) -> dict:
    """{"rest", "running", "left", "whole"}, in seconds."""
    with _lock:
        _over()
        running = _now["ends"] > 0
        whole = _now["whole"] if running or _now["left"] else _length(_now["rest"], work, pause)
        left = max(0.0, _now["ends"] - time.time()) if running else _now["left"] or whole
        return {"rest": _now["rest"], "running": running, "left": min(left, whole), "whole": whole}


def go_on(work: int, pause: int) -> None:
    """Start, pause, or go on after a pause."""
    with _lock:
        if _over():
            return                                      # (it had just ended: not the next one at once)
        if _now["ends"]:
            _now.update(left=max(1.0, _now["ends"] - time.time()), ends=0.0, run=_now["run"] + 1)
            return
        if not _now["left"]:
            _now.update(left=_length(_now["rest"], work, pause), whole=_length(_now["rest"], work, pause))
        _begin()


def _begin() -> None:
    """(with the lock)"""
    _now.update(ends=time.time() + _now["left"], left=0.0, run=_now["run"] + 1)
    threading.Thread(target=_wait, args=(_now["run"],), daemon=True, name="focus-timer").start()


def other(work: int, pause: int) -> None:
    """To the break, or back to work, at once."""
    with _lock:
        if _over():
            return
        running = bool(_now["ends"])
        rest = not _now["rest"]
        _now.update(rest=rest, ends=0.0, left=_length(rest, work, pause) if running else 0.0, whole=_length(rest, work, pause),
                    run=_now["run"] + 1)
        if running:
            _begin()


def again(work: int, pause: int) -> None:
    with _lock:
        _now.update(rest=False, ends=0.0, left=0.0, whole=0.0, run=_now["run"] + 1)


def _over() -> bool:
    """(with the lock) Has the time run out? Then it is the other one's turn, and that is said, once. The Mac may have slept past the
    end: whoever looks first after that finds it."""
    if not _now["ends"] or _now["ends"] > time.time():
        return False
    words = "The break is over. Ready for the next round?" if _now["rest"] else "Well done. Time for a break."
    _now.update(rest=not _now["rest"], ends=0.0, left=0.0, whole=0.0, run=_now["run"] + 1)
    threading.Thread(target=tell, args=(words,), daemon=True, name="focus-over").start()
    return True


def _wait(run: int) -> None:
    while True:
        with _lock:
            if _now["run"] != run:
                return                                  # paused, or another one began
            if _over():
                return
            left = _now["ends"] - time.time()
        time.sleep(min(LOOK, max(0.05, left)))


def tell(words: str) -> None:
    from mint.core import prefs
    from mint.tools import everyday
    everyday.notify(prefs.name(), words)
