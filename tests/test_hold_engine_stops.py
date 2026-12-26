# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Talk / dictation keys held while Mint's audio engine stops or is off."""

import sys
import threading
import time
import types

from mint.voice import dictation as d

ENGINE = b"\x02\x00" * 1600
PLAIN = b"\x05\x00" * 800


def _plain_mic(monkeypatch):
    class PyAudio:
        def terminate(self):
            pass

    class Stream:
        def stop_stream(self):
            pass

        def close(self):
            pass

    def read():
        time.sleep(0.02)
        return PLAIN

    monkeypatch.setattr(d, "_open_plain", lambda audio, pyaudio: (Stream(), read, "mic"))
    monkeypatch.setitem(sys.modules, "pyaudio", types.SimpleNamespace(PyAudio=PyAudio))
    monkeypatch.setattr(d, "level_up", lambda pcm, *a: pcm)


def test_the_plain_mic_takes_over_when_mints_engine_stops_mid_hold(monkeypatch):
    """Mic off: the engine rests a few seconds after a reply. Keys held across that moment recorded 0.4 s of an
    8-20 s hold and said "nothing heard"."""
    _plain_mic(monkeypatch)
    monkeypatch.setattr(d, "_ring", [])
    d.ring(ENGINE)                              # the engine is running as the keys go down
    cap = d.Capture("t")
    assert cap.begin()
    try:
        for _ in range(8):                      # ... goes on for a moment ...
            cap.feed(ENGINE)
            time.sleep(0.05)
        assert cap.stream is None
        deadline = time.monotonic() + 3.0       # ... and stops
        while time.monotonic() < deadline and PLAIN not in cap.chunks:
            time.sleep(0.05)
        assert PLAIN in cap.chunks and ENGINE in cap.chunks
    finally:
        cap.end()
    for thread in threading.enumerate():
        if thread.name == "t-mic":
            thread.join(2.0)
            assert not thread.is_alive()


def test_old_sound_from_before_the_engine_stopped_is_not_part_of_the_next_hold(monkeypatch):
    """The half second kept from before the keys stayed for good once the microphone went off, and went to the
    model with the next request."""
    monkeypatch.setattr(d.Capture, "_plain_mic_if_needed", lambda self, *a: None)
    monkeypatch.setattr(d, "_ring", [])
    monkeypatch.setattr(d, "_ring_at", [0.0])
    d.ring(ENGINE)
    d._ring_at[0] -= 60.0
    cap = d.Capture("t")
    cap.begin()
    assert cap.end() == b""


def test_the_engine_does_not_rest_while_the_keys_are_held(monkeypatch):
    from mint.app import session

    rests, waits = [], []

    class Timer:
        def __init__(self, after, fn):
            waits.append(fn)

        def start(self):
            pass

    monkeypatch.setattr(session.threading, "Timer", Timer)
    mint = types.SimpleNamespace(paused=True, meet=None, audio_in=types.SimpleNamespace(empty=lambda: True),
                                 audio=types.SimpleNamespace(playing=False, rest=lambda: rests.append(1)))
    mint._audio_rest_later = lambda after=3.0: session.Mint._audio_rest_later(mint, after)
    mint._mic_idle = lambda: session.Mint._mic_idle(mint)
    for capture in (d.talk, d._rec):
        monkeypatch.setattr(capture, "on", True)
        mint._audio_rest_later()
        waits.pop()()
        assert not rests and len(waits) == 1        # looked at again later
        waits.pop()
        monkeypatch.setattr(capture, "on", False)
    mint._audio_rest_later()
    waits.pop()()
    assert rests == [1]


def test_mints_engine_takes_the_hold_back_when_it_returns(monkeypatch):
    """A rebuild mid-hold: the plain mic covers the gap, then the echo-cancelled engine records again."""
    _plain_mic(monkeypatch)
    monkeypatch.setattr(d, "_ring", [])
    d.ring(ENGINE)
    cap = d.Capture("t")
    assert cap.begin()
    try:
        cap.feed(ENGINE)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and PLAIN not in cap.chunks:
            time.sleep(0.05)
        assert PLAIN in cap.chunks
        for _ in range(6):
            cap.feed(ENGINE)                    # it is back
            time.sleep(0.05)
        assert cap.stream is None and cap.chunks[-1] == ENGINE
    finally:
        cap.end()


ZEROS = bytes(3200)


def _run_engine(cap, frame, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        cap.feed(frame)
        time.sleep(0.05)


def test_a_pause_of_pure_zeros_is_not_a_stopped_engine(monkeypatch):
    """Voice processing can give exact zeros while nobody speaks: no plain microphone mid-sentence for that."""
    _plain_mic(monkeypatch)
    monkeypatch.setattr(d, "_ring", [])
    d.ring(ENGINE)
    cap = d.Capture("t")
    assert cap.begin()
    try:
        _run_engine(cap, ENGINE, 0.3)
        _run_engine(cap, ZEROS, d.ENGINE_QUIET * 2)
        assert cap.stream is None and PLAIN not in cap.chunks and not cap.used_plain
    finally:
        cap.end()


def test_nothing_but_zeros_for_long_does_bring_the_plain_mic_and_zeros_do_not_take_it_back(monkeypatch):
    _plain_mic(monkeypatch)
    monkeypatch.setattr(d, "ENGINE_SILENT", 1.0)
    monkeypatch.setattr(d, "_ring", [])
    d.ring(ENGINE)
    cap = d.Capture("t")
    assert cap.begin()
    try:
        _run_engine(cap, ENGINE, 0.3)
        _run_engine(cap, ZEROS, 2.0)
        assert PLAIN in cap.chunks and cap.stream is not None
    finally:
        cap.end()


def test_a_long_dictation_with_no_sound_at_all_says_the_microphone_did_not_start(monkeypatch):
    said = []
    monkeypatch.setattr(d, "_end", lambda mode, **k: said.append(k.get("error")))
    monkeypatch.setattr(d, "_state", {"started": 100.0, "stopped": 104.0})
    d._write(b"")
    monkeypatch.setattr(d, "_state", {"started": 100.0, "stopped": 100.3})
    d._write(b"")                               # a tap: as before
    assert said == ["The microphone didn't start - try again", "Didn't hear anything"]
