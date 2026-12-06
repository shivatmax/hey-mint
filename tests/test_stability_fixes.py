# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Stability fixes (Dec 2026): quit without the ggml abort, no ObjCPointerWarning, a reason for every failed
dictation, one "is done" per agent turn, no stale resume handle, agent_watch / local_speech edge cases, and the
packaged app's import check. No sound, no mic, nothing real is started."""
import importlib.util
import io
import os
import subprocess
import sys
import threading
import time
import types
import warnings
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
mac = pytest.mark.skipif(sys.platform != "darwin", reason="Mint imports macOS frameworks")

try:                                                    # the published layout
    from mint.voice import dictation, local_speech
    from mint.tools import agent_watch
    from mint.app import main as mint_main
except ImportError:                                     # the private working copy
    from mint import agent_watch, dictation, local_speech
    from mint import main as mint_main


# --- 1. quitting frees the native speech model --------------------------------------------------------------

def test_shutdown_unloads_the_model_and_stops_the_helper(monkeypatch):
    calls = []
    monkeypatch.setattr(local_speech, "_local", types.SimpleNamespace(unload=lambda: calls.append("unload")))
    monkeypatch.setattr(local_speech, "_engine", types.SimpleNamespace(
        lock=threading.RLock(), stop=lambda: calls.append("stop"), proc=None))
    local_speech.shutdown()
    assert calls == ["unload", "stop"]


def test_shutdown_does_not_wait_for_a_call_in_flight(monkeypatch):
    killed = []
    proc = types.SimpleNamespace(kill=lambda: killed.append(1))
    worker = types.SimpleNamespace(lock=threading.RLock(), stop=lambda: pytest.fail("must not wait"), proc=proc)
    monkeypatch.setattr(local_speech, "_local", types.SimpleNamespace(unload=lambda: None))
    monkeypatch.setattr(local_speech, "_engine", worker)
    held, release = threading.Event(), threading.Event()

    def hold():
        with worker.lock:
            held.set()
            release.wait(10)
    thread = threading.Thread(target=hold, daemon=True)
    thread.start()
    held.wait(5)
    started = time.monotonic()
    local_speech.shutdown()
    release.set()
    assert killed == [1] and time.monotonic() - started < 5 and worker.proc is None


def test_every_way_of_quitting_ends_in_shutdown(monkeypatch):
    """The will-terminate hook (menu, terminate:, SIGTERM, restart) saves the conversation and then frees the model,
    even when saving fails: C exit() runs no Python atexit, and a model still loaded aborts in ggml's Metal teardown."""
    calls = []
    monkeypatch.setattr(local_speech, "shutdown", lambda: calls.append("speech"))

    def broken():
        calls.append("close")
        raise RuntimeError("save failed")
    with pytest.raises(RuntimeError):
        mint_main._will_terminate(types.SimpleNamespace(close=broken))
    assert calls == ["close", "speech"]


# --- 3. ObjCPointerWarning ----------------------------------------------------------------------------------

@mac
def test_audio_unit_pointer_warning_is_silenced_for_that_call_only():
    try:
        from mint.voice import engine as audio_vp
    except ImportError:
        from mint import audio_vp
    import objc

    class Node:
        def audioUnit(self):
            warnings.warn(objc.ObjCPointerWarning("PyObjCPointer created: ComponentInstanceRecord"))
            return "unit"
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert audio_vp._audio_unit(Node()) == "unit"
        with pytest.raises(objc.ObjCPointerWarning):             # other code still sees the warning
            warnings.warn(objc.ObjCPointerWarning("elsewhere"))


# --- 4. a reason for every failed dictation -----------------------------------------------------------------

@pytest.fixture
def quiet_dictation(monkeypatch):
    monkeypatch.setattr(dictation, "_live_view", lambda *a, **k: None)
    monkeypatch.setattr(dictation, "_remember", lambda *a, **k: None)
    monkeypatch.setattr(dictation, "engine", lambda: "gemini")
    monkeypatch.setattr(dictation, "_spoken", lambda pcm: True)
    monkeypatch.setattr(dictation, "_state", {"mode": "writing"})


def _failure_lines(capsys):
    return [ln for ln in capsys.readouterr().out.splitlines() if "dictation: failed" in ln]


def test_didnt_catch_that_logs_why(quiet_dictation, monkeypatch, capsys):
    monkeypatch.setattr(dictation, "transcribe", lambda pcm, app="": "")        # the model returned no words
    dictation._write(np.full(16000, 3000, dtype=np.int16).tobytes())
    lines = _failure_lines(capsys)
    assert len(lines) == 1 and "Didn't catch that" in lines[0] and "no words" in lines[0]


def test_each_failure_path_logs_one_short_reason(quiet_dictation, monkeypatch, capsys):
    dictation._write(bytes(32000))                                              # digital silence
    assert "only digital silence" in _failure_lines(capsys)[0]
    monkeypatch.setattr(dictation, "_spoken", lambda pcm: False)
    dictation._write(np.full(1600, 5, dtype=np.int16).tobytes())                # 0.1 s
    assert "too short" in _failure_lines(capsys)[0]
    dictation._write(np.full(32000, 5, dtype=np.int16).tobytes())               # 2 s
    assert "too quiet" in _failure_lines(capsys)[0]
    monkeypatch.setattr(dictation, "_spoken", lambda pcm: True)

    def boom(pcm, app=""):
        raise ConnectionError("a secret transcript could be here")
    monkeypatch.setattr(dictation, "transcribe", boom)
    dictation._write(np.full(16000, 3000, dtype=np.int16).tobytes())
    out = _failure_lines(capsys)
    assert out and "Couldn't reach Gemini" in out[0] and "secret transcript" not in out[0]


# --- 5. one "is done" per session and turn ------------------------------------------------------------------

def _session(watcher, turn=100.0):
    s = agent_watch.Session(key="claude:s1", app="claude", id="s1", cwd="/srv/korus")
    s.prompt, s.turn_started = "fix it", turn
    watcher._sessions[s.key] = s
    return s


def _kinds(watcher):
    kinds = [kind for kind, _ in watcher._events]
    watcher._events.clear()
    return kinds


def test_a_turn_is_announced_done_once(monkeypatch):
    watcher = agent_watch.Watcher()
    s = _session(watcher)
    now = time.time()
    for state in ("thinking", "done", "thinking", "done", "idle", "done"):      # log end_turn, Stop hook, trailing lines
        watcher._set_state(s, state, now)
        now += 1
    kinds = _kinds(watcher)
    assert kinds.count("finished") == 1, kinds
    assert kinds.count("started") == 1, kinds                                  # the trailing "thinking" is no new start
    watcher._new_turn(s, "now the tests", time.time())                          # a real next turn is announced again
    watcher._set_state(s, "done", time.time() + 1)
    assert _kinds(watcher) == ["started", "finished"]


def test_failed_and_needs_you_are_not_swallowed(monkeypatch):
    watcher = agent_watch.Watcher()
    s = _session(watcher)
    now = time.time()
    watcher._set_state(s, "waiting", now)
    watcher._set_state(s, "thinking", now + 1)
    watcher._set_state(s, "asking", now + 2)
    watcher._set_state(s, "failed", now + 3)
    assert _kinds(watcher) == ["waiting", "asking", "failed"]


def test_a_turn_without_a_known_start_is_announced_once_per_half_minute():
    watcher = agent_watch.Watcher()
    s = _session(watcher, turn=0.0)
    now = time.time()
    for state in ("thinking", "done", "thinking", "done"):
        watcher._set_state(s, state, now)
        now += 1
    assert _kinds(watcher).count("finished") == 1


# --- 8. agent_watch: nothing raises past the live check -----------------------------------------------------

def test_claude_live_never_raises(monkeypatch):
    from mint.agents import claude_plan
    monkeypatch.setattr(claude_plan, "binary", lambda: "/bin/claude")
    # (conftest stubs agent_watch.claude_live: load a private copy of the module to test the real one)
    spec = importlib.util.spec_from_file_location(agent_watch.__name__, agent_watch.__file__)
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)

    def boom(*a, **k):
        raise ValueError("odd")
    monkeypatch.setattr(real.subprocess, "run", boom)
    assert real.claude_live() is None
    monkeypatch.setattr(real.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout="x", stderr=""))
    monkeypatch.setattr(real, "parse_claude_events", boom)
    assert real.claude_live() is None


def test_a_live_check_that_raises_is_marked_failed(monkeypatch):
    monkeypatch.setitem(agent_watch._claude_live, "failed", False)
    monkeypatch.setitem(agent_watch._claude_live, "started", -1e9)
    monkeypatch.setitem(agent_watch._claude_live, "busy", False)
    monkeypatch.setitem(agent_watch._claude_live, "loaded", True)
    monkeypatch.setattr(agent_watch, "claude_live", lambda *a, **k: (_ for _ in ()).throw(KeyError("x")))
    seen = []
    assert agent_watch.refresh_claude(block=True, done=lambda: seen.append(1)) == "started"
    assert agent_watch.claude_live_failed() and not agent_watch.claude_live_busy() and seen == [1]


def test_account_read_whose_thread_cannot_start_does_not_stay_busy(monkeypatch):
    monkeypatch.setattr(agent_watch, "_account_load", lambda: None)
    monkeypatch.setitem(agent_watch._acct, "at", -1e9)
    monkeypatch.setitem(agent_watch._acct, "busy", False)

    class NoThread:
        def __init__(self, *a, **k):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")
    monkeypatch.setattr(agent_watch.threading, "Thread", NoThread)
    seen = []
    agent_watch.claude_account(done=lambda: seen.append("first"))
    assert agent_watch._acct["busy"] is False and seen == ["first"]
    assert not agent_watch._account_waiters


# --- 9. a garbled helper line is no preview -----------------------------------------------------------------

def test_a_malformed_preview_answer_is_no_preview(monkeypatch):
    read, write = os.pipe()
    stdout = os.fdopen(read, "rb")
    os.write(write, b"this is not json\n")
    worker = local_speech._Worker()
    worker.proc = types.SimpleNamespace(poll=lambda: None, stdin=io.BytesIO(), stdout=stdout)
    worker.model_id = "m"
    try:
        with pytest.raises(TimeoutError):
            worker._preview_call(np.zeros(1600, dtype=np.float32), 2.0)
        os.write(write, b"[1, 2]\n")
        with pytest.raises(TimeoutError):
            worker._preview_call(np.zeros(1600, dtype=np.float32), 2.0)
        os.write(write, b"garbage\n")
        monkeypatch.setattr(local_speech, "_engine", worker)
        monkeypatch.setattr(local_speech, "selected", lambda: "m")
        assert local_speech.transcribe_preview(np.zeros(1600, dtype=np.int16).tobytes()) is None
    finally:
        stdout.close()
        os.close(write)


# --- 10. the packaged app is import-checked -----------------------------------------------------------------

def _runtime_check():
    spec = importlib.util.spec_from_file_location("check_runtime", ROOT / "packaging" / "check_runtime.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_runtime_check_fails_when_httpx_is_missing():
    check = _runtime_check()
    text = "httpx>=0.28,<1  # web_search\nnumpy>=1.26\nopenwakeword>=0.6.0\n"

    def importer(name):
        if name == "httpx":
            raise ModuleNotFoundError("No module named 'httpx'")
    failed, unmapped = check.check(text, importer, lambda name: object())
    assert failed == ["httpx: ModuleNotFoundError: No module named 'httpx'"] and not unmapped
    assert check.check(text, lambda name: None, lambda name: None)[0] == ["openwakeword: not installed"]


def test_runtime_check_knows_every_requirement_and_the_build_runs_it():
    check = _runtime_check()
    listed = check.names((ROOT / "requirements.txt").read_text())
    assert "httpx" in listed
    assert [n for n in listed if n not in check.MODULES and n not in check.FIND_ONLY] == []
    build = (ROOT / "packaging" / "build_app.sh").read_text()
    assert "check_runtime.py" in build and "requirements.txt" in build.split("check_runtime.py", 1)[1].split("\n", 1)[0]


def test_runtime_check_script_exits_nonzero_on_a_missing_library(tmp_path):
    req = tmp_path / "r.txt"
    req.write_text("definitely-not-installed-lib>=1\n")
    out = subprocess.run([sys.executable, "-I", str(ROOT / "packaging" / "check_runtime.py"), str(req)],
                         capture_output=True, text=True)
    assert out.returncode == 2 and "definitely-not-installed-lib" in out.stderr
