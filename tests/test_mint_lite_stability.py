# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite, stability round (Dec 2026): an orphaned recording, power state, the heartbeat, failed notes workers, listener-driven
detection, cleanup. No microphone, no sound, no real recorder or CoreAudio listener: fakes throughout."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

import pytest

try:
    from mint.app import lite, lite_client, lite_meetings
    from mint.tools import everyday as skills
    from mint.tools import file_ops, meetings
    from mint.ui import meeting_pill
    from mint.core import powerstate
    from mint.voice import dictation, mic_events
except ImportError:
    from mint import (dictation, file_ops, lite, lite_client, lite_meetings, meeting_pill, meetings, mic_events, powerstate,
                      skills)


@pytest.fixture(autouse=True)
def scratch(monkeypatch):
    folder = Path(tempfile.mkdtemp(prefix="mx", dir="/tmp"))
    monkeypatch.setenv("MINT_LITE_DIR", str(folder))
    for name, value in (("LITE", False), ("WORKER", False), ("_remote_owner", {"at": -1e9, "on": False}),
                        ("_rcache", {"at": -1e9, "data": {}, "busy": False}), ("_rec", {}), ("_call", {}),
                        ("_processing", {}), ("_ready", {}), ("_view", {"mode": "full"}), ("_held", {}), ("_listeners", []),
                        ("_problem", {})):
        monkeypatch.setattr(meetings, name, value, raising=False)
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def write_owner(folder, owns=("dictation", "clipboard", "clipboard_key", "files", "meetings"), pid=None):
    (Path(folder) / "lite.pid").write_text(json.dumps({"pid": os.getpid() if pid is None else pid, "owns": list(owns)}))


# 1 -------------------------------------------------------------------------------------------------------------------------------

class LiveProc:
    pid = 99

    def __init__(self):
        self.stdin = types.SimpleNamespace(write=lambda t: None, flush=lambda: None)
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def wait(self, timeout=None):
        self.done = True
        return 0


def test_a_recording_the_full_mint_started_stays_the_full_mints_even_when_lite_comes_back(scratch, monkeypatch, tmp_path):
    folder = tmp_path / "2026-12-05 10.00 Sync"
    folder.mkdir()
    (folder / "meta.json").write_text("{}")
    rec = {"proc": LiveProc(), "folder": folder, "title": "Sync", "started": time.time(), "warnings": [], "levels": {},
           "eof": threading.Event()}
    monkeypatch.setattr(meetings, "_rec", rec)
    write_owner(scratch)
    assert meetings.lite_owns() is False, "a recording of this process is answered here, whatever Lite says"
    assert meetings.is_recording() is True and meetings.busy() is True, "Mint stays loaded while it records"
    assert meetings.phase() == "recording"


def test_mint_marks_its_own_recording_and_lite_does_not_offer_or_record_meanwhile(scratch):
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        marker = lite_client.recording_here_path()
        assert lite_client.mint_recording() is False
        marker.write_text(json.dumps({"pid": holder.pid}))
        assert lite_client.mint_recording() is True
        fake = types.SimpleNamespace(MEETING_DEBOUNCE=15, call_started=lambda a: None, call_ended=lambda: None,
                                     is_recording=lambda: False, phase=lambda: "", is_native_call_app=lambda b: True)
        started = []
        det = lite_meetings.Detector(users=lambda: [], caller=lambda u: None, prefs_get={"share_mic": True, "meeting_offer": True,
                                                                                         "meeting_auto_record": True}.get,
                                     clock=lambda: 1.0, away=lambda: False, meetings=fake, start=lambda: started.append(1))
        det.offer("Zoom", 1.0)
        assert started == [] and det.offers == [], "Mint's recorder is running: Lite stays out of it"
        marker.write_text(json.dumps({"pid": 99999999}))
        det.offer("Zoom", 1.0)
        assert started == [1], "a marker whose process is gone means nothing"
    finally:
        holder.kill()
        holder.wait()


def test_start_writes_and_ending_removes_the_recording_here_marker(scratch, monkeypatch, tmp_path):
    marker = lite_client.recording_here_path()
    write_owner(scratch)                                               # (a Lite exists: only then is there anyone to tell)
    rec = {"proc": LiveProc(), "folder": tmp_path, "title": "T", "started": time.time(), "warnings": [], "levels": {},
           "eof": threading.Event()}
    meetings.mark_recording_here(True)
    assert marker.exists() and json.loads(marker.read_text())["pid"] == os.getpid()
    meetings.mark_recording_here(False)
    assert not marker.exists()
    monkeypatch.setattr(meetings, "LITE", True)
    meetings.mark_recording_here(True)
    assert not marker.exists(), "Lite's own recordings are not 'here' - Lite is the one that watches the marker"
    del rec


# 2 -------------------------------------------------------------------------------------------------------------------------------

def test_lite_starts_the_power_state_notices_and_naps_with_the_generation_it_read(monkeypatch, scratch):
    started, naps = [], []
    monkeypatch.setattr(powerstate, "start", lambda: started.append(1))
    monkeypatch.setattr(powerstate, "generation", lambda: 7)
    stop = threading.Event()
    monkeypatch.setattr(powerstate, "nap", lambda seconds, expected_gen=None: naps.append((seconds, expected_gen)) or stop.set())
    det = types.SimpleNamespace(step=lambda: 3.0, busy=lambda: True)
    service = lite_meetings.Service(meetings=types.SimpleNamespace(), prefs_get=lambda k: True, detector=det, watcher=None)
    service.stopped = stop
    service._loop()
    assert naps == [(3.0, 7)], "a wake between the look and the nap ends the nap at once"
    me = lite.Lite(hotkeys_on=False)
    import inspect
    assert "powerstate.start()" in inspect.getsource(lite.Lite.start_background)
    assert me is not None and started == []


# 3 -------------------------------------------------------------------------------------------------------------------------------

def test_the_heartbeat_timer_runs_in_the_common_modes(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    import AppKit
    timer = me.start_heartbeat()
    try:
        assert me.heartbeat_mode == str(AppKit.NSRunLoopCommonModes), "beats continue under a modal panel or a tracked menu"
    finally:
        timer.invalidate()


def test_lite_holds_the_activity_only_while_recording_or_dictating(monkeypatch, scratch):
    events = []
    info = types.SimpleNamespace(beginActivityWithOptions_reason_=lambda o, r: events.append(("begin", o)) or object(),
                                 endActivity_=lambda token: events.append(("end",)))
    me = lite.Lite(hotkeys_on=False)
    me.process_info = info
    busy = {"dictating": False, "recording": False}
    me.activity_wanted = lambda: busy["dictating"] or busy["recording"]
    me.update_activity()
    assert events == []
    busy["dictating"] = True
    me.update_activity()
    me.update_activity()
    assert [e[0] for e in events] == ["begin"], "once"
    import AppKit
    assert events[0][1] == AppKit.NSActivityUserInitiatedAllowingIdleSystemSleep
    busy["dictating"] = False
    busy["recording"] = True
    me.update_activity()
    assert [e[0] for e in events] == ["begin"], "still held: a recording follows the dictation"
    busy["recording"] = False
    me.update_activity()
    assert [e[0] for e in events] == ["begin", "end"], "let go as soon as nothing needs it"


def test_the_ping_answers_from_the_main_thread_so_a_wedged_loop_fails_it(monkeypatch, scratch):
    me = lite.Lite(hotkeys_on=False)
    assert me._ping({})["ok"] is True, "not running yet (a self-test, a unit test): plain"
    me.running = True
    ran = []
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: ran.append(1) or fn())
    assert me._ping({})["ok"] is True and ran == [1]
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: None)        # a main loop that never gets to it
    monkeypatch.setattr(lite, "PING_WAIT", 0.2)
    started = time.monotonic()
    assert me._ping({})["ok"] is False and time.monotonic() - started < 2


def swift_dir():
    here = Path(__file__).resolve()
    found = next((root / sub for root in (here.parents[1], here.parents[3]) for sub in ("launcher/ear", "jarvis/launcher/ear")
                  if (root / sub / "main.swift").exists()), None)
    if found is None:
        pytest.skip("the Swift sources are not in this tree")
    return found


def test_the_ear_kills_only_a_lite_that_has_not_beaten_and_does_not_answer_a_ping():
    sup = (swift_dir() / "LiteSupervisor.swift").read_text()
    assert "func ping(" in sup and "SO_RCVTIMEO" in sup and "AF_UNIX" in sup and 'ping\\"' in sup
    kill = sup.split("private func look()")[1]
    assert kill.index("ping(") < kill.index("SIGKILL"), "the ping is asked before anything is killed"
    assert "pingWait: TimeInterval = 5" in sup


def test_the_ear_gives_up_after_five_quick_failures_then_tries_every_half_hour():
    sup = (swift_dir() / "LiteSupervisor.swift").read_text()
    assert "giveUpAfter" in sup and "= 5" in sup.split("giveUpAfter")[1][:40]
    assert "1800" in sup and "600" in sup, "five failures inside ten minutes, then every thirty"


# 4 -------------------------------------------------------------------------------------------------------------------------------

class Worker:
    def __init__(self, code):
        self.code = code

    def wait(self):
        return self.code


def test_a_failed_notes_worker_is_retried_once_then_told_to_the_user(monkeypatch, tmp_path, scratch):
    monkeypatch.setattr(meetings, "LITE", True)
    monkeypatch.setattr(meetings, "RETRY_AFTER", 0.05)
    folder = tmp_path / "2026-12-05 10.00 Sync"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Sync", "status": "recorded"}))
    codes = iter([1, 1])
    spawned = []
    monkeypatch.setattr(meetings, "spawn_worker", lambda f: spawned.append(f) or Worker(next(codes)))
    shown = []
    monkeypatch.setattr(skills, "notify", lambda title, text="": shown.append((title, text)) or "ok")
    meetings._after_worker(folder, Worker(1))
    assert len(spawned) == 1, "one automatic retry"
    assert shown == [("Meeting notes", "Couldn't write the notes for Sync. Ask Mint to retry them.")]
    assert "Couldn't write the notes for Sync" in meetings.last_problem()["text"]
    shown.clear()
    spawned.clear()
    codes = iter([0])
    meetings._after_worker(folder, Worker(1))
    assert len(spawned) == 1 and shown == [], "the retry worked: nothing to tell"
    spawned.clear()
    meetings._after_worker(folder, Worker(0))
    meetings._after_worker(folder, Worker(3))
    assert spawned == [], "written, or another process is writing it: no retry"


def test_unfinished_meetings_are_looked_at_on_wake_and_every_six_hours(monkeypatch, scratch):
    timers = []
    monkeypatch.setattr(lite_meetings.threading, "Timer", lambda delay, fn: timers.append((delay, fn)) or types.SimpleNamespace(
        daemon=False, start=lambda: None, cancel=lambda: None))
    resumed = []
    fake = types.SimpleNamespace(resume_pending=lambda: resumed.append(1) or [])
    service = lite_meetings.Service(meetings=fake, prefs_get=lambda k: True, watcher=None)
    service.schedule_resume(20.0)
    assert timers[0][0] == 20.0
    timers[0][1]()
    assert resumed == [1] and timers[-1][0] == lite_meetings.RESUME_EVERY == 6 * 3600, "and again in six hours"
    service.on_wake()
    assert timers[-1][0] <= 60, "a wake looks soon (the Mac may have slept through a crash)"


# 5 -------------------------------------------------------------------------------------------------------------------------------

def test_in_lite_the_worker_is_started_before_finishing_returns(monkeypatch, tmp_path, scratch):
    monkeypatch.setattr(meetings, "LITE", True)
    folder = tmp_path / "2026-12-05 10.00 Quit"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Quit"}))
    rec = {"proc": LiveProc(), "folder": folder, "title": "Quit", "started": time.time(), "warnings": [], "levels": {},
           "eof": threading.Event()}
    rec["eof"].set()
    monkeypatch.setattr(meetings, "_rec", rec)
    spawned = []
    release = threading.Event()
    monkeypatch.setattr(meetings, "spawn_worker", lambda f: spawned.append(f) or types.SimpleNamespace(
        wait=lambda: release.wait(5) and 0))
    meetings._finish_recording(rec, "Mint quit")
    assert spawned == [folder], "spawned synchronously: a quitting Lite cannot lose it with a daemon thread"
    release.set()


# 7 -------------------------------------------------------------------------------------------------------------------------------

def test_no_timer_runs_for_the_writing_state_which_has_no_clock():
    pill = meeting_pill.Pill(lambda: {"mode": "writing", "what": "transcribing"}, {})
    pill.update()
    assert pill.timer is None
    pill.panel.close()
    pill2 = meeting_pill.Pill(lambda: {"mode": "recording", "view": "full", "title": "T", "elapsed": 1.0}, {})
    pill2.update()
    assert pill2.timer is not None
    pill2._hide()
    pill2.panel.close()


# 8 -------------------------------------------------------------------------------------------------------------------------------

class FakeBackend:
    """What mic_events needs from CoreAudio: the input devices, and a way to listen to a property of an object."""

    def __init__(self, devices=(11, 12), fail=False):
        self.devices, self.listeners, self.fail, self.removed = list(devices), {}, fail, []

    def input_devices(self):
        return list(self.devices)

    def listen(self, obj, selector, callback):
        if self.fail:
            return False
        self.listeners[(obj, selector)] = callback
        return True

    def unlisten(self, obj, selector):
        self.removed.append((obj, selector))
        self.listeners.pop((obj, selector), None)


def test_the_mic_listener_covers_every_input_device_the_default_and_the_device_list():
    backend = FakeBackend()
    watcher = mic_events.Watcher(backend)
    assert watcher.install() is True
    assert {k for k in backend.listeners} == {(11, "gone"), (12, "gone"), (mic_events.SYSTEM, "dIn "), (mic_events.SYSTEM, "dev#")}
    assert not watcher.event.is_set()
    backend.listeners[(11, "gone")]()                                  # an app started recording on device 11
    assert watcher.event.is_set()
    assert watcher.wait(5) is True and not watcher.event.is_set(), "waiting consumes the event"
    backend.devices = [12, 13]                                         # a headset was plugged in, one removed
    backend.listeners[(mic_events.SYSTEM, "dev#")]()                   # (a CoreAudio thread: it only flags it)
    assert watcher.wait(1) is True                                     # ... and the waiting thread re-listens
    assert (13, "gone") in backend.listeners and (11, "gone") not in backend.listeners and (11, "gone") in backend.removed


def test_without_a_listener_the_detector_polls_as_before():
    assert mic_events.Watcher(FakeBackend(fail=True)).install() is False
    stop = threading.Event()
    steps, naps = [], []
    det = types.SimpleNamespace(step=lambda: steps.append(1) or 3.0, busy=lambda: False)

    class Fallback:
        installed = False

    service = lite_meetings.Service(meetings=types.SimpleNamespace(), prefs_get=lambda k: True, detector=det, watcher=Fallback())
    service.stopped = stop
    original = lite_meetings.powerstate_nap if hasattr(lite_meetings, "powerstate_nap") else None
    service.nap = lambda seconds, gen: naps.append(seconds) or stop.set()
    service._loop()
    assert steps == [1] and naps == [3.0], "no listener: the old 3 s look"
    del original


def test_with_a_listener_an_idle_detector_waits_for_the_event_not_for_a_timer():
    stop = threading.Event()
    waits, steps = [], []

    class Listening:
        installed = True

        def wait(self, timeout):
            waits.append(timeout)
            stop.set()
            return True
    det = types.SimpleNamespace(step=lambda: steps.append(1) or 3.0, busy=lambda: False)
    service = lite_meetings.Service(meetings=types.SimpleNamespace(), prefs_get=lambda k: True, detector=det, watcher=Listening())
    service.stopped = stop
    service.nap = lambda *a: pytest.fail("no 3 s timer while no app has the mic")
    service._loop()
    assert waits == [lite_meetings.IDLE_CHECK] and steps == [1]
    assert lite_meetings.IDLE_CHECK >= 30, "the safety net is a slow look, not the 3 s one"
    # while a call is on, it polls at 3 s
    stop.clear()
    naps = []
    det.busy = lambda: True
    service.nap = lambda seconds, gen: naps.append(seconds) or stop.set()
    waits.clear()
    service._loop()
    assert naps == [3.0] and waits == []


# 9 + callAfter safety --------------------------------------------------------------------------------------------------------------

def test_cleanup_stops_the_file_workers(monkeypatch, scratch):
    stopped = []
    monkeypatch.setattr(file_ops, "stop_all", lambda: stopped.append(1))
    me = lite.Lite(hotkeys_on=False)
    me.cleanup()
    assert stopped == [1]


def test_nothing_that_lite_hands_the_main_loop_can_raise_into_its_modal_alert(monkeypatch, scratch):
    from PyObjCTools import AppHelper
    ran = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: ran.append(fn))
    me = lite.Lite(hotkeys_on=False)
    monkeypatch.setattr(me, "register", lambda: 1 / 0)
    me._prefs_changed("shortcuts", {})
    ran[0]()                                                            # would have raised into runEventLoop
    wrapped = lite.safe(lambda: 1 / 0)
    assert wrapped() is None
    assert lite.safe(file_ops.hotkey).__wrapped__ is file_ops.hotkey


# --- audit round 3 -----------------------------------------------------------------------------------------------------------------

def _rest():
    try:
        from mint.core import gemini_keys, gemini_rest
    except ImportError:
        from mint import gemini_keys, gemini_rest
    return gemini_keys, gemini_rest


def test_a_400_for_an_invalid_key_is_a_refused_key_and_other_errors_are_classified_by_their_text(monkeypatch):
    import io
    import urllib.error
    gemini_keys, gemini_rest = _rest()
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(gemini_keys, "_bench", {})
    body = b'{"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.", "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}'

    def boom(request, timeout=None):
        raise urllib.error.HTTPError("u", 400, "Bad Request", {}, io.BytesIO(body))
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", boom)
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], ["m"])
    assert caught.value.kind == "refused"
    assert dictation.gemini_reason(gemini_rest.GeminiError("other", "API key not valid")) == "Your Gemini key was refused"
    assert dictation.gemini_reason(gemini_rest.GeminiError("other", "429 RESOURCE_EXHAUSTED")) == \
        "Gemini is busy - try again in a minute"


def test_the_most_informative_failure_wins_across_the_models(monkeypatch):
    import urllib.error
    gemini_keys, gemini_rest = _rest()
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(gemini_keys, "_bench", {})
    codes = {"a": 403, "b": 500, "c": 429}

    def boom(request, timeout=None):
        model = request.full_url.split("/models/")[1].split(":")[0]
        raise urllib.error.HTTPError("u", codes[model], "x", {}, None)
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", boom)
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], ["a", "b", "c"])
    assert caught.value.kind == "busy", "a refused model next to a busy one: busy wins (see the kinds test below)"
    codes.update(a=500, b=429, c=500)
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], ["a", "b", "c"])
    assert caught.value.kind == "busy"


def test_a_meeting_with_no_audio_is_not_retried_and_the_message_is_true(monkeypatch, tmp_path, scratch):
    monkeypatch.setattr(meetings, "LITE", True)
    monkeypatch.setattr(meetings, "RETRY_AFTER", 0.05)
    folder = tmp_path / "2026-12-05 10.00 Quiet"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Quiet", "status": "failed", "no_audio": True}))
    spawned, shown = [], []
    monkeypatch.setattr(meetings, "spawn_worker", lambda f: spawned.append(f) or Worker(4))
    monkeypatch.setattr(skills, "notify", lambda title, text="": shown.append(text) or "ok")
    assert meetings.EXIT_PERMANENT == 4 and meetings.EXIT_TRANSIENT == 1
    meetings._after_worker(folder, Worker(meetings.EXIT_PERMANENT))
    assert spawned == [], "a permanent failure is not tried again"
    assert shown == ["No audio was recorded for Quiet"]
    shown.clear()
    monkeypatch.setattr(meetings, "spawn_worker", lambda f: spawned.append(f) or Worker(1))
    meetings._after_worker(folder, Worker(1))
    assert len(spawned) == 1, "a transient one is"
    assert "tried again later" not in shown[0] and shown[0].startswith("Couldn't write the notes for Quiet")


def test_the_worker_exits_4_when_nothing_was_recorded_and_1_when_it_may_work_later(tmp_path):
    for status, extra, code in (("recorded", {}, 4), ):
        folder = tmp_path / "m1"
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps({"title": "Empty", "status": status, **extra}))
        assert meetings._worker_main(["process", str(folder)]) == code, "no audio at all: permanent"
    folder = tmp_path / "m2"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Maybe", "status": "recorded"}))
    (folder / "you.wav").write_bytes(b"\0" * (44 + 64000))
    try:
        from mint.tools import meetings as m
    except ImportError:
        from mint import meetings as m
    m_orig = m._process_one
    m._process_one = lambda f: {"status": "failed", "error": "Gemini was busy", "folder": str(f)}
    try:
        assert meetings._worker_main(["process", str(folder)]) == 1
    finally:
        m._process_one = m_orig


def test_every_start_path_refuses_while_the_full_mint_records(monkeypatch, scratch):
    monkeypatch.setattr(meetings, "LITE", True)
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        lite_client.recording_here_path().write_text(json.dumps({"pid": holder.pid}))
        assert meetings.start("Sync") == "Mint is already recording this call"
        assert meetings.MINT_RECORDING == "Mint is already recording this call"
        rec = types.SimpleNamespace(start=lambda **k: meetings.start(), is_recording=lambda: False, phase=lambda: "",
                                    last_problem=lambda: {})
        service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True, watcher=None)
        service.run_start()
        assert service.problem[0] == "Mint is already recording this call"
        answer = lite_meetings.Service(meetings=meetings, prefs_get=lambda k: True, watcher=None).cmd_start({"title": "x"})
        assert answer["text"] == "Mint is already recording this call"
    finally:
        holder.kill()
        holder.wait()


def test_lite_writes_its_socket_path_and_the_ear_reads_it_and_fails_open_when_unreachable(scratch):
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    assert json.loads((scratch / "lite.pid").read_text())["sock"] == lite_client.sock_path()
    sup = (swift_dir() / "LiteSupervisor.swift").read_text()
    assert 'row["sock"]' in sup, "the path comes from lite.pid, not rebuilt by the Ear"
    assert "unreachable" in sup and "ENOENT" in sup and "ENAMETOOLONG" in sup
    look = sup.split("private func look()")[1]
    assert "case .noAnswer" in look or ".noAnswer" in look
    assert "kill(pid, SIGKILL)" in look.split(".noAnswer")[1]


class Hold:
    stopped = 0

    def stop(self):
        self.stopped += 1


class Hot:
    def __init__(self):
        self.registered = []

    def register(self, key, callback, on_release=None):
        self.registered.append(key)
        return True

    def clear(self):
        self.registered.clear()


def test_a_retry_that_raises_still_reschedules_and_a_failing_register_still_publishes(monkeypatch, scratch):
    class Taken(Hot):
        def register(self, key, callback, on_release=None):
            return False
    monkeypatch.setattr(dictation, "register", lambda k, hot=None, guard=None: Hold())
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    monkeypatch.setattr(prefs, "get", lambda key: {"dictate": "fn", "clipboard": "ctrl+option+v"} if key == "shortcuts" else None)
    timers = []
    monkeypatch.setattr(lite.threading, "Timer", lambda delay, fn: timers.append(fn) or types.SimpleNamespace(
        daemon=False, start=lambda: None, cancel=lambda: None))
    from PyObjCTools import AppHelper
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: fn())
    me = lite.Lite(hotkeys_on=False)
    me.hot = Taken()
    me.register()
    assert len(timers) == 1
    monkeypatch.setattr(me, "retry_keys", lambda: 1 / 0)
    timers.pop(0)()
    assert len(timers) == 1, "the retry raised: the next one is still scheduled"
    published = []
    monkeypatch.setattr(me, "publish_owns", lambda: published.append(1))
    monkeypatch.setattr(me, "register", lambda: 1 / 0)
    ran = []
    monkeypatch.setattr(AppHelper, "callAfter", lambda fn, *a: ran.append(fn))
    me._prefs_changed("shortcuts", {})
    ran[0]()
    assert published == [1]


def test_the_dictating_marker_is_written_once_per_state(monkeypatch, scratch):
    me = lite.Lite(hotkeys_on=False)
    writes = []
    path = lite_client.dictating_path()
    real = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: writes.append(self.name) or real(self, *a, **k))
    me._marker(True)
    me._marker(True)
    assert writes.count("lite.dictating") == 1
    me._marker(False)
    me._marker(False)
    assert not path.exists()


# --- audit round 4 -----------------------------------------------------------------------------------------------------------------

def _attempts(monkeypatch, codes, per_key=False):
    import urllib.error
    gemini_keys, gemini_rest = _rest()
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(gemini_keys, "_bench", {})

    def boom(request, timeout=None):
        model = request.full_url.split("/models/")[1].split(":")[0]
        code = codes[model]
        if code == "net":
            raise OSError("down")
        raise urllib.error.HTTPError("u", code, "x", {}, None)
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", boom)
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], list(codes))
    return caught.value.kind


def test_the_failure_kind_follows_what_the_user_can_do_about_it(monkeypatch):
    assert _attempts(monkeypatch, {"a": 403, "b": 429}) == "busy", "one refused, one busy: the working key is only busy"
    assert _attempts(monkeypatch, {"a": 429, "b": 403, "c": "net"}) == "busy"
    assert _attempts(monkeypatch, {"a": 403, "b": 401}) == "refused"
    assert _attempts(monkeypatch, {"a": 403, "b": "net"}) == "refused", "a refused key is the thing to fix, not the network"
    assert _attempts(monkeypatch, {"a": 404, "b": 403}) == "refused", "one model missing, the key refused: fix the key"
    assert _attempts(monkeypatch, {"a": 500, "b": 503}) == "other"
    assert _attempts(monkeypatch, {"a": "net", "b": 500}) == "network"


def test_a_safety_block_is_its_own_kind_with_its_own_words(monkeypatch):
    import io
    gemini_keys, gemini_rest = _rest()
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(gemini_keys, "_bench", {})

    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(gemini_rest.urllib.request, "urlopen", lambda *a, **k: Reply(
        json.dumps({"promptFeedback": {"blockReason": "SAFETY"}}).encode()))
    with pytest.raises(gemini_rest.GeminiError) as caught:
        gemini_rest.generate(["x"], ["m"])
    assert caught.value.kind == "blocked"
    assert dictation.gemini_reason(caught.value) == "Gemini wouldn't transcribe that"


def test_a_failed_marker_write_is_retried_and_a_long_dictation_keeps_it_fresh(monkeypatch, scratch):
    me = lite.Lite(hotkeys_on=False)
    real = Path.write_text
    boom = [True]

    def flaky(self, *a, **k):
        if boom[0]:
            raise OSError("disk full")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", flaky)
    me._marker(True)
    assert not lite_client.dictating_path().exists()
    boom[0] = False
    me._marker(True)
    assert lite_client.dictating_path().exists(), "the failed write did not count as written"
    # a long dictation: the level callback keeps the marker's age down, at most every 30 s, with no timer
    clock = [1000.0]
    monkeypatch.setattr(lite.time, "monotonic", lambda: clock[0])
    touched = []
    monkeypatch.setattr(lite.os, "utime", lambda path, *a: touched.append(str(path)))
    me._touched = 900.0
    me.touch_marker()
    me.touch_marker()
    assert len(touched) == 1
    clock[0] += 31
    me.touch_marker()
    assert len(touched) == 2
    me._marker(False)
    clock[0] += 99
    me.touch_marker()
    assert len(touched) == 2, "no marker, nothing to refresh"
    # a marker whose write failed when the dictation began is written by the level callback (not only at the next state)
    boom[0] = True
    me._marker(True)
    assert not lite_client.dictating_path().exists()
    boom[0] = False
    clock[0] += 31
    me.touch_marker()
    assert lite_client.dictating_path().exists(), "the long dictation got its marker after all"
    me._marker(False)
    clock[0] += 31
    me.touch_marker()
    assert not lite_client.dictating_path().exists(), "a frame after the end must not bring the marker back"
    import inspect
    assert "LEVEL_HOOK = self.touch_marker" in inspect.getsource(lite.Lite._load)


def test_a_marker_retry_never_brings_back_a_marker_a_stop_removed(monkeypatch):
    """The audio thread's retry and the stop meet: whichever runs second, after a stop no marker is left."""
    me = lite.Lite.__new__(lite.Lite)
    me.pid = os.getpid()
    monkeypatch.setattr(me, "update_activity", lambda: None, raising=False)
    me._marker(True)
    me._marker(False)
    me._marked = None                     # as if the start's write had failed: a retry is pending on the audio thread
    me._marker(True, retry=True)
    assert not lite_client.dictating_path().exists() and me._want_marker is False


def test_lite_hands_freed_memory_back_on_its_heartbeat_but_not_mid_dictation(monkeypatch):
    """After a start-up burst the allocator kept ~95 MB of freed pages (live: 110 MB footprint, 11 MB in use):
    the heartbeat gives them back, at most every TRIM_EVERY, never during a dictation or a recording."""
    me = lite.Lite.__new__(lite.Lite)
    busy = [False]
    monkeypatch.setattr(me, "activity_wanted", lambda: busy[0], raising=False)
    clock = [5000.0]
    monkeypatch.setattr(lite.time, "monotonic", lambda: clock[0])
    me._trimmed = 0.0
    assert me.trim() is True
    assert me.trim() is False, "not again within TRIM_EVERY"
    clock[0] += me.TRIM_EVERY + 1
    busy[0] = True
    assert me.trim() is False, "not while dictating or recording"
    busy[0] = False
    assert me.trim() is True
    import inspect
    assert "self.trim()" in inspect.getsource(lite.Lite.heartbeat)
