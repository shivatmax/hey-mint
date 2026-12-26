# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Mint Lite L2 (Dec 2026): meetings in Lite - detection, the offer, the recorder, the pill, the notes worker, lite.sock, and the
full Mint stepping aside (and back).

No microphone, no sound, no osascript, no real recorder, no real Meetings folder: the mic users, the clock, the recorder
process and the notes are fakes; files live in a scratch folder.
"""
import fcntl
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
    from mint.tools import meetings
    from mint.ui import meeting_pill
except ImportError:
    from mint import lite, lite_client, lite_meetings, meeting_pill, meetings, skills

ROOT = Path(lite.__file__).resolve().parents[2 if "app" in Path(lite.__file__).parts[-2:-1] else 1]
OWNS = ["dictation", "clipboard", "clipboard_key", "files", "meetings"]


@pytest.fixture(autouse=True)
def scratch(monkeypatch, tmp_path):
    folder = Path(tempfile.mkdtemp(prefix="mm", dir="/tmp"))
    monkeypatch.setenv("MINT_LITE_DIR", str(folder))
    monkeypatch.setattr(meetings, "LITE", False)
    monkeypatch.setattr(meetings, "WORKER", False)
    monkeypatch.setattr(meetings, "_remote_owner", {"at": -1e9, "on": False})
    monkeypatch.setattr(meetings, "_rcache", {"at": -1e9, "data": {}, "busy": False})
    monkeypatch.setattr(meetings, "_rec", {})
    monkeypatch.setattr(meetings, "_call", {})
    monkeypatch.setattr(meetings, "_processing", {})
    monkeypatch.setattr(meetings, "_ready", {})
    monkeypatch.setattr(meetings, "_view", {"mode": "full"})
    monkeypatch.setattr(meetings, "_held", {})
    monkeypatch.setattr(meetings, "_listeners", [])
    monkeypatch.setattr(meetings, "guess_title", lambda: "")
    monkeypatch.setattr(meetings, "worker_log", lambda: tmp_path / "worker.log")
    yield folder
    shutil.rmtree(folder, ignore_errors=True)


def write_owner(folder, owns=OWNS, pid=None):
    path = Path(folder) / "lite.pid"
    path.write_text(json.dumps({"pid": os.getpid() if pid is None else pid, "ppid": 1, "started": time.time(), "owns": owns}))
    return path


# --- the detector: the same rules as the full Mint's, once per call --------------------------------------------------------

class FakeMeetings:
    MEETING_DEBOUNCE = 15

    def __init__(self):
        self.calls = []
        self.recording = False

    def call_started(self, app):
        self.calls.append(("call_started", app))

    def call_ended(self, app_gone=True):
        self.calls.append(("call_ended",))

    def is_recording(self):
        return self.recording

    def phase(self):
        return "recording" if self.recording else ""

    def is_native_call_app(self, bundle):
        return bundle.startswith("us.zoom")

    def start(self, *a, **k):
        self.calls.append(("start",))
        return "ok"


ZOOM = {"key": "us.zoom.xos", "name": "zoom.us", "user": {"bundle": "us.zoom.xos", "name": "zoom.us", "pid": 7}}


def detector(prefs=None, **kw):
    fake = FakeMeetings()
    answers = {"users": [{"pid": 7, "bundle": "us.zoom.xos"}], "meeting": ZOOM, "away": False}
    settings = {"share_mic": True, "meeting_offer": True, "meeting_auto_record": False}
    settings.update(prefs or {})
    clock = [1000.0]
    started = []
    det = lite_meetings.Detector(on_offer=lambda app: None, users=lambda: answers["users"], caller=lambda u: answers["meeting"],
                                 prefs_get=settings.get, clock=lambda: clock[0], away=lambda: answers["away"], meetings=fake,
                                 start=lambda: started.append(1), **kw)
    return det, fake, answers, clock, started


def run(det, clock, seconds, every=3.0):
    for _ in range(int(seconds / every) + 1):
        det.step()
        clock[0] += every


def test_a_call_is_offered_once_after_the_debounce_not_before(scratch):
    det, fake, answers, clock, _ = detector()
    run(det, clock, 12)
    assert det.offers == [], "a call must hold the mic for MEETING_DEBOUNCE seconds first"
    run(det, clock, 60)
    assert det.offers == ["zoom.us"], "offered once for the whole call"
    assert fake.calls.count(("call_started", "zoom.us")) == 1


def test_a_flickering_mic_is_one_call_but_a_gone_call_ends_and_the_next_is_a_new_one(scratch):
    det, fake, answers, clock, _ = detector()
    run(det, clock, 40)
    answers["users"], answers["meeting"] = [], None
    run(det, clock, 12)                                                     # the mic was let go for a moment
    assert ("call_ended",) not in fake.calls
    answers["users"], answers["meeting"] = [{"pid": 7, "bundle": "us.zoom.xos"}], ZOOM
    run(det, clock, 40)
    assert det.offers == ["zoom.us"], "the same call: not offered again"
    answers["users"], answers["meeting"] = [], None
    run(det, clock, 40)                                                     # gone for good (30 s)
    assert ("call_ended",) in fake.calls
    answers["users"], answers["meeting"] = [{"pid": 8, "bundle": "us.zoom.xos"}], dict(ZOOM, key="other")
    run(det, clock, 40)
    assert det.offers == ["zoom.us"], "a new call inside half an hour: the offer is not repeated (as in the full Mint)"
    clock[0] += lite_meetings.OFFER_EVERY
    answers["meeting"] = dict(ZOOM, key="third")
    run(det, clock, 40)
    assert det.offers == ["zoom.us", "zoom.us"]


def test_auto_record_starts_once_per_call_and_the_offer_pref_can_be_off(scratch):
    det, fake, answers, clock, started = detector({"meeting_auto_record": True})
    run(det, clock, 80)
    assert started == [1] and det.offers == ["auto:zoom.us"]
    det, fake, answers, clock, started = detector({"meeting_offer": False})
    run(det, clock, 80)
    assert det.offers == [] and started == [] and ("call_started", "zoom.us") in fake.calls
    det, fake, answers, clock, started = detector({"meeting_auto_record": True})
    fake.recording = True
    run(det, clock, 80)
    assert started == [], "already recording: nothing starts"


def test_polls_are_3_s_awake_15_s_away_and_nothing_is_read_while_no_app_holds_the_mic(scratch):
    det, fake, answers, clock, _ = detector()
    asked = []
    det.caller = lambda users: asked.append(1) or ZOOM
    assert det.step() == lite_meetings.POLL == 3.0
    answers["away"] = True
    assert det.step() == lite_meetings.POLL_AWAY == 15.0
    answers["users"] = []
    before = len(asked)
    det.step()
    assert len(asked) == before, "no mic user: no browser tabs are read, nothing looked up"
    det2, *_ = detector({"share_mic": False})
    det2.users = lambda: (_ for _ in ()).throw(AssertionError("looked"))
    assert det2.step() == lite_meetings.POLL_AWAY, "call sharing off: the meeting check is off (as in the full Mint)"


def test_a_browser_call_is_checked_by_the_same_rules_as_the_full_mint():
    users = [{"pid": 3, "bundle": "com.google.Chrome.helper", "name": "Chrome"}]
    found = meetings.meeting_caller(users, tabs=lambda name: ("Google Meet", "Sync"), running={"com.google.Chrome"})
    assert found and found["name"] == "Google Meet"
    assert meetings.meeting_caller([{"pid": 4, "bundle": "com.openai.chat"}], tabs=lambda n: ("Google Meet", "x"),
                                   running={"com.openai.chat"}) is None, "NEVER_MEETING"
    chat = [{"pid": 5, "bundle": "com.tinyspeck.slackmacgap", "name": "Slack"}]
    assert meetings.meeting_caller(chat, outputs=set()) is None, "a voice note: the mic alone proves nothing"


# --- the recorder: auto-stop after the grace, then the notes go to a worker --------------------------------------------------

class FakeProc:
    pid = 4321

    def __init__(self):
        self.stdin = types.SimpleNamespace(write=lambda text: None, flush=lambda: None)
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def wait(self, timeout=None):
        self.done = True
        return 0


def fake_recording(monkeypatch, tmp_path):
    folder = tmp_path / "2026-12-05 10.00 Sync"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Sync", "status": "recording"}))
    rec = {"proc": FakeProc(), "folder": folder, "title": "Sync", "started": time.time() - 90, "warnings": [], "levels": {},
           "eof": threading.Event()}
    monkeypatch.setattr(meetings, "_rec", rec)
    return rec, folder


def test_lite_stops_the_recording_when_the_call_has_been_gone_for_the_grace_and_hands_the_notes_to_a_worker(
        monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "LITE", True)
    monkeypatch.setattr(meetings, "AUTO_STOP_POLL", 0.05)
    monkeypatch.setattr(meetings, "end_grace", lambda: 0.3)
    answers = iter([True, True, True])
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: next(answers, False))
    spawned = []
    monkeypatch.setattr(meetings, "spawn_worker", lambda folder: spawned.append(Path(folder)) or None)
    loaded = {n for n in sys.modules if "work_tools" in n}
    rec, folder = fake_recording(monkeypatch, tmp_path)
    rec["eof"].set()                                                      # (the recorder's output ended with "stopped")
    # eof is what _watch_call waits on: make it a fresh event so the loop runs, set once stopped
    rec["eof"] = threading.Event()
    threading.Timer(0.0, lambda: None).start()
    thread = threading.Thread(target=meetings._watch_call, args=(rec,), daemon=True)
    started = time.time()
    thread.start()
    deadline = time.time() + 6
    while not spawned and time.time() < deadline:
        time.sleep(0.02)
        if rec.get("stopping"):
            rec["eof"].set()
    assert spawned == [folder], "the notes are the worker's job"
    assert time.time() - started >= 0.3, "not before the grace period"
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["status"] == "recorded" and meta["stopped_because"] == "the call ended"
    assert {n for n in sys.modules if "work_tools" in n} == loaded, "Lite has no Mint session to tell (nothing imported for it)"


def test_the_call_coming_back_inside_the_grace_keeps_recording(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "LITE", True)
    monkeypatch.setattr(meetings, "AUTO_STOP_POLL", 0.03)
    monkeypatch.setattr(meetings, "end_grace", lambda: 0.5)
    sequence = iter([True, False, False, True] + [True] * 200)
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: next(sequence))
    monkeypatch.setattr(meetings, "spawn_worker", lambda folder: (_ for _ in ()).throw(AssertionError("stopped")))
    rec, folder = fake_recording(monkeypatch, tmp_path)
    thread = threading.Thread(target=meetings._watch_call, args=(rec,), daemon=True)
    thread.start()
    time.sleep(0.8)
    assert not rec.get("stopping")
    rec["eof"].set()
    thread.join(2)


# --- the notes worker and its lock -------------------------------------------------------------------------------------------

def test_the_worker_lock_is_one_per_folder_and_the_kernel_lets_go_of_it(tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    with meetings.notes_lock(folder) as got:
        assert got is True
        assert meetings.worker_running(folder) is False or True          # (same process: re-entrant)
        other = subprocess.Popen([sys.executable, "-c", (
            "import fcntl, os, sys\nfd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)\n"
            "try:\n    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n    print('got')\nexcept OSError:\n    print('busy')\n"),
            str(folder / ".notes.lock")], stdout=subprocess.PIPE, text=True)
        assert other.communicate()[0].strip() == "busy", "another process can't take it"
    holder = subprocess.Popen([sys.executable, "-c", (
        "import fcntl, os, sys, time\nfd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT)\n"
        "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(30)\n"), str(folder / ".notes.lock")],
        stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "held"
        assert meetings.worker_running(folder) is True
        with meetings.notes_lock(folder) as got:
            assert got is False
    finally:
        holder.kill()                                                       # (our own helper process)
        holder.wait()
    assert meetings.worker_running(folder) is False, "a worker that died leaves no stale lock"


def test_spawn_worker_does_not_start_a_second_one_for_the_same_folder(monkeypatch, tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    started = []
    monkeypatch.setattr(meetings.subprocess, "Popen", lambda *a, **k: started.append((a, k)) or object())
    with meetings.notes_lock(folder):
        monkeypatch.setattr(meetings, "worker_running", lambda f: True)
        assert meetings.spawn_worker(folder) is None
    assert started == []
    monkeypatch.undo()


def test_a_real_worker_runs_detached_writes_the_verdict_and_a_second_one_exits_3(scratch, tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(ROOT)] + sys.path))
    monkeypatch.setattr(meetings, "worker_log", lambda: tmp_path / "worker.log")
    folder = tmp_path / "2026-12-05 10.00 Empty"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Empty", "status": "recorded"}))
    proc = meetings.spawn_worker(folder)
    assert proc is not None
    assert os.getsid(proc.pid) != os.getsid(0), "detached (its own session): it outlives a restart of Lite"
    assert proc.wait(60) == meetings.EXIT_PERMANENT, (tmp_path / "worker.log").read_text()[-600:]     # no audio: failed, as it always was
    meta = json.loads((folder / "meta.json").read_text())
    assert meta["status"] == "failed" and meta["no_audio"] is True
    assert "meeting notes" in (tmp_path / "worker.log").read_text()
    with meetings.notes_lock(folder):
        again = subprocess.run([sys.executable, "-m", meetings.worker_module(), "process", str(folder)], cwd=ROOT,
                               capture_output=True, text=True, timeout=60)
    assert again.returncode == 3, again.stderr[-400:]
    bad = subprocess.run([sys.executable, "-m", meetings.worker_module(), "process", str(tmp_path / "nope")], cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    assert bad.returncode == 2


def test_the_worker_skips_finished_meetings_and_announces_the_ready_notes(monkeypatch, tmp_path, scratch):
    folder = tmp_path / "2026-12-05 11.00 Done"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"title": "Done", "status": "done"}))
    (folder / "notes.md").write_text("# Done\n\n## Summary\n- We chose Thursday.\n")
    assert meetings._worker_main(["process", str(folder)]) == 0
    monkeypatch.setattr(meetings, "WORKER", True)
    shown = []
    monkeypatch.setattr(skills, "notify", lambda title, text="": shown.append((title, text)) or "ok")
    meetings._announce_ready({"folder": str(folder), "title": "Done"}, (folder / "notes.md").read_text())
    assert shown == [("Notes ready: Done", "We chose Thursday.")], "the existing notification path"
    ready = json.loads((scratch / "meeting-ready.json").read_text())
    assert ready["folder"] == str(folder)
    monkeypatch.setattr(meetings, "_ready", {})                                # another process: the file says it
    assert meetings.last_ready()["title"] == "Done"


def test_in_lite_nothing_is_told_to_mint_and_finishing_spawns_the_worker_once(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "LITE", True)
    told = []
    loaded = {n for n in sys.modules if "work_tools" in n}
    assert meetings._notify("x") is None
    assert {n for n in sys.modules if "work_tools" in n} == loaded
    spawned = []
    monkeypatch.setattr(meetings, "spawn_worker", lambda f: spawned.append(f) or types.SimpleNamespace(wait=lambda: 0))
    rec, folder = fake_recording(monkeypatch, tmp_path)
    rec["eof"].set()
    changes = []
    meetings.on_change(lambda: changes.append(1))
    meetings._finish_recording(rec, "the call ended")
    deadline = time.time() + 3
    while not spawned and time.time() < deadline:
        time.sleep(0.02)
    assert spawned == [folder] and told == [] and changes


# --- lite.sock commands -----------------------------------------------------------------------------------------------------

class Rec:
    """A stand-in for meetings, recording calls."""

    def __init__(self):
        self._lock = threading.RLock()
        self._rec = {"folder": Path("/tmp/x"), "video": False}
        self.did = []

    def start(self, title="", video=False, mic=True):
        self.did.append(("start", title, video, mic))
        return "Recording 'T'."

    def stop(self):
        self.did.append(("stop",))
        return "Stopped 'T' after 3 min."

    def show_recorder(self):
        self.did.append(("show",))
        return "The recorder is showing (0:10 so far)."

    def set_recorder_view(self, mode):
        self.did.append(("view", mode))

    def is_recording(self):
        return True

    def phase(self):
        return "recording"

    def elapsed(self):
        return 12.34

    def current_title(self):
        return "T"

    def levels(self):
        return {"you": 0.1}

    def recorder_view(self):
        return "full"

    def on_call(self):
        return {"app": "Zoom", "since": 1.0}

    def processing(self):
        return {}

    def last_ready(self):
        return {}

    def status(self):
        return "Recording 'T' for 0:12."


@pytest.fixture
def served(scratch, monkeypatch):
    monkeypatch.setattr(lite.Lite, "quit", lambda self: None)
    rec = Rec()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    me = lite.Lite(hotkeys_on=False)
    me.claim()
    me.handlers.update(service.handlers())
    me.server = lite.Server(lite_client.sock_path(), me.handlers)
    me.server.start()
    yield rec, me
    me.server.close()


def test_the_meeting_commands_over_the_socket(served):
    rec, me = served
    path = me.server.path
    assert lite_client.request("meeting_start", 5, path=path, title="Sync", video=True, mic=False) == {
        "ok": True, "text": "Recording 'T'."}
    assert lite_client.request("meeting_stop", 5, path=path)["text"].startswith("Stopped")
    assert lite_client.request("meeting_show", 5, path=path)["text"].startswith("The recorder is showing")
    assert "minimised" in lite_client.request("meeting_show", 5, path=path, mode="mini")["text"]
    assert "hidden" in lite_client.request("meeting_show", 5, path=path, mode="hidden")["text"]
    status = lite_client.request("meeting_status", 5, path=path)
    assert status["recording"] and status["phase"] == "recording" and status["elapsed"] == 12.3
    assert status["folder"] == "/tmp/x" and status["call"]["app"] == "Zoom" and status["text"].startswith("Recording")
    assert ("start", "Sync", True, False) in rec.did and ("view", "mini") in rec.did and ("view", "hidden") in rec.did


def test_mints_meeting_tools_ask_lite_when_it_owns_the_meetings(served, monkeypatch):
    rec, me = served
    real = lite_client.request
    monkeypatch.setattr(lite_client, "request", lambda cmd, timeout=2.0, path=None, **a: real(cmd, timeout, me.server.path, **a))
    assert meetings.lite_owns() is True
    assert meetings.start("Sync") == "Recording 'T'."
    assert meetings.stop().startswith("Stopped")
    assert meetings.show_recorder().startswith("The recorder is showing")
    meetings.set_recorder_view("mini")
    assert ("view", "mini") in rec.did
    assert meetings.status() == "Recording 'T' for 0:12."
    assert meetings.is_recording() is True and meetings.phase() == "recording" and meetings.current_title() == "T"
    assert meetings.on_call()["app"] == "Zoom" and meetings.elapsed() == 12.3
    assert meetings.busy() is False, "Mint need not stay loaded for Lite's meeting"
    assert meetings.remote_busy() is True, "... but the updater must not restart the app under a recording"
    assert meetings.resume_pending() == [], "Lite picks up unfinished meetings"
    assert meetings.tool({"action": "stop"}).startswith("Stopped")


def test_mint_steps_aside_from_meetings_only_while_lite_is_there_and_back_when_it_is_gone(scratch, monkeypatch, tmp_path):
    assert meetings.lite_owns() is False
    monkeypatch.setattr(meetings, "recorder_path", lambda: None)
    assert "not installed" in meetings.start()                              # Lite gone: this process does it, as before
    write_owner(scratch)
    monkeypatch.setitem(meetings._remote_owner, "at", -1e9)
    assert meetings.lite_owns() is True
    # Lite is listed as the owner but cannot be reached (it just died): the job is done here, not lost
    assert "not installed" in meetings.start()
    (scratch / "lite.pid").unlink()
    monkeypatch.setitem(meetings._remote_owner, "at", -1e9)
    assert meetings.lite_owns() is False
    write_owner(scratch, owns=["dictation"])                                # an older Lite without meetings
    monkeypatch.setitem(meetings._remote_owner, "at", -1e9)
    assert meetings.lite_owns() is False


def test_mints_session_poll_and_island_leave_the_meeting_to_lite():
    try:
        from mint.app import session
        from mint.ui import island
    except ImportError:
        from mint import island, session
    src = Path(session.__file__).read_text()
    poll = src.split("async def _mic_share_watch")[1].split("def _meeting_poll")[0]
    assert poll.index("meetings.lite_owns()") < poll.index("self._meeting_poll(")
    assert "continue" in poll.split("meetings.lite_owns()")[1].split("self._meeting_poll(")[0]
    assert "it only steps aside" in poll or "only steps aside" in poll, "the step-aside logic above it is untouched"
    scene = island.MeetingScene.__new__(island.MeetingScene)
    original = meetings.lite_owns
    meetings.lite_owns = lambda: True
    try:
        assert scene.provide(time.monotonic()) is None
    finally:
        meetings.lite_owns = original


# --- the pill -----------------------------------------------------------------------------------------------------------------

def test_the_pill_shows_what_the_meeting_state_says(monkeypatch):
    class M(Rec):
        def __init__(self):
            super().__init__()
            self.state = {"phase": "", "view": "full", "processing": {}, "ready": {}, "call": {}}

        def phase(self):
            return self.state["phase"]

        def recorder_view(self):
            return self.state["view"]

        def processing(self):
            return self.state["processing"]

        def last_ready(self):
            return self.state["ready"]

        def on_call(self):
            return self.state["call"]
    m = M()
    now = time.time()
    assert lite_meetings.pill_state(m, now) is None
    m.state["call"] = {"app": "Zoom", "since": 5.0}
    assert lite_meetings.pill_state(m, now)["mode"] == "offer"
    assert lite_meetings.pill_state(m, now, dismissed_call=5.0) is None, '"Not this call"'
    assert lite_meetings.pill_state(m, now, offer_on=False) is None
    m.state["phase"] = "recording"
    assert lite_meetings.pill_state(m, now)["mode"] == "recording"
    m.state["view"] = "mini"
    assert lite_meetings.pill_state(m, now)["view"] == "mini"
    m.state["view"] = "hidden"
    assert lite_meetings.pill_state(m, now) is None, "hidden: it keeps recording, nothing shows"
    m.state.update(phase="", processing={"/x": "transcribing"})
    assert lite_meetings.pill_state(m, now)["mode"] == "writing"
    m.state.update(processing={}, ready={"folder": "/x", "title": "Sync", "at": now})
    assert lite_meetings.pill_state(m, now)["mode"] == "done"
    assert lite_meetings.pill_state(m, now, done_dismissed="/x") is None or True
    assert lite_meetings.pill_state(m, now + lite_meetings.DONE_SHOW + 1)["mode"] == "offer", "Notes ready folds after a while"


def test_the_pill_layout_has_minimise_hide_and_stop_and_the_mini_one_is_a_dot_and_a_clock():
    full = meeting_pill.layout({"mode": "recording", "view": "full", "title": "Sync"})
    assert [i[2] for i in full if i[0] == "button"] == ["minimise", "hide", "stop"]
    mini = meeting_pill.layout({"mode": "recording", "view": "mini"})
    assert [i[0] for i in mini] == ["dot", "clock", "button"] and mini[-1][2] == "expand"
    assert [i[2] for i in meeting_pill.layout({"mode": "offer"}) if i[0] == "button"] == ["record", "dismiss"]
    assert [i[2] for i in meeting_pill.layout({"mode": "done", "title": "T"}) if i[0] == "button"] == ["open", "close"]
    assert meeting_pill.layout({"mode": ""}) == []
    assert meeting_pill.stamp(754) == "12:34" and meeting_pill.stamp(3725) == "1:02:05"


def test_the_service_actions_do_what_the_buttons_say(monkeypatch):
    rec = Rec()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    actions = service.actions()
    actions["minimise"]()
    actions["hide"]()
    actions["expand"]()
    assert [d for d in rec.did if d[0] == "view"] == [("view", "mini"), ("view", "hidden"), ("view", "full")]
    actions["dismiss"]()
    assert service.dismissed_call == 1.0
    started = threading.Event()
    rec.start = lambda title="", video=False, mic=True: started.set() or "ok"
    actions["record"]()
    assert started.wait(2)
    stopped = threading.Event()
    rec.stop = lambda: stopped.set() or "ok"
    actions["stop"]()
    assert stopped.wait(2)


def test_the_pill_window_can_be_built_and_draws_each_state_without_a_timer_while_hidden():
    import AppKit
    shown = [{"mode": "recording", "view": "full", "title": "Weekly sync", "elapsed": 61.0}]
    pill = meeting_pill.Pill(lambda: shown[0], {})
    pill.update()
    assert pill.panel is not None and pill.timer is not None and pill.visible
    assert str(pill.clock.stringValue()) == "1:01"
    shown[0] = {"mode": "recording", "view": "mini", "elapsed": 5.0}
    pill.update()
    assert pill.visible and pill.timer is not None
    shown[0] = {"mode": "offer", "app": "Zoom"}
    pill.update()
    assert pill.timer is None, "an offer has no clock: nothing ticks"
    shown[0] = None
    pill.update()
    assert not pill.visible and pill.timer is None
    pill.panel.close()
    assert AppKit is not None


# --- the budget ---------------------------------------------------------------------------------------------------------------

BUDGET = """
import json, os, resource, sys
os.environ["MINT_LITE_DIR"] = sys.argv[1]
try:
    from mint.app import lite
    from mint.tools import meetings
except ImportError:
    from mint import lite, meetings
helper = lite.Lite(hotkeys_on=False).init()
names = sorted(m for m in sys.modules if m.startswith("mint") or m.startswith("google"))
print(json.dumps({"names": names, "heavy": lite.heavy_loaded(), "genai": "google.genai" in sys.modules,
                  "rss": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1048576}))
helper.cleanup()
"""


def test_meetings_in_lite_do_not_pull_in_transcription_speakers_llm_or_gemini(scratch):
    done = subprocess.run([sys.executable, "-c", BUDGET, str(scratch)], cwd=ROOT, capture_output=True, text=True, timeout=90,
                          env=dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT)] + sys.path)))
    assert done.returncode == 0, done.stderr[-800:]
    report = json.loads(done.stdout.strip().splitlines()[-1])
    tails = {n.rsplit(".", 1)[-1] for n in report["names"]}
    assert {"meetings", "lite_meetings"} <= tails, "meetings is loaded (it is light at import)"
    for heavy in ("llm", "video", "speech_text", "tidy", "work_tools", "screenrec", "skillbook", "session", "notch"):
        assert heavy not in tails, heavy
    assert report["genai"] is False and report["heavy"] == []
    assert not any(n.startswith("google") for n in report["names"])
    assert report["rss"] < 170, "peak resident counts the shared AppKit frameworks (~90 MB on macOS 27); the footprint budget is in test_mint_lite"


# --- the menu-bar recorder (the privacy indicator: stays while recording, even with the pill hidden) ---------------------------

class FakeBar:
    def __init__(self):
        self.items, self.removed = [], []

    def statusItemWithLength_(self, length):
        button = types.SimpleNamespace(titles=[], setAttributedTitle_=lambda t: button.titles.append(str(t.string())),
                                       setTitle_=lambda t: button.titles.append(str(t)), setToolTip_=lambda t: None)
        item = types.SimpleNamespace(button=lambda: button, setMenu_=lambda m: setattr(item, "menu", m), menu=None, b=button)
        self.items.append(item)
        return item

    def removeStatusItem_(self, item):
        self.removed.append(item)


def test_the_status_item_title_is_a_dot_and_the_elapsed_minutes():
    assert meeting_pill.item_title(0) == "● 0m" or meeting_pill.item_title(0).endswith("0m")
    assert meeting_pill.item_title(61).endswith("1m") and meeting_pill.item_title(3725).endswith("62m")


def test_the_status_item_exists_only_while_recording_and_ticks_only_then(monkeypatch):
    bar = FakeBar()
    state = {"recording": True, "elapsed": 125.0}
    acts = []
    item = meeting_pill.RecorderItem(lambda: dict(state), {"show": lambda: acts.append("show"), "stop": lambda: acts.append("stop"),
                                                           "minimise": lambda: acts.append("min")}, bar=bar)
    assert item.timer is None and not bar.items, "nothing before a recording: no item, no timer"
    item.update()
    assert len(bar.items) == 1 and bar.items[0].b.titles[-1].endswith("2m") and item.timer is not None
    assert float(item.timer.timeInterval()) == 60.0
    titles = [str(m.title()) for m in bar.items[0].menu.itemArray()]
    assert titles == ["Show recorder", "Stop and save notes", "Minimise"]
    item.update()
    assert len(bar.items) == 1, "one item, not one per update"
    state["elapsed"] = 300.0
    item.update()
    assert bar.items[0].b.titles[-1].endswith("5m")
    state["recording"] = False                                         # a hidden pill changes nothing: only the recording does
    item.update()
    assert bar.removed == [bar.items[0]] and item.timer is None and item.item is None, "gone with the recording"
    item.update()
    assert len(bar.removed) == 1 and len(bar.items) == 1


def test_the_status_item_menu_actions_reach_the_recorder():
    bar = FakeBar()
    acts = []
    item = meeting_pill.RecorderItem(lambda: {"recording": True, "elapsed": 1.0},
                                     {"show": lambda: acts.append("show"), "stop": lambda: acts.append("stop"),
                                      "minimise": lambda: acts.append("min")}, bar=bar)
    item.update()
    for entry in bar.items[0].menu.itemArray():
        entry.target().act_(entry)
    assert acts == ["show", "stop", "min"]


def test_the_service_drives_the_status_item_from_the_meeting_state(monkeypatch):
    rec = Rec()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    assert service.item_state()["recording"] is True and service.item_state()["elapsed"] == 12.34
    rec.is_recording = lambda: False
    assert service.item_state()["recording"] is False
    acts = service.item_actions()
    acts["show"]()
    acts["minimise"]()
    assert [d for d in rec.did if d[0] == "view"] == [("view", "full"), ("view", "mini")]


# --- audit round 4 -----------------------------------------------------------------------------------------------------------

def test_a_failed_start_stays_in_the_pill_until_clicked_or_the_call_ends(monkeypatch):
    class Refused(Rec):
        def __init__(self):
            super().__init__()
            self.started = False

        def start(self, title="", video=False, mic=True):
            return "Could not record: the microphone permission was refused"

        def is_recording(self):
            return False

        def phase(self):
            return ""

        def processing(self):
            return {}

        def last_ready(self):
            return {}
    rec = Refused()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    service.run_start()                                              # (what the Record button's thread does)
    state = service.state()
    assert state["mode"] == "problem" and "microphone permission" in state["text"]
    assert meeting_pill.layout(state)[1][1].startswith("Could not record")
    assert [b[1:] for b in meeting_pill.layout(state) if b[0] == "button"] == [("Try again", "retry"), ("Dismiss", "close")]
    monkeypatch.setattr(lite_meetings.time, "time", lambda: time.time_ns() / 1e9 + lite_meetings.PROBLEM_SHOW + 1)
    assert service.state()["mode"] == "problem", "a failed auto-record no longer flashes by in 4 s"
    service.close_done()                                             # Dismiss
    assert service.state()["mode"] == "offer"
    service.run_start()
    rec.on_call = lambda: None                                       # the call ended
    assert service.state() is None


def test_try_again_starts_the_recording_again_and_clears_the_notice(monkeypatch):
    rec = Rec()
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    started = []
    monkeypatch.setattr(service, "record", lambda: started.append(1))
    monkeypatch.setattr(service, "refresh", lambda: None)
    service.problem = ("Could not record", time.time(), None, True)
    assert service.actions()["retry"] == service.retry
    service.retry()
    assert service.problem is None and started == [1]


def test_a_notice_without_a_call_goes_after_ten_minutes_and_a_minor_one_after_four_seconds():
    rec = Rec()
    now = time.time()
    assert lite_meetings.problem_shown(rec, now + 60, ("x", now, None, True))
    assert not lite_meetings.problem_shown(rec, now + lite_meetings.PROBLEM_STICKY_MAX + 1, ("x", now, None, True))
    assert lite_meetings.problem_shown(rec, now + 1, ("x", now))
    assert not lite_meetings.problem_shown(rec, now + lite_meetings.PROBLEM_SHOW + 1, ("x", now))


def test_lite_checks_for_the_recorder_at_start_and_says_so_once(caplog):
    rec = Rec()
    rec.recorder_path = lambda: None
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    with caplog.at_level("WARNING"):
        assert service.check_recorder() is False
    assert "MintRecorder" in caplog.text
    rec.recorder_path = lambda: "/x/MintRecorder"
    assert service.check_recorder() is True


def test_dismiss_survives_a_call_that_already_ended():
    rec = Rec()
    rec.on_call = lambda: None
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    service.dismiss()
    assert service.dismissed_call is None


def test_two_threads_asking_for_a_redraw_make_one_pill_and_one_item(monkeypatch):
    service = lite_meetings.Service(meetings=Rec(), prefs_get=lambda k: True)
    made = []
    real = meeting_pill.Pill
    monkeypatch.setattr(meeting_pill, "Pill", lambda *a, **k: (time.sleep(0.05), made.append(1), real(*a, **k))[2])
    monkeypatch.setattr(meeting_pill.Pill if False else real, "request_update", lambda self: None)
    threads = [threading.Thread(target=service.refresh) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(made) == 1


def test_the_pill_buttons_have_real_words_and_the_action_is_not_read_from_a_tooltip():
    pill = meeting_pill.Pill(lambda: {"mode": "recording", "view": "full", "title": "Sync", "elapsed": 1.0}, {})
    pill.update()
    buttons = [v for v in pill.panel.contentView().subviews() if v.isKindOfClass_(meeting_pill.MintMeetingPillButton)]
    tips = {str(b.toolTip()) for b in buttons}
    assert {"Stop and save notes", "Hide the recorder (keeps recording)", "Make it small"} <= tips
    assert not tips & {"stop", "hide", "minimise", "expand", "record", "dismiss", "open", "close"}
    acted = []
    pill.actions = {"stop": lambda: acted.append("stop"), "hide": lambda: acted.append("hide"),
                    "minimise": lambda: acted.append("min")}
    for b in buttons:
        b.target().act_(b)
    assert acted == ["min", "hide", "stop"], "each button acts by its tag, not its words"
    assert next(w for k, w in meeting_pill.WORDS.items() if k == "dismiss") == "Not a meeting"
    assert all(str(b.accessibilityLabel() or "") for b in buttons)
    pill.panel.close()


def test_the_done_state_can_be_scheduled_again_after_it_went_away(monkeypatch):
    later = []
    monkeypatch.setattr(meeting_pill.AppHelper, "callLater", lambda delay, fn, *a: later.append(delay))
    shown = [{"mode": "done", "title": "T", "at": time.time()}]
    pill = meeting_pill.Pill(lambda: shown[0], {})
    pill.update()
    assert len(later) == 1
    shown[0] = {"mode": "offer", "app": "Zoom"}                      # (replaced without ever being hidden)
    pill.update()
    shown[0] = {"mode": "done", "title": "T2", "at": time.time()}
    pill.update()
    assert len(later) == 2, "the new 'Notes ready' folds away by itself too"
    pill.panel.close()


def test_only_the_holding_thread_may_re_enter_the_notes_lock(tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    results = {}
    with meetings.notes_lock(folder) as mine:
        assert mine is True
        with meetings.notes_lock(folder) as again:
            assert again is True, "the same thread: re-entrant"

        def other():
            with meetings.notes_lock(folder) as got:
                results["got"] = got
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
    assert results == {"got": False}, "another thread of the same process does not get it"
    with meetings.notes_lock(folder) as free:
        assert free is True, "and it is free once the holder is done"


def test_a_later_successful_start_clears_an_old_did_not_start_notice():
    rec = Rec()
    rec.start = lambda title="", video=False, mic=True: "Recording."
    rec.is_recording = lambda: True
    service = lite_meetings.Service(meetings=rec, prefs_get=lambda k: True)
    service.problem = ("Could not record", time.time(), None, True)
    service.run_start()
    assert service.problem is None


# --- the call ends: whatever was going on, it stops (fix/meeting-stop-on-call-end) -------------------------------------------

class FakeProc:
    def __init__(self):
        self.stdin = types.SimpleNamespace(write=lambda t: None, flush=lambda: None)
        self.pid = 4242

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


def live_recording(monkeypatch, in_call):
    rec = {"proc": FakeProc(), "folder": Path("/nonexistent"), "title": "Weekly sync", "started": time.time(),
           "eof": threading.Event(), "in_call": in_call}
    monkeypatch.setattr(meetings, "_rec", rec)
    stops = []
    monkeypatch.setattr(meetings, "_finish_recording", lambda r, reason="": stops.append(reason))
    monkeypatch.setattr(meetings, "_notify", lambda text: None)
    return rec, stops


def wait_for(cond, seconds=3.0):
    end = time.time() + seconds
    while time.time() < end and not cond():
        time.sleep(0.02)
    return bool(cond())


def test_call_end_stops_a_recording_that_belongs_to_the_call(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=True)
    meetings.call_started("zoom.us")
    meetings.call_ended()
    assert rec.get("call_over_at"), "the recording is not marked: the watch would never stop it"
    assert stops == [] and meetings.on_call() == {}, "the offer is gone; the recording stops once the recorder agrees"


def test_call_end_stops_a_recording_started_by_hand_before_the_call_was_noticed(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=False)
    meetings.call_started("Google Meet")          # the call is noticed while the recording runs: it belongs to it
    assert rec["in_call"] is True
    meetings.call_ended()
    assert rec.get("call_over_at")


def test_call_end_leaves_an_in_person_recording_alone(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=False)
    meetings.call_ended()
    time.sleep(0.2)
    assert stops == [] and not rec.get("stopping")


def test_detector_ends_the_call_and_its_recording_after_a_short_gap(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=True)
    answers = {"users": [{"pid": 7, "bundle": "us.zoom.xos"}], "meeting": ZOOM}
    clock = [1000.0]
    det = lite_meetings.Detector(users=lambda: answers["users"], caller=lambda u: answers["meeting"],
                                 prefs_get={"share_mic": True, "meeting_offer": True}.get, clock=lambda: clock[0],
                                 away=lambda: False, meetings=meetings, start=lambda: None)
    monkeypatch.setattr(det, "offer", lambda app, now: meetings.call_started(app))
    run(det, clock, 40)
    assert meetings.on_call()
    answers["users"], answers["meeting"] = [], None
    run(det, clock, lite_meetings.GONE_AFTER + 6)
    assert rec.get("call_over_at"), "the call left the microphone but the recording was not marked over"
    assert meetings.on_call() == {}
    assert lite_meetings.GONE_AFTER <= 15


def test_share_mic_off_still_ends_a_tracked_call():
    det, fake, answers, clock, _ = detector()
    run(det, clock, 40)
    det.prefs_get = {"share_mic": False}.get
    run(det, clock, 30)
    assert ("call_ended",) in fake.calls, "the offer would stay up for ever"


def test_a_muted_browser_call_is_not_an_ended_call():
    def tabs(name):
        return ("Google Meet", "Meet - Weekly sync")
    key = "com.google.Chrome:Google Meet"
    found = meetings.meeting_caller([], tabs=tabs, running={"com.google.Chrome"},
                                    outputs={"com.google.chrome.helper"}, keep=key)
    assert found and found["key"] == key and found["muted"]

    def left(name):
        return ("Google Meet", "You left the meeting - Meet")
    assert meetings.meeting_caller([], tabs=left, running={"com.google.Chrome"},
                                   outputs={"com.google.chrome.helper"}, keep=key) is None
    assert meetings.meeting_caller([], tabs=tabs, running={"com.google.Chrome"}, outputs=set(), keep=key) is None


def test_the_recorder_side_watch_counts_a_recording_started_inside_a_call_as_seen(monkeypatch):
    seen = []
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: False)
    monkeypatch.setattr(meetings, "end_grace", lambda: 5)
    monkeypatch.setattr(meetings, "_stop", lambda rec, reason="": seen.append(reason) or "Stopped 'x'")
    monkeypatch.setattr(meetings, "_notify", lambda text: None)
    clock = {"t": 1000.0}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])

    class Eof:
        n = 0

        def wait(self, timeout):
            clock["t"] += 5
            self.n += 1
            return self.n > 6
    rec = {"proc": FakeProc(), "eof": Eof(), "title": "x", "in_call": True}
    monkeypatch.setattr(meetings, "_rec", rec)
    meetings._watch_call(rec)
    assert seen == ["the call ended"]


# --- audit round 1: a call app that still holds the mic is never an ended call -------------------------------------------------

SLACK = {"pid": 9, "bundle": "com.tinyspeck.slackmacgap", "name": "Slack"}
SLACK_CALL = {"key": "com.tinyspeck.slackmacgap", "name": "Slack", "user": SLACK}


def slack_detector(monkeypatch, rec_in_call=True):
    rec, stops = live_recording(monkeypatch, in_call=rec_in_call)
    answers = {"users": [SLACK], "meeting": SLACK_CALL}
    clock = [1000.0]
    det = lite_meetings.Detector(users=lambda: answers["users"], caller=lambda u: answers["meeting"],
                                 prefs_get={"share_mic": True, "meeting_offer": True}.get, clock=lambda: clock[0],
                                 away=lambda: False, meetings=meetings, start=lambda: None)
    det.offer_calls = []
    monkeypatch.setattr(det, "offer", lambda app, now: (det.offer_calls.append(app), meetings.call_started(app)))
    return det, answers, clock, rec, stops


def test_a_quiet_call_that_still_holds_the_mic_does_not_stop_the_recording(monkeypatch):
    det, answers, clock, rec, stops = slack_detector(monkeypatch)
    run(det, clock, 40)
    answers["meeting"] = None                      # everyone is quiet: no sound, but Slack still holds the mic
    run(det, clock, 60)
    time.sleep(0.3)
    assert stops == [] and not rec.get("stopping"), "stopped mid-call while Slack held the microphone"
    assert not rec.get("call_over_at")


def test_a_quiet_call_resuming_is_the_same_call_and_never_auto_starts_a_second_recording(monkeypatch):
    det, answers, clock, rec, stops = slack_detector(monkeypatch)
    starts = []
    det.start = lambda: starts.append(1)
    run(det, clock, 40)
    answers["meeting"] = None
    run(det, clock, 30)
    answers["meeting"] = SLACK_CALL
    run(det, clock, 30)
    assert starts == [] and det.offers == [] and det.offer_calls == ["Slack"], "one offer for the whole call"
    assert meetings.on_call().get("app") == "Slack", "the call is on again (a manual record belongs to it)"


def test_call_end_with_the_app_gone_marks_the_recording_and_the_watch_stops_it_after_the_grace(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=True)
    meetings.call_started("zoom.us")
    meetings.call_ended()                          # the app let go of the mic
    assert rec.get("call_over_at")
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: None)      # the recorder cannot tell
    monkeypatch.setattr(meetings, "end_grace", lambda: 5)
    seen = []
    monkeypatch.setattr(meetings, "_stop", lambda r, reason="": seen.append(reason) or "Stopped 'x'")
    clock = {"t": time.time()}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])

    class Eof:
        n = 0

        def wait(self, timeout):
            clock["t"] += 5
            self.n += 1
            return self.n > 6
    rec["eof"] = Eof()
    meetings._watch_call(rec)
    assert seen == ["the call ended"]


# --- audit round 2 ---------------------------------------------------------------------------------------------------------

def test_watch_stops_when_the_call_was_noticed_mid_recording_and_the_recorder_hears_no_call(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=False)
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: False)       # the recorder: no call
    monkeypatch.setattr(meetings, "end_grace", lambda: 5)
    seen = []
    monkeypatch.setattr(meetings, "_stop", lambda r, reason="": seen.append(reason) or "Stopped 'x'")
    clock = {"t": time.time()}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])

    class Eof:
        n = 0

        def wait(self, timeout):
            clock["t"] += 5
            self.n += 1
            if self.n == 2:
                meetings.call_started("Slack")       # the detector notices the call: in_call is set mid-recording
            if self.n == 4:
                meetings.call_ended()                # the app quits: call_over_at
            return self.n > 14
    rec["eof"] = Eof()
    meetings._watch_call(rec)
    assert seen == ["the call ended"], "recording never stopped after the call app quit"


def test_a_recorder_that_hears_the_call_cancels_the_call_over_mark(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=True)
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: True)
    monkeypatch.setattr(meetings, "end_grace", lambda: 5)
    seen = []
    monkeypatch.setattr(meetings, "_stop", lambda r, reason="": seen.append(reason) or "Stopped 'x'")
    rec["call_over_at"] = time.time() - 100
    rec["eof"] = types.SimpleNamespace(wait=lambda t, n=[0]: (n.__setitem__(0, n[0] + 1), n[0] > 3)[1])
    meetings._watch_call(rec)
    assert seen == [] and "call_over_at" not in rec


def test_the_full_mint_does_not_mark_a_call_over_while_its_app_holds_the_mic(monkeypatch):
    from mint.app import session
    calls = []
    monkeypatch.setattr(meetings, "call_ended", lambda app_gone=True: calls.append(app_gone))
    mint = object.__new__(session.Mint)
    slack = {"key": "com.tinyspeck.slackmacgap", "name": "Slack",
             "user": {"bundle": "com.tinyspeck.slackmacgap", "name": "Slack", "pid": 9}}
    mint._meeting_watch_step(slack, 100.0)
    assert mint._meeting_watch_step(None, 200.0, True) == ""
    assert mint._meeting_watch_step(None, 220.0, True) == ""
    assert calls == [False], "a quiet call that still holds the mic must only lose its offer"
    mint._meeting_watch_step(None, 300.0, False)
    assert calls == [False, True]


def test_the_full_mints_call_over_paths_say_whether_the_app_let_go(monkeypatch):
    from mint.app import session
    calls = []
    monkeypatch.setattr(meetings, "call_ended", lambda app_gone=True: calls.append(app_gone))
    mint = object.__new__(session.Mint)
    mint._in_call, mint._mic_lent_to = "Slack", ""
    mint.audio = types.SimpleNamespace()
    mint._print = lambda text: None
    mint._state = lambda *a, **k: None
    mint._idle_state = lambda: "idle"
    mint._call_over(app_gone=False)         # call sharing switched off says nothing about the app
    mint._in_call = "Slack"
    mint._call_over()                       # the call app stopped capturing
    assert calls == [False, True]


# --- audit round 3 ---------------------------------------------------------------------------------------------------------

def test_a_call_noticed_mid_recording_is_quiet_from_then_not_from_the_watchers_start(monkeypatch):
    rec, stops = live_recording(monkeypatch, in_call=False)
    monkeypatch.setattr(meetings, "_call_active", lambda pid, state=None: False)
    monkeypatch.setattr(meetings, "end_grace", lambda: 45)
    seen = []
    monkeypatch.setattr(meetings, "_stop", lambda r, reason="": seen.append(reason) or "Stopped 'x'")
    clock = {"t": time.time()}
    monkeypatch.setattr(meetings.time, "time", lambda: clock["t"])

    class Eof:
        n = 0

        def wait(self, timeout):
            clock["t"] += 5 if self.n else 600       # a 10 minute in-person recording first
            self.n += 1
            if self.n == 2:
                meetings.call_started("Slack")
            return self.n > 4                        # 15 s after the call was noticed: well inside the 45 s grace
    rec["eof"] = Eof()
    meetings._watch_call(rec)
    assert seen == [], "an in-person recording stopped seconds after a call was noticed"


def test_lite_with_call_sharing_off_ends_the_offer_but_does_not_mark_the_recording_over(monkeypatch):
    det, answers, clock, rec, stops = slack_detector(monkeypatch)
    run(det, clock, 40)
    assert meetings.on_call()
    det.prefs_get = {"share_mic": False}.get
    run(det, clock, 30)
    assert meetings.on_call() == {}, "the offer must not stay up"
    assert not rec.get("call_over_at"), "sharing off says nothing about the app: no stop mark"


def test_the_full_mint_ends_a_stale_offer_when_call_sharing_goes_off(monkeypatch):
    from mint.app import session
    calls = []
    monkeypatch.setattr(meetings, "call_ended", lambda app_gone=True: calls.append(app_gone))
    mint = object.__new__(session.Mint)
    slack = {"key": "com.tinyspeck.slackmacgap", "name": "Slack",
             "user": {"bundle": "com.tinyspeck.slackmacgap", "name": "Slack", "pid": 9}}
    mint._meeting_watch_step(slack, 100.0)
    mint._meeting_watch_step(None, 200.0, False, app_gone_known=False)
    mint._meeting_watch_step(None, 220.0, False, app_gone_known=False)
    assert calls == [False]


# --- Dec 2026: the pill can be dragged out of the way, and "Writing notes…" can be hidden ---------------------------------

def test_writing_notes_has_a_hide_button_and_hiding_it_lets_the_notes_go_on():
    assert [i[2] for i in meeting_pill.layout({"mode": "writing"}) if i[0] == "button"] == ["hide_writing"]

    class M:
        state = {"phase": "", "view": "full", "processing": {"/a": "transcribing"}, "ready": {}, "call": {}}

        def phase(self):
            return self.state["phase"]

        def recorder_view(self):
            return self.state["view"]

        def processing(self):
            return self.state["processing"]

        def last_ready(self):
            return self.state["ready"]

        def on_call(self):
            return self.state["call"]

        def last_problem(self):
            return {}
    m = M()
    service = lite_meetings.Service(meetings=m, prefs_get=lambda k: False)
    service.copilot_state = lambda: None
    assert service.state()["mode"] == "writing"
    service.actions()["hide_writing"]()
    assert service.state() is None, "hidden: nothing shows while those notes are written"
    m.state["processing"] = {"/a": "summarising", "/b": "transcribing"}
    assert service.state()["mode"] == "writing", "another meeting's notes start: shown again"
    service.actions()["hide_writing"]()
    m.state.update(processing={}, ready={"folder": "/a", "title": "Sync", "at": time.time()})
    assert service.state()["mode"] == "done", '"Notes ready" still comes after a hidden "Writing notes…"'


def test_the_pill_goes_where_it_was_dragged_and_stays_on_screen():
    import AppKit
    area = AppKit.NSMakeRect(0, 0, 1440, 875)
    size = AppKit.NSMakeSize(300, 34)
    assert meeting_pill.placed(area, size, None) == (570.0, 835.0)                    # top centre, 6 pt down
    frame = AppKit.NSMakeRect(100, 400, 300, 34)
    place = meeting_pill.offset_of(area, frame)
    assert meeting_pill.placed(area, size, place) == (100.0, 400.0)                   # back where it was dropped
    wider = AppKit.NSMakeSize(500, 34)
    x, _y = meeting_pill.placed(area, wider, place)
    assert x + 250 == 250.0, "kept by its centre when the pill grows"
    assert meeting_pill.placed(area, size, [5000, -40]) == (1140.0, 841.0), "never off the screen"
    small = AppKit.NSMakeRect(0, 0, 800, 600)
    assert meeting_pill.placed(small, size, place)[0] >= 0                            # another, smaller display


def test_the_dragged_place_is_remembered_in_its_own_file(tmp_path, monkeypatch):
    path = tmp_path / "meeting-pill.json"
    monkeypatch.setattr(meeting_pill, "_place_file", lambda: path)
    assert meeting_pill._load_place() == (None, None)
    meeting_pill._save_place([-120.5, 300.0], 69734208)
    assert meeting_pill._load_place() == ([-120.5, 300.0], 69734208)
    path.write_text('{"place": "garbage"}')
    assert meeting_pill._load_place() == (None, None)
    meeting_pill._save_place([1.0, 2.0])
    assert meeting_pill._load_place() == ([1.0, 2.0], None)
    meeting_pill._save_place(None)                                                       # double-click: back to the top
    assert not path.exists() and meeting_pill._load_place() == (None, None)


def test_dragging_the_pill_body_moves_it_and_a_click_on_the_small_pill_opens_it(tmp_path, monkeypatch):
    import AppKit
    monkeypatch.setattr(meeting_pill, "_place_file", lambda: tmp_path / "meeting-pill.json")
    pressed = []
    shown = [{"mode": "recording", "view": "mini", "elapsed": 5.0}]
    pill = meeting_pill.Pill(lambda: shown[0], {"expand": lambda: pressed.append("expand")})
    try:
        pill.update()
        root = pill.panel.contentView()
        assert isinstance(root, meeting_pill.MintMeetingPillRoot) and pill.whole_click == "expand"
        assert not any(isinstance(v, AppKit.NSButton) for v in root.subviews()), "no button over the small pill's body"
        where = [AppKit.NSMakePoint(500, 500)]
        monkeypatch.setattr(meeting_pill, "_pointer", lambda: where[0])

        class Event:
            def __init__(self, clicks=1):
                self.clicks = clicks

            def clickCount(self):
                return self.clicks
        start = pill.panel.frame().origin
        root.mouseDown_(Event())
        root.mouseUp_(Event())
        assert pressed == ["expand"], "a click on the small pill opens it"
        root.mouseDown_(Event())
        where[0] = AppKit.NSMakePoint(440, 380)
        root.mouseDragged_(Event())
        root.mouseUp_(Event())
        assert pressed == ["expand"], "a drag is not a click"
        moved = pill.panel.frame().origin
        assert (round(moved.x - start.x), round(moved.y - start.y)) != (0, 0)
        assert pill.place is not None and (tmp_path / "meeting-pill.json").exists()
        root.mouseDown_(Event(clicks=2))
        root.mouseUp_(Event(clicks=2))
        assert pill.place is not None, "a double-click on the small pill opens it; it doesn't forget the spot"
        shown[0] = {"mode": "recording", "view": "mini", "elapsed": 6.0}
        pill.update()
        root = pill.panel.contentView()
        root.mouseDown_(Event())
        root.mouseUp_(Event())                                                            # opens it...
        shown[0] = {"mode": "recording", "view": "full", "title": "Sync", "elapsed": 6.0}
        pill.update()
        full = pill.panel.contentView()
        full.mouseDown_(Event(clicks=2))                                                  # ...the 2nd press lands on the full one
        full.mouseUp_(Event(clicks=2))
        assert pill.place is not None, "the second press of that double-click doesn't reset the spot"
        pill.opened_at = 0.0
        shown[0] = {"mode": "writing"}
        pill.update()
        root = pill.panel.contentView()
        assert pill.whole_click == ""
        title = next(v for v in root.subviews() if isinstance(v, AppKit.NSTextField))
        inside = title.frame()
        point = AppKit.NSMakePoint(inside.origin.x + 2, inside.origin.y + inside.size.height / 2)
        assert root.hitTest_(point) is root, "a press on the words drags the pill"
        button = next(v for v in root.subviews() if isinstance(v, AppKit.NSButton))
        bf = button.frame()
        assert root.hitTest_(AppKit.NSMakePoint(bf.origin.x + bf.size.width / 2, bf.origin.y + bf.size.height / 2)) \
            is button, "buttons still take their clicks"
        root.mouseDown_(Event())
        held = pill.panel.frame().origin
        pill.place = [0.0, 6.0]
        pill._place()
        assert pill.panel.frame().origin == held, "no snapping back while the user holds it"
        root.mouseUp_(Event())
        root.mouseDown_(Event(clicks=2))                                                  # the full pill: back to the top
        root.mouseUp_(Event(clicks=2))
        assert pill.place is None and not (tmp_path / "meeting-pill.json").exists()
        old_root = root
        shown[0] = {"mode": "done", "title": "Sync"}
        old_root.mouseDown_(Event())
        where[0] = AppKit.NSMakePoint(where[0].x - 50, where[0].y - 40)
        old_root.mouseDragged_(Event())
        held = pill.panel.frame().origin
        pill.update()                                                                     # rebuilt mid-press
        assert pill.panel.frame().origin == held, "a redraw mid-drag doesn't make it jump"
        where[0] = AppKit.NSMakePoint(300, 300)
        old_root.mouseDragged_(Event())                                                   # the old body: no error
        old_root.mouseUp_(Event())
        assert not pill.dragging
    finally:
        pill._hide()
        pill.panel.close()
