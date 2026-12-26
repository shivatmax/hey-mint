# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Audit fixes (Dec 2026): what Mint keeps of the user's voice, and things that could run or grow without end.

1. "Forget my voice" deletes the enrolment audio and the personal wake model, not only the voiceprint.
2. An unreadable voiceprint fails closed (and says so), instead of silently turning the voice lock off.
3. A wake-word take that fails mid-recording does not leave the microphone captured.
4. A capture (hold-to-talk, dictation) stops itself at MAX_SECONDS instead of growing forever.
5. Dictation recordings expire (starred ones too; their text stays).
6. Failed / partial meetings do not keep raw WAVs past the retry window.
7. mint.log is owner-only and rotated.
8. Finished agent runs are pruned from the hub.
9. Background jobs have an overall deadline and a per-step cap; llm.generate has an overall budget.
"""
import asyncio
import json
import os
import stat
import sys
import threading
import time
import types

import numpy as np
import pytest

try:
    from mint.core import config, llm
    from mint.voice import dictation, enroll, voicelock, wake_train
    from mint.tools import meetings
    from mint.app import background, main as mint_main
    from mint.agents import runtime
except ImportError:
    from mint import config, llm, dictation, enroll, voicelock, wake_train, meetings, background
    from mint import main as mint_main
    from mint.agents import runtime


# --- 1. forget my voice -----------------------------------------------------------------------------------------

def test_forget_all_deletes_enrolment_audio_and_personal_wake_models(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    voice = tmp_path / "voice"
    voice.mkdir()
    recordings, plain_recordings = voice / "enrolment.npz", voice / "enrolment-plain.npz"
    monkeypatch.setattr(voicelock, "RECORDINGS", recordings)
    monkeypatch.setattr(voicelock, "RECORDINGS_PLAIN", plain_recordings)
    voicelock.save_recordings([np.zeros(1600, np.float32)], [np.zeros(800, np.float32)], recordings)
    voicelock.save_recordings([np.zeros(1600, np.float32)], [np.zeros(800, np.float32)], plain_recordings)
    profile, plain_profile = tmp_path / "voiceprint.json", tmp_path / "voiceprint-plain.json"
    for path in (profile, plain_profile):
        path.write_text(json.dumps({"features": voicelock.FEATURES, "centroid": [1.0, 0.0]}))
    personal = [tmp_path / "hey_mint_personal.json", tmp_path / "hey_jarvis_personal.json"]
    for path in personal:
        path.write_text("{}")
    unrelated = tmp_path / "settings.json"
    unrelated.write_text("{}")
    monkeypatch.setattr(voicelock, "lock", voicelock.VoiceLock(profile))
    monkeypatch.setattr(voicelock, "plain", voicelock.VoiceLock(plain_profile, capture="plain"))
    assert voicelock.lock.enrolled and voicelock.plain.enrolled

    gone = voicelock.forget_all()

    for path in (profile, plain_profile, recordings, plain_recordings, *personal):
        assert not path.exists(), path
    assert unrelated.exists()
    assert not voicelock.lock.enrolled and not voicelock.plain.enrolled
    assert len(gone) == 6


def test_main_forget_voice_uses_forget_all():
    import inspect
    source = inspect.getsource(mint_main)
    body = source.split("def forget_voice", 1)[1].split("\n    def ", 1)[0]
    assert "forget_all()" in body


# --- 2. an unreadable voiceprint fails closed ----------------------------------------------------------------------

def test_unreadable_voiceprint_is_broken_and_refuses_speech(tmp_path, monkeypatch):
    profile = tmp_path / "voiceprint.json"
    profile.write_text('{"features": "knf-80-nyquist-v1", "centroid": [0.1, ')      # cut off mid-write
    lock = voicelock.VoiceLock(profile)
    assert lock.broken                       # the reason is kept for the UI
    assert lock.enrolled                     # so the session keeps a Gate: the lock does not silently turn off
    assert lock.score(np.ones(16000, np.float32)) == 0.0
    assert lock.wake_verdict(np.ones(16000, np.float32))[0] == "no"
    assert profile.exists()                  # the file is left for a rebuild / to look at

    monkeypatch.setattr(voicelock, "lock", lock)
    monkeypatch.setattr(voicelock, "plain", voicelock.VoiceLock(tmp_path / "none.json", capture="plain"))
    monkeypatch.setattr(voicelock, "listening_plain", False)
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a, **k: True if key == "voice_lock" else None)
    health = voicelock.health()
    assert health["state"] == "broken" and health["blocking"] is True and "hold" in health["message"].lower()

    # A Gate over it never lets speech through.
    gate = voicelock.Gate(lock)
    loud = (np.sin(np.arange(1600) / 3.0) * 12000).astype(np.int16).tobytes()
    events = []
    for _ in range(40):
        out, event = gate.feed(loud, 0.3)
        events.append(event)
        assert not out.strip(b"\x00")
    assert "closed" in events


def test_forgetting_a_broken_voiceprint_clears_the_broken_state(tmp_path):
    profile = tmp_path / "voiceprint.json"
    profile.write_text("not json")
    lock = voicelock.VoiceLock(profile)
    assert lock.broken
    lock.forget()
    assert not lock.broken and not lock.enrolled and not profile.exists()


def test_health_of_a_good_and_a_missing_voiceprint(tmp_path, monkeypatch):
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a, **k: True if key == "voice_lock" else None)
    monkeypatch.setattr(voicelock, "lock", voicelock.VoiceLock(tmp_path / "missing.json"))
    monkeypatch.setattr(voicelock, "plain", voicelock.VoiceLock(tmp_path / "missing2.json", capture="plain"))
    assert voicelock.health()["state"] == "untrained" and voicelock.health()["blocking"] is False
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"features": voicelock.FEATURES, "centroid": [1.0, 0.0]}))
    monkeypatch.setattr(voicelock, "lock", voicelock.VoiceLock(good))
    monkeypatch.setattr(voicelock, "MODEL", good)        # the speaker model is there (a download: test_slim_addons)
    assert voicelock.health()["state"] == "on"


# --- 3. a failed wake-word take releases the microphone ---------------------------------------------------------

def test_record_samples_releases_capture_and_stream_on_error(monkeypatch):
    closed = []

    class Stream:
        def read(self, *a, **k):
            raise OSError("device went away")

        def stop_stream(self):
            closed.append("stop")

        def close(self):
            closed.append("close")

    class Audio:
        def get_default_input_device_info(self):
            return {"index": 0, "name": "Microphone", "maxInputChannels": 1, "defaultSampleRate": 48000.0}

        def get_device_count(self):
            return 0

        def open(self, **k):
            return Stream()

        def terminate(self):
            closed.append("terminate")

    fake = types.SimpleNamespace(PyAudio=Audio, paInt16=8, paFloat32=1)
    monkeypatch.setitem(sys.modules, "pyaudio", fake)
    clock = [0.0]                               # a slow open on a busy Mac must not use up the take before the read
    monkeypatch.setattr(wake_train, "time", types.SimpleNamespace(
        monotonic=lambda: clock[0], sleep=lambda s: clock.__setitem__(0, clock[0] + s)))
    with pytest.raises(OSError):
        wake_train.record_samples(n=1, seconds=1.0)
    assert not wake_train.capturing()
    assert closed == ["stop", "close", "terminate"]


# --- 4. captures stop themselves --------------------------------------------------------------------------------

def test_capture_stops_itself_at_the_cap(monkeypatch):
    monkeypatch.setattr(dictation, "MAX_SECONDS", 1.0)
    monkeypatch.setattr(dictation, "_ring", [])
    full = []
    cap = dictation.Capture("test")
    cap.on_full = lambda: full.append(True)
    monkeypatch.setattr(cap, "_plain_mic_if_needed", lambda *a, **k: None)
    cap.begin()
    frame = b"\x01\x00" * 1600                   # 0.1 s of real sound
    for _ in range(50):
        cap.feed(frame)
    assert not cap.on                            # stopped itself: Mint's stream goes back to Mint
    assert cap.seconds() <= 1.0 + 1e-9
    assert full == [True]
    pcm = cap.end()
    assert 0 < len(pcm) <= dictation.RATE * 2 * 1.0


# --- 5. dictation recordings expire ------------------------------------------------------------------------------

def test_old_dictation_audio_expires_but_starred_text_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "dictations")
    dictation.RECORDINGS.mkdir()
    now = time.time()
    old, new = now - 40 * 86400, now - 86400
    rows = [{"at": old, "text": "old starred", "starred": True, "audio": "a.wav"},
            {"at": old + 1, "text": "old plain", "audio": "b.wav"},
            {"at": new, "text": "new", "audio": "c.wav"}]
    for name in ("a.wav", "b.wav", "c.wav"):
        (dictation.RECORDINGS / name).write_bytes(b"RIFF")
    stray = dictation.RECORDINGS / "stray.wav"
    stray.write_bytes(b"RIFF")
    os.utime(stray, (old, old))
    dictation.HISTORY.write_text("".join(json.dumps(r) + "\n" for r in rows))

    dictation.expire_audio()

    kept = {r["text"]: r for r in dictation._rows()}
    assert set(kept) == {"old starred", "old plain", "new"}
    assert "audio" not in kept["old starred"] and "audio" not in kept["old plain"]
    assert kept["old starred"]["starred"] is True
    assert kept["new"]["audio"] == "c.wav"
    assert not (dictation.RECORDINGS / "a.wav").exists() and not (dictation.RECORDINGS / "b.wav").exists()
    assert (dictation.RECORDINGS / "c.wav").exists()
    assert not stray.exists()


def test_main_expires_dictation_audio_at_start():
    import inspect
    assert "expire_audio" in inspect.getsource(mint_main.main)


# --- 6. failed meetings do not keep raw WAVs forever -------------------------------------------------------------

@pytest.mark.parametrize("keep", [False, True])
def test_failed_meeting_audio_is_handled_after_the_retry_window(tmp_path, monkeypatch, keep):
    monkeypatch.setattr(meetings, "meetings_root", lambda: tmp_path)
    monkeypatch.setattr(meetings, "KEEP_WAV", False)
    try:
        from mint.core import prefs
    except ImportError:
        from mint import prefs
    monkeypatch.setattr(prefs, "get", lambda key, *a, **k: keep if key == "meeting_keep_audio" else None)
    converted = []

    def fake_run(cmd, **k):
        converted.append(cmd)
        open(cmd[-1], "wb").write(b"x" * 2000)
        return types.SimpleNamespace(returncode=0)
    monkeypatch.setattr(meetings.subprocess, "run", fake_run)
    old = time.time() - meetings.RETRY_WINDOW - 3600
    folders = {}
    for status in ("failed", "partial", "done", "recording"):
        folder = tmp_path / f"2026-11-01 10-00 {status}"
        folder.mkdir()
        (folder / "meta.json").write_text(json.dumps({"status": status, "title": status}))
        for name, _label in meetings.TRACKS:
            wav = folder / f"{name}.wav"
            wav.write_bytes(b"\0" * 100)
            os.utime(wav, (old, old))
        os.utime(folder / "meta.json", (old, old))         # the last retry was this long ago too
        folders[status] = folder
    fresh = tmp_path / "2026-12-03 10-00 fresh"
    fresh.mkdir()
    (fresh / "meta.json").write_text(json.dumps({"status": "failed"}))
    for name, _label in meetings.TRACKS:
        (fresh / f"{name}.wav").write_bytes(b"\0" * 100)

    meetings.sweep_audio()

    for status in ("failed", "partial"):
        wavs = list(folders[status].glob("*.wav"))
        assert wavs == [], status
        if keep:
            assert list(folders[status].glob("*.m4a")), status
        else:
            assert meetings._read_meta(folders[status]).get("no_audio") is True
            assert "action=retry" not in meetings._state_text(meetings._read_meta(folders[status]))
    assert list(folders["recording"].glob("*.wav"))      # unfinished: resume_pending's
    assert list(fresh.glob("*.wav"))                      # still inside the retry window


# --- 7. mint.log ------------------------------------------------------------------------------------------------

def test_log_file_is_private_and_rotates(tmp_path, monkeypatch):
    monkeypatch.setattr(mint_main, "LOG_MAX", 1000)
    path = tmp_path / "mint.log"
    path.write_text("x" * 5000)
    os.chmod(path, 0o644)
    stream = mint_main._open_log(path)
    try:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        assert (tmp_path / "mint.log.1").exists()            # too big at start: rotated
        assert os.path.getsize(path) == 0
        for _ in range(200):
            stream.write("y" * 50 + "\n")
        stream.flush()
        assert os.path.getsize(path) < 1000 + 5000
        backups = sorted(p.name for p in tmp_path.glob("mint.log.*"))
        assert backups == [f"mint.log.{i}" for i in range(1, mint_main.LOG_BACKUPS + 1)]
        for backup in tmp_path.glob("mint.log*"):
            assert stat.S_IMODE(os.stat(backup).st_mode) == 0o600, backup
        stream.write("last line\n")
        stream.flush()
        assert "last line" in path.read_text()
        assert stream.fileno() >= 0
    finally:
        stream.close()


# --- 8. finished runs are pruned --------------------------------------------------------------------------------

def _run(name="Astra", status="done", finished=0.0):
    run = runtime.Run({"name": name, "workspace": "/tmp"}, "a task", "")
    run.status, run.finished = status, finished
    run.messages = [{"role": "user", "content": "x" * 1000}]
    return run


def test_hub_prunes_old_finished_runs():
    hub = runtime.Hub()
    finished = [_run(finished=1000.0 + i) for i in range(30)]
    working = _run(status="working", finished=None)
    for run in finished + [working]:
        hub.runs[run.id] = run
    hub.prune()
    kept = set(hub.runs)
    assert working.id in kept
    assert len(kept) == runtime.KEEP_FINISHED + 1
    assert all(r.id in kept for r in finished[-runtime.KEEP_FINISHED:])
    assert all(r.id not in kept and r.messages == [] for r in finished[:-runtime.KEEP_FINISHED])


def test_hub_keeps_finished_helpers_of_an_active_run():
    hub = runtime.Hub()
    lead = _run(status="working", finished=None)
    helpers = [_run(finished=1.0 + i) for i in range(5)]
    for helper in helpers:
        helper.parent = lead
        lead.children.append(helper)
    newer = [_run(finished=1000.0 + i) for i in range(runtime.KEEP_FINISHED)]
    for run in [lead] + helpers + newer:
        hub.runs[run.id] = run
    hub.prune()
    assert all(h.id in hub.runs and h.messages for h in helpers)


def test_new_jobs_prune_the_hub():
    import inspect
    assert "prune()" in inspect.getsource(background.start)
    assert "prune()" in inspect.getsource(background.detach)
    assert "prune()" in inspect.getsource(runtime.Hub.delegate)


# --- 9. deadlines ------------------------------------------------------------------------------------------------

def _job_hub(monkeypatch, tmp_path, chat):
    hub = runtime.Hub()
    ended = []

    async def fake_end(run, status, result):
        run.status, run.result = status, result
        ended.append((status, result, time.monotonic()))
    hub._end = fake_end
    monkeypatch.setattr(background, "schemas", lambda: [])
    monkeypatch.setattr(background, "system", lambda run: "system")
    monkeypatch.setattr(background, "first_message", lambda run: "go")
    monkeypatch.setattr(runtime.providers, "chat", chat)
    monkeypatch.setattr(runtime.team, "trim", lambda messages: None)
    run = runtime.Run({"name": "Mint", "runner": "mint", "max_steps": 40, "workspace": str(tmp_path)}, "a job")
    run.mission = None
    return hub, run, ended


def test_a_hung_model_step_fails_the_job_honestly(monkeypatch, tmp_path):
    monkeypatch.setattr(background, "STEP_CAP", 0.2)
    release = threading.Event()
    threading.Timer(0.8, release.set).start()        # the hung step lets go soon: asyncio.run waits for it at shutdown

    def chat(*a, **k):
        release.wait(5)
        return {"text": "late", "tool_calls": []}
    hub, run, ended = _job_hub(monkeypatch, tmp_path, chat)
    started = time.monotonic()
    try:
        asyncio.run(hub._run(run))
    finally:
        release.set()
    # (asyncio.run itself waits for the hung thread at shutdown; the job ended long before)
    assert ended and ended[0][2] - started < 3
    assert ended[0][0] == "failed" and "did not answer" in ended[0][1]


def test_a_job_has_an_overall_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(background, "JOB_DEADLINE", 0.5)
    calls = []

    def chat(*a, **k):
        calls.append(1)
        return {"text": "", "tool_calls": [{"id": str(len(calls)), "name": "wait", "args": {}}]}
    hub, run, ended = _job_hub(monkeypatch, tmp_path, chat)

    async def slow_tool(run, call, workspace):
        await asyncio.sleep(0.15)
        return "ok"
    hub._tool = slow_tool
    started = time.monotonic()
    asyncio.run(hub._run(run))
    assert time.monotonic() - started < 3
    assert ended and ended[0][0] == "failed" and "out of time" in ended[0][1]
    assert len(calls) < 40


def test_llm_generate_has_an_overall_budget_and_caps_each_call(monkeypatch):
    seen = []

    class Models:
        def generate_content(self, model, contents, config):
            seen.append(config.http_options.timeout if config.http_options else None)
            time.sleep(0.1)
            raise RuntimeError("503 UNAVAILABLE")
    monkeypatch.setattr(llm, "client", lambda: types.SimpleNamespace(models=Models()))
    monkeypatch.setattr(llm, "_busy", {})
    started = time.monotonic()
    with pytest.raises(RuntimeError):
        llm.generate("hi", [f"m{i}" for i in range(7)], budget=0.35)
    assert time.monotonic() - started < 2
    assert 1 <= len(seen) < 14
    assert all(t is not None and t <= llm.CALL_TIMEOUT * 1000 for t in seen)


def test_waiting_for_the_users_answer_does_not_count_against_the_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(background, "JOB_DEADLINE", 0.6)
    calls = []

    def chat(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            return {"text": "", "tool_calls": [{"id": "1", "name": "ask_user", "args": {"question": "Which file?"}}]}
        return {"text": "Done with the file you named.", "tool_calls": []}
    hub, run, ended = _job_hub(monkeypatch, tmp_path, chat)

    async def answer_later(text, wake=False):
        asyncio.get_running_loop().call_later(0.9, lambda: run.answer.set_result("the April one"))
    hub.tell_mint = answer_later

    async def go():
        hub.loop = asyncio.get_running_loop()
        await hub._run(run)
    asyncio.run(go())
    assert ended and ended[0][0] == "done", ended


def test_a_dictation_row_without_a_date_keeps_its_recording(monkeypatch, tmp_path):
    rows = [{"text": "x", "audio": "a.wav"}, {"text": "y", "audio": "b.wav", "at": "not a date"}]
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "dictations")
    dictation._save_rows(rows)
    assert all(r.get("audio") for r in dictation._rows())


def test_forget_my_voice_resets_what_was_learned_and_reports_a_failed_delete(monkeypatch, tmp_path):
    v = voicelock.VoiceLock(tmp_path / "voiceprint.json")
    v.path.write_text("{}")
    v.enrolled_at, v.level = "2026-12-04", 0.3
    assert v.forget() and v.enrolled_at == "" and v.level == 0.0 and not v.path.exists()
    v.path.write_text("{}")
    v.enrolled_at = "2026-12-04"
    monkeypatch.setattr(type(v.path), "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError()))
    assert v.forget() is False and v.enrolled_at == "2026-12-04"


def test_a_call_beside_a_question_keeps_the_deadline(monkeypatch, tmp_path):
    monkeypatch.setattr(background, "JOB_DEADLINE", 0.5)
    monkeypatch.setattr(background, "parallel_safe", lambda calls: True)

    def chat(*a, **k):
        return {"text": "", "tool_calls": [{"id": "1", "name": "ask_user", "args": {"question": "Which?"}},
                                           {"id": "2", "name": "slow", "args": {}}]}
    hub, run, ended = _job_hub(monkeypatch, tmp_path, chat)
    real_tool = hub._tool

    async def tool(run, call, workspace):
        if call["name"] == "slow":
            await asyncio.sleep(3)
            return "late"
        return await real_tool(run, call, workspace)
    hub._tool = tool

    async def answer_soon(text, wake=False):
        asyncio.get_running_loop().call_later(0.2, lambda: run.answer.set_result("this one"))
    hub.tell_mint = answer_soon

    async def go():
        hub.loop = asyncio.get_running_loop()
        await hub._run(run)
    started = time.monotonic()
    asyncio.run(go())
    assert ended and ended[0][0] == "failed" and "out of time" in ended[0][1].lower()
    assert ended[0][2] - started < 2


def test_forget_all_deletes_nothing_more_when_a_voiceprint_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECT_ROOT", tmp_path)
    recordings = tmp_path / "enrolment.npz"
    recordings.write_bytes(b"audio")
    monkeypatch.setattr(voicelock, "RECORDINGS", recordings)
    monkeypatch.setattr(voicelock, "RECORDINGS_PLAIN", tmp_path / "enrolment-plain.npz")
    monkeypatch.setattr(voicelock.lock, "forget", lambda: False)
    monkeypatch.setattr(voicelock.plain, "forget", lambda: True)
    with pytest.raises(OSError):
        voicelock.forget_all()
    assert recordings.exists()


def test_a_half_forgotten_voice_says_what_was_and_wasnt_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(voicelock, "RECORDINGS", tmp_path / "enrolment.npz")
    monkeypatch.setattr(voicelock, "RECORDINGS_PLAIN", tmp_path / "enrolment-plain.npz")
    (tmp_path / "voiceprint.json").write_text("{}")
    monkeypatch.setattr(voicelock.lock, "path", tmp_path / "voiceprint.json")
    monkeypatch.setattr(voicelock.plain, "path", tmp_path / "voiceprint-plain.json")
    monkeypatch.setattr(voicelock.lock, "forget", lambda: True)
    monkeypatch.setattr(voicelock.plain, "forget", lambda: False)
    with pytest.raises(OSError) as raised:
        voicelock.forget_all()
    message = str(raised.value)
    assert "voiceprint-plain.json" in message and "deleted voiceprint.json" in message
    assert "rest of your voice data was kept" in message


def test_a_recording_that_cant_be_deleted_is_never_reported_as_forgotten(tmp_path, monkeypatch):
    recordings = tmp_path / "enrolment.npz"
    recordings.write_bytes(b"audio")
    monkeypatch.setattr(voicelock, "RECORDINGS", recordings)
    monkeypatch.setattr(voicelock, "RECORDINGS_PLAIN", tmp_path / "enrolment-plain.npz")
    monkeypatch.setattr(voicelock.lock, "forget", lambda: True)
    monkeypatch.setattr(voicelock.plain, "forget", lambda: True)
    monkeypatch.setattr(enroll, "forget_personal_wake", lambda: [])
    real_unlink = type(recordings).unlink

    def unlink(self, missing_ok=False):
        if self == recordings:
            raise PermissionError("locked")
        return real_unlink(self, missing_ok=missing_ok)
    monkeypatch.setattr(type(recordings), "unlink", unlink)
    with pytest.raises(OSError) as raised:
        voicelock.forget_all()
    assert "enrolment.npz" in str(raised.value)
