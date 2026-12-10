# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""One test's "stop" never leaks into the next (11 Dec: a session stop_everything test left control.stopped() set,
and verify / the screen operator in the same process answered "STOPPED by the user"). In the app the switch stays
on until the next request starts (session._run_tools -> control.resume()); between tests conftest clears it."""
import asyncio
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Mint's session imports macOS frameworks")


def test_1_a_session_stop_sets_the_switch(monkeypatch):
    import mint.voice.engine as engine
    from mint.app import control, session

    class Audio:
        full_duplex, playing, status, on_reconfigure = True, False, "fake", None

        def __getattr__(self, name):
            return lambda *a, **k: None
    monkeypatch.setattr(engine, "VoiceAudio", lambda *a, **k: Audio())
    monkeypatch.setattr(session, "_trace", lambda *a, **k: None)
    m = session.Mint(text_mode=True)
    m.loop = asyncio.new_event_loop()
    m._print = lambda *a: None
    try:
        m.loop.run_until_complete(m.stop_everything("test"))
    finally:
        m.loop.close()
    assert control.stopped()                         # the real flow: on until the next request


def test_2_the_next_test_starts_unstopped():
    from mint.app import control
    assert not control.stopped()


# --- nothing of this Mac reaches a test, even from a thread that outlives its test (11 Dec) ----------------------------

def test_meeting_detection_reads_no_real_mic_tabs_or_recorder(monkeypatch):
    """make ci: while the user was in a Google Meet, a meeting lookup left running by a test asked the real Chrome for
    its tabs (osascript). For the whole session (conftest._no_real_meeting_state) the readers of this Mac answer
    "nothing", so a lookup that outlives its fakes finds no call and asks no browser."""
    import subprocess

    from mint.tools import meetings
    from mint.voice import devices
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a) or pytest.fail(f"ran {a}"))
    assert devices.mic_users() == [] and devices.mic_users(exclude_pids={1}) == [] and devices.output_bundles() == set()
    assert meetings._read_tabs("Google Chrome") == [] and meetings._calendar_title() == ""
    assert meetings._recorder_json("meeting-status") == {} and meetings.meeting_status() == {}
    chrome = [{"pid": 2, "bundle": "com.google.Chrome.helper", "name": "Google Chrome Helper"}]
    meetings._tab_cache.clear()
    assert meetings.meeting_caller(chrome, running={"com.google.Chrome"}) is None and ran == []


def test_a_tests_chrome_never_asks_the_keychain(monkeypatch, tmp_path):
    """A headless Chrome a test starts needs its own profile and --use-mock-keychain: without them, under make ci's
    empty home, macOS showed "Keychain Not Found" dialogs on the user's screen (9 in one run)."""
    import system_guard
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    assert system_guard._forbidden_argv([chrome, "--headless=new", "--user-data-dir=/tmp/p", "about:blank"])
    assert system_guard._forbidden_argv([chrome, "--use-mock-keychain", "about:blank"])            # the user's profile
    assert not system_guard._forbidden_argv([chrome, "--headless=new", "--user-data-dir=/tmp/p",
                                             *system_guard.CHROME_TEST_FLAGS, "about:blank"])
    monkeypatch.setenv("MINT_GUARD_LOG", str(tmp_path / "guard.log"))   # (this test's hit is on purpose: not the run's)
    with pytest.raises(AssertionError, match="SYSTEM GUARD"):
        system_guard.check_spawn([chrome, "--user-data-dir=/tmp/p"])      # meet_call.spawn's ctypes path is checked too
    assert "posix_spawn" in system_guard.SYSTEM_HITS.pop()[1] and (tmp_path / "guard.log").exists()
    assert system_guard._forbidden_argv(["/Applications/Hey Mint.app/Contents/MacOS/MintRecorder", "meeting-status"])
    from mint.tools import cdp
    assert all(flag in cdp.EXTRA_FLAGS for flag in system_guard.CHROME_TEST_FLAGS)


def test_a_hit_names_the_thread_that_made_it():
    """A background thread's hit is put on whichever test is running: the report also names the thread and where."""
    import threading

    import system_guard
    seen = []
    worker = threading.Thread(target=lambda: seen.append(system_guard._where()), name="meeting-check")
    worker.start()
    worker.join()
    assert "meeting-check (not the test)" in seen[0] and "test_test_isolation.py" in seen[0]


def test_3_a_test_leaves_conversation_lines_pending():
    """Sessions in a test add what was said to the shared conversation memory; enough of it starts a summary on
    Gemini in a background thread - in whichever test comes next (11 Dec: test_tool_storm then test_never_silent)."""
    from mint.knowledge.conversation import memory
    with memory._lock:
        memory._pending.append({"t": "2026-12-11 00:00", "role": "user", "text": "x" * 500})
        memory._pending_chars += 500
    assert memory._pending


def test_4_the_next_test_starts_with_nothing_pending():
    from mint.knowledge.conversation import memory
    assert not memory._pending and memory._pending_chars == 0
