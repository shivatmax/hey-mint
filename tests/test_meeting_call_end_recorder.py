# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Call end (the process on the mic, the meeting window), a recorder that dies mid-call, names in the prompts.

Everything is faked: no real recorder, windows, audio or apps.
"""
import json
import struct
import threading
import types
import wave
from pathlib import Path

import pytest

from mint.core import llm, prefs
from mint.tools import meeting_parts, meeting_words, meetings


REAL_HAS_AUDIO = meetings._has_audio


# --- which process holds the mic, and the meeting window ---------------------------------------------------

def zoom(pids, titles=("Zoom Meeting",), **more):
    return {"call_likely": True, "call_app": "Zoom", "call_pids": list(pids), "call_apps": {"Zoom": list(pids)},
            "call_windows": list(titles), **more,
            "audio_output_users": [], "mic_users": ["Zoom"]}


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(meetings.time, "time", lambda: now["t"])
    return now


def feed(monkeypatch, info):
    monkeypatch.setattr(meetings, "_recorder_json", lambda *a, **k: info["now"])
    return info


def test_a_call_in_another_process_is_not_this_recording(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = {**zoom([20]), "call_app": "Microsoft Teams", "call_apps": {"Microsoft Teams": [20]}}
    assert meetings._call_active(1, state) is False
    info["now"] = {**zoom([10]), "call_apps": {"Zoom": [10], "Microsoft Teams": [20]}}   # the first is back
    assert meetings._call_active(1, state) is True


def test_a_helper_of_the_same_app_is_still_the_same_call(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = zoom([30])
    assert meetings._call_active(1, state) is True


def test_meeting_window_gone_for_8_seconds_ends_a_zoom_call(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = zoom([10], ["Zoom Workspace"])                         # no meeting window, Zoom keeps the mic
    clock["t"] += 7
    assert meetings._call_active(1, state) is True and "window_gone" not in state
    clock["t"] += 2
    assert meetings._call_active(1, state) is False and state["window_gone"]


def test_a_minimised_window_is_still_listed_and_unreadable_titles_never_count(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10], ["", ""])})              # no Screen Recording permission: no titles
    state = {}
    for _ in range(5):
        clock["t"] += 10
        assert meetings._call_active(1, state) is True
    assert "window_gone" not in state
    info["now"] = zoom([10])
    assert meetings._call_active(1, state) is True                       # seen ...
    info["now"] = zoom([10], ["Zoom Meeting"])                           # ... (minimised: still in the list)
    clock["t"] += 60
    assert meetings._call_active(1, state) is True


def test_other_apps_are_not_judged_by_a_window(monkeypatch, clock):
    info = feed(monkeypatch, {"now": {**zoom([10]), "call_app": "Slack", "call_apps": {"Slack": [10]}}})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = {**zoom([10], []), "call_app": "Slack", "call_apps": {"Slack": [10]}}
    clock["t"] += 60
    assert meetings._call_active(1, state) is True


class Eof:
    def __init__(self, polls):
        self.polls = polls

    def wait(self, timeout):
        self.polls -= 1
        return self.polls < 0


def test_the_watcher_stops_at_once_when_the_window_is_gone(monkeypatch, clock):
    steps = iter([True, "gone", True, True])

    def active(pid, state=None):
        clock["t"] += 5
        step = next(steps)
        if step == "gone":
            state["window_gone"] = True
            return False
        return step
    monkeypatch.setattr(meetings, "_call_active", active)
    monkeypatch.setattr(meetings, "end_grace", lambda: 600)              # the grace would not be over for 10 minutes
    stopped, told = [], []
    monkeypatch.setattr(meetings, "_stop", lambda rec, reason="": stopped.append(reason) or "Stopped 'x'")
    monkeypatch.setattr(meetings, "_notify", told.append)
    rec = {"proc": types.SimpleNamespace(pid=7, poll=lambda: None), "eof": Eof(4), "title": "x"}
    monkeypatch.setattr(meetings, "_rec", rec)
    meetings._watch_call(rec)
    assert stopped == ["the call ended"] and told and "window closed" in told[0]


# --- the recorder dies mid-call -----------------------------------------------------------------------------

class Pipe:
    closed = False

    def __init__(self, lines):
        self.lines = iter(lines)

    def __iter__(self):
        return self.lines

    def write(self, text):
        pass

    def flush(self):
        pass

    def close(self):
        self.closed = True


class FakeRecorder:
    """A MintRecorder process: prints its lines, then exits."""
    count = 0

    def __init__(self, lines, code=0):
        FakeRecorder.count += 1
        self.pid = 5000 + FakeRecorder.count
        self.stdout = Pipe(lines)
        self.stdin = Pipe([])
        self.returncode = code

    def wait(self, timeout=None):
        return self.returncode

    def poll(self):
        return self.returncode


STARTED = json.dumps({"event": "started", "system_audio": True, "mic": True}) + "\n"
STOPPED = json.dumps({"event": "stopped", "seconds": 5, "why": "stop"}) + "\n"


@pytest.fixture
def rig(monkeypatch, tmp_path):
    folder = tmp_path / "m"
    folder.mkdir()
    launched, finished = [], []
    monkeypatch.setattr(meetings, "RESTART_BACKOFF", (0.0, 0.0))
    monkeypatch.setattr(meetings, "_finish_recording", lambda rec, reason="": finished.append(reason))
    monkeypatch.setattr(meetings, "_has_audio", lambda f: True)
    monkeypatch.setattr(meetings, "_notify", lambda text: None)
    monkeypatch.setattr(meetings, "_stop_video", lambda rec: None)
    rec = {"proc": FakeRecorder([STARTED]), "folder": folder, "title": "x", "started": __import__("time").time(),
           "eof": threading.Event(), "binary": "/bin/MintRecorder", "mic": True, "part": 1, "warnings": [],
           "answered": True}
    monkeypatch.setattr(meetings, "_rec", rec)
    return types.SimpleNamespace(rec=rec, folder=folder, launched=launched, finished=finished, mp=monkeypatch)


def popen_returning(rig, *procs):
    queue = list(procs)

    def popen(command, **kwargs):
        rig.launched.append(command)
        return queue.pop(0)
    rig.mp.setattr(meetings.subprocess, "Popen", popen)


def test_a_dead_recorder_is_started_again_as_part_2(rig):
    popen_returning(rig, FakeRecorder([STARTED, STOPPED]))
    meetings._reader(rig.rec, threading.Event())
    assert len(rig.launched) == 1
    command = rig.launched[0]
    assert command[1:4] == ["record", "--out", str(rig.folder / "parts" / "2")]
    assert rig.rec["part"] == 2
    offset = json.loads((rig.folder / "parts" / "2" / "part.json").read_text())["offset"]
    assert 0 <= offset < 5
    assert any("started again" in w for w in rig.rec["warnings"])
    assert rig.rec["eof"].is_set()


def test_a_crash_loop_gives_up_after_two_restarts(rig):
    popen_returning(rig, FakeRecorder([STARTED]), FakeRecorder([STARTED]))
    meetings._reader(rig.rec, threading.Event())
    assert len(rig.launched) == 2 and rig.rec["part"] == 3
    assert rig.finished and "recorder exited" in rig.finished[0]          # the audio so far is kept and finished


def test_a_recorder_that_said_it_stopped_or_failed_is_not_restarted(rig):
    rig.rec["proc"] = FakeRecorder([STARTED, STOPPED])
    popen_returning(rig)
    meetings._reader(rig.rec, threading.Event())
    assert rig.launched == []
    rig.rec["proc"] = FakeRecorder([json.dumps({"event": "error", "message": "no microphone"}) + "\n"])
    rig.rec["eof"] = threading.Event()
    meetings._reader(rig.rec, threading.Event())
    assert rig.launched == []


def test_a_recorder_that_never_started_is_not_restarted(rig):
    rig.rec["proc"] = FakeRecorder([])
    rig.rec.pop("tracks", None)
    popen_returning(rig)
    meetings._reader(rig.rec, threading.Event())
    assert rig.launched == []


def test_stopping_by_hand_during_the_restart_wait_wins(rig):
    rig.mp.setattr(meetings, "RESTART_BACKOFF", (30.0, 30.0))
    popen_returning(rig)

    def stop_soon():
        while not rig.rec.get("restarting"):
            pass
        rig.rec["stopping"] = True
    threading.Thread(target=stop_soon, daemon=True).start()
    meetings._reader(rig.rec, threading.Event())
    assert rig.launched == [] and rig.finished == [] and rig.rec["eof"].is_set()


def test_a_recording_waiting_for_its_restart_can_be_stopped(monkeypatch):
    dead = FakeRecorder([], code=-9)
    rec = {"proc": dead, "title": "x", "started": 1.0, "restarting": True, "eof": threading.Event()}
    rec["eof"].set()
    monkeypatch.setattr(meetings, "_rec", rec)
    done = []
    monkeypatch.setattr(meetings, "_finish_recording", lambda r, reason="": done.append(reason))
    assert meetings._stop(rec).startswith("Stopped")
    assert done == [""]


def test_the_folder_of_a_restarted_recorder_is_still_recognised(monkeypatch):
    out = "123 /x/MintRecorder record --out /m/2026 call/parts/2 --seconds 14000\n"
    monkeypatch.setattr(meetings.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout=out))
    assert meetings._recorder_folders() == {"/m/2026 call"}


# --- joining the parts ----------------------------------------------------------------------------------------

def write_wav(path: Path, seconds: float, value: int, stale_header: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = int(seconds * 16000)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(struct.pack("<h", value) * frames)
    if stale_header:                                                     # a crash: the header still says "empty"
        data = bytearray(path.read_bytes())
        data[4:8] = struct.pack("<I", 36)
        data[40:44] = struct.pack("<I", 0)
        path.write_bytes(bytes(data))


def samples(path: Path):
    with wave.open(str(path)) as w:
        raw = w.readframes(w.getnframes())
    return struct.unpack(f"<{len(raw) // 2}h", raw)


def make_parts(folder: Path):
    write_wav(folder / "others.wav", 2, 100, stale_header=True)          # part 1: 0-2 s, died, header stale
    write_wav(folder / "you.wav", 2, 5, stale_header=True)
    for number, offset, length in ((2, 3.0, 1.0), (3, 5.0, 2.0)):
        part = meeting_parts.part_folder(folder, number)
        meeting_parts.write_offset(part, offset)
        write_wav(part / "others.wav", length, 200 + number)
        write_wav(part / "you.wav", length, 7)


def test_parts_are_joined_in_order_with_silence_over_the_gaps(tmp_path):
    make_parts(tmp_path)
    seconds = meeting_parts.join(tmp_path)
    assert seconds == 7.0
    a = samples(tmp_path / "others.wav")
    assert len(a) == 7 * 16000 and len(samples(tmp_path / "you.wav")) == 7 * 16000
    assert a[0] == 100 and a[2 * 16000 - 1] == 100                       # part 1, read by size not by its stale header
    assert a[2 * 16000] == 0 and a[3 * 16000 - 1] == 0                   # the gap 2-3 s
    assert a[3 * 16000] == 202 and a[4 * 16000 - 1] == 202               # part 2
    assert a[4 * 16000] == 0                                             # gap 4-5 s
    assert a[5 * 16000] == 203 and a[7 * 16000 - 1] == 203               # part 3
    assert not (tmp_path / "parts").exists() and not list(tmp_path.glob("*.joined.wav"))


def test_a_missing_track_in_a_part_leaves_silence_and_tracks_end_together(tmp_path):
    make_parts(tmp_path)
    (tmp_path / "parts" / "3" / "you.wav").unlink()
    meeting_parts.join(tmp_path)
    b = samples(tmp_path / "you.wav")
    assert len(b) == 7 * 16000 and b[3 * 16000] == 7 and b[5 * 16000] == 0


def test_an_interrupted_join_can_run_again_without_doubling(tmp_path):
    make_parts(tmp_path)
    # a first run that died after replacing the first track, before the second and the cleanup
    for name in meeting_parts.TRACKS:
        meeting_parts._build(tmp_path, name)
    longest = 7 * 16000 * 2
    for name in meeting_parts.TRACKS:
        path = tmp_path / f"{name}.joined.wav"
        with open(path, "ab") as out:
            out.write(bytes(longest - (path.stat().st_size - 44)))
        with open(path, "r+b") as out:
            out.write(meeting_parts._header(longest))
    (tmp_path / "parts" / "READY").write_text("1")
    (tmp_path / "others.joined.wav").replace(tmp_path / "others.wav")
    assert meeting_parts.join(tmp_path) == 7.0
    assert len(samples(tmp_path / "others.wav")) == 7 * 16000 and len(samples(tmp_path / "you.wav")) == 7 * 16000
    assert not (tmp_path / "parts").exists()
    assert meeting_parts.join(tmp_path) == 0.0                           # nothing left to do


def test_a_cleanup_that_died_halfway_never_joins_twice(tmp_path):
    make_parts(tmp_path)
    meeting_parts.join(tmp_path)
    (tmp_path / "parts").mkdir()                                          # only READY and a part were left behind
    (tmp_path / "parts" / "READY").write_text("1")
    meeting_parts.part_folder(tmp_path, 2)
    meeting_parts.join(tmp_path)
    assert len(samples(tmp_path / "others.wav")) == 7 * 16000


def test_nothing_to_join_without_parts(tmp_path):
    write_wav(tmp_path / "others.wav", 1, 3)
    assert meeting_parts.join(tmp_path) == 0.0
    assert len(samples(tmp_path / "others.wav")) == 16000


def test_process_joins_the_parts_first(tmp_path, monkeypatch):
    make_parts(tmp_path)
    (tmp_path / "meta.json").write_text(json.dumps({"title": "T", "status": "recorded", "seconds": 8}))
    seen = {}

    def transcribe(folder, progress=None, report=None):
        seen["frames"] = len(samples(folder / "others.wav"))
        return []
    monkeypatch.setattr(meetings, "transcribe", transcribe)
    monkeypatch.setattr(meetings, "_v2_name_speakers", lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_v2_learn_voices", lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_v2_after_notes", lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_compress", lambda folder: None)
    meetings.process(tmp_path)
    assert seen["frames"] == 7 * 16000


# --- names and jargon in the prompts --------------------------------------------------------------------------

def test_company_from_a_work_address():
    f = meeting_words.company_of
    assert f("sam@acme-tools.example") == "Acme-Tools" and f("a@x.acme.co.uk") == "Acme"
    assert f("sam@gmail.com") == "" and f("sam@icloud.com") == "" and f("nobody") == "" and f("a@b.io") == ""


def fake_prefs(monkeypatch, **values):
    real = prefs.get
    monkeypatch.setattr(prefs, "get", lambda key: values[key] if key in values else real(key))


def test_meeting_terms_come_from_settings_the_calendar_and_vocabulary(monkeypatch):
    from mint.voice import vocab
    fake_prefs(monkeypatch, dictation_words="Kubernetes, Zoë")
    monkeypatch.setattr(vocab, "terms", lambda: ["Hey Mint", "zoë", "Roadmap Q3"])
    meta = {"event": {"title": "Acme sync", "attendees": [
        {"name": "Alex Chen", "email": "alex@acme-tools.example", "self": False},
        {"name": "sam@example.com", "email": "sam@example.com"},                    # a bare address: no name
        {"name": "Jordan Lee", "email": "jordan@gmail.com", "self": True}]}}
    terms = meeting_words.meeting_terms(meta)
    assert terms[:2] == ["Kubernetes", "Zoë"]                                      # the user's own words first
    assert terms.index("Alex Chen") < terms.index("Acme-Tools") < terms.index("Acme sync")
    assert "Hey Mint" in terms and "Roadmap Q3" in terms
    assert not any("@" in t for t in terms) and len([t for t in terms if t.lower() == "zoë"]) == 1
    assert "Example" in terms                                                       # sam's company from the address


def test_meeting_terms_are_bounded_and_clean(monkeypatch):
    from mint.voice import vocab
    fake_prefs(monkeypatch, dictation_words="")
    monkeypatch.setattr(vocab, "terms", lambda: [f"Term{i}" for i in range(500)] + ["bad {brace} <x>"])
    terms = meeting_words.meeting_terms({"event": {"attendees": [{"name": f"Person{i}"} for i in range(30)]}})
    assert len(terms) == 100 and terms[0] == "Person0"
    assert len(meeting_words.meeting_terms({}, limit=5)) == 5
    assert meeting_words.spelling_line([]) == ""
    assert "{" not in meeting_words.spelling_line(meeting_words.meeting_terms({"event": {"title": "a{b}c"}}))


def test_the_notes_prompt_spells_the_names(monkeypatch):
    fake_prefs(monkeypatch, dictation_words="Zoë")
    seen = []
    monkeypatch.setattr(llm, "think", lambda prompt, *a, **k: seen.append(prompt) or ("# T\n", "m"))
    meta = {"title": "T", "seconds": 60, "event": {"attendees": [{"name": "Alex Chen", "email": "a@acme.example"}]}}
    meetings.write_notes(None, "[0:01] **You:** hi", meta)
    assert "spell them exactly" in seen[0] and "Zoë" in seen[0] and "Alex Chen" in seen[0] and "Acme" in seen[0]


def test_the_speech_prompts_carry_the_meeting_words(monkeypatch, tmp_path):
    from mint.voice import vocab
    fake_prefs(monkeypatch, dictation_words="Zoë")
    monkeypatch.setattr(vocab, "terms", lambda: [])
    (tmp_path / "meta.json").write_text(json.dumps(
        {"event": {"attendees": [{"name": "Alex Chen", "email": "alex@acme.example"}]}}))
    write_wav(tmp_path / "others.wav", 1, 1000)
    write_wav(tmp_path / "you.wav", 1, 1000)
    got = {}
    monkeypatch.setattr(meetings, "local_transcriber", lambda: False)
    monkeypatch.setattr(meetings, "_transcribe_track",
                        lambda wav, prompt, on_piece=None: got.update({wav.name: prompt}) or [])
    monkeypatch.setattr(meetings, "_drop_echo", lambda you, others: you)
    monkeypatch.setattr(meetings, "_attribute_call", lambda *a, **k: None)
    monkeypatch.setattr(llm, "client", lambda: None)
    meetings.transcribe(tmp_path)
    for name in ("others.wav", "you.wav"):
        assert "Alex Chen" in got[name] and "Zoë" in got[name]
        got[name].format(segments="#0: 0.0-1.0")                                    # still a valid template


def test_the_local_model_gets_the_meeting_words(monkeypatch, tmp_path):
    from mint.tools import meeting_speakers
    from mint.voice import local_speech
    write_wav(tmp_path / "you.wav", 1, 3000)
    seen = []
    monkeypatch.setattr(local_speech, "ready", lambda: True)
    monkeypatch.setattr(local_speech, "diarize", lambda pcm: [])
    monkeypatch.setattr(local_speech, "transcribe",
                        lambda pcm, **k: seen.append(k.get("vocabulary")) or {"text": "hi", "language": "en"})
    monkeypatch.setattr(meetings, "_stretches", lambda samples: [(0.0, 1.0)])
    monkeypatch.setattr(meeting_speakers, "speaker_runs", lambda turns: [])
    try:
        meetings._transcribe_track_local(tmp_path / "you.wav", diarized=False, terms=["Alex Chen", "Acme"])
    except Exception:
        pass                                                                        # (the tidy-up after is not under test)
    assert seen and seen[0] == ["Alex Chen", "Acme"]


# --- audit round 1 ----------------------------------------------------------------------------------------------

def test_audio_in_a_later_part_counts_as_recorded(tmp_path):
    write_wav(tmp_path / "others.wav", 0.2, 5)                                 # part 1 died within a second
    assert meetings._has_audio(tmp_path) is False
    part = meeting_parts.part_folder(tmp_path, 2)
    meeting_parts.write_offset(part, 1.0)
    write_wav(part / "others.wav", 3, 9)
    assert meetings._has_audio(tmp_path) is True


def test_a_recording_whose_first_part_died_at_once_is_not_thrown_away(rig):
    rig.mp.setattr(meetings, "_has_audio", REAL_HAS_AUDIO)
    write_wav(rig.folder / "others.wav", 0.1, 5)
    popen_returning(rig, FakeRecorder([STARTED]), FakeRecorder([STARTED]))

    def later_part(command, **kwargs):
        rig.launched.append(command)
        part = Path(command[command.index("--out") + 1])
        write_wav(part / "others.wav", 3, 9)
        return FakeRecorder([STARTED])
    rig.mp.setattr(meetings.subprocess, "Popen", later_part)
    meetings._reader(rig.rec, threading.Event())
    assert rig.folder.exists() and (rig.folder / "parts" / "2" / "others.wav").exists()
    assert rig.finished                                                         # finished, not "nothing recorded"


def test_recovery_after_a_quit_sees_the_audio_of_the_parts(tmp_path, monkeypatch):
    write_wav(tmp_path / "others.wav", 0.1, 5)
    part = meeting_parts.part_folder(tmp_path, 2)
    meeting_parts.write_offset(part, 1.0)
    write_wav(part / "others.wav", 3, 9)
    (tmp_path / "meta.json").write_text(json.dumps({"title": "T", "status": "recording"}))
    monkeypatch.setattr(meetings, "process", lambda f, **k: {"status": "done", "folder": str(f)})
    monkeypatch.setattr(meetings, "_announce_ready", lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_v2_review", lambda *a, **k: None)
    assert meetings._process_one(tmp_path)["status"] == "done"


def test_notes_so_far_sees_every_part(tmp_path):
    make_parts(tmp_path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    before = (tmp_path / "others.wav").read_bytes()
    seconds = meetings._snapshot(tmp_path, scratch)
    assert seconds == 7.0
    a = samples(scratch / "others.wav")
    assert len(a) == 7 * 16000 and a[0] == 100 and a[3 * 16000] == 202 and a[5 * 16000] == 203
    assert (tmp_path / "others.wav").read_bytes() == before and (tmp_path / "parts" / "2").exists()   # untouched


def test_a_second_process_of_the_same_call_app_is_the_same_call(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = zoom([20])                                                    # a hand-off to another helper
    assert meetings._call_active(1, state) is True


def test_a_part_without_a_usable_offset_is_kept_after_the_previous_one(tmp_path):
    write_wav(tmp_path / "others.wav", 2, 100)
    for number, text, value in ((2, None, 11), (3, '{"offset": "x"}', 12), (4, '{"offset": 0}', 13),
                                (5, "{not json", 14)):
        part = meeting_parts.part_folder(tmp_path, number)
        if text is not None:
            (part / "part.json").write_text(text)
        write_wav(part / "others.wav", 1, value)
    meeting_parts.join(tmp_path)
    a = samples(tmp_path / "others.wav")
    assert [a[i * 16000] for i in range(6)] == [100, 100, 11, 12, 13, 14]       # none lost, in order
    assert not (tmp_path / "parts").exists()


def test_the_offset_is_written_atomically(tmp_path, monkeypatch):
    replaced = []
    real = meeting_parts.os.replace
    monkeypatch.setattr(meeting_parts.os, "replace", lambda a, b: replaced.append((Path(a).name, Path(b).name)) or real(a, b))
    meeting_parts.write_offset(tmp_path, 4.5)
    assert replaced and replaced[0][1] == "part.json" and json.loads((tmp_path / "part.json").read_text())


def test_a_dead_recorders_pipes_are_closed(rig):
    first = rig.rec["proc"]
    popen_returning(rig, FakeRecorder([STARTED, STOPPED]))
    meetings._reader(rig.rec, threading.Event())
    assert first.stdin.closed and first.stdout.closed


def test_titles_and_companies_are_not_rewritten_into_the_transcript(monkeypatch, tmp_path):
    from mint.tools import meeting_speakers
    from mint.voice import local_speech
    fake_prefs(monkeypatch, dictation_words="Zoë")
    write_wav(tmp_path / "you.wav", 1, 3000)
    seen = {}
    monkeypatch.setattr(local_speech, "ready", lambda: True)
    monkeypatch.setattr(local_speech, "diarize", lambda pcm: [])
    monkeypatch.setattr(local_speech, "transcribe",
                        lambda pcm, **k: seen.update(hint=k.get("vocabulary")) or {"text": "the sink is full", "language": "en"})
    monkeypatch.setattr(meetings, "_stretches", lambda samples: [(0.0, 1.0)])
    monkeypatch.setattr(meeting_speakers, "speaker_runs", lambda turns: [])
    rows = meetings._transcribe_track_local(tmp_path / "you.wav", diarized=False, terms=["Zoë", "Sync", "Acme"])
    assert seen["hint"] == ["Zoë", "Sync", "Acme"]                              # the model is told them ...
    assert rows and "sink" in rows[0]["text"]                                   # ... but "sink" is not rewritten


# --- audit round 2 ------------------------------------------------------------------------------------------------

def test_the_first_mic_holder_flipping_between_two_apps_does_not_end_the_call(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    # Swift names the FIRST holder: now Teams, but Zoom is still on the mic
    info["now"] = {"call_likely": True, "call_app": "Microsoft Teams", "call_pids": [20],
                   "call_apps": {"Microsoft Teams": [20], "Zoom": [10]}, "call_windows": []}
    assert meetings._call_active(1, state) is True
    info["now"] = zoom([10])
    assert meetings._call_active(1, state) is True


def test_unreadable_windows_after_the_meeting_window_was_seen_are_not_gone(monkeypatch, clock):
    for unknown in ([], ["", ""]):
        info = feed(monkeypatch, {"now": zoom([10])})
        state = {}
        assert meetings._call_active(1, state) is True
        info["now"] = zoom([10], unknown)                                 # permission revoked / the list failed
        clock["t"] += 60
        assert meetings._call_active(1, state) is True and "window_gone" not in state
        info["now"] = zoom([10], ["Zoom Workspace"])                      # readable, and no meeting window: gone
        clock["t"] += 60
        meetings._call_active(1, state)
        clock["t"] += 9
        assert meetings._call_active(1, state) is False


def test_another_app_after_the_bound_apps_mic_helper_left_is_another_call(monkeypatch, clock):
    info = feed(monkeypatch, {"now": zoom([10])})
    state = {}
    assert meetings._call_active(1, state) is True
    info["now"] = {"call_likely": True, "call_app": "Microsoft Teams", "call_pids": [20],
                   "call_apps": {"Microsoft Teams": [20]}, "call_windows": []}     # Zoom's mic helper exited
    assert meetings._call_active(1, state) is False


def test_the_live_tail_follows_the_current_part(tmp_path):
    from mint.tools import meeting_live
    write_wav(tmp_path / "you.wav", 1, 4)
    tail = meeting_live.Tail(tmp_path / "you.wav")
    assert len(tail.read_new()) == 32000
    assert tail.read_new() == b""
    part = meeting_parts.part_folder(tmp_path, 2)
    meeting_parts.write_offset(part, 2.0)
    write_wav(part / "you.wav", 0.5, 9)
    got = tail.read_new()
    assert len(got) == 16000 and struct.unpack("<h", got[:2])[0] == 9
    part3 = meeting_parts.part_folder(tmp_path, 3)
    write_wav(part3 / "you.wav", 0.25, 7)
    assert struct.unpack("<h", tail.read_new()[:2])[0] == 7


def test_copilot_finds_a_recording_whose_first_part_died(tmp_path):
    import os
    import time

    from mint.tools import copilot
    folder = tmp_path / "2026-12-11 10.00 Call"
    folder.mkdir()
    (folder / "meta.json").write_text(json.dumps({"status": "recording"}))
    write_wav(folder / "you.wav", 1, 4)
    old = time.time() - 600
    os.utime(folder / "you.wav", (old, old))
    part = meeting_parts.part_folder(folder, 2)
    write_wav(part / "you.wav", 1, 5)
    found = copilot.recording_folder(tmp_path)
    assert found == folder


# --- audit round 3 ------------------------------------------------------------------------------------------------

def test_a_folder_with_parts_is_never_compressed_or_swept(tmp_path, monkeypatch):
    import os
    import time
    folder = tmp_path / "2026-11-01 10.00 Old"
    folder.mkdir()
    write_wav(folder / "others.wav", 2, 5)
    write_wav(folder / "you.wav", 2, 5)
    part = meeting_parts.part_folder(folder, 2)
    write_wav(part / "others.wav", 1, 6)
    (folder / "meta.json").write_text(json.dumps({"title": "Old", "status": "failed"}))
    old = time.time() - 30 * 86400
    for path in (folder / "others.wav", folder / "you.wav", folder / "meta.json"):
        os.utime(path, (old, old))
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path)
    monkeypatch.setattr(meetings, "KEEP_WAV", False)
    fake_prefs(monkeypatch, meeting_keep_audio=False)                          # the setting that deletes the WAVs
    meetings.sweep_audio()
    meetings._compress(folder)
    assert (folder / "others.wav").exists() and (folder / "you.wav").exists() and (part / "others.wav").exists()


def test_a_stop_between_the_crash_and_the_restart_is_not_dropped(rig):
    import time
    stopped = []

    class Slow(FakeRecorder):
        def wait(self, timeout=None):
            time.sleep(0.4)                                   # the recorder is dead (poll) but not yet reaped
            return self.returncode
    rig.rec["proc"] = Slow([STARTED], code=-9)
    popen_returning(rig)
    rig.mp.setattr(meetings, "_finish_recording", lambda rec, reason="": stopped.append(reason))
    reader = threading.Thread(target=meetings._reader, args=(rig.rec, threading.Event()), daemon=True)
    reader.start()
    time.sleep(0.15)
    assert meetings._stop(rig.rec).startswith("Stopped")                        # not "No meeting is being recorded"
    reader.join(5)
    assert rig.launched == [] and stopped == [""]


def test_the_live_tail_reads_the_end_of_the_old_part_before_switching(tmp_path):
    from mint.tools import meeting_live
    write_wav(tmp_path / "you.wav", 1, 4)
    tail = meeting_live.Tail(tmp_path / "you.wav")
    assert len(tail.read_new()) == 32000
    with open(tmp_path / "you.wav", "ab") as f:                                 # more of part 1 arrives ...
        f.write(struct.pack("<h", 3) * 8000)
    part = meeting_parts.part_folder(tmp_path, 2)                               # ... and part 2 begins
    write_wav(part / "you.wav", 0.5, 9)
    first = tail.read_new()
    assert len(first) == 16000 and struct.unpack("<h", first[:2])[0] == 3       # the old part's unread tail first
    second = tail.read_new()
    assert len(second) == 16000 and struct.unpack("<h", second[:2])[0] == 9


# --- audit round 4 ------------------------------------------------------------------------------------------------

def test_a_recording_waiting_for_its_restart_still_counts_as_recording(monkeypatch):
    rec = {"proc": FakeRecorder([], code=-9), "title": "x", "started": 1.0, "restarting": True}
    monkeypatch.setattr(meetings, "_rec", rec)
    monkeypatch.setattr(meetings, "lite_owns", lambda: False)
    assert meetings.is_recording() is True
    rec.pop("restarting")
    assert meetings.is_recording() is False                                    # dead and not coming back
    rec.update(restarting=True, stopping=True)
    assert meetings.is_recording() is False                                    # being stopped


def test_a_parts_offset_comes_from_its_own_started_event(monkeypatch, tmp_path):
    now = {"t": 100.0}
    monkeypatch.setattr(meetings.time, "time", lambda: now["t"])
    rec = {"folder": tmp_path, "part": 1, "warnings": []}
    monkeypatch.setattr(meetings, "_rec", rec)
    meetings._read_events(rec, FakeRecorder([STARTED]), threading.Event())     # part 1's audio begins at t=100
    part = meeting_parts.part_folder(tmp_path, 2)
    meeting_parts.write_offset(part, 9.0)                                      # the provisional one, from the launch
    rec["part"] = 2
    now["t"] = 112.5                                                           # part 2 only got going 12.5 s later
    meetings._read_events(rec, FakeRecorder([STARTED]), threading.Event())
    assert json.loads((part / "part.json").read_text())["offset"] == 12.5


def test_the_tail_steps_through_every_part_in_order(tmp_path):
    from mint.tools import meeting_live
    write_wav(tmp_path / "you.wav", 0.5, 1)
    tail = meeting_live.Tail(tmp_path / "you.wav")
    for number, value in ((2, 2), (3, 3)):                                     # parts 2 and 3 both exist already
        part = meeting_parts.part_folder(tmp_path, number)
        write_wav(part / "you.wav", 0.5, value)
    seen = []
    for _ in range(5):
        data = tail.read_new()
        if data:
            seen.append(struct.unpack("<h", data[:2])[0])
    assert seen == [1, 2, 3]
