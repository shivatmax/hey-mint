# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Robustness fixes of 7 Dec 2026 (audit of 0.9.7): tool arguments that arrive as text, the main-thread wait, the audio
engine's restarts, and the logs' size caps. Hermetic: fakes only, no sound, scratch folders."""
import asyncio
import json
import os
import threading
import time

import pytest

from mint.app import session
from mint.tools import harness
from mint.voice import engine as audio_engine

# --- tool arguments ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw,expected", [
    ('{"query": "x"}', {"query": "x"}), ("not json", {}), ("[1, 2]", {}), ('"text"', {}), (None, {}), (5, {}),
    ({"a": 1}, {"a": 1}), ("", {}),
])
def test_normalize_args(raw, expected):
    assert harness.normalize_args(raw) == expected


def test_a_json_string_as_arguments_no_longer_breaks_the_loop_check():
    """mint.log, 4 times: AttributeError 'str' object has no attribute 'items' in looping() - each a failed tool call."""
    text = '{"action": "scroll", "query": "Hello  World"}'
    assert harness._fingerprint("browser", text) == harness._fingerprint("browser", {"action": "scroll", "query": "hello world"})
    assert harness.looping("find_tools", '{"query": "x"}') == ""
    assert harness._repeat_ok("browser", '{"action": "read"}') is True
    assert isinstance(harness.check("find_tools", "plain text", "ok"), str)


def test_guard_and_dispatch_accept_arguments_sent_as_text(monkeypatch):
    seen = []

    async def core(name, args):
        seen.append(args)
        return "done", None
    result = asyncio.run(harness.guard(core, "open_url", '{"url": "https://example.com"}'))
    assert result[0].startswith("done") and seen == [{"url": "https://example.com"}]


# --- the main thread did not answer -------------------------------------------------------------------------------------------

def test_a_slow_click_is_not_reported_as_the_main_thread_not_answering(monkeypatch):
    """ui_act: the click opened the settings window, which kept the main thread busy past 3 s, and the call failed with
    'the main thread did not answer' although it had worked. Only a main thread that never STARTS the call is an error now;
    a click that is still running after 0.5 s is carried on from."""
    from PyObjCTools import AppHelper

    from mint.screen import ground

    def later(fn):
        threading.Timer(0.05, fn).start()                  # the main thread picks it up shortly
    monkeypatch.setattr(AppHelper, "callAfter", later)

    def from_a_thread(*args, **kwargs):                    # (called on the main thread it would just run the function)
        box = {}

        def go():
            try:
                box["v"] = ground._on_main(*args, **kwargs)
            except Exception as error:
                box["e"] = error
        t = threading.Thread(target=go)
        t.start()
        t.join(10)
        if "e" in box:
            raise box["e"]
        return box.get("v")
    started = time.monotonic()
    assert from_a_thread(lambda: time.sleep(1.5), run_for=0.3) is None
    assert time.monotonic() - started < 1.0
    assert from_a_thread(lambda: 42) == 42
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn: None)             # a main thread that never answers
    started = time.monotonic()
    with pytest.raises(TimeoutError):
        from_a_thread(lambda: 1, timeout=0.2)
    assert time.monotonic() - started < 1.0
    monkeypatch.setattr(AppHelper, "callAfter", later)
    with pytest.raises(ValueError):
        from_a_thread(lambda: (_ for _ in ()).throw(ValueError("boom")))


# --- the audio engine's restarts --------------------------------------------------------------------------------------------

def _engine():
    a = audio_engine.VoiceAudio.__new__(audio_engine.VoiceAudio)
    a._build_lock = threading.RLock()
    a.resting = a.suspended = a._closed = a._deferred = a._restarting = a._restart_pending = False
    a._settle_until, a._restarted_at, a._failed_rounds, a._retry_after, a.degraded = 0.0, 0.0, 0, 0.0, False
    a.on_reconfigure = a.on_degraded = None
    a.builds = 0

    def build():
        a.builds += 1
        raise RuntimeError("audio engine failed to start: -10868")
    a._build, a._start, a._teardown = build, lambda: None, lambda: None
    return a


def test_restarts_that_keep_failing_back_off_and_then_stop(monkeypatch):
    """7 Dec: 'audio restart attempt 1 failed' three times, again and again from the 2-second watchdog."""
    monkeypatch.setattr(audio_engine.time, "sleep", lambda s: None)
    told = []
    a = _engine()
    a.on_degraded = told.append
    a.restart("first")
    assert a.builds == 4 and a._failed_rounds == 1 and not a.degraded
    assert not a._may_retry(), "waiting before the next try"
    a._retry_after = 0.0
    a.restart("second")
    a._retry_after = 0.0
    a.restart("third")
    assert a.degraded and told == [a], "told once, after the third round"
    builds = a.builds
    assert not a._may_retry()
    a._schedule_restart("a device notification")
    assert a._restart_pending is False and a.builds == builds, "no more automatic tries"
    a.restart("the user changed the microphone")          # a user's change still tries
    assert a.builds > builds
    assert told == [a], "not told again while it stays broken"


def test_a_mic_plugged_in_after_giving_up_tries_again(monkeypatch):
    """Audit: once given up, a real device change (the user plugs a mic in, as the message asks) did nothing."""
    monkeypatch.setattr(audio_engine.time, "sleep", lambda s: None)
    started = []
    monkeypatch.setattr(audio_engine.threading, "Timer", lambda t, fn: type("T", (), {"start": lambda self: started.append(fn)})())
    a = _engine()
    a.degraded, a._failed_rounds, a._retry_after = True, 3, 9e18
    a._schedule_restart("the audio setup changed", device_change=True)
    assert a._restart_pending and started and not a.degraded


def test_a_good_start_clears_the_failures(monkeypatch):
    monkeypatch.setattr(audio_engine.time, "sleep", lambda s: None)
    a = _engine()
    a.restart("x")
    assert a._failed_rounds == 1
    a._build = lambda: None
    a._retry_after = 0.0
    a.restart("again")
    assert a._failed_rounds == 0 and not a.degraded and a._retry_after == 0.0


# --- tools.log ----------------------------------------------------------------------------------------------------------------

def test_tools_log_rotates_like_mint_log_and_is_owner_only(tmp_path, monkeypatch):
    trace = tmp_path / "Logs" / "tools.log"
    monkeypatch.setattr(session, "TRACE", str(trace))
    monkeypatch.setattr(session, "TRACE_MAX", 2000)
    for i in range(200):
        session._trace("tool", {"i": i}, "x" * 100)
    assert trace.exists() and (tmp_path / "Logs" / "tools.log.1").exists()
    assert not (tmp_path / "Logs" / "tools.log.2").exists()
    total = trace.stat().st_size + (tmp_path / "Logs" / "tools.log.1").stat().st_size
    assert total < 2 * 2000 + 600, total
    assert oct(trace.stat().st_mode & 0o777) == "0o600"
    from mint.knowledge import conversation
    assert any(p.name == "tools.log.1" for p in conversation.forgotten_files())


def test_logs_that_children_append_to_are_capped(tmp_path):
    """The notes worker and the Chrome bridge append to their own log files; none had a cap (diag of 6 Dec: python3.12 wrote
    8.5 GB in 47 minutes - the writer was not named in the report, so every appending log is now bounded)."""
    from mint.core import logs
    path = tmp_path / "meeting-worker.log"
    for _ in range(30):
        with logs.open_capped(path, limit=1000) as out:
            out.write(b"x" * 400)
    assert path.stat().st_size <= 1400 and (tmp_path / "meeting-worker.log.1").exists()
    assert not (tmp_path / "meeting-worker.log.2").exists()
    assert oct(path.stat().st_mode & 0o777) == "0o600"


def test_two_threads_rotating_tools_log_keep_the_backup(monkeypatch, tmp_path):
    """Audit: two tool threads both saw tools.log over the cap; the second rotation replaced the backup."""
    import threading as th
    from mint.app import session as sess
    log = tmp_path / "tools.log"
    monkeypatch.setattr(sess, "TRACE", str(log))
    monkeypatch.setattr(sess, "TRACE_MAX", 100)
    log.write_text("x" * 200)
    gate = th.Barrier(2)
    real = sess.os.path.getsize

    def slow_size(p):
        size = real(p)
        try:
            gate.wait(0.3)
        except th.BrokenBarrierError:
            pass
        return size
    monkeypatch.setattr(sess.os.path, "getsize", slow_size)
    threads = [th.Thread(target=sess._trace, args=(f"t{i}", {}, "r")) for i in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert (tmp_path / "tools.log.1").read_text() == "x" * 200
