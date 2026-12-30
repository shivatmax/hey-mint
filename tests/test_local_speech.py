# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Speech to text on this Mac (Dec 2026): Handy's engine and models (local_speech), Handy's tidy-up (speech_text),
dictation and meetings using them, the history. No model is downloaded here: the engine is faked where it runs."""
import hashlib
import http.server
import os
import sys
import threading
import time
import types
import wave

import numpy as np
import pytest

try:
    from mint.voice import local_speech, speech_text, dictation
    from mint.tools import meetings
    from mint.core import prefs
except ImportError:
    from mint import local_speech, speech_text, dictation, meetings, prefs

WORDS = speech_text.words_from("Rohan, Ishaan, Brightlane, ChargeBee, AT&T, Zed")


def test_your_words_are_spelled_right_like_handy():
    clean = lambda s: speech_text.clean(s, WORDS, "en")  # noqa: E731
    assert clean("we use Charge B for billing") == "we use ChargeBee for billing"       # 2 words -> 1
    assert clean("ask rohen and ishan") == "ask Rohan and Ishaan"                        # sounds alike
    assert clean("the bright lane team") == "the Brightlane team"
    assert clean("Call at and t now") == "Call AT&T now"                                 # "&" said as "and"
    assert clean("att is down") == "AT&T is down"


def test_short_and_joining_words_are_never_swallowed():
    """Mint's rules on top of Handy's: "at" became "AT&T"; "Isha at" became "Ishaan" (the "at" lost); "at Bright
    Lane" became "Brightlane"."""
    clean = lambda s: speech_text.clean(s, WORDS, "en")  # noqa: E731
    assert clean("meet Rohan at the office") == "meet Rohan at the office"
    assert clean("send it to Isha at Bright Lane") == "send it to Isha at Brightlane"
    assert clean("look at it") == "look at it"


def test_fillers_stutters_and_empty_results():
    assert speech_text.clean("Um, so I think the the the plan is fine, uh, okay.", [], "en") == \
        "So I think the plan is fine, okay."
    assert speech_text.clean("the the plan", [], "en") == "the the plan"                # two are kept
    assert speech_text.clean("hmm.", [], "en") == ""
    assert speech_text.clean("Um tenho", [], "pt") == "Um tenho"                         # "um" is a word in Portuguese
    assert speech_text.clean("Rohan Ishaan Brightlane ChargeBee", WORDS, "en") == ""   # read the list back


def test_words_setting_is_cleaned():
    assert speech_text.words_from("A<b>, ,  two   words , a<b>") == ["Ab", "two words"]
    assert speech_text.soundex("Robert") == speech_text.soundex("Rupert") == "R163"


def test_long_audio_is_cut_at_pauses_into_short_pieces():
    tone = np.sin(np.arange(16000 * 70) / 5).astype(np.float32) * 0.3
    tone[16000 * 22: 16000 * 22 + 3200] = 0                                              # a pause at 22 s
    cuts = local_speech.pieces(tone)
    assert cuts[0][0] == 0 and cuts[-1][1] == len(tone)
    assert all(b - a <= 16000 * local_speech.PIECE for a, b in cuts)
    assert 16000 * 22 <= cuts[0][1] <= 16000 * 22 + 3200                                 # cut in the pause
    assert local_speech.pieces(tone[:16000 * 10]) == [(0, 160000)]


@pytest.fixture
def handys(tmp_path, monkeypatch):
    """A small made-up model, and where Handy would keep it: (model, the snapshots folder)."""
    model = {"id": "shared-model", "name": "S", "repo": "x/y", "revision": "b0", "file": "s.gguf", "size": 5,
             "sha256": hashlib.sha256(b"right").hexdigest(), "blurb": "", "languages": ["en"]}
    monkeypatch.setattr(local_speech, "CATALOG", [model])
    monkeypatch.setattr(local_speech, "HELPERS", [])
    monkeypatch.setattr(local_speech, "FOLDER", tmp_path / "own")
    monkeypatch.setattr(local_speech, "HF_CACHE", tmp_path / "hub")
    monkeypatch.setattr(local_speech, "_verdicts", {}, raising=False)

    def put(revision: str, body: bytes):
        file = tmp_path / "hub" / "models--x--y" / "snapshots" / revision / "s.gguf"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(body)
        return file
    return model, put


def test_a_model_handy_downloaded_is_used_where_it_lies(handys):
    model, put = handys
    assert local_speech.path(model["id"]) is None
    file = put(model["revision"], b"right")
    assert local_speech.path(model["id"]) == file and local_speech.shared(model["id"])
    assert local_speech.checked(model["id"]) == file
    assert "never deletes" in local_speech.remove(model["id"]) and file.exists()   # kept


def test_another_programs_file_is_checked_before_it_is_loaded(handys, monkeypatch):
    """Any program can write to ~/.cache/huggingface: only the size was looked at (and not even that in the pinned folder)."""
    model, put = handys
    put(model["revision"], b"wrong")
    good = put("a9", b"right")                                       # Handy may have it under a later revision
    assert local_speech.checked(model["id"]) == good
    assert local_speech.path(model["id"]) == good                    # the wrong one is passed over from now on
    monkeypatch.setattr(local_speech, "_verdicts", {}, raising=False)                # (another process: Mint, or after a restart)
    assert local_speech.path(model["id"]) == good
    good.write_bytes(b"wrong")
    put(model["revision"], b"longer than it should be")
    os.utime(good, ns=(1, 1))                                        # changed since: checked again
    assert local_speech.checked(model["id"]) is None and local_speech.path(model["id"]) is None
    assert not local_speech.ready(model["id"])                       # so Settings offers the download


def test_a_shared_file_is_read_through_only_once(handys, monkeypatch):
    model, put = handys
    file, real, read = put(model["revision"], b"right"), hashlib.sha256, []
    monkeypatch.setattr(local_speech.hashlib, "sha256", lambda *a: read.append(1) or real(*a))
    assert local_speech.path(model["id"]) == file and local_speech.ready(model["id"]) is local_speech.engine_available()
    assert not read                                                  # looking (Settings, every request) never reads it
    for _ in range(3):
        assert local_speech.checked(model["id"]) == file
    monkeypatch.setattr(local_speech, "_verdicts", {}, raising=False)
    assert local_speech.checked(model["id"]) == file and read == [1]


def test_the_engine_loads_only_checked_files(handys, monkeypatch):
    model, put = handys
    put(model["revision"], b"wrong")
    monkeypatch.setitem(sys.modules, "transcribe_cpp", types.SimpleNamespace(Model=lambda path: pytest.fail("loaded")))
    with pytest.raises(FileNotFoundError):
        local_speech._Engine().get(model["id"])


class _Files(http.server.BaseHTTPRequestHandler):
    body = b""
    ranges: list = []

    def do_GET(self):  # noqa: N802
        start = 0
        if self.headers.get("Range"):
            start = int(self.headers["Range"].split("=")[1].split("-")[0])
            self.ranges.append(start)
            self.send_response(206)
        else:
            self.send_response(200)
        data = self.body[start:]
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def _serve(body: bytes):
    _Files.body, _Files.ranges = body, []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Files)
    threading.Thread(target=lambda: server.serve_forever(0.02), daemon=True).start()
    return server


def test_download_resumes_checks_the_hash_and_installs(tmp_path, monkeypatch):
    body = bytes(range(256)) * 4096                                                     # 1 MB
    server = _serve(body)
    fake = {"id": "fake-model", "name": "Fake", "repo": "x/y", "revision": "r", "file": "fake.gguf",
            "size": len(body), "sha256": hashlib.sha256(body).hexdigest(), "blurb": "", "languages": ["en"]}
    monkeypatch.setattr(local_speech, "CATALOG", [fake])
    monkeypatch.setattr(local_speech, "HELPERS", [])
    monkeypatch.setattr(local_speech, "FOLDER", tmp_path)
    monkeypatch.setattr(local_speech, "HF_CACHE", tmp_path / "hub")
    monkeypatch.setattr(local_speech, "MIRRORS", (f"http://127.0.0.1:{server.server_port}/{{file}}",))
    (tmp_path / "fake.gguf.part").write_bytes(body[:300000])                              # an earlier, cut download
    assert local_speech.download("fake-model")
    for _ in range(200):
        if not local_speech.downloading("fake-model"):
            break
        time.sleep(0.02)
    assert local_speech.path("fake-model") == tmp_path / "fake.gguf"
    assert _Files.ranges == [300000]                                                     # resumed, not restarted
    local_speech.remove("fake-model")
    fake["sha256"] = "0" * 64                                                            # a damaged download
    assert local_speech.download("fake-model")
    for _ in range(200):
        if not local_speech.downloading("fake-model"):
            break
        time.sleep(0.02)
    row = next(r for r in local_speech.status() if r["id"] == "fake-model")
    assert not row["installed"] and row["job"]["state"] == "failed" and not (tmp_path / "fake.gguf").exists()
    server.shutdown()


def _values(monkeypatch, **extra):
    values = dict(prefs.DEFAULTS if hasattr(prefs, "DEFAULTS") else {}, **extra)
    monkeypatch.setattr(prefs, "get", lambda key: values.get(key))
    return values


def test_dictation_uses_the_mac_when_a_model_is_there_and_falls_back_to_gemini(monkeypatch, tmp_path):
    values = _values(monkeypatch, dictation_engine="auto", dictation_words="Brightlane", speech_language="auto",
                     speech_fillers=True, dictation_keep_audio=True, dictation_history_keep=50)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "dictations")
    monkeypatch.setattr(dictation, "_paste", lambda text: True)
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    heard = {}

    def fake(pcm, language=None, vocabulary=None, model_id=None):
        heard["seconds"] = len(pcm) / 2 / 16000
        return {"text": "um send it to bright lane", "language": "", "model": local_speech.DEFAULT, "seconds": 0.05}
    monkeypatch.setattr(local_speech, "transcribe", fake)
    monkeypatch.setattr(dictation, "transcribe", lambda pcm, app="": (_ for _ in ()).throw(AssertionError("cloud")))
    t = np.arange(16000 * 2) / 16000
    speech = (np.sin(2 * np.pi * 220 * t) * 8000 * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.int16).tobytes()
    dictation._state.update(mode="writing", app="Notes")
    dictation._write(speech)
    row = dictation.history(1)[0]
    assert row["text"] == "send it to Brightlane" and row["engine"] == "local" and row["audio"]
    assert (tmp_path / "dictations" / row["audio"]).exists()
    short = speech[:16000]                                                                # 0.5 s
    assert dictation.transcribe_local(short)[1]["engine"] == "local" and heard["seconds"] >= 1.24   # padded
    # The model fails: Gemini writes it instead.
    monkeypatch.setattr(local_speech, "transcribe", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("metal")))
    monkeypatch.setattr(dictation, "transcribe", lambda pcm, app="": "From Gemini.")
    dictation._write(speech)
    assert dictation.history(1)[0]["text"] == "From Gemini." and dictation.history(1)[0]["engine"] == "gemini"
    values["dictation_engine"] = "gemini"
    assert dictation.engine() == "gemini"
    values["dictation_engine"] = "auto"
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: False)
    assert dictation.engine() == "gemini"                                                 # nothing downloaded


def test_history_keeps_the_newest_and_their_recordings_only(monkeypatch, tmp_path):
    values = _values(monkeypatch, dictation_keep_audio=True, dictation_history_keep=3)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "rec")
    for i in range(5):
        dictation._remember(f"t{i}", 1.0, b"\x01\x00" * 1600, {"engine": "local"})
        time.sleep(0.002)
    rows = dictation.history(10)
    assert [r["text"] for r in rows] == ["t4", "t3", "t2"]
    assert len(list((tmp_path / "rec").glob("*.wav"))) == 3
    dictation.star(rows[-1]["at"])                                                         # a starred one stays
    dictation._remember("t5", 1.0, b"\x01\x00" * 1600, {})
    assert "t2" in [r["text"] for r in dictation.history(10)]
    dictation.forget(rows[0]["at"])
    assert "t4" not in [r["text"] for r in dictation.history(10)]
    dictation.forget(None)
    assert dictation.history(10) == [] and not list((tmp_path / "rec").glob("*.wav"))
    values["dictation_keep_audio"] = False
    dictation._remember("t6", 1.0, b"\x01\x00" * 1600, {})
    assert "audio" not in dictation.history(1)[0]


def test_meetings_on_this_mac_label_the_call_voices(monkeypatch, tmp_path):
    _values(monkeypatch, meeting_transcriber="auto", speech_language="auto", dictation_words="", speech_fillers=True)
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    rate = 16000
    t = np.arange(rate * 3) / rate
    talk = (np.sin(2 * np.pi * 200 * t) * 6000).astype(np.int16)
    quiet = np.zeros(rate * 3, np.int16)
    track = np.concatenate([talk, quiet, talk])
    wav = tmp_path / "others.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(track.tobytes())
    monkeypatch.setattr(local_speech, "diarize", lambda pcm: [(0.0, 3.0, 0), (6.0, 9.0, 1)])
    said = iter(["Hello there.", "Hi, uh, how are you?"])
    monkeypatch.setattr(local_speech, "transcribe",
                        lambda pcm, **k: {"text": next(said), "language": "en", "model": "m", "seconds": 0.01})
    rows = meetings._transcribe_track_local(wav, diarized=True)
    assert [(round(r["s"]), r["who"], r["text"]) for r in rows] == [(0, "Speaker 1", "Hello there."),
                                                                     (6, "Speaker 2", "Hi, how are you?")]
    assert meetings.local_transcriber()
    assert meetings._windows([(0, 5), (5.5, 12), (12.5, 30), (40, 41)]) == [(0, 12), (12.5, 30), (40, 41)]


def test_speaker_at_picks_who_talked_most():
    turns = [(0.0, 2.0, 0), (1.5, 6.0, 1)]
    assert local_speech.speaker_at(turns, 1.0, 5.0) == 1
    assert local_speech.speaker_at(turns, 7.0, 8.0) is None


def test_the_model_is_freed_when_unused(monkeypatch):
    closed = []

    class Thing:
        def __init__(self, *a, **k):
            self.capabilities = types.SimpleNamespace(languages=("en",))

        def session(self):
            return Thing()

        def close(self):
            closed.append(1)
    engine = local_speech._Engine()
    monkeypatch.setattr(local_speech, "path", lambda model_id: "/x.gguf")
    import sys
    monkeypatch.setitem(sys.modules, "transcribe_cpp", types.SimpleNamespace(Model=Thing,
                                                                             set_log_callback=lambda h: None))
    monkeypatch.setattr(local_speech, "UNLOAD_AFTER", 0.05)
    engine.get("m")
    assert engine.model is not None
    time.sleep(0.2)
    assert engine.model is None and len(closed) == 2                                      # session and model


# --- regressions from the audits (Dec 2026) -----------------------------------------------------------------------

def test_one_damaged_history_line_loses_nothing_else(monkeypatch, tmp_path):
    _values(monkeypatch, dictation_keep_audio=True, dictation_history_keep=50)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "dictations.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "rec")
    for i in range(3):
        dictation._remember(f"t{i}", 1.0, b"\x01\x00" * 1600, {})
        time.sleep(0.002)
    with open(tmp_path / "dictations.jsonl", "a") as handle:
        handle.write('{"at": 1, "te\nnull\n')                                            # cut off, and not an entry
    dictation._remember("t3", 1.0, b"\x01\x00" * 1600, {})
    assert [r["text"] for r in dictation.history(10)] == ["t3", "t2", "t1", "t0"]
    assert len(list((tmp_path / "rec").glob("*.wav"))) == 4
    assert oct((tmp_path / "dictations.jsonl").stat().st_mode & 0o777) == "0o600"


def test_a_failed_or_removed_download_never_stays_stuck(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    fake = {"id": "fake2", "name": "F", "repo": "x/y", "revision": "r", "file": "f.gguf", "size": 10,
            "sha256": "0" * 64, "blurb": "", "languages": ["en"]}
    monkeypatch.setattr(local_speech, "CATALOG", [fake])
    monkeypatch.setattr(local_speech, "HELPERS", [])
    monkeypatch.setattr(local_speech, "FOLDER", blocker / "models")                     # can't be made
    monkeypatch.setattr(local_speech, "HF_CACHE", tmp_path / "hub")
    assert local_speech.download("fake2")
    for _ in range(100):
        if not local_speech.downloading("fake2"):
            break
        time.sleep(0.02)
    assert not local_speech.downloading("fake2")
    assert next(r for r in local_speech.status() if r["id"] == "fake2")["job"]["state"] == "failed"


def test_transcribe_holds_the_engine_from_loading_to_the_last_run():
    seen = []
    engine = local_speech._Engine()

    class Session:
        def run(self, chunk, **kwargs):
            seen.append(engine.lock._is_owned())
            return types.SimpleNamespace(text="hi", language="", segments=())
    model = types.SimpleNamespace(capabilities=types.SimpleNamespace(languages=("en",)))

    def get(model_id):
        seen.append(engine.lock._is_owned())
        return model, Session()
    engine.get = get
    out = local_speech._transcribe_here(engine, np.zeros(16000, np.float32), None, [], local_speech.DEFAULT, False)
    assert out["text"] == "hi" and seen == [True, True]


def test_the_engine_runs_in_a_helper_that_gives_its_memory_back(monkeypatch):
    """Dec 2026: in Mint's own process, transcribe.cpp left ~50 MB behind after every unload. The engine runs in a
    helper process now (as Handy's does): answers come back over the pipe, and stopping it frees everything."""
    monkeypatch.setenv("MINT_TESTS_SPEECH_WORKER", "1")      # a real helper, but no model is ever loaded in it
    worker = local_speech._Worker()
    try:
        assert worker.call("echo", np.zeros(1234, np.float32)) == {"samples": 1234}       # the audio got there
        try:
            worker.call("transcribe", np.zeros(16000, np.float32), model_id="no-such-model", language=None,
                        vocabulary=[], timestamps=False)
            raise AssertionError("expected an error")
        except FileNotFoundError:
            pass                                                                            # its error, re-raised
        proc = worker.proc
        assert proc is not None and proc.poll() is None
    finally:
        worker.stop()
    assert proc.wait(timeout=5) is not None and worker.proc is None


def test_fillers_keep_the_sentence_hyphens_lines_and_apostrophes():
    assert speech_text.clean("I think so, um.", [], "en") == "I think so."
    assert speech_text.clean("He said uh-huh and um-brella", [], "en") == "He said uh-huh and um-brella"
    assert speech_text.clean("First line.\nSecond line, uh, here.", [], "en") == "First line.\nSecond line, here."
    assert speech_text.words_from("O'Brien") == ["O'Brien"]


def test_transcribing_again_never_loses_the_text(monkeypatch, tmp_path):
    _values(monkeypatch, dictation_keep_audio=True, dictation_history_keep=50)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "d.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "rec")
    dictation._remember("Important sentence", 1.0, b"\x01\x00" * 1600, {"tidied": True, "fallback": "x"})
    at = dictation.history(1)[0]["at"]
    monkeypatch.setattr(dictation, "transcribe_local", lambda pcm, model_id=None: ("", {"engine": "local"}))
    assert "kept" in dictation.again(at) and dictation.history(1)[0]["text"] == "Important sentence"
    monkeypatch.setattr(dictation, "transcribe_local",
                        lambda pcm, model_id=None: (_ for _ in ()).throw(FileNotFoundError("gone")))
    assert dictation.again(at).startswith("Couldn't")                                    # said, not raised
    monkeypatch.setattr(dictation, "transcribe_local",
                        lambda pcm, model_id=None: ("New text", {"engine": "local", "model": "m"}))
    dictation.again(at)
    row = dictation.history(1)[0]
    assert row["text"] == "New text" and "tidied" not in row and "fallback" not in row


def test_on_this_mac_means_never_gemini_and_automatic_respects_the_language(monkeypatch, tmp_path):
    values = _values(monkeypatch, dictation_engine="local", speech_language="auto", dictation_keep_audio=False,
                     dictation_history_keep=50)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "d.jsonl")
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: False)                # nothing downloaded
    monkeypatch.setattr(dictation, "transcribe", lambda pcm, app="": (_ for _ in ()).throw(AssertionError("cloud")))
    assert dictation.engine() == "local"
    t = np.arange(16000 * 2) / 16000
    speech = (np.sin(2 * np.pi * 220 * t) * 8000 * (np.sin(2 * np.pi * 2 * t) > 0)).astype(np.int16).tobytes()
    dictation._state.update(mode="writing", app="")
    dictation._write(speech)                                                              # no AssertionError
    assert dictation._state["mode"] == "failed"
    values.update(dictation_engine="auto", speech_language="hi")
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    values["speech_model"] = local_speech.DEFAULT                                         # English only
    assert dictation.engine() == "gemini"
    values["speech_model"] = "nemotron-3.5-asr-streaming-0.6b"
    assert dictation.engine() == "local"


def test_local_meetings_fall_back_and_count_progress_forward(monkeypatch, tmp_path):
    values = _values(monkeypatch, meeting_transcriber="auto", speech_language="auto", dictation_words="",
                     speech_fillers=True)
    monkeypatch.setattr(local_speech, "ready", lambda model_id=None: True)
    rate = 16000
    t = np.arange(rate * 2) / rate
    talk = (np.sin(2 * np.pi * 200 * t) * 6000).astype(np.int16)
    track = np.concatenate([talk, np.zeros(rate * 3, np.int16), talk, np.zeros(rate * 3, np.int16), talk])
    for name in ("you", "others"):
        with wave.open(str(tmp_path / f"{name}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(track.tobytes())
    monkeypatch.setattr(local_speech, "diarize", lambda pcm: [])
    monkeypatch.setattr(meetings, "_drop_echo", lambda you, others: you)
    monkeypatch.setattr(local_speech, "transcribe", lambda pcm, **k: (_ for _ in ()).throw(RuntimeError("metal")))
    gemini = []
    monkeypatch.setattr(meetings, "_transcribe_track",
                        lambda wav, prompt, on_piece=None: gemini.append(wav.name) or [{"s": 0, "who": "",
                                                                                        "text": "cloud"}])
    import mint
    monkeypatch.setattr(getattr(mint, "llm", None) or __import__("types").SimpleNamespace(), "client",
                        lambda: None, raising=False)
    try:
        from mint.core import llm
    except ImportError:
        from mint import llm
    monkeypatch.setattr(llm, "client", lambda: None)
    report = {}
    rows = meetings.transcribe(tmp_path, report=report)
    assert sorted(gemini) == ["others.wav", "you.wav"] and report["engine"] == "gemini"   # all failed: Gemini
    values["meeting_transcriber"] = "local"
    gemini.clear()
    rows = meetings.transcribe(tmp_path, report={})
    assert not gemini and all("could not be transcribed on this Mac" in r["text"] for r in rows)
    values["meeting_transcriber"] = "auto"
    monkeypatch.setattr(local_speech, "transcribe",
                        lambda pcm, **k: {"text": "words", "language": "en", "model": "m", "seconds": 0.0})
    seen = []
    meetings.transcribe(tmp_path, progress=lambda d, total: seen.append(d / total), report={})
    assert seen == sorted(seen) and seen[-1] == 1.0                                       # never backwards


def test_unicode_line_separators_inside_a_dictation_are_text(monkeypatch, tmp_path):
    """Audit, Dec 2026: splitlines() cut an entry at U+2028/U+0085 and the next save dropped it and its recording."""
    _values(monkeypatch, dictation_keep_audio=True, dictation_history_keep=50)
    monkeypatch.setattr(dictation, "HISTORY", tmp_path / "d.jsonl")
    monkeypatch.setattr(dictation, "RECORDINGS", tmp_path / "rec")
    for text in ("one", "x y", "z\x85w"):
        dictation._remember(text, 1.0, b"\x01\x00" * 1600, {})
        time.sleep(0.002)
    dictation._remember("four", 1.0, b"\x01\x00" * 1600, {})
    assert len(dictation.history(10)) == 4 and len(list((tmp_path / "rec").glob("*.wav"))) == 4


def test_removing_a_model_while_it_downloads_never_leaves_two_downloads(monkeypatch, tmp_path):
    started = threading.Event()
    release = threading.Event()

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Length", str(1 << 20))
            self.end_headers()
            self.wfile.write(b"x" * 1000)
            self.wfile.flush()
            started.set()
            release.wait(10)

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=lambda: server.serve_forever(0.02), daemon=True).start()
    fake = {"id": "slow", "name": "S", "repo": "x/y", "revision": "r", "file": "s.gguf", "size": 1 << 20,
            "sha256": "0" * 64, "blurb": "", "languages": ["en"]}
    monkeypatch.setattr(local_speech, "CATALOG", [fake])
    monkeypatch.setattr(local_speech, "HELPERS", [])
    monkeypatch.setattr(local_speech, "FOLDER", tmp_path)
    monkeypatch.setattr(local_speech, "HF_CACHE", tmp_path / "hub")
    monkeypatch.setattr(local_speech, "MIRRORS", (f"http://127.0.0.1:{server.server_port}/{{file}}",))
    assert local_speech.download("slow")
    started.wait(5)
    said = local_speech.remove("slow")
    alive = [t for t in threading.enumerate() if t.name == "speech-dl-slow"]
    if "Still stopping" in said:                            # stuck in a read: it says so, and keeps the job
        assert local_speech.downloading("slow") and not local_speech.download("slow")
    else:                                                   # it stopped first: nothing of it is left running
        assert said == "Removed." and not alive and not local_speech.downloading("slow")
    release.set()
    for _ in range(200):
        if not local_speech.downloading("slow"):
            break
        time.sleep(0.02)
    assert not local_speech.downloading("slow")
    server.shutdown()


def test_filler_leftovers():
    assert speech_text.clean("go to uh the store, uh", [], "en") == "go to the store"
    assert speech_text.clean("Yes.\nuh\nNo", [], "en") == "Yes.\nNo"
