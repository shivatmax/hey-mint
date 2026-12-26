# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""meeting_echo: the call's leak into the microphone found from the audio. Synthetic voice-like signals (noise shaped by
a syllable-like loudness curve), written to temporary WAVs; no models, no real files."""
import wave

import numpy as np

from mint.tools import meeting_echo as echo
from mint.tools import meetings

RATE = 16000


def voice(seconds, seed, level=0.12, quiet=()):
    """Speech-like: noise in bursts of 0.1-0.35 s with short pauses; `quiet` = (start, end) spans of silence."""
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    env = np.zeros(n, np.float32)
    t = 0
    while t < n:
        burst = int(rng.uniform(0.1, 0.35) * RATE)
        env[t:t + burst] = rng.uniform(0.4, 1.0)
        t += burst + int(rng.uniform(0.03, 0.25) * RATE)
    for a, b in quiet:
        env[int(a * RATE):int(b * RATE)] = 0
    env = np.convolve(env, np.ones(200) / 200, mode="same")
    return (rng.normal(0, 1, n) * env * level).astype(np.float32)


def delayed(x, seconds, gain):
    k = int(seconds * RATE)
    return np.concatenate([np.zeros(k, np.float32), x[:len(x) - k]]) * gain


def write(path, x):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    return path


def room(seconds=90, call_quiet=(), own=(), lag=0.12, gain=0.3, leak=True):
    """(call, mic): the mic = the call's copy (late, quieter) + room noise + the user's own voice over `own` spans."""
    call = voice(seconds, 1, quiet=call_quiet)
    mic = delayed(call, lag, gain) if leak else np.zeros_like(call)
    mic = mic + np.random.default_rng(9).normal(0, 0.0015, len(call)).astype(np.float32)
    for a, b in own:
        mine = voice(seconds, 7, level=0.25, quiet=[(0, a), (b, seconds)])
        mic = mic + mine
    return call, mic


def rows(*spans):
    return [{"s": float(a), "e": float(b), "text": f"line {i} words here"} for i, (a, b) in enumerate(spans)]


def test_envelope_streams_the_wav_and_survives_bad_files(tmp_path):
    x = voice(75, 3)                                     # longer than one 30 s chunk
    env = echo.envelope(write(tmp_path / "a.wav", x))
    assert abs(len(env) - 7500) <= 1
    first = np.sqrt((x[:160].astype(np.float32) ** 2).mean())
    assert abs(env[0] - first) < 1e-3
    assert len(echo.envelope(tmp_path / "missing.wav")) == 0
    (tmp_path / "bad.wav").write_bytes(b"not a wav")
    assert len(echo.envelope(tmp_path / "bad.wav")) == 0


def test_the_leak_is_found_with_its_delay_and_gain():
    call, mic = room()
    leak = echo.find_leak(echo.envelope_of(mic) if hasattr(echo, "envelope_of") else _env(mic), _env(call))
    assert leak is not None and abs(leak.lag - 12) <= 2 and 0.2 < leak.gain < 0.45


def _env(x):
    n = len(x) // echo.BLOCK_SAMPLES
    return np.sqrt((x[:n * echo.BLOCK_SAMPLES].reshape(n, -1) ** 2).mean(axis=1)).astype(np.float32)


def test_leaked_lines_go_and_real_speech_stays_through_double_talk():
    # 0-60 the call talks (and leaks); the user speaks over it at 30-40 and alone at 70-80 while the call is quiet
    call, mic = room(call_quiet=[(62, 90)], own=[(30, 40), (70, 80)])
    leak = echo.find_leak(_env(mic), _env(call))
    assert leak is not None
    assert leak.is_echo(5, 9) and leak.is_echo(15, 22) and leak.is_echo(45, 55)       # the call's own sound
    assert not leak.is_echo(30, 40)                                                    # double talk: kept
    assert not leak.is_echo(70, 80)                                                    # alone while the call is quiet
    assert not leak.is_echo(64, 66)                                                    # silence on both: undecided
    assert not leak.is_echo(5, 5.2)                                                    # too short to judge


def test_no_leak_with_headphones_means_nothing_is_dropped(tmp_path):
    call, mic = room(leak=False, own=[(10, 20), (30, 40), (50, 60)])
    assert echo.find_leak(_env(mic), _env(call)) is None
    you = rows((5, 9), (12, 18), (31, 38))
    kept, report = echo.drop_leaked(you, write(tmp_path / "you.wav", mic), write(tmp_path / "others.wav", call))
    assert kept == you and report["echo_found"] is False and report["echo_dropped"] == 0


def test_drop_leaked_on_files_keeps_failed_pieces_and_real_speech(tmp_path):
    call, mic = room(call_quiet=[(62, 90)], own=[(30, 40), (70, 80)])
    you = rows((5, 9), (30, 40), (45, 55), (70, 80))
    you.append({"s": 15.0, "e": 20.0, "text": "[0:15-0:20 could not be transcribed]"})
    kept, report = echo.drop_leaked(you, write(tmp_path / "you.wav", mic), write(tmp_path / "others.wav", call))
    assert sorted((r["s"], r["e"]) for r in kept) == [(15.0, 20.0), (30.0, 40.0), (70.0, 80.0)]
    assert report["echo_found"] and report["echo_dropped"] == 2 and abs(report["echo_lag"] - 0.12) < 0.04


def test_an_offset_between_the_tracks_and_unreadable_audio(tmp_path):
    call, mic = room(lag=0.83)                           # the mic sits 830 ms behind (as on some built-in speakers)
    leak = echo.find_leak(_env(mic), _env(call))
    assert leak is not None and abs(leak.lag - 83) <= 3 and leak.is_echo(10, 16)
    you = rows((5, 9))
    (tmp_path / "you.wav").write_bytes(b"junk")
    assert echo.drop_leaked(you, tmp_path / "you.wav", tmp_path / "others.wav")[0] == you


def test_quiet_or_short_recordings_give_no_evidence():
    call, mic = room(seconds=12)                         # fewer than MIN_ACTIVE windows
    assert echo.find_leak(_env(mic), _env(call)) is None
    assert echo.find_leak(np.zeros(0, np.float32), np.zeros(0, np.float32)) is None


def test_the_notes_pipeline_uses_the_audio_check(monkeypatch, tmp_path):
    call, mic = room(call_quiet=[(62, 90)], own=[(30, 40)])
    write(tmp_path / "you.wav", mic)
    write(tmp_path / "others.wav", call)
    wavs = {"you": tmp_path / "you.wav", "others": tmp_path / "others.wav"}
    you = rows((5, 9), (30, 40), (45, 55))
    report = {}
    kept = meetings._drop_leaked(you, wavs, report)
    assert [r["s"] for r in kept] == [30.0] and report["echo_dropped"] == 2
    assert meetings._drop_leaked(you, {"you": wavs["you"]}, report) == you           # no call track: unchanged

    # transcribe() calls it before the word check, with the tracks' WAVs
    order = []
    monkeypatch.setattr(meetings, "_drop_leaked", lambda y, w, r=None: order.append(("audio", sorted(w))) or y)
    monkeypatch.setattr(meetings, "_drop_echo", lambda y, o: order.append(("words",)) or y)
    monkeypatch.setattr(meetings, "local_transcriber", lambda: True)
    monkeypatch.setattr(meetings, "_transcribe_track_local",
                        lambda wav, diarized=False, on_piece=None: [{"s": 1.0, "e": 2.0, "who": "", "text": "hi"}])
    monkeypatch.setattr(meetings, "_attribute_call", lambda *a, **k: None)
    monkeypatch.setattr(meetings, "_stretches", lambda s: [1])
    from mint.core import llm
    monkeypatch.setattr(llm, "client", lambda: None)
    meetings.transcribe(tmp_path, report={})
    assert order == [("audio", ["others", "you"]), ("words",)]


def test_a_short_burst_of_the_users_voice_keeps_a_long_line():
    """Audit (11 Dec): a long mixed line holding only a second of the user's own voice must not be dropped - a lost
    sentence is the worse mistake."""
    for burst in (0.6, 1.0, 2.5):
        call, mic = room(own=[(30, 30 + burst)])
        leak = echo.find_leak(_env(mic), _env(call))
        assert leak is not None
        assert not leak.is_echo(20, 40) and not leak.is_echo(25, 35)


def test_a_wav_at_another_rate_gives_no_curve(tmp_path):
    """The curve is in 10 ms blocks of 16 kHz audio; another rate would put every line at the wrong time, so it gives
    no evidence (every line kept) instead."""
    path = tmp_path / "a.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes((voice(5, 3) * 32767).astype(np.int16).tobytes())
    assert len(echo.envelope(path)) == 0
