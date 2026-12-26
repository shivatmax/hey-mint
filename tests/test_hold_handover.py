# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Between the plain mic and Mint's engine mid-hold, and between the dictation and talk keys."""

import sys
import threading
import time
import types

import numpy as np

from mint.core import hotkeys
from mint.voice import dictation as d

FN, CONTROL = 1 << 23, 1 << 18


def _tone(value, samples=1600):
    return np.full(samples, value, np.int16).tobytes()


def test_nothing_said_while_the_plain_mic_hands_back_is_lost(monkeypatch):
    closing = threading.Event()

    class PyAudio:
        def terminate(self):
            pass

    class Stream:
        def stop_stream(self):
            closing.set()
            time.sleep(0.4)                     # PortAudio takes its time to close

        def close(self):
            pass

    def read():
        time.sleep(0.05)
        return _tone(100, 800)

    monkeypatch.setattr(d, "_open_plain", lambda audio, pyaudio: (Stream(), read, "mic"))
    monkeypatch.setitem(sys.modules, "pyaudio", types.SimpleNamespace(PyAudio=PyAudio))
    monkeypatch.setattr(d, "_ring", [])
    monkeypatch.setattr(d, "_ring_at", [0.0])
    cap = d.Capture("t")
    cap.begin()
    time.sleep(0.3)                             # the plain mic records
    words = [_tone(v) for v in (8000, 8100, 8200, 8300, 8400)]
    cap.feed(words[0])                          # the engine is back ...
    assert closing.wait(2)
    for frame in words[1:]:                     # ... and goes on while the plain mic closes
        time.sleep(0.05)
        cap.feed(frame)
    deadline = time.monotonic() + 2
    while cap.stream is not None and time.monotonic() < deadline:
        time.sleep(0.02)
    pcm = cap.end()
    heard = np.frombuffer(pcm, np.int16)
    for value in (8000, 8100, 8200, 8300, 8400):
        assert int((heard == value).sum()) == 1600, value                 # every word, once


def test_a_quiet_plain_mic_opening_is_levelled_on_its_own(monkeypatch):
    cap = d.Capture("t")
    monkeypatch.setattr(cap, "_plain_mic_if_needed", lambda gen=None: None)
    monkeypatch.setattr(d, "_ring", [])
    cap.begin()
    quiet = (np.sin(np.arange(16000) / 5) * 0.015 * 32767).astype(np.int16).tobytes()
    loud = (np.sin(np.arange(32000) / 5) * 0.11 * 32767).astype(np.int16).tobytes()
    cap.used_plain = True
    cap.feed(quiet, plain=True)
    cap.feed(loud)
    heard = np.frombuffer(cap.end(), np.int16).astype(float) / 32768
    assert np.abs(heard[:16000]).max() > 0.05                             # the opening is brought up
    assert abs(np.abs(heard[16000:]).max() - 0.11) < 0.01                 # the engine's part stays as it was


class _Event:
    def __init__(self, code, flags):
        self.code, self.flags = code, flags

    def keyCode(self):
        return self.code

    def modifierFlags(self):
        return self.flags


def _talk(monkeypatch, fn_alone_for):
    now = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(hotkeys, "real_flags", lambda: None)
    calls, queued = [], []
    chord = hotkeys.ModifierChord("fn+ctrl", lambda: calls.append("talk"), lambda: calls.append("release"),
                                  on_down=lambda: calls.append("record"), speech="fn")
    later = lambda seconds, fn: queued.append(fn)                          # noqa: E731
    chord.flags(_Event(63, FN), later)                                    # fn: dictation starts
    now[0] += fn_alone_for
    chord.flags(_Event(59, FN | CONTROL), later)                          # ⌃
    for fn in list(queued):
        fn()
    return calls, chord, later


def test_control_well_into_a_dictation_does_not_start_talk(monkeypatch):
    calls, chord, later = _talk(monkeypatch, 5.0)
    chord.flags(_Event(59, FN), later)
    assert calls == []
    chord.flags(_Event(63, 0), later)
    chord.flags(_Event(59, CONTROL), later)                               # next time, ⌃ then fn: talk as ever
    chord.flags(_Event(63, FN | CONTROL), later)
    assert calls == ["record"]


def test_control_early_in_the_hold_still_switches_to_talk(monkeypatch):
    calls, _, _ = _talk(monkeypatch, 1.0)
    assert calls == ["record", "talk"]
