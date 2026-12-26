# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Is anyone there to see? The display asleep (or the screen locked) and Low Power Mode, asked cheaply from any
thread, so Mint's periodic loops slow down or stop while nobody looks (Dec 2026, battery: the clipboard, the notch,
the agent watcher and the timeline kept ticking all night with the display off) - and are woken the moment the
display wakes, so nothing is late once someone is back.

    away()                 the display sleeps or the screen is locked: nobody sees Mint, nobody copies anything
    display_asleep()       just the display
    low_power()            Low Power Mode is on
    lid_closed()           a MacBook's lid is shut (audio_devices: an ioreg run when its 5 s cache runs out - not for
                           tight loops; with the lid shut and no other display the display sleeps anyway)
    nap(seconds)           time.sleep that ends early when that changes (the display wakes, the screen unlocks)
    wait_present(timeout)  while away, wait until someone is back (or the timeout) -> True when present
    on_wake(fn)            fn() when the display wakes / the screen unlocks (on the thread that noticed: keep it short)
    stretch(interval)      a UI ticker's interval for now: away -> AWAY_TICK; Low Power Mode -> calm ones doubled
    start()                main thread, once: the system's notifications, so a change is known at once (without them
                           an answer is at most RECHECK s old)

Every answer comes from a small cache (a CoreGraphics look is ~40 us; this is called by tickers 30 times a second).
"""

from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("mint.core.powerstate")

RECHECK = 5.0          # s an answer of our own looking is trusted
TRUST = 30.0           # s an answer from a notification is trusted (the display's own flag can lag it a moment)
AWAY_TICK = 30.0       # a UI ticker's interval while nobody sees it (not stopped: a tick may still have work to do)
CALM_FLOOR = 1.0       # Low Power Mode stretches tickers at least this slow already (calm ones), never animations
LPM_FACTOR = 2.0
LPM_RECHECK = 5.0

_cond = threading.Condition()
_state = {"asleep": False, "locked": False, "until": -1e9, "gen": 0, "stamp": 0, "lpm": False, "lpm_until": -1e9}
_wake_fns: list = []
_started: list = []


def _probe() -> tuple[bool, bool]:
    """(display asleep, screen locked), asked of the window server."""
    asleep = locked = False
    try:
        import Quartz
        asleep = bool(Quartz.CGDisplayIsAsleep(Quartz.CGMainDisplayID()))
        session = Quartz.CGSessionCopyCurrentDictionary()
        locked = bool(session and session.get("CGSSessionScreenIsLocked"))
    except Exception:
        log.debug("display state", exc_info=True)
    return asleep, locked


def _away(state: dict) -> bool:
    return bool(state["asleep"] or state["locked"])


def _notice(asleep: bool | None = None, locked: bool | None = None, trust: float = TRUST,
            stamp: int | None = None) -> None:
    """A change seen (a notification, or our own look): waiters wake, and wake listeners run when someone is back.
    `stamp` is what _state["stamp"] was before our own (slow) look began: if anything was noticed since, the look is
    stale and dropped - a probe started before a wake notification must not put "asleep" back (a wake missed)."""
    with _cond:
        if stamp is not None and _state.get("stamp", 0) != stamp:
            return
        _state["stamp"] = _state.get("stamp", 0) + 1
        was = _away(_state)
        if asleep is not None:
            _state["asleep"] = bool(asleep)
        if locked is not None:
            _state["locked"] = bool(locked)
        _state["until"] = time.monotonic() + trust
        now_away = _away(_state)
        if now_away != was:
            if now_away:
                _state["since"] = time.time()
            else:
                _state["away"] = _state.get("away", 0.0) + max(0.0, time.time() - _state.pop("since", time.time()))
            _state["gen"] += 1
            _cond.notify_all()
    if was and not now_away:
        for fn in list(_wake_fns):
            try:
                fn()
            except Exception:
                log.exception("display wake listener failed")


def _fresh() -> None:
    if time.monotonic() < _state["until"]:
        return
    stamp = _state.get("stamp", 0)               # before the slow look: a newer notice makes its answer stale
    asleep, locked = _probe()
    _notice(asleep, locked, trust=RECHECK, stamp=stamp)


def away() -> bool:
    """The display sleeps or the screen is locked."""
    _fresh()
    return _away(_state)


def away_time() -> float:
    """Seconds, all together, that the display slept or the screen was locked: a question waiting for the user
    takes the difference off its age. (Wall clock: the monotonic one stops while the Mac sleeps.)"""
    _fresh()
    since = _state.get("since")
    return _state.get("away", 0.0) + (max(0.0, time.time() - since) if since else 0.0)


def display_asleep() -> bool:
    _fresh()
    return _state["asleep"]


def low_power() -> bool:
    now = time.monotonic()
    if now >= _state["lpm_until"]:
        try:
            import Foundation
            _state["lpm"] = bool(Foundation.NSProcessInfo.processInfo().isLowPowerModeEnabled())
        except Exception:
            _state["lpm"] = False
        _state["lpm_until"] = now + LPM_RECHECK
    return _state["lpm"]


def lid_closed() -> bool:
    try:
        from mint.voice import devices as audio_devices
        return audio_devices.lid_closed()
    except Exception:
        return False


def stretch(interval: float) -> float:
    """A UI ticker's interval for now: nobody looking -> at least AWAY_TICK; Low Power Mode -> a calm one (1 s or
    slower) doubled. Animations (faster than CALM_FLOOR) keep their pace while someone looks."""
    if away():
        return max(interval, AWAY_TICK)
    if interval >= CALM_FLOOR and low_power():
        return interval * LPM_FACTOR
    return interval


def generation() -> int:
    """Counts every change between "someone is there" and "nobody is": pass it to nap(expected_gen)."""
    return _state["gen"]


def nap(seconds: float, expected_gen: int | None = None) -> None:
    """Sleep up to `seconds`; ends early when someone comes back (or goes away), so a loop looks again at once.
    `expected_gen` (generation() read before the loop's own look) ends it at once if that already changed."""
    if seconds <= 0:
        return
    with _cond:
        gen = _state["gen"] if expected_gen is None else expected_gen
        deadline = time.monotonic() + seconds
        while _state["gen"] == gen:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            _cond.wait(left)


def wait_present(timeout: float) -> bool:
    """While away, wait for someone to come back (at most `timeout` s). -> True when present."""
    deadline = time.monotonic() + timeout
    while True:
        with _cond:
            gen = _state["gen"]
        if not away():
            return True
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        with _cond:
            if _state["gen"] == gen:
                # The notifications wake us (start()): no need to look every few seconds while they are on.
                _cond.wait(min(left, TRUST if len(_started) > 1 else RECHECK))


def on_wake(fn) -> None:
    """fn() whenever the display wakes or the screen unlocks (once per fn)."""
    if fn not in _wake_fns:
        _wake_fns.append(fn)


def off_wake(fn) -> None:
    try:
        _wake_fns.remove(fn)
    except ValueError:
        pass


def start() -> None:
    """Main thread, once: the system tells us when the display sleeps and wakes, and when the screen locks."""
    if _started:
        return
    _started.append(True)
    try:
        import AppKit
        import Foundation

        observer = _observer_class().alloc().init()
        _started.append(observer)                    # (kept alive: notification centres hold observers weakly)
        center = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
        center.addObserver_selector_name_object_(observer, "displaySlept:",
                                                 AppKit.NSWorkspaceScreensDidSleepNotification, None)
        center.addObserver_selector_name_object_(observer, "displayWoke:",
                                                 AppKit.NSWorkspaceScreensDidWakeNotification, None)
        others = Foundation.NSDistributedNotificationCenter.defaultCenter()
        others.addObserver_selector_name_object_(observer, "screenLocked:", "com.apple.screenIsLocked", None)
        others.addObserver_selector_name_object_(observer, "screenUnlocked:", "com.apple.screenIsUnlocked", None)
        Foundation.NSNotificationCenter.defaultCenter().addObserver_selector_name_object_(
            observer, "powerChanged:", Foundation.NSProcessInfoPowerStateDidChangeNotification, None)
    except Exception:
        log.debug("display notifications unavailable: looking every %.0f s instead", RECHECK, exc_info=True)


_classes: list = []


def _observer_class():
    if _classes:
        return _classes[0]
    import Foundation

    class MintPowerStateObserver(Foundation.NSObject):
        def displaySlept_(self, note):
            _notice(asleep=True)

        def displayWoke_(self, note):
            _notice(asleep=False)

        def screenLocked_(self, note):
            _notice(locked=True)

        def screenUnlocked_(self, note):
            _notice(locked=False)

        def powerChanged_(self, note):
            _state["lpm_until"] = -1e9                # asked again on the next look

    _classes.append(MintPowerStateObserver)
    return MintPowerStateObserver
