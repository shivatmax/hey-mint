# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""After the Mac has slept: time.monotonic() stood still meanwhile (macOS), the wall clock did not."""

import asyncio
import time

from mint.app import session
from mint.core import powerstate


def _mint():
    m = session.Mint.__new__(session.Mint)
    m.printed = []
    m._print = m.printed.append
    return m


def _sleep_the_mac(monkeypatch, seconds):
    wall = time.time
    monkeypatch.setattr(session.time, "time", lambda: wall() + seconds)


def test_a_timer_rings_on_time_though_the_mac_slept(monkeypatch):
    """A 30 minute timer with the lid closed for 20 rang 20 minutes late."""
    rang = []
    monkeypatch.setattr(session.skills, "notify", lambda *a: rang.append(a))
    real = asyncio.sleep
    monkeypatch.setattr(session.asyncio, "sleep", lambda s: real(min(s, 0.05)) if s <= 30 else real(s))
    m = _mint()
    m._timers, m._ringing = {}, set()

    async def inject(text, **kwargs):
        pass
    m.inject_text = inject

    async def run():
        m._start_timer(30, "tea")
        await real(0.1)
        assert not rang
        _sleep_the_mac(monkeypatch, 31 * 60)
        await real(0.3)
        assert rang and not m._timers
    asyncio.run(run())


def test_after_a_long_sleep_the_old_connection_handle_is_not_used(monkeypatch):
    m = _mint()
    now = time.monotonic()
    m._resume_handle, m._handle_at, m._server_at, m._alive_wall = "h", now, now, time.time()
    assert m._fresh_handle() == "h"
    _sleep_the_mac(monkeypatch, 3600)
    assert m._fresh_handle() is None


def test_after_a_long_sleep_the_old_connection_is_renewed_when_the_display_wakes(monkeypatch):
    monkeypatch.setattr(powerstate, "away", lambda: False)
    m = _mint()
    closed = []

    class Session:
        async def close(self):
            closed.append(1)

    now = time.monotonic()
    m.session, m._busy, m._restarting, m._speed_switching = Session(), False, False, False
    m._connected_at, m._server_at, m._tools_at, m._alive_wall = now - 5, now - 5, 0.0, time.time() - 5

    async def run():
        m.loop = asyncio.get_running_loop()
        m._renew_if_stale()
        await asyncio.sleep(0.05)
        assert not closed
        _sleep_the_mac(monkeypatch, 3600)
        m._renew_if_stale()
        await asyncio.sleep(0.05)
    asyncio.run(run())
    assert closed == [1]
